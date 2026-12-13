"""Pure-domain tests for Phase 9 local session isolation and profile integrity."""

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
from whatsduo.core.models import AppSettings, SCHEMA_VERSION, default_shortcuts
from whatsduo.core.session_integrity import (
    FORMAT,
    MAX_REPORT_BYTES,
    SCHEMA_VERSION_REPORT,
    SessionIntegrityError,
    SessionIntegrityPolicy,
    apply_session_integrity_plan,
    build_session_integrity_report,
    export_session_integrity_report,
    report_to_markdown,
    session_integrity_context_from_root,
    validate_session_integrity_markdown,
    validate_session_integrity_report,
)

ROOT = Path(__file__).resolve().parents[1]


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    root.mkdir()
    return root


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "empty-source"
    source.mkdir(exist_ok=True)
    return source


def _write_config(
    root: Path,
    *,
    accounts: list[dict[str, str]] | None = None,
    settings: dict[str, object] | None = None,
) -> None:
    document = {
        "schema_version": SCHEMA_VERSION,
        "accounts": accounts if accounts is not None else [
            {"id": "acc-abcdef", "name": "Private"}
        ],
        "settings": settings if settings is not None else {},
    }
    path = root / "config.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    path.chmod(0o600)


def _context(tmp_path: Path, root: Path | None = None, **overrides):
    root = root or _root(tmp_path)
    context = session_integrity_context_from_root(
        root,
        version="1.16.0",
        source="test",
        now="2026-12-11T09:00:00+00:00",
        source_root=_source(tmp_path),
    )
    context.update(overrides)
    return context


def _snapshot(root: Path) -> dict[str, tuple[int, bytes]]:
    result: dict[str, tuple[int, bytes]] = {}
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root))
        if path.is_symlink():
            result[relative] = (0, os.readlink(path).encode("utf-8"))
        elif path.is_file():
            result[relative] = (stat.S_IMODE(path.stat().st_mode), path.read_bytes())
        elif path.is_dir():
            result[relative] = (stat.S_IMODE(path.stat().st_mode), b"")
    return result


def _make_layout(tmp_path: Path, *, process_isolation: bool = False) -> Path:
    root = _root(tmp_path)
    account = root / "acc-abcdef"
    account.mkdir()
    os.chmod(account, 0o755)
    orphan = root / "orphan-profile"
    orphan.mkdir()
    os.chmod(orphan, 0o755)
    if process_isolation:
        isolated_root = root / "isolated"
        isolated_root.mkdir()
        isolated_account = isolated_root / "acc-abcdef"
        isolated_account.mkdir()
        os.chmod(isolated_root, 0o755)
        os.chmod(isolated_account, 0o755)
    quarantine = root / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    other = root / "profile-data.bin"
    other.write_bytes(b"do not touch")
    _write_config(root, settings={"process_isolation_enabled": process_isolation})
    os.chmod(root, 0o755)
    return root


def _valid_report(tmp_path: Path, **overrides) -> dict:
    report = build_session_integrity_report(_context(tmp_path, **overrides))
    assert validate_session_integrity_report(report) == [], validate_session_integrity_report(report)
    return report


def test_additive_settings_and_shortcut_preserve_config_schema_v2():
    settings = AppSettings.from_dict({})
    assert SCHEMA_VERSION == 2
    assert settings.session_integrity_enabled is True
    assert settings.session_integrity_strict_permissions is True
    saved = AppSettings.from_dict(settings.to_dict()).to_dict()
    assert saved["session_integrity_enabled"] is True
    assert saved["session_integrity_strict_permissions"] is True
    assert default_shortcuts()["session_integrity"] == "Ctrl+Shift+O"
    assert default_shortcuts()["data_lifecycle"] == "Ctrl+Shift+Y"
    assert default_shortcuts()["health_report"] == "Ctrl+Shift+J"


def test_report_schema_required_sections_and_privacy_flags(tmp_path):
    root = _make_layout(tmp_path)
    report = build_session_integrity_report(_context(tmp_path, root))
    assert validate_session_integrity_report(report) == []
    assert report["format"] == FORMAT
    assert report["schema_version"] == SCHEMA_VERSION_REPORT
    assert report["app"]["version"] == "1.16.0"
    assert report["app"]["source"] == "test"
    assert report["app"]["config_schema"] == SCHEMA_VERSION
    for section in ("app", "policy", "summary", "capability_scan", "privacy"):
        assert isinstance(report[section], dict), section
    for name in (
        "profiles", "state_files", "quarantine_files", "findings",
        "actions", "checks", "limitations", "redactions",
    ):
        assert isinstance(report[name], list), name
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
        "session_contents_modified": False,
        "quarantine_files_deleted": False,
    }
    assert report["summary"]["check_counts"] == {
        status: sum(1 for item in report["checks"] if item["status"] == status)
        for status in ("ok", "warn", "error", "info")
    }
    serialized = json.dumps(report)
    assert "acc-abcdef" not in serialized
    assert "Private" not in serialized
    assert "profile-data.bin" not in serialized
    assert "/tmp/" not in serialized
    assert "http://" not in serialized
    assert "https://" not in serialized


def test_dry_run_makes_no_network_request_and_does_not_write(tmp_path, monkeypatch):
    import socket
    import urllib.request

    def no_socket(*_args, **_kwargs):
        raise AssertionError("session integrity audit must not open a socket")

    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    monkeypatch.setattr(urllib.request, "urlopen", no_socket)

    root = _make_layout(tmp_path)
    before = _snapshot(root)
    report = build_session_integrity_report(_context(tmp_path, root))
    after = _snapshot(root)
    assert before == after
    assert validate_session_integrity_report(report) == []
    assert report["summary"]["proposed_normalization_count"] > 0
    assert report["summary"]["applied_normalization_count"] == 0
    assert all(action["status"] in {"planned", "skipped", "error"} for action in report["actions"])
    assert all(action["dry_run"] is True for action in report["actions"])


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink/permissions test")
def test_symlink_profile_is_reported_and_never_followed_or_modified(tmp_path):
    root = _root(tmp_path)
    outside = tmp_path / "outside-target"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("keep this file", encoding="utf-8")
    (root / "acc-abcdef").symlink_to(outside, target_is_directory=True)
    quarantine = root / "config.json.corrupt-1700000000"
    quarantine.write_text("keep quarantine", encoding="utf-8")
    _write_config(root)
    context = _context(tmp_path, root)
    report = build_session_integrity_report(context)
    assert validate_session_integrity_report(report) == []
    assert any(item["is_symlink"] for item in report["profiles"])
    assert any(item["code"] == "symlink_profile" for item in report["findings"])
    assert all(action["status"] != "applied" for action in report["actions"])
    assert (root / "acc-abcdef").is_symlink()
    assert sentinel.read_text(encoding="utf-8") == "keep this file"

    applied = apply_session_integrity_plan(root, context)
    assert validate_session_integrity_report(applied) == []
    assert (root / "acc-abcdef").is_symlink()
    assert sentinel.read_text(encoding="utf-8") == "keep this file"
    assert quarantine.read_text(encoding="utf-8") == "keep quarantine"


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-follow directory test")
def test_apply_never_follows_a_symlink_raced_into_the_expected_path(tmp_path, monkeypatch):
    import whatsduo.core.session_integrity as session_integrity

    root = _make_layout(tmp_path)
    target = tmp_path / "outside-target"
    target.mkdir()
    os.chmod(target, 0o755)
    profile = root / "acc-abcdef"
    profile.rmdir()
    profile.symlink_to(target, target_is_directory=True)
    original_mode_string = session_integrity._mode_string

    def raced_mode_string(path: Path):
        if path == profile:
            # Simulate metadata observed before a symlink was swapped in.
            return 0o755, oct(0o755), False, True, True, 0, 1, 1
        return original_mode_string(path)

    monkeypatch.setattr(session_integrity, "_mode_string", raced_mode_string)
    report = apply_session_integrity_plan(root, _context(tmp_path, root))
    assert validate_session_integrity_report(report) == []
    assert any(action["status"] == "error" for action in report["actions"])
    assert profile.is_symlink()
    assert stat.S_IMODE(target.stat().st_mode) == 0o755


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission normalisation test")
def test_explicit_apply_normalizes_only_expected_directory_modes(tmp_path):
    root = _make_layout(tmp_path, process_isolation=True)
    config_before = (root / "config.json").read_bytes()
    quarantine_before = (root / "config.json.corrupt-1700000000").read_bytes()
    other_before = (root / "profile-data.bin").read_bytes()
    report = apply_session_integrity_plan(root, _context(tmp_path, root))
    assert validate_session_integrity_report(report) == []
    assert report["summary"]["apply_mode"] is True
    assert report["summary"]["dry_run"] is False
    assert report["summary"]["applied_normalization_count"] > 0
    assert any(action["status"] == "applied" for action in report["actions"])
    assert all(action["status"] != "planned" for action in report["actions"])
    for path in (
        root,
        root / "acc-abcdef",
        root / "isolated",
        root / "isolated" / "acc-abcdef",
    ):
        assert stat.S_IMODE(path.stat().st_mode) == 0o700, path
    assert stat.S_IMODE((root / "orphan-profile").stat().st_mode) == 0o755
    assert (root / "config.json").read_bytes() == config_before
    assert (root / "config.json.corrupt-1700000000").read_bytes() == quarantine_before
    assert (root / "profile-data.bin").read_bytes() == other_before
    assert stat.S_IMODE((root / "config.json").stat().st_mode) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission normalisation test")
def test_disabled_policy_skips_actions_and_never_changes_permissions(tmp_path):
    root = _make_layout(tmp_path)
    before = _snapshot(root)
    policy = SessionIntegrityPolicy(enabled=False, strict_permissions=True)
    context = _context(tmp_path, root, policy=policy)
    report = build_session_integrity_report(context)
    assert validate_session_integrity_report(report) == []
    assert report["summary"]["proposed_normalization_count"] == 0
    assert all(action["status"] == "skipped" for action in report["actions"])
    assert _snapshot(root) == before

    applied = apply_session_integrity_plan(root, context)
    assert validate_session_integrity_report(applied) == []
    assert applied["summary"]["applied_normalization_count"] == 0
    assert all(action["status"] == "skipped" for action in applied["actions"])
    assert _snapshot(root) == before


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission test")
def test_strict_permissions_off_marks_relaxed_directory_informational(tmp_path):
    root = _make_layout(tmp_path)
    policy = SessionIntegrityPolicy(enabled=True, strict_permissions=False)
    report = build_session_integrity_report(_context(tmp_path, root, policy=policy))
    assert validate_session_integrity_report(report) == []
    assert not any(item["code"] == "non_private_profile" for item in report["findings"])
    assert any(item["status"] == "info" for item in report["profiles"])
    directory_checks = [item for item in report["checks"] if item["id"] == "state.directory"]
    assert directory_checks and directory_checks[0]["status"] == "info"


def test_validators_reject_tampering_and_privacy_violations(tmp_path):
    root = _make_layout(tmp_path)
    report = build_session_integrity_report(_context(tmp_path, root))
    markdown = report_to_markdown(report)
    assert validate_session_integrity_markdown(markdown) == []
    assert len(report_to_markdown(report).encode("utf-8")) <= MAX_REPORT_BYTES

    forbidden_key = copy.deepcopy(report)
    forbidden_key["privacy"]["token"] = "secret"
    assert validate_session_integrity_report(forbidden_key)

    wrong_privacy = copy.deepcopy(report)
    wrong_privacy["privacy"]["telemetry_collected"] = True
    assert validate_session_integrity_report(wrong_privacy)

    wrong_summary = copy.deepcopy(report)
    wrong_summary["summary"]["profile_count"] += 1
    assert validate_session_integrity_report(wrong_summary)

    identifier = copy.deepcopy(report)
    identifier["limitations"].append("acc-abcdef should never appear")
    assert validate_session_integrity_report(identifier)

    url = copy.deepcopy(report)
    url["scope"] += " https://example.org/"
    assert validate_session_integrity_report(url)

    raw_path = copy.deepcopy(report)
    raw_path["profiles"][0]["path"] = str(root)
    assert validate_session_integrity_report(raw_path)

    bad_markdown = markdown + "\nacc-abcdef\nBEGIN PRIVATE KEY\n"
    assert validate_session_integrity_markdown(bad_markdown)
    assert validate_session_integrity_markdown("not a report")

    with pytest.raises(SessionIntegrityError):
        export_session_integrity_report(tmp_path / "bad.json", forbidden_key, "json")
    with pytest.raises(SessionIntegrityError):
        export_session_integrity_report(tmp_path / "bad.txt", report, "txt")


def test_export_writes_validated_json_and_markdown_with_private_modes(tmp_path):
    root = _make_layout(tmp_path)
    report = build_session_integrity_report(_context(tmp_path, root))
    json_path = tmp_path / "report.json"
    md_path = tmp_path / "report.md"
    assert export_session_integrity_report(json_path, report, "json") == json_path
    assert export_session_integrity_report(md_path, report, "markdown") == md_path
    assert validate_session_integrity_report(json.loads(json_path.read_text(encoding="utf-8"))) == []
    assert validate_session_integrity_markdown(md_path.read_text(encoding="utf-8")) == []
    if os.name != "nt":
        assert stat.S_IMODE(json_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(md_path.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission test")
def test_export_into_data_root_does_not_change_directory_mode(tmp_path):
    root = _make_layout(tmp_path)
    before = stat.S_IMODE(root.stat().st_mode)
    report = build_session_integrity_report(_context(tmp_path, root))
    target = root / "report.json"
    assert export_session_integrity_report(target, report, "json") == target
    assert stat.S_IMODE(root.stat().st_mode) == before
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert validate_session_integrity_report(json.loads(target.read_text(encoding="utf-8"))) == []


def _no_qt_pythonpath(tmp_path: Path) -> tuple[str, Path]:
    stub = tmp_path / "noqt" / "PyQt6"
    stub.mkdir(parents=True)
    marker = tmp_path / "qt-imported"
    (stub / "__init__.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('imported', encoding='utf-8')\n"
        "raise ImportError('PyQt6 disabled for no-Qt test run')\n",
        encoding="utf-8",
    )
    return os.pathsep.join((str(stub.parent), str(ROOT))), marker


def test_standalone_cli_is_qt_free_and_verifies_generated_reports(tmp_path):
    root = _make_layout(tmp_path)
    pythonpath, marker = _no_qt_pythonpath(tmp_path)
    env = dict(os.environ, PYTHONPATH=pythonpath)
    script = ROOT / "scripts" / "verify-session-integrity.py"
    json_path = tmp_path / "report.json"
    md_path = tmp_path / "report.md"
    result = subprocess.run(
        [
            sys.executable, str(script), "--root", str(root),
            "--version", __version__, "--generate-json", str(json_path),
            "--generate-markdown", str(md_path),
            "--verify", str(json_path), str(md_path),
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not marker.exists(), "CLI must not import PyQt6"
    assert "dry-run audit" in result.stdout
    assert json_path.exists() and md_path.exists()
    if os.name != "nt":
        assert stat.S_IMODE(json_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(md_path.stat().st_mode) == 0o600

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"format": "bad"}), encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(script), "--verify", str(bad_path)],
        cwd=ROOT, env=env, capture_output=True, text=True, check=False,
    )
    assert bad.returncode == 1
    assert "invalid" in (bad.stdout + bad.stderr).lower()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission normalisation test")
def test_standalone_cli_apply_normalizes_permissions_explicitly(tmp_path):
    root = _make_layout(tmp_path)
    pythonpath, marker = _no_qt_pythonpath(tmp_path)
    env = dict(os.environ, PYTHONPATH=pythonpath)
    script = ROOT / "scripts" / "verify-session-integrity.py"
    applied_path = tmp_path / "applied.json"
    result = subprocess.run(
        [
            sys.executable, str(script), "--root", str(root),
            "--version", __version__, "--apply",
            "--generate-json", str(applied_path),
            "--verify", str(applied_path),
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not marker.exists()
    assert "normalised directory permissions" in result.stdout
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert validate_session_integrity_report(json.loads(applied_path.read_text(encoding="utf-8"))) == []
