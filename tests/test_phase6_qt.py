"""Offscreen Qt integration tests for Phase 6 services and UI.

All WebEngine failures and network checks use fakes. No real WhatsApp login,
live network request, notification daemon or system tray is required.
"""

from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtCore import QEventLoop, QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QDialog, QWidget

from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.commands import Command, CommandRegistry
from whatsduo.core.config import ConfigStore
from whatsduo.core.models import Account, AppSettings
from whatsduo.core.notification_history import NotificationDraft, NotificationHistory
from whatsduo.core.phase6 import (
    DiagnosticsHistoryStore, NetworkDiagnostics, NotificationRouter,
    NotificationRule, NotificationRuleStore, PerformanceCollector,
    PerformanceHistoryStore, RecoveryPolicy, RoutingContext, ScheduleRule,
    ScheduleStore, SessionRecoveryManager, default_phase6_services,
)
from whatsduo.desktop.notifications import NotificationService
from whatsduo.desktop.phase6 import (
    NetworkDiagnosticsService, PerformanceService, SessionRecoveryService,
    WorkspaceScheduler,
)
from whatsduo.ui.main_window import MainWindow
from whatsduo.ui.phase6_dialogs import CommandCenterDialog, CommandPalette


class _FakeSessionWidget(QWidget):
    def __init__(self, account_id: str):
        super().__init__()
        self.account_id = account_id
        self.status = "suspended"
        self.is_loaded = False
        self.last_active = 0.0

    def recovery_state(self):
        return {
            "account_id": self.account_id,
            "status": self.status,
            "is_loaded": self.is_loaded,
            "last_successful_load": "2026-12-11T08:00:00+00:00",
            "failed_navigation_history": [],
            "renderer_crashes": [],
            "recovery_attempts": 0,
        }


class _FakeSessions(QObject):
    statusChanged = pyqtSignal(str, str)
    recoveryEvent = pyqtSignal(str, str, str, bool)

    def __init__(self, registry):
        super().__init__()
        self.registry = registry
        self.sessions: dict[str, _FakeSessionWidget] = {}
        self.active_id: str | None = None
        self.reload_calls: list[str] = []
        self.released: list[tuple[str, bool]] = []

    def acquire(self, account_id):
        if account_id not in self.sessions:
            self.sessions[account_id] = _FakeSessionWidget(account_id)
        return self.sessions[account_id]

    def mark_active(self, account_id):
        self.active_id = account_id
        widget = self.sessions.get(account_id)
        if widget:
            widget.is_loaded = True
            widget.status = "ready"

    def status_map(self):
        return {aid: widget.status for aid, widget in self.sessions.items()}

    def page_states(self):
        return {
            aid: {
                "account_id": aid, "status": widget.status,
                "is_loaded": widget.is_loaded,
                "last_successful_load": "2026-12-11T08:00:00+00:00",
                "failed_navigation_history": [], "renderer_crashes": [],
                "recovery_attempts": 0, "cache_path": "/tmp/cache", "pid": 0,
            }
            for aid, widget in self.sessions.items()
        }

    def reload(self, account_id):
        self.reload_calls.append(account_id)

    def release(self, account_id, purge=True):
        self.released.append((account_id, purge))
        self.sessions.pop(account_id, None)
        return True

    def release_all(self):
        self.sessions.clear()

    def free_inactive_memory(self):
        return 0

    def suspend_idle(self):
        return 0


class _FakeNotifications(QObject):
    def set_router(self, router, context_factory=None):
        self.router = router
        self.context_factory = context_factory

    def set_workspace_policy(self, workspace_id, policy=None, account_mute=None):
        self.workspace_id = workspace_id
        self.workspace_policy = policy or {}
        self.account_mute = account_mute or {}

    def set_app_state(self, state):
        self.app_state = state

    def notify_system(self, title, body, priority=1):
        self.system_alerts = getattr(self, "system_alerts", []) + [(title, body, priority)]
        return True


class _FakeTray(QObject):
    openRequested = pyqtSignal()
    quitRequested = pyqtSignal()
    accountRequested = pyqtSignal(str)
    workspaceRequested = pyqtSignal(str)
    focusToggled = pyqtSignal()
    centerRequested = pyqtSignal()
    lockRequested = pyqtSignal()

    def rebuild_accounts(self, accounts, statuses=None):
        self.accounts = list(accounts)

    def set_focus_checked(self, checked):
        self.focus_checked = bool(checked)

    def set_unread(self, count):
        self.unread = count

    def set_workspaces(self, workspaces, active_id=""):
        self.workspaces = list(workspaces)
        self.active_workspace = active_id

    def show_message(self, title, body, msecs=6000):
        self.messages = getattr(self, "messages", []) + [(title, body)]


class _FakeDownloads:
    def __init__(self):
        self.items = []


class _FakeWebNotification:
    def title(self):
        return "Alice"

    def message(self):
        return "Private preview text"


@pytest.fixture
def phase6_window(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    registry = AccountRegistry(store, config)
    sessions = _FakeSessions(registry)
    notifications = _FakeNotifications()
    tray = _FakeTray()
    downloads = _FakeDownloads()
    services = default_phase6_services(store, config)
    window = MainWindow(
        config, store, registry, sessions, notifications,
        theme=None, autostart=None, tray=tray, downloads=downloads,
        phase6=services, startup_ms=1234,
    )
    yield window, store, config, registry, sessions, notifications, tray, services
    window.shutdown_phase6()


# -- Command palette and Command Center -------------------------------------

def test_command_palette_keyboard_navigation_execution_and_escape(qapp):
    registry = CommandRegistry()
    calls = []
    registry.register(Command(
        id="one", name="Switch to Personal", description="Focus an account",
        category="Accounts", keywords=("account",), shortcut="Alt+1",
        callback=lambda: calls.append("one"),
    ))
    registry.register(Command(
        id="two", name="Network diagnostics", description="Run checks",
        category="Tools", keywords=("network",), shortcut="Ctrl+Shift+D",
        callback=lambda: calls.append("two"),
    ))
    palette = CommandPalette(registry, lambda: {})
    palette.search.setText("")
    first = palette.list.currentRow()
    QTest.keyClick(palette.search, Qt.Key.Key_Down)
    assert palette.list.currentRow() != first
    QTest.keyClick(palette.search, Qt.Key.Key_Return)
    assert calls and palette.result() == QDialog.DialogCode.Accepted
    assert registry.frequent()

    second = CommandPalette(registry, lambda: {})
    QTest.keyClick(second.search, Qt.Key.Key_Escape)
    assert second.result() == QDialog.DialogCode.Rejected


def test_command_center_dialog_tabs_and_panels_refresh(phase6_window):
    win, store, config, registry, sessions, notifications, tray, services = phase6_window
    callbacks = {
        "accounts": lambda: list(config.accounts),
        "workspaces": lambda: services.workspaces.list(config.accounts),
        "state": win._phase6_diagnostics_state,
        "settings": config.settings,
        "state_paths": win._phase6_state_paths,
        "on_switch": lambda workspace_id: win.apply_workspace(workspace_id, manual=True),
        "on_updated": lambda profile: None,
        "on_created": lambda profile: None,
        "on_deleted": lambda profile: None,
        "on_capture": lambda workspace_id: win._capture_workspace_state(workspace_id),
        "open_preferences": lambda: None,
        "open_security": lambda: None,
        "open_notifications": lambda: None,
        "open_restrictions": lambda: None,
        "open_user_guide": lambda: None,
        "open_shortcuts": lambda: None,
        "open_palette": lambda: None,
    }
    dialog = CommandCenterDialog(services, callbacks, win)
    assert dialog.tabs.count() == 12
    dialog.open_tab("Network Intelligence")
    assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "Network Intelligence"
    dialog.refresh_all()
    dialog.open_tab("Automation")
    assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "Automation"


# -- Practical MainWindow integration --------------------------------------

def test_main_window_registers_commands_switches_workspace_and_shuts_down(phase6_window, tmp_path):
    win, store, config, registry, sessions, notifications, tray, services = phase6_window
    first = config.accounts[0]
    assert services.commands.get("command.palette") is not None
    assert services.commands.get(f"account.switch.{first.id}") is not None
    assert win.command_shortcut is not None
    assert win.command_shortcut.key().toString() == "Ctrl+K"
    assert win.workspace_label.text().startswith("Workspace:")
    assert hasattr(tray, "workspaces") and tray.workspaces
    assert services.commands.execute("actions.always_on_top", win._command_context()) is True
    assert win._always_on_top is True

    cookie = store.session_dir(first.id) / "Cookies"
    cookie.parent.mkdir(parents=True, exist_ok=True)
    cookie.write_bytes(b"auth-material-must-survive")
    second = registry.add("Work")
    services.workspaces.include_account(second.id, config.accounts)
    profile = services.workspaces.create("Only Personal", config.accounts)
    profile.account_ids = [first.id]
    profile.account_order = [first.id]
    services.workspaces.update(profile, config.accounts)
    assert win.apply_workspace(profile.id, manual=False) is True
    assert [account.id for account in win._workspace_accounts()] == [first.id]
    assert cookie.read_bytes() == b"auth-material-must-survive"
    assert [account.id for account in config.accounts] == [first.id, second.id]
    assert sessions.released == []
    assert win.workspace_label.text() == "Workspace: Only Personal"

    win.shutdown_phase6()
    assert services.performance_service.timer.isActive() is False
    assert services.scheduler.timer.isActive() is False
    document = json.loads((tmp_path / "data" / "workspaces.json").read_text(encoding="utf-8"))
    active = next(item for item in document["workspaces"] if item["id"] == services.workspaces.active_id())
    assert active["window_layout"]["width"] >= 640
    assert active["preferred_account_id"] == first.id


# -- Notification routing integration --------------------------------------

def test_notification_service_applies_routing_and_workspace_policy(qapp, tmp_path, monkeypatch):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    history = NotificationHistory(config.notification_history, 50)
    config.notification_history = history.records
    service = NotificationService(store, history)
    monkeypatch.setattr(service.backend, "notify", lambda *args, **kwargs: 7)
    account = config.accounts[0]

    rules = NotificationRuleStore(tmp_path / "routing.json")
    rules.save_all([NotificationRule(
        id="quiet", name="Quiet rule", priority=10, account_id=account.id,
        workspace_id="ws-business", notification_type="message",
        quiet_hours="active", show_desktop=False, suppress=True,
        play_sound=False, route_to_center=False,
    )])
    router = NotificationRouter(rules)
    service.set_router(router, lambda account_id, kind: RoutingContext(
        account_id=account_id, workspace_id="ws-business",
        notification_type=kind, quiet_hours=True, app_state="active",
        deliver=True, redacted=False,
    ))
    draft = service.present(account, _FakeWebNotification())
    assert draft.deliver is False
    assert history.records == []

    rules.set_enabled(False)
    config.settings.hide_notification_previews = True
    service.set_workspace_policy("ws-business", {"desktop": False, "sound": True, "center": True}, {})
    draft = service.present(account, _FakeWebNotification())
    assert draft.deliver is False
    assert history.records
    assert "Private preview text" not in history.records[-1].body
    assert "preview hidden" in history.records[-1].title.lower()


# -- Qt adapters ------------------------------------------------------------

def test_recovery_service_records_events_recovers_and_disconnects(qapp, tmp_path):
    class Sessions(QObject):
        recoveryEvent = pyqtSignal(str, str, str, bool)

        def __init__(self):
            super().__init__()
            self.calls = []

        def reload(self, account_id):
            self.calls.append(account_id)

    sessions = Sessions()
    manager = SessionRecoveryManager(tmp_path / "recovery.json", RecoveryPolicy(max_retries=2))
    service = SessionRecoveryService(manager, sessions, AppSettings())
    events = []
    service.eventRecorded.connect(events.append)
    sessions.recoveryEvent.emit("acc-1", "renderer_crash", "status Crashed", False)
    assert manager.recent("acc-1")[0].kind == "renderer_crash"
    assert len(events) == 1
    assert service.recover("acc-1") is True
    assert sessions.calls == ["acc-1"]
    service.shutdown()
    sessions.recoveryEvent.emit("acc-1", "load_failed", "late", False)
    assert len(events) == 1


def test_network_diagnostics_service_runs_async_and_exports(qapp, tmp_path):
    class Socket:
        def close(self):
            pass

    class Wrapped:
        def getpeercert(self):
            return {}

        def close(self):
            pass

    class Context:
        def wrap_socket(self, sock, server_hostname):
            assert server_hostname == "web.whatsapp.com"
            return Wrapped()

    diagnostics = NetworkDiagnostics(
        timeout=1.0, cache_seconds=0.0,
        getaddrinfo=lambda host, port: [(2, 1, 6, "", ("203.0.113.5", port))],
        create_connection=lambda address, timeout: Socket(),
        ssl_context_factory=Context,
        https_head=lambda host, timeout, context: (True, 200, ""),
        clock=lambda: 0.0,
    )
    history = DiagnosticsHistoryStore(tmp_path / "diagnostics.json")
    service = NetworkDiagnosticsService(diagnostics, history)
    spy = QSignalSpy(service.resultsReady)
    assert service.run([Account("acc-1", "One")], proxy=None, page_states={}, recovery_snapshot={}) is True
    assert spy.wait(2000) is True
    assert len(spy) == 1
    assert service.last_results
    report = tmp_path / "report.json"
    service.export(report, service.last_results)
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["results"][0]["account_id"] == "acc-1"
    assert "observable" in payload["scope"]
    service.shutdown()


def test_performance_service_samples_on_demand_and_stops(qapp, tmp_path):
    collector = PerformanceCollector(
        self_rss=lambda: 4096, pid_rss=lambda pid: 0,
        dir_size=lambda path: 0, process_cpu=lambda: 0.0, clock=lambda: 0.0,
    )
    history = PerformanceHistoryStore(tmp_path / "performance.json", limit=5)
    settings = AppSettings(performance_enabled=False, performance_sample_interval_seconds=10)
    service = PerformanceService(collector, history, settings, lambda: {"sessions": []}, lambda: False)
    assert service.timer.isActive() is False
    spy = QSignalSpy(service.sampleReady)
    payload = service.sample_once(force=True)
    assert payload and payload["app_rss_kb"] == 4096
    assert len(spy) == 1
    assert history.latest()["app_rss_kb"] == 4096
    settings.performance_enabled = True
    service.apply_settings(settings)
    assert service.timer.isActive() is True
    service.shutdown()
    assert service.timer.isActive() is False


def test_workspace_scheduler_emits_activation_restore_and_respects_override(qapp, tmp_path):
    store = ScheduleStore(tmp_path / "schedules.json")
    store.save_all([ScheduleRule(
        id="business", name="Business hours", action="workspace",
        workspace_id="ws-business", days=list(range(7)),
        start="00:00", end="23:59", timezone="UTC",
        restore_previous=True, priority=5,
    )])
    settings = AppSettings(workspace_scheduler_enabled=True, workspace_scheduler_interval_seconds=60)
    scheduler = WorkspaceScheduler(store, settings, lambda: "ws-default")
    assert scheduler.timer.isActive() is True
    spy = QSignalSpy(scheduler.activated)
    active = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
    decision = scheduler.tick(active)
    assert decision is not None and decision.action == "workspace"
    assert len(spy) == 1
    after = dt.datetime(2026, 12, 11, 23, 59, 30, tzinfo=dt.timezone.utc)
    restore = scheduler.tick(after)
    assert restore is not None and restore.action == "restore_previous"
    assert restore.workspace_id == "ws-default"
    assert len(spy) == 2
    assert scheduler.history()[0]["outcome"] in {"applied", "restore requested"}
    scheduler.set_manual_override(True)
    assert scheduler.tick(active) is None
    assert len(spy) == 2
    scheduler.shutdown()
    assert scheduler.timer.isActive() is False


# -- Install/update routing bootstrap in the UI ----------------------------


def test_routing_panel_lists_and_edits_the_seeded_default_rule(qapp, tmp_path):
    """The pane must show the starter rule and let it be edited.

    Before the bootstrap the pane was always empty, and once a rule *was*
    present the form crashed on a misspelled field, so nothing ever rendered.
    """
    from whatsduo.ui.phase6_panels import RoutingPanel

    store = NotificationRuleStore(tmp_path / "routing.json")
    assert store.ensure_default_rule() is not None

    panel = RoutingPanel(store, lambda: [], lambda: [])

    assert panel.list.count() == 1
    assert "Default routing" in panel.list.item(0).text()
    assert panel.name.text() == "Default routing"
    assert panel.route_center.isChecked() is True

    # The "Route to notification centre" checkbox has to survive a save.
    panel.route_center.setChecked(False)
    panel.save_all()
    saved = store.list()[0]
    assert saved.to_dict()["route_to_center"] is False
    assert panel.route_center.isChecked() is False
    assert panel.list.count() == 1, "saving must not duplicate the rule"


def test_command_center_still_opens_the_seeded_rule_in_automation(qapp, tmp_path):
    """A fresh install must land on a non-empty Automation panel."""
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    services = default_phase6_services(store, config)
    assert services.routing.list(), "bootstrap should have seeded a rule"

    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": lambda: {},
    })
    panel = dialog.panel("Automation")
    assert panel is not None
    assert panel.routing.list.count() == 1
    assert "Default routing" in panel.routing.list.item(0).text()


def test_overview_tab_has_no_dedicated_panel_button_row(qapp, tmp_path):
    """The Overview tab keeps its command lists but loses the button strip."""
    from PyQt6.QtWidgets import QListWidget, QPushButton

    from whatsduo.ui.phase6_panels import OverviewPanel

    store = ConfigStore(tmp_path / "data")
    config = store.load()
    services = default_phase6_services(store, config)

    panel = OverviewPanel(services, {"open_automation": lambda: None}, None)
    labels = [button.text() for button in panel.findChildren(QPushButton)]

    assert labels == [], labels
    # Both command cards remain, so the tab is not simply emptied.
    assert len(panel.findChildren(QListWidget)) == 2
    panel.refresh()


def test_account_bar_shows_an_unread_count_badge_per_account(phase6_window):
    win, store, config, registry, sessions, notifications, tray, services = phase6_window
    account = config.accounts[0]

    win._refresh_account_buttons()
    assert "●" not in win.account_buttons[0].text()

    history = NotificationHistory(limit=50)
    for _ in range(3):
        history.add(NotificationDraft(
            account_id=account.id, summary=f"[{account.name}] hello",
            body="preview", sound="", redacted=False, deliver=True,
        ))
    notifications.history = history
    win._update_unread()

    text = win.account_buttons[0].text()
    assert "●3" in text, text
    assert "3 unread notifications" in win.account_buttons[0].toolTip()

    history.mark_all_read()
    win._update_unread()
    assert "●" not in win.account_buttons[0].text()
    assert "unread" not in win.account_buttons[0].toolTip()


def test_unread_badge_is_per_account_not_a_global_total(phase6_window):
    win, store, config, registry, sessions, notifications, tray, services = phase6_window
    other = registry.add("Second")
    win._rebuild_accounts()

    history = NotificationHistory(limit=50)
    history.add(NotificationDraft(
        account_id=other.id, summary="[Second] hi", body="b",
        sound="", redacted=False, deliver=True,
    ))
    notifications.history = history
    win._update_unread()

    by_id = {account.id: button for account, button in
             zip(win._workspace_accounts(), win.account_buttons)}
    assert "●1" in by_id[other.id].text()
    assert "●" not in by_id[config.accounts[0].id].text()
