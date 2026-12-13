"""Pure-domain tests for Phase 7 local health reports and the no-Qt CLI."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from whatsduo import __version__
from whatsduo.core.health_report import (
    FORMAT,
    MAX_REPORT_BYTES,
    SCHEMA_VERSION_REPORT,
    HealthReportError,
    build_health_report,
    export_health_report,
    health_report_context_from_root,
    report_to_markdown,
    sanitize_path,
    scan_capability_sources,
    state_file_inventory,
    validate_health_report,
    validate_health_report_markdown,
)

ROOT = Path(__file__).resolve().parents[1]


def _context(tmp_path: Path, **overrides):
    context = health_report_context_from_root(
        tmp_path, version="1.14.0", source="test", now="2026-12-11T09:00:00+00:00",
    )
    context["source_root"] = tmp_path / "empty-source"
    context.update(overrides)
    return context


def _valid_report(tmp_path: Path) -> dict:
    report = build_health_report(_context(tmp_path))
    assert validate_health_report(report) == []
    return report


def test_report_schema_required_sections_and_privacy_flags(tmp_path):
    report = _valid_report(tmp_path)
    assert report["format"] == FORMAT
    assert report["schema_version"] == SCHEMA_VERSION_REPORT
    for section in (
        "app", "summary", "settings", "workspaces", "commands", "automation",
        "recovery", "diagnostics", "performance", "downloads", "privacy",
        "capability_scan",
    ):
        assert isinstance(report[section], dict), section
    for name in ("state_files", "quarantine_files", "checks", "limitations", "redactions"):
        assert isinstance(report[name], list), name
    assert report["privacy"] == {
        "network_request_performed": False,
        "telemetry_collected": False,
        "chat_content_accessed": False,
        "credentials_accessed": False,
        "cookies_accessed": False,
        "account_identifiers_included": False,
        "absolute_home_paths_included": False,
    }
    assert report["app"]["version"] == "1.14.0"
    assert report["app"]["source"] == "test"
    assert report["summary"]["overall_status"] in {"ok", "warn", "error"}
    assert report["summary"]["check_counts"] == {
        status: sum(1 for item in report["checks"] if item["status"] == status)
        for status in ("ok", "warn", "error", "info")
    }


def test_offline_context_makes_no_network_request_and_does_not_write(tmp_path, monkeypatch):
    import socket
    import urllib.request

    def no_socket(*_args, **_kwargs):
        raise AssertionError("health report must not open a socket")

    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    monkeypatch.setattr(urllib.request, "urlopen", no_socket)
    (tmp_path / "config.json").write_text(json.dumps({
        "schema_version": 2,
        "accounts": [{"id": "acc-abcdef", "name": "Private"}],
        "settings": {"theme": "dark"},
        "notification_history": [{"title": "private", "body": "private"}],
    }), encoding="utf-8")
    before = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))
    context = health_report_context_from_root(tmp_path, version=__version__, source="offline-cli")
    report = build_health_report(context)
    after = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))
    assert before == after
    assert validate_health_report(report) == []
    assert report["summary"]["account_count"] == 1
    assert report["summary"]["notification_history_count"] == 1
    assert "Private" not in json.dumps(report)
    assert "private" not in json.dumps(report)
    assert "acc-abcdef" not in json.dumps(report)


def test_privacy_invariants_redact_identifiers_urls_and_secrets(tmp_path):
    context = _context(
        tmp_path,
        accounts_count=2,
        notification_history_count=3,
        settings=type("S", (), {"theme": "https://evil.example/token"})(),
        page_states={"acc-ABCDEF": {"status": "https://evil", "is_loaded": False}},
        workspaces=[{"id": "ws-ABCDEF", "name": "Secret workspace", "account_ids": ["acc-ABCDEF"]}],
        commands=[{"id": "account.switch.acc-ABCDEF", "name": "Switch to Alice", "category": "url", "shortcut": "Alt+1"}],
        routing_rules=[{"account_id": "acc-ABCDEF", "workspace_id": "ws-ABCDEF"}],
        schedules=[{"timezone": "https://evil", "start": "09:00", "end": "17:00"}],
        recovery_events=[{"account_id": "acc-ABCDEF", "detail": "Bearer abc /home/user/.secret", "kind": "host", "ts": 1}],
        diagnostics_results=[{"account_id": "acc-ABCDEF", "host": "evil.example", "url": "https://evil", "checked_at": "https://evil", "tls_error": "CERT_NONE"}],
        performance_samples=[{"per_account": {"acc-ABCDEF": {}}, "timestamp": "https://evil"}],
        downloads={"active": 1, "completed": 2},
    )
    report = build_health_report(context)
    issues = validate_health_report(report)
    assert issues == [], issues
    serialized = json.dumps(report, ensure_ascii=False)
    markdown = report_to_markdown(report)
    assert validate_health_report_markdown(markdown) == []
    for forbidden in (
        "acc-ABCDEF", "ws-ABCDEF", "Secret workspace", "Switch to Alice",
        "Alice", "Bearer abc", "/home/user", "/tmp/", "https://", "http://",
        "evil.example", "CERT_NONE", "private", "BEGIN PRIVATE KEY",
    ):
        assert forbidden not in serialized, forbidden
        assert forbidden not in markdown, forbidden
    assert report["settings"]["theme"] == "<redacted>"
    assert report["commands"]["categories"] == {"General": 1}
    assert report["recovery"]["kind_counts"] == {"event": 1}
    assert report["summary"]["page_states"]["status_counts"] == {"unknown": 1}


def test_validator_rejects_bad_schema_bounds_and_privacy_violations(tmp_path):
    report = _valid_report(tmp_path)
    bad = json.loads(json.dumps(report))
    bad["privacy"]["network_request_performed"] = True
    bad["extra"] = {"account_id": "acc-ABCDEF"}
    bad["checks"][0]["status"] = "bogus"
    bad["summary"]["overall_status"] = "ok"
    bad["limitations"] = []
    bad["state_files"][0]["path"] = "/home/user/config.json"
    issues = validate_health_report(bad)
    joined = " ".join(issues)
    assert "privacy.network_request_performed must be false" in joined
    assert "$.extra.account_id" in joined
    assert "invalid check status" in joined
    assert "summary.overall_status does not match checks" in joined
    assert "limitations must be a non-empty bounded list" in joined
    assert "must not contain a path" in joined
    assert "account or workspace identifiers are present" in joined
    assert "forbidden text present" in joined

    huge = json.loads(json.dumps(report))
    huge["scope"] = "x" * (MAX_REPORT_BYTES + 1)
    assert any("maximum size" in issue for issue in validate_health_report(huge))
    assert validate_health_report(None) == ["report must be a JSON object"]
    assert validate_health_report({"format": FORMAT})[0]  # missing everything else


def test_state_inventory_reports_quarantine_and_invalid_documents(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"schema_version": 2, "settings": {}}), encoding="utf-8")
    (tmp_path / "workspaces.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "workspaces.json.corrupt-1700000000").write_text("{}", encoding="utf-8")
    inventory, quarantine, root_mode = state_file_inventory(tmp_path)
    assert len(inventory) == 8
    config = next(item for item in inventory if item["name"] == "config.json")
    assert config["exists"] is True
    assert config["schema_version"] == 2
    assert config["valid_json"] is True
    workspaces = next(item for item in inventory if item["name"] == "workspaces.json")
    assert workspaces["valid_json"] is False
    assert workspaces["valid_document"] is False
    assert "invalid JSON" in workspaces["note"]
    assert quarantine and quarantine[0]["name"].startswith("workspaces.json.corrupt-")
    assert root_mode.startswith("0o")
    report = build_health_report(_context(tmp_path))
    assert validate_health_report(report) == []
    assert report["summary"]["quarantine_file_count"] == 1


def test_capability_scan_flags_forbidden_patterns_without_echoing_source(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "sample.py").write_text(
        "def bad():\n"
        "    page.runJavaScript('1')\n"
        "    QWebEngineScript()\n"
        "    _create_unverified_context()\n"
        "    CERT_NONE\n"
        "    --ignore-certificate-errors\n",
        encoding="utf-8",
    )
    result = scan_capability_sources(source)
    assert result["available"] is True
    assert result["files_scanned"] == 1
    assert {item["pattern"] for item in result["findings"]} >= {
        "javascript_injection", "tls_bypass",
    }
    assert all(item["file"] == "sample.py" for item in result["findings"])
    report = build_health_report(_context(tmp_path, source_root=source))
    assert validate_health_report(report) == []
    assert report["summary"]["capability_findings"] == len(result["findings"])
    assert report["summary"]["overall_status"] == "error"


def test_sanitize_path_hides_home_and_external_directories(tmp_path):
    home = tmp_path / "home"
    inside = home / ".local" / "share" / "WhatsDuo"
    inside.mkdir(parents=True)
    assert sanitize_path(inside, home) == "~/.local/share/WhatsDuo"
    outside = tmp_path / "elsewhere" / "data"
    outside.mkdir(parents=True)
    assert sanitize_path(outside, home) == "<external:data>"
    assert sanitize_path(None, home) == "<unknown>"


def test_exports_are_atomic_private_and_validate_in_both_formats(tmp_path):
    report = _valid_report(tmp_path)
    json_path = tmp_path / "report.json"
    md_path = tmp_path / "report.md"
    assert export_health_report(json_path, report, "json") == json_path
    assert export_health_report(md_path, report, "markdown") == md_path
    if os.name != "nt":
        assert stat.S_IMODE(json_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(md_path.stat().st_mode) == 0o600
    json_text = json_path.read_text(encoding="utf-8")
    md_text = md_path.read_text(encoding="utf-8")
    assert validate_health_report(json.loads(json_text)) == []
    assert validate_health_report_markdown(md_text) == []
    assert md_text.startswith("# WhatsDuo local health report")
    for section in ("## Checks", "## State files", "## Privacy", "## Limitations", "## Redactions"):
        assert section in md_text
    with pytest.raises(HealthReportError):
        export_health_report(tmp_path / "bad.json", {"format": "bad"}, "json")
    with pytest.raises(HealthReportError):
        export_health_report(tmp_path / "bad.bin", report, "bin")


def test_standalone_cli_generates_verifies_and_works_without_qt(tmp_path):
    script = ROOT / "scripts" / "verify-health-report.py"
    root = tmp_path / "data"
    root.mkdir()
    json_path = tmp_path / "report.json"
    md_path = tmp_path / "report.md"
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
    result = subprocess.run(
        [
            sys.executable, str(script), "--root", str(root),
            "--generate-json", str(json_path),
            "--generate-markdown", str(md_path),
            "--verify", str(json_path), str(md_path),
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "generated report.json: valid" in result.stdout
    assert "generated report.md: valid" in result.stdout
    assert "report.json: valid" in result.stdout
    assert "report.md: valid" in result.stdout
    assert not marker.exists(), "CLI imported PyQt6"
    assert validate_health_report(json.loads(json_path.read_text())) == []
    assert validate_health_report_markdown(md_path.read_text()) == []

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"format": "bad"}), encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(script), "--verify", str(bad_path)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert bad.returncode == 1
    assert "bad.json: invalid" in bad.stdout
    assert "unsupported report format" in bad.stderr
