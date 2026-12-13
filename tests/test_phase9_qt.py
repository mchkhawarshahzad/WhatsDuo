"""Offscreen Qt tests for Phase 9 local session integrity integration."""

from __future__ import annotations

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
from whatsduo.core.phase6 import default_phase6_services
from whatsduo.core.session_integrity import (
    apply_session_integrity_plan,
    build_session_integrity_report,
    session_integrity_context_from_root,
    validate_session_integrity_markdown,
    validate_session_integrity_report,
)
from whatsduo.ui.dialogs import PreferencesDialog
from whatsduo.ui.main_window import MainWindow
from whatsduo.ui.phase6_dialogs import CommandCenterDialog
from whatsduo.ui.session_integrity_panel import SessionIntegrityPanel

# Reuse the Phase 7 fake desktop services: Phase 9 adds no new runtime services.
from test_phase7_qt import _FakeDownloads, _FakeNotifications, _FakeSessions, _FakeTray


@pytest.fixture
def phase9_window(qapp, tmp_path):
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


def _layout(tmp_path: Path) -> tuple[Path, dict]:
    root = tmp_path / "data"
    root.mkdir(exist_ok=True)
    account = root / "acc-abcdef"
    account.mkdir(exist_ok=True)
    if os.name != "nt":
        os.chmod(root, 0o755)
        os.chmod(account, 0o755)
    quarantine = root / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    (root / "profile-data.bin").write_bytes(b"do not touch")
    config = root / "config.json"
    config.write_text(json.dumps({
        "schema_version": 2,
        "accounts": [{"id": "acc-abcdef", "name": "Private"}],
        "settings": {},
    }), encoding="utf-8")
    config.chmod(0o600)
    source = tmp_path / "empty-source"
    source.mkdir(exist_ok=True)
    context = session_integrity_context_from_root(
        root, version="1.16.0", source="test", source_root=source,
    )
    return root, context


def _report(tmp_path: Path) -> dict:
    root, context = _layout(tmp_path)
    report = build_session_integrity_report(context)
    assert validate_session_integrity_report(report) == []
    return report


def test_session_integrity_panel_generates_applies_renders_and_exports(qapp, tmp_path):
    root, context = _layout(tmp_path)
    report = build_session_integrity_report(context)
    applied = apply_session_integrity_plan(root, context)
    assert validate_session_integrity_report(applied) == []
    calls: list[str] = []
    panel = SessionIntegrityPanel({
        "build": lambda: (calls.append("build"), report)[1],
        "apply": lambda: (calls.append("apply"), applied)[1],
        "export_json": lambda: calls.append("json"),
        "export_markdown": lambda: calls.append("markdown"),
        "verify": lambda: (calls.append("verify"), [])[1],
    })
    assert panel.objectName() == "SessionIntegrityPanel"
    assert panel.preview_button.text() == "Preview audit"
    assert panel.report is None
    assert panel.generate() == report
    assert panel.report == report
    assert panel.profiles_table.rowCount() == len(report["profiles"])
    assert panel.findings_table.rowCount() == len(report["findings"])
    assert panel.state_table.rowCount() == len(report["state_files"])
    assert panel.quarantine_table.rowCount() == len(report["quarantine_files"])
    assert panel.status_pill.text() == report["summary"]["overall_status"].upper()
    assert validate_session_integrity_markdown(panel.preview.toPlainText()) == []
    panel.refresh()
    assert calls == ["build"], "refresh must not rebuild a report"
    assert panel.apply_permissions() == applied
    assert panel.report == applied
    assert panel.export_json() is None
    assert panel.export_markdown() is None
    assert panel.verify_existing() == []
    assert calls == ["build", "apply", "json", "markdown", "verify"]
    assert "valid" in panel.status_label.text().lower()


def test_command_center_has_eleventh_session_integrity_tab(qapp, tmp_path):
    store = ConfigStore(tmp_path / "command-data")
    config = store.load()
    services = default_phase6_services(store, config)
    report = _report(tmp_path)
    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": lambda: {},
        "build_session_integrity_report": lambda: report,
        "apply_session_integrity_permissions": lambda: report,
        "export_session_integrity_report_json": lambda: True,
        "export_session_integrity_report_markdown": lambda: True,
        "verify_session_integrity_report": lambda: [],
    })
    assert dialog.tabs.count() == 12
    assert dialog.tabs.tabText(dialog.tab_indices["Session Integrity"]) == "Session Integrity"
    dialog.open_tab("Session Integrity")
    assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "Session Integrity"
    panel = dialog.panel("Session Integrity")
    assert isinstance(panel, SessionIntegrityPanel)
    assert panel.generate() == report
    dialog.refresh_all()
    assert panel.report == report


def test_preferences_sessions_tab_saves_settings_and_opens_panel(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    calls: list[str] = []
    dialog = PreferencesDialog(
        config, store, None,
        on_clear_data=lambda: None,
        on_open_session_integrity=lambda: calls.append("open"),
    )
    tab_widget = dialog.findChild(QTabWidget)
    assert tab_widget is not None
    labels = [tab_widget.tabText(i) for i in range(tab_widget.count())]
    assert "Sessions" in labels
    buttons = [
        widget for widget in dialog.findChildren(QPushButton)
        if widget.objectName() == "OpenSessionIntegrityButton"
    ]
    assert len(buttons) == 1
    buttons[0].click()
    assert calls == ["open"]
    dialog.session_integrity_enabled.setChecked(False)
    dialog.session_integrity_strict_permissions.setChecked(False)
    dialog._save()
    saved = store.load().settings
    assert saved.session_integrity_enabled is False
    assert saved.session_integrity_strict_permissions is False


def test_main_window_registers_session_integrity_commands_shortcut_and_callbacks(phase9_window, monkeypatch):
    win, store, config, services = phase9_window
    commands = {item.id: item for item in services.commands.commands()}
    for command_id in (
        "tools.session_integrity", "tools.verify_session_integrity_report",
        "actions.apply_session_integrity_permissions",
        "actions.export_session_integrity_report_json",
        "actions.export_session_integrity_report_markdown",
    ):
        assert command_id in commands
    assert commands["tools.session_integrity"].shortcut == "Ctrl+Shift+O"
    assert config.settings.shortcuts["session_integrity"] == "Ctrl+Shift+O"
    assert win.nav_actions["Session integrity…"] in win.nav_menus["command_center"].actions()
    assert win.nav_actions["Verify a session integrity report…"] in win.nav_menus["tools"].actions()
    opened: list[str] = []
    monkeypatch.setattr(win, "open_command_center", lambda tab=None: opened.append(tab))
    win.open_session_integrity()
    assert opened == ["Session Integrity"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission normalisation test")
def test_main_window_applies_exports_and_verifies_local_integrity_audits(phase9_window, tmp_path, monkeypatch):
    win, store, config, services = phase9_window
    root = store.root
    os.chmod(root, 0o755)
    account = root / "acc-default"
    assert account.is_dir()
    os.chmod(account, 0o755)
    quarantine = root / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    config_before = (root / "config.json").read_bytes()

    dry_run = win.generate_session_integrity_report()
    assert validate_session_integrity_report(dry_run) == []
    assert dry_run["app"]["version"] == __version__
    assert dry_run["app"]["source"] == "live-app"
    assert dry_run["summary"]["dry_run"] is True
    assert dry_run["summary"]["proposed_normalization_count"] > 0
    assert stat.S_IMODE(root.stat().st_mode) == 0o755
    assert (root / "config.json").read_bytes() == config_before

    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: messages.append("info"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: messages.append("warn"))
    applied = win.apply_session_integrity_permissions()
    assert applied is not None
    assert validate_session_integrity_report(applied) == []
    assert applied["summary"]["apply_mode"] is True
    assert applied["summary"]["applied_normalization_count"] > 0
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE(account.stat().st_mode) == 0o700
    assert (root / "config.json").read_bytes() == config_before
    assert quarantine.read_text(encoding="utf-8") == "keep quarantine"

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
    assert win.export_session_integrity_report_json() is True
    assert win.export_session_integrity_report_markdown() is True
    assert validate_session_integrity_report(json.loads(json_path.read_text(encoding="utf-8"))) == []
    assert validate_session_integrity_markdown(md_path.read_text(encoding="utf-8")) == []
    assert messages.count("info") == 3  # apply + two exports

    chosen = {"path": str(json_path)}
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (chosen["path"], ""))
    assert win.verify_session_integrity_report() == []
    chosen["path"] = str(md_path)
    assert win.verify_session_integrity_report() == []
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"format": "bad"}), encoding="utf-8")
    chosen["path"] = str(bad_path)
    assert win.verify_session_integrity_report()
    assert "warn" in messages
