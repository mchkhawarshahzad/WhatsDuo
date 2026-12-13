"""Native Linux notifications with actions, per-account policy and history.

Delivery chain (best to worst):

1. D-Bus ``org.freedesktop.Notifications`` via QtDBus — supports actions and
   ``replaces_id`` grouping. Web notifications expose **Open chat**, which calls
   the official ``QWebEngineNotification.click()`` API and focuses the owning
   account; local account reminders expose **Open account** and do not call a
   web notification. Quick reply is intentionally NOT offered (see assessment).
2. ``notify-send`` CLI via ``QProcess.startDetached`` (no zombie processes).
3. ``QSystemTrayIcon.showMessage`` as a last resort.

Suppressed/muted notifications are still recorded in the in-app history so
the user can review what they missed.
"""

from __future__ import annotations

import datetime as dt
import logging
import shutil
import time
from dataclasses import replace

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage
from PyQt6.QtWidgets import QSystemTrayIcon

from .. import APP_ID, APP_NAME
from ..core.config import ConfigStore
from ..core.focus import is_quiet_now
from ..core.models import Account, NotificationRecord
from ..core.notification_history import NotificationDraft, NotificationHistory, build_draft
from ..core.notification_routing import (
    NotificationRouter, RoutingContext, RoutingDecision,
)
from .signal_lifetime import weak_slot
from .sounds import SoundPlayer

log = logging.getLogger(__name__)

NOTIFICATIONS_SERVICE = "org.freedesktop.Notifications"
NOTIFICATIONS_PATH = "/org/freedesktop/Notifications"
NOTIFICATIONS_IFACE = "org.freedesktop.Notifications"


def notification_hints(draft: NotificationDraft) -> dict[str, object]:
    """Standard hints, including the installed desktop-file basename."""
    return {
        "urgency": max(0, min(2, int(draft.priority))),
        "category": "im.received",
        "desktop-entry": APP_ID,
        "x-whatsduo-account": draft.account_id,
    }


def fallback_notify_args(draft: NotificationDraft) -> list[str]:
    """CLI fallback arguments with the same desktop identity as D-Bus."""
    urgency = {0: "low", 1: "normal", 2: "critical"}.get(
        max(0, min(2, int(draft.priority))), "normal"
    )
    return [
        f"--hint=STRING:desktop-entry:{APP_ID}",
        "-a", APP_NAME,
        "-i", "whatsduo",
        "-u", urgency,
        "-t", "6000",
        draft.summary,
        draft.body,
    ]


class DBusNotificationBackend(QObject):
    """Minimal freedesktop notification client (no external Python package)."""

    actionInvoked = pyqtSignal(int, str)
    notificationClosed = pyqtSignal(int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.bus = QDBusConnection.sessionBus()
        self.interface = QDBusInterface(
            NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE, self.bus, self
        )
        self._connected = False
        if self.available():
            self._connected = self.bus.connect(
                NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                "ActionInvoked", "us", self._on_action,
            )
            self.bus.connect(
                NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                "NotificationClosed", "us", self._on_closed,
            )
            if not self._connected:
                # Some Qt/DBus builds require the slot's own signature instead
                # of an explicit D-Bus signature string.
                self._connected = self.bus.connect(
                    NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                    "ActionInvoked", self._on_action,
                )
            if not self._connected:
                log.warning("Could not subscribe to notification actions")

    def available(self) -> bool:
        return self.bus.isConnected() and self.interface.isValid()

    @pyqtSlot(int, str)
    def _on_action(self, notification_id: int, action_key: str) -> None:
        self.actionInvoked.emit(int(notification_id), str(action_key))

    @pyqtSlot(int, int)
    def _on_closed(self, notification_id: int, reason: int) -> None:
        self.notificationClosed.emit(int(notification_id))

    def notify(self, draft: NotificationDraft, actions: list[str], replace_id: int = 0, timeout: int = 6000) -> int:
        if not self.available():
            return 0
        hints = notification_hints(draft)
        try:
            reply: QDBusMessage = self.interface.call(
                "Notify", APP_NAME, int(replace_id), "whatsduo",
                draft.summary, draft.body, actions, hints, int(timeout),
            )
            if reply.type() == QDBusMessage.MessageType.ErrorMessage:
                log.debug("Notify failed: %s", reply.errorMessage())
                return 0
            args = reply.arguments()
            return int(args[0]) if args else 0
        except Exception as exc:  # QtDBus raises on marshalling differences
            log.debug("Notify call failed: %s", exc)
            return 0

    def close(self, notification_id: int) -> None:
        if self.available() and notification_id > 0:
            try:
                self.interface.call("CloseNotification", int(notification_id))
            except Exception:
                pass


class NotificationService(QObject):
    """Applies policy, plays sounds, records history and routes actions."""

    openAccount = pyqtSignal(str)
    historyChanged = pyqtSignal()

    def __init__(
        self,
        store: ConfigStore,
        history: NotificationHistory,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.history = history
        self.sounds = SoundPlayer(self)
        self.backend = DBusNotificationBackend(self)
        self.tray: QSystemTrayIcon | None = None
        self._web_by_id: dict[int, object] = {}
        self._account_by_id: dict[int, str] = {}
        self._replace_ids: dict[str, int] = {}
        self.backend.actionInvoked.connect(self._on_action)
        self.backend.notificationClosed.connect(self._forget)
        # Debounced persistence: notification history must survive a restart
        # without an fsync on every incoming message.
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(2000)
        self._save_timer.timeout.connect(self._persist)
        # Phase 6 routing uses observable context only. It never receives the
        # notification title/body and cannot weaken build_draft()'s privacy
        # policy; it may only suppress delivery, mute sound, set a desktop
        # priority, or skip history.
        self.router: NotificationRouter | None = None
        self._routing_context_factory = None
        self._workspace_id = "*"
        self._workspace_policy = {"desktop": True, "sound": True, "center": True}
        self._workspace_mute: dict[str, bool] = {}
        self._app_state = "active"

    def set_router(self, router: NotificationRouter | None, context_factory=None) -> None:
        """Install an optional rule evaluator and its observable-state factory."""
        self.router = router
        self._routing_context_factory = context_factory

    def set_workspace_policy(
        self,
        workspace_id: str,
        policy: dict[str, bool] | None = None,
        account_mute: dict[str, bool] | None = None,
    ) -> None:
        self._workspace_id = str(workspace_id or "*")
        clean = policy or {}
        self._workspace_policy = {
            key: bool(clean.get(key, True)) for key in ("desktop", "sound", "center")
        }
        self._workspace_mute = dict(account_mute or {})

    def set_app_state(self, state: str) -> None:
        self._app_state = state if state in ("active", "hidden", "locked") else "active"

    def _routing_context(self, account_id: str, notification_type: str, draft: NotificationDraft) -> RoutingContext:
        if callable(self._routing_context_factory):
            try:
                context = self._routing_context_factory(account_id, notification_type)
                if isinstance(context, RoutingContext):
                    return replace(context, deliver=draft.deliver, redacted=draft.redacted)
            except Exception as exc:
                log.debug("Routing context failed: %s", exc)
        settings = self.store.config.settings
        return RoutingContext(
            account_id=account_id,
            workspace_id=self._workspace_id,
            notification_type=notification_type,
            focus_mode=bool(getattr(settings, "focus_mode", False)),
            quiet_hours=is_quiet_now(getattr(settings, "focus_schedule", {}) or {}, dt.datetime.now()),
            app_state=self._app_state,
            deliver=draft.deliver,
            redacted=draft.redacted,
        )

    def _apply_routing(
        self,
        account: Account,
        draft: NotificationDraft,
        notification_type: str,
    ) -> tuple[NotificationDraft, bool]:
        """Apply workspace policy and local rules; return draft and centre flag."""
        route_center = self._workspace_policy.get("center", True)
        if not draft.deliver:
            return draft, route_center
        if self._workspace_mute.get(account.id, False):
            return replace(
                draft, deliver=False, summary="", body="", sound="",
                redacted=True, reason="workspace muted",
            ), route_center
        if not self._workspace_policy.get("desktop", True):
            return replace(
                draft, deliver=False, summary="", body="", sound="",
                redacted=True, reason="workspace notification policy",
            ), route_center
        decision: RoutingDecision = RoutingDecision(
            show_desktop=True, suppress=False, play_sound=True,
            priority=draft.priority, route_to_center=route_center,
        )
        if self.router is not None:
            decision = self.router.evaluate(
                self._routing_context(account.id, notification_type, draft)
            )
            route_center = decision.route_to_center
        if decision.suppress or not decision.show_desktop:
            return replace(
                draft, deliver=False, summary="", body="", sound="",
                redacted=True, reason=decision.reason or "notification routing rule",
            ), route_center
        clean = replace(draft, priority=max(0, min(2, int(decision.priority))))
        if not decision.play_sound or not self._workspace_policy.get("sound", True):
            clean = replace(clean, sound="")
        return clean, route_center

    def _persist(self) -> None:
        try:
            self.store.save()
        except Exception as exc:
            log.warning("Could not persist notification history: %s", exc)

    def set_tray(self, tray: QSystemTrayIcon | None) -> None:
        self.tray = tray

    def present(self, account: Account, web_notification: object) -> NotificationDraft:
        title = str(web_notification.title())  # type: ignore[attr-defined]
        body = str(web_notification.message())  # type: ignore[attr-defined]
        draft = build_draft(account, self.store.config.settings, title, body)
        draft, route_center = self._apply_routing(account, draft, "message")
        if draft.deliver:
            self._deliver(account, draft, web_notification)
        if route_center:
            self._record(account, draft, title)
        return draft

    def notify_reminder(self, account: Account, reminder: object) -> NotificationDraft:
        """Deliver a local account reminder (no WhatsApp message content involved)."""
        title = f"Reminder: {getattr(reminder, 'title', 'Reminder')}"
        body = str(getattr(reminder, "note", "") or "You asked to be reminded about this account.")
        draft = build_draft(account, self.store.config.settings, title, body)
        draft, route_center = self._apply_routing(account, draft, "reminder")
        if draft.deliver:
            self._deliver(account, draft, None, action_label="Open account")
        if route_center:
            self._record(account, draft, title)
        return draft

    def notify_system(self, title: str, body: str, *, priority: int = 1) -> bool:
        """Local system/recovery alert. No account, message or history is used."""
        draft = NotificationDraft(
            account_id="__whatsduo_system__",
            summary=" ".join(title.split())[:200] or APP_NAME,
            body=" ".join(body.split())[:500],
            sound="", redacted=True, deliver=True, priority=max(0, min(2, int(priority))),
        )
        notification_id = self.backend.notify(draft, [], timeout=6000)
        if not notification_id:
            self._fallback(draft)
        return bool(notification_id)

    def _deliver(
        self,
        account: Account,
        draft: NotificationDraft,
        web_notification: object | None,
        *,
        action_label: str = "Open chat",
    ) -> None:
        notification_id = self.backend.notify(
            draft, ["default", action_label], self._replace_ids.get(account.id, 0)
        )
        if notification_id:
            self._replace_ids[account.id] = notification_id
            self._web_by_id[notification_id] = web_notification
            self._account_by_id[notification_id] = account.id
            closed = getattr(web_notification, "closed", None)
            if closed is not None:
                try:
                    # The web notification can outlive this service. A weak
                    # context callback prevents a late close from calling into
                    # a deleted QObject.
                    closed.connect(weak_slot(self, "_forget", notification_id))
                except Exception:
                    pass
            # Bound the map in case a daemon never emits NotificationClosed.
            if len(self._web_by_id) > 200:
                oldest = next(iter(self._web_by_id))
                self._forget(oldest)
        else:
            self._fallback(draft)
        self.sounds.play(draft.sound)

    def _fallback(self, draft: NotificationDraft) -> None:
        if shutil.which("notify-send") and QProcess.startDetached(
            "notify-send", fallback_notify_args(draft)
        )[0]:
            return
        if self.tray is not None:
            self.tray.showMessage(draft.summary, draft.body, self.tray.icon(), 6000)

    def _record(self, account: Account, draft: NotificationDraft, title: str) -> None:
        if draft.deliver:
            self.history.add(draft, ts=time.time())
        else:
            settings = self.store.config.settings
            redacted = bool(
                draft.redacted or getattr(settings, "hide_notification_previews", False)
                or getattr(account, "hide_previews", False)
            )
            clean_title = " ".join(title.split())[:256] or "New message"
            summary = (
                f"[{account.name}] New message (preview hidden)" if redacted
                else f"[{account.name}] {clean_title}"
            )
            self.history.add(
                NotificationDraft(
                    account_id=account.id,
                    summary=summary,
                    body=f"Suppressed ({draft.reason})",
                    sound="",
                    redacted=redacted,
                    deliver=False,
                    reason=draft.reason,
                ),
                ts=time.time(),
            )
        self.historyChanged.emit()
        self._save_timer.start()

    @pyqtSlot(int, str)
    def _on_action(self, notification_id: int, action_key: str) -> None:
        if action_key not in ("default", "open", "open_chat"):
            return
        web_notification = self._web_by_id.get(notification_id)
        if web_notification is not None:
            try:
                web_notification.click()  # type: ignore[attr-defined]
            except Exception as exc:
                log.debug("Notification click failed: %s", exc)
        account_id = self._account_by_id.get(notification_id)
        if account_id and not account_id.startswith("__whatsduo_"):
            self.openAccount.emit(account_id)
        self._forget(notification_id)

    @pyqtSlot(int)
    def _forget(self, notification_id: int) -> None:
        self._web_by_id.pop(notification_id, None)
        self._account_by_id.pop(notification_id, None)
        for account_id, nid in list(self._replace_ids.items()):
            if nid == notification_id:
                self._replace_ids.pop(account_id, None)

    def notify_test(self) -> bool:
        """Send one diagnostic desktop notification, bypassing focus mode."""
        account = Account("__whatsduo_test__", APP_NAME)
        draft = NotificationDraft(
            account_id=account.id,
            summary="WhatsDuo desktop notifications",
            body="If you can see this, desktop notifications are working.",
            sound="",
            redacted=True,
            deliver=True,
        )
        # A dedicated account id prevents replacing a real account's popup.
        self._deliver(account, draft, None, action_label="Open WhatsDuo")
        return True

    def test_sound(self, path: str) -> bool:
        return self.sounds.play(path)

    def clear_history(self) -> None:
        self.history.clear()
        self.historyChanged.emit()
        self._persist()

    def mark_history_read(self) -> None:
        self.history.mark_all_read()
        self.historyChanged.emit()
        self._persist()
