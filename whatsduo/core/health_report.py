"""User-initiated, local-only WhatsDuo health reports.

A health report aggregates *observable* local state into a bounded JSON or
Markdown document. It never reads WhatsApp chat content, injects JavaScript,
makes a network request, sends telemetry, or includes account names/IDs,
notification bodies, PINs, cookies, tokens, proxy hosts or absolute home paths.
The verifier checks structure, bounds and privacy invariants; it is not a
signed attestation and does not claim live desktop validation.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import stat
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from .config import _write_atomic
from .models import AppSettings, SCHEMA_VERSION

FORMAT = "whatsduo-health-report-v1"
SCHEMA_VERSION_REPORT = 1
MAX_REPORT_BYTES = 512 * 1024
MAX_STATE_FILE_BYTES = 2 * 1024 * 1024
MAX_TEXT = 2_000
MAX_ITEMS = 200
MAX_CHECKS = 100
ALLOWED_STATUSES = ("ok", "warn", "error", "info")
ALLOWED_SOURCES = ("live-app", "offline-cli", "test")

KNOWN_STATE_FILES = {
    "config.json": SCHEMA_VERSION,
    "workspaces.json": 1,
    "command-usage.json": 1,
    "notification-routing.json": 1,
    "workspace-schedules.json": 1,
    "session-recovery.json": 1,
    "network-diagnostics.json": 1,
    "performance-history.json": 1,
}
QUARANTINE_RE = re.compile(
    r"\.(corrupt|invalid|future|migration|migration-invalid)-\d+$"
)
FORBIDDEN_KEYS = frozenset({
    "pin", "password", "token", "tokens", "cookie", "cookies", "secret",
    "private_key", "api_key", "account_id", "account_ids", "account_name",
    "workspace_id", "notification_body", "message_body", "chat_content",
    "proxy_host", "update_manifest_url", "ai_endpoint", "host", "url",
    "dns_addresses", "tls_error", "https_error", "proxy_error",
})
FORBIDDEN_TEXT = (
    "BEGIN PRIVATE KEY", "Bearer ", "/home/", "/tmp/", "C:\\Users\\",
    "http://", "https://",
)
ACCOUNT_ID_RE = re.compile(r"\bacc-[A-Za-z0-9]{6,}\b")
WORKSPACE_ID_RE = re.compile(r"\bws-[A-Za-z0-9]{6,}\b")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")

# Build the TLS-bypass needle from pieces so this verifier's own source does not
# contain the exact forbidden call/flag strings it scans for.
_TLS_BYPASS_NEEDLES = (
    "_create_unverified" + "_context",
    "CERT" + "_NONE",
    "ignore-certificate" + "-errors",
)
CAPABILITY_PATTERNS = (
    ("javascript_injection", re.compile(r"runJavaScript\s*\(")),
    ("javascript_injection", re.compile(r"QWebEngineScript\s*\(")),
    ("tls_bypass", re.compile("|".join(re.escape(part) for part in _TLS_BYPASS_NEEDLES))),
)


class HealthReportError(ValueError):
    """Raised when a report cannot be safely exported."""


# -- small helpers ---------------------------------------------------------

def _text(value: Any, default: str = "", limit: int = MAX_TEXT) -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        value = str(value)
    return value.replace("\x00", "").strip()[:limit]


def _int(value: Any, default: int = 0, minimum: int = 0, maximum: int = 10**9) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, result))


def _float(value: Any, default: float = 0.0, minimum: float = 0.0, maximum: float = 10**12) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if result != result:  # NaN
        return default
    return max(minimum, min(maximum, result))


def _bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    return default


def _get(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "to_dict"):
        try:
            result = value.to_dict()
            return dict(result) if isinstance(result, dict) else {}
        except Exception:
            return {}
    if is_dataclass(value):
        try:
            return dict(asdict(value))
        except Exception:
            return {}
    return {}


def _safe_group_key(value: Any, default: str = "other") -> str:
    """Normalise untrusted grouping labels so they cannot become forbidden keys."""
    raw = _text(value, default, 40)
    if (
        ACCOUNT_ID_RE.search(raw)
        or WORKSPACE_ID_RE.search(raw)
        or any(re.search(re.escape(needle), raw, flags=re.IGNORECASE) for needle in FORBIDDEN_TEXT)
    ):
        return default
    key = re.sub(r"[^A-Za-z0-9 _.-]", "_", raw).strip() or default
    if key.casefold() in FORBIDDEN_KEYS:
        return default
    return key


def _redact_text(value: Any, default: str = "", limit: int = MAX_TEXT) -> str:
    """Sanitise display text without ever logging or returning raw identifiers."""
    result = _text(value, default, limit)
    if ACCOUNT_ID_RE.search(result) or WORKSPACE_ID_RE.search(result):
        return "<redacted>"
    for needle in FORBIDDEN_TEXT:
        if re.search(re.escape(needle), result, flags=re.IGNORECASE):
            return "<redacted>"
    return result


def _iso(value: Any = None) -> str:
    if isinstance(value, dt.datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
        return moment.astimezone(dt.timezone.utc).isoformat()
    if isinstance(value, str) and value.strip():
        return _text(value, limit=64)
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _iso_from_timestamp(value: Any) -> str:
    try:
        return dt.datetime.fromtimestamp(float(value), dt.timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def sanitize_path(path: Any, home: Any | None = None) -> str:
    """Return a display path that never contains an absolute home directory."""
    try:
        candidate = Path(path).resolve()
        base = Path(home or Path.home()).resolve()
        try:
            return "~/" + candidate.relative_to(base).as_posix()
        except ValueError:
            return f"<external:{candidate.name}>" if candidate.is_absolute() else candidate.as_posix()
    except (OSError, RuntimeError, TypeError, ValueError):
        return "<unknown>"


def _load_document(path: Path) -> tuple[dict[str, Any], str, int | None]:
    """Read one local JSON document without mutating or repairing it."""
    try:
        size = path.stat().st_size
    except OSError:
        return {}, "missing", None
    if size > MAX_STATE_FILE_BYTES:
        return {}, "too large", None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, f"invalid JSON: {type(exc).__name__}", None
    if not isinstance(raw, dict):
        return {}, "not an object", None
    version = _int(raw.get("schema_version", 0), 0, 0, 10**6)
    return raw, "", version or None


# -- aggregation ------------------------------------------------------------

def summarize_page_states(page_states: Any) -> dict[str, Any]:
    values: Iterable[Any]
    if isinstance(page_states, Mapping):
        values = page_states.values()
    elif isinstance(page_states, (list, tuple)):
        values = page_states
    else:
        values = ()
    counts: dict[str, int] = {}
    loaded = failed = blank = 0
    total = 0
    for raw in values:
        item = _as_dict(raw)
        if not item:
            continue
        total += 1
        status = _text(_get(item, "status", "unknown"), "unknown", 40).casefold()
        status = _safe_group_key(status, "unknown")
        counts[status] = counts.get(status, 0) + 1
        if _bool(_get(item, "is_loaded", False)):
            loaded += 1
        if status in {"failed", "blank"}:
            failed += 1
        if status == "blank":
            blank += 1
    return {
        "total": total,
        "loaded": loaded,
        "failed_or_blank": failed,
        "blank": blank,
        "status_counts": dict(sorted(counts.items())),
    }


def summarize_workspaces(profiles: Any, active_id: Any = "", history_count: int = 0,
                         manual_override: bool = False) -> dict[str, Any]:
    items = list(profiles or [])[:MAX_ITEMS]
    include_all = explicit = visible_account_total = 0
    active_present = False
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        if _bool(_get(item, "include_all", False)):
            include_all += 1
        else:
            explicit += 1
            ids = _get(item, "account_ids", [])
            visible_account_total += len(ids) if isinstance(ids, (list, tuple)) else 0
        if _text(_get(item, "id", ""), limit=64) == _text(active_id, limit=64):
            active_present = True
    return {
        "profile_count": len(items),
        "active_profile_present": bool(active_present or not active_id),
        "include_all_profiles": include_all,
        "explicit_profiles": explicit,
        "explicit_visible_account_entries": visible_account_total,
        "history_count": _int(history_count, 0, 0, 10**6),
        "manual_override": _bool(manual_override),
    }


def summarize_commands(commands: Any, usage: Any = None, source: str = "live-app") -> dict[str, Any]:
    items = list(commands or [])[:MAX_ITEMS]
    categories: dict[str, int] = {}
    with_shortcut = 0
    for raw in items:
        item = _as_dict(raw)
        category = _text(_get(item, "category", "General"), "General", 40)
        category = _safe_group_key(category, "General")
        categories[category] = categories.get(category, 0) + 1
        if _text(_get(item, "shortcut", ""), limit=64):
            with_shortcut += 1
    usage_doc = _as_dict(usage)
    counts = usage_doc.get("counts") if isinstance(usage_doc.get("counts"), dict) else {}
    recent = usage_doc.get("recent") if isinstance(usage_doc.get("recent"), list) else []
    return {
        "source": source if source in ALLOWED_SOURCES else "test",
        "registry_total": len(items),
        "categories": dict(sorted(categories.items())),
        "with_shortcut": with_shortcut,
        "usage_distinct_commands": len(counts),
        "usage_total_executions": sum(_int(value, 0, 0, 10**6) for value in counts.values()),
        "usage_recent_count": len(recent),
    }


def summarize_automation(rules: Any, schedules: Any, *, routing_enabled: bool = True,
                          manual_override: bool = False, history_count: int = 0) -> dict[str, Any]:
    rule_items = [_as_dict(item) for item in list(rules or [])[:MAX_ITEMS]]
    schedule_items = [_as_dict(item) for item in list(schedules or [])[:MAX_ITEMS]]
    timezones = {
        _text(_get(item, "timezone", "UTC"), "UTC", 64)
        for item in schedule_items if item
    }
    overnight = 0
    for item in schedule_items:
        start = _text(_get(item, "start", "09:00"), "09:00", 8)
        end = _text(_get(item, "end", "17:00"), "17:00", 8)
        try:
            sh, sm = (int(part) for part in start.split(":", 1))
            eh, em = (int(part) for part in end.split(":", 1))
            if (sh * 60 + sm) > (eh * 60 + em):
                overnight += 1
        except (ValueError, TypeError):
            continue
    return {
        "routing_enabled": _bool(routing_enabled, True),
        "rule_count": len(rule_items),
        "enabled_rules": sum(1 for item in rule_items if _bool(_get(item, "enabled", True), True)),
        "suppressing_rules": sum(1 for item in rule_items if _bool(_get(item, "suppress", False))),
        "max_rule_priority": max((_int(_get(item, "priority", 0), 0, 0, 1000) for item in rule_items), default=0),
        "schedule_count": len(schedule_items),
        "enabled_schedules": sum(1 for item in schedule_items if _bool(_get(item, "enabled", True), True)),
        "distinct_timezones": len(timezones),
        "overnight_schedules": overnight,
        "manual_override": _bool(manual_override),
        "history_count": _int(history_count, 0, 0, 10**6),
    }


def summarize_recovery(events: Any) -> dict[str, Any]:
    items = [_as_dict(item) for item in list(events or [])[:MAX_ITEMS]]
    kinds: dict[str, int] = {}
    automatic = manual = recovered = 0
    last_ts = 0.0
    for item in items:
        if not item:
            continue
        kind = _text(_get(item, "kind", "event"), "event", 40)
        kind = _safe_group_key(kind, "event")
        kinds[kind] = kinds.get(kind, 0) + 1
        if _bool(_get(item, "automatic", False)):
            automatic += 1
        else:
            manual += 1
        if _text(_get(item, "outcome", ""), limit=40) == "recovered":
            recovered += 1
        last_ts = max(last_ts, _float(_get(item, "ts", 0), 0.0, 0.0, 10**12))
    return {
        "event_count": len(items),
        "kind_counts": dict(sorted(kinds.items())),
        "automatic_events": automatic,
        "manual_events": manual,
        "recovered_events": recovered,
        "limit_reached_events": kinds.get("limit_reached", 0),
        "last_event_at": _iso_from_timestamp(last_ts) if last_ts else "",
    }


def summarize_diagnostics(results: Any) -> dict[str, Any]:
    items = [_as_dict(item) for item in list(results or [])[:MAX_ITEMS]]
    ok = dns_ok = tls_ok = https_ok = proxy_ok = cached = 0
    last_checked = ""
    for item in items:
        if not item:
            continue
        item_ok = _bool(_get(item, "ok", False))
        if not item_ok:
            item_ok = all((
                _bool(_get(item, "dns_ok", False)),
                _bool(_get(item, "tls_ok", False)),
                _bool(_get(item, "https_ok", False)),
            )) and _text(_get(item, "page_status", "unknown"), "unknown", 40) not in {"failed", "external"}
        ok += int(item_ok)
        dns_ok += int(_bool(_get(item, "dns_ok", False)))
        tls_ok += int(_bool(_get(item, "tls_ok", False)))
        https_ok += int(_bool(_get(item, "https_ok", False)))
        proxy_ok += int(_bool(_get(item, "proxy_ok", False)))
        cached += int(_bool(_get(item, "cached", False)))
        checked = _text(_get(item, "checked_at", ""), limit=64)
        if checked and checked > last_checked:
            last_checked = checked
    return {
        "result_count": len(items),
        "ok_results": ok,
        "failed_results": len(items) - ok,
        "dns_ok": dns_ok,
        "tls_ok": tls_ok,
        "https_ok": https_ok,
        "proxy_ok": proxy_ok,
        "cached_results": cached,
        "last_checked_at": _redact_text(last_checked, limit=64),
    }


def summarize_performance(samples: Any, *, startup_ms: int = 0,
                          account_load_ms: int = 0, unassigned_renderers: int = 0,
                          settings: Any = None) -> dict[str, Any]:
    items = [_as_dict(item) for item in list(samples or [])[:MAX_ITEMS]]
    rss_values = [_int(_get(item, "app_rss_kb", 0), 0, 0, 10**12) for item in items]
    cpu_values = [_float(_get(item, "cpu_percent", 0), 0.0, 0.0, 100.0) for item in items]
    latest = items[-1] if items else {}
    latest_rss = _int(_get(latest, "app_rss_kb", 0), 0, 0, 10**12)
    startup = _int(startup_ms or _get(latest, "startup_ms", 0), 0, 0, 10**9)
    account_load = _int(account_load_ms or _get(latest, "account_load_ms", 0), 0, 0, 10**9)
    renderer_count = _int(_get(latest, "renderer_count", 0), 0, 0, 10**6)
    cache_bytes = _int(_get(latest, "cache_bytes", 0), 0, 0, 10**15)
    loaded_limit = _int(_get(settings, "max_loaded_sessions", 2), 2, 1, 20)
    budget_mb = _int(_get(settings, "http_cache_mb", 40), 40, 0, 1024)
    recommendations: list[str] = []
    if latest_rss > 1_500_000:
        recommendations.append("Application memory is high; review loaded accounts or use Free RAM.")
    if renderer_count > loaded_limit + 1:
        recommendations.append("More renderer processes than the loaded-account limit are active.")
    if budget_mb and cache_bytes > budget_mb * 1024 * 1024:
        recommendations.append("HTTP cache exceeds the configured budget; review cache settings.")
    if startup > 10_000:
        recommendations.append("Startup took over ten seconds; review startup accounts and extensions.")
    return {
        "sample_count": len(items),
        "latest_app_rss_kb": latest_rss,
        "average_app_rss_kb": int(sum(rss_values) / len(rss_values)) if rss_values else 0,
        "max_cpu_percent": round(max(cpu_values, default=0.0), 2),
        "latest_renderer_count": renderer_count,
        "unassigned_renderers": _int(unassigned_renderers, 0, 0, 10**6),
        "latest_cache_bytes": cache_bytes,
        "downloads_active": _int(_get(latest, "downloads_active", 0), 0, 0, 10**6),
        "downloads_completed": _int(_get(latest, "downloads_completed", 0), 0, 0, 10**6),
        "startup_ms": startup,
        "account_load_ms": account_load,
        "latest_sample_at": _redact_text(_get(latest, "timestamp", ""), limit=64) or _iso_from_timestamp(_get(latest, "ts", 0)),
        "recommendations": recommendations[:10],
    }


def summarize_settings(settings: Any) -> dict[str, Any]:
    return {
        "config_schema": SCHEMA_VERSION,
        "telemetry_enabled": _bool(_get(settings, "telemetry_enabled", False)),
        "focus_mode": _bool(_get(settings, "focus_mode", False)),
        "privacy_mode": _bool(_get(settings, "privacy_mode", False)),
        "lock_enabled": _bool(_get(settings, "lock_enabled", False)),
        "theme": _redact_text(_get(settings, "theme", "system"), "system", 16),
        "recovery_enabled": _bool(_get(settings, "recovery_enabled", True), True),
        "recovery_max_retries": _int(_get(settings, "recovery_max_retries", 5), 5, 0, 20),
        "performance_enabled": _bool(_get(settings, "performance_enabled", True), True),
        "performance_sample_interval_seconds": _int(_get(settings, "performance_sample_interval_seconds", 60), 60, 10, 3600),
        "performance_skip_when_idle": _bool(_get(settings, "performance_skip_when_idle", True), True),
        "network_diagnostics_timeout_seconds": _int(_get(settings, "network_diagnostics_timeout_seconds", 5), 5, 1, 30),
        "network_diagnostics_cache_seconds": _int(_get(settings, "network_diagnostics_cache_seconds", 30), 30, 0, 600),
        "workspace_scheduler_enabled": _bool(_get(settings, "workspace_scheduler_enabled", True), True),
        "workspace_scheduler_interval_seconds": _int(_get(settings, "workspace_scheduler_interval_seconds", 60), 60, 15, 3600),
        "notification_routing_enabled": _bool(_get(settings, "notification_routing_enabled", True), True),
    }


# -- local state inventory and capability scan -----------------------------

def state_file_inventory(root: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    base = Path(root)
    inventory: list[dict[str, Any]] = []
    for name, expected in KNOWN_STATE_FILES.items():
        path = base / name
        document, error, version = _load_document(path)
        try:
            info = path.stat()
            size = _int(info.st_size, 0, 0, 10**12)
            mode = oct(stat.S_IMODE(info.st_mode))
        except OSError:
            size, mode = 0, ""
        exists = path.exists()
        inventory.append({
            "name": name,
            "exists": exists,
            "bytes": size,
            "mode": mode,
            "schema_version": version,
            "expected_schema_version": expected,
            "valid_json": exists and not error.startswith("invalid") and not error.startswith("too large"),
            "valid_document": exists and bool(document) and not error,
            "note": _redact_text(error, limit=120),
        })
    quarantine: list[dict[str, Any]] = []
    try:
        for path in sorted(base.iterdir()):
            if not path.is_file() or not QUARANTINE_RE.search(path.name):
                continue
            try:
                info = path.stat()
                size = _int(info.st_size, 0, 0, 10**12)
                mode = oct(stat.S_IMODE(info.st_mode))
            except OSError:
                size, mode = 0, ""
            quarantine.append({"name": _redact_text(path.name, limit=160), "bytes": size, "mode": mode})
            if len(quarantine) >= MAX_ITEMS:
                break
    except OSError:
        pass
    try:
        root_mode = oct(stat.S_IMODE(base.stat().st_mode))
    except OSError:
        root_mode = ""
    return inventory, quarantine, root_mode


def scan_capability_sources(source_root: Any) -> dict[str, Any]:
    root = Path(source_root)
    if not root.is_dir():
        return {"available": False, "files_scanned": 0, "findings": []}
    findings: list[dict[str, str]] = []
    scanned = 0
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        scanned += 1
        if scanned > 500:
            break
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        relative = path.relative_to(root).as_posix()
        for label, pattern in CAPABILITY_PATTERNS:
            if pattern.search(text):
                findings.append({"file": _redact_text(relative, limit=200), "pattern": label})
        if len(findings) >= 50:
            break
    return {"available": True, "files_scanned": scanned, "findings": findings}


# -- report construction ---------------------------------------------------

def _check(check_id: str, status: str, title: str, detail: str) -> dict[str, str]:
    return {
        "id": _safe_group_key(check_id, "check"),
        "status": status if status in ALLOWED_STATUSES else "info",
        "title": _redact_text(title, "Check", 120),
        "detail": _redact_text(detail, limit=400),
    }


def _build_checks(*, settings: dict[str, Any], inventory: list[dict[str, Any]],
                  quarantine: list[dict[str, Any]], root_mode: str,
                  capability: dict[str, Any], diagnostics: dict[str, Any],
                  recovery: dict[str, Any], performance: dict[str, Any],
                  automation: dict[str, Any], pages: dict[str, Any],
                  account_count: int) -> list[dict[str, str]]:
    config_entry = next((item for item in inventory if item["name"] == "config.json"), None)
    checks: list[dict[str, str]] = []
    if not config_entry or not config_entry["exists"]:
        checks.append(_check("config.present", "error", "Configuration file", "config.json is missing."))
    else:
        checks.append(_check("config.present", "ok", "Configuration file", "config.json is present."))
        mode_ok = os.name == "nt" or config_entry["mode"] == "0o600"
        checks.append(_check(
            "config.permissions", "ok" if mode_ok else "warn", "Configuration permissions",
            f"config.json mode is {config_entry['mode'] or 'unknown'}; expected 0o600 on POSIX.",
        ))
    directory_ok = os.name == "nt" or root_mode in ("", "0o700")
    checks.append(_check(
        "state.directory", "ok" if directory_ok else "warn", "Data directory permissions",
        f"Data directory mode is {root_mode or 'unknown'}; expected 0o700 on POSIX.",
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
    missing = [item for item in inventory if not item["exists"]]
    checks.append(_check(
        "state.completeness", "ok" if not missing else "warn", "Local state completeness",
        f"{len(missing)} expected local document(s) are absent; defaults will be used at startup.",
    ))
    checks.append(_check(
        "state.quarantine", "ok" if not quarantine else "warn", "Quarantined state files",
        f"{len(quarantine)} quarantine file(s) found; inspect them locally.",
    ))
    if not capability.get("available"):
        checks.append(_check("capability.scan", "warn", "Capability scan", "Source tree was unavailable for a static capability scan."))
    else:
        finding_count = len(capability.get("findings", []))
        checks.append(_check(
            "capability.no_js_injection" if finding_count == 0 else "capability.boundary",
            "ok" if finding_count == 0 else "error", "Capability boundaries",
            "No JavaScript-injection or TLS-bypass call patterns found." if finding_count == 0
            else f"{finding_count} capability-boundary finding(s) found in {capability.get('files_scanned', 0)} source file(s).",
        ))
    checks.append(_check(
        "privacy.telemetry", "ok" if not settings.get("telemetry_enabled") else "error",
        "Telemetry", "Telemetry is hard-disabled." if not settings.get("telemetry_enabled")
        else "Telemetry appears enabled; this is outside the supported policy.",
    ))
    if not diagnostics.get("result_count"):
        checks.append(_check("diagnostics.recent", "info", "Network diagnostics", "No diagnostics run recorded yet."))
    else:
        failed = diagnostics.get("failed_results", 0)
        checks.append(_check(
            "diagnostics.recent", "warn" if failed else "ok", "Network diagnostics",
            f"{diagnostics.get('ok_results', 0)} of {diagnostics.get('result_count', 0)} recent result(s) passed.",
        ))
    limits = recovery.get("limit_reached_events", 0)
    checks.append(_check(
        "recovery.limits", "warn" if limits else "ok", "Session recovery limits",
        f"{limits} recovery limit-reached event(s) recorded." if limits
        else "No recovery limit-reached events recorded.",
    ))
    rss = performance.get("latest_app_rss_kb", 0)
    checks.append(_check(
        "performance.memory", "warn" if rss > 1_500_000 else "ok", "Application memory",
        f"Latest sample reports {rss} KB application RSS.",
    ))
    startup = performance.get("startup_ms", 0)
    checks.append(_check(
        "startup.duration", "warn" if startup > 10_000 else "ok", "Startup duration",
        f"Recorded startup duration is {startup} ms.",
    ))
    if automation.get("manual_override"):
        checks.append(_check("automation.manual_override", "info", "Workspace schedules", "Automatic workspace schedules are paused by manual override."))
    else:
        checks.append(_check("automation.manual_override", "ok", "Workspace schedules", "Automatic workspace schedules are not paused."))
    failed_pages = pages.get("failed_or_blank", 0)
    checks.append(_check(
        "pages.load_state", "warn" if failed_pages else "ok", "Page load state",
        f"{failed_pages} page(s) report failed or blank load state out of {pages.get('total', 0)} observed page(s).",
    ))
    checks.append(_check(
        "privacy.history_counts", "info", "Notification history",
        "Only the local notification-history count is included; titles and bodies are omitted.",
    ))
    checks.append(_check(
        "report.scope", "info", "Report scope",
        f"Generated locally for {account_count} account(s); no network request was made.",
    ))
    return checks[:MAX_CHECKS]


def _overall_status(checks: list[dict[str, str]]) -> str:
    statuses = {item.get("status") for item in checks}
    if "error" in statuses:
        return "error"
    if "warn" in statuses:
        return "warn"
    return "ok"


def build_health_report(context: Mapping[str, Any]) -> dict[str, Any]:
    """Build a bounded, privacy-preserving report from observable local state."""
    root = Path(context.get("root") or Path.cwd())
    source_root = Path(context.get("source_root") or Path(__file__).resolve().parents[1])
    inventory, quarantine, root_mode = state_file_inventory(root)
    capability = scan_capability_sources(source_root)
    settings = summarize_settings(context.get("settings") or {})
    pages = summarize_page_states(context.get("page_states") or {})
    downloads = _as_dict(context.get("downloads"))
    workspaces = summarize_workspaces(
        context.get("workspaces") or [],
        context.get("active_workspace_id", ""),
        context.get("workspace_history_count", 0),
        context.get("workspace_manual_override", False),
    )
    commands = summarize_commands(
        context.get("commands") or [],
        context.get("command_usage") or {},
        context.get("source", "test"),
    )
    automation = summarize_automation(
        context.get("routing_rules") or [],
        context.get("schedules") or [],
        routing_enabled=context.get("routing_enabled", True),
        manual_override=context.get("schedule_manual_override", False),
        history_count=context.get("schedule_history_count", 0),
    )
    recovery = summarize_recovery(context.get("recovery_events") or [])
    diagnostics = summarize_diagnostics(context.get("diagnostics_results") or [])
    performance = summarize_performance(
        context.get("performance_samples") or [],
        startup_ms=context.get("startup_ms", 0),
        account_load_ms=context.get("account_load_ms", 0),
        unassigned_renderers=context.get("unassigned_renderers", 0),
        settings=context.get("settings") or {},
    )
    checks = _build_checks(
        settings=settings, inventory=inventory, quarantine=quarantine,
        root_mode=root_mode, capability=capability, diagnostics=diagnostics,
        recovery=recovery, performance=performance, automation=automation,
        pages=pages, account_count=_int(context.get("accounts_count", 0), 0, 0, 10**6),
    )
    overall = _overall_status(checks)
    check_counts = {status: sum(1 for item in checks if item.get("status") == status) for status in ALLOWED_STATUSES}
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
    report = {
        "format": FORMAT,
        "schema_version": SCHEMA_VERSION_REPORT,
        "generated_at": _iso(context.get("now")),
        "scope": (
            "Local, user-initiated aggregate of observable WhatsDuo state. "
            "No network request was made and no telemetry was collected. "
            "No chat content, credentials, cookies, tokens, account identifiers "
            "or absolute home paths are included."
        ),
        "app": app,
        "summary": {
            "overall_status": overall,
            "check_counts": check_counts,
            "account_count": _int(context.get("accounts_count", 0), 0, 0, 10**6),
            "notification_history_count": _int(context.get("notification_history_count", 0), 0, 0, 10**6),
            "page_states": pages,
            "startup_ms": performance["startup_ms"],
            "account_load_ms": performance["account_load_ms"],
            "unassigned_renderers": performance["unassigned_renderers"],
            "state_file_count": len(inventory),
            "quarantine_file_count": len(quarantine),
            "capability_findings": len(capability.get("findings", [])),
        },
        "settings": settings,
        "workspaces": workspaces,
        "commands": commands,
        "automation": automation,
        "recovery": recovery,
        "diagnostics": diagnostics,
        "performance": performance,
        "downloads": {
            "active": _int(downloads.get("active", 0), 0, 0, 10**6),
            "completed": _int(downloads.get("completed", 0), 0, 0, 10**6),
        },
        "state_files": inventory[:MAX_ITEMS],
        "quarantine_files": quarantine[:MAX_ITEMS],
        "capability_scan": capability,
        "checks": checks,
        "privacy": {
            "network_request_performed": False,
            "telemetry_collected": False,
            "chat_content_accessed": False,
            "credentials_accessed": False,
            "cookies_accessed": False,
            "account_identifiers_included": False,
            "absolute_home_paths_included": False,
        },
        "limitations": [
            "Observable local state only; no WhatsApp login, connection or auth state is inferred.",
            "Diagnostics results are user-initiated and may be cached; TLS success is not a logged-in claim.",
            "Renderer attribution is best effort; unassigned renderers are reported separately.",
            "Report generation makes no network request and is not a signed attestation or security audit.",
            "The CLI verifier checks structure and privacy invariants, not live desktop behaviour.",
        ],
        "redactions": [
            "Account names and account identifiers",
            "Workspace names and workspace identifiers",
            "Notification titles and bodies",
            "PIN verifier, Secret Service values, AI keys and proxy credentials",
            "Chromium cookies, session tokens and profile contents",
            "Chat content, DOM state and live web-view contents",
            "Absolute home paths and external data-directory paths",
        ],
    }
    return report


def health_report_context_from_root(root: Any, *, version: str, qt_version: str = "",
                                     source: str = "offline-cli", now: Any = None) -> dict[str, Any]:
    """Build an offline context by reading local files only; never writes."""
    base = Path(root)
    config, _config_error, _config_version = _load_document(base / "config.json")
    settings = AppSettings.from_dict(config.get("settings", {})) if config else AppSettings()
    accounts = config.get("accounts", [])
    account_count = len(accounts) if isinstance(accounts, list) else 0
    history = config.get("notification_history", [])
    notification_history_count = len(history) if isinstance(history, list) else 0

    workspaces_doc, _, _ = _load_document(base / "workspaces.json")
    command_doc, _, _ = _load_document(base / "command-usage.json")
    routing_doc, _, _ = _load_document(base / "notification-routing.json")
    schedule_doc, _, _ = _load_document(base / "workspace-schedules.json")
    recovery_doc, _, _ = _load_document(base / "session-recovery.json")
    diagnostics_doc, _, _ = _load_document(base / "network-diagnostics.json")
    performance_doc, _, _ = _load_document(base / "performance-history.json")

    performance_samples = performance_doc.get("samples", [])
    latest = performance_samples[-1] if isinstance(performance_samples, list) and performance_samples else {}
    if not isinstance(latest, dict):
        latest = {}
    workspace_history = workspaces_doc.get("history", [])
    schedule_history = schedule_doc.get("history", [])
    return {
        "root": base,
        "source_root": Path(__file__).resolve().parents[1],
        "version": version,
        "qt_version": qt_version,
        "source": source,
        "now": now,
        "platform": platform.system(),
        "python_version": platform.python_version(),
        "settings": settings,
        "accounts_count": account_count,
        "notification_history_count": notification_history_count,
        "workspaces": workspaces_doc.get("workspaces", []),
        "active_workspace_id": workspaces_doc.get("active_workspace_id", ""),
        "workspace_history_count": len(workspace_history) if isinstance(workspace_history, list) else 0,
        "workspace_manual_override": _bool(workspaces_doc.get("manual_override", False)),
        "commands": [],  # live registry is runtime-only; usage counts are included
        "command_usage": command_doc,
        "routing_rules": routing_doc.get("rules", []),
        "routing_enabled": _bool(routing_doc.get("enabled", True), True),
        "schedules": schedule_doc.get("rules", []),
        "schedule_manual_override": _bool(schedule_doc.get("manual_override", False)),
        "schedule_history_count": len(schedule_history) if isinstance(schedule_history, list) else 0,
        "recovery_events": recovery_doc.get("events", []),
        "diagnostics_results": diagnostics_doc.get("results", []),
        "performance_samples": performance_samples if isinstance(performance_samples, list) else [],
        "page_states": {},
        "downloads": {},
        "startup_ms": _int(latest.get("startup_ms", 0), 0, 0, 10**9),
        "account_load_ms": _int(latest.get("account_load_ms", 0), 0, 0, 10**9),
        "unassigned_renderers": _int(latest.get("unassigned_renderers", 0), 0, 0, 10**6),
    }


# -- rendering, export and verification ------------------------------------

def report_to_markdown(document: Mapping[str, Any]) -> str:
    app = _as_dict(document.get("app"))
    summary = _as_dict(document.get("summary"))
    lines = [
        "# WhatsDuo local health report",
        "",
        f"- Generated: {_redact_text(document.get('generated_at', ''), 'unknown', 64)}",
        f"- Version: {_redact_text(app.get('version', 'unknown'), 'unknown', 32)}",
        f"- Source: {_redact_text(app.get('source', 'unknown'), 'unknown', 32)}",
        f"- Overall status: **{_redact_text(summary.get('overall_status', 'unknown'), 'unknown', 16).upper()}**",
        f"- Data directory: {_redact_text(app.get('data_dir', '<unknown>'), '<unknown>', 200)}",
        "",
        f"_{_redact_text(document.get('scope', ''), limit=MAX_TEXT)}_",
        "",
        "## Summary",
        "",
        f"- Accounts: {_int(summary.get('account_count', 0), 0, 0, 10**6)}",
        f"- Notification history records (count only): {_int(summary.get('notification_history_count', 0), 0, 0, 10**6)}",
        f"- Startup: {_int(summary.get('startup_ms', 0), 0, 0, 10**9)} ms",
        f"- State files: {_int(summary.get('state_file_count', 0), 0, 0, 10**6)}",
        f"- Quarantine files: {_int(summary.get('quarantine_file_count', 0), 0, 0, 10**6)}",
        "",
        "## Checks",
        "",
    ]
    for item in list(document.get("checks", []) or [])[:MAX_CHECKS]:
        check = _as_dict(item)
        lines.append(
            f"- **{_redact_text(check.get('status', 'info'), 'info', 16).upper()}** "
            f"{_redact_text(check.get('title', 'Check'), 'Check', 120)} — "
            f"{_redact_text(check.get('detail', ''), limit=400)}"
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
        "", "## Limitations", "",
    ])
    for item in list(document.get("limitations", []) or [])[:20]:
        lines.append(f"- {_redact_text(item, limit=400)}")
    lines.extend(["", "## Redactions", ""])
    for item in list(document.get("redactions", []) or [])[:20]:
        lines.append(f"- {_redact_text(item, limit=400)}")
    lines.append("")
    return "\n".join(lines)


def export_health_report(path: Any, document: Mapping[str, Any], fmt: str | None = None) -> Path:
    """Validate and atomically write a JSON or Markdown health report."""
    issues = validate_health_report(document)
    if issues:
        raise HealthReportError("; ".join(issues[:5]))
    target = Path(path)
    chosen = (fmt or target.suffix.lstrip(".") or "json").lower()
    if chosen in {"md", "markdown"}:
        payload = report_to_markdown(document)
    elif chosen == "json":
        payload = json.dumps(dict(document), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    else:
        raise HealthReportError(f"Unsupported health report format: {chosen}")
    _write_atomic(target, payload)
    return target


def _forbidden_keys(value: Any, path: str = "$", depth: int = 0) -> list[str]:
    found: list[str] = []
    if depth > 12:
        return [f"{path} is too deeply nested"]
    if isinstance(value, Mapping):
        if len(value) > MAX_ITEMS:
            found.append(f"{path} has too many keys")
        for key, item in value.items():
            key_text = str(key)
            if key_text.casefold() in FORBIDDEN_KEYS:
                found.append(f"{path}.{key_text}")
            found.extend(_forbidden_keys(item, f"{path}.{key_text}", depth + 1))
    elif isinstance(value, (list, tuple)):
        if len(value) > MAX_ITEMS:
            found.append(f"{path} has too many items")
        for index, item in enumerate(value):
            found.extend(_forbidden_keys(item, f"{path}[{index}]", depth + 1))
    elif isinstance(value, str) and len(value) > MAX_TEXT:
        found.append(f"{path} is an overlong string")
    return found


def validate_health_report(document: Any) -> list[str]:
    """Return a list of structural, bound and privacy validation issues."""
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
    for key in (
        "summary", "settings", "workspaces", "commands", "automation",
        "recovery", "diagnostics", "performance", "downloads", "privacy",
        "capability_scan",
    ):
        if not isinstance(document.get(key), dict):
            issues.append(f"missing or invalid section: {key}")
    for key in ("state_files", "quarantine_files", "checks", "limitations", "redactions"):
        if not isinstance(document.get(key), list):
            issues.append(f"missing or invalid list: {key}")
    if isinstance(document.get("state_files"), list) and len(document["state_files"]) > MAX_ITEMS:
        issues.append("too many state files")
    if isinstance(document.get("quarantine_files"), list) and len(document["quarantine_files"]) > MAX_ITEMS:
        issues.append("too many quarantine files")
    if isinstance(document.get("checks"), list):
        checks = document["checks"]
        if not checks or len(checks) > MAX_CHECKS:
            issues.append("checks must be a non-empty bounded list")
        ids: set[str] = set()
        for index, item in enumerate(checks):
            check = _as_dict(item)
            check_id = _text(check.get("id", ""), limit=64)
            if not check_id or check_id in ids:
                issues.append(f"duplicate or missing check id at index {index}")
            ids.add(check_id)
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
    for key in ("limitations", "redactions"):
        value = document.get(key)
        if isinstance(value, list) and (not value or len(value) > 20):
            issues.append(f"{key} must be a non-empty bounded list")
    if isinstance(document.get("state_files"), list):
        for index, item in enumerate(document["state_files"]):
            entry = _as_dict(item)
            for key in ("name", "exists", "bytes", "mode", "schema_version", "expected_schema_version", "valid_json", "valid_document", "note"):
                if key not in entry:
                    issues.append(f"state_files[{index}] is missing {key}")
            if "path" in entry:
                issues.append(f"state_files[{index}] must not contain a path")
    capability = _as_dict(document.get("capability_scan"))
    if "available" not in capability or "files_scanned" not in capability or "findings" not in capability:
        issues.append("capability_scan is incomplete")
    privacy = _as_dict(document.get("privacy"))
    expected_privacy = {
        "network_request_performed": False,
        "telemetry_collected": False,
        "chat_content_accessed": False,
        "credentials_accessed": False,
        "cookies_accessed": False,
        "account_identifiers_included": False,
        "absolute_home_paths_included": False,
    }
    for key, expected in expected_privacy.items():
        if privacy.get(key) is not expected:
            issues.append(f"privacy.{key} must be false")
    for needle in FORBIDDEN_TEXT:
        if needle.casefold() in serialized.casefold():
            issues.append(f"forbidden text present: {needle}")
    if ACCOUNT_ID_RE.search(serialized) or WORKSPACE_ID_RE.search(serialized):
        issues.append("account or workspace identifiers are present")
    return issues


REQUIRED_MARKDOWN_SECTIONS = (
    "## Summary", "## Checks", "## State files", "## Capability scan",
    "## Privacy", "## Limitations", "## Redactions",
)


def validate_health_report_markdown(text: str) -> list[str]:
    """Check required sections, bounds and privacy invariants in a Markdown export."""
    issues: list[str] = []
    if not isinstance(text, str):
        return ["markdown report must be text"]
    if len(text.encode("utf-8")) > MAX_REPORT_BYTES:
        issues.append("markdown report exceeds the maximum size")
    if not text.startswith("# WhatsDuo local health report"):
        issues.append("missing report title")
    lowered = text.casefold()
    for section in REQUIRED_MARKDOWN_SECTIONS:
        if section.casefold() not in lowered:
            issues.append(f"missing section: {section}")
    if "no network request" not in lowered:
        issues.append("missing no-network invariant")
    if "no telemetry was collected" not in lowered and "telemetry collected: no" not in lowered:
        issues.append("missing no-telemetry invariant")
    for needle in FORBIDDEN_TEXT:
        if needle.casefold() in lowered:
            issues.append(f"forbidden text present: {needle}")
    if ACCOUNT_ID_RE.search(text) or WORKSPACE_ID_RE.search(text):
        issues.append("account or workspace identifiers are present")
    if "BEGIN PRIVATE KEY".casefold() in lowered:
        issues.append("private key material is present")
    return issues
