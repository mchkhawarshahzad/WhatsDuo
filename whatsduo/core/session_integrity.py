"""User-initiated, local-only session isolation and profile integrity audits.

This module inspects the shape and permissions of WhatsDuo's local data
directory. It never reads Chromium profile contents, cookies, caches, chat
content, DOM state or credentials; it only looks at directory entries, file
metadata and the app's known JSON state files. A dry-run report is the
default. An explicit apply mode may normalise directory permissions to
``0700`` on POSIX, but never modifies file contents or deletes anything.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import stat
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

from .health_report import (
    ACCOUNT_ID_RE,
    ALLOWED_SOURCES,
    ALLOWED_STATUSES,
    FORBIDDEN_TEXT,
    MAX_CHECKS,
    MAX_ITEMS,
    MAX_REPORT_BYTES,
    MAX_TEXT,
    SEMVER_RE,
    WORKSPACE_ID_RE,
    _as_dict,
    _bool,
    _check,
    _forbidden_keys,
    _get,
    _int,
    _iso,
    _load_document,
    _overall_status,
    _redact_text,
    _safe_group_key,
    _text,
    sanitize_path,
    scan_capability_sources,
    state_file_inventory,
)
from .models import SAFE_ID, AppSettings, SCHEMA_VERSION

FORMAT = "whatsduo-session-integrity-v1"
SCHEMA_VERSION_REPORT = 1
MAX_ACCOUNTS = 200
MAX_PROFILES = 200
MAX_PROFILE_ENTRIES = 200
EXPECTED_DIR_MODE = 0o700
EXPECTED_FILE_MODE = 0o600
ALLOWED_PROFILE_STATUSES = ("ok", "warn", "error", "info")
ALLOWED_ACTION_STATUSES = ("planned", "applied", "skipped", "error")
ALLOWED_FINDING_CODES = (
    "invalid_account_id", "duplicate_account_id", "missing_profile",
    "symlink_profile", "non_private_profile", "shared_profile",
    "orphan_profile", "non_private_state_file", "capability_finding",
)
REQUIRED_MARKDOWN_SECTIONS = (
    "## Summary", "## Policy", "## Profiles", "## Findings",
    "## State files", "## Capability scan", "## Privacy",
    "## Limitations", "## Redactions",
)


class SessionIntegrityError(ValueError):
    """Raised when a session integrity report or plan cannot be used."""


@dataclass
class SessionIntegrityPolicy:
    """Bounded, local-only audit and permission-normalisation policy."""

    enabled: bool = True
    strict_permissions: bool = True
    dry_run: bool = True
    normalize_permissions: bool = False
    max_accounts: int = MAX_ACCOUNTS
    max_profiles: int = MAX_PROFILES

    @classmethod
    def from_settings(cls, settings: Any) -> "SessionIntegrityPolicy":
        return cls(
            enabled=_bool(_get(settings, "session_integrity_enabled", True), True),
            strict_permissions=_bool(
                _get(settings, "session_integrity_strict_permissions", True), True
            ),
            dry_run=True,
            normalize_permissions=False,
            max_accounts=MAX_ACCOUNTS,
            max_profiles=MAX_PROFILES,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "strict_permissions": bool(self.strict_permissions),
            "dry_run": bool(self.dry_run),
            "normalize_permissions": bool(self.normalize_permissions),
            "max_accounts": _int(self.max_accounts, MAX_ACCOUNTS, 1, MAX_ACCOUNTS),
            "max_profiles": _int(self.max_profiles, MAX_PROFILES, 1, MAX_PROFILES),
        }

    def validate(self) -> list[str]:
        issues: list[str] = []
        for key, value in self.to_dict().items():
            if key in {"enabled", "strict_permissions", "dry_run", "normalize_permissions"}:
                if not isinstance(value, bool):
                    issues.append(f"policy.{key} must be a boolean")
            elif not isinstance(value, int) or value < 1:
                issues.append(f"policy.{key} must be a positive integer")
        return issues


# -- directory scanning and permission normalisation ------------------------

def _mode_string(path: Path) -> tuple[int, str, bool, bool, bool, int, int, int]:
    """Return bounded metadata for one directory without reading file contents."""
    try:
        info = path.lstat()
    except OSError:
        return 0, "", False, False, False, 0, 0, 0
    mode = stat.S_IMODE(info.st_mode)
    is_symlink = stat.S_ISLNK(info.st_mode)
    is_dir = stat.S_ISDIR(info.st_mode) and not is_symlink
    entry_count = 0
    if is_dir:
        try:
            for index, _child in enumerate(path.iterdir()):
                if index >= MAX_PROFILE_ENTRIES:
                    break
                entry_count += 1
        except OSError:
            entry_count = 0
    return mode, oct(mode), is_symlink, is_dir, True, entry_count, int(info.st_dev), int(info.st_ino)


def _chmod_directory_private(path: Path) -> None:
    """Normalise one directory without following a last-component symlink."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("profile path is not a directory")
        os.fchmod(fd, EXPECTED_DIR_MODE)
    finally:
        os.close(fd)


def _scan_directory(label: str, kind: str, path: Path, policy: SessionIntegrityPolicy) -> dict[str, Any]:
    mode, mode_text, is_symlink, is_dir, exists, entry_count, dev, ino = _mode_string(path)
    private = os.name == "nt" or bool(exists and (mode & 0o077) == 0)
    if is_symlink:
        status, detail = "error", "Profile path is a symbolic link; left untouched."
    elif not exists:
        status, detail = "error", "Expected profile directory is missing; left untouched."
    elif not is_dir:
        status, detail = "error", "Profile path is not a directory; left untouched."
    elif not private and policy.strict_permissions:
        status, detail = "warn", "Profile directory is group/world accessible."
    elif not private:
        status, detail = "info", "Profile directory permissions are relaxed but strict mode is off."
    else:
        status, detail = "ok", "Profile directory is private and isolated."
    return {
        "id": _safe_group_key(label, "profile"),
        "kind": kind if kind in {"data-root", "isolated-root", "account", "isolated"} else "account",
        "exists": bool(exists),
        "is_dir": bool(is_dir),
        "is_symlink": bool(is_symlink),
        "mode": _redact_text(mode_text, limit=16),
        "private": bool(private),
        "entry_count": _int(entry_count, 0, 0, MAX_PROFILE_ENTRIES),
        "shared_path": False,
        "status": status,
        "detail": detail,
        "_dev": dev,
        "_ino": ino,
    }


def _finding(
    finding_id: str,
    profile_id: str,
    code: str,
    status: str,
    title: str,
    detail: str,
    count: int = 1,
) -> dict[str, Any]:
    return {
        "id": _safe_group_key(finding_id, "finding"),
        "profile_id": _safe_group_key(profile_id, "config"),
        "code": code if code in ALLOWED_FINDING_CODES else "capability_finding",
        "status": status if status in ALLOWED_STATUSES else "info",
        "title": _redact_text(title, "Finding", 120),
        "detail": _redact_text(detail, limit=200),
        "count": _int(count, 1, 1, MAX_ITEMS),
    }


def _action(action_id: str, *, before: int, dry_run: bool, status: str, detail: str) -> dict[str, Any]:
    return {
        "id": _safe_group_key(action_id, "normalize"),
        "target": "directory",
        "field": "mode",
        "before": _int(before, 0, 0, 0o7777),
        "after": EXPECTED_DIR_MODE,
        "limit": 1,
        "dry_run": bool(dry_run),
        "status": status if status in ALLOWED_ACTION_STATUSES else "skipped",
        "detail": detail,
    }


def _compute_scan(
    root: Path,
    context: Mapping[str, Any],
    policy: SessionIntegrityPolicy,
    *,
    apply: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, int], list[str], int]:
    profiles: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    write_errors: list[str] = []
    normalized = 0
    inodes: dict[tuple[int, int], str] = {}

    raw_accounts = context.get("accounts", [])
    accounts = raw_accounts if isinstance(raw_accounts, list) else []
    valid_ids: list[str] = []
    invalid_id_count = 0
    for raw in accounts[:policy.max_accounts]:
        account_id = raw.get("id") if isinstance(raw, dict) else None
        if isinstance(account_id, str) and SAFE_ID.fullmatch(account_id):
            valid_ids.append(account_id)
        else:
            invalid_id_count += 1
    duplicate_id_count = len(valid_ids) - len(set(valid_ids))
    isolated_enabled = _bool(_get(context, "process_isolation_enabled", False), False)

    dirs: list[tuple[str, str, Path]] = [("root", "data-root", root)]
    isolated_root = root / "isolated"
    if isolated_enabled:
        dirs.append(("isolated-root", "isolated-root", isolated_root))
    for index, account_id in enumerate(dict.fromkeys(valid_ids), start=1):
        dirs.append((f"profile-{index:03d}", "account", root / account_id))
        if isolated_enabled:
            dirs.append((f"isolated-{index:03d}", "isolated", isolated_root / account_id))

    orphan_count = 0
    try:
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.is_symlink() or child.name == "isolated":
                continue
            if SAFE_ID.fullmatch(child.name) and child.name not in set(valid_ids):
                orphan_count += 1
    except OSError:
        orphan_count = 0

    if invalid_id_count:
        findings.append(_finding(
            "invalid-account-ids", "config", "invalid_account_id", "error",
            "Unsafe account identifiers", "One or more configured account identifiers are unsafe; no path was used.",
            invalid_id_count,
        ))
    if duplicate_id_count:
        findings.append(_finding(
            "duplicate-account-ids", "config", "duplicate_account_id", "error",
            "Duplicate account identifiers", "Duplicate account identifiers would share a profile directory.",
            duplicate_id_count,
        ))
    if orphan_count:
        findings.append(_finding(
            "orphan-profiles", "data-root", "orphan_profile", "info",
            "Orphan profile directories", "Unreferenced local profile directories are preserved, never deleted.",
            orphan_count,
        ))

    for label, kind, path in dirs[:policy.max_profiles]:
        entry = _scan_directory(label, kind, path, policy)
        profiles.append(entry)
        dev, ino = entry.pop("_dev"), entry.pop("_ino")
        if dev and ino:
            key = (dev, ino)
            if key in inodes:
                entry["shared_path"] = True
                findings.append(_finding(
                    f"shared-{label}", entry["id"], "shared_profile", "error",
                    "Shared profile path", "Two expected profile paths resolve to the same directory.",
                ))
            else:
                inodes[key] = entry["id"]
        if entry["is_symlink"]:
            findings.append(_finding(
                f"symlink-{label}", entry["id"], "symlink_profile", "error",
                "Symbolic-link profile", "A symbolic-link profile path is not followed or modified.",
            ))
        elif not entry["exists"]:
            findings.append(_finding(
                f"missing-{label}", entry["id"], "missing_profile", "error",
                "Missing profile directory", "An expected profile directory is absent; no session was created.",
            ))
        elif not entry["private"] and policy.strict_permissions:
            findings.append(_finding(
                f"non-private-{label}", entry["id"], "non_private_profile", "warn",
                "Relaxed profile permissions", "A profile directory is group/world accessible.",
            ))

        if not policy.enabled:
            actions.append(_action(
                f"normalize-{label}", before=0, dry_run=policy.dry_run,
                status="skipped", detail="Session integrity controls are disabled; left untouched.",
            ))
            continue
        if entry["is_symlink"] or not entry["exists"] or not entry["is_dir"]:
            actions.append(_action(
                f"normalize-{label}", before=0, dry_run=policy.dry_run,
                status="skipped", detail="Unsafe or missing path; left untouched.",
            ))
            continue
        if entry["private"] or os.name == "nt":
            actions.append(_action(
                f"normalize-{label}", before=0, dry_run=policy.dry_run,
                status="skipped", detail="Directory is already private.",
            ))
            continue
        before_mode = int(entry["mode"], 8) if entry["mode"] else 0
        if apply:
            try:
                _chmod_directory_private(path)
                normalized += 1
                actions.append(_action(
                    f"normalize-{label}", before=before_mode, dry_run=False,
                    status="applied", detail="Normalized directory mode to 0700.",
                ))
            except OSError as exc:
                write_errors.append(f"{label}: {type(exc).__name__}")
                actions.append(_action(
                    f"normalize-{label}", before=before_mode, dry_run=False,
                    status="error", detail="Could not normalize directory permissions.",
                ))
        else:
            actions.append(_action(
                f"normalize-{label}", before=before_mode, dry_run=True,
                status="planned", detail="Would normalize directory mode to 0700.",
            ))

    stats = {
        "invalid_account_id_count": invalid_id_count,
        "duplicate_account_id_count": duplicate_id_count,
        "orphan_profile_count": orphan_count,
    }
    return (
        profiles[:MAX_ITEMS],
        actions[:MAX_ITEMS],
        findings[:MAX_ITEMS],
        stats,
        write_errors,
        normalized,
    )


# -- report construction ----------------------------------------------------

def _build_checks(
    *,
    policy: SessionIntegrityPolicy,
    profiles: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    inventory: list[dict[str, Any]],
    quarantine: list[dict[str, Any]],
    root_mode: str,
    capability: dict[str, Any],
    stats: dict[str, int],
    write_errors: list[str],
    apply: bool,
) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []
    checks.append(_check(
        "policy.enabled", "ok" if policy.enabled else "warn", "Session integrity controls",
        "Enabled for local profile metadata audits." if policy.enabled
        else "Disabled by settings; no permissions were changed.",
    ))
    checks.append(_check(
        "policy.strict_permissions", "info" if policy.strict_permissions else "warn", "Strict permissions",
        "Group/world-accessible profile directories are reported." if policy.strict_permissions
        else "Relaxed profile permissions are informational only.",
    ))
    checks.append(_check(
        "config.account_ids", "ok" if not stats["invalid_account_id_count"] and not stats["duplicate_account_id_count"] else "error",
        "Account identifiers",
        "All configured identifiers are safe and distinct." if not stats["invalid_account_id_count"] and not stats["duplicate_account_id_count"]
        else "Unsafe or duplicate identifiers were found; no path was used.",
    ))
    symlinks = [item for item in findings if item.get("code") == "symlink_profile"]
    checks.append(_check(
        "profiles.symlinks", "ok" if not symlinks else "error", "Profile symlinks",
        "No expected profile path is a symbolic link." if not symlinks
        else f"{len(symlinks)} symbolic-link profile path(s) reported.",
    ))
    non_private = [item for item in findings if item.get("code") == "non_private_profile"]
    checks.append(_check(
        "profiles.private", "ok" if not non_private else "warn", "Profile privacy",
        "All inspected profile directories are private." if not non_private
        else f"{len(non_private)} profile directory permission finding(s) reported.",
    ))
    shared = [item for item in findings if item.get("code") == "shared_profile"]
    checks.append(_check(
        "profiles.shared", "ok" if not shared else "error", "Shared profile paths",
        "No two expected profile paths resolve to the same directory." if not shared
        else f"{len(shared)} shared profile path finding(s) reported.",
    ))
    checks.append(_check(
        "profiles.orphans", "ok" if not stats["orphan_profile_count"] else "info", "Orphan profiles",
        f"{stats['orphan_profile_count']} unreferenced profile director(y/ies) preserved.",
    ))
    directory_ok = os.name == "nt" or root_mode in ("", "0o700")
    directory_status = "ok" if directory_ok else ("warn" if policy.strict_permissions else "info")
    checks.append(_check(
        "state.directory", directory_status, "Data directory permissions",
        f"Data directory mode is {root_mode or 'unknown'}; expected 0o700 on POSIX.",
    ))
    non_private_files = [
        item for item in inventory
        if item.get("exists") and item.get("mode") not in ("", oct(EXPECTED_FILE_MODE))
    ]
    checks.append(_check(
        "state.files", "ok" if not non_private_files or not policy.strict_permissions else "warn",
        "Local state file modes",
        f"{len(non_private_files)} known state file(s) have non-0600 modes; contents were not read.",
    ))
    checks.append(_check(
        "state.quarantine", "ok" if not quarantine else "info", "Quarantine files",
        f"{len(quarantine)} quarantine file(s) listed; they are preserved, never deleted.",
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
        "No permission-normalisation action failed." if not errors and not write_errors
        else f"{len(errors)} action(s) and {len(write_errors)} write error(s) reported.",
    ))
    checks.append(_check(
        "integrity.apply", "info" if not apply else "ok", "Apply mode",
        "This is a dry-run audit." if not apply else "Explicit permission normalisation completed.",
    ))
    checks.append(_check(
        "privacy.telemetry", "ok", "Telemetry", "No telemetry or network request is made by session integrity tooling.",
    ))
    checks.append(_check(
        "privacy.redaction", "info", "Redaction",
        "Report contains counts and fixed labels only; no account, workspace or message identifiers.",
    ))
    return checks[:MAX_CHECKS]


def _summary_from(
    *,
    checks: list[dict[str, str]],
    profiles: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    quarantine: list[dict[str, Any]],
    capability: dict[str, Any],
    stats: dict[str, int],
    policy: SessionIntegrityPolicy,
    apply: bool,
) -> dict[str, Any]:
    counts = {status: sum(1 for item in checks if item.get("status") == status) for status in ALLOWED_STATUSES}
    return {
        "overall_status": _overall_status(checks),
        "check_counts": counts,
        "profile_count": len(profiles),
        "finding_count": len(findings),
        "action_count": len(actions),
        "proposed_normalization_count": sum(
            1 for item in actions if item.get("status") in {"planned", "applied"}
        ),
        "applied_normalization_count": sum(
            1 for item in actions if item.get("status") == "applied"
        ),
        "skipped_action_count": sum(1 for item in actions if item.get("status") == "skipped"),
        "capability_findings": len(capability.get("findings", [])) if capability.get("available") else 0,
        "invalid_account_id_count": _int(stats.get("invalid_account_id_count", 0), 0, 0, MAX_ACCOUNTS),
        "duplicate_account_id_count": _int(stats.get("duplicate_account_id_count", 0), 0, 0, MAX_ACCOUNTS),
        "orphan_profile_count": _int(stats.get("orphan_profile_count", 0), 0, 0, MAX_ITEMS),
        "quarantine_file_count": len(quarantine),
        "dry_run": bool(policy.dry_run),
        "apply_mode": bool(apply),
    }


def _make_report(
    context: Mapping[str, Any],
    *,
    policy: SessionIntegrityPolicy,
    profiles: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    stats: dict[str, int],
    write_errors: list[str],
    apply: bool,
) -> dict[str, Any]:
    root = Path(context.get("root") or Path.cwd())
    source_root = Path(context.get("source_root") or Path(__file__).resolve().parents[1])
    inventory, quarantine, root_mode = state_file_inventory(root)
    capability = scan_capability_sources(source_root)
    checks = _build_checks(
        policy=policy, profiles=profiles, findings=findings, actions=actions,
        inventory=inventory, quarantine=quarantine, root_mode=root_mode,
        capability=capability, stats=stats, write_errors=write_errors, apply=apply,
    )
    summary = _summary_from(
        checks=checks, profiles=profiles, findings=findings, actions=actions,
        quarantine=quarantine, capability=capability, stats=stats,
        policy=policy, apply=apply,
    )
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
            "Local, user-initiated session isolation and profile integrity audit. "
            "No network request was made and no telemetry was collected. No "
            "account, workspace or message identifiers, Chromium profile "
            "contents, cookies, caches, chat content, credentials or absolute "
            "home paths are included. Directory permission normalisation is "
            "explicit and never modifies file contents."
        ),
        "app": app,
        "policy": policy.to_dict(),
        "summary": summary,
        "profiles": profiles[:MAX_ITEMS],
        "state_files": inventory[:MAX_ITEMS],
        "quarantine_files": quarantine[:MAX_ITEMS],
        "capability_scan": capability,
        "findings": findings[:MAX_ITEMS],
        "actions": actions[:MAX_ITEMS],
        "checks": checks,
        "privacy": {
            "network_request_performed": False,
            "telemetry_collected": False,
            "chat_content_accessed": False,
            "credentials_accessed": False,
            "cookies_accessed": False,
            "account_identifiers_included": False,
            "absolute_home_paths_included": False,
            "session_contents_modified": False,
            "quarantine_files_deleted": False,
        },
        "limitations": [
            "Only directory metadata, bounded entry counts and known local state-file modes are inspected; Chromium profile contents, cookies, caches, downloads and chat content are never read.",
            "Quarantine files and orphan profile directories are listed for local inspection and are never deleted by this tool.",
            "Dry-run is the default; explicit apply only normalises expected directory permissions to 0700 on POSIX and never changes file contents.",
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
        ],
    }


def build_session_integrity_report(context: Mapping[str, Any]) -> dict[str, Any]:
    """Build a bounded dry-run integrity audit; never writes local state."""
    policy = context.get("policy") or SessionIntegrityPolicy.from_settings(context.get("settings") or {})
    if not isinstance(policy, SessionIntegrityPolicy):
        policy = SessionIntegrityPolicy.from_settings(context.get("settings") or {})
    policy = replace(policy, dry_run=True, normalize_permissions=False)
    root = Path(context.get("root") or Path.cwd())
    profiles, actions, findings, stats, write_errors, _normalized = _compute_scan(
        root, context, policy, apply=False
    )
    return _make_report(
        context, policy=policy, profiles=profiles, actions=actions,
        findings=findings, stats=stats, write_errors=write_errors, apply=False,
    )


def apply_session_integrity_plan(root: Any, context: Mapping[str, Any]) -> dict[str, Any]:
    """Explicitly normalise expected directory permissions and return an audit."""
    policy = context.get("policy") or SessionIntegrityPolicy.from_settings(context.get("settings") or {})
    if not isinstance(policy, SessionIntegrityPolicy):
        policy = SessionIntegrityPolicy.from_settings(context.get("settings") or {})
    policy = replace(policy, dry_run=False, normalize_permissions=True)
    base = Path(root)
    profiles, actions, findings, stats, write_errors, _normalized = _compute_scan(
        base, context, policy, apply=True
    )
    merged = dict(context)
    merged["root"] = base
    return _make_report(
        merged, policy=policy, profiles=profiles, actions=actions,
        findings=findings, stats=stats, write_errors=write_errors, apply=True,
    )


def session_integrity_context_from_root(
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
    config, _error, _version = _load_document(base / "config.json")
    resolved_settings = settings or AppSettings.from_dict(config.get("settings", {}))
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
        "policy": SessionIntegrityPolicy.from_settings(resolved_settings),
        "accounts": accounts,
        "process_isolation_enabled": _bool(
            _get(resolved_settings, "process_isolation_enabled", False), False
        ),
    }


# -- rendering, export and verification ------------------------------------

def report_to_markdown(document: Mapping[str, Any]) -> str:
    app = _as_dict(document.get("app"))
    summary = _as_dict(document.get("summary"))
    policy = _as_dict(document.get("policy"))
    lines = [
        "# WhatsDuo local session integrity report",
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
        f"- Profiles: {_int(summary.get('profile_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Findings: {_int(summary.get('finding_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Proposed normalisations: {_int(summary.get('proposed_normalization_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Applied normalisations: {_int(summary.get('applied_normalization_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Quarantine files: {_int(summary.get('quarantine_file_count', 0), 0, 0, MAX_ITEMS)}",
        "",
        "## Policy",
        "",
    ]
    for key in ("enabled", "strict_permissions", "dry_run", "normalize_permissions", "max_accounts", "max_profiles"):
        lines.append(f"- {key}: {policy.get(key, '—')}")
    lines.extend(["", "## Profiles", ""])
    for item in list(document.get("profiles", []) or [])[:MAX_ITEMS]:
        entry = _as_dict(item)
        lines.append(
            f"- **{_redact_text(entry.get('status', 'info'), 'info', 16).upper()}** "
            f"{_redact_text(entry.get('id', 'unknown'), 'unknown', 40)} / "
            f"{_redact_text(entry.get('kind', 'account'), 'account', 24)}: "
            f"mode {_redact_text(entry.get('mode', 'unknown'), 'unknown', 16)}, "
            f"private {'yes' if entry.get('private') else 'no'}, "
            f"entries {_int(entry.get('entry_count', 0), 0, 0, MAX_PROFILE_ENTRIES)}. "
            f"{_redact_text(entry.get('detail', ''), limit=200)}"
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
    lines.extend(["", "## State files", ""])
    for item in list(document.get("state_files", []) or [])[:MAX_ITEMS]:
        entry = _as_dict(item)
        lines.append(
            f"- {_redact_text(entry.get('name', 'unknown'), 'unknown', 120)}: "
            f"{_int(entry.get('bytes', 0), 0, 0, 10**12)} B, "
            f"mode {_redact_text(entry.get('mode', 'unknown'), 'unknown', 16)}, "
            f"schema {entry.get('schema_version') if entry.get('schema_version') is not None else '—'}"
        )
    quarantine = list(document.get("quarantine_files", []) or [])[:MAX_ITEMS]
    if quarantine:
        lines.extend(["", "## Quarantine files", ""])
        for item in quarantine:
            entry = _as_dict(item)
            lines.append(f"- {_redact_text(entry.get('name', 'unknown'), 'unknown', 160)}")
    capability = _as_dict(document.get("capability_scan"))
    lines.extend([
        "", "## Capability scan", "",
        f"- Source files scanned: {_int(capability.get('files_scanned', 0), 0, 0, 10**6)}",
        f"- Findings: {len(capability.get('findings', []) or [])}",
        "", "## Privacy", "",
        "- Network request performed: no",
        "- Telemetry collected: no",
        "- Chat content accessed: no",
        "- Credentials accessed: no",
        "- Cookies accessed: no",
        "- Account identifiers included: no",
        "- Absolute home paths included: no",
        "- Session contents modified: no",
        "- Quarantine files deleted: no",
        "", "## Limitations", "",
    ])
    for item in list(document.get("limitations", []) or [])[:20]:
        lines.append(f"- {_redact_text(item, limit=400)}")
    lines.extend(["", "## Redactions", ""])
    for item in list(document.get("redactions", []) or [])[:20]:
        lines.append(f"- {_redact_text(item, limit=400)}")
    lines.append("")
    return "\n".join(lines)


def _write_report_atomic(path: Path, payload: str) -> None:
    """Write a 0600 report without changing an existing parent directory's mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".session-integrity-", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "nt":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def export_session_integrity_report(path: Any, document: Mapping[str, Any], fmt: str | None = None) -> Path:
    issues = validate_session_integrity_report(document)
    if issues:
        raise SessionIntegrityError("; ".join(issues[:5]))
    target = Path(path)
    chosen = (fmt or target.suffix.lstrip(".") or "json").lower()
    if chosen in {"md", "markdown"}:
        payload = report_to_markdown(document)
    elif chosen == "json":
        payload = json.dumps(dict(document), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    else:
        raise SessionIntegrityError(f"Unsupported session integrity report format: {chosen}")
    _write_report_atomic(target, payload)
    return target


def validate_session_integrity_report(document: Any) -> list[str]:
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
    for key in ("profiles", "state_files", "quarantine_files", "findings", "actions", "checks", "limitations", "redactions"):
        if not isinstance(document.get(key), list):
            issues.append(f"missing or invalid list: {key}")
    policy = _as_dict(document.get("policy"))
    policy_issues = SessionIntegrityPolicy(
        enabled=_bool(policy.get("enabled"), True),
        strict_permissions=_bool(policy.get("strict_permissions"), True),
        dry_run=_bool(policy.get("dry_run"), True),
        normalize_permissions=_bool(policy.get("normalize_permissions"), False),
        max_accounts=_int(policy.get("max_accounts"), MAX_ACCOUNTS, 1, MAX_ACCOUNTS),
        max_profiles=_int(policy.get("max_profiles"), MAX_PROFILES, 1, MAX_PROFILES),
    ).validate()
    issues.extend(f"policy: {item}" for item in policy_issues)
    if isinstance(document.get("state_files"), list):
        for index, item in enumerate(document["state_files"]):
            entry = _as_dict(item)
            for key in ("name", "exists", "bytes", "mode", "schema_version", "expected_schema_version", "valid_json", "valid_document", "note"):
                if key not in entry:
                    issues.append(f"state_files[{index}] is missing {key}")
            if "path" in entry:
                issues.append(f"state_files[{index}] must not contain a path")
    if isinstance(document.get("quarantine_files"), list):
        for index, item in enumerate(document["quarantine_files"]):
            entry = _as_dict(item)
            for key in ("name", "bytes", "mode"):
                if key not in entry:
                    issues.append(f"quarantine_files[{index}] is missing {key}")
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
        "session_contents_modified": False,
        "quarantine_files_deleted": False,
    }
    for key, expected in expected_privacy.items():
        if privacy.get(key) is not expected:
            issues.append(f"privacy.{key} must be false")
    for key in ("limitations", "redactions"):
        value = document.get(key)
        if isinstance(value, list) and (not value or len(value) > 20):
            issues.append(f"{key} must be a non-empty bounded list")

    profiles = document.get("profiles")
    if isinstance(profiles, list):
        if not profiles or len(profiles) > MAX_ITEMS:
            issues.append("profiles must be a non-empty bounded list")
        ids: set[str] = set()
        for index, item in enumerate(profiles):
            entry = _as_dict(item)
            profile_id = _text(entry.get("id", ""), limit=64)
            if not profile_id or profile_id in ids:
                issues.append(f"duplicate or missing profile id at index {index}")
            ids.add(profile_id)
            for key in ("id", "kind", "exists", "is_dir", "is_symlink", "mode", "private", "entry_count", "shared_path", "status", "detail"):
                if key not in entry:
                    issues.append(f"profiles[{index}] is missing {key}")
            if "path" in entry or "account_id" in entry or "name" in entry:
                issues.append(f"profiles[{index}] must not contain raw path or identifier keys")
            if entry.get("status") not in ALLOWED_PROFILE_STATUSES:
                issues.append(f"invalid profile status at index {index}")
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
            for key in ("id", "profile_id", "code", "status", "title", "detail", "count"):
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

    # Summary consistency.
    summary = _as_dict(document.get("summary"))
    capability = _as_dict(document.get("capability_scan"))
    quarantine = document.get("quarantine_files", []) if isinstance(document.get("quarantine_files"), list) else []
    stats = {
        "invalid_account_id_count": sum(
            _int(item.get("count", 0), 0, 0, MAX_ITEMS)
            for item in findings or []
            if isinstance(item, dict) and item.get("code") == "invalid_account_id"
        ),
        "duplicate_account_id_count": sum(
            _int(item.get("count", 0), 0, 0, MAX_ITEMS)
            for item in findings or []
            if isinstance(item, dict) and item.get("code") == "duplicate_account_id"
        ),
        "orphan_profile_count": sum(
            _int(item.get("count", 0), 0, 0, MAX_ITEMS)
            for item in findings or []
            if isinstance(item, dict) and item.get("code") == "orphan_profile"
        ),
    }
    expected_summary = _summary_from(
        checks=[item for item in checks or [] if isinstance(item, dict)],
        profiles=[item for item in profiles or [] if isinstance(item, dict)],
        findings=[item for item in findings or [] if isinstance(item, dict)],
        actions=[item for item in actions or [] if isinstance(item, dict)],
        quarantine=quarantine,
        capability=capability,
        stats=stats,
        policy=SessionIntegrityPolicy(
            enabled=_bool(policy.get("enabled"), True),
            strict_permissions=_bool(policy.get("strict_permissions"), True),
            dry_run=_bool(policy.get("dry_run"), True),
            normalize_permissions=_bool(policy.get("normalize_permissions"), False),
        ),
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


def validate_session_integrity_markdown(text: str) -> list[str]:
    issues: list[str] = []
    if not isinstance(text, str):
        return ["markdown report must be text"]
    if len(text.encode("utf-8")) > MAX_REPORT_BYTES:
        issues.append("markdown report exceeds the maximum size")
    if not text.startswith("# WhatsDuo local session integrity report"):
        issues.append("missing report title")
    lowered = text.casefold()
    for section in REQUIRED_MARKDOWN_SECTIONS:
        if section.casefold() not in lowered:
            issues.append(f"missing section: {section}")
    if "no network request" not in lowered:
        issues.append("missing no-network invariant")
    if "telemetry collected: no" not in lowered and "no telemetry was collected" not in lowered:
        issues.append("missing no-telemetry invariant")
    if "session contents modified: no" not in lowered:
        issues.append("missing session-content invariant")
    if "quarantine files deleted: no" not in lowered:
        issues.append("missing quarantine-preservation invariant")
    for needle in FORBIDDEN_TEXT:
        if needle.casefold() in lowered:
            issues.append(f"forbidden text present: {needle}")
    if ACCOUNT_ID_RE.search(text) or WORKSPACE_ID_RE.search(text):
        issues.append("account or workspace identifiers are present")
    if "BEGIN PRIVATE KEY".casefold() in lowered:
        issues.append("private key material is present")
    return issues
