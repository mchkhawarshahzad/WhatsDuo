import datetime as dt

from whatsduo.core.focus import is_quiet_now, notifications_suppressed


class Settings:
    def __init__(self, focus_mode=False, schedule=None):
        self.focus_mode = focus_mode
        self.focus_schedule = schedule or {}


SCHEDULE = {
    "enabled": True,
    "start": "22:00",
    "end": "07:00",
    "days": [0, 1, 2, 3, 4],  # Mon-Fri
}


def test_overnight_window_active_late_evening():
    # Monday 23:30
    now = dt.datetime(2026, 12, 7, 23, 30)
    assert is_quiet_now(SCHEDULE, now) is True


def test_overnight_window_active_early_morning_uses_previous_day():
    # Tuesday 06:00 → still within Monday night's window
    assert is_quiet_now(SCHEDULE, dt.datetime(2026, 12, 8, 6, 0)) is True
    # Saturday 06:00 → Friday night (Friday is enabled) also active
    assert is_quiet_now(SCHEDULE, dt.datetime(2026, 12, 12, 6, 0)) is True
    # Sunday 06:00 → Saturday night is not enabled
    assert is_quiet_now(SCHEDULE, dt.datetime(2026, 12, 13, 6, 0)) is False


def test_window_inactive_during_day_and_on_disabled_days():
    assert is_quiet_now(SCHEDULE, dt.datetime(2026, 12, 7, 12, 0)) is False
    assert is_quiet_now(SCHEDULE, dt.datetime(2026, 12, 12, 23, 30)) is False  # Saturday


def test_disabled_and_zero_length_schedule():
    assert is_quiet_now({"enabled": False, **{k: v for k, v in SCHEDULE.items() if k != "enabled"}}) is False
    assert is_quiet_now({"enabled": True, "start": "08:00", "end": "08:00", "days": list(range(7))},
                        dt.datetime(2026, 12, 7, 8, 0)) is False


def test_daytime_window():
    schedule = {"enabled": True, "start": "13:00", "end": "14:00", "days": [0]}
    assert is_quiet_now(schedule, dt.datetime(2026, 12, 7, 13, 30)) is True
    assert is_quiet_now(schedule, dt.datetime(2026, 12, 7, 14, 0)) is False
    assert is_quiet_now(schedule, dt.datetime(2026, 12, 8, 13, 30)) is False


def test_manual_focus_or_schedule_suppresses():
    assert notifications_suppressed(Settings(focus_mode=True)) is True
    assert notifications_suppressed(Settings(schedule=SCHEDULE), dt.datetime(2026, 12, 7, 23, 0)) is True
    assert notifications_suppressed(Settings(), dt.datetime(2026, 12, 7, 12, 0)) is False
