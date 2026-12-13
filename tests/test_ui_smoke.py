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
from PyQt6.QtGui import QAction, QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMenu, QMenuBar, QPushButton,
    QScrollArea, QStatusBar, QVBoxLayout, QWidget,
)

from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.config import ConfigStore
from whatsduo.core.notification_history import NotificationHistory, build_draft
from whatsduo.core.models import Account, AppSettings
from whatsduo.core.security import hash_pin
from whatsduo.ui.dialogs import (
    AccountDialog, DownloadCard, DownloadsDialog, NotificationCenterDialog,
    PreferencesDialog,
)
from whatsduo.ui.main_window import MainWindow
from whatsduo.ui.security_dialog import PassphraseDialog, SecurityDialog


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

    def secure_clear_all_data(self):
        self.secure_wipe_calls = getattr(self, "secure_wipe_calls", 0) + 1
        return {
            "accounts": 1, "files": 2, "overwritten": 2, "skipped_large": 0,
            "directories": 1, "bytes_overwritten": 512, "errors": [],
        }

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

    def __init__(self, store=None):
        super().__init__()
        self.store = store
        self.history = NotificationHistory(limit=10)
        self.sound_tests = []
        self.test_notifications = 0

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

    def notify_test(self):
        self.test_notifications += 1
        return True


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
    notifications = FakeNotifications(store)
    tray = FakeTray()
    downloads = FakeDownloads()
    win = MainWindow(
        config, store, registry, sessions, notifications,
        theme=None, autostart=None, tray=tray, downloads=downloads,
    )
    yield win, store, config, registry, sessions, notifications, tray
    win.close()


def _navbar_action_texts(win):
    return [
        action.text() for action in win.findChildren(QAction)
        if action.text() and not action.text().startswith("&")
    ]


def test_window_constructs_with_one_account(window):
    win, store, config, registry, sessions, notifications, tray = window
    assert "WhatsDuo" in win.windowTitle()
    assert len(win.account_buttons) == 1
    assert sessions.active_id == config.accounts[0].id
    assert win.stack.count() >= 3  # placeholder + privacy page + session


def test_window_uses_top_navbar_instead_of_sidebar(window):
    win, store, config, registry, sessions, notifications, tray = window
    assert isinstance(win.central.layout(), QVBoxLayout)
    assert isinstance(win.navbar, QWidget)
    assert win.navbar.objectName() == "TopNavbar"
    assert win.sidebar is None
    assert win.findChild(QScrollArea, "Sidebar") is None
    assert isinstance(win.menu_bar, QMenuBar)
    menu_titles = [
        menu.title().replace("&", "")
        for menu in win.menu_bar.findChildren(QMenu)
        if menu.title()
    ]
    assert menu_titles == [
        "Accounts", "Chat", "Workspaces", "Switch workspace", "Command Center",
        "Tools", "View", "Settings", "Help",
    ]
    assert isinstance(win.account_layout, QHBoxLayout)
    assert win.account_scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert win.toggle_btn.toolTip().startswith("Hide / show navigation bar")
    assert win.findChild(QStatusBar) is None
    assert not hasattr(win, "status_label")
    assert not hasattr(win, "navbar_hint")


def test_status_messages_do_not_create_a_status_bar(window):
    win, *_ = window
    win._set_status("Saved")
    assert win.status_message == "Saved"
    assert win.findChild(QStatusBar) is None


def test_navbar_toggle_collapses_menu_and_account_rows(window):
    win, store, config, registry, sessions, notifications, tray = window
    assert not win.menu_bar.isHidden()
    assert not win.navbar_content.isHidden()
    win.toggle_navbar()
    assert win.menu_bar.isHidden()
    assert win.navbar_content.isHidden()
    assert win.toggle_btn.text() == "▼"
    assert not win.toggle_btn.isHidden()
    win.toggle_sidebar()  # compatibility alias
    assert not win.menu_bar.isHidden()
    assert not win.navbar_content.isHidden()
    assert win.toggle_btn.text() == "▲"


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
    assert "ON" in win.focus_button.text()
    assert tray.focus_checked is True
    assert store.load().settings.focus_mode is True
    win.toggle_focus()
    assert config.settings.focus_mode is False
    assert win.focus_button.text() == "Focus mode"


def test_lock_and_unlock(window):
    win, store, config, registry, sessions, notifications, tray = window
    config.pin = hash_pin("1234", iterations=1000)
    config.settings.lock_enabled = True
    win.show()  # a child widget is only visible when its parent window is
    win.lock()
    assert win.lock_overlay.isVisible() is True
    assert win.findChild(QStatusBar) is None
    win.lock_overlay.input.setText("wrong")
    win.lock_overlay.try_unlock()
    assert win.lock_overlay.isVisible() is True
    win.lock_overlay.input.setText("1234")
    win.lock_overlay.try_unlock()
    assert win.lock_overlay.isVisible() is False
    assert win.stack.isVisible() is True
    assert win.findChild(QStatusBar) is None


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
    dialog.js_memory.setValue(1024)
    dialog.keep_background.setChecked(False)
    dialog._save()
    assert config.settings.theme == "light"
    assert config.settings.notification_history_limit == 42
    assert config.settings.js_memory_mb == 1024
    assert config.settings.keep_background_pages_active is False
    assert dialog.change_report["chromium_changed"] is True
    assert dialog.change_report["restart_required"] is True
    reloaded = store.load()
    assert reloaded.settings.theme == "light"
    assert reloaded.settings.js_memory_mb == 1024
    assert reloaded.settings.keep_background_pages_active is False
    assert reloaded.settings.notification_history_limit == 42


def test_shortcuts_tab_labels_toggle_navigation_bar(window):
    win, store, config, registry, sessions, notifications, tray = window
    dialog = PreferencesDialog(config, store, None, on_clear_data=lambda: None, parent=win)
    labels = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Toggle navigation bar" in labels
    assert "Toggle Sidebar" not in labels
    dialog.close()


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


# -- Phase 3 ---------------------------------------------------------------
def test_main_window_exposes_ai_tools_and_rebuilds_assistant(window, monkeypatch):
    win, store, config, registry, sessions, notifications, tray = window
    import whatsduo.ui.main_window as main_window_module

    assert config.settings.shortcuts["ai_tools"] == "Ctrl+Shift+A"
    assert "AI text tools" in _navbar_action_texts(win)

    calls = {}

    class FakeAIDialog:
        def __init__(self, settings, assistant, on_change=None, parent=None):
            calls.update(
                settings=settings, assistant=assistant,
                on_change=on_change, parent=parent,
            )

        def exec(self):
            return 0

    monkeypatch.setattr(main_window_module, "AIDialog", FakeAIDialog)
    win.open_ai_tools()
    assert calls["settings"] is config.settings
    assert calls["assistant"] is win.ai_assistant
    assert callable(calls["on_change"])
    assert calls["parent"] is win

    class FakePreferencesDialog:
        class DialogCode:
            Accepted = 1

        def __init__(self, *args, **kwargs):
            self.change_report = {"ai_changed": True}

        def exec(self):
            return 1

    old_assistant = win.ai_assistant
    monkeypatch.setattr(main_window_module, "PreferencesDialog", FakePreferencesDialog)
    win.open_preferences()
    assert win.ai_assistant is not old_assistant


def test_preferences_ai_tab_saves_only_non_secret_settings(window):
    win, store, config, registry, sessions, notifications, tray = window
    dialog = PreferencesDialog(config, store, None, on_clear_data=lambda: None, parent=win)
    index = dialog.ai_provider.findData("openai_compatible")
    assert index >= 0
    dialog.ai_provider.setCurrentIndex(index)
    dialog.ai_endpoint.setText("https://ai.example.com/v1")
    dialog.ai_model.setText("model-x")
    dialog.ai_target_language.setText("French")
    dialog._save()
    assert config.settings.ai_provider == "openai_compatible"
    assert config.settings.ai_endpoint == "https://ai.example.com/v1"
    assert config.settings.ai_model == "model-x"
    assert config.settings.ai_target_language == "French"
    saved = store.path.read_text(encoding="utf-8")
    assert "ai_endpoint" in saved
    assert "api_key" not in saved
    assert dialog.change_report["ai_changed"] is True


def test_passphrase_dialog_validation():
    from PyQt6.QtWidgets import QDialog

    dialog = PassphraseDialog(confirm=True)
    dialog.first.setText("short")
    dialog.second.setText("short")
    dialog._accept()
    assert dialog.result() != QDialog.DialogCode.Accepted

    dialog.first.setText("long enough passphrase")
    dialog.second.setText("mismatch")
    dialog._accept()
    assert dialog.result() != QDialog.DialogCode.Accepted

    dialog.second.setText("long enough passphrase")
    dialog._accept()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.passphrase() == "long enough passphrase"


def test_security_dialog_permission_audit(window):
    win, store, config, registry, sessions, notifications, tray = window
    first = config.accounts[0]
    first.set_permission("MediaAudioCapture", "allow")
    second = registry.add("Work")
    second.set_permission("ClipboardReadWrite", "deny")
    store.save()

    changes: list[str] = []
    dialog = SecurityDialog(
        config, store, registry,
        on_create_backup=lambda path, pw: {},
        on_restore_backup=lambda path, pw: {},
        on_secure_clear_data=lambda: {},
        on_permission_change=lambda: changes.append("changed"),
        parent=win,
    )
    assert dialog.audit_table.rowCount() == 2
    assert dialog.audit_summary.text().endswith("2")

    key = dialog.audit_row_keys[0]
    dialog.audit_combos[key].setCurrentText("deny")
    dialog._apply_permissions()
    assert first.permission_for(key[1]) == "deny"
    assert changes == ["changed"]

    dialog._revoke_all()
    assert first.permission_policy == {}
    assert second.permission_policy == {}
    assert dialog.audit_table.rowCount() == 0
    assert dialog.audit_summary.text().endswith("0")
    assert not dialog.revoke_all.isEnabled()
    dialog.close()


def test_main_window_backup_restore_and_secure_wipe(window, tmp_path):
    win, store, config, registry, sessions, notifications, tray = window
    passphrase = "correct horse battery staple"
    path = tmp_path / "config.whatsduobak"

    config.settings.theme = "dark"
    config.accounts[0].name = "Renamed account"
    win.templates.add("Greeting", "Hello there")
    meta = win.create_backup(path, passphrase)
    assert path.is_file() and meta["cipher"] == "AES-256-GCM"

    config.settings.theme = "light"
    config.accounts[0].name = "Changed account"
    win.templates.clear()
    win.restore_backup(path, passphrase)

    assert config.settings.theme == "dark"
    assert config.accounts[0].name == "Renamed account"
    assert [t.title for t in config.templates] == ["Greeting"]
    assert store.load().settings.theme == "dark"
    assert sessions.active_id == config.accounts[0].id
    assert list(win._stack_widgets) == [config.accounts[0].id]

    report = win.secure_clear_session_data()
    assert sessions.secure_wipe_calls == 1
    assert report["overwritten"] == 2
    assert "Secure wipe complete" in win.status_message
    QApplication.processEvents()


def test_security_dialog_file_flows(window, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QDialog, QFileDialog, QMessageBox

    import whatsduo.ui.security_dialog as security_dialog

    win, store, config, registry, sessions, notifications, tray = window
    calls: list[tuple] = []
    passphrase = "correct horse battery staple"
    dialog = SecurityDialog(
        config, store, registry,
        on_create_backup=lambda path, pw: calls.append(("create", path, pw)) or {"size": 10, "kdf_iterations": 600000},
        on_restore_backup=lambda path, pw: calls.append(("restore", path, pw)) or {},
        on_secure_clear_data=lambda: calls.append(("wipe",)) or {"accounts": 1, "overwritten": 2, "skipped_large": 0, "directories": 1, "errors": []},
        on_permission_change=lambda: calls.append(("permission",)),
        parent=win,
    )
    path = tmp_path / "flow.whatsduobak"
    monkeypatch.setattr(security_dialog.QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(security_dialog.QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(security_dialog.QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(security_dialog.QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(security_dialog.QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(security_dialog.QMessageBox, "critical", lambda *a, **k: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(security_dialog.PassphraseDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(security_dialog.PassphraseDialog, "passphrase", lambda self: passphrase)

    dialog._create_backup()
    assert calls[-1][0] == "create"
    assert calls[-1][1].name.endswith(".whatsduobak")
    assert calls[-1][2] == passphrase
    assert "Created" in dialog.security_status.text()

    dialog._restore_backup()
    assert calls[-1][0] == "restore"
    assert calls[-1][2] == passphrase

    dialog._secure_wipe()
    assert calls[-1][0] == "wipe"
    assert "Wiped" in dialog.security_status.text()
    dialog.close()


# -- Phase 4b --------------------------------------------------------------
def test_phase4b_top_navbar_actions_are_exposed(window):
    win, store, config, *_rest = window
    labels = _navbar_action_texts(win)
    assert "Isolated processes" in labels
    assert "Matrix API prototype" in labels
    assert win.nav_actions["Isolated processes"] in win.nav_menus["tools"].actions()
    assert config.settings.shortcuts["process_workspace"] == "Ctrl+Shift+P"


def test_isolated_workspace_requires_opt_in_and_can_be_reopened(window, monkeypatch):
    win, store, config, *_rest = window
    notices = []
    monkeypatch.setattr(
        "whatsduo.ui.main_window.QMessageBox.information",
        lambda *args, **kwargs: notices.append(args),
    )
    win.open_isolated_workspace()
    assert len(notices) == 1
    assert win._isolated_workspace is None

    config.settings.process_isolation_enabled = True
    win.open_isolated_workspace()
    workspace = win._isolated_workspace
    assert workspace is not None
    assert workspace.plans()
    win.open_isolated_workspace()
    assert win._isolated_workspace is workspace
    workspace.close()
    win._isolated_workspace = None


def test_matrix_prototype_dialog_is_wired_to_secret_store_and_config(window, monkeypatch):
    win, store, config, *_rest = window
    import whatsduo.ui.main_window as main_window_module

    calls = {}

    class FakeMatrixDialog:
        def __init__(self, settings, secret_store=None, on_change=None, parent=None):
            calls.update(
                settings=settings, secret_store=secret_store,
                on_change=on_change, parent=parent,
            )

        def exec(self):
            return 0

    monkeypatch.setattr(main_window_module, "MatrixDialog", FakeMatrixDialog)
    win.open_matrix_prototype()
    assert calls["settings"] is config.settings
    assert calls["secret_store"] is win.secret_store
    assert calls["on_change"] == store.save
    assert calls["parent"] is win


def test_preferences_can_enable_isolated_workspace_and_create_profiles(window, tmp_path):
    win, store, config, *_rest = window
    dialog = PreferencesDialog(config, store, None, on_clear_data=lambda: None, parent=win)
    assert dialog.isolation_enabled.isChecked() is False
    dialog.isolation_enabled.setChecked(True)
    dialog._save()
    assert config.settings.process_isolation_enabled is True
    assert store.load().settings.process_isolation_enabled is True
    assert store.isolated_session_dir(config.accounts[0].id).is_dir()
    assert dialog.change_report["isolation_changed"] is True


def test_account_dialog_proxy_is_exposed_only_when_isolation_is_enabled(window):
    win, store, config, registry, *_rest = window
    account = config.accounts[0]

    disabled = AccountDialog(account, isolation_enabled=False, parent=win)
    assert "proxy" not in disabled.values()
    disabled.close()

    enabled = AccountDialog(account, isolation_enabled=True, parent=win)
    enabled.proxy_type.setCurrentText("http")
    enabled.proxy_host.setText("proxy.example.org")
    enabled.proxy_port.setValue(8080)
    values = enabled.values()
    assert values["proxy"].chromium_flag() == "--proxy-server=http://proxy.example.org:8080"
    name = values.pop("name")
    registry.update(account.id, **values)
    restored = store.load().accounts[0]
    assert restored.proxy.type == "http"
    assert restored.proxy.host == "proxy.example.org"
    assert "password" not in restored.to_dict()["proxy"]
    assert name == account.name
    enabled.close()


# -- Phase 5a --------------------------------------------------------------
def test_phase5a_top_navbar_actions_shortcut_and_dialog_wiring(window, monkeypatch):
    win, store, config, *_rest = window
    import whatsduo.ui.main_window as main_window_module

    labels = _navbar_action_texts(win)
    assert "Plugins & themes" in labels
    assert "Check for updates" in labels
    assert win.nav_actions["Plugins & themes"] in win.nav_menus["settings"].actions()
    assert config.settings.shortcuts["plugins"] == "Ctrl+Shift+E"

    calls = []

    class FakePluginDialog:
        def __init__(self, manager, theme, parent):
            calls.append(("plugins", manager, theme, parent))

        def exec(self):
            return 0

    class FakeUpdateDialog:
        def __init__(self, settings, trusted, on_change=None, parent=None, **kwargs):
            calls.append(("updates", settings, trusted, on_change, parent, kwargs))

        def exec(self):
            return 0

    monkeypatch.setattr(main_window_module, "PluginDialog", FakePluginDialog)
    monkeypatch.setattr(main_window_module, "UpdateDialog", FakeUpdateDialog)
    win.open_plugins()
    assert calls[-1][0] == "plugins"
    assert calls[-1][1] is win.plugin_manager
    assert calls[-1][3] is win
    win.open_updates()
    assert calls[-1][0] == "updates"
    assert calls[-1][1] is config.settings
    assert calls[-1][3] == store.save
    assert calls[-1][4] is win
    # Phase 3: the official source needs no URL, but a metadata cache is wired.
    assert calls[-1][5]["cache_path"] == store.root / "update-cache.json"

    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QKeyEvent

    win.show()
    QApplication.processEvents()
    key_event = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_E,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    assert win.eventFilter(win, key_event) is True
    assert calls[-1][0] == "plugins"


def test_phase5a_panels_render_as_plain_text_and_theme_changes_clear_overlay(window, monkeypatch):
    win, store, config, *_rest = window
    import whatsduo.ui.main_window as main_window_module

    class FakePluginManager:
        def __init__(self):
            self.cleared = 0

        def panels(self):
            return [{"id": "p1", "title": "Panel", "text": "<b>plain</b>"}]

        def active_theme_tokens(self):
            return None

        def clear_theme(self):
            self.cleared += 1

    fake = FakePluginManager()
    win.plugin_manager = fake
    win.refresh_plugin_panels()
    assert not win.plugin_panel_row.isHidden()
    assert isinstance(win.plugin_panel_layout, QHBoxLayout)
    labels = [
        label for label in win.findChildren(QLabel)
        if label.text() == "Panel\n<b>plain</b>"
    ]
    assert labels
    assert labels[0].textFormat() == Qt.TextFormat.PlainText
    assert any(label.text() == "Signed plugin panels" for label in win.findChildren(QLabel))

    class FakePreferencesDialog:
        class DialogCode:
            Accepted = 1

        def __init__(self, *args, **kwargs):
            self.change_report = {"theme_changed": True}

        def exec(self):
            return 1

    monkeypatch.setattr(main_window_module, "PreferencesDialog", FakePreferencesDialog)
    win.open_preferences()
    assert fake.cleared == 1


def test_notification_center_focus_banner_and_test_notification(window):
    win, store, config, registry, sessions, notifications, tray = window
    config.settings.focus_mode = True
    dialog = NotificationCenterDialog(
        notifications,
        registry,
        win,
        on_disable_focus=lambda: setattr(config.settings, "focus_mode", False),
    )
    assert "Focus mode is ON" in dialog.status_label.text()
    assert dialog.focus_button.isHidden() is False
    assert dialog.test_button.isHidden() is False

    dialog.focus_button.click()
    assert config.settings.focus_mode is False
    assert dialog.focus_button.isHidden() is True
    dialog.test_button.click()
    assert notifications.test_notifications == 1


def test_download_manager_shows_file_cards_thumbnails_and_filters(window, tmp_path):
    from whatsduo.desktop.downloads import DownloadItem, DownloadManager

    win, store, config, registry, sessions, notifications, tray = window
    image_path = tmp_path / "photo.png"
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("#25d366"))
    assert image.save(str(image_path)) is True
    text_path = tmp_path / "notes.txt"
    text_path.write_text("hello", encoding="utf-8")

    manager = DownloadManager()
    manager.items.append(DownloadItem(
        request=SimpleNamespace(), filename=image_path.name,
        directory=str(tmp_path), received=64, total=64,
        state="DownloadCompleted",
    ))
    manager.items.append(DownloadItem(
        request=SimpleNamespace(), filename=text_path.name,
        directory=str(tmp_path), received=5, total=5,
        state="DownloadCompleted",
    ))
    dialog = DownloadsDialog(manager, win)
    assert dialog.list.count() == 2
    first_card = dialog.list.itemWidget(dialog.list.item(0))
    second_card = dialog.list.itemWidget(dialog.list.item(1))
    assert isinstance(first_card, DownloadCard)
    assert isinstance(second_card, DownloadCard)
    from whatsduo.ui.dialogs import _text_preview_icon

    assert first_card.preview.pixmap().isNull() is False
    assert second_card.preview.pixmap().isNull() is False
    assert _text_preview_icon(str(text_path)).isNull() is False
    assert dialog.cancel_button.isEnabled() is False
    assert dialog.open_file_button.isEnabled() is True
    assert first_card.property("selected") == "true"
    dialog.list.setCurrentRow(1)
    assert first_card.property("selected") == "false"
    assert second_card.property("selected") == "true"

    dialog.search.setText("notes")
    assert dialog.list.count() == 1
    dialog.search.setText("")
    dialog.filter.setCurrentIndex(1)  # Active
    assert dialog.list.count() == 0
    dialog.filter.setCurrentIndex(2)  # Finished
    assert dialog.list.count() == 2
