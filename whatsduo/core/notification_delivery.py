"""Pure result and diagnostics types for native desktop notification delivery.

These types contain fixed status/reason labels only. They never carry message
titles/bodies, account identifiers, D-Bus unique names, daemon error strings or
credentials. The Qt adapter uses them to distinguish a real desktop
notification from an in-app history record and to decide whether a fallback is
safe without creating duplicate popups.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Mapping

REASON_NONE = ""
REASON_SUPPRESSED = "suppressed"
REASON_DUPLICATE_SUPPRESSED = "duplicate_suppressed"
REASON_SESSION_BUS_DISCONNECTED = "session_bus_disconnected"
REASON_NOTIFICATION_DAEMON_UNAVAILABLE = "notification_daemon_unavailable"
REASON_NOTIFICATION_INTERFACE_INVALID = "notification_interface_invalid"
REASON_BACKEND_UNAVAILABLE = "backend_unavailable"
REASON_NOTIFY_REPLY_ERROR = "notify_reply_error"
REASON_NOTIFY_CALL_FAILED = "notify_call_failed"
REASON_DAEMON_RETURNED_INVALID_ID = "daemon_returned_invalid_id"
REASON_FALLBACK_UNAVAILABLE = "fallback_unavailable"
REASON_UNEXPECTED_DELIVERY_FAILURE = "unexpected_delivery_failure"

REASON_TEXT: dict[str, str] = {
    REASON_NONE: "No desktop notification failure is recorded.",
    REASON_SUPPRESSED: "Notification policy suppressed this message (focus mode, quiet hours, a muted account or a routing rule).",
    REASON_DUPLICATE_SUPPRESSED: "A matching notification was just delivered; duplicate delivery was suppressed.",
    REASON_SESSION_BUS_DISCONNECTED: "No D-Bus session bus is connected. Start WhatsDuo from a desktop session and check DBUS_SESSION_BUS_ADDRESS.",
    REASON_NOTIFICATION_DAEMON_UNAVAILABLE: "No org.freedesktop.Notifications service is registered. Start GNOME Shell or a notification daemon such as dunst or mako.",
    REASON_NOTIFICATION_INTERFACE_INVALID: "The D-Bus notification interface is invalid. Restart WhatsDuo after the notification daemon is available.",
    REASON_BACKEND_UNAVAILABLE: "The notification backend did not attempt D-Bus delivery. Check the session bus and notification daemon.",
    REASON_NOTIFY_REPLY_ERROR: "The notification daemon returned a D-Bus error. Check the desktop's Do Not Disturb and per-application notification settings.",
    REASON_NOTIFY_CALL_FAILED: "The D-Bus Notify call did not complete. Delivery is uncertain, so no fallback popup was created.",
    REASON_DAEMON_RETURNED_INVALID_ID: "The notification daemon returned a success reply without a usable notification ID. Delivery is uncertain, so no fallback popup was created.",
    REASON_FALLBACK_UNAVAILABLE: "Neither notify-send nor a system-tray fallback could display a desktop notification.",
    REASON_UNEXPECTED_DELIVERY_FAILURE: "Desktop notification delivery failed for an unexpected reason. Use the diagnostics report for details.",
}

# Fallbacks are safe only when we know no D-Bus popup could have been created.
FALLBACK_SAFE_REASONS = frozenset({
    REASON_SESSION_BUS_DISCONNECTED,
    REASON_NOTIFICATION_DAEMON_UNAVAILABLE,
    REASON_NOTIFICATION_INTERFACE_INVALID,
    REASON_BACKEND_UNAVAILABLE,
    REASON_NOTIFY_REPLY_ERROR,
})

DELIVERY_CHANNELS = frozenset({"none", "dbus", "notify-send", "tray"})


def bounded_text(value: Any, limit: int = 80) -> str:
    """Return a short, whitespace-normalised, non-secret diagnostic string."""
    text = " ".join(str(value or "").split())
    return text[: max(0, int(limit))]


def sanitize_reason(value: Any) -> str:
    """Map arbitrary backend errors to a fixed, log-safe reason code."""
    reason = bounded_text(value, 64)
    return reason if reason in REASON_TEXT else REASON_UNEXPECTED_DELIVERY_FAILURE


def notification_dedupe_key(account_id: str, title: str, body: str) -> str:
    """Privacy-safe short-window dedupe key; raw content is never retained."""
    payload = f"{account_id}\0{title}\0{body}".encode("utf-8", "replace")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class NotificationDeliveryResult:
    """One desktop-delivery attempt, independent of in-app history."""

    delivered_via: str = "none"
    notification_id: int = 0
    reason: str = REASON_NONE
    attempted_dbus: bool = False
    dbus_reply_valid: bool = False
    fallback_used: bool = False
    duplicate_suppressed: bool = False

    def __post_init__(self) -> None:
        if self.delivered_via not in DELIVERY_CHANNELS:
            raise ValueError(f"Unknown delivery channel: {self.delivered_via!r}")
        object.__setattr__(self, "notification_id", max(0, int(self.notification_id)))
        object.__setattr__(self, "reason", sanitize_reason(self.reason))

    @property
    def delivered(self) -> bool:
        return self.delivered_via in {"dbus", "notify-send", "tray"}

    @property
    def may_fallback(self) -> bool:
        """True only when a fallback cannot duplicate a D-Bus popup."""
        return not self.delivered and not self.duplicate_suppressed and self.reason in FALLBACK_SAFE_REASONS

    def to_dict(self) -> dict[str, object]:
        return {
            "delivered": self.delivered,
            "delivered_via": self.delivered_via,
            "notification_id": self.notification_id,
            "reason": self.reason,
            "reason_text": REASON_TEXT.get(self.reason, REASON_TEXT[REASON_UNEXPECTED_DELIVERY_FAILURE]),
            "attempted_dbus": self.attempted_dbus,
            "dbus_reply_valid": self.dbus_reply_valid,
            "fallback_used": self.fallback_used,
            "duplicate_suppressed": self.duplicate_suppressed,
        }


def coerce_delivery_result(value: Any) -> NotificationDeliveryResult:
    """Accept the new result object and legacy integer backends used in tests."""
    if isinstance(value, NotificationDeliveryResult):
        return value
    if isinstance(value, int):
        notification_id = max(0, int(value))
        if notification_id > 0:
            return NotificationDeliveryResult(
                delivered_via="dbus", notification_id=notification_id,
                attempted_dbus=True, dbus_reply_valid=True,
            )
        return NotificationDeliveryResult(reason=REASON_BACKEND_UNAVAILABLE)
    if isinstance(value, Mapping):
        try:
            return NotificationDeliveryResult(
                delivered_via=str(value.get("delivered_via", "none")),
                notification_id=int(value.get("notification_id", 0) or 0),
                reason=str(value.get("reason", REASON_UNEXPECTED_DELIVERY_FAILURE)),
                attempted_dbus=bool(value.get("attempted_dbus", False)),
                dbus_reply_valid=bool(value.get("dbus_reply_valid", False)),
                fallback_used=bool(value.get("fallback_used", False)),
                duplicate_suppressed=bool(value.get("duplicate_suppressed", False)),
            )
        except (TypeError, ValueError):
            pass
    return NotificationDeliveryResult(reason=REASON_UNEXPECTED_DELIVERY_FAILURE)


@dataclass(frozen=True)
class NotificationDiagnostics:
    """Privacy-safe snapshot of desktop notification delivery health."""

    session_bus_connected: bool = False
    notification_service_registered: bool = False
    service_owner_state: str = "unknown"
    interface_valid: bool = False
    actions_subscribed: bool = False
    closed_subscribed: bool = False
    capabilities: tuple[str, ...] = ()
    server_name: str = ""
    server_vendor: str = ""
    server_version: str = ""
    desktop_entry: str = ""
    app_name: str = ""
    session_type: str = "unknown"
    focus_mode: bool = False
    quiet_hours_active: bool = False
    hide_previews: bool = False
    routing_enabled: bool = False
    last_delivery: dict[str, object] = field(default_factory=dict)
    last_suppressed_reason: str = ""
    active_replacements: int = 0
    pending_web_notifications: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", tuple(bounded_text(item, 48) for item in self.capabilities[:20]))
        object.__setattr__(self, "server_name", bounded_text(self.server_name))
        object.__setattr__(self, "server_vendor", bounded_text(self.server_vendor))
        object.__setattr__(self, "server_version", bounded_text(self.server_version))
        object.__setattr__(self, "desktop_entry", bounded_text(self.desktop_entry))
        object.__setattr__(self, "app_name", bounded_text(self.app_name))
        object.__setattr__(self, "session_type", bounded_text(self.session_type, 16) or "unknown")
        object.__setattr__(self, "service_owner_state", bounded_text(self.service_owner_state, 16) or "unknown")
        object.__setattr__(self, "last_suppressed_reason", bounded_text(self.last_suppressed_reason, 64))

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "session_bus_connected": self.session_bus_connected,
            "notification_service_registered": self.notification_service_registered,
            "service_owner_state": self.service_owner_state,
            "interface_valid": self.interface_valid,
            "actions_subscribed": self.actions_subscribed,
            "closed_subscribed": self.closed_subscribed,
            "capabilities": list(self.capabilities),
            "server_name": self.server_name,
            "server_vendor": self.server_vendor,
            "server_version": self.server_version,
            "desktop_entry": self.desktop_entry,
            "app_name": self.app_name,
            "session_type": self.session_type,
            "focus_mode": self.focus_mode,
            "quiet_hours_active": self.quiet_hours_active,
            "hide_previews": self.hide_previews,
            "routing_enabled": self.routing_enabled,
            "last_delivery": dict(self.last_delivery),
            "last_suppressed_reason": self.last_suppressed_reason,
            "active_replacements": max(0, int(self.active_replacements)),
            "pending_web_notifications": max(0, int(self.pending_web_notifications)),
        }
        data["recommendations"] = list(recommendations_for(self))
        return data

    @classmethod
    def from_sources(cls, backend: Mapping[str, object], policy: Mapping[str, object]) -> "NotificationDiagnostics":
        """Build a bounded report from backend and policy dictionaries."""
        merged = {**backend, **policy}
        allowed = {
            "session_bus_connected", "notification_service_registered", "service_owner_state",
            "interface_valid", "actions_subscribed", "closed_subscribed", "capabilities",
            "server_name", "server_vendor", "server_version", "desktop_entry", "app_name",
            "session_type", "focus_mode", "quiet_hours_active", "hide_previews",
            "routing_enabled", "last_delivery", "last_suppressed_reason",
            "active_replacements", "pending_web_notifications",
        }
        return cls(**{key: value for key, value in merged.items() if key in allowed})


def recommendations_for(report: NotificationDiagnostics) -> tuple[str, ...]:
    """Return fixed, actionable guidance without message or account details."""
    items: list[str] = []
    if not report.session_bus_connected:
        items.append("Reconnect to a D-Bus session bus; desktop notifications require DBUS_SESSION_BUS_ADDRESS.")
    if not report.notification_service_registered:
        items.append("Start a freedesktop notification daemon or GNOME Shell, then use Refresh diagnostics.")
    if report.session_bus_connected and not report.interface_valid:
        items.append("Restart WhatsDuo after the notification daemon is available; QtDBus reported an invalid interface.")
    if not report.actions_subscribed or "actions" not in report.capabilities:
        items.append("The daemon may not support notification actions; Open chat works only with a D-Bus daemon advertising actions.")
    if report.focus_mode or report.quiet_hours_active:
        items.append("Focus mode or scheduled quiet hours are suppressing desktop delivery by design.")
    if report.hide_previews:
        items.append("Message previews are hidden by privacy settings; this is expected, not a delivery failure.")
    reason = bounded_text(report.last_delivery.get("reason"), 64)
    if reason and reason != REASON_NONE:
        items.append(REASON_TEXT.get(reason, REASON_TEXT[REASON_UNEXPECTED_DELIVERY_FAILURE]))
    if str(report.last_delivery.get("delivered_via")) == "notify-send":
        items.append("The notify-send fallback has no Open chat action or replacement ID; use the D-Bus daemon for full support.")
    if str(report.last_delivery.get("delivered_via")) == "tray":
        items.append("The system-tray fallback was used; GNOME without a tray extension may not display it.")
    if report.session_type == "wayland":
        items.append("Wayland uses the same D-Bus notification service; check the compositor's notification centre and Do Not Disturb settings.")
    elif report.session_type == "x11":
        items.append("X11 uses the same D-Bus notification service; check the desktop's notification applet and Do Not Disturb settings.")
    if not items:
        items.append("D-Bus notification delivery is configured. If no popup appears, check the desktop's per-app notification settings.")
    # Stable, de-duplicated order.
    return tuple(dict.fromkeys(items))
