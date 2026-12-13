"""Pure-domain tests for Phase 8 local data lifecycle and retention controls."""

from __future__ import annotations

import copy
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from whatsduo import __version__
from whatsduo.core.data_lifecycle import (
    FORMAT,
    MAX_REPORT_BYTES,
    RETENTION_TARGETS,
    SCHEMA_VERSION_REPORT,
    DataLifecycleError,
    RetentionPolicy,
    apply_retention_plan,
    build_data_lifecycle_report,
    data_lifecycle_context_from_root,
    export_data_lifecycle_report,
    report_to_markdown,
    validate_data_lifecycle_markdown,
    validate_data_lifecycle_report,
)
from whatsduo.core.models import AppSettings, SCHEMA_VERSION, default_shortcuts

ROOT = Path(__file__).resolve().parents[1]


def _context(tmp_path: Path, **overrides):
    source = tmp_path / "empty-source"
    source.mkdir(exist_ok=True)
    context = data_lifecycle_context_from_root(
        tmp_path, version="1.15.0", source="test",
        now="2026-12-11T09:00:00+00:00", source_root=source,
    )
    context.update(overrides)
    return context


def _valid_report(tmp_path: Path) -> dict:
    report = build_data_lifecycle_report(_context(tmp_path))
    assert validate_data_lifecycle_report(report) == [], validate_data_lifecycle_report(report)
    return report


def _tight_policy(**overrides) -> RetentionPolicy:
    values = {
        "enabled": True,
        "dry_run": True,
        "notification_history_limit": 2,
        "workspace_history_limit": 2,
        "command_usage_limit": 2,
        "routing_rules_limit": 2,
        "schedule_rules_limit": 2,
        "schedule_history_limit": 2,
        "recovery_history_limit": 2,
        "diagnostics_history_limit": 2,
        "performance_history_limit": 2,
    }
    values.update(overrides)
    return RetentionPolicy(**values)


def _write_state(root: Path, *, config_schema: int = SCHEMA_VERSION) -> None:
    (root / "config.json").write_text(json.dumps({
        "schema_version": config_schema,
        "accounts": [{"id": "acc-abcdef", "name": "Private"}],
        "settings": {"theme": "dark", "data_lifecycle_enabled": True},
        "notification_history": [{"title": "private", "body": "private"} for _ in range(5)],
        "keep_this_key": {"safe": True},
    }), encoding="utf-8")
    (root / "workspaces.json").write_text(json.dumps({
        "schema_version": 1, "history": [{"index": i} for i in range(5)],
    }), encoding="utf-8")
    (root / "command-usage.json").write_text(json.dumps({
        "schema_version": 1,
        "recent": [{"id": f"cmd.{i}"} for i in range(5)],
        "counts": {f"cmd.{i}": i for i in range(5)},
    }), encoding="utf-8")
    (root / "notification-routing.json").write_text(json.dumps({
        "schema_version": 1, "rules": [{"index": i} for i in range(5)],
    }), encoding="utf-8")
    (root / "workspace-schedules.json").write_text(json.dumps({
        "schema_version": 1,
        "rules": [{"index": i} for i in range(5)],
        "history": [{"index": i} for i in range(5)],
    }), encoding="utf-8")
    (root / "session-recovery.json").write_text(json.dumps({
        "schema_version": 1, "events": [{"index": i} for i in range(5)],
    }), encoding="utf-8")
    (root / "network-diagnostics.json").write_text(json.dumps({
        "schema_version": 1, "results": [{"index": i} for i in range(5)],
    }), encoding="utf-8")
    (root / "performance-history.json").write_text(json.dumps({
        "schema_version": 1, "samples": [{"ts": i} for i in range(5)],
    }), encoding="utf-8")


def test_additive_settings_and_shortcut_preserve_config_schema_v2():
    settings = AppSettings.from_dict({})
    assert SCHEMA_VERSION == 2
    assert settings.data_lifecycle_enabled is True
    assert settings.data_lifecycle_dry_run is True
    saved = AppSettings.from_dict(settings.to_dict()).to_dict()
    assert saved["data_lifecycle_enabled"] is True
    assert saved["data_lifecycle_dry_run"] is True
    assert default_shortcuts()["data_lifecycle"] == "Ctrl+Shift+Y"
    assert default_shortcuts()["health_report"] == "Ctrl+Shift+J"


def test_report_schema_required_sections_and_privacy_flags(tmp_path):
    report = _valid_report(tmp_path)
    assert report["format"] == FORMAT
    assert report["schema_version"] == SCHEMA_VERSION_REPORT
    assert report["app"]["version"] == "1.15.0"
    assert report["app"]["source"] == "test"
    assert report["app"]["config_schema"] == SCHEMA_VERSION
    for section in ("app", "policy", "summary", "capability_scan", "privacy"):
        assert isinstance(report[section], dict), section
    for name in ("state_files", "quarantine_files", "actions", "checks", "limitations", "redactions"):
        assert isinstance(report[name], list), name
    assert len(report["actions"]) == len(RETENTION_TARGETS) == 10
    assert report["policy"]["dry_run"] is True
    assert report["summary"]["dry_run"] is True
    assert report["summary"]["apply_mode"] is False
    assert report["privacy"] == {
        "network_request_performed": False,
        "telemetry_collected": False,
        "chat_content_accessed": False,
        "credentials_accessed": False,
        "cookies_accessed": False,
        "account_identifiers_included": False,
        "absolute_home_paths_included": False,
        "session_data_modified": False,
        "quarantine_files_deleted": False,
    }
    assert report["summary"]["check_counts"] == {
        status: sum(1 for item in report["checks"] if item["status"] == status)
        for status in ("ok", "warn", "error", "info")
    }


def test_dry_run_makes_no_network_request_and_does_not_write(tmp_path, monkeypatch):
    import socket
    import urllib.request

    def no_socket(*_args, **_kwargs):
        raise AssertionError("data lifecycle audit must not open a socket")

    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    monkeypatch.setattr(urllib.request, "urlopen", no_socket)
    _write_state(tmp_path)
    before = {
        str(path.relative_to(tmp_path)): path.read_bytes()
        for path in tmp_path.rglob("*") if path.is_file()
    }
    report = build_data_lifecycle_report(_context(tmp_path, policy=_tight_policy()))
    after = {
        str(path.relative_to(tmp_path)): path.read_bytes()
        for path in tmp_path.rglob("*") if path.is_file()
    }
    assert before == after
    assert validate_data_lifecycle_report(report) == []
    assert report["summary"]["proposed_trim_count"] > 0
    assert report["summary"]["applied_trim_count"] == 0
    assert all(action["status"] in {"planned", "skipped", "error"} for action in report["actions"])
    assert "acc-abcdef" not in json.dumps(report)
    assert "Private" not in json.dumps(report)
    assert "private" not in json.dumps(report)


def test_explicit_apply_trims_only_bounded_histories_and_preserves_other_data(tmp_path):
    _write_state(tmp_path)
    quarantine = tmp_path / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    other = tmp_path / "unknown-profile-data.bin"
    other.write_bytes(b"do not touch")
    context = _context(tmp_path, policy=_tight_policy())
    report = apply_retention_plan(tmp_path, context)
    assert validate_data_lifecycle_report(report) == [], validate_data_lifecycle_report(report)
    assert report["summary"]["apply_mode"] is True
    assert report["summary"]["dry_run"] is False
    assert report["summary"]["applied_trim_count"] > 0
    assert any(action["status"] == "applied" for action in report["actions"])
    assert all(action["status"] != "planned" for action in report["actions"])

    config = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert len(config["notification_history"]) == 2
    assert config["accounts"] == [{"id": "acc-abcdef", "name": "Private"}]
    assert config["settings"]["theme"] == "dark"
    assert config["keep_this_key"] == {"safe": True}
    command_usage = json.loads((tmp_path / "command-usage.json").read_text(encoding="utf-8"))
    assert len(command_usage["recent"]) == 2
    assert len(command_usage["counts"]) == 2
    assert len(json.loads((tmp_path / "performance-history.json").read_text(encoding="utf-8"))["samples"]) == 2
    assert len(json.loads((tmp_path / "session-recovery.json").read_text(encoding="utf-8"))["events"]) == 2
    assert quarantine.read_text(encoding="utf-8") == "keep quarantine"
    assert other.read_bytes() == b"do not touch"
    if os.name != "nt":
        for name in {target.name for target in RETENTION_TARGETS}:
            assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600, name


def test_disabled_policy_and_future_schema_leave_state_untouched(tmp_path):
    _write_state(tmp_path)
    before = {
        str(path.relative_to(tmp_path)): path.read_bytes()
        for path in tmp_path.rglob("*") if path.is_file()
    }
    disabled = apply_retention_plan(tmp_path, _context(tmp_path, policy=_tight_policy(enabled=False)))
    assert validate_data_lifecycle_report(disabled) == []
    assert disabled["summary"]["applied_trim_count"] == 0
    assert all(action["status"] == "skipped" for action in disabled["actions"])
    after = {
        str(path.relative_to(tmp_path)): path.read_bytes()
        for path in tmp_path.rglob("*") if path.is_file()
    }
    assert before == after

    future = tmp_path / "future"
    future.mkdir()
    (future / "config.json").write_text(json.dumps({
        "schema_version": 99,
        "notification_history": [{"index": i} for i in range(5)],
    }), encoding="utf-8")
    before_future = {
        str(path.relative_to(future)): path.read_bytes()
        for path in future.rglob("*") if path.is_file()
    }
    report = apply_retention_plan(future, _context(future, policy=_tight_policy()))
    assert validate_data_lifecycle_report(report) == []
    config_action = next(item for item in report["actions"] if item["target"] == "config.json")
    assert config_action["status"] == "error"
    assert "newer schema" in config_action["detail"]
    after_future = {
        str(path.relative_to(future)): path.read_bytes()
        for path in future.rglob("*") if path.is_file()
    }
    assert before_future == after_future


def test_validator_rejects_bad_schema_bounds_and_privacy_violations(tmp_path):
    report = _valid_report(tmp_path)
    bad = copy.deepcopy(report)
    bad["privacy"]["session_data_modified"] = True
    bad["extra"] = {"account_id": "acc-ABCDEF", "chat_content": "private"}
    bad["checks"][0]["status"] = "bogus"
    bad["actions"][0]["status"] = "bogus"
    bad["actions"][1]["remove_count"] = 999
    bad["summary"]["proposed_trim_count"] = 999
    bad["limitations"] = []
    bad["state_files"][0]["path"] = "/home/user/config.json"
    issues = validate_data_lifecycle_report(bad)
    joined = " ".join(issues)
    assert "privacy.session_data_modified must be false" in joined
    assert "$.extra.account_id" in joined
    assert "invalid check status" in joined
    assert "invalid action status" in joined
    assert "counts are inconsistent" in joined
    assert "summary.proposed_trim_count does not match actions" in joined
    assert "limitations must be a non-empty bounded list" in joined
    assert "must not contain a path" in joined
    assert "account or workspace identifiers are present" in joined
    assert "forbidden text present" in joined

    huge = copy.deepcopy(report)
    huge["scope"] = "x" * (MAX_REPORT_BYTES + 1)
    assert any("maximum size" in issue for issue in validate_data_lifecycle_report(huge))
    assert validate_data_lifecycle_report(None) == ["report must be a JSON object"]
    assert validate_data_lifecycle_report({"format": FORMAT})[0]


def test_markdown_requires_sections_and_privacy_invariants(tmp_path):
    report = _valid_report(tmp_path)
    markdown = report_to_markdown(report)
    assert validate_data_lifecycle_markdown(markdown) == []
    assert markdown.startswith("# WhatsDuo local data lifecycle report")
    for section in (
        "## Summary", "## Policy", "## Actions", "## State files",
        "## Capability scan", "## Privacy", "## Limitations", "## Redactions",
    ):
        assert section in markdown, section
    assert "no network request" in markdown.casefold()
    assert "quarantine files deleted: no" in markdown.casefold()
    missing = markdown.replace("## Privacy", "## Hidden")
    assert any("missing section" in issue for issue in validate_data_lifecycle_markdown(missing))
    assert any("forbidden text" in issue for issue in validate_data_lifecycle_markdown(markdown + "\nhttps://evil"))
    assert validate_data_lifecycle_markdown(123) == ["markdown report must be text"]


def test_exports_are_atomic_private_and_validate_in_both_formats(tmp_path):
    report = _valid_report(tmp_path)
    json_path = tmp_path / "report.json"
    md_path = tmp_path / "report.md"
    assert export_data_lifecycle_report(json_path, report, "json") == json_path
    assert export_data_lifecycle_report(md_path, report, "markdown") == md_path
    if os.name != "nt":
        assert stat.S_IMODE(json_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(md_path.stat().st_mode) == 0o600
    assert validate_data_lifecycle_report(json.loads(json_path.read_text(encoding="utf-8"))) == []
    assert validate_data_lifecycle_markdown(md_path.read_text(encoding="utf-8")) == []
    with pytest.raises(DataLifecycleError):
        export_data_lifecycle_report(tmp_path / "bad.json", {"format": "bad"}, "json")
    with pytest.raises(DataLifecycleError):
        export_data_lifecycle_report(tmp_path / "bad.bin", report, "bin")


def test_standalone_cli_generates_applies_verifies_and_works_without_qt(tmp_path):
    script = ROOT / "scripts" / "verify-data-lifecycle.py"
    root = tmp_path / "data"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({
        "schema_version": 2,
        "settings": {"notification_history_limit": 2, "performance_history_limit": 2},
        "notification_history": [{"title": "local", "body": "local"} for _ in range(5)],
    }), encoding="utf-8")
    (root / "performance-history.json").write_text(json.dumps({
        "schema_version": 1, "samples": [{"ts": i} for i in range(12)],
    }), encoding="utf-8")
    json_path = tmp_path / "report.json"
    md_path = tmp_path / "report.md"
    applied_path = tmp_path / "applied.json"
    marker = tmp_path / "qt-imported"
    noqt = tmp_path / "noqt"
    pyqt = noqt / "PyQt6"
    pyqt.mkdir(parents=True)
    (pyqt / "__init__.py").write_text(
        "from pathlib import Path\n"
        "import os\n"
        "p = os.environ.get('QT_IMPORT_MARKER')\n"
        "if p:\n"
        "    Path(p).write_text('imported', encoding='utf-8')\n"
        "raise ImportError('PyQt6 disabled')\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join((str(noqt), str(ROOT)))
    env["QT_IMPORT_MARKER"] = str(marker)
    dry_run = subprocess.run(
        [
            sys.executable, str(script), "--root", str(root), "--version", __version__,
            "--source", "test", "--generate-json", str(json_path),
            "--generate-markdown", str(md_path), "--verify", str(json_path), str(md_path),
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert dry_run.returncode == 0, dry_run.stdout + dry_run.stderr
    assert "dry-run plan" in dry_run.stdout
    assert "report.json: valid" in dry_run.stdout
    assert "report.md: valid" in dry_run.stdout
    assert not marker.exists(), "CLI imported PyQt6"
    assert validate_data_lifecycle_report(json.loads(json_path.read_text(encoding="utf-8"))) == []
    assert validate_data_lifecycle_markdown(md_path.read_text(encoding="utf-8")) == []
    assert len(json.loads((root / "config.json").read_text(encoding="utf-8"))["notification_history"]) == 5

    applied = subprocess.run(
        [
            sys.executable, str(script), "--root", str(root), "--version", __version__,
            "--source", "test", "--apply", "--generate-json", str(applied_path),
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert applied.returncode == 0, applied.stdout + applied.stderr
    assert "applied bounded retention" in applied.stdout
    assert not marker.exists(), "CLI imported PyQt6"
    assert validate_data_lifecycle_report(json.loads(applied_path.read_text(encoding="utf-8"))) == []
    assert len(json.loads((root / "config.json").read_text(encoding="utf-8"))["notification_history"]) == 2

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"format": "bad"}), encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(script), "--verify", str(bad_path)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert bad.returncode == 1
    assert "bad.json: invalid" in bad.stdout
    assert "unsupported report format" in bad.stderr
