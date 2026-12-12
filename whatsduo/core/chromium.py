"""Pure-Python Chromium flag composition.

These flags must be applied before QtWebEngine is imported. Keeping the
composition here lets the main process and opt-in isolated workers share the
same user-controlled performance defaults without importing Qt.
"""

from __future__ import annotations

from .models import AppSettings

BASE_CHROMIUM_FLAGS: tuple[str, ...] = (
    # Per-account QWebEngineProfile isolation is more important than
    # --process-per-site (which v1.6.2 enabled and which weakens it).
    "--disable-dev-shm-usage",
    "--disable-background-networking",
    "--disable-breakpad",
    "--disable-crash-reporter",
    # QUIC and GPU acceleration are disabled by default at the user's request.
    "--disable-quic",
    "--disable-gpu",
)

BACKGROUND_ACTIVITY_FLAGS: tuple[str, ...] = (
    # WhatsApp Web is a long-lived application. Keep inactive account pages
    # from being timer-throttled or renderer-backgrounded by Chromium.
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
)


def is_normal_render_termination(page_type, status) -> bool:
    """Return whether a QtWebEngine termination status is normal.

    PyQt6 exposes termination statuses as a nested ``enum.Enum`` (whose
    members are not directly convertible with ``int()``), while older/other
    bindings may expose integer constants. Compare the underlying values.
    """
    termination_enum = getattr(page_type, "RenderProcessTerminationStatus", None)
    normal = getattr(termination_enum, "NormalTerminationStatus", None)
    if normal is None:
        normal = getattr(page_type, "NormalTerminationStatus", 0)

    def value(item):
        return getattr(item, "value", item)

    try:
        return value(status) == value(normal)
    except (TypeError, ValueError):
        return False


def build_chromium_flags(
    settings: AppSettings | None = None,
    proxy_flag: str | None = None,
) -> tuple[str, ...]:
    """Return the app's Chromium flags for one process.

    ``js_memory_mb == 0`` leaves V8's old-space limit to Chromium's automatic
    management. A user-supplied ``QTWEBENGINE_CHROMIUM_FLAGS`` is handled by
    the caller and replaces this entire tuple.
    """
    current = settings or AppSettings()
    flags = list(BASE_CHROMIUM_FLAGS)
    js_memory = max(0, int(getattr(current, "js_memory_mb", 0)))
    if js_memory:
        flags.append(f"--js-flags=--max-old-space-size={js_memory}")
    if bool(getattr(current, "keep_background_pages_active", True)):
        flags.extend(BACKGROUND_ACTIVITY_FLAGS)
    if proxy_flag:
        flags.append(proxy_flag)
    return tuple(flags)
