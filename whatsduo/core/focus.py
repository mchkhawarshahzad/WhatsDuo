"""Focus mode / quiet-hours evaluation (pure logic, no Qt)."""

from __future__ import annotations

import datetime as dt
from typing import Any


def _parse_hhmm(value: Any, default: str) -> tuple[int, int]:
    if not isinstance(value, str):
        value = default
    try:
        hours, minutes = value.strip().split(":", 1)
        h, m = int(hours), int(minutes)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except (ValueError, TypeError):
        pass
    return _parse_hhmm(default, "00:00") if default != "00:00" else (0, 0)


def is_quiet_now(schedule: dict[str, Any], now: dt.datetime | None = None) -> bool:
    """Return True when ``now`` falls in the configured quiet window.

    ``days`` uses Python weekday numbering (0=Monday … 6=Sunday) and supports
    windows that cross midnight, e.g. 22:00–07:00.
    """
    if not isinstance(schedule, dict) or not schedule.get("enabled"):
        return False
    now = now or dt.datetime.now()
    start_h, start_m = _parse_hhmm(schedule.get("start"), "22:00")
    end_h, end_m = _parse_hhmm(schedule.get("end"), "07:00")
    start = start_h * 60 + start_m
    end = end_h * 60 + end_m
    current = now.hour * 60 + now.minute
    raw_days = schedule.get("days")
    days = {int(d) for d in raw_days if isinstance(d, int) and 0 <= d <= 6} if isinstance(raw_days, list) else set(range(7))

    if start == end:
        return False  # zero-length window: never suppress
    if start < end:
        in_window = start <= current < end
        return in_window and now.weekday() in days
    # Overnight: active from `start` on the configured day until `end` the
    # following morning, so before `end` we must check yesterday's day flag.
    if current >= start:
        return now.weekday() in days
    if current < end:
        return (now.weekday() - 1) % 7 in days
    return False


def notifications_suppressed(settings: Any, now: dt.datetime | None = None) -> bool:
    """Manual focus toggle OR a scheduled quiet window suppresses delivery."""
    manual = bool(getattr(settings, "focus_mode", False))
    scheduled = is_quiet_now(getattr(settings, "focus_schedule", {}) or {}, now)
    return manual or scheduled
