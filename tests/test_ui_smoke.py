"""Offscreen UI smoke tests with an injected fake session provider.

No QtWebEngine import is needed: the main window talks to SessionManager via
a small interface (ADR-1).
"""

from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.config import ConfigStore
from whatsduo.core.notification_history import NotificationHistory, build_draft
from whatsduo.core.models import Account, AppSettings
from whatsduo.core.security import hash_pin
from whatsduo.ui.dialogs import NotificationCenterDialog, PreferencesDialog
from whatsduo.ui.main_window import MainWindow


class FakeProfile:
    def __init__(self):
        self.cleared = 0

    def clearHttpCache(self):
        self.cleared += 1


class FakeSessionWidget(QWidget):
    def __init__(self, account):
        super().__init__()
        self.account = account
        self.profile = FakeProfile()
        self.is_loaded = False
        self.status = "suspended"
        self.last_active = 0.0


class FakeSessions(QObject):
    statusChanged = pyqtSignal(str, str)

    def __init__(self, registry):
        super().__init__()
        self.registry = registry
        self.sessions = {}
        self.active_id = None
        self.released = []

    def acquire(self, account_id):
        if account_id not in self.sessions:
            account = self.registry.get(account_id)
            self.sessions[account_id] = FakeSessionWidget(account or SimpleNamespace(id=account_id, name="?"))
        return self.sessions[account_id]

    def mark_active(self, account_id):
        self.active_id = account_id
        widget = self.sessions.get(account_id)
        if widget:
            widget.is_loaded = True
            widget.status = "ready"

    def status_map(self):
        return {aid: widget.status for aid, widget in self.sessions.items()}

    def reload(self, account_id):
        pass

    def free_inactive_memory(self):
        return 0

    def suspend_idle(self):
        return 0

    def release(self, account_id, purge=True):
        self.released.append((account_id, purge))
        self.sessions.pop(account_id, None)
        return True

    def release_all(self):
        self.sessions.clear()

    def clear_all_data(self):
        return 0

    def supports_page_search(self, account_id):
        return True

    def find_text(self, account_id, text, *, forward=True, case_sensitive=False, callback=None):
        self.find_calls = getattr(self, "find_calls", []) + [(account_id, text, forward, case_sensitive)]
        if callable(callback):
            callback(True)
        return True

    def clear_find(self, account_id):
        self.cleared_find = account_id


class FakeNotifications(QObject):
    openAccount = pyqtSignal(str)
    historyChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.history = NotificationHistory(limit=10)
        self.sound_tests = []

    def test_sound(self, path):
        self.sound_tests.append(path)
        return bool(path)

    def mark_history_read(self):
        self.history.mark_all_read()
        self.historyChanged.emit()

    def clear_history(self):
        self.history.clear()
        self.historyChanged.emit()

    def notify_reminder(self, account, reminder):
        self.reminders_fired = getattr(self, "reminders_fired", []) + [(account.id, reminder)]
        self.history.add(build_draft(account, AppSettings(), "Reminder", "note"), ts=1)
        return None


class FakeTray(QObject):
    openRequested = pyqtSignal()
    quitRequested = pyqtSignal()
    accountRequested = pyqtSignal(str)
    focusToggled = pyqtSignal()
    centerRequested = pyqtSignal()
    lockRequested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.focus_checked = False
        self.unread = 0
        self.rebuilds = 0

    def rebuild_accounts(self, accounts, statuses=None):
        self.rebuilds += 1

    def set_focus_checked(self, checked):
        self.focus_checked = checked

    def set_unread(self, count):
        self.unread = count


class FakeDownloads(QObject):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.items = []

    def clear_finished(self):
        pass


@pytest.fixture
def window(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    registry = AccountRegistry(store, config)
    sessions = FakeSessions(registry)
    notifications = FakeNotifications()
    tray = FakeTray()
    downloads = FakeDownloads()
    win = MainWindow(
        config, store, registry, sessions, notifications,
        theme=None, autostart=None, tray=tray, downloads=downloads,
    )
    yield win, store, config, registry, sessions, notifications, tray
    win.close()


def test_window_constructs_with_one_account(window):
    win, store, config, registry, sessions, notifications, tray = window
    assert "WhatsDuo" in win.windowTitle()
    assert len(win.account_buttons) == 1
    assert sessions.active_id == config.accounts[0].id
    assert win.stack.count() >= 3  # placeholder + privacy page + session


def test_switch_add_remove_accounts(window):
    win, store, config, registry, sessions, notifications, tray = window
    second = registry.add("Work")
    win._rebuild_accounts()
    assert len(win.account_buttons) == 2
    win.switch_account(1)
    assert sessions.active_id == second.id
    assert win.account_buttons[1].isChecked()
    registry.remove(second.id)
    sessions.release(second.id)
    win._rebuild_accounts()
    win.switch_account(0)
    assert len(win.account_buttons) == 1
    assert sessions.active_id == config.accounts[0].id


def test_focus_toggle_persists(window):
    win, store, config, registry, sessions, notifications, tray = window
    win.toggle_focus()
    assert config.settings.focus_mode is True
    assert tray.focus_checked is True
    assert store.load().settings.focus_mode is True
    win.toggle_focus()
    assert config.settings.focus_mode is False


def test_lock_and_unlock(window):
    win, store, config, registry, sessions, notifications, tray = window
    config.pin = hash_pin("1234", iterations=1000)
    config.settings.lock_enabled = True
    win.show()  # a child widget is only visible when its parent window is
    win.lock()
    assert win.lock_overlay.isVisible() is True
    win.lock_overlay.input.setText("wrong")
    win.lock_overlay.try_unlock()
    assert win.lock_overlay.isVisible() is True
    win.lock_overlay.input.setText("1234")
    win.lock_overlay.try_unlock()
    assert win.lock_overlay.isVisible() is False
    assert win.stack.isVisible() is True


def test_privacy_mode_hides_content(window):
    win, store, config, registry, sessions, notifications, tray = window
    config.settings.privacy_mode = True
    win._apply_privacy_state()
    assert win.stack.currentWidget() is win.privacy_page
    win._disable_privacy()
    assert win.stack.currentWidget() is not win.privacy_page
    assert store.load().settings.privacy_mode is False


def test_preferences_save_updates_config(window):
    win, store, config, registry, sessions, notifications, tray = window
    dialog = PreferencesDialog(config, store, None, on_clear_data=lambda: None, parent=win)
    dialog.theme.setCurrentText("light")
    dialog.history_limit.setValue(42)
    dialog._save()
    assert config.settings.theme == "light"
    assert config.settings.notification_history_limit == 42
    reloaded = store.load()
    assert reloaded.settings.theme == "light"
    assert reloaded.settings.notification_history_limit == 42


def test_notification_center_shows_real_history(window):
    win, store, config, registry, sessions, notifications, tray = window
    account = config.accounts[0]
    notifications.history.add(build_draft(account, AppSettings(), "Alice", "Hello"), ts=1)
    dialog = NotificationCenterDialog(notifications, registry, win)
    assert dialog.list.count() == 1
    assert "Alice" in dialog.list.item(0).text()
    dialog._mark_read()
    assert notifications.history.unread() == 0
    dialog._clear()
    assert dialog.list.count() == 0


def test_detached_window_returns_session(window):
    win, store, config, registry, sessions, notifications, tray = window
    account_id = config.accounts[0].id
    win.detach_active()
    assert account_id in win.detached
    detached = win.detached[account_id]
    assert detached.windowTitle().endswith(config.accounts[0].name)
    detached.close()
    assert account_id not in win.detached
    assert account_id in win._stack_ids
    assert win.stack.currentWidget() is win.sessions.acquire(account_id)


def test_notification_action_switches_account(window):
    win, store, config, registry, sessions, notifications, tray = window
    second = registry.add("Work")
    win._rebuild_accounts()
    notifications.openAccount.emit(second.id)
    assert sessions.active_id == second.id


# -- Phase 2 ---------------------------------------------------------------
def test_find_bar_searches_via_session_manager(window):
    from PyQt6.QtWidgets import QApplication

    win, store, config, registry, sessions, notifications, tray = window
    win.show()
    win.open_find()
    assert win.find_bar.isVisible() is True
    win.find_bar.input.setText("invoice")
    assert sessions.find_calls[-1][1] == "invoice"
    assert win.find_bar.status.text() == "Match found"
    win.find_bar.find_previous()
    assert sessions.find_calls[-1][2] is False
    win.find_bar.close_bar()
    assert win.find_bar.isHidden() is True
    assert sessions.cleared_find == config.accounts[0].id
    QApplication.processEvents()


def test_find_bar_escape_shortcut_works_from_line_edit(window):
    win, store, config, registry, sessions, notifications, tray = window
    win.show()
    win.open_find()
    win.find_bar.input.setText("invoice")
    win.find_bar.input.setFocus()
    QTest.keyClick(win.find_bar.input, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert win.find_bar.isHidden() is True
    assert sessions.cleared_find == config.accounts[0].id


def test_templates_dialog_copies_to_clipboard(window):
    from PyQt6.QtWidgets import QApplication

    from whatsduo.ui.templates_dialog import TemplatesDialog

    win, store, config, registry, sessions, notifications, tray = window
    dialog = TemplatesDialog(win.templates, win.store.save, win)
    win.templates.add("Greeting", "Hello there")
    dialog.refresh()
    assert dialog.list.count() == 1
    dialog.list.setCurrentRow(0)
    dialog._copy_selected()
    clipboard = QApplication.clipboard()
    if clipboard is not None:
        assert clipboard.text() == "Hello there"
    win.store.save()
    assert store.load().templates[0].title == "Greeting"


def test_reminders_dialog_and_due_notification(window):
    from whatsduo.ui.reminders_dialog import RemindersDialog

    win, store, config, registry, sessions, notifications, tray = window
    account_id = config.accounts[0].id
    dialog = RemindersDialog(win.reminders, config.accounts, win.store.save, win)
    win.reminders.add(account_id, "Check support", 123456.0, note="Follow up")
    dialog.refresh()
    assert dialog.list.count() == 1
    dialog.list.setCurrentRow(0)
    dialog._mark_done()
    assert win.reminders.records[0].done is True
    assert store.load().reminders[0].title == "Check support"

    reminder = SimpleNamespace(account_id=account_id, title="Check support", note="Follow up")
    win._on_reminder_due(reminder)
    assert notifications.reminders_fired[0][0] == account_id


def test_notification_center_filters_and_copies(window):
    from PyQt6.QtWidgets import QApplication

    win, store, config, registry, sessions, notifications, tray = window
    first = config.accounts[0]
    second = registry.add("Work")
    win._rebuild_accounts()
    notifications.history.add(build_draft(first, AppSettings(), "Alice", "Invoice ready"), ts=1)
    notifications.history.add(build_draft(second, AppSettings(), "Bob", "Meeting"), ts=2)
    dialog = NotificationCenterDialog(notifications, registry, win)
    assert dialog.list.count() == 2
    dialog.search.setText("invoice")
    assert dialog.list.count() == 1
    dialog.search.setText("")
    dialog.account_filter.setCurrentIndex(2)  # All accounts + Work
    assert dialog.list.count() == 1
    dialog.account_filter.setCurrentIndex(0)
    dialog.unread_only.setChecked(True)
    assert dialog.list.count() == 2
    notifications.mark_history_read()
    assert dialog.list.count() == 0
    dialog.unread_only.setChecked(False)
    dialog.list.setCurrentRow(0)
    dialog._copy_selected()
    clipboard = QApplication.clipboard()
    if clipboard is not None:
        assert "Meeting" in clipboard.text()
