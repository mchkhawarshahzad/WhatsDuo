import os
from pathlib import Path
from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from whatsduo import APP_ID
from whatsduo.core.models import Account, AppSettings
from whatsduo.core.notification_history import NotificationHistory, build_draft
from whatsduo.desktop.autostart import AutostartManager


def test_autostart_enable_disable_is_real_and_opt_in(qapp, tmp_path):
    manager = AutostartManager(tmp_path / "config", exec_command="whatsduo")
    assert manager.is_enabled() is False
    assert manager.set_enabled(True) is True
    assert manager.path.is_file()
    contents = manager.path.read_text(encoding="utf-8")
    assert "Exec=whatsduo" in contents
    assert "Hidden=true" not in contents
    assert manager.is_enabled() is True
    if os.name != "nt":
        assert (manager.path.stat().st_mode & 0o777) == 0o644
    assert manager.set_enabled(False) is True
    assert not manager.path.exists()
    assert manager.is_enabled() is False
    assert manager.path.name == "org.whatsduo.WhatsDuo.desktop"


def test_theme_tokens_and_manual_override(qapp):
    from whatsduo.desktop.theme import DARK, LIGHT, ThemeManager

    theme = ThemeManager(AppSettings(theme="light"))
    assert theme.apply()["bg"] == LIGHT["bg"]
    theme.settings.theme = "dark"
    assert theme.apply()["bg"] == DARK["bg"]
    sheet = theme.stylesheet(theme.tokens)
    assert sheet.strip().startswith("QMainWindow")
    assert "QWidget#TopNavbar" in sheet
    assert "QMenuBar" in sheet
    assert "QStatusBar" not in sheet
    assert "#Sidebar" not in sheet
    assert "#NotificationStatus" in sheet
    assert "#DownloadCard" in sheet
    assert "QProgressBar" in sheet


def test_sound_player_handles_missing_backend_and_file(qapp, tmp_path):
    from whatsduo.desktop.sounds import SoundPlayer

    player = SoundPlayer()
    assert player.play("") is False
    assert player.play(str(tmp_path / "missing.wav")) is False
    assert player.last_path == ""


def test_dbus_service_callbacks_and_graceful_no_bus(qapp):
    from whatsduo.desktop.dbus_service import AppDBusService

    calls = []
    service = AppDBusService({"show": lambda: calls.append("show")})
    service._call("show")
    assert calls == ["show"]
    service._call("missing")  # must not raise
    assert isinstance(service.register(), bool)


def test_notification_backend_without_session_bus(qapp):
    from whatsduo.core.notification_delivery import NotificationDeliveryResult
    from whatsduo.desktop.notifications import DBusNotificationBackend

    backend = DBusNotificationBackend()
    assert isinstance(backend.available(), bool)
    if not backend.available():
        draft = build_draft(Account("a", "Work"), AppSettings(), "Alice", "Hello")
        result = backend.notify(draft, ["default", "Open chat"])
        # A missing session bus or notification daemon must be reported as a
        # structured result with an actionable reason, not a bare 0.
        assert isinstance(result, NotificationDeliveryResult)
        assert result.delivered is False
        assert result.delivered_via == "none"
        assert result.reason
        assert result.may_fallback is True


def test_notification_identity_hints_match_installed_desktop_entry(qapp):
    from whatsduo.desktop.notifications import fallback_notify_args, notification_hints

    draft = build_draft(Account("a", "Work"), AppSettings(), "Alice", "Hello")
    hints = notification_hints(draft)
    assert hints["desktop-entry"] == APP_ID
    assert f"--hint=STRING:desktop-entry:{APP_ID}" in fallback_notify_args(draft)
    assert draft.summary in fallback_notify_args(draft)


def test_test_notification_bypasses_focus_mode(qapp, tmp_path, monkeypatch):
    from whatsduo.core.config import ConfigStore
    from whatsduo.desktop.notifications import NotificationService

    store = ConfigStore(tmp_path / "data")
    config = store.load()
    config.settings.focus_mode = True
    history = NotificationHistory(config.notification_history, 50)
    config.notification_history = history.records
    service = NotificationService(store, history)
    calls = []
    monkeypatch.setattr(service.backend, "notify", lambda *args, **kwargs: calls.append(args) or 7)

    assert service.notify_test() is True
    assert len(calls) == 1
    draft, actions, replace_id = calls[0][:3]
    assert draft.deliver is True
    assert "desktop notifications" in draft.summary.lower()
    assert actions == ["default", "Open WhatsDuo"]
    assert replace_id == 0
    assert history.records == []


def test_notification_service_records_local_reminder(qapp, tmp_path, monkeypatch):
    from whatsduo.core.config import ConfigStore
    from whatsduo.core.notification_history import NotificationHistory
    from whatsduo.desktop.notifications import NotificationService

    store = ConfigStore(tmp_path / "data")
    config = store.load()
    history = NotificationHistory(config.notification_history, 50)
    config.notification_history = history.records
    service = NotificationService(store, history)
    # Avoid requiring a live notification daemon in the test environment.
    monkeypatch.setattr(service.backend, "notify", lambda *args, **kwargs: 0)
    account = config.accounts[0]
    reminder = SimpleNamespace(title="Check support", note="Follow up", account_id=account.id)
    draft = service.notify_reminder(account, reminder)
    assert draft.deliver is True
    assert history.records[-1].title.startswith("[Personal] Reminder")
    assert history.records[-1].body == "Follow up"


def test_reminder_scheduler_fires_once_and_persists(qapp, tmp_path):
    from whatsduo.core.config import ConfigStore
    from whatsduo.core.reminders import ReminderStore
    from whatsduo.desktop.reminders import ReminderScheduler

    store = ConfigStore(tmp_path / "data")
    config = store.load()
    reminders = ReminderStore(config.reminders)
    config.reminders = reminders.records
    scheduler = ReminderScheduler(store, reminders, interval_ms=60_000)
    fired = []
    scheduler.reminderDue.connect(fired.append)
    reminder = reminders.add(config.accounts[0].id, "Check", 100.0)
    assert scheduler.check(now=100.0) == [reminder]
    assert fired == [reminder]
    assert reminder.done is True
    assert scheduler.check(now=200.0) == []
    assert store.load().reminders[0].done is True


def test_reminder_scheduler_repeats(qapp, tmp_path):
    from whatsduo.core.config import ConfigStore
    from whatsduo.core.reminders import ReminderStore
    from whatsduo.desktop.reminders import ReminderScheduler

    store = ConfigStore(tmp_path / "data")
    config = store.load()
    reminders = ReminderStore(config.reminders)
    config.reminders = reminders.records
    scheduler = ReminderScheduler(store, reminders, interval_ms=60_000)
    fired = []
    scheduler.reminderDue.connect(fired.append)
    reminder = reminders.add(config.accounts[0].id, "Standup", 100.0, repeat_minutes=15)
    assert len(scheduler.check(now=100.0)) == 1
    assert reminder.done is False
    assert reminder.due_ts == 100.0 + 15 * 60
    assert scheduler.check(now=1000.0) == [reminder]
    assert len(fired) == 2


def test_dbus_service_exposes_phase2_3_and_4a_methods(qapp):
    from whatsduo.desktop.dbus_service import AppDBusService

    service = AppDBusService({})
    signatures = [
        service.metaObject().method(i).methodSignature().data().decode()
        for i in range(service.metaObject().methodOffset(), service.metaObject().methodCount())
    ]
    for name in (
        "OpenTemplates()", "OpenReminders()", "FindInPage()",
        "OpenSecurity()", "OpenAITools()",
        "OpenIsolatedWorkspace()", "OpenMatrixPrototype()",
        "OpenPlugins()", "CheckForUpdates()",
        "OpenCommandPalette()", "OpenCommandCenter()", "OpenWorkspaces()",
        "SwitchWorkspace(QString)", "OpenNetworkIntelligence()",
        "OpenSessionRecovery()", "OpenPerformance()", "OpenAutomation()",
        "OpenHealthReport()", "OpenDataLifecycle()", "OpenSessionIntegrity()",
        "OpenConfigConformance()",
        "ResumeWorkspaceSchedule()",
    ):
        assert name in signatures


def test_download_manager_tracks_and_cancels(qapp):
    from whatsduo.desktop.downloads import DownloadManager

    class FakeRequest:
        def __init__(self):
            self.receivedBytesChanged = _Signal()
            self.totalBytesChanged = _Signal()
            self.stateChanged = _Signal()
            self.isFinishedChanged = _Signal()
            self.downloadFileNameChanged = _Signal()
            self.downloadDirectoryChanged = _Signal()
            self.cancelled = False

        def downloadFileName(self): return "file.txt"
        def downloadDirectory(self): return "/tmp"
        def receivedBytes(self): return 10
        def totalBytes(self): return 20
        def state(self): return "DownloadInProgress"
        def isPaused(self): return False
        def cancel(self): self.cancelled = True
        def pause(self): pass
        def resume(self): pass

    class _Signal:
        def connect(self, *_args): pass

    manager = DownloadManager()
    request = FakeRequest()
    item = manager.add(request)
    assert item.filename == "file.txt"
    assert item.path == "/tmp/file.txt"
    manager.cancel(item)
    assert request.cancelled is True
    manager.clear_finished()
    assert item in manager.items  # still in progress
