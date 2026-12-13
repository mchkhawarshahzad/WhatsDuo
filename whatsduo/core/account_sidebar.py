"""Pure policy and privacy types for the contextual account sidebar (Phase 4).

This module has no Qt dependency so the masking, health, formatting and
snapshot rules can be tested without a GUI runtime. The widget that renders a
snapshot lives in ``whatsduo.ui.account_sidebar``.

Nothing here reads page content, cookies, session storage or authentication
material; snapshots carry only display-safe values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

# Fixed action ids emitted by the panel; MainWindow maps them to real callbacks.
ACTION_LOAD_TOGGLE = "load_toggle"
ACTION_RELOAD = "reload"
ACTION_OPEN_CHAT = "open_chat"
ACTION_OPEN_SETTINGS = "open_settings"
ACTION_TOGGLE_MUTE = "toggle_mute"
ACTION_TOGGLE_STARTUP = "toggle_startup"
ACTION_TOGGLE_PREVIEWS = "toggle_previews"
ACTION_DIAGNOSTICS = "diagnostics"
ACTION_RECOVERY = "recovery"
ACTION_NOTIFICATION_HISTORY = "notification_history"
ACTION_PERMISSION_AUDIT = "permission_audit"
ACTION_RESOURCES = "resources"
ACTION_WORKSPACE = "workspace"

SIDEBAR_MIN_WIDTH = 260
SIDEBAR_MAX_WIDTH = 420
SIDEBAR_DEFAULT_WIDTH = 320
# The conversation keeps at least this much room before the panel is hidden.
MIN_CONTENT_WIDTH = 560
# Below this window width the panel auto-collapses and restores when wide again.
RESPONSIVE_BREAKPOINT = 900

PAGE_STATE_KINDS = frozenset({
    "suspended", "loading", "ready", "failed", "blank", "external", "unknown",
})
HEALTH_KINDS = frozenset({"ok", "warn", "error"})


def mask_identifier(account_id: str) -> str:
    """Return a privacy-safe display form of an account id.

    The full id is never shown: short ids are reduced to first/last character
    with an ellipsis, long ids keep a bounded prefix and suffix. Empty input
    renders as an em dash.
    """
    text = str(account_id or "").strip()
    if not text:
        return "—"
    if len(text) <= 3:
        return text[0] + "…" + (text[-1] if len(text) > 1 else "")
    return f"{text[:3]}…{text[-2:]}"


def format_bytes(value: Any) -> str:
    """Human-readable byte size for cache/resource rows."""
    try:
        amount = float(max(0, int(value)))
    except (TypeError, ValueError):
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{int(amount)} B" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def profile_health_from_state(state: Mapping[str, Any]) -> tuple[str, str]:
    """Derive a fixed health label and kind from observable page state only.

    Returns ``(text, kind)`` where kind is ``ok`` / ``warn`` / ``error``.
    Never reads page content, cookies or authentication material.
    """
    status = str(state.get("status", "unknown") or "unknown")
    crashes = _as_int(state.get("renderer_crashes"))
    attempts = _as_int(state.get("recovery_attempts"))
    failed_nav = state.get("failed_navigation_history")
    failed_count = len(failed_nav) if isinstance(failed_nav, (list, tuple)) else 0

    if status == "failed":
        return "Page failed to load", "error"
    if crashes:
        return f"{crashes} renderer crash(es)", "error"
    if attempts:
        return f"{attempts} recovery attempt(s)", "warn"
    if failed_count:
        return f"{failed_count} failed navigation(s)", "warn"
    if status in ("ready", "external"):
        return "Healthy", "ok"
    if status == "blank":
        return "Blank page", "warn"
    if status == "loading":
        return "Loading", "ok"
    return "Not loaded", "ok"


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def permission_summary(policy: Mapping[str, Any] | None) -> str:
    """Summarise a per-account permission policy without listing feature names."""
    clean = {str(k): str(v) for k, v in (policy or {}).items() if v in ("allow", "deny", "ask")}
    allowed = sum(1 for v in clean.values() if v == "allow")
    denied = sum(1 for v in clean.values() if v == "deny")
    if not clean:
        return "All features ask"
    parts = []
    if allowed:
        parts.append(f"{allowed} allowed")
    if denied:
        parts.append(f"{denied} denied")
    return ", ".join(parts) or "All features ask"


@dataclass(frozen=True)
class AccountSidebarSnapshot:
    """Everything the panel renders, assembled by the window.

    Contains only display-safe values: no cookies, tokens, page content or
    full account identifiers.
    """

    # ``repr=False`` keeps the raw id out of accidental log/debug output; the
    # panel only ever displays ``identifier`` (the masked form).
    account_id: str = field(default="", repr=False)
    display_name: str = ""
    accent: str = ""
    provider: str = ""
    page_state: str = "Not loaded"
    page_state_kind: str = "unknown"
    profile_health: str = "Not loaded"
    profile_health_kind: str = "ok"
    loaded: bool = False
    cache_size: str = "—"
    workspace: str = ""
    notifications_enabled: bool = True
    load_on_startup: bool = True
    hide_previews: bool = False
    has_custom_sound: bool = False
    proxy_configured: bool = False
    permission_summary: str = "All features ask"
    notification_count: int = 0
    recovery_events: int = 0
    empty: bool = True
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def identifier(self) -> str:
        return mask_identifier(self.account_id)

    def __post_init__(self) -> None:
        if self.page_state_kind not in PAGE_STATE_KINDS:
            object.__setattr__(self, "page_state_kind", "unknown")
        if self.profile_health_kind not in HEALTH_KINDS:
            object.__setattr__(self, "profile_health_kind", "ok")
        object.__setattr__(self, "notification_count", max(0, int(self.notification_count)))
        object.__setattr__(self, "recovery_events", max(0, int(self.recovery_events)))

