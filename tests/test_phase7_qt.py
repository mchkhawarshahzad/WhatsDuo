"""Offscreen Qt tests for Phase 7 local health report integration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog, QMessageBox, QPushButton, QTabWidget, QWidget,
)

from whatsduo import __version__
from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.config import ConfigStore
from whatsduo.core.health_report import (
    build_health_report,
    health_report_context_from_root,
    validate_health_report,
    validate_health_report_markdown,
)
from whatsduo.core.phase6 import default_phase6_services
from whatsduo.ui.dialogs import PreferencesDialog
from whatsduo.ui.health_report_panel import HealthReportPanel
from whatsduo.ui.main_window import MainWindow
from whatsduo.ui.phase6_dialogs import CommandCenterDialog


class _FakeSessionWidget(QWidget):
    def __init__(self, account_id: str):
        super().__init__()
        self.account_id = account_id
        self.status = "ready"
        self.is_loaded = True

    def recovery_state(self):
        return {
            "account_id": self.account_id,
            "status": self.status,
            "is_loaded": self.is_loaded,
            "last_successful_load": "",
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

    def acquire(self, account_id):
        if account_id not in self.sessions:
            self.sessions[account_id] = _FakeSessionWidget(account_id)
        return self.sessions[account_id]

    def mark_active(self, account_id):
        self.active_id = account_id

    def status_map(self):
        return {aid: widget.status for aid, widget in self.sessions.items()}

    def page_states(self):
        return {
            aid: {
                "account_id": aid,
                "status": widget.status,
                "is_loaded": widget.is_loaded,
                "cache_path": "",
                "pid": 0,
            }
            for aid, widget in self.sessions.items()
        }

    def reload(self, account_id):
        return None

    def release(self, account_id, purge=True):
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

    def set_workspace_policy(self, workspace_id, policy=None, account_mute=None):
        self.workspace_id = workspace_id

    def set_app_state(self, state):
        self.app_state = state

    def notify_system(self, title, body, priority=1):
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

    def show_message(self, title, body, msecs=6000):
        return None


class _FakeDownloads:
    def __init__(self):
        self.items = []


@pytest.fixture
def phase7_window(qapp, tmp_path):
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
    yield window, store, config, services
    window.shutdown_phase6()


def _report(tmp_path: Path) -> dict:
    context = health_report_context_from_root(
        tmp_path, version="1.14.0", source="test",
    )
    context["source_root"] = tmp_path / "empty-source"
    report = build_health_report(context)
    assert validate_health_report(report) == []
    return report


def test_health_report_panel_generates_renders_and_exports(qapp, tmp_path):
    calls: list[str] = []
    report = _report(tmp_path)
    panel = HealthReportPanel({
        "build": lambda: (calls.append("build"), report)[1],
        "export_json": lambda: calls.append("json"),
        "export_markdown": lambda: calls.append("markdown"),
        "verify": lambda: (calls.append("verify"), [])[1],
    })
    assert panel.objectName() == "HealthReportPanel"
    assert panel.generate_button.text() == "Generate report"
    assert panel.report is None
    assert panel.generate() == report
    assert panel.report == report
    assert calls == ["build"]
    assert panel.checks_table.rowCount() == len(report["checks"])
    assert panel.state_table.rowCount() == len(report["state_files"])
    assert "# WhatsDuo local health report" in panel.preview.toPlainText()
    assert validate_health_report_markdown(panel.preview.toPlainText()) == []
    assert panel.status_pill.text() == report["summary"]["overall_status"].upper()
    panel.refresh()
    assert calls == ["build"], "refresh must not rebuild a report"
    assert panel.export_json() is None
    assert panel.export_markdown() is None
    assert panel.verify_existing() == []
    assert calls == ["build", "json", "markdown", "verify"]
    assert "valid" in panel.status_label.text().lower()


def test_command_center_has_health_report_tab(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    services = default_phase6_services(store, config)
    report = _report(tmp_path)
    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": lambda: {},
        "build_health_report": lambda: report,
        "export_health_report_json": lambda: True,
        "export_health_report_markdown": lambda: True,
        "verify_health_report": lambda: [],
    })
    assert dialog.tabs.count() == 12
    assert dialog.tabs.tabText(dialog.tab_indices["Health Report"]) == "Health Report"
    dialog.open_tab("Health Report")
    assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "Health Report"
    panel = dialog.panel("Health Report")
    assert isinstance(panel, HealthReportPanel)
    assert panel.generate() == report
    dialog.refresh_all()
    assert panel.report == report


def test_preferences_health_tab_explains_and_opens_report(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    calls: list[str] = []
    dialog = PreferencesDialog(
        config, store, None,
        on_clear_data=lambda: None,
        on_open_health_report=lambda: calls.append("open"),
    )
    tab_widget = dialog.findChild(QTabWidget)
    assert tab_widget is not None
    labels = [tab_widget.tabText(i) for i in range(tab_widget.count())]
    assert "Health" in labels
    buttons = [
        widget for widget in dialog.findChildren(QPushButton)
        if widget.objectName() == "OpenHealthReportButton"
    ]
    assert len(buttons) == 1
    buttons[0].click()
    assert calls == ["open"]


def test_main_window_registers_health_commands_shortcut_and_callbacks(phase7_window, monkeypatch):
    win, store, config, services = phase7_window
    commands = {item.id: item for item in services.commands.commands()}
    assert "tools.health_report" in commands
    assert "tools.verify_health_report" in commands
    assert "actions.export_health_report_json" in commands
    assert "actions.export_health_report_markdown" in commands
    assert commands["tools.health_report"].shortcut == "Ctrl+Shift+J"
    assert config.settings.shortcuts["health_report"] == "Ctrl+Shift+J"
    assert win.nav_actions["Health report…"] in win.nav_menus["command_center"].actions()
    assert win.nav_actions["Verify a health report…"] in win.nav_menus["tools"].actions()

    opened: list[str] = []
    monkeypatch.setattr(win, "open_command_center", lambda tab=None: opened.append(tab))
    win.open_health_report()
    assert opened == ["Health Report"]


def test_main_window_generates_exports_and_verifies_local_reports(phase7_window, tmp_path, monkeypatch):
    win, store, config, services = phase7_window
    document = win.generate_health_report()
    assert validate_health_report(document) == []
    serialized = json.dumps(document, ensure_ascii=False)
    for forbidden in ("acc-default", "Personal", "https://", "http://", "/home/", "/tmp/"):
        assert forbidden not in serialized, forbidden
    assert document["app"]["version"] == __version__
    assert document["app"]["source"] == "live-app"
    assert document["summary"]["account_count"] == 1

    json_path = tmp_path / "live-report.json"
    md_path = tmp_path / "live-report.md"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (
            str(json_path if "JSON" in (args[3] if len(args) > 3 else kwargs.get("file_filter", "")) else md_path),
            "",
        ),
    )
    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: messages.append("info"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: messages.append("warn"))
    assert win.export_health_report_json() is True
    assert win.export_health_report_markdown() is True
    assert validate_health_report(json.loads(json_path.read_text())) == []
    assert validate_health_report_markdown(md_path.read_text()) == []
    assert messages == ["info", "info"]

    chosen = {"path": str(json_path)}
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (chosen["path"], ""))
    assert win.verify_health_report() == []
    chosen["path"] = str(md_path)
    assert win.verify_health_report() == []
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"format": "bad"}), encoding="utf-8")
    chosen["path"] = str(bad_path)
    assert win.verify_health_report()
    assert "warn" in messages
