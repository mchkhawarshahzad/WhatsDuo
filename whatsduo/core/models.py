"""Versioned data model for application configuration.

Everything here is plain data: no Qt, no I/O, no globals. ``from_dict`` is
deliberately defensive — configuration files are user-editable and may come
from older releases, so unknown keys are ignored and invalid values fall back
to safe defaults instead of crashing the application.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from typing import Any

from .capabilities import get_provider
from .reminders import Reminder
from .templates import MessageTemplate

SCHEMA_VERSION = 2

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
VALID_PROXY_TYPES = {"none", "http", "socks5"}
PROXY_HOST = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
    r"|^\[[0-9A-Fa-f:.]+\]$"
)
VALID_THEMES = {"system", "light", "dark"}
VALID_PERMISSION_DECISIONS = {"ask", "allow", "deny"}
DEFAULT_ACCENT = "#00a884"

# Phase 4a: non-secret AI preferences. API keys live only in Secret Service.
VALID_AI_PROVIDERS = {"local_text_tools", "openai_compatible"}
DEFAULT_AI_PROVIDER = "local_text_tools"
DEFAULT_AI_ENDPOINT = "https://api.openai.com/v1/chat/completions"
DEFAULT_AI_MODEL = "gpt-4o-mini"
DEFAULT_AI_TARGET_LANGUAGE = ""
DEFAULT_MATRIX_HOMESERVER = ""
# Phase 2: non-secret WhatsApp Business Cloud API resource identifiers.
# The permanent access token is NEVER stored here — only in Secret Service.
DEFAULT_BUSINESS_PHONE_NUMBER_ID = ""
DEFAULT_BUSINESS_WABA_ID = ""
DEFAULT_UPDATE_MANIFEST_URL = ""
# Additive Phase 3 setting: which release channel the updater follows.
# Kept additive so existing v2 configs keep loading unchanged.
DEFAULT_UPDATE_CHANNEL = "stable"

def is_web_provider(provider_id: str) -> bool:
    """Regular accounts must be renderable in QtWebEngine.

    API-only provider prototypes (Matrix) are managed separately and never
    become ``ChatSession`` objects.
    """
    return bool(get_provider(provider_id).capabilities.web_wrapper)


def _bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return default


def _int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _str(value: Any, default: str, maximum: int = 4096) -> str:
    if not isinstance(value, str):
        return default
    return value[:maximum]


def _clean_text(value: Any, default: str, maximum: int) -> str:
    """Bounded, NUL-free text for non-secret settings."""
    text = _str(value, default, maximum).replace("\x00", "").strip()
    return text[:maximum] or default


@dataclass
class ProxyConfig:
    """Non-authenticated proxy settings.

    In the default single-process workspace Chromium proxy flags apply to the
    whole process. In the Phase 4b isolated workspace, ``Account.proxy`` is
    applied to that account's own worker process. Credentials are intentionally
    NOT part of this model: authenticated proxies are unsupported because a
    password would have to appear in a Chromium command line or environment
    variable. No plaintext credential is ever written to JSON.
    """

    type: str = "none"  # none | http | socks5
    host: str = ""
    port: int = 0

    @classmethod
    def from_dict(cls, data: Any) -> "ProxyConfig":
        data = data if isinstance(data, dict) else {}
        ptype = _str(data.get("type"), "none", 16).lower()
        if ptype not in VALID_PROXY_TYPES:
            ptype = "none"
        host = _str(data.get("host"), "", 255).strip()
        if host and not PROXY_HOST.fullmatch(host):
            host = ""
        try:
            port = int(data.get("port", 0))
        except (TypeError, ValueError):
            port = 0
        if port < 0 or port > 65535:
            port = 0
        if ptype == "none":
            host, port = "", 0
        if ptype != "none" and (not host or not port):
            ptype, host, port = "none", "", 0
        return cls(type=ptype, host=host, port=port)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "host": self.host, "port": self.port}

    def chromium_flag(self) -> str | None:
        """Return the ``--proxy-server=`` flag, or None when disabled."""
        if self.type == "none" or not PROXY_HOST.fullmatch(self.host):
            return None
        scheme = "socks5" if self.type == "socks5" else "http"
        return f"--proxy-server={scheme}://{self.host}:{self.port}"


@dataclass
class Account:
    """One messenger account with fully isolated session storage."""

    id: str
    name: str
    provider: str = "whatsapp_web"
    load_on_startup: bool = True
    notifications_enabled: bool = True
    notification_sound: str = ""
    hide_previews: bool = False
    accent: str = DEFAULT_ACCENT
    permission_policy: dict[str, str] = field(default_factory=dict)
    # Honoured only by the Phase 4b isolated workspace. Ignored by the default
    # in-process session manager, where QtWebEngine proxy flags are global.
    proxy: ProxyConfig | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "Account | None":
        if not isinstance(data, dict):
            return None
        account_id = _str(data.get("id"), "", 64)
        name = _str(data.get("name"), "", 64).strip()
        if not SAFE_ID.fullmatch(account_id) or not name:
            return None
        provider = _str(data.get("provider"), "whatsapp_web", 64)
        if not is_web_provider(provider):
            provider = "whatsapp_web"
        accent = _str(data.get("accent"), DEFAULT_ACCENT, 7)
        if not HEX_COLOR.fullmatch(accent):
            accent = DEFAULT_ACCENT
        raw_policy = data.get("permission_policy")
        policy: dict[str, str] = {}
        if isinstance(raw_policy, dict):
            for key, value in raw_policy.items():
                if isinstance(key, str) and value in VALID_PERMISSION_DECISIONS:
                    policy[key[:64]] = value
        raw_proxy = data.get("proxy")
        proxy = ProxyConfig.from_dict(raw_proxy) if raw_proxy else None
        if proxy and proxy.type == "none":
            proxy = None
        return cls(
            id=account_id,
            name=name,
            provider=provider,
            load_on_startup=_bool(data.get("load_on_startup"), True),
            notifications_enabled=_bool(data.get("notifications_enabled"), True),
            notification_sound=_str(data.get("notification_sound"), "", 4096),
            hide_previews=_bool(data.get("hide_previews"), False),
            accent=accent,
            permission_policy=policy,
            proxy=proxy,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "provider": self.provider,
            "load_on_startup": self.load_on_startup,
            "notifications_enabled": self.notifications_enabled,
            "notification_sound": self.notification_sound,
            "hide_previews": self.hide_previews,
            "accent": self.accent,
            "permission_policy": dict(self.permission_policy),
            "proxy": self.proxy.to_dict() if self.proxy else None,
        }

    def permission_for(self, feature: str) -> str:
        """Return ``ask`` / ``allow`` / ``deny`` for a web feature."""
        return self.permission_policy.get(feature, "ask")

    def set_permission(self, feature: str, decision: str) -> None:
        if decision in VALID_PERMISSION_DECISIONS:
            self.permission_policy[feature] = decision


@dataclass
class NotificationRecord:
    account_id: str
    title: str
    body: str
    ts: float
    read: bool = False
    provider: str = "whatsapp_web"

    @classmethod
    def from_dict(cls, data: Any) -> "NotificationRecord | None":
        if not isinstance(data, dict):
            return None
        try:
            return cls(
                account_id=_str(data.get("account_id"), "", 64),
                title=_str(data.get("title"), "", 512),
                body=_str(data.get("body"), "", 4096),
                ts=float(data.get("ts", 0)),
                read=_bool(data.get("read"), False),
                provider=_str(data.get("provider"), "whatsapp_web", 64),
            )
        except (TypeError, ValueError):
            return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "title": self.title,
            "body": self.body,
            "ts": self.ts,
            "read": self.read,
            "provider": self.provider,
        }


@dataclass
class AppSettings:
    theme: str = "system"
    close_to_tray: bool = True
    minimize_to_tray: bool = False
    start_minimized: bool = False
    launch_at_startup: bool = False
    idle_suspend_minutes: int = 15
    max_loaded_sessions: int = 2
    http_cache_mb: int = 40
    js_memory_mb: int = 0
    keep_background_pages_active: bool = True
    download_dir: str = "~/Downloads"
    ask_before_download: bool = False
    notification_history_limit: int = 200
    focus_mode: bool = False
    focus_schedule: dict[str, Any] = field(default_factory=dict)
    lock_enabled: bool = False
    lock_timeout_minutes: int = 0
    privacy_mode: bool = False
    hide_notification_previews: bool = False
    global_proxy: ProxyConfig = field(default_factory=ProxyConfig)
    shortcuts: dict[str, str] = field(default_factory=lambda: default_shortcuts())
    telemetry_enabled: bool = False
    ai_provider: str = DEFAULT_AI_PROVIDER
    ai_endpoint: str = DEFAULT_AI_ENDPOINT
    ai_model: str = DEFAULT_AI_MODEL
    ai_target_language: str = DEFAULT_AI_TARGET_LANGUAGE
    process_isolation_enabled: bool = False
    matrix_homeserver: str = DEFAULT_MATRIX_HOMESERVER
    business_phone_number_id: str = DEFAULT_BUSINESS_PHONE_NUMBER_ID
    business_waba_id: str = DEFAULT_BUSINESS_WABA_ID
    update_manifest_url: str = DEFAULT_UPDATE_MANIFEST_URL
    update_channel: str = DEFAULT_UPDATE_CHANNEL
    # Phase 6: additive settings. Existing v2 configs receive these defaults.
    recovery_enabled: bool = True
    recovery_max_retries: int = 5
    recovery_interval_seconds: int = 5
    recovery_prolonged_loading_seconds: int = 45
    recovery_window_seconds: int = 300
    performance_enabled: bool = True
    performance_sample_interval_seconds: int = 60
    performance_history_limit: int = 240
    performance_skip_when_idle: bool = True
    network_diagnostics_timeout_seconds: int = 5
    network_diagnostics_cache_seconds: int = 30
    workspace_scheduler_enabled: bool = True
    workspace_scheduler_interval_seconds: int = 60
    notification_routing_enabled: bool = True
    # Phase 8: additive settings. Existing v2 configs receive these defaults.
    data_lifecycle_enabled: bool = True
    data_lifecycle_dry_run: bool = True
    # Phase 9: additive settings. Existing v2 configs receive these defaults.
    session_integrity_enabled: bool = True
    session_integrity_strict_permissions: bool = True
    # Phase 10: additive settings. Existing v2 configs receive these defaults.
    config_conformance_enabled: bool = True
    config_conformance_strict: bool = True
    # Phase 4: additive settings for the contextual account sidebar. Existing
    # v2 configs receive these defaults; schema_version stays 2.
    account_sidebar_visible: bool = True
    account_sidebar_width: int = 320

    @classmethod
    def from_dict(cls, data: Any) -> "AppSettings":
        data = data if isinstance(data, dict) else {}
        theme = _str(data.get("theme"), "system", 16).lower()
        if theme not in VALID_THEMES:
            theme = "system"
        raw_shortcuts = data.get("shortcuts")
        shortcuts: dict[str, str] = {}
        if isinstance(raw_shortcuts, dict):
            for key, value in raw_shortcuts.items():
                if isinstance(key, str) and isinstance(value, str):
                    shortcuts[key[:64]] = value[:64]
        schedule = data.get("focus_schedule")
        ai_provider = _str(data.get("ai_provider"), DEFAULT_AI_PROVIDER, 64).lower()
        if ai_provider not in VALID_AI_PROVIDERS:
            ai_provider = DEFAULT_AI_PROVIDER
        return cls(
            theme=theme,
            close_to_tray=_bool(data.get("close_to_tray"), True),
            minimize_to_tray=_bool(data.get("minimize_to_tray"), False),
            start_minimized=_bool(data.get("start_minimized"), False),
            launch_at_startup=_bool(data.get("launch_at_startup"), False),
            idle_suspend_minutes=_int(data.get("idle_suspend_minutes"), 15, 0, 480),
            max_loaded_sessions=_int(data.get("max_loaded_sessions"), 2, 1, 20),
            http_cache_mb=_int(data.get("http_cache_mb"), 40, 0, 1024),
            js_memory_mb=_int(data.get("js_memory_mb"), 0, 0, 4096),
            keep_background_pages_active=_bool(
                data.get("keep_background_pages_active"), True
            ),
            download_dir=_str(data.get("download_dir"), "~/Downloads", 4096),
            ask_before_download=_bool(data.get("ask_before_download"), False),
            notification_history_limit=_int(data.get("notification_history_limit"), 200, 0, 5000),
            focus_mode=_bool(data.get("focus_mode"), False),
            focus_schedule=dict(schedule) if isinstance(schedule, dict) else {},
            lock_enabled=_bool(data.get("lock_enabled"), False),
            lock_timeout_minutes=_int(data.get("lock_timeout_minutes"), 0, 0, 1440),
            privacy_mode=_bool(data.get("privacy_mode"), False),
            hide_notification_previews=_bool(data.get("hide_notification_previews"), False),
            global_proxy=ProxyConfig.from_dict(data.get("global_proxy")),
            shortcuts={**default_shortcuts(), **shortcuts},
            telemetry_enabled=False,  # hard policy: never enabled by a config file
            ai_provider=ai_provider,
            ai_endpoint=_clean_text(data.get("ai_endpoint"), DEFAULT_AI_ENDPOINT, 2048),
            ai_model=_clean_text(data.get("ai_model"), DEFAULT_AI_MODEL, 100),
            ai_target_language=_clean_text(
                data.get("ai_target_language"), DEFAULT_AI_TARGET_LANGUAGE, 64
            ) if data.get("ai_target_language") else DEFAULT_AI_TARGET_LANGUAGE,
            process_isolation_enabled=_bool(data.get("process_isolation_enabled"), False),
            matrix_homeserver=_clean_text(
                data.get("matrix_homeserver"), DEFAULT_MATRIX_HOMESERVER, 2048
            ) if data.get("matrix_homeserver") else DEFAULT_MATRIX_HOMESERVER,
            business_phone_number_id=_clean_text(
                data.get("business_phone_number_id"),
                DEFAULT_BUSINESS_PHONE_NUMBER_ID, 64,
            ) if data.get("business_phone_number_id")
            else DEFAULT_BUSINESS_PHONE_NUMBER_ID,
            business_waba_id=_clean_text(
                data.get("business_waba_id"), DEFAULT_BUSINESS_WABA_ID, 64
            ) if data.get("business_waba_id") else DEFAULT_BUSINESS_WABA_ID,
            update_manifest_url=_clean_text(
                data.get("update_manifest_url"), DEFAULT_UPDATE_MANIFEST_URL, 2048
            ) if data.get("update_manifest_url") else DEFAULT_UPDATE_MANIFEST_URL,
            update_channel=(
                "beta"
                if str(data.get("update_channel") or "").strip().lower() == "beta"
                else DEFAULT_UPDATE_CHANNEL
            ),
            recovery_enabled=_bool(data.get("recovery_enabled"), True),
            recovery_max_retries=_int(data.get("recovery_max_retries"), 5, 0, 20),
            recovery_interval_seconds=_int(data.get("recovery_interval_seconds"), 5, 1, 300),
            recovery_prolonged_loading_seconds=_int(
                data.get("recovery_prolonged_loading_seconds"), 45, 5, 600
            ),
            recovery_window_seconds=_int(data.get("recovery_window_seconds"), 300, 30, 3600),
            performance_enabled=_bool(data.get("performance_enabled"), True),
            performance_sample_interval_seconds=_int(
                data.get("performance_sample_interval_seconds"), 60, 10, 3600
            ),
            performance_history_limit=_int(data.get("performance_history_limit"), 240, 10, 2000),
            performance_skip_when_idle=_bool(data.get("performance_skip_when_idle"), True),
            network_diagnostics_timeout_seconds=_int(
                data.get("network_diagnostics_timeout_seconds"), 5, 1, 30
            ),
            network_diagnostics_cache_seconds=_int(
                data.get("network_diagnostics_cache_seconds"), 30, 0, 600
            ),
            workspace_scheduler_enabled=_bool(data.get("workspace_scheduler_enabled"), True),
            workspace_scheduler_interval_seconds=_int(
                data.get("workspace_scheduler_interval_seconds"), 60, 15, 3600
            ),
            notification_routing_enabled=_bool(data.get("notification_routing_enabled"), True),
            data_lifecycle_enabled=_bool(data.get("data_lifecycle_enabled"), True),
            data_lifecycle_dry_run=_bool(data.get("data_lifecycle_dry_run"), True),
            session_integrity_enabled=_bool(data.get("session_integrity_enabled"), True),
            session_integrity_strict_permissions=_bool(
                data.get("session_integrity_strict_permissions"), True
            ),
            config_conformance_enabled=_bool(data.get("config_conformance_enabled"), True),
            config_conformance_strict=_bool(data.get("config_conformance_strict"), True),
            account_sidebar_visible=_bool(data.get("account_sidebar_visible"), True),
            account_sidebar_width=_int(data.get("account_sidebar_width"), 320, 260, 420),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "theme": self.theme,
            "close_to_tray": self.close_to_tray,
            "minimize_to_tray": self.minimize_to_tray,
            "start_minimized": self.start_minimized,
            "launch_at_startup": self.launch_at_startup,
            "idle_suspend_minutes": self.idle_suspend_minutes,
            "max_loaded_sessions": self.max_loaded_sessions,
            "http_cache_mb": self.http_cache_mb,
            "js_memory_mb": self.js_memory_mb,
            "keep_background_pages_active": self.keep_background_pages_active,
            "download_dir": self.download_dir,
            "ask_before_download": self.ask_before_download,
            "notification_history_limit": self.notification_history_limit,
            "focus_mode": self.focus_mode,
            "focus_schedule": dict(self.focus_schedule),
            "lock_enabled": self.lock_enabled,
            "lock_timeout_minutes": self.lock_timeout_minutes,
            "privacy_mode": self.privacy_mode,
            "hide_notification_previews": self.hide_notification_previews,
            "global_proxy": self.global_proxy.to_dict(),
            "shortcuts": dict(self.shortcuts),
            "telemetry_enabled": False,
            "ai_provider": self.ai_provider,
            "ai_endpoint": self.ai_endpoint,
            "ai_model": self.ai_model,
            "ai_target_language": self.ai_target_language,
            "process_isolation_enabled": self.process_isolation_enabled,
            "matrix_homeserver": self.matrix_homeserver,
            "business_phone_number_id": self.business_phone_number_id,
            "business_waba_id": self.business_waba_id,
            "update_manifest_url": self.update_manifest_url,
            "update_channel": self.update_channel,
            "recovery_enabled": self.recovery_enabled,
            "recovery_max_retries": self.recovery_max_retries,
            "recovery_interval_seconds": self.recovery_interval_seconds,
            "recovery_prolonged_loading_seconds": self.recovery_prolonged_loading_seconds,
            "recovery_window_seconds": self.recovery_window_seconds,
            "performance_enabled": self.performance_enabled,
            "performance_sample_interval_seconds": self.performance_sample_interval_seconds,
            "performance_history_limit": self.performance_history_limit,
            "performance_skip_when_idle": self.performance_skip_when_idle,
            "network_diagnostics_timeout_seconds": self.network_diagnostics_timeout_seconds,
            "network_diagnostics_cache_seconds": self.network_diagnostics_cache_seconds,
            "workspace_scheduler_enabled": self.workspace_scheduler_enabled,
            "workspace_scheduler_interval_seconds": self.workspace_scheduler_interval_seconds,
            "notification_routing_enabled": self.notification_routing_enabled,
            "data_lifecycle_enabled": self.data_lifecycle_enabled,
            "data_lifecycle_dry_run": self.data_lifecycle_dry_run,
            "session_integrity_enabled": self.session_integrity_enabled,
            "session_integrity_strict_permissions": self.session_integrity_strict_permissions,
            "config_conformance_enabled": self.config_conformance_enabled,
            "config_conformance_strict": self.config_conformance_strict,
            "account_sidebar_visible": self.account_sidebar_visible,
            "account_sidebar_width": self.account_sidebar_width,
        }


def default_shortcuts() -> dict[str, str]:
    return {
        "next_account": "Alt+Right",
        "previous_account": "Alt+Left",
        "toggle_sidebar": "Alt+S",  # legacy key: collapses the top navigation bar
        "reload": "F5",
        "lock": "Ctrl+Shift+L",
        "focus_mode": "Ctrl+Shift+F",
        "notification_center": "Ctrl+Shift+N",
        "find_in_page": "Alt+F",
        "templates": "Ctrl+Shift+T",
        "reminders": "Ctrl+Shift+R",
        "security_center": "Ctrl+Shift+B",
        "ai_tools": "Ctrl+Shift+A",
        "process_workspace": "Ctrl+Shift+P",
        "plugins": "Ctrl+Shift+E",
        "command_palette": "Ctrl+K",
        "workspaces": "Ctrl+Shift+W",
        "command_center": "Ctrl+Shift+K",
        "network_diagnostics": "Ctrl+Shift+D",
        "session_recovery": "Ctrl+Shift+H",
        "performance": "Ctrl+Shift+I",
        "automation": "Ctrl+Shift+U",
        "health_report": "Ctrl+Shift+J",
        "data_lifecycle": "Ctrl+Shift+Y",
        "session_integrity": "Ctrl+Shift+O",
        "config_conformance": "Ctrl+Shift+G",
        "account_sidebar": "Alt+Shift+S",
    }


@dataclass
class AppConfig:
    schema_version: int = SCHEMA_VERSION
    settings: AppSettings = field(default_factory=AppSettings)
    accounts: list[Account] = field(default_factory=list)
    notification_history: list[NotificationRecord] = field(default_factory=list)
    templates: list[MessageTemplate] = field(default_factory=list)
    reminders: list[Reminder] = field(default_factory=list)
    pin: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "AppConfig":
        data = data if isinstance(data, dict) else {}
        raw_accounts = data.get("accounts")
        accounts: list[Account] = []
        seen: set[str] = set()
        if isinstance(raw_accounts, list):
            for item in raw_accounts:
                account = Account.from_dict(item)
                if account and account.id not in seen:
                    accounts.append(account)
                    seen.add(account.id)
        raw_history = data.get("notification_history")
        history: list[NotificationRecord] = []
        if isinstance(raw_history, list):
            for item in raw_history:
                record = NotificationRecord.from_dict(item)
                if record:
                    history.append(record)
        templates: list[MessageTemplate] = []
        if isinstance(data.get("templates"), list):
            for item in data["templates"]:
                template = MessageTemplate.from_dict(item)
                if template:
                    templates.append(template)
        reminders: list[Reminder] = []
        if isinstance(data.get("reminders"), list):
            for item in data["reminders"]:
                reminder = Reminder.from_dict(item)
                if reminder:
                    reminders.append(reminder)
        pin = data.get("pin")
        return cls(
            schema_version=_int(data.get("schema_version"), SCHEMA_VERSION, 1, SCHEMA_VERSION),
            settings=AppSettings.from_dict(data.get("settings")),
            accounts=accounts,
            notification_history=history,
            templates=templates,
            reminders=reminders,
            pin=dict(pin) if isinstance(pin, dict) else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "settings": self.settings.to_dict(),
            "accounts": [a.to_dict() for a in self.accounts],
            "notification_history": [r.to_dict() for r in self.notification_history],
            "templates": [t.to_dict() for t in self.templates],
            "reminders": [r.to_dict() for r in self.reminders],
            "pin": dict(self.pin) if self.pin else None,
        }

    def account_by_id(self, account_id: str) -> Account | None:
        return next((a for a in self.accounts if a.id == account_id), None)

    def replace(self, **changes: Any) -> "AppConfig":
        """Return a copy with selected fields replaced (immutable-ish helper)."""
        values = {f.name: getattr(self, f.name) for f in fields(self)}
        values.update(changes)
        return AppConfig(**values)

    def replace_from(self, other: "AppConfig") -> None:
        """Replace all contents **in place** after restoring a backup.

        Existing stores, the account registry, the theme manager and the main
        window all hold references to this config's settings object and to its
        record lists. Replacing the whole AppConfig object would leave those
        references pointing at stale data, so mutate those objects instead.
        """
        self.schema_version = other.schema_version
        for descriptor in fields(other.settings):
            setattr(self.settings, descriptor.name, getattr(other.settings, descriptor.name))
        self.accounts[:] = other.accounts
        self.notification_history[:] = other.notification_history
        self.templates[:] = other.templates
        self.reminders[:] = other.reminders
        self.pin = dict(other.pin) if isinstance(other.pin, dict) else None
