"""Local account reminders.

These are **application-level reminders attached to an account**, NOT WhatsApp
conversation reminders: WhatsApp Web exposes no chat metadata or reminder API.
A due reminder raises a native notification that focuses the chosen account.
See docs/RESTRICTIONS.md.
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass
from typing import Any, Iterable

MAX_REMINDERS = 200
MAX_TITLE_LENGTH = 160
MAX_NOTE_LENGTH = 1000
MAX_REPEAT_MINUTES = 525_600  # one year


@dataclass
class Reminder:
    id: str
    account_id: str
    title: str
    due_ts: float
    note: str = ""
    repeat_minutes: int = 0  # 0 = fire once
    done: bool = False
    last_fired: float = 0.0

    @classmethod
    def from_dict(cls, data: Any) -> "Reminder | None":
        if not isinstance(data, dict):
            return None
        try:
            identifier = data.get("id")
            account_id = data.get("account_id")
            title = data.get("title")
            due_ts = float(data.get("due_ts", 0))
            if not isinstance(identifier, str) or not identifier or len(identifier) > 64:
                return None
            if not isinstance(account_id, str) or not account_id or len(account_id) > 64:
                return None
            if not isinstance(title, str) or not title.strip() or not math.isfinite(due_ts):
                return None
            repeat = int(data.get("repeat_minutes", 0))
            last_fired = float(data.get("last_fired", 0))
        except (TypeError, ValueError):
            return None
        return cls(
            id=identifier,
            account_id=account_id,
            title=title.strip()[:MAX_TITLE_LENGTH],
            due_ts=due_ts,
            note=str(data.get("note", ""))[:MAX_NOTE_LENGTH],
            repeat_minutes=max(0, min(MAX_REPEAT_MINUTES, repeat)),
            done=bool(data.get("done", False)),
            last_fired=last_fired if math.isfinite(last_fired) else 0.0,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "account_id": self.account_id,
            "title": self.title,
            "due_ts": self.due_ts,
            "note": self.note,
            "repeat_minutes": self.repeat_minutes,
            "done": self.done,
            "last_fired": self.last_fired,
        }


class ReminderStore:
    """Bounded store; shares its list with :class:`AppConfig` for persistence."""

    def __init__(self, records: Iterable[Reminder] | None = None, max_items: int = MAX_REMINDERS) -> None:
        self.max_items = max(1, int(max_items))
        if isinstance(records, list):
            # Keep AppConfig's list identity so CRUD writes through immediately.
            self.records: list[Reminder] = records
            del self.records[self.max_items :]
        else:
            self.records = list(records or [])[: self.max_items]

    def add(
        self,
        account_id: str,
        title: str,
        due_ts: float,
        *,
        note: str = "",
        repeat_minutes: int = 0,
    ) -> Reminder:
        clean_title = " ".join(title.split())[:MAX_TITLE_LENGTH]
        if not clean_title:
            raise ValueError("A reminder needs a title")
        if not isinstance(account_id, str) or not account_id or len(account_id) > 64:
            raise ValueError("A reminder needs a valid account id")
        if not isinstance(due_ts, (int, float)) or not math.isfinite(float(due_ts)):
            raise ValueError("A reminder needs a valid due time")
        if len(self.records) >= self.max_items:
            raise ValueError(f"Reminder limit reached ({self.max_items})")
        reminder = Reminder(
            id=f"rem-{uuid.uuid4().hex[:12]}",
            account_id=account_id,
            title=clean_title,
            due_ts=float(due_ts),
            note=str(note)[:MAX_NOTE_LENGTH],
            repeat_minutes=max(0, min(MAX_REPEAT_MINUTES, int(repeat_minutes))),
        )
        self.records.append(reminder)
        return reminder

    def get(self, reminder_id: str) -> Reminder | None:
        return next((r for r in self.records if r.id == reminder_id), None)

    def update(self, reminder_id: str, **changes: Any) -> Reminder:
        reminder = self.get(reminder_id)
        if reminder is None:
            raise KeyError(reminder_id)
        for key in ("account_id", "title", "due_ts", "note", "repeat_minutes", "done"):
            if key in changes:
                setattr(reminder, key, changes[key])
        return reminder

    def remove(self, reminder_id: str) -> bool:
        before = len(self.records)
        self.records[:] = [r for r in self.records if r.id != reminder_id]
        return len(self.records) != before

    def for_account(self, account_id: str) -> list[Reminder]:
        return [r for r in self.records if r.account_id == account_id]

    def remove_account(self, account_id: str) -> None:
        self.records[:] = [r for r in self.records if r.account_id != account_id]

    def due(self, now: float | None = None) -> list[Reminder]:
        now = time.time() if now is None else now
        return [r for r in self.records if not r.done and r.due_ts <= now]

    def mark_fired(self, reminder: Reminder, *, now: float | None = None) -> None:
        """Advance a repeating reminder or mark a one-off as done."""
        now = time.time() if now is None else now
        reminder.last_fired = now
        if reminder.repeat_minutes > 0:
            reminder.due_ts = now + reminder.repeat_minutes * 60
        else:
            reminder.done = True

    def clear_done(self) -> None:
        self.records[:] = [r for r in self.records if not r.done]

    def as_dicts(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self.records]
