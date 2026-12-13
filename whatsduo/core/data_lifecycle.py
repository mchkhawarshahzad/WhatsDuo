"""User-initiated, local-only data lifecycle and bounded history retention.

This module audits and optionally trims the app's bounded local JSON histories.
It never touches account objects, QR logins, Chromium profiles, cookies, caches,
downloads, chat content or credentials, and it makes no network request. The
standalone verifier checks the audit report's schema, bounds, required sections
and privacy invariants; a dry-run plan is the default.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import platform
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Mapping

from .config import _write_atomic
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
from .models import AppSettings, SCHEMA_VERSION

FORMAT = "whatsduo-data-lifecycle-v1"
SCHEMA_VERSION_REPORT = 1
ALLOWED_ACTION_STATUSES = ("planned", "applied", "skipped", "error")
ALLOWED_TARGET_KINDS = ("list", "dict")


class DataLifecycleError(ValueError):
    """Raised when a lifecycle report or retention plan cannot be used."""


@dataclass(frozen=True)
class RetentionTarget:
    name: str
    field: str
    kind: str
    limit_key: str
    expected_schema: int


RETENTION_TARGETS: tuple[RetentionTarget, ...] = (
    RetentionTarget("config.json", "notification_history", "list", "notification_history_limit", SCHEMA_VERSION),
    RetentionTarget("workspaces.json", "history", "list", "workspace_history_limit", 1),
    RetentionTarget("command-usage.json", "recent", "list", "command_usage_limit", 1),
    RetentionTarget("command-usage.json", "counts", "dict", "command_usage_limit", 1),
    RetentionTarget("notification-routing.json", "rules", "list", "routing_rules_limit", 1),
    RetentionTarget("workspace-schedules.json", "rules", "list", "schedule_rules_limit", 1),
    RetentionTarget("workspace-schedules.json", "history", "list", "schedule_history_limit", 1),
    RetentionTarget("session-recovery.json", "events", "list", "recovery_history_limit", 1),
    RetentionTarget("network-diagnostics.json", "results", "list", "diagnostics_history_limit", 1),
    RetentionTarget("performance-history.json", "samples", "list", "performance_history_limit", 1),
)


@dataclass
class RetentionPolicy:
    """Bounded, local-only retention limits. No account/session fields here."""

    enabled: bool = True
    dry_run: bool = True
    notification_history_limit: int = 200
    workspace_history_limit: int = 100
    command_usage_limit: int = 200
    routing_rules_limit: int = 100
    schedule_rules_limit: int = 100
    schedule_history_limit: int = 100
    recovery_history_limit: int = 500
    diagnostics_history_limit: int = 200
    performance_history_limit: int = 240

    @classmethod
    def from_settings(cls, settings: Any) -> "RetentionPolicy":
        return cls(
            enabled=_bool(_get(settings, "data_lifecycle_enabled", True), True),
            dry_run=_bool(_get(settings, "data_lifecycle_dry_run", True), True),
            notification_history_limit=_int(
                _get(settings, "notification_history_limit", 200), 200, 0, 5000
            ),
            performance_history_limit=_int(
                _get(settings, "performance_history_limit", 240), 240, 10, 2000
            ),
        )

    def limit_for(self, target: RetentionTarget) -> int:
        return _int(getattr(self, target.limit_key, 0), 0, 0, 5000)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "dry_run": bool(self.dry_run),
            "notification_history_limit": _int(self.notification_history_limit, 200, 0, 5000),
            "workspace_history_limit": _int(self.workspace_history_limit, 100, 0, 1000),
            "command_usage_limit": _int(self.command_usage_limit, 200, 10, 2000),
            "routing_rules_limit": _int(self.routing_rules_limit, 100, 0, 100),
            "schedule_rules_limit": _int(self.schedule_rules_limit, 100, 0, 100),
            "schedule_history_limit": _int(self.schedule_history_limit, 100, 0, 1000),
            "recovery_history_limit": _int(self.recovery_history_limit, 500, 10, 500),
            "diagnostics_history_limit": _int(self.diagnostics_history_limit, 200, 10, 2000),
            "performance_history_limit": _int(self.performance_history_limit, 240, 10, 2000),
        }

    def validate(self) -> list[str]:
        issues: list[str] = []
        for key, value in self.to_dict().items():
            if key in {"enabled", "dry_run"}:
                if not isinstance(value, bool):
                    issues.append(f"policy.{key} must be a boolean")
            elif not isinstance(value, int) or value < 0:
                issues.append(f"policy.{key} must be a non-negative integer")
        return issues


# -- planning and applying --------------------------------------------------

def _field_action(
    target: RetentionTarget,
    document: dict[str, Any],
    policy: RetentionPolicy,
    *,
    file_error: str,
    file_version: int | None,
    apply: bool,
) -> tuple[dict[str, Any], bool]:
    """Return one bounded action and whether the document field changed."""
    limit = policy.limit_for(target)
    action_id = _safe_group_key(f"{target.name}:{target.field}", "target")
    base = {
        "id": action_id,
        "target": _redact_text(target.name, limit=120),
        "field": _safe_group_key(target.field, "field"),
        "kind": target.kind if target.kind in ALLOWED_TARGET_KINDS else "list",
        "before": 0,
        "after": 0,
        "remove_count": 0,
        "limit": limit,
        "dry_run": bool(policy.dry_run),
        "status": "skipped",
        "detail": "",
    }
    if file_error:
        base["detail"] = _redact_text(f"State file unavailable: {file_error}", limit=200)
        base["status"] = "skipped" if file_error == "missing" else "error"
        return base, False
    if file_version is not None and file_version > target.expected_schema:
        base["detail"] = "State file uses a newer schema; left untouched."
        base["status"] = "error"
        return base, False
    if not policy.enabled:
        base["detail"] = "Data lifecycle controls are disabled; left untouched."
        return base, False

    raw = document.get(target.field)
    if target.kind == "list":
        if not isinstance(raw, list):
            base["detail"] = "Field is not a list; left untouched."
            return base, False
        items = list(raw)
        before = len(items)
        retained = items[-limit:] if limit else []
        after = len(retained)
        changed = after != before
        document[target.field] = retained
    elif target.kind == "dict":
        if not isinstance(raw, dict):
            base["detail"] = "Field is not an object; left untouched."
            return base, False
        items = dict(raw)
        before = len(items)
        ranked = sorted(items.items(), key=lambda pair: (-_int(pair[1], 0, 0, 10**9), str(pair[0])))
        retained = dict(ranked[:limit])
        after = len(retained)
        changed = after != before
        document[target.field] = retained
    else:
        base["detail"] = "Unsupported target kind; left untouched."
        base["status"] = "error"
        return base, False

    remove = max(0, before - after)
    base.update({"before": before, "after": after, "remove_count": remove})
    if not changed:
        base["detail"] = "Already within the retention limit."
        base["status"] = "skipped"
    elif apply:
        base["detail"] = f"Trimmed {remove} bounded local record(s)."
        base["status"] = "applied"
    else:
        base["detail"] = f"Would trim {remove} bounded local record(s)."
        base["status"] = "planned"
    return base, changed


def _compute_actions(
    root: Path, policy: RetentionPolicy, *, apply: bool
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
    """Plan or apply retention; return actions, changed documents and errors."""
    actions: list[dict[str, Any]] = []
    changed_documents: dict[str, dict[str, Any]] = {}
    write_errors: list[str] = []
    grouped: dict[str, list[RetentionTarget]] = {}
    for target in RETENTION_TARGETS:
        grouped.setdefault(target.name, []).append(target)

    for name, targets in grouped.items():
        path = root / name
        document, error, version = _load_document(path)
        document = copy.deepcopy(document) if isinstance(document, dict) else {}
        file_changed = False
        for target in targets:
            action, changed = _field_action(
                target, document, policy,
                file_error=error, file_version=version, apply=apply,
            )
            actions.append(action)
            file_changed = file_changed or changed
        if file_changed and apply:
            document.setdefault("schema_version", targets[0].expected_schema)
            changed_documents[name] = document
            try:
                _write_atomic(path, json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True))
                for action in actions:
                    if action["target"] == name and action["status"] == "applied":
                        action["status"] = "applied"
            except OSError as exc:
                write_errors.append(f"{name}: {type(exc).__name__}")
                for action in actions:
                    if action["target"] == name and action["status"] == "applied":
                        action["status"] = "error"
                        action["detail"] = "Could not write the trimmed state file."
    return actions[:MAX_ITEMS], changed_documents, write_errors


# -- report construction ---------------------------------------------------

def _build_checks(
    *,
    policy: RetentionPolicy,
    actions: list[dict[str, Any]],
    inventory: list[dict[str, Any]],
    quarantine: list[dict[str, Any]],
    root_mode: str,
    capability: dict[str, Any],
    write_errors: list[str],
    apply: bool,
) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []
    checks.append(_check(
        "policy.enabled", "ok" if policy.enabled else "warn", "Retention controls",
        "Enabled for bounded local histories." if policy.enabled
        else "Disabled by settings; no local history was trimmed.",
    ))
    checks.append(_check(
        "policy.dry_run", "info" if policy.dry_run else "warn", "Dry run",
        "Preview only; no state file was written." if policy.dry_run
        else "Apply mode; explicit user action is required before writing.",
    ))
    invalid = [
        item for item in inventory
        if item["exists"] and (not item["valid_json"] or not item["valid_document"]
                              or (item["schema_version"] or 0) > item["expected_schema_version"])
    ]
    checks.append(_check(
        "state.documents", "ok" if not invalid else "warn", "Local state documents",
        f"{len(inventory) - len(invalid)} of {len(inventory)} known documents are valid and use a supported schema.",
    ))
    checks.append(_check(
        "state.quarantine", "ok" if not quarantine else "info", "Quarantine files",
        f"{len(quarantine)} quarantine file(s) listed; they are preserved, never deleted.",
    ))
    directory_ok = platform.system() == "Windows" or root_mode in ("", "0o700")
    checks.append(_check(
        "state.directory", "ok" if directory_ok else "warn", "Data directory permissions",
        f"Data directory mode is {root_mode or 'unknown'}; expected 0o700 on POSIX.",
    ))
    finding_count = len(capability.get("findings", [])) if capability.get("available") else 0
    checks.append(_check(
        "capability.boundary", "ok" if capability.get("available") and not finding_count else "warn",
        "Capability boundaries",
        "No JavaScript-injection or TLS-bypass call patterns found." if not finding_count
        else f"{finding_count} capability-boundary finding(s) found in local source files.",
    ))
    proposed = sum(int(item.get("remove_count", 0) or 0) for item in actions)
    checks.append(_check(
        "retention.scope", "info", "Retention scope",
        f"{proposed} bounded local history record(s) would be trimmed from {len(actions)} target(s). "
        "Account, session, cookie, cache and chat data are out of scope.",
    ))
    errors = [item for item in actions if item.get("status") == "error"]
    checks.append(_check(
        "retention.errors", "ok" if not errors and not write_errors else "error", "Retention errors",
        "No retention action failed." if not errors and not write_errors
        else f"{len(errors)} action(s) and {len(write_errors)} write error(s) reported.",
    ))
    checks.append(_check(
        "retention.applied", "info" if not apply else "ok", "Apply mode",
        "This is a dry-run audit." if not apply else "Explicit apply completed; audit reflects written state.",
    ))
    checks.append(_check(
        "privacy.telemetry", "ok", "Telemetry", "No telemetry or network request is made by data lifecycle tooling.",
    ))
    checks.append(_check(
        "privacy.redaction", "info", "Redaction",
        "Report contains counts and fixed labels only; no account, workspace or message identifiers.",
    ))
    return checks[:MAX_CHECKS]


def _summary_from(
    *,
    actions: list[dict[str, Any]],
    checks: list[dict[str, str]],
    quarantine: list[dict[str, Any]],
    policy: RetentionPolicy,
    apply: bool,
) -> dict[str, Any]:
    overall = _overall_status(checks)
    counts = {status: sum(1 for item in checks if item.get("status") == status) for status in ALLOWED_STATUSES}
    proposed = sum(int(item.get("remove_count", 0) or 0) for item in actions if item.get("status") in {"planned", "applied"})
    applied = sum(int(item.get("remove_count", 0) or 0) for item in actions if item.get("status") == "applied")
    skipped = sum(1 for item in actions if item.get("status") == "skipped")
    return {
        "overall_status": overall,
        "check_counts": counts,
        "action_count": len(actions),
        "proposed_trim_count": proposed,
        "applied_trim_count": applied,
        "skipped_action_count": skipped,
        "quarantine_file_count": len(quarantine),
        "dry_run": bool(policy.dry_run),
        "apply_mode": bool(apply),
    }


def _make_report(
    context: Mapping[str, Any],
    *,
    policy: RetentionPolicy,
    actions: list[dict[str, Any]],
    apply: bool,
    write_errors: list[str],
) -> dict[str, Any]:
    root = Path(context.get("root") or Path.cwd())
    source_root = Path(context.get("source_root") or Path(__file__).resolve().parents[1])
    inventory, quarantine, root_mode = state_file_inventory(root)
    capability = scan_capability_sources(source_root)
    checks = _build_checks(
        policy=policy, actions=actions, inventory=inventory,
        quarantine=quarantine, root_mode=root_mode, capability=capability,
        write_errors=write_errors, apply=apply,
    )
    summary = _summary_from(
        actions=actions, checks=checks, quarantine=quarantine,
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
            "Local, user-initiated data lifecycle audit and bounded history "
            "retention. No network request was made and no telemetry was "
            "collected. No account, session, cookie, cache, QR login, chat "
            "content, credential or absolute home path is included."
        ),
        "app": app,
        "policy": policy.to_dict(),
        "summary": summary,
        "state_files": inventory[:MAX_ITEMS],
        "quarantine_files": quarantine[:MAX_ITEMS],
        "capability_scan": capability,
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
            "session_data_modified": False,
            "quarantine_files_deleted": False,
        },
        "limitations": [
            "Only bounded local JSON histories are considered; accounts, settings, PIN, QR logins, Chromium profiles, cookies, caches, downloads and chat content are out of scope.",
            "Quarantine files are listed for local inspection and are never deleted by this tool.",
            "Dry-run is the default; applying retention rewrites only known local state documents atomically with 0600 permissions.",
            "The verifier checks structure, bounds and privacy invariants, not live desktop behaviour or every possible source vulnerability.",
            "This report is not a backup, restore tool, signed attestation or security audit.",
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


def build_data_lifecycle_report(context: Mapping[str, Any]) -> dict[str, Any]:
    """Build a bounded dry-run retention audit; never writes local state."""
    policy = context.get("policy") or RetentionPolicy.from_settings(context.get("settings") or {})
    if not isinstance(policy, RetentionPolicy):
        policy = RetentionPolicy.from_settings(context.get("settings") or {})
    policy = replace(policy, dry_run=True)
    root = Path(context.get("root") or Path.cwd())
    actions, _changed, write_errors = _compute_actions(root, policy, apply=False)
    return _make_report(context, policy=policy, actions=actions, apply=False, write_errors=write_errors)


def apply_retention_plan(root: Any, context: Mapping[str, Any]) -> dict[str, Any]:
    """Apply bounded retention to known local histories and return an audit."""
    policy = context.get("policy") or RetentionPolicy.from_settings(context.get("settings") or {})
    if not isinstance(policy, RetentionPolicy):
        policy = RetentionPolicy.from_settings(context.get("settings") or {})
    policy = replace(policy, dry_run=False)
    base = Path(root)
    actions, _changed, write_errors = _compute_actions(base, policy, apply=True)
    merged = dict(context)
    merged["root"] = base
    return _make_report(merged, policy=policy, actions=actions, apply=True, write_errors=write_errors)


def data_lifecycle_context_from_root(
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
        "policy": RetentionPolicy.from_settings(resolved_settings),
    }


# -- rendering, export and verification ------------------------------------

REQUIRED_MARKDOWN_SECTIONS = (
    "## Summary", "## Policy", "## Actions", "## State files",
    "## Capability scan", "## Privacy", "## Limitations", "## Redactions",
)


def report_to_markdown(document: Mapping[str, Any]) -> str:
    app = _as_dict(document.get("app"))
    summary = _as_dict(document.get("summary"))
    policy = _as_dict(document.get("policy"))
    lines = [
        "# WhatsDuo local data lifecycle report",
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
        f"- Actions: {_int(summary.get('action_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Proposed trims: {_int(summary.get('proposed_trim_count', 0), 0, 0, 10**9)}",
        f"- Applied trims: {_int(summary.get('applied_trim_count', 0), 0, 0, 10**9)}",
        f"- Skipped actions: {_int(summary.get('skipped_action_count', 0), 0, 0, MAX_ITEMS)}",
        f"- Quarantine files: {_int(summary.get('quarantine_file_count', 0), 0, 0, MAX_ITEMS)}",
        "",
        "## Policy",
        "",
    ]
    for key in (
        "enabled", "dry_run", "notification_history_limit", "workspace_history_limit",
        "command_usage_limit", "routing_rules_limit", "schedule_rules_limit",
        "schedule_history_limit", "recovery_history_limit", "diagnostics_history_limit",
        "performance_history_limit",
    ):
        lines.append(f"- {key}: {policy.get(key, '—')}")
    lines.extend(["", "## Actions", ""])
    for item in list(document.get("actions", []) or [])[:MAX_ITEMS]:
        action = _as_dict(item)
        lines.append(
            f"- **{_redact_text(action.get('status', 'info'), 'info', 16).upper()}** "
            f"{_redact_text(action.get('target', 'unknown'), 'unknown', 120)} / "
            f"{_redact_text(action.get('field', 'unknown'), 'unknown', 40)}: "
            f"{_int(action.get('before', 0), 0, 0, 10**9)} → "
            f"{_int(action.get('after', 0), 0, 0, 10**9)} "
            f"({_int(action.get('remove_count', 0), 0, 0, 10**9)} trimmed). "
            f"{_redact_text(action.get('detail', ''), limit=200)}"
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
        "- Session data modified: no",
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


def export_data_lifecycle_report(path: Any, document: Mapping[str, Any], fmt: str | None = None) -> Path:
    issues = validate_data_lifecycle_report(document)
    if issues:
        raise DataLifecycleError("; ".join(issues[:5]))
    target = Path(path)
    chosen = (fmt or target.suffix.lstrip(".") or "json").lower()
    if chosen in {"md", "markdown"}:
        payload = report_to_markdown(document)
    elif chosen == "json":
        payload = json.dumps(dict(document), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    else:
        raise DataLifecycleError(f"Unsupported data lifecycle report format: {chosen}")
    _write_atomic(target, payload)
    return target


def validate_data_lifecycle_report(document: Any) -> list[str]:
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
    for key in ("state_files", "quarantine_files", "actions", "checks", "limitations", "redactions"):
        if not isinstance(document.get(key), list):
            issues.append(f"missing or invalid list: {key}")
    policy = _as_dict(document.get("policy"))
    policy_issues = RetentionPolicy(
        enabled=_bool(policy.get("enabled"), True),
        dry_run=_bool(policy.get("dry_run"), True),
        notification_history_limit=_int(policy.get("notification_history_limit"), 200, 0, 5000),
        workspace_history_limit=_int(policy.get("workspace_history_limit"), 100, 0, 1000),
        command_usage_limit=_int(policy.get("command_usage_limit"), 200, 10, 2000),
        routing_rules_limit=_int(policy.get("routing_rules_limit"), 100, 0, 100),
        schedule_rules_limit=_int(policy.get("schedule_rules_limit"), 100, 0, 100),
        schedule_history_limit=_int(policy.get("schedule_history_limit"), 100, 0, 1000),
        recovery_history_limit=_int(policy.get("recovery_history_limit"), 500, 10, 500),
        diagnostics_history_limit=_int(policy.get("diagnostics_history_limit"), 200, 10, 2000),
        performance_history_limit=_int(policy.get("performance_history_limit"), 240, 10, 2000),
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
        "session_data_modified": False,
        "quarantine_files_deleted": False,
    }
    for key, expected in expected_privacy.items():
        if privacy.get(key) is not expected:
            issues.append(f"privacy.{key} must be false")
    for key in ("limitations", "redactions"):
        value = document.get(key)
        if isinstance(value, list) and (not value or len(value) > 20):
            issues.append(f"{key} must be a non-empty bounded list")
    actions = document.get("actions")
    if isinstance(actions, list):
        if not actions or len(actions) > MAX_ITEMS:
            issues.append("actions must be a non-empty bounded list")
        ids: set[str] = set()
        for index, item in enumerate(actions):
            action = _as_dict(item)
            action_id = _text(action.get("id", ""), limit=120)
            if not action_id or action_id in ids:
                issues.append(f"duplicate or missing action id at index {index}")
            ids.add(action_id)
            for key in ("id", "target", "field", "kind", "before", "after", "remove_count", "limit", "dry_run", "status", "detail"):
                if key not in action:
                    issues.append(f"actions[{index}] is missing {key}")
            if action.get("status") not in ALLOWED_ACTION_STATUSES:
                issues.append(f"invalid action status at index {index}")
            if action.get("kind") not in ALLOWED_TARGET_KINDS:
                issues.append(f"invalid action kind at index {index}")
            before = _int(action.get("before", 0), 0, 0, 10**9)
            after = _int(action.get("after", 0), 0, 0, 10**9)
            remove = _int(action.get("remove_count", 0), 0, 0, 10**9)
            if after > before or remove != max(0, before - after):
                issues.append(f"actions[{index}] counts are inconsistent")
            if action.get("dry_run") is not _bool(policy.get("dry_run"), True):
                issues.append(f"actions[{index}].dry_run does not match policy")
            if action.get("status") == "applied" and _bool(policy.get("dry_run"), True):
                issues.append(f"actions[{index}] cannot be applied in dry-run mode")
            if action.get("status") == "planned" and not _bool(policy.get("dry_run"), True):
                issues.append(f"actions[{index}] cannot be planned in apply mode")
        summary = _as_dict(document.get("summary"))
        expected_summary = _summary_from(
            actions=[item for item in actions if isinstance(item, dict)],
            checks=[item for item in document.get("checks", []) if isinstance(item, dict)],
            quarantine=document.get("quarantine_files", []) if isinstance(document.get("quarantine_files"), list) else [],
            policy=RetentionPolicy(
                enabled=_bool(policy.get("enabled"), True),
                dry_run=_bool(policy.get("dry_run"), True),
                notification_history_limit=_int(policy.get("notification_history_limit"), 200, 0, 5000),
                performance_history_limit=_int(policy.get("performance_history_limit"), 240, 10, 2000),
            ),
            apply=not _bool(policy.get("dry_run"), True),
        )
        for key in ("action_count", "proposed_trim_count", "applied_trim_count", "skipped_action_count", "quarantine_file_count", "dry_run", "apply_mode"):
            if summary.get(key) != expected_summary.get(key):
                issues.append(f"summary.{key} does not match actions")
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
        expected = _overall_status([item for item in checks if isinstance(item, dict)])
        if summary.get("overall_status") != expected:
            issues.append("summary.overall_status does not match checks")
        counts = _as_dict(summary.get("check_counts"))
        for status in ALLOWED_STATUSES:
            actual = sum(1 for item in checks if isinstance(item, dict) and item.get("status") == status)
            if _int(counts.get(status, -1), -1, -1, 10**6) != actual:
                issues.append(f"summary.check_counts.{status} does not match checks")
    for needle in FORBIDDEN_TEXT:
        if needle.casefold() in serialized.casefold():
            issues.append(f"forbidden text present: {needle}")
    if ACCOUNT_ID_RE.search(serialized) or WORKSPACE_ID_RE.search(serialized):
        issues.append("account or workspace identifiers are present")
    return issues


def validate_data_lifecycle_markdown(text: str) -> list[str]:
    issues: list[str] = []
    if not isinstance(text, str):
        return ["markdown report must be text"]
    if len(text.encode("utf-8")) > MAX_REPORT_BYTES:
        issues.append("markdown report exceeds the maximum size")
    if not text.startswith("# WhatsDuo local data lifecycle report"):
        issues.append("missing report title")
    lowered = text.casefold()
    for section in REQUIRED_MARKDOWN_SECTIONS:
        if section.casefold() not in lowered:
            issues.append(f"missing section: {section}")
    if "no network request" not in lowered:
        issues.append("missing no-network invariant")
    if "telemetry collected: no" not in lowered and "no telemetry was collected" not in lowered:
        issues.append("missing no-telemetry invariant")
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
