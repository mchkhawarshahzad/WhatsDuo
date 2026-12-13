"""User-initiated, local-only configuration and state conformance audits.

This module inspects the shape of WhatsDuo's own configuration, shortcuts,
known local JSON state files, encrypted backup metadata and quarantine files.
It never reads chat content, Chromium profile contents, cookies, caches, DOM
state or credentials; encrypted backups are never decrypted. A dry-run report
is the default. An explicit apply mode may normalise known local file modes to
``0600`` on POSIX, but never modifies file contents or deletes anything.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import stat
import tempfile
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any, Mapping

from .health_report import (
    ACCOUNT_ID_RE,
    ALLOWED_SOURCES,
    ALLOWED_STATUSES,
    FORBIDDEN_TEXT,
    KNOWN_STATE_FILES,
    MAX_CHECKS,
    MAX_ITEMS,
    MAX_REPORT_BYTES,
    MAX_STATE_FILE_BYTES,
    MAX_TEXT,
    QUARANTINE_RE,
    SEMVER_RE,
    WORKSPACE_ID_RE,
    _as_dict,
    _bool,
    _check,
    _forbidden_keys,
    _get,
    _int,
    _iso,
    _overall_status,
    _redact_text,
    _safe_group_key,
    _text,
    sanitize_path,
    scan_capability_sources,
)
from .models import SAFE_ID, AppSettings, SCHEMA_VERSION, default_shortcuts

FORMAT = "whatsduo-config-conformance-v1"
SCHEMA_VERSION_REPORT = 1
MAX_FILES = 200
MAX_FINDINGS = 200
MAX_ACTIONS = 200
EXPECTED_FILE_MODE = 0o600
ALLOWED_KINDS = ("state", "backup", "quarantine")
ALLOWED_FILE_STATUSES = ("ok", "warn", "error", "info")
ALLOWED_ACTION_STATUSES = ("planned", "applied", "skipped", "error")
ALLOWED_FINDING_CODES = (
    "invalid_account_id", "duplicate_account_id", "duplicate_account_name",
    "unknown_setting", "invalid_setting", "unknown_shortcut",
    "duplicate_shortcut", "invalid_shortcut", "future_schema",
    "invalid_json", "non_private_file", "backup_file", "quarantine_file",
    "capability_finding",
)
REQUIRED_MARKDOWN_SECTIONS = (
    "## Summary", "## Policy", "## Local files", "## Findings",
    "## State schemas", "## Backup & quarantine", "## Capability scan",
    "## Privacy", "## Limitations", "## Redactions",
)


class ConfigConformanceError(ValueError):
    """Raised when a conformance report or plan cannot be used."""


@dataclass
class ConfigConformancePolicy:
    """Bounded, local-only audit and file-mode normalisation policy."""

    enabled: bool = True
    strict: bool = True
    dry_run: bool = True
    normalize_file_modes: bool = False
    max_files: int = MAX_FILES
    max_findings: int = MAX_FINDINGS

    @classmethod
    def from_settings(cls, settings: Any) -> "ConfigConformancePolicy":
        return cls(
            enabled=_bool(_get(settings, "config_conformance_enabled", True), True),
            strict=_bool(_get(settings, "config_conformance_strict", True), True),
            dry_run=True,
            normalize_file_modes=False,
            max_files=MAX_FILES,
            max_findings=MAX_FINDINGS,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "strict": bool(self.strict),
            "dry_run": bool(self.dry_run),
            "normalize_file_modes": bool(self.normalize_file_modes),
            "max_files": _int(self.max_files, MAX_FILES, 1, MAX_FILES),
            "max_findings": _int(self.max_findings, MAX_FINDINGS, 1, MAX_FINDINGS),
        }

    def validate(self) -> list[str]:
        issues: list[str] = []
        for key, value in self.to_dict().items():
            if key in {"enabled", "strict", "dry_run", "normalize_file_modes"}:
                if not isinstance(value, bool):
                    issues.append(f"policy.{key} must be a boolean")
            elif not isinstance(value, int) or value < 1:
                issues.append(f"policy.{key} must be a positive integer")
        return issues


# -- bounded, symlink-safe local file inspection -----------------------------

def _lstat_regular(path: Path) -> dict[str, Any]:
    """Return bounded metadata without following a final-component symlink."""
    try:
        info = path.lstat()
    except OSError:
        return {
            "exists": False, "is_regular": False, "is_symlink": False,
            "mode": 0, "mode_text": "", "bytes": 0,
        }
    mode = stat.S_IMODE(info.st_mode)
    return {
        "exists": True,
        "is_regular": bool(stat.S_ISREG(info.st_mode)),
        "is_symlink": bool(stat.S_ISLNK(info.st_mode)),
        "mode": int(mode),
        "mode_text": oct(mode),
        "bytes": _int(info.st_size, 0, 0, 10**12),
    }


def _read_regular_json(path: Path) -> tuple[dict[str, Any], str, int | None]:
    """Read one known local JSON document without following a symlink."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return {}, "not a regular file", None
        fd = os.open(path, flags)
    except OSError:
        return {}, "missing", None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return {}, "not a regular file", None
        if info.st_size > MAX_STATE_FILE_BYTES:
            return {}, "too large", None
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            fd = -1
            raw = json.load(handle)
        if not isinstance(raw, dict):
            return {}, "not an object", None
        version = _int(raw.get("schema_version", 0), 0, 0, 10**6)
        return raw, "", version or None
    except (OSError, ValueError, UnicodeError) as exc:
        return {}, f"invalid JSON: {type(exc).__name__}", None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _safe_state_inventory(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str, dict[str, Path]]:
    """Inventory known state, quarantine and backup files without raw paths."""
    inventory: list[dict[str, Any]] = []
    paths: dict[str, Path] = {}
    for index, (name, expected) in enumerate(KNOWN_STATE_FILES.items(), start=1):
        path = root / name
        _document, error, version = _read_regular_json(path)
        meta = _lstat_regular(path)
        inventory.append({
            "id": f"state-{index:03d}",
            "kind": "state",
            "exists": meta["exists"],
            "is_regular": meta["is_regular"],
            "is_symlink": meta["is_symlink"],
            "mode": meta["mode_text"],
            "private": os.name == "nt" or not meta["exists"] or meta["mode"] == EXPECTED_FILE_MODE,
            "bytes": meta["bytes"],
            "schema_version": version,
            "expected_schema_version": expected,
            "valid_json": meta["exists"] and not error,
            "valid_document": meta["exists"] and not error,
            "note": _redact_text(error, limit=120),
        })
        paths[f"state-{index:03d}"] = path

    quarantine: list[dict[str, Any]] = []
    remaining = MAX_ITEMS - len(inventory)
    try:
        for path in sorted(root.iterdir()):
            if len(quarantine) >= remaining:
                break
            if not QUARANTINE_RE.search(path.name):
                continue
            meta = _lstat_regular(path)
            if not meta["is_regular"]:
                continue
            quarantine.append({
                "id": f"quarantine-{len(quarantine) + 1:03d}",
                "kind": "quarantine",
                "exists": True,
                "is_regular": True,
                "is_symlink": False,
                "mode": meta["mode_text"],
                "private": os.name == "nt" or meta["mode"] == EXPECTED_FILE_MODE,
                "bytes": meta["bytes"],
                "schema_version": None,
                "expected_schema_version": None,
                "valid_json": False,
                "valid_document": False,
                "note": "",
            })
            paths[quarantine[-1]["id"]] = path
    except OSError:
        pass

    backup: list[dict[str, Any]] = []
    remaining = MAX_ITEMS - len(inventory) - len(quarantine)
    try:
        for path in sorted(root.glob("*.whatsduobak")):
            if len(backup) >= remaining:
                break
            meta = _lstat_regular(path)
            if not meta["is_regular"]:
                continue
            backup.append({
                "id": f"backup-{len(backup) + 1:03d}",
                "kind": "backup",
                "exists": True,
                "is_regular": True,
                "is_symlink": False,
                "mode": meta["mode_text"],
                "private": os.name == "nt" or meta["mode"] == EXPECTED_FILE_MODE,
                "bytes": meta["bytes"],
                "schema_version": None,
                "expected_schema_version": None,
                "valid_json": False,
                "valid_document": False,
                "note": "",
            })
            paths[backup[-1]["id"]] = path
    except OSError:
        pass

    try:
        root_mode = oct(stat.S_IMODE(root.lstat().st_mode))
    except OSError:
        root_mode = ""
    return inventory + quarantine + backup, quarantine, backup, root_mode, paths


def _chmod_regular_file_private(path: Path) -> None:
    """Normalise one regular file without following a last-component symlink."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("path is not a regular file")
        os.fchmod(fd, EXPECTED_FILE_MODE)
    finally:
        os.close(fd)


def _decorate_files(files: list[dict[str, Any]], policy: ConfigConformancePolicy) -> list[dict[str, Any]]:
    """Add bounded, fixed status labels without exposing raw paths."""
    for item in files:
        if item.get("is_symlink"):
            status, detail = "error", "Symbolic-link file path; left untouched."
        elif not item.get("exists"):
            status, detail = "error", "Expected local file is missing; left untouched."
        elif not item.get("is_regular"):
            status, detail = "error", "Path is not a regular file; left untouched."
        elif not item.get("private") and policy.strict:
            status, detail = "warn", "File is group/world accessible."
        elif not item.get("private"):
            status, detail = "info", "File permissions are relaxed but strict mode is off."
        else:
            status, detail = "ok", "File mode is private."
        item["status"] = status
        item["detail"] = _redact_text(detail, limit=200)
    return files


def _finding(
    finding_id: str,
    code: str,
    status: str,
    title: str,
    detail: str,
    count: int = 1,
) -> dict[str, Any]:
    return {
        "id": _safe_group_key(finding_id, "finding"),
        "code": code if code in ALLOWED_FINDING_CODES else "capability_finding",
        "status": status if status in ALLOWED_STATUSES else "info",
        "title": _redact_text(title, "Finding", 120),
        "detail": _redact_text(detail, limit=200),
        "count": _int(count, 1, 1, MAX_ITEMS),
    }


def _action(action_id: str, *, before: int, dry_run: bool, status: str, detail: str) -> dict[str, Any]:
    return {
        "id": _safe_group_key(action_id, "normalize"),
        "target": "file",
        "field": "mode",
        "before": _int(before, 0, 0, 0o7777),
        "after": EXPECTED_FILE_MODE,
        "limit": 1,
        "dry_run": bool(dry_run),
        "status": status if status in ALLOWED_ACTION_STATUSES else "skipped",
        "detail": detail,
    }


def _config_findings(context: Mapping[str, Any], policy: ConfigConformancePolicy) -> list[dict[str, Any]]:
    raw = _as_dict(context.get("config_document"))
    raw_settings = _as_dict(raw.get("settings"))
    known_keys = {field.name for field in fields(AppSettings)}
    unknown_setting_count = len(set(raw_settings) - known_keys)
    invalid_setting_count = 0
    for field in fields(AppSettings):
        if field.name not in raw_settings:
            continue
        value = raw_settings[field.name]
        if field.type == "bool" and not isinstance(value, bool):
            invalid_setting_count += 1
        elif field.type == "int" and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            invalid_setting_count += 1
        elif field.type == "str" and not isinstance(value, str):
            invalid_setting_count += 1

    defaults = default_shortcuts()
    raw_shortcuts = _as_dict(raw_settings.get("shortcuts"))
    unknown_shortcut_count = len(set(raw_shortcuts) - set(defaults))
    invalid_shortcut_count = sum(
        1
        for key, value in raw_shortcuts.items()
        if not isinstance(key, str)
        or not isinstance(value, str)
        or not value.strip()
        or len(value) > 64
        or any(ord(char) < 32 for char in value)
    )
    sequences = [value.casefold() for value in raw_shortcuts.values() if isinstance(value, str)]
    duplicate_shortcut_count = len(sequences) - len(set(sequences))

    accounts = context.get("accounts")
    if not isinstance(accounts, list):
        accounts = raw.get("accounts", [])
    if not isinstance(accounts, list):
        accounts = []
    valid_ids: list[str] = []
    names: list[str] = []
    invalid_account_id_count = 0
    for account in accounts[:policy.max_files]:
        if not isinstance(account, dict):
            invalid_account_id_count += 1
            continue
        account_id = account.get("id")
        name = account.get("name")
        if isinstance(account_id, str) and SAFE_ID.fullmatch(account_id):
            valid_ids.append(account_id)
        else:
            invalid_account_id_count += 1
        if isinstance(name, str) and name.strip():
            names.append(name.strip().casefold())
    duplicate_account_id_count = len(valid_ids) - len(set(valid_ids))
    duplicate_account_name_count = len(names) - len(set(names))

    findings: list[dict[str, Any]] = []
    if invalid_account_id_count:
        findings.append(_finding(
            "invalid-account-ids", "invalid_account_id", "error",
            "Unsafe account identifiers", "One or more configured account identifiers are unsafe.",
            invalid_account_id_count,
        ))
    if duplicate_account_id_count:
        findings.append(_finding(
            "duplicate-account-ids", "duplicate_account_id", "error",
            "Duplicate account identifiers", "Duplicate account identifiers would share a profile.",
            duplicate_account_id_count,
        ))
    if duplicate_account_name_count:
        findings.append(_finding(
            "duplicate-account-names", "duplicate_account_name", "warn",
            "Duplicate account names", "Duplicate display names are ambiguous in local navigation.",
            duplicate_account_name_count,
        ))
    if unknown_setting_count:
        findings.append(_finding(
            "unknown-settings", "unknown_setting", "warn",
            "Unknown settings keys", "Unknown keys are ignored by the typed settings model.",
            unknown_setting_count,
        ))
    if invalid_setting_count:
        findings.append(_finding(
            "invalid-settings", "invalid_setting", "warn",
            "Invalid settings values", "One or more settings values have an unexpected type.",
            invalid_setting_count,
        ))
    if unknown_shortcut_count:
        findings.append(_finding(
            "unknown-shortcuts", "unknown_shortcut", "warn",
            "Unknown shortcut keys", "Unknown shortcut keys are not bound by the application.",
            unknown_shortcut_count,
        ))
    if duplicate_shortcut_count:
        findings.append(_finding(
            "duplicate-shortcuts", "duplicate_shortcut", "warn",
            "Duplicate shortcut sequences", "Duplicate shortcut sequences can shadow one another.",
            duplicate_shortcut_count,
        ))
    if invalid_shortcut_count:
        findings.append(_finding(
            "invalid-shortcuts", "invalid_shortcut", "warn",
            "Invalid shortcut sequences", "One or more shortcut values are empty or unsafe.",
            invalid_shortcut_count,
        ))
    return findings[:policy.max_findings]


def _file_findings(
    files: list[dict[str, Any]],
    capability: dict[str, Any],
    policy: ConfigConformancePolicy,
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    non_private = sum(1 for item in files if not item.get("private"))
    if non_private and policy.strict:
        findings.append(_finding(
            "non-private-files", "non_private_file", "warn",
            "Relaxed local file modes", "Known local files are group/world accessible.",
            non_private,
        ))
    future = sum(
        1 for item in files
        if item.get("kind") == "state"
        and isinstance(item.get("schema_version"), int)
        and isinstance(item.get("expected_schema_version"), int)
        and item["schema_version"] > item["expected_schema_version"]
    )
    if future:
        findings.append(_finding(
            "future-schemas", "future_schema", "error",
            "Future state schemas", "Newer state documents are reported and preserved.",
            future,
        ))
    invalid_json = sum(
        1 for item in files
        if item.get("kind") == "state" and item.get("exists") and not item.get("valid_json")
    )
    if invalid_json:
        findings.append(_finding(
            "invalid-json", "invalid_json", "error",
            "Unreadable state documents", "Invalid local JSON documents are reported and preserved.",
            invalid_json,
        ))
    quarantine = sum(1 for item in files if item.get("kind") == "quarantine")
    if quarantine:
        findings.append(_finding(
            "quarantine-files", "quarantine_file", "info",
            "Quarantine files", "Quarantine files are listed and preserved, never deleted.",
            quarantine,
        ))
    backup = sum(1 for item in files if item.get("kind") == "backup")
    if backup:
        findings.append(_finding(
            "backup-files", "backup_file", "info",
            "Encrypted backup files", "Backup metadata is listed; backups are never decrypted.",
            backup,
        ))
    capability_findings = len(capability.get("findings", [])) if capability.get("available") else 0
    if capability_findings:
        findings.append(_finding(
            "capability-findings", "capability_finding", "warn",
            "Capability boundary findings", "Static source scan found restricted call patterns.",
            capability_findings,
        ))
    return findings[:policy.max_findings]


def _compute_scan(
    root: Path,
    context: Mapping[str, Any],
    policy: ConfigConformancePolicy,
    *,
    apply: bool,
) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]],
    str, dict[str, Any], list[str], int,
]:
    files, _quarantine, _backup, root_mode, all_paths = _safe_state_inventory(root)
    files = _decorate_files(files[:policy.max_files], policy)
    capability = scan_capability_sources(
        Path(context.get("source_root") or Path(__file__).resolve().parents[1])
    )
    findings = _config_findings(context, policy)
    findings += _file_findings(files, capability, policy)
    findings = findings[:policy.max_findings]

    actions: list[dict[str, Any]] = []
    write_errors: list[str] = []
    normalized = 0

    for item in files[:MAX_ACTIONS]:
        file_id = _text(item.get("id", ""), limit=64)
        path = all_paths.get(file_id)
        before = int(item.get("mode"), 8) if item.get("mode") else 0
        if not policy.enabled:
            actions.append(_action(
                f"normalize-{file_id}", before=before, dry_run=policy.dry_run,
                status="skipped", detail="Config conformance controls are disabled.",
            ))
            continue
        if not item.get("exists") or not item.get("is_regular") or item.get("is_symlink"):
            actions.append(_action(
                f"normalize-{file_id}", before=before, dry_run=policy.dry_run,
                status="skipped", detail="Unsafe or missing file path; left untouched.",
            ))
            continue
        if item.get("private") or os.name == "nt":
            actions.append(_action(
                f"normalize-{file_id}", before=before, dry_run=policy.dry_run,
                status="skipped", detail="File is already private.",
            ))
            continue
        if path is None:
            actions.append(_action(
                f"normalize-{file_id}", before=before, dry_run=policy.dry_run,
                status="skipped", detail="No safe file path is available.",
            ))
            continue
        if apply:
            try:
                _chmod_regular_file_private(path)
                normalized += 1
                actions.append(_action(
                    f"normalize-{file_id}", before=before, dry_run=False,
                    status="applied", detail="Normalized file mode to 0600.",
                ))
            except OSError as exc:
                write_errors.append(f"{file_id}: {type(exc).__name__}")
                actions.append(_action(
                    f"normalize-{file_id}", before=before, dry_run=False,
                    status="error", detail="Could not normalize file permissions.",
                ))
        else:
            actions.append(_action(
                f"normalize-{file_id}", before=before, dry_run=True,
                status="planned", detail="Would normalize file mode to 0600.",
            ))
    return (
        files, actions[:MAX_ACTIONS], findings,
        root_mode, capability, write_errors, normalized,
    )


# -- report construction ----------------------------------------------------

def _finding_count(findings: list[dict[str, Any]], code: str) -> int:
    return sum(
        _int(item.get("count", 0), 0, 0, MAX_ITEMS)
        for item in findings
        if isinstance(item, dict) and item.get("code") == code
    )


def _build_checks(
    *,
    policy: ConfigConformancePolicy,
    files: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    root_mode: str,
    capability: dict[str, Any],
    write_errors: list[str],
    apply: bool,
) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []
    checks.append(_check(
        "policy.enabled", "ok" if policy.enabled else "warn", "Conformance controls",
        "Enabled for local configuration and state audits." if policy.enabled
        else "Disabled by settings; no file modes were changed.",
    ))
    checks.append(_check(
        "policy.strict", "info" if policy.strict else "warn", "Strict conformance",
        "Relaxed file modes and schema issues are reported." if policy.strict
        else "Relaxed file modes are informational only.",
    ))
    checks.append(_check(
        "config.schema", "ok", "Config schema", f"Expected schema v{SCHEMA_VERSION}; additive settings are safe.",
    ))
    checks.append(_check(
        "config.accounts", "ok" if not _finding_count(findings, "invalid_account_id") and not _finding_count(findings, "duplicate_account_id") else "error",
        "Account identifiers",
        "All configured identifiers are safe and distinct." if not _finding_count(findings, "invalid_account_id") and not _finding_count(findings, "duplicate_account_id")
        else "Unsafe or duplicate identifiers were found.",
    ))
    settings_issues = sum(
        _finding_count(findings, code)
        for code in ("unknown_setting", "invalid_setting", "unknown_shortcut", "duplicate_shortcut", "invalid_shortcut")
    )
    checks.append(_check(
        "config.settings", "ok" if not settings_issues else "warn", "Settings and shortcuts",
        "Known typed settings and shortcut keys are used." if not settings_issues
        else f"{settings_issues} settings/shortcut finding(s) reported.",
    ))
    future = sum(
        1 for item in files
        if item.get("kind") == "state"
        and isinstance(item.get("schema_version"), int)
        and isinstance(item.get("expected_schema_version"), int)
        and item["schema_version"] > item["expected_schema_version"]
    )
    checks.append(_check(
        "state.schemas", "ok" if not future else "error", "State schemas",
        "Known state documents use supported schema versions." if not future
        else f"{future} future-schema document(s) reported and preserved.",
    ))
    invalid_json = sum(
        1 for item in files
        if item.get("kind") == "state" and item.get("exists") and not item.get("valid_json")
    )
    checks.append(_check(
        "state.json", "ok" if not invalid_json else "error", "State JSON",
        "Known state documents are readable JSON objects." if not invalid_json
        else f"{invalid_json} unreadable state document(s) reported.",
    ))
    non_private = sum(1 for item in files if not item.get("private"))
    checks.append(_check(
        "state.modes", "ok" if not non_private or not policy.strict else "warn", "Local file modes",
        f"{non_private} known local file(s) have non-0600 modes; contents were not changed.",
    ))
    quarantine_count = sum(1 for item in files if item.get("kind") == "quarantine")
    checks.append(_check(
        "state.quarantine", "ok" if not quarantine_count else "info", "Quarantine files",
        f"{quarantine_count} quarantine file(s) listed; they are preserved, never deleted.",
    ))
    backup_count = sum(1 for item in files if item.get("kind") == "backup")
    checks.append(_check(
        "state.backups", "ok" if not backup_count else "info", "Encrypted backups",
        f"{backup_count} encrypted backup file(s) listed by metadata only; none decrypted.",
    ))
    directory_ok = os.name == "nt" or root_mode in ("", "0o700")
    directory_status = "ok" if directory_ok else ("warn" if policy.strict else "info")
    checks.append(_check(
        "state.directory", directory_status, "Data directory permissions",
        f"Data directory mode is {root_mode or 'unknown'}; expected 0o700 on POSIX.",
    ))
    capability_findings = len(capability.get("findings", [])) if capability.get("available") else 0
    checks.append(_check(
        "capability.boundary", "ok" if capability.get("available") and not capability_findings else "warn",
        "Capability boundaries",
        "No JavaScript-injection or TLS-bypass call patterns found." if not capability_findings
        else f"{capability_findings} capability-boundary finding(s) found in local source files.",
    ))
    errors = [item for item in actions if item.get("status") == "error"]
    checks.append(_check(
        "integrity.errors", "ok" if not errors and not write_errors else "error", "Integrity errors",
        "No file-mode normalisation action failed." if not errors and not write_errors
        else f"{len(errors)} action(s) and {len(write_errors)} write error(s) reported.",
    ))
    checks.append(_check(
        "integrity.apply", "info" if not apply else "ok", "Apply mode",
        "This is a dry-run audit." if not apply else "Explicit file-mode normalisation completed.",
    ))
    checks.append(_check(
        "privacy.telemetry", "ok", "Telemetry", "No telemetry or network request is made by conformance tooling.",
    ))
    checks.append(_check(
        "privacy.redaction", "info", "Redaction",
        "Report contains counts and fixed labels only; no account, workspace or message identifiers.",
    ))
    return checks[:MAX_CHECKS]


def _summary_from(
    *,
    checks: list[dict[str, str]],
    files: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    capability: dict[str, Any],
    policy: ConfigConformancePolicy,
    apply: bool,
) -> dict[str, Any]:
    counts = {status: sum(1 for item in checks if item.get("status") == status) for status in ALLOWED_STATUSES}
    return {
        "overall_status": _overall_status(checks),
        "check_counts": counts,
        "file_count": len(files),
        "finding_count": len(findings),
        "action_count": len(actions),
        "proposed_normalization_count": sum(
            1 for item in actions if item.get("status") in {"planned", "applied"}
        ),
        "applied_normalization_count": sum(1 for item in actions if item.get("status") == "applied"),
        "skipped_action_count": sum(1 for item in actions if item.get("status") == "skipped"),
        "capability_findings": len(capability.get("findings", [])) if capability.get("available") else 0,
        "invalid_account_id_count": _finding_count(findings, "invalid_account_id"),
        "duplicate_account_id_count": _finding_count(findings, "duplicate_account_id"),
        "duplicate_account_name_count": _finding_count(findings, "duplicate_account_name"),
        "unknown_setting_count": _finding_count(findings, "unknown_setting"),
        "invalid_setting_count": _finding_count(findings, "invalid_setting"),
        "unknown_shortcut_count": _finding_count(findings, "unknown_shortcut"),
        "duplicate_shortcut_count": _finding_count(findings, "duplicate_shortcut"),
        "invalid_shortcut_count": _finding_count(findings, "invalid_shortcut"),
        "future_schema_count": _finding_count(findings, "future_schema"),
        "invalid_json_count": _finding_count(findings, "invalid_json"),
        "non_private_file_count": sum(1 for item in files if not item.get("private")),
        "quarantine_file_count": sum(1 for item in files if item.get("kind") == "quarantine"),
        "backup_file_count": sum(1 for item in files if item.get("kind") == "backup"),
        "dry_run": bool(policy.dry_run),
        "apply_mode": bool(apply),
    }


def _make_report(
    context: Mapping[str, Any],
    *,
    policy: ConfigConformancePolicy,
    files: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    root_mode: str,
    capability: dict[str, Any],
    write_errors: list[str],
    apply: bool,
) -> dict[str, Any]:
    checks = _build_checks(
        policy=policy, files=files, findings=findings, actions=actions,
        root_mode=root_mode, capability=capability,
        write_errors=write_errors, apply=apply,
    )
    summary = _summary_from(
        checks=checks, files=files, findings=findings, actions=actions,
        capability=capability, policy=policy, apply=apply,
    )
    root = Path(context.get("root") or Path.cwd())
    app = {
        "name": "WhatsDuo",
        "version": _text(context.get("version", "unknown"), "unknown", 32),
        "config_schema": SCHEMA_VERSION,
        "report_format": FORMAT,
        "platform": _redact_text(context.get("platform", platform.system()), platform.system(), 32),
        "python_version": _redact_text(context.get("python_version", platform.python_version()), platform.python_version(), 32),
        "qt_version": _redact_text(context.get("qt_version", ""), limit=32),
        "source": context.get("source", "test") if context.get("source") in ALLOWED_SOURCES else "test",
        "data_dir": _redact_text(sanitize_path(root), "<unknown>", 200),
    }
    return {
        "format": FORMAT,
        "schema_version": SCHEMA_VERSION_REPORT,
        "generated_at": _iso(context.get("now")),
        "scope": (
            "Local, user-initiated configuration and state conformance audit. "
            "No network request was made and no telemetry was collected. No "
            "account, workspace or message identifiers, chat content, "
            "credentials, cookies, encrypted backup plaintext or absolute home "
            "paths are included. File-mode normalisation is explicit and never "
            "modifies file contents, decrypts backups or deletes quarantine files."
        ),
        "app": app,
        "policy": policy.to_dict(),
        "summary": summary,
        "files": files[:MAX_ITEMS],
        "findings": findings[:MAX_ITEMS],
        "actions": actions[:MAX_ITEMS],
        "checks": checks,
        "capability_scan": capability,
        "privacy": {
            "network_request_performed": False,
            "telemetry_collected": False,
            "chat_content_accessed": False,
            "credentials_accessed": False,
            "cookies_accessed": False,
            "account_identifiers_included": False,
            "absolute_home_paths_included": False,
            "config_contents_exported": False,
            "encrypted_backups_decrypted": False,
            "file_contents_modified": False,
            "quarantine_files_deleted": False,
            "backup_files_deleted": False,
        },
        "limitations": [
            "Only configuration shape, typed settings, shortcut keys, bounded local JSON state metadata, quarantine filenames and encrypted backup file metadata are inspected; Chromium profile contents, cookies, caches, downloads and chat content are never read.",
            "Encrypted backups are never decrypted and their plaintext configuration is never included in a report.",
            "Quarantine files and backup files are listed for local inspection and are never deleted by this tool.",
            "Dry-run is the default; explicit apply only normalises known local file modes to 0600 on POSIX and never changes file contents.",
            "The verifier checks structure, bounds and privacy invariants, not live desktop behaviour, QtWebEngine profile validity or every possible source vulnerability.",
            "This report is not a backup, restore tool, signed attestation, security audit or live WhatsApp Web connection check.",
        ],
        "redactions": [
            "Account names and account identifiers",
            "Workspace names and workspace identifiers",
            "Notification titles and bodies",
            "PIN verifier, Secret Service values and AI keys",
            "Chromium cookies, session tokens and profile contents",
            "Chat content, DOM state and live web-view contents",
            "Absolute home paths and external data-directory paths",
            "Encrypted backup filenames and plaintext contents",
        ],
    }


def build_config_conformance_report(context: Mapping[str, Any]) -> dict[str, Any]:
    """Build a bounded dry-run conformance audit; never writes local state."""
    policy = context.get("policy") or ConfigConformancePolicy.from_settings(context.get("settings") or {})
    if not isinstance(policy, ConfigConformancePolicy):
        policy = ConfigConformancePolicy.from_settings(context.get("settings") or {})
    policy = replace(policy, dry_run=True, normalize_file_modes=False)
    root = Path(context.get("root") or Path.cwd())
    (
        files, actions, findings,
        root_mode, capability, write_errors, _normalized,
    ) = _compute_scan(root, context, policy, apply=False)
    return _make_report(
        context, policy=policy, files=files, actions=actions,
        findings=findings, root_mode=root_mode, capability=capability,
        write_errors=write_errors, apply=False,
    )


def apply_config_conformance_plan(root: Any, context: Mapping[str, Any]) -> dict[str, Any]:
    """Explicitly normalise known local file modes and return an audit."""
    policy = context.get("policy") or ConfigConformancePolicy.from_settings(context.get("settings") or {})
    if not isinstance(policy, ConfigConformancePolicy):
        policy = ConfigConformancePolicy.from_settings(context.get("settings") or {})
    policy = replace(policy, dry_run=False, normalize_file_modes=True)
    base = Path(root)
    (
        files, actions, findings,
        root_mode, capability, write_errors, _normalized,
    ) = _compute_scan(base, context, policy, apply=True)
    merged = dict(context)
    merged["root"] = base
    return _make_report(
        merged, policy=policy, files=files, actions=actions,
        findings=findings, root_mode=root_mode, capability=capability,
        write_errors=write_errors, apply=True,
    )


def config_conformance_context_from_root(
    root: Any,
    *,
    version: str,
    qt_version: str = "",
    source: str = "offline-cli",
    now: Any = None,
    settings: Any = None,
    source_root: Any | None = None,
) -> dict[str, Any]:
    """Build a read-only offline context; never writes or opens a socket."""
    base = Path(root)
    config, _error, _config_version = _read_regular_json(base / "config.json")
    raw_settings = config.get("settings", {}) if isinstance(config.get("settings", {}), dict) else {}
    resolved_settings = settings or AppSettings.from_dict(raw_settings)
    accounts = config.get("accounts", []) if isinstance(config.get("accounts", []), list) else []
    return {
        "root": base,
        "source_root": Path(source_root) if source_root else Path(__file__).resolve().parents[1],
        "version": version,
        "qt_version": qt_version,
        "source": source,
        "now": now,
        "platform": platform.system(),
        "python_version": platform.python_version(),
        "settings": resolved_settings,
        "policy": ConfigConformancePolicy.from_settings(resolved_settings),
        "config_document": config,
        "raw_settings": raw_settings,
        "accounts": accounts,
        "shortcuts": raw_settings.get("shortcuts", {}) if isinstance(raw_settings.get("shortcuts", {}), dict) else {},
    }


# -- rendering, export and verification ------------------------------------

def _write_report_atomic(path: Path, payload: str) -> None:
    """Write a 0600 report without changing an existing parent directory's mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".config-conformance-", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "nt":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def report_to_markdown(document: Mapping[str, Any]) -> str:
    app = _as_dict(document.get("app"))
    summary = _as_dict(document.get("summary"))
    policy = _as_dict(document.get("policy"))
    lines = [
        "# WhatsDuo local configuration conformance report",
        "",
        f"- Generated: {_redact_text(document.get('generated_at', ''), 'unknown', 64)}",
        f"- Version: {_redact_text(app.get('version', 'unknown'), 'unknown', 32)}",
        f"- Source: {_redact_text(app.get('source', 'unknown'), 'unknown', 32)}",
        f"- Overall status: **{_redact_text(summary.get('overall_status', 'unknown'), 'unknown', 16).upper()}**",
        f"- Dry run: {'yes' if summary.get('dry_run') else 'no'}",
        f"- Data directory: {_redact_text(app.get('data_dir', '<unknown>'), '<unknown>', 200)}",
        "",
        f"_{_redact_text(document.get('scope', ''), limit=MAX_TEXT)}_",
        "",
        "## Summary",
        "",
        f"- Local files: {_int(summary.get('file_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Findings: {_int(summary.get('finding_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Proposed normalisations: {_int(summary.get('proposed_normalization_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Applied normalisations: {_int(summary.get('applied_normalization_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Quarantine files: {_int(summary.get('quarantine_file_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Encrypted backups: {_int(summary.get('backup_file_count', 0), 0, 0, MAX_ITEMS)}",
        "",
        "## Policy",
        "",
    ]
    for key in ("enabled", "strict", "dry_run", "normalize_file_modes", "max_files", "max_findings"):
        lines.append(f"- {key}: {policy.get(key, '—')}")
    lines.extend(["", "## Local files", ""])
    for item in list(document.get("files", []) or [])[:MAX_ITEMS]:
        entry = _as_dict(item)
        lines.append(
            f"- **{_redact_text(entry.get('status', 'info'), 'info', 16).upper()}** "
            f"{_redact_text(entry.get('id', 'unknown'), 'unknown', 40)} / "
            f"{_redact_text(entry.get('kind', 'state'), 'state', 24)}: "
            f"mode {_redact_text(entry.get('mode', 'unknown'), 'unknown', 16)}, "
            f"private {'yes' if entry.get('private') else 'no'}, "
            f"bytes {_int(entry.get('bytes', 0), 0, 0, 10**12)}."
        )
    lines.extend(["", "## Findings", ""])
    for item in list(document.get("findings", []) or [])[:MAX_ITEMS]:
        finding = _as_dict(item)
        lines.append(
            f"- **{_redact_text(finding.get('status', 'info'), 'info', 16).upper()}** "
            f"{_redact_text(finding.get('title', 'Finding'), 'Finding', 120)} "
            f"(count {_int(finding.get('count', 1), 1, 1, MAX_ITEMS)}): "
            f"{_redact_text(finding.get('detail', ''), limit=200)}"
        )
    lines.extend(["", "## State schemas", ""])
    for item in list(document.get("files", []) or [])[:MAX_ITEMS]:
        entry = _as_dict(item)
        if entry.get("kind") != "state":
            continue
        lines.append(
            f"- {_redact_text(entry.get('id', 'unknown'), 'unknown', 40)}: "
            f"schema {entry.get('schema_version') if entry.get('schema_version') is not None else '—'} / "
            f"expected {entry.get('expected_schema_version') if entry.get('expected_schema_version') is not None else '—'}, "
            f"valid JSON {'yes' if entry.get('valid_json') else 'no'}, "
            f"note {_redact_text(entry.get('note', ''), limit=120)}"
        )
    quarantine = [item for item in list(document.get("files", []) or [])[:MAX_ITEMS] if _as_dict(item).get("kind") == "quarantine"]
    backup = [item for item in list(document.get("files", []) or [])[:MAX_ITEMS] if _as_dict(item).get("kind") == "backup"]
    lines.extend(["", "## Backup & quarantine", ""])
    lines.append(f"- Quarantine files preserved: {len(quarantine)}")
    lines.append(f"- Encrypted backup files listed by metadata only: {len(backup)}")
    lines.append("- No backup was decrypted and no quarantine or backup file was deleted.")
    capability = _as_dict(document.get("capability_scan"))
    lines.extend([
        "", "## Capability scan", "",
        f"- Source files scanned: {_int(capability.get('files_scanned', 0), 0, 0, 10**6)}",
        f"- Findings: {len(capability.get('findings', []) or [])}",
        "", "## Privacy", "",
        "- Network request performed: no",
        "- Telemetry collected: no",
        "- Config contents exported: no",
        "- Encrypted backups decrypted: no",
        "- Chat content accessed: no",
        "- Credentials accessed: no",
        "- Cookies accessed: no",
        "- Account identifiers included: no",
        "- Absolute home paths included: no",
        "- File contents modified: no",
        "- Quarantine files deleted: no",
        "- Backup files deleted: no",
        "", "## Limitations", "",
    ])
    for item in list(document.get("limitations", []) or [])[:20]:
        lines.append(f"- {_redact_text(item, limit=400)}")
    lines.extend(["", "## Redactions", ""])
    for item in list(document.get("redactions", []) or [])[:20]:
        lines.append(f"- {_redact_text(item, limit=400)}")
    lines.append("")
    return "\n".join(lines)


def export_config_conformance_report(path: Any, document: Mapping[str, Any], fmt: str | None = None) -> Path:
    issues = validate_config_conformance_report(document)
    if issues:
        raise ConfigConformanceError("; ".join(issues[:5]))
    target = Path(path)
    chosen = (fmt or target.suffix.lstrip(".") or "json").lower()
    if chosen in {"md", "markdown"}:
        payload = report_to_markdown(document)
    elif chosen == "json":
        payload = json.dumps(dict(document), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    else:
        raise ConfigConformanceError(f"Unsupported conformance report format: {chosen}")
    _write_report_atomic(target, payload)
    return target


def validate_config_conformance_report(document: Any) -> list[str]:
    issues: list[str] = []
    if not isinstance(document, dict):
        return ["report must be a JSON object"]
    try:
        serialized = json.dumps(document, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError, OverflowError) as exc:
        return [f"report is not JSON serializable: {type(exc).__name__}"]
    if len(serialized.encode("utf-8")) > MAX_REPORT_BYTES:
        issues.append("report exceeds the maximum size")
    issues.extend(_forbidden_keys(document))
    if document.get("format") != FORMAT:
        issues.append("unsupported report format")
    if document.get("schema_version") != SCHEMA_VERSION_REPORT:
        issues.append("unsupported report schema version")
    generated = _text(document.get("generated_at", ""), limit=64)
    try:
        dt.datetime.fromisoformat(generated.replace("Z", "+00:00"))
    except ValueError:
        issues.append("generated_at is not an ISO timestamp")
    scope = _text(document.get("scope", ""), limit=MAX_TEXT).casefold()
    if "local" not in scope or "no network request" not in scope:
        issues.append("scope must describe a local, no-network report")
    app = _as_dict(document.get("app"))
    if not SEMVER_RE.match(_text(app.get("version", ""), limit=32)):
        issues.append("app.version is not a semantic version")
    if app.get("source") not in ALLOWED_SOURCES:
        issues.append("app.source is invalid")
    if _int(app.get("config_schema", 0), 0, 0, 100) != SCHEMA_VERSION:
        issues.append("app.config_schema is invalid")
    for key in ("app", "policy", "summary", "capability_scan", "privacy"):
        if not isinstance(document.get(key), dict):
            issues.append(f"missing or invalid section: {key}")
    for key in ("files", "findings", "actions", "checks", "limitations", "redactions"):
        if not isinstance(document.get(key), list):
            issues.append(f"missing or invalid list: {key}")
    policy = _as_dict(document.get("policy"))
    policy_obj = ConfigConformancePolicy(
        enabled=_bool(policy.get("enabled"), True),
        strict=_bool(policy.get("strict"), True),
        dry_run=_bool(policy.get("dry_run"), True),
        normalize_file_modes=_bool(policy.get("normalize_file_modes"), False),
        max_files=_int(policy.get("max_files"), MAX_FILES, 1, MAX_FILES),
        max_findings=_int(policy.get("max_findings"), MAX_FINDINGS, 1, MAX_FINDINGS),
    )
    issues.extend(f"policy: {item}" for item in policy_obj.validate())
    if isinstance(document.get("capability_scan"), dict):
        capability = document["capability_scan"]
        for key in ("available", "files_scanned", "findings"):
            if key not in capability:
                issues.append(f"capability_scan is missing {key}")
    privacy = _as_dict(document.get("privacy"))
    expected_privacy = {
        "network_request_performed": False,
        "telemetry_collected": False,
        "chat_content_accessed": False,
        "credentials_accessed": False,
        "cookies_accessed": False,
        "account_identifiers_included": False,
        "absolute_home_paths_included": False,
        "config_contents_exported": False,
        "encrypted_backups_decrypted": False,
        "file_contents_modified": False,
        "quarantine_files_deleted": False,
        "backup_files_deleted": False,
    }
    for key, expected in expected_privacy.items():
        if privacy.get(key) is not expected:
            issues.append(f"privacy.{key} must be false")
    for key in ("limitations", "redactions"):
        value = document.get(key)
        if isinstance(value, list) and (not value or len(value) > 20):
            issues.append(f"{key} must be a non-empty bounded list")

    files = document.get("files")
    if isinstance(files, list):
        if not files or len(files) > MAX_ITEMS:
            issues.append("files must be a non-empty bounded list")
        ids: set[str] = set()
        for index, item in enumerate(files):
            entry = _as_dict(item)
            file_id = _text(entry.get("id", ""), limit=64)
            if not file_id or file_id in ids:
                issues.append(f"duplicate or missing file id at index {index}")
            ids.add(file_id)
            for key in (
                "id", "kind", "exists", "is_regular", "is_symlink", "mode",
                "private", "bytes", "schema_version", "expected_schema_version",
                "valid_json", "valid_document", "note", "status", "detail",
            ):
                if key not in entry:
                    issues.append(f"files[{index}] is missing {key}")
            if "path" in entry or "name" in entry or "account_id" in entry:
                issues.append(f"files[{index}] must not contain raw path or identifier keys")
            if entry.get("kind") not in ALLOWED_KINDS:
                issues.append(f"invalid file kind at index {index}")
            if entry.get("status") not in ALLOWED_FILE_STATUSES:
                issues.append(f"invalid file status at index {index}")
    findings = document.get("findings")
    if isinstance(findings, list):
        if len(findings) > MAX_ITEMS:
            issues.append("findings must be a bounded list")
        finding_ids: set[str] = set()
        for index, item in enumerate(findings):
            finding = _as_dict(item)
            finding_id = _text(finding.get("id", ""), limit=120)
            if not finding_id or finding_id in finding_ids:
                issues.append(f"duplicate or missing finding id at index {index}")
            finding_ids.add(finding_id)
            for key in ("id", "code", "status", "title", "detail", "count"):
                if key not in finding:
                    issues.append(f"findings[{index}] is missing {key}")
            if not isinstance(finding.get("count"), int) or finding.get("count", 0) < 1:
                issues.append(f"findings[{index}].count must be a positive integer")
            if finding.get("status") not in ALLOWED_STATUSES:
                issues.append(f"invalid finding status at index {index}")
            if finding.get("code") not in ALLOWED_FINDING_CODES:
                issues.append(f"invalid finding code at index {index}")
            if not _text(finding.get("title", ""), limit=120):
                issues.append(f"missing finding title at index {index}")
    actions = document.get("actions")
    if isinstance(actions, list):
        if not actions or len(actions) > MAX_ITEMS:
            issues.append("actions must be a non-empty bounded list")
        action_ids: set[str] = set()
        for index, item in enumerate(actions):
            action = _as_dict(item)
            action_id = _text(action.get("id", ""), limit=120)
            if not action_id or action_id in action_ids:
                issues.append(f"duplicate or missing action id at index {index}")
            action_ids.add(action_id)
            for key in ("id", "target", "field", "before", "after", "limit", "dry_run", "status", "detail"):
                if key not in action:
                    issues.append(f"actions[{index}] is missing {key}")
            if action.get("status") not in ALLOWED_ACTION_STATUSES:
                issues.append(f"invalid action status at index {index}")
            if action.get("dry_run") is not _bool(policy.get("dry_run"), True):
                issues.append(f"actions[{index}].dry_run does not match policy")
            if action.get("status") == "applied" and _bool(policy.get("dry_run"), True):
                issues.append(f"actions[{index}] cannot be applied in dry-run mode")
            if action.get("status") == "planned" and not _bool(policy.get("dry_run"), True):
                issues.append(f"actions[{index}] cannot be planned in apply mode")
            if not isinstance(action.get("before"), int) or not isinstance(action.get("after"), int):
                issues.append(f"actions[{index}] mode values must be integers")
    checks = document.get("checks")
    if isinstance(checks, list):
        if not checks or len(checks) > MAX_CHECKS:
            issues.append("checks must be a non-empty bounded list")
        check_ids: set[str] = set()
        for index, item in enumerate(checks):
            check = _as_dict(item)
            check_id = _text(check.get("id", ""), limit=64)
            if not check_id or check_id in check_ids:
                issues.append(f"duplicate or missing check id at index {index}")
            check_ids.add(check_id)
            if check.get("status") not in ALLOWED_STATUSES:
                issues.append(f"invalid check status at index {index}")
            if not _text(check.get("title", ""), limit=120):
                issues.append(f"missing check title at index {index}")

    summary = _as_dict(document.get("summary"))
    expected_summary = _summary_from(
        checks=[item for item in checks or [] if isinstance(item, dict)],
        files=[item for item in files or [] if isinstance(item, dict)],
        findings=[item for item in findings or [] if isinstance(item, dict)],
        actions=[item for item in actions or [] if isinstance(item, dict)],
        capability=_as_dict(document.get("capability_scan")),
        policy=policy_obj,
        apply=not _bool(policy.get("dry_run"), True),
    )
    for key, expected in expected_summary.items():
        if summary.get(key) != expected:
            issues.append(f"summary.{key} does not match report sections")
    for needle in FORBIDDEN_TEXT:
        if needle.casefold() in serialized.casefold():
            issues.append(f"forbidden text present: {needle}")
    if ACCOUNT_ID_RE.search(serialized) or WORKSPACE_ID_RE.search(serialized):
        issues.append("account or workspace identifiers are present")
    return issues


def validate_config_conformance_markdown(text: str) -> list[str]:
    issues: list[str] = []
    if not isinstance(text, str):
        return ["markdown report must be text"]
    if len(text.encode("utf-8")) > MAX_REPORT_BYTES:
        issues.append("markdown report exceeds the maximum size")
    if not text.startswith("# WhatsDuo local configuration conformance report"):
        issues.append("missing report title")
    lowered = text.casefold()
    for section in REQUIRED_MARKDOWN_SECTIONS:
        if section.casefold() not in lowered:
            issues.append(f"missing section: {section}")
    for invariant in (
        "no network request", "telemetry collected: no",
        "config contents exported: no", "encrypted backups decrypted: no",
        "file contents modified: no", "quarantine files deleted: no",
        "backup files deleted: no",
    ):
        if invariant not in lowered:
            issues.append(f"missing invariant: {invariant}")
    for needle in FORBIDDEN_TEXT:
        if needle.casefold() in lowered:
            issues.append(f"forbidden text present: {needle}")
    if ACCOUNT_ID_RE.search(text) or WORKSPACE_ID_RE.search(text):
        issues.append("account or workspace identifiers are present")
    if "begin private key" in lowered:
        issues.append("private key material is present")
    return issues
