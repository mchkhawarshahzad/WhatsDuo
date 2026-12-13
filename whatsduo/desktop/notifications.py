"""Native Linux notifications with actions, per-account policy and history.

Delivery chain (best to worst):

1. D-Bus ``org.freedesktop.Notifications`` via QtDBus — supports actions and
   ``replaces_id`` grouping. Web notifications expose **Open chat**, which calls
   the official ``QWebEngineNotification.click()`` API and focuses the owning
   account; local account reminders expose **Open account** and do not call a
   web notification. Quick reply is intentionally NOT offered (see assessment).
2. ``notify-send`` CLI via ``QProcess.startDetached`` (no zombie processes).
3. ``QSystemTrayIcon.showMessage`` as a last resort.

Fallbacks are used only when the D-Bus attempt is known not to have created a
popup (no session bus, no daemon, invalid interface, or an explicit daemon
error reply). When the outcome is uncertain (call failure, invalid ID), no
fallback popup is created so a message cannot appear twice.

Suppressed/muted notifications are still recorded in the in-app history so
the user can review what they missed. An in-app history record is never, by
itself, evidence that a desktop notification was delivered; use
:meth:`NotificationService.diagnostics` for delivery state.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import shutil
import time
from dataclasses import replace

from PyQt6.QtCore import QMetaType, QObject, QProcess, QTimer, QVariant, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import (
    QDBusConnection,
    QDBusConnectionInterface,
    QDBusInterface,
    QDBusMessage,
    QDBusServiceWatcher,
    QDBusVariant,
)
from PyQt6.QtWidgets import QSystemTrayIcon

from .. import APP_ID, APP_NAME
from ..core.config import ConfigStore
from ..core.focus import is_quiet_now
from ..core.models import Account, NotificationRecord
from ..core.notification_delivery import (
    REASON_BACKEND_UNAVAILABLE,
    REASON_DAEMON_RETURNED_INVALID_ID,
    REASON_FALLBACK_UNAVAILABLE,
    REASON_NOTIFICATION_DAEMON_UNAVAILABLE,
    REASON_NOTIFICATION_INTERFACE_INVALID,
    REASON_NOTIFY_CALL_FAILED,
    REASON_NOTIFY_REPLY_ERROR,
    REASON_SESSION_BUS_DISCONNECTED,
    REASON_SUPPRESSED,
    NotificationDeliveryResult,
    NotificationDiagnostics,
    coerce_delivery_result,
    notification_dedupe_key,
)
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

# Short window during which an identical message notification is not
# re-delivered to the desktop. In-app history is still recorded.
DUPLICATE_WINDOW_S = 5.0


def notification_hints(draft: NotificationDraft) -> dict[str, object]:
    """Standard hints, including the installed desktop-file basename.

    This plain mapping is kept for tests and documentation. The D-Bus call
    itself uses :func:`notification_hints_typed`, which wraps every value in
    a :class:`QDBusVariant` with the correct D-Bus type (notably ``urgency``
    as ``y``/uchar, not int32).
    """
    return {
        "urgency": max(0, min(2, int(draft.priority))),
        "category": "im.received",
        "desktop-entry": APP_ID,
    }


def _typed_uchar(value: int) -> QVariant:
    """Return a QVariant holding a D-Bus ``y`` (uchar) value."""
    variant = QVariant(int(value))
    variant.convert(QMetaType(QMetaType.Type.UChar.value))
    return variant


def notification_hints_typed(draft: NotificationDraft) -> dict[str, QDBusVariant]:
    """D-Bus-typed hints for the ``Notify`` call.

    The account identifier is deliberately not sent as a hint: the daemon
    does not need it and it would leak account identity to other processes.
    """
    return {
        "urgency": QDBusVariant(_typed_uchar(max(0, min(2, int(draft.priority))))),
        "category": QDBusVariant(QVariant("im.received")),
        "desktop-entry": QDBusVariant(QVariant(APP_ID)),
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


def _session_type() -> str:
    value = " ".join(str(os.environ.get("XDG_SESSION_TYPE", "")).split()).lower()
    return value if value in ("wayland", "x11", "tty", "unspecified") else "unknown"


class DBusNotificationBackend(QObject):
    """Freedesktop notification client with lifecycle and diagnostics.

    Tracks the session bus, daemon registration, interface validity, signal
    subscriptions and server information. Every :meth:`notify` call returns a
    :class:`NotificationDeliveryResult` so callers can distinguish a real
    desktop popup from a failure without parsing log text.
    """

    actionInvoked = pyqtSignal(int, str)
    notificationClosed = pyqtSignal(int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.bus = QDBusConnection.sessionBus()
        self.interface = QDBusInterface(
            NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE, self.bus, self
        )
        self._actions_subscribed = False
        self._closed_subscribed = False
        self._server_info: tuple[str, str, str, tuple[str, ...]] = ("", "", "", ())
        self._server_info_loaded = False
        self._last_result = NotificationDeliveryResult(reason=REASON_BACKEND_UNAVAILABLE)
        self._watcher: QDBusServiceWatcher | None = None
        self._subscribe()
        self._watch_service()

    # -- availability ------------------------------------------------------
    def _bus_connected(self) -> bool:
        try:
            return bool(self.bus.isConnected())
        except Exception:
            return False

    def _interface_valid(self) -> bool:
        try:
            return bool(self.interface.isValid())
        except Exception:
            return False

    def _service_registered(self) -> bool:
        if not self._bus_connected():
            return False
        try:
            iface = QDBusConnectionInterface(self.bus, self)
            reply = iface.isServiceRegistered(NOTIFICATIONS_SERVICE)
            if reply.isValid():
                return bool(reply.value())
        except Exception:
            pass
        # Fallback: a valid interface implies a registered owner.
        return self._interface_valid()

    def _service_owner_state(self) -> str:
        if not self._bus_connected():
            return "unknown"
        try:
            iface = QDBusConnectionInterface(self.bus, self)
            reply = iface.serviceOwner(NOTIFICATIONS_SERVICE)
            if reply.isValid():
                return "registered" if str(reply.value() or "") else "unregistered"
        except Exception:
            pass
        return "registered" if self._service_registered() else "unregistered"

    def available(self) -> bool:
        return self._bus_connected() and self._interface_valid()

    def _unavailable_reason(self) -> str:
        if not self._bus_connected():
            return REASON_SESSION_BUS_DISCONNECTED
        if not self._service_registered():
            return REASON_NOTIFICATION_DAEMON_UNAVAILABLE
        if not self._interface_valid():
            return REASON_NOTIFICATION_INTERFACE_INVALID
        return ""

    # -- subscriptions and daemon lifecycle ---------------------------------
    def _subscribe(self) -> None:
        if not self.available():
            return
        try:
            self._actions_subscribed = bool(self.bus.connect(
                NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                "ActionInvoked", "us", self._on_action,
            ))
            if not self._actions_subscribed:
                # Some Qt/DBus builds require the slot's own signature instead
                # of an explicit D-Bus signature string.
                self._actions_subscribed = bool(self.bus.connect(
                    NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                    "ActionInvoked", self._on_action,
                ))
            self._closed_subscribed = bool(self.bus.connect(
                NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                "NotificationClosed", "us", self._on_closed,
            ))
        except Exception as exc:
            log.debug("Notification signal subscription failed: %s", exc)
        if not self._actions_subscribed:
            log.warning("Could not subscribe to notification actions")

    def _watch_service(self) -> None:
        if not self._bus_connected():
            return
        try:
            self._watcher = QDBusServiceWatcher(
                NOTIFICATIONS_SERVICE, self.bus,
                QDBusServiceWatcher.WatchModeFlag.WatchForOwnerChange, self,
            )
            self._watcher.serviceOwnerChanged.connect(self._on_service_owner_changed)
            self._watcher.addWatchedService(NOTIFICATIONS_SERVICE)
        except Exception as exc:
            log.debug("Notification service watcher failed: %s", exc)
            self._watcher = None

    @pyqtSlot(str, str, str)
    def _on_service_owner_changed(self, service: str, old_owner: str, new_owner: str) -> None:
        if service != NOTIFICATIONS_SERVICE:
            return
        self._server_info_loaded = False
        self._server_info = ("", "", "", ())
        # Recreate the interface so a daemon that appears after startup is
        # picked up without restarting WhatsDuo.
        try:
            self.interface = QDBusInterface(
                NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE, self.bus, self
            )
        except Exception:
            pass
        if new_owner:
            if not self._actions_subscribed or not self._closed_subscribed:
                self._subscribe()
            log.debug("Notification daemon registered")
        else:
            log.debug("Notification daemon unregistered")

    def refresh(self) -> dict[str, object]:
        """Re-check bus/daemon state; call after the daemon starts late."""
        self._server_info_loaded = False
        try:
            self.interface = QDBusInterface(
                NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE, self.bus, self
            )
        except Exception:
            pass
        if self.available() and (not self._actions_subscribed or not self._closed_subscribed):
            self._subscribe()
        return self.diagnostics()

    def shutdown(self) -> None:
        """Unsubscribe from daemon signals; safe to call more than once."""
        try:
            if self._watcher is not None:
                self._watcher.removeWatchedService(NOTIFICATIONS_SERVICE)
        except Exception:
            pass
        try:
            if self._bus_connected():
                self.bus.disconnect(
                    NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                    "ActionInvoked", "us", self._on_action,
                )
                self.bus.disconnect(
                    NOTIFICATIONS_SERVICE, NOTIFICATIONS_PATH, NOTIFICATIONS_IFACE,
                    "NotificationClosed", "us", self._on_closed,
                )
        except Exception:
            pass
        self._actions_subscribed = False
        self._closed_subscribed = False

    # -- server information --------------------------------------------------
    def _load_server_info(self) -> None:
        if self._server_info_loaded or not self.available():
            return
        self._server_info_loaded = True
        try:
            reply = self.interface.call("GetServerInformation")
            if reply is None or reply.type() == QDBusMessage.MessageType.ErrorMessage:
                return
            args = reply.arguments()
            if len(args) >= 4:
                caps = args[3] if isinstance(args[3], (list, tuple)) else []
                self._server_info = (
                    str(args[0]), str(args[1]), str(args[2]),
                    tuple(str(item) for item in list(caps)[:20]),
                )
        except Exception as exc:
            log.debug("GetServerInformation failed: %s", exc)

    def diagnostics(self) -> dict[str, object]:
        """Privacy-safe backend snapshot (no message/account content)."""
        self._load_server_info()
        name, vendor, version, caps = self._server_info
        return {
            "session_bus_connected": self._bus_connected(),
            "notification_service_registered": self._service_registered(),
            "service_owner_state": self._service_owner_state(),
            "interface_valid": self._interface_valid(),
            "actions_subscribed": self._actions_subscribed,
            "closed_subscribed": self._closed_subscribed,
            "capabilities": list(caps),
            "server_name": name,
            "server_vendor": vendor,
            "server_version": version,
            "desktop_entry": APP_ID,
            "app_name": APP_NAME,
            "session_type": _session_type(),
            "last_delivery": self._last_result.to_dict(),
        }

    # -- signals ---------------------------------------------------------------
    @pyqtSlot(int, str)
    def _on_action(self, notification_id: int, action_key: str) -> None:
        self.actionInvoked.emit(int(notification_id), str(action_key))

    @pyqtSlot(int, int)
    def _on_closed(self, notification_id: int, reason: int) -> None:
        self.notificationClosed.emit(int(notification_id))

    # -- delivery ----------------------------------------------------------------
    @staticmethod
    def _pair_actions(actions: list[str]) -> list[str]:
        flat = [str(item) for item in (actions or [])]
        if len(flat) % 2:
            flat = flat[:-1]
        return flat

    def notify(
        self,
        draft: NotificationDraft,
        actions: list[str],
        replace_id: int = 0,
        timeout: int = 6000,
    ) -> NotificationDeliveryResult:
        reason = self._unavailable_reason()
        if reason:
            self._last_result = NotificationDeliveryResult(reason=reason)
            log.debug("Desktop notification unavailable: %s", reason)
            return self._last_result
        hints = notification_hints_typed(draft)
        try:
            reply: QDBusMessage = self.interface.call(
                "Notify", APP_NAME, int(replace_id), "whatsduo",
                draft.summary, draft.body, self._pair_actions(actions), hints, int(timeout),
            )
        except Exception as exc:  # QtDBus raises on marshalling differences
            log.debug("Notify call failed: %s", exc)
            self._last_result = NotificationDeliveryResult(
                reason=REASON_NOTIFY_CALL_FAILED, attempted_dbus=True,
            )
            return self._last_result
        if reply is None:
            self._last_result = NotificationDeliveryResult(
                reason=REASON_NOTIFY_CALL_FAILED, attempted_dbus=True,
            )
            return self._last_result
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            log.debug("Notify failed: %s", reply.errorMessage())
            self._last_result = NotificationDeliveryResult(
                reason=REASON_NOTIFY_REPLY_ERROR, attempted_dbus=True,
            )
            return self._last_result
        args = reply.arguments()
        try:
            notification_id = int(args[0]) if args else 0
        except (TypeError, ValueError):
            notification_id = 0
        if notification_id <= 0:
            self._last_result = NotificationDeliveryResult(
                reason=REASON_DAEMON_RETURNED_INVALID_ID,
                attempted_dbus=True, dbus_reply_valid=True,
            )
            return self._last_result
        self._last_result = NotificationDeliveryResult(
            delivered_via="dbus", notification_id=notification_id,
            attempted_dbus=True, dbus_reply_valid=True,
        )
        return self._last_result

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
        self._recent_dedupe: dict[str, float] = {}
        self._last_delivery: dict[str, object] = {}
        self._last_suppressed_reason = ""
        self._shutting_down = False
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

    # -- diagnostics -------------------------------------------------------------
    def diagnostics(self) -> dict[str, object]:
        """Privacy-safe desktop-delivery snapshot for UI and health reports."""
        backend_info: dict[str, object] = {}
        diagnostics = getattr(self.backend, "diagnostics", None)
        if callable(diagnostics):
            try:
                backend_info = dict(diagnostics() or {})
            except Exception as exc:
                log.debug("Notification backend diagnostics failed: %s", exc)
        settings = self.store.config.settings
        policy = {
            "focus_mode": bool(getattr(settings, "focus_mode", False)),
            "quiet_hours_active": is_quiet_now(
                getattr(settings, "focus_schedule", {}) or {}, dt.datetime.now()
            ),
            "hide_previews": bool(getattr(settings, "hide_notification_previews", False)),
            "routing_enabled": self.router is not None,
            "last_delivery": dict(self._last_delivery),
            "last_suppressed_reason": self._last_suppressed_reason,
            "active_replacements": len(self._replace_ids),
            "pending_web_notifications": len(self._web_by_id),
        }
        return NotificationDiagnostics.from_sources(backend_info, policy).to_dict()

    def refresh_diagnostics(self) -> dict[str, object]:
        """Re-check daemon availability, then return the fresh snapshot."""
        refresh = getattr(self.backend, "refresh", None)
        if callable(refresh):
            try:
                refresh()
            except Exception as exc:
                log.debug("Notification backend refresh failed: %s", exc)
        return self.diagnostics()

    def shutdown(self) -> None:
        """Release D-Bus subscriptions and pending action mappings."""
        self._shutting_down = True
        shutdown = getattr(self.backend, "shutdown", None)
        if callable(shutdown):
            try:
                shutdown()
            except Exception:
                pass
        self._web_by_id.clear()
        self._account_by_id.clear()
        self._replace_ids.clear()
        self._recent_dedupe.clear()

    # -- presentation --------------------------------------------------------------
    def present(self, account: Account, web_notification: object) -> NotificationDraft:
        title = str(web_notification.title())  # type: ignore[attr-defined]
        body = str(web_notification.message())  # type: ignore[attr-defined]
        draft = build_draft(account, self.store.config.settings, title, body)
        draft, route_center = self._apply_routing(account, draft, "message")
        if draft.deliver:
            key = notification_dedupe_key(account.id, title, body)
            now = time.monotonic()
            if now - self._recent_dedupe.get(key, 0.0) < DUPLICATE_WINDOW_S:
                self._last_delivery = NotificationDeliveryResult(
                    reason="duplicate_suppressed", duplicate_suppressed=True,
                ).to_dict()
                log.debug("Duplicate desktop notification suppressed")
            else:
                result = self._deliver(account, draft, web_notification)
                if result.delivered:
                    self._recent_dedupe[key] = now
        else:
            self._last_suppressed_reason = draft.reason or REASON_SUPPRESSED
            self._last_delivery = NotificationDeliveryResult(
                reason=REASON_SUPPRESSED,
            ).to_dict()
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
        else:
            self._last_suppressed_reason = draft.reason or REASON_SUPPRESSED
            self._last_delivery = NotificationDeliveryResult(reason=REASON_SUPPRESSED).to_dict()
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
        try:
            result = coerce_delivery_result(self.backend.notify(draft, [], timeout=6000))
        except Exception as exc:
            log.debug("System notification failed: %s", exc)
            result = NotificationDeliveryResult(reason=REASON_NOTIFY_CALL_FAILED, attempted_dbus=True)
        if not result.delivered and result.may_fallback:
            result = self._fallback(draft)
        self._last_delivery = result.to_dict()
        return result.delivered

    def _deliver(
        self,
        account: Account,
        draft: NotificationDraft,
        web_notification: object | None,
        *,
        action_label: str = "Open chat",
    ) -> NotificationDeliveryResult:
        try:
            result = coerce_delivery_result(
                self.backend.notify(
                    draft, ["default", action_label], self._replace_ids.get(account.id, 0)
                )
            )
        except Exception as exc:
            log.debug("Desktop notification backend failed: %s", exc)
            result = NotificationDeliveryResult(
                reason=REASON_NOTIFY_CALL_FAILED, attempted_dbus=True,
            )
        if result.delivered and result.delivered_via == "dbus" and result.notification_id > 0:
            notification_id = result.notification_id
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
        elif not result.delivered and result.may_fallback:
            result = self._fallback(draft)
        elif not result.delivered:
            log.debug("Desktop notification not delivered: %s", result.reason)
        self._last_delivery = result.to_dict()
        if draft.sound:
            self.sounds.play(draft.sound)
        return result

    def _fallback(self, draft: NotificationDraft) -> NotificationDeliveryResult:
        if shutil.which("notify-send"):
            try:
                started = QProcess.startDetached("notify-send", fallback_notify_args(draft))
                if started and started[0]:
                    return NotificationDeliveryResult(
                        delivered_via="notify-send", fallback_used=True,
                    )
            except Exception as exc:
                log.debug("notify-send fallback failed: %s", exc)
        if self.tray is not None:
            try:
                self.tray.showMessage(draft.summary, draft.body, self.tray.icon(), 6000)
                return NotificationDeliveryResult(delivered_via="tray", fallback_used=True)
            except Exception as exc:
                log.debug("Tray fallback failed: %s", exc)
        return NotificationDeliveryResult(reason=REASON_FALLBACK_UNAVAILABLE, fallback_used=True)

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
        if action_key not in ("default", "open", "open_chat", "open_account"):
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
        """Send one diagnostic desktop notification, bypassing focus mode.

        Returns True only when a desktop popup was actually delivered (D-Bus,
        notify-send or tray fallback). An in-app history record alone is not
        reported as success.
        """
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
        result = self._deliver(account, draft, None, action_label="Open WhatsDuo")
        return result.delivered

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
