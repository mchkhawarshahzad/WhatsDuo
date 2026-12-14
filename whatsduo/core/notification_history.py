"""Bounded notification history and per-account notification policy."""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass
from typing import Any, Iterable

from .focus import notifications_suppressed
from .models import Account, AppSettings, NotificationRecord

REDACTED_BODY = "New message (preview hidden)"


@dataclass(frozen=True)
class NotificationDraft:
    """The exact payload to hand to a desktop notification backend."""

    account_id: str
    summary: str
    body: str
    sound: str
    redacted: bool
    deliver: bool
    reason: str = ""
    priority: int = 1  # 0 low, 1 normal, 2 critical; desktop hint only


def build_draft(
    account: Account,
    settings: AppSettings,
    title: str,
    body: str,
    *,
    now: dt.datetime | None = None,
) -> NotificationDraft:
    """Apply all app-side policy: per-account mute, focus mode, redaction."""
    if not account.notifications_enabled:
        return NotificationDraft(account.id, "", "", "", True, False, "account muted")
    if notifications_suppressed(settings, now):
        return NotificationDraft(account.id, "", "", "", True, False, "focus mode")

    hide = bool(settings.hide_notification_previews or account.hide_previews)
    clean_title = " ".join((title or "").split())[:512] or "New message"
    clean_body = " ".join((body or "").split())[:1024] or "New message"
    if hide:
        clean_body = REDACTED_BODY
    summary = f"[{account.name}] {clean_title}"
    return NotificationDraft(
        account_id=account.id,
        summary=summary,
        body=clean_body,
        sound=account.notification_sound,
        redacted=hide,
        deliver=True,
    )


class NotificationHistory:
    """Small, bounded, persistable list — no database needed at this scale."""

    def __init__(self, records: Iterable[NotificationRecord] | None = None, limit: int = 200) -> None:
        self.limit = max(0, int(limit))
        self.records: list[NotificationRecord] = list(records or [])[-self.limit:] if self.limit else []

    def add(self, draft: NotificationDraft, *, ts: float | None = None) -> NotificationRecord:
        record = NotificationRecord(
            account_id=draft.account_id,
            title=draft.summary,
            body=draft.body,
            ts=ts if ts is not None else time.time(),
        )
        self.records.append(record)
        self._trim()
        return record

    def _trim(self) -> None:
        if self.limit == 0:
            self.records.clear()
        elif len(self.records) > self.limit:
            del self.records[: len(self.records) - self.limit]

    def set_limit(self, limit: int) -> None:
        self.limit = max(0, int(limit))
        self._trim()

    def unread(self) -> int:
        return sum(1 for r in self.records if not r.read)

    def unread_for_account(self, account_id: str) -> int:
        """Unread count for one account — powers the account-bar badges."""
        if not account_id:
            return 0
        return sum(1 for r in self.records if not r.read and r.account_id == account_id)

    def mark_all_read(self) -> None:
        for record in self.records:
            record.read = True

    def for_account(self, account_id: str) -> list[NotificationRecord]:
        return [r for r in self.records if r.account_id == account_id]

    def clear(self) -> None:
        self.records.clear()

    def remove_account(self, account_id: str) -> None:
        self.records = [r for r in self.records if r.account_id != account_id]

    def as_dicts(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self.records]
