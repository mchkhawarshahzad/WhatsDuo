"""Pure-Python tests for Phase 10 local config conformance audits."""

from __future__ import annotations

import copy
import json
import os
import stat
from pathlib import Path

import pytest

from whatsduo.core.config_conformance import (
    FORMAT,
    MAX_REPORT_BYTES,
    ConfigConformanceError,
    ConfigConformancePolicy,
    apply_config_conformance_plan,
    build_config_conformance_report,
    config_conformance_context_from_root,
    export_config_conformance_report,
    report_to_markdown,
    validate_config_conformance_markdown,
    validate_config_conformance_report,
)
from whatsduo.core.models import AppSettings, SCHEMA_VERSION, default_shortcuts


def _layout(tmp_path: Path, *, symlink_state: bool = False) -> tuple[Path, dict]:
    root = tmp_path / "data"
    root.mkdir()
    config = root / "config.json"
    config.write_text(json.dumps({
        "schema_version": SCHEMA_VERSION,
        "accounts": [
            {"id": "acc-abcdef", "name": "Private"},
            {"id": "acc-abcdef", "name": "Private"},
        ],
        "settings": {
            "config_conformance_enabled": True,
            "config_conformance_strict": True,
            "notification_history_limit": "bad",
            "unknown_key": 1,
            "shortcuts": {
                "lock": "Ctrl+Shift+L",
                "bogus": "Ctrl+Shift+L",
                "invalid": "",
            },
        },
    }), encoding="utf-8")
    config.chmod(0o600)
    workspaces = root / "workspaces.json"
    if symlink_state and os.name != "nt":
        target = tmp_path / "outside.json"
        target.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
        target.chmod(0o644)
        workspaces.symlink_to(target)
    else:
        workspaces.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
        workspaces.chmod(0o644)
    command_usage = root / "command-usage.json"
    command_usage.write_text("not json", encoding="utf-8")
    command_usage.chmod(0o644)
    quarantine = root / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    quarantine.chmod(0o644)
    backup = root / "backup.whatsduobak"
    backup.write_bytes(b"encrypted backup bytes")
    backup.chmod(0o644)
    source = tmp_path / "empty-source"
    source.mkdir()
    context = config_conformance_context_from_root(
        root,
        version="1.17.0",
        source="test",
        now="2026-12-11T09:00:00+00:00",
        source_root=source,
    )
    if os.name != "nt":
        root.chmod(0o755)
    return root, context


def _private_mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_additive_settings_and_shortcut_remain_schema_v2():
    settings = AppSettings.from_dict({})
    assert SCHEMA_VERSION == 2
    assert settings.config_conformance_enabled is True
    assert settings.config_conformance_strict is True
    assert default_shortcuts()["config_conformance"] == "Ctrl+Shift+G"
    assert AppSettings.from_dict({
        "config_conformance_enabled": False,
        "config_conformance_strict": False,
    }).to_dict()["config_conformance_enabled"] is False
    policy = ConfigConformancePolicy.from_settings(settings)
    assert policy.dry_run is True
    assert policy.normalize_file_modes is False
    assert policy.validate() == []


def test_dry_run_report_is_bounded_validated_and_privacy_preserving(tmp_path):
    root, context = _layout(tmp_path)
    before = {
        path.name: (path.read_bytes(), _private_mode(path))
        for path in root.iterdir() if path.is_file() and not path.is_symlink()
    }
    report = build_config_conformance_report(context)
    assert report["format"] == FORMAT
    assert report["schema_version"] == 1
    assert report["app"]["version"] == "1.17.0"
    assert report["app"]["config_schema"] == SCHEMA_VERSION
    assert report["policy"]["dry_run"] is True
    assert report["policy"]["normalize_file_modes"] is False
    assert validate_config_conformance_report(report) == []
    summary = report["summary"]
    assert summary["overall_status"] == "error"
    assert summary["dry_run"] is True
    assert summary["apply_mode"] is False
    assert summary["file_count"] == 10
    assert summary["finding_count"] >= 9
    assert summary["proposed_normalization_count"] == 4
    assert summary["applied_normalization_count"] == 0
    assert summary["quarantine_file_count"] == 1
    assert summary["backup_file_count"] == 1
    assert summary["invalid_account_id_count"] == 0
    assert summary["duplicate_account_id_count"] == 1
    assert summary["duplicate_account_name_count"] == 1
    assert summary["unknown_setting_count"] == 1
    assert summary["invalid_setting_count"] == 1
    assert summary["unknown_shortcut_count"] == 2
    assert summary["duplicate_shortcut_count"] == 1
    assert summary["invalid_shortcut_count"] == 1
    assert summary["future_schema_count"] == 1
    assert summary["invalid_json_count"] == 1
    assert summary["non_private_file_count"] == 4
    assert report["privacy"]["network_request_performed"] is False
    assert report["privacy"]["encrypted_backups_decrypted"] is False
    assert report["privacy"]["file_contents_modified"] is False
    assert report["privacy"]["quarantine_files_deleted"] is False
    assert report["privacy"]["backup_files_deleted"] is False
    serialized = json.dumps(report)
    for needle in ("acc-abcdef", "Private", "backup.whatsduobak", str(root), "/tmp/", "https://", "BEGIN PRIVATE KEY"):
        assert needle not in serialized
    assert all("path" not in item and "name" not in item for item in report["files"])
    assert all(item["status"] in {"planned", "skipped"} for item in report["actions"])
    after = {
        path.name: (path.read_bytes(), _private_mode(path))
        for path in root.iterdir() if path.is_file() and not path.is_symlink()
    }
    assert after == before
    markdown = report_to_markdown(report)
    assert validate_config_conformance_markdown(markdown) == []
    assert "Config contents exported: no" in markdown
    assert "Encrypted backups decrypted: no" in markdown


def test_strict_off_makes_relaxed_modes_informational(tmp_path):
    _root, context = _layout(tmp_path)
    context["settings"] = AppSettings(config_conformance_strict=False)
    context["policy"] = ConfigConformancePolicy.from_settings(context["settings"])
    report = build_config_conformance_report(context)
    assert validate_config_conformance_report(report) == []
    assert report["policy"]["strict"] is False
    assert all(
        item.get("code") != "non_private_file"
        for item in report["findings"]
    )
    mode_check = next(item for item in report["checks"] if item["id"] == "state.modes")
    assert mode_check["status"] == "ok"
    directory_check = next(item for item in report["checks"] if item["id"] == "state.directory")
    assert directory_check["status"] == "info"


def test_disabled_controls_skip_all_file_mode_actions(tmp_path):
    _root, context = _layout(tmp_path)
    context["settings"] = AppSettings(config_conformance_enabled=False)
    context["policy"] = ConfigConformancePolicy.from_settings(context["settings"])
    report = build_config_conformance_report(context)
    assert validate_config_conformance_report(report) == []
    assert report["summary"]["proposed_normalization_count"] == 0
    assert all(item["status"] == "skipped" for item in report["actions"])


def test_exports_are_private_atomic_and_do_not_change_parent_mode(tmp_path):
    root, context = _layout(tmp_path)
    report = build_config_conformance_report(context)
    exports = tmp_path / "exports"
    exports.mkdir(mode=0o755)
    parent_before = stat.S_IMODE(exports.stat().st_mode)
    json_path = export_config_conformance_report(exports / "report.json", report, "json")
    markdown_path = export_config_conformance_report(exports / "report.md", report, "markdown")
    assert json_path.read_text(encoding="utf-8").lstrip().startswith("{")
    assert markdown_path.read_text(encoding="utf-8").startswith("# WhatsDuo")
    if os.name != "nt":
        assert _private_mode(json_path) == 0o600
        assert _private_mode(markdown_path) == 0o600
        assert stat.S_IMODE(exports.stat().st_mode) == parent_before
    assert validate_config_conformance_report(json.loads(json_path.read_text(encoding="utf-8"))) == []
    assert validate_config_conformance_markdown(markdown_path.read_text(encoding="utf-8")) == []
    with pytest.raises(ConfigConformanceError, match="Unsupported"):
        export_config_conformance_report(exports / "report.txt", report, "txt")
    invalid = copy.deepcopy(report)
    invalid["privacy"]["telemetry_collected"] = True
    with pytest.raises(ConfigConformanceError):
        export_config_conformance_report(exports / "invalid.json", invalid)


def test_apply_normalizes_only_known_regular_files_and_preserves_contents(tmp_path):
    root, context = _layout(tmp_path)
    files = {path.name: path for path in root.iterdir() if path.is_file()}
    before = {name: path.read_bytes() for name, path in files.items()}
    root_mode_before = stat.S_IMODE(root.stat().st_mode)
    applied = apply_config_conformance_plan(root, context)
    assert validate_config_conformance_report(applied) == []
    assert applied["policy"]["dry_run"] is False
    assert applied["policy"]["normalize_file_modes"] is True
    assert applied["summary"]["dry_run"] is False
    assert applied["summary"]["apply_mode"] is True
    assert applied["summary"]["applied_normalization_count"] == 4
    assert applied["summary"]["skipped_action_count"] == 6
    assert {name: path.read_bytes() for name, path in files.items()} == before
    assert files["config.json.corrupt-1700000000"].exists()
    assert files["backup.whatsduobak"].exists()
    if os.name != "nt":
        for name in ("workspaces.json", "command-usage.json", "config.json.corrupt-1700000000", "backup.whatsduobak"):
            assert _private_mode(files[name]) == 0o600
        assert _private_mode(files["config.json"]) == 0o600
        assert stat.S_IMODE(root.stat().st_mode) == root_mode_before


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink safety")
def test_symlinked_state_file_is_reported_but_never_followed(tmp_path):
    root, context = _layout(tmp_path, symlink_state=True)
    target = tmp_path / "outside.json"
    target_bytes = target.read_bytes()
    target_mode = _private_mode(target)
    report = build_config_conformance_report(context)
    assert validate_config_conformance_report(report) == []
    item = next(item for item in report["files"] if item["id"] == "state-002")
    assert item["is_symlink"] is True
    assert item["status"] == "error"
    assert item["valid_json"] is False
    assert item["note"] == "not a regular file"
    action = next(item for item in report["actions"] if item["id"] == "normalize-state-002")
    assert action["status"] == "skipped"
    applied = apply_config_conformance_plan(root, context)
    assert validate_config_conformance_report(applied) == []
    assert target.read_bytes() == target_bytes
    assert _private_mode(target) == target_mode
    assert target_mode != 0o600


def test_validator_rejects_tampering_bounds_and_privacy_violations(tmp_path):
    _root, context = _layout(tmp_path)
    good = build_config_conformance_report(context)
    assert validate_config_conformance_report(good) == []

    def bad(mutator):
        document = copy.deepcopy(good)
        mutator(document)
        return validate_config_conformance_report(document)

    assert any("not JSON serializable" in issue for issue in validate_config_conformance_report({"bad": object()}))
    assert bad(lambda d: d.update(format="wrong"))
    assert bad(lambda d: d.update(schema_version=99))
    assert bad(lambda d: d["privacy"].update(telemetry_collected=True))
    assert bad(lambda d: d["summary"].update(account_id="x"))
    assert bad(lambda d: d["summary"].update(file_count=999))
    assert bad(lambda d: d["policy"].update(dry_run=False))
    assert bad(lambda d: d["actions"][0].update(status="applied"))
    assert bad(lambda d: d["actions"][0].update(dry_run=False))
    assert bad(lambda d: d["findings"][0].update(code="unknown"))
    assert bad(lambda d: d["files"][0].update(path="/etc/passwd"))
    assert bad(lambda d: d["files"][0].update(status="unknown"))
    assert bad(lambda d: d["checks"][0].update(status="unknown"))
    assert bad(lambda d: d.update(scope="remote report"))
    assert bad(lambda d: d["app"].update(source="browser"))
    assert bad(lambda d: d["app"].update(version="not-a-version"))
    assert bad(lambda d: d.update(redactions=[]))
    assert bad(lambda d: d.update(capability_scan={"available": True}))
    assert any("exceeds" in issue for issue in bad(lambda d: d.update(scope="x" * (MAX_REPORT_BYTES + 1))))


def test_markdown_validator_requires_privacy_sections_and_rejects_forbidden_text(tmp_path):
    _root, context = _layout(tmp_path)
    text = report_to_markdown(build_config_conformance_report(context))
    assert validate_config_conformance_markdown(text) == []
    assert validate_config_conformance_markdown("not a report")
    assert validate_config_conformance_markdown(text.replace("## Privacy", "## Omitted"))
    assert validate_config_conformance_markdown(text.replace("Telemetry collected: no", "Telemetry collected: yes"))
    assert validate_config_conformance_markdown(text + "\nhttps://example.org\n")
    assert validate_config_conformance_markdown(text + "\nacc-abcdef\n")
    assert validate_config_conformance_markdown(text + "\n-----BEGIN PRIVATE KEY-----\n")
