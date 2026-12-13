"""Offscreen Qt tests for Phase 8 local data lifecycle integration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtWidgets import QFileDialog, QMessageBox, QPushButton, QTabWidget

from whatsduo import __version__
from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.config import ConfigStore
from whatsduo.core.data_lifecycle import (
    apply_retention_plan,
    build_data_lifecycle_report,
    data_lifecycle_context_from_root,
    validate_data_lifecycle_markdown,
    validate_data_lifecycle_report,
)
from whatsduo.core.phase6 import default_phase6_services
from whatsduo.ui.data_lifecycle_panel import DataLifecyclePanel
from whatsduo.ui.dialogs import PreferencesDialog
from whatsduo.ui.main_window import MainWindow
from whatsduo.ui.phase6_dialogs import CommandCenterDialog

# Reuse the Phase 7 fake desktop services: Phase 8 adds no new runtime services.
from test_phase7_qt import _FakeDownloads, _FakeNotifications, _FakeSessions, _FakeTray


@pytest.fixture
def phase8_window(qapp, tmp_path):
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


def _context(tmp_path: Path):
    source = tmp_path / "empty-source"
    source.mkdir(exist_ok=True)
    return data_lifecycle_context_from_root(
        tmp_path, version="1.15.0", source="test", source_root=source,
    )


def _report(tmp_path: Path) -> dict:
    report = build_data_lifecycle_report(_context(tmp_path))
    assert validate_data_lifecycle_report(report) == []
    return report


def test_data_lifecycle_panel_generates_applies_renders_and_exports(qapp, tmp_path):
    calls: list[str] = []
    report = _report(tmp_path)
    applied = apply_retention_plan(tmp_path, _context(tmp_path))
    assert validate_data_lifecycle_report(applied) == []
    panel = DataLifecyclePanel({
        "build": lambda: (calls.append("build"), report)[1],
        "apply": lambda: (calls.append("apply"), applied)[1],
        "export_json": lambda: calls.append("json"),
        "export_markdown": lambda: calls.append("markdown"),
        "verify": lambda: (calls.append("verify"), [])[1],
    })
    assert panel.objectName() == "DataLifecyclePanel"
    assert panel.preview_button.text() == "Preview retention"
    assert panel.report is None
    assert panel.generate() == report
    assert panel.report == report
    assert panel.actions_table.rowCount() == len(report["actions"])
    assert panel.state_table.rowCount() == len(report["state_files"])
    assert panel.quarantine_table.rowCount() == len(report["quarantine_files"])
    assert panel.status_pill.text() == report["summary"]["overall_status"].upper()
    assert validate_data_lifecycle_markdown(panel.preview.toPlainText()) == []
    panel.refresh()
    assert calls == ["build"], "refresh must not rebuild a report"
    assert panel.apply_retention() == applied
    assert panel.report == applied
    assert panel.export_json() is None
    assert panel.export_markdown() is None
    assert panel.verify_existing() == []
    assert calls == ["build", "apply", "json", "markdown", "verify"]
    assert "valid" in panel.status_label.text().lower()


def test_command_center_has_tenth_data_lifecycle_tab(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    services = default_phase6_services(store, config)
    report = _report(tmp_path)
    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": lambda: {},
        "build_data_lifecycle_report": lambda: report,
        "apply_data_lifecycle_retention": lambda: report,
        "export_data_lifecycle_report_json": lambda: True,
        "export_data_lifecycle_report_markdown": lambda: True,
        "verify_data_lifecycle_report": lambda: [],
    })
    assert dialog.tabs.count() == 12
    assert dialog.tabs.tabText(dialog.tab_indices["Data Lifecycle"]) == "Data Lifecycle"
    dialog.open_tab("Data Lifecycle")
    assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "Data Lifecycle"
    panel = dialog.panel("Data Lifecycle")
    assert isinstance(panel, DataLifecyclePanel)
    assert panel.generate() == report
    dialog.refresh_all()
    assert panel.report == report


def test_preferences_data_tab_saves_settings_and_opens_panel(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    calls: list[str] = []
    dialog = PreferencesDialog(
        config, store, None,
        on_clear_data=lambda: None,
        on_open_data_lifecycle=lambda: calls.append("open"),
    )
    tab_widget = dialog.findChild(QTabWidget)
    assert tab_widget is not None
    labels = [tab_widget.tabText(i) for i in range(tab_widget.count())]
    assert "Data" in labels
    buttons = [
        widget for widget in dialog.findChildren(QPushButton)
        if widget.objectName() == "OpenDataLifecycleButton"
    ]
    assert len(buttons) == 1
    buttons[0].click()
    assert calls == ["open"]
    dialog.data_lifecycle_enabled.setChecked(False)
    dialog.data_lifecycle_dry_run.setChecked(False)
    dialog._save()
    saved = store.load().settings
    assert saved.data_lifecycle_enabled is False
    assert saved.data_lifecycle_dry_run is False


def test_main_window_registers_data_lifecycle_commands_shortcut_and_callbacks(phase8_window, monkeypatch):
    win, store, config, services = phase8_window
    commands = {item.id: item for item in services.commands.commands()}
    for command_id in (
        "tools.data_lifecycle", "tools.verify_data_lifecycle_report",
        "actions.apply_data_lifecycle_retention",
        "actions.export_data_lifecycle_report_json",
        "actions.export_data_lifecycle_report_markdown",
    ):
        assert command_id in commands
    assert commands["tools.data_lifecycle"].shortcut == "Ctrl+Shift+Y"
    assert config.settings.shortcuts["data_lifecycle"] == "Ctrl+Shift+Y"
    assert win.nav_actions["Data lifecycle…"] in win.nav_menus["command_center"].actions()
    assert win.nav_actions["Verify a data lifecycle report…"] in win.nav_menus["tools"].actions()
    opened: list[str] = []
    monkeypatch.setattr(win, "open_command_center", lambda tab=None: opened.append(tab))
    win.open_data_lifecycle()
    assert opened == ["Data Lifecycle"]


def test_main_window_applies_exports_and_verifies_local_retention_audits(phase8_window, tmp_path, monkeypatch):
    win, store, config, services = phase8_window
    config.settings.notification_history_limit = 2
    config.settings.performance_history_limit = 10
    store.save(config)
    root = store.root
    (root / "config.json").write_text(json.dumps({
        "schema_version": 2,
        "settings": {"notification_history_limit": 2, "performance_history_limit": 10},
        "notification_history": [{"title": "local", "body": "local"} for _ in range(5)],
    }), encoding="utf-8")
    (root / "performance-history.json").write_text(json.dumps({
        "schema_version": 1, "samples": [{"ts": i} for i in range(12)],
    }), encoding="utf-8")

    dry_run = win.generate_data_lifecycle_report()
    assert validate_data_lifecycle_report(dry_run) == []
    assert dry_run["app"]["version"] == __version__
    assert dry_run["app"]["source"] == "live-app"
    assert dry_run["summary"]["dry_run"] is True
    assert dry_run["summary"]["proposed_trim_count"] > 0
    assert len(json.loads((root / "config.json").read_text(encoding="utf-8"))["notification_history"]) == 5

    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: messages.append("info"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: messages.append("warn"))
    applied = win.apply_data_lifecycle_retention()
    assert applied is not None
    assert validate_data_lifecycle_report(applied) == []
    assert applied["summary"]["apply_mode"] is True
    assert applied["summary"]["applied_trim_count"] > 0
    assert len(json.loads((root / "config.json").read_text(encoding="utf-8"))["notification_history"]) == 2
    assert len(json.loads((root / "performance-history.json").read_text(encoding="utf-8"))["samples"]) == 10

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
    assert win.export_data_lifecycle_report_json() is True
    assert win.export_data_lifecycle_report_markdown() is True
    assert validate_data_lifecycle_report(json.loads(json_path.read_text(encoding="utf-8"))) == []
    assert validate_data_lifecycle_markdown(md_path.read_text(encoding="utf-8")) == []
    assert messages.count("info") == 3  # apply + two exports

    chosen = {"path": str(json_path)}
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (chosen["path"], ""))
    assert win.verify_data_lifecycle_report() == []
    chosen["path"] = str(md_path)
    assert win.verify_data_lifecycle_report() == []
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"format": "bad"}), encoding="utf-8")
    chosen["path"] = str(bad_path)
    assert win.verify_data_lifecycle_report()
    assert "warn" in messages
