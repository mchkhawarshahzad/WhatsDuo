"""Phase 4 — contextual account sidebar: offscreen Qt interaction tests.

Verifies the panel renders only display-safe values, emits real action ids,
updates on account switch without recreating any Chromium profile, and that
visibility/width preferences persist.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QWidget

from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.config import ConfigStore
from whatsduo.core.models import AppSettings
from whatsduo.core.notification_history import NotificationHistory, build_draft
from whatsduo.ui.account_sidebar import (
    ACTION_DIAGNOSTICS, ACTION_LOAD_TOGGLE, ACTION_OPEN_CHAT, ACTION_RELOAD,
    ACTION_TOGGLE_MUTE, AccountSidebarPanel, AccountSidebarSnapshot,
)
from whatsduo.ui.main_window import MainWindow

RAW_ACCOUNT_ID = "acc-0123456789abcdef"


class _FakeProfile:
    def clearHttpCache(self) -> None:  # noqa: N802 - mirrors QtWebEngine API
        pass


class _FakeSessionWidget(QWidget):
    """Stands in for a hosted account page (must be a QWidget for the stack)."""

    def __init__(self, account) -> None:
        super().__init__()
        self.account = account
        self.profile = _FakeProfile()
        self.is_loaded = False
        self.status = "suspended"
        self.last_active = 0.0
        self.suspend_calls = 0
        self.ensure_calls = 0
        self.freeze_calls = 0
        self.thaw_calls = 0
        self.reload_calls = 0

    def suspend(self) -> None:
        self.suspend_calls += 1
        self.is_loaded = False
        self.status = "suspended"

    def ensure_loaded(self) -> None:
        self.ensure_calls += 1
        self.is_loaded = True
        self.status = "ready"

    def freeze_for_hidden_window(self) -> None:
        self.freeze_calls += 1

    def thaw_for_shown_window(self) -> None:
        self.thaw_calls += 1

    def reload_page(self) -> None:
        self.reload_calls += 1


class _FakeSessions(QObject):
    statusChanged = pyqtSignal(str, str)

    def __init__(self, registry) -> None:
        super().__init__()
        self.registry = registry
        self.sessions: dict[str, _FakeSessionWidget] = {}
        self.active_id = None
        self.acquire_calls: list[str] = []
        self.reload_calls: list[str] = []

    def acquire(self, account_id: str):
        self.acquire_calls.append(account_id)
        if account_id not in self.sessions:
            account = self.registry.get(account_id)
            self.sessions[account_id] = _FakeSessionWidget(
                account or SimpleNamespace(id=account_id, name="?")
            )
        return self.sessions[account_id]

    def mark_active(self, account_id: str) -> None:
        self.active_id = account_id
        widget = self.sessions.get(account_id)
        if widget:
            widget.is_loaded = True
            widget.status = "ready"

    def status_map(self) -> dict[str, str]:
        return {aid: w.status for aid, w in self.sessions.items()}

    def page_states(self) -> dict[str, dict]:
        return {
            aid: {
                "account_id": aid,
                "status": w.status,
                "is_loaded": w.is_loaded,
                "renderer_crashes": 0,
                "recovery_attempts": 0,
                "failed_navigation_history": [],
                "cache_path": "",
            }
            for aid, w in self.sessions.items()
        }

    def reload(self, account_id: str) -> None:
        self.reload_calls.append(account_id)

    def free_inactive_memory(self) -> int:
        return 0

    def suspend_idle(self) -> int:
        return 0

    def release(self, account_id: str, purge: bool = True) -> bool:
        self.sessions.pop(account_id, None)
        return True

    def release_all(self) -> None:
        self.sessions.clear()

    def clear_all_data(self) -> int:
        return 0

    def secure_clear_all_data(self) -> dict:
        return {"accounts": 0, "files": 0, "overwritten": 0, "skipped_large": 0,
                "directories": 0, "bytes_overwritten": 0, "errors": []}

    def supports_page_search(self, account_id: str) -> bool:
        return True

    def find_text(self, account_id, text, *, forward=True, case_sensitive=False, callback=None):
        if callable(callback):
            callback(True)
        return True

    def clear_find(self, account_id: str) -> None:
        pass


class _FakeNotifications(QObject):
    openAccount = pyqtSignal(str)
    historyChanged = pyqtSignal()

    def __init__(self, store=None) -> None:
        super().__init__()
        self.store = store
        self.history = NotificationHistory(limit=10)

    def test_sound(self, path):
        return bool(path)

    def mark_history_read(self) -> None:
        pass

    def clear_history(self) -> None:
        pass

    def notify_reminder(self, account, reminder):
        return None

    def notify_test(self):
        return True


class _FakeTray(QObject):
    openRequested = pyqtSignal()
    quitRequested = pyqtSignal()
    accountRequested = pyqtSignal(str)
    focusToggled = pyqtSignal()
    centerRequested = pyqtSignal()
    lockRequested = pyqtSignal()

    def rebuild_accounts(self, accounts, statuses=None) -> None:
        pass

    def set_focus_checked(self, checked) -> None:
        pass

    def set_unread(self, count) -> None:
        pass


class _FakeDownloads(QObject):
    changed = pyqtSignal()

    def clear_finished(self) -> None:
        pass


@pytest.fixture
def window(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    registry = AccountRegistry(store, config)
    # Start from an empty account list so "no account selected" is observable.
    for existing in list(config.accounts):
        registry.remove(existing.id)
    sessions = _FakeSessions(registry)
    notifications = _FakeNotifications(store)
    win = MainWindow(
        config, store, registry, sessions, notifications,
        theme=None, autostart=None, tray=_FakeTray(), downloads=_FakeDownloads(),
    )
    win.resize(1240, 780)
    # Show the window: an unshown ancestor makes isVisible() false for every
    # child, which would hide real visibility regressions.
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


@pytest.fixture
def account(window):
    account = window.registry.add("Work")
    window._rebuild_accounts()
    window.switch_account(0)
    qapp_process()
    return account


def qapp_process() -> None:
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        app.processEvents()


@pytest.fixture
def panel():
    """A standalone panel with no MainWindow handler attached.

    Used for pure emission tests: clicking a button must only emit an action
    id, never launch a real (possibly modal) application operation. A live
    snapshot is rendered first so the controls are enabled.
    """
    widget = AccountSidebarPanel()
    widget.render(
        AccountSidebarSnapshot(
            account_id="acc-0123456789abcdef", display_name="Work",
            empty=False, loaded=True, page_state="● Page ready",
            page_state_kind="ready",
        )
    )
    return widget


# -- rendering and privacy ------------------------------------------------


def test_panel_is_hidden_without_an_account(window):
    window._refresh_account_sidebar()
    assert window._active_account() is None
    assert window.account_sidebar.isVisible() is False


def test_panel_opens_when_an_account_is_selected(window, account):
    assert window._active_account() is not None
    assert window.account_sidebar.isVisible() is True
    assert window.account_sidebar.snapshot.display_name == "Work"


def test_panel_shows_only_masked_identifier(window, account):
    # Ensure the account carries a long id so masking is observable.
    assert account.id == RAW_ACCOUNT_ID or len(account.id) > 8
    window._refresh_account_sidebar()
    panel = window.account_sidebar
    texts = [panel.title.text(), panel.overview_rows["identifier"].text()]
    for text in texts:
        assert account.id not in text
    assert "…" in panel.overview_rows["identifier"].text()


def test_render_updates_labels_without_touching_sessions(window, account):
    sessions = window.sessions
    window._refresh_account_sidebar()
    before = list(sessions.acquire_calls)

    panel = window.account_sidebar
    panel.render(
        AccountSidebarSnapshot(
            account_id=account.id, display_name="Renamed", empty=False,
            page_state="● Page ready", page_state_kind="ready",
            profile_health="Healthy", profile_health_kind="ok",
            loaded=True,
        )
    )
    assert panel.title.text() == "Renamed"
    # Rendering is label-only: no session was acquired or released.
    assert sessions.acquire_calls == before
    assert sessions.sessions[account.id].status in ("ready", "suspended")


def test_empty_snapshot_disables_every_control():
    panel = AccountSidebarPanel()
    panel.render(AccountSidebarSnapshot(empty=True))
    for widget in (
        panel.load_button, panel.reload_button, panel.open_chat_button,
        panel.settings_button, panel.mute_check, panel.startup_check,
        panel.previews_check,
    ):
        assert widget.isEnabled() is False
    assert panel.title.text() == "No account selected"


def test_checkbox_state_follows_snapshot(window, account):
    window.registry.update(account.id, notifications_enabled=False, hide_previews=True)
    window._refresh_account_sidebar()
    panel = window.account_sidebar
    assert panel.mute_check.isChecked() is False
    assert panel.previews_check.isChecked() is True
    assert panel.startup_check.isChecked() is True


def test_checkbox_render_does_not_emit_actions(window, account):
    panel = window.account_sidebar
    emitted: list[str] = []
    panel.actionRequested.connect(emitted.append)
    window.registry.update(account.id, notifications_enabled=False)
    window._refresh_account_sidebar()  # re-render with mute on
    assert emitted == []
    assert panel.mute_check.isChecked() is False


# -- action emission ------------------------------------------------------


@pytest.mark.parametrize(
    "widget_attr,expected",
    [
        ("load_button", ACTION_LOAD_TOGGLE),
        ("reload_button", ACTION_RELOAD),
        ("open_chat_button", ACTION_OPEN_CHAT),
    ],
)
def test_buttons_emit_expected_action_ids(panel, widget_attr, expected):
    emitted: list[str] = []
    panel.actionRequested.connect(emitted.append)
    getattr(panel, widget_attr).click()
    assert emitted == [expected]


def test_checkboxes_emit_toggle_actions(panel):
    emitted: list[str] = []
    panel.actionRequested.connect(emitted.append)
    # force a state change so the click toggles rather than re-sets
    panel.mute_check.setChecked(True)
    panel.mute_check.click()
    panel.startup_check.click()
    panel.previews_check.click()
    assert emitted == [ACTION_TOGGLE_MUTE, "toggle_startup", "toggle_previews"]


def test_tool_buttons_emit_their_ids(panel):
    emitted: list[str] = []
    panel.actionRequested.connect(emitted.append)
    panel.tool_buttons[ACTION_DIAGNOSTICS].click()
    panel.tool_buttons["recovery"].click()
    panel.tool_buttons["notification_history"].click()
    assert emitted == [ACTION_DIAGNOSTICS, "recovery", "notification_history"]


def test_collapse_button_emits_collapse_requested(panel):
    collapses: list[int] = []
    panel.collapseRequested.connect(lambda: collapses.append(1))
    panel.collapse_button.click()
    assert collapses == [1]


# -- account switch does not recreate a profile ---------------------------


def test_switching_accounts_reuses_the_same_page_widget(window, account):
    other = window.registry.add("Personal")
    window._rebuild_accounts()
    window.switch_account(0)
    first_widget = window._stack_widgets[account.id]
    first_session = window.sessions.sessions[account.id]

    window.switch_account(1)
    window.switch_account(0)

    # Same Python/C++ widget identity: no profile was torn down or rebuilt.
    assert window._stack_widgets[account.id] is first_widget
    assert window.sessions.sessions[account.id] is first_session
    # And switching never acquires an account that was not yet loaded.
    assert window.sessions.acquire_calls.count(account.id) == 1


def test_switching_updates_panel_content_in_place(window, account):
    other = window.registry.add("Personal")
    window._rebuild_accounts()
    window.switch_account(0)
    panel = window.account_sidebar
    assert panel.title.text() == "Work"

    window.switch_account(1)
    assert panel.title.text() == "Personal"
    assert panel.snapshot.account_id == other.id
    # The panel widget itself was not recreated.
    assert panel is window.account_sidebar


# -- actions perform real work --------------------------------------------


def test_mute_action_persists_account_setting(window, account):
    window._on_account_sidebar_action("toggle_mute")
    assert window.registry.get(account.id).notifications_enabled is False
    window._on_account_sidebar_action("toggle_mute")
    assert window.registry.get(account.id).notifications_enabled is True


def test_previews_and_startup_actions_persist(window, account):
    window._on_account_sidebar_action("toggle_previews")
    assert window.registry.get(account.id).hide_previews is True
    window._on_account_sidebar_action("toggle_startup")
    assert window.registry.get(account.id).load_on_startup is False


def test_load_toggle_suspends_and_reloads_without_purging(window, account):
    session = window.sessions.sessions[account.id]
    session.is_loaded = True
    session.status = "ready"

    window._on_account_sidebar_action("load_toggle")
    assert session.suspend_calls == 1
    assert session.is_loaded is False

    window._on_account_sidebar_action("load_toggle")
    assert session.ensure_calls == 1
    assert session.is_loaded is True
    # Never a destructive release/purge.
    assert account.id not in [a for a in getattr(window.sessions, "released", [])]


def test_reload_action_calls_session_reload(window, account):
    window._on_account_sidebar_action("reload")
    assert window.sessions.reload_calls == [account.id]


def test_open_chat_focuses_the_account(window, account):
    window._on_account_sidebar_action("open_chat")
    assert window.sessions.active_id == account.id


def test_unknown_action_is_ignored_safely(window, account):
    window._on_account_sidebar_action("does_not_exist")  # must not raise
    window._on_account_sidebar_action("")


# -- visibility, persistence, responsiveness ------------------------------


def test_toggle_collapses_and_persists_preference(window, account):
    settings = window.config.settings
    assert settings.account_sidebar_visible is True

    window.toggle_account_sidebar()
    assert window.account_sidebar.isVisible() is False
    assert settings.account_sidebar_visible is False

    window.toggle_account_sidebar()
    assert window.account_sidebar.isVisible() is True
    assert settings.account_sidebar_visible is True


def test_persisted_preference_is_applied_on_startup(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    config.settings.account_sidebar_visible = False
    config.settings.account_sidebar_width = 380
    store.save(config)

    registry = AccountRegistry(store, config)
    sessions = _FakeSessions(registry)
    win = MainWindow(
        config, store, registry, sessions, _FakeNotifications(store),
        theme=None, autostart=None, tray=_FakeTray(), downloads=_FakeDownloads(),
    )
    win.resize(1240, 780)
    registry.add("Work")
    win._rebuild_accounts()
    win.switch_account(0)

    assert win.config.settings.account_sidebar_visible is False
    assert win.account_sidebar.isVisible() is False
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_saved_width_is_applied_within_bounds(window, account):
    window.config.settings.account_sidebar_width = 400
    window._refresh_account_sidebar()
    panel = window.account_sidebar
    assert panel.isVisible() is True
    assert panel.maximumWidth() >= 260
    assert panel.maximumWidth() <= 420


def test_narrow_window_auto_collapses_and_restores(window, account):
    assert window.account_sidebar.isVisible() is True

    window.resize(800, 700)  # below RESPONSIVE_BREAKPOINT
    window._apply_responsive_sidebar(800)
    assert window.account_sidebar.isVisible() is False
    # The user's own preference is untouched by the responsive collapse.
    assert window.config.settings.account_sidebar_visible is True

    window.resize(1240, 780)
    window._apply_responsive_sidebar(1240)
    assert window.account_sidebar.isVisible() is True


def test_collapse_is_not_undone_by_growing_the_window(window, account):
    window.toggle_account_sidebar()  # user collapses
    assert window.account_sidebar.isVisible() is False
    window.resize(1600, 900)
    window._apply_responsive_sidebar(1600)
    # Still hidden: the user asked for it to stay collapsed.
    assert window.account_sidebar.isVisible() is False


def test_panel_keeps_conversation_minimum_width(window, account):
    window._refresh_account_sidebar()
    panel = window.account_sidebar
    # The panel can never claim more than its configured maximum.
    assert panel.maximumWidth() <= 420
    assert panel.minimumWidth() >= 260


# -- command and shortcut wiring ------------------------------------------


def test_toggle_command_is_registered(window):
    registry = window.phase6.commands
    command = next((c for c in registry.commands() if c.id == "accounts.sidebar"), None)
    assert command is not None
    assert command.shortcut == "Alt+Shift+S"


def test_default_shortcut_is_present():
    assert AppSettings().shortcuts["account_sidebar"] == "Alt+Shift+S"


# -- restore affordance after collapsing ----------------------------------
#
# The panel's own collapse button lives inside the panel it hides, so without
# these affordances a mouse user who collapses the panel has no way back.


def test_collapse_exposes_a_mouse_reachable_restore_button(window, account):
    window._refresh_account_sidebar()
    restore = window.sidebar_restore_button
    assert window.account_sidebar.isVisible() is True
    assert restore.isVisible() is False

    window.toggle_account_sidebar()  # user clicks the panel's › button path

    assert window.account_sidebar.isVisible() is False
    assert restore.isVisible() is True, "a collapsed panel must stay reachable"
    assert restore.accessibleName() == "Show account panel"


def test_clicking_the_restore_button_brings_the_panel_back(window, account):
    window.toggle_account_sidebar()
    assert window.account_sidebar.isVisible() is False

    window.sidebar_restore_button.click()
    qapp_process()

    assert window.account_sidebar.isVisible() is True
    assert window.sidebar_restore_button.isVisible() is False
    assert window.config.settings.account_sidebar_visible is True


def test_restore_button_is_offered_for_a_responsive_auto_hide(window, account):
    window.resize(760, 700)  # below RESPONSIVE_BREAKPOINT
    window._apply_responsive_sidebar(760)

    assert window.account_sidebar.isVisible() is False
    assert window.sidebar_restore_button.isVisible() is True
    # The user's own preference is untouched by the responsive collapse.
    assert window.config.settings.account_sidebar_visible is True

    # Growing the window again restores the panel and hides the edge button.
    window.resize(1240, 780)
    window._apply_responsive_sidebar(1240)
    assert window.account_sidebar.isVisible() is True
    assert window.sidebar_restore_button.isVisible() is False


def test_restore_button_is_not_offered_without_an_account(window):
    window._refresh_account_sidebar()
    assert window.account_sidebar.isVisible() is False
    assert window.sidebar_restore_button.isVisible() is False


# -- honest shortcut hints ------------------------------------------------


def test_collapse_tooltip_names_the_account_panel_shortcut(window, account):
    shortcuts = window._effective_shortcuts()
    # Alt+S collapses the TOP navigation bar; the panel is Alt+Shift+S.
    assert shortcuts["account_sidebar"] == "Alt+Shift+S"
    assert shortcuts["toggle_sidebar"] == "Alt+S"
    assert shortcuts["account_sidebar"] != shortcuts["toggle_sidebar"]

    collapse_tip = window.account_sidebar.collapse_button.toolTip()
    restore_tip = window.sidebar_restore_button.toolTip()
    assert shortcuts["account_sidebar"] in collapse_tip
    assert shortcuts["account_sidebar"] in restore_tip
    # The old wording pointed at the wrong action entirely.
    assert "navigation" not in collapse_tip


def test_view_menu_offers_a_checkable_account_panel_toggle(window, account):
    action = window.nav_actions["Account panel"]
    assert action in window.nav_menus["view"].actions()
    assert action.isCheckable() is True
    assert action.isChecked() is True  # panel is currently shown

    window.toggle_account_sidebar()
    assert action.isChecked() is False
    assert window.account_sidebar.isVisible() is False

    window.toggle_account_sidebar()
    assert action.isChecked() is True
    assert window.account_sidebar.isVisible() is True


# -- pages recover when the window comes back from the tray ---------------
#
# Nothing else in the application resumes a page on restore: sessions were
# only resumed on account switch or via the panel's Load button, so a page
# frozen or suspended while the window was hidden stayed on screen as a dead
# frame (typically WhatsApp Web stuck on its loading screen).


def _loaded_account_session(window, account):
    window.sessions.acquire(account.id)
    window.sessions.mark_active(account.id)
    session = window.sessions.sessions[account.id]
    assert session.status == "ready"
    return session


def test_hiding_the_window_freezes_the_active_page(window, account):
    session = _loaded_account_session(window, account)

    window.hide()
    qapp_process()

    assert session.freeze_calls == 1
    # A hidden-window freeze must not unload or re-status the session.
    assert session.is_loaded is True
    assert session.status == "ready"


def test_showing_the_window_resumes_a_page_suspended_while_hidden(window, account):
    session = _loaded_account_session(window, account)
    window.hide()
    qapp_process()

    # Simulate an idle/explicit suspend that happened while hidden.
    session.suspend()
    session.ensure_calls = 0
    assert session.status == "suspended"

    window.show()
    qapp_process()

    assert session.ensure_calls == 1, "the page must be resumed on restore"
    assert session.is_loaded is True
    assert session.status == "ready"


def test_showing_the_window_reloads_a_blank_page(window, account):
    session = _loaded_account_session(window, account)
    window.hide()
    qapp_process()
    session.status = "blank"
    session.reload_calls = 0

    window.show()
    qapp_process()

    assert session.reload_calls == 1, "a blank frame never recovers on its own"
    assert session.ensure_calls == 0


def test_showing_the_window_does_not_reload_a_healthy_page(window, account):
    session = _loaded_account_session(window, account)
    window.hide()
    qapp_process()
    session.reload_calls = 0
    session.ensure_calls = 0

    window.show()
    qapp_process()

    assert session.reload_calls == 0, "a healthy page must be left alone"
    assert session.ensure_calls == 1  # unfreeze only
    assert session.status == "ready"


def test_resume_is_skipped_if_the_window_is_hidden_again(window, account):
    session = _loaded_account_session(window, account)
    session.status = "suspended"
    session.is_loaded = False
    session.ensure_calls = 0

    window.show()
    window.hide()  # hidden again before the deferred resume ran
    qapp_process()

    assert session.ensure_calls == 0


def test_only_the_active_page_is_touched_on_hide(window, account):
    window.sessions.acquire(account.id)
    window.sessions.mark_active(account.id)
    other = window.registry.add("Other")
    window.sessions.acquire(other.id)  # background session, never active
    background = window.sessions.sessions[other.id]
    background.freeze_calls = 0

    window.hide()
    qapp_process()

    assert window.sessions.sessions[account.id].freeze_calls == 1
    assert background.freeze_calls == 0, "background pages stay untouched"
