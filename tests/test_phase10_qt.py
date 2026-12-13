"""Offscreen Qt tests for Phase 10 config conformance integration."""

from __future__ import annotations

import copy
import json
import os
import stat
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
from whatsduo.core.config_conformance import (
    build_config_conformance_report,
    config_conformance_context_from_root,
    validate_config_conformance_markdown,
    validate_config_conformance_report,
)
from whatsduo.core.phase6 import default_phase6_services
from whatsduo.ui.config_conformance_panel import ConfigConformancePanel
from whatsduo.ui.dialogs import PreferencesDialog
from whatsduo.ui.main_window import MainWindow
from whatsduo.ui.phase6_dialogs import CommandCenterDialog

from test_phase7_qt import _FakeDownloads, _FakeNotifications, _FakeSessions, _FakeTray


@pytest.fixture
def phase10_window(qapp, tmp_path):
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
    root = tmp_path / "data"
    root.mkdir(exist_ok=True)
    config = root / "config.json"
    config.write_text(json.dumps({
        "schema_version": 2,
        "accounts": [{"id": "acc-abcdef", "name": "Private"}],
        "settings": {"config_conformance_enabled": True},
    }), encoding="utf-8")
    config.chmod(0o600)
    workspaces = root / "workspaces.json"
    workspaces.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    workspaces.chmod(0o644)
    quarantine = root / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    quarantine.chmod(0o644)
    backup = root / "backup.whatsduobak"
    backup.write_bytes(b"encrypted bytes")
    backup.chmod(0o644)
    source = tmp_path / "empty-source"
    source.mkdir(exist_ok=True)
    context = config_conformance_context_from_root(
        root, version=__version__, source="test",
        now="2026-12-11T09:00:00+00:00", source_root=source,
    )
    return build_config_conformance_report(context)


def test_command_center_has_twelfth_conformance_tab(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    services = default_phase6_services(store, config)
    report = _report(tmp_path)
    calls: list[str] = []
    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": lambda: {},
        "build_config_conformance_report": lambda: report,
        "apply_config_conformance_permissions": lambda: report,
        "export_config_conformance_report_json": lambda: calls.append("json") or True,
        "export_config_conformance_report_markdown": lambda: calls.append("md") or True,
        "verify_config_conformance_report": lambda: calls.append("verify") or [],
    })
    assert dialog.tabs.count() == 12
    assert dialog.tabs.tabText(dialog.tab_indices["Config Conformance"]) == "Config Conformance"
    dialog.open_tab("Config Conformance")
    assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "Config Conformance"
    panel = dialog.panel("Config Conformance")
    assert isinstance(panel, ConfigConformancePanel)
    assert panel.generate() == report
    assert panel.files_table.rowCount() > 0
    assert panel.findings_table.rowCount() > 0
    assert panel.state_table.rowCount() > 0
    assert panel.backup_table.rowCount() > 0
    assert panel.actions_table.rowCount() > 0
    preview = panel.preview.toPlainText()
    assert preview.startswith("# WhatsDuo local configuration conformance report")
    assert "acc-abcdef" not in preview and "Private" not in preview
    assert "Config contents exported: no" in preview
    assert panel.export_json() is True
    assert panel.export_markdown() is True
    assert panel.verify_existing() == []
    assert calls == ["json", "md", "verify"]
    assert "Report is valid." in panel.status_label.text()
    assert panel.apply_file_modes() == report
    dialog.refresh_all()
    assert panel.report == report


def test_conformance_panel_rejects_invalid_report_without_preview(qapp, tmp_path):
    report = copy.deepcopy(_report(tmp_path))
    report["privacy"]["telemetry_collected"] = True
    panel = ConfigConformancePanel({"build": lambda: report})
    panel.generate()
    assert "privacy.telemetry_collected" in panel.status_label.text()
    assert panel.files_table.rowCount() == 0
    assert panel.findings_table.rowCount() == 0
    assert "not previewed" in panel.preview.toPlainText()


def test_preferences_conformance_tab_saves_settings_and_opens_panel(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    calls: list[str] = []
    dialog = PreferencesDialog(
        config, store, None,
        on_clear_data=lambda: None,
        on_open_config_conformance=lambda: calls.append("open"),
    )
    tabs = dialog.findChild(QTabWidget)
    assert tabs is not None
    assert "Config conformance" in [tabs.tabText(i) for i in range(tabs.count())]
    buttons = [
        widget for widget in dialog.findChildren(QPushButton)
        if widget.objectName() == "OpenConfigConformanceButton"
    ]
    assert len(buttons) == 1
    buttons[0].click()
    assert calls == ["open"]
    dialog.config_conformance_enabled.setChecked(False)
    dialog.config_conformance_strict.setChecked(False)
    dialog._save()
    saved = store.load().settings
    assert saved.config_conformance_enabled is False
    assert saved.config_conformance_strict is False


def test_main_window_registers_commands_shortcut_menus_and_callbacks(phase10_window, monkeypatch):
    win, _store, config, services = phase10_window
    commands = {item.id: item for item in services.commands.commands()}
    for command_id in (
        "tools.config_conformance", "tools.verify_config_conformance_report",
        "actions.apply_config_conformance_permissions",
        "actions.export_config_conformance_report_json",
        "actions.export_config_conformance_report_markdown",
    ):
        assert command_id in commands
    assert commands["tools.config_conformance"].shortcut == "Ctrl+Shift+G"
    assert config.settings.shortcuts["config_conformance"] == "Ctrl+Shift+G"
    assert win.nav_actions["Config conformance…"] in win.nav_menus["command_center"].actions()
    assert win.nav_actions["Verify a config conformance report…"] in win.nav_menus["tools"].actions()
    opened: list[str] = []
    monkeypatch.setattr(win, "open_command_center", lambda tab=None: opened.append(tab))
    win.open_config_conformance()
    assert opened == ["Config Conformance"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission normalisation test")
def test_main_window_applies_exports_and_verifies_local_conformance_audits(phase10_window, tmp_path, monkeypatch):
    win, store, _config, _services = phase10_window
    root = store.root
    os.chmod(root, 0o755)
    workspaces = root / "workspaces.json"
    workspaces.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    workspaces.chmod(0o644)
    quarantine = root / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    quarantine.chmod(0o644)
    backup = root / "backup.whatsduobak"
    backup.write_bytes(b"encrypted backup bytes")
    backup.chmod(0o644)
    config_before = (root / "config.json").read_bytes()
    workspaces_before = workspaces.read_bytes()
    quarantine_before = quarantine.read_bytes()
    backup_before = backup.read_bytes()

    dry_run = win.generate_config_conformance_report()
    assert validate_config_conformance_report(dry_run) == []
    assert dry_run["app"]["version"] == __version__
    assert dry_run["app"]["source"] == "live-app"
    assert dry_run["summary"]["dry_run"] is True
    assert dry_run["summary"]["proposed_normalization_count"] > 0
    assert stat.S_IMODE(root.stat().st_mode) == 0o755
    assert (root / "config.json").read_bytes() == config_before
    assert workspaces.read_bytes() == workspaces_before
    assert stat.S_IMODE(workspaces.stat().st_mode) == 0o644

    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: messages.append("info"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: messages.append("warn"))
    applied = win.apply_config_conformance_permissions()
    assert applied is not None
    assert validate_config_conformance_report(applied) == []
    assert applied["summary"]["apply_mode"] is True
    assert applied["summary"]["applied_normalization_count"] > 0
    assert stat.S_IMODE(root.stat().st_mode) == 0o755
    assert stat.S_IMODE(workspaces.stat().st_mode) == 0o600
    assert (root / "config.json").read_bytes() == config_before
    assert workspaces.read_bytes() == workspaces_before
    assert quarantine.read_bytes() == quarantine_before
    assert backup.read_bytes() == backup_before
    assert quarantine.exists() and backup.exists()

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
    assert win.export_config_conformance_report_json() is True
    assert win.export_config_conformance_report_markdown() is True
    assert validate_config_conformance_report(json.loads(json_path.read_text(encoding="utf-8"))) == []
    assert validate_config_conformance_markdown(md_path.read_text(encoding="utf-8")) == []
    assert messages.count("info") == 3

    chosen = {"path": str(json_path)}
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (chosen["path"], ""))
    assert win.verify_config_conformance_report() == []
    chosen["path"] = str(md_path)
    assert win.verify_config_conformance_report() == []
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"format": "bad"}), encoding="utf-8")
    chosen["path"] = str(bad_path)
    assert win.verify_config_conformance_report()
    assert "warn" in messages


def test_disabled_conformance_controls_refuse_apply(phase10_window, monkeypatch):
    win, _store, config, _services = phase10_window
    config.settings.config_conformance_enabled = False
    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: messages.append("info"))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("question must not be shown"))
    assert win.apply_config_conformance_permissions() is None
    assert messages == ["info"]
