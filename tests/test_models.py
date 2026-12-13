from whatsduo.core.models import (
    Account, AppConfig, AppSettings, NotificationRecord, ProxyConfig,
    SCHEMA_VERSION, ProxyConfig, default_shortcuts, is_web_provider,
)
from whatsduo.core.reminders import Reminder
from whatsduo.core.templates import MessageTemplate


def test_proxy_chromium_flags():
    assert ProxyConfig.from_dict({"type": "http", "host": "proxy.local", "port": 8080}).chromium_flag() == (
        "--proxy-server=http://proxy.local:8080"
    )
    assert ProxyConfig.from_dict({"type": "socks5", "host": "10.0.0.1", "port": 1080}).chromium_flag() == (
        "--proxy-server=socks5://10.0.0.1:1080"
    )
    assert ProxyConfig.from_dict({"type": "none"}).chromium_flag() is None


def test_proxy_invalid_values_fall_back_to_none():
    assert ProxyConfig.from_dict({"type": "http"}).type == "none"
    assert ProxyConfig.from_dict({"type": "http", "host": "x", "port": 99999}).type == "none"
    assert ProxyConfig.from_dict({"type": "bogus", "host": "x", "port": 1}).type == "none"


def test_proxy_has_no_password_field():
    # Proxy credentials must never live in the JSON config.
    proxy = ProxyConfig.from_dict({"type": "http", "host": "h", "port": 1, "password": "secret"})
    assert "password" not in proxy.to_dict()


def test_account_rejects_unsafe_ids():
    assert Account.from_dict({"id": "../etc", "name": "bad"}) is None
    assert Account.from_dict({"id": "acc/evil", "name": "bad"}) is None
    assert Account.from_dict({"id": "ok-id_1", "name": "Good"}) is not None
    assert Account.from_dict({"id": "ok", "name": "   "}) is None


def test_account_defaults_and_roundtrip():
    account = Account.from_dict({"id": "acc-1", "name": "Work"})
    assert account.load_on_startup is True
    assert account.notifications_enabled is True
    assert account.hide_previews is False
    assert account.permission_for("MediaAudioCapture") == "ask"
    account.set_permission("MediaAudioCapture", "deny")
    assert Account.from_dict(account.to_dict()).permission_for("MediaAudioCapture") == "deny"


def test_settings_telemetry_cannot_be_enabled_by_config():
    settings = AppSettings.from_dict({"telemetry_enabled": True, "theme": "neon"})
    assert settings.telemetry_enabled is False
    assert settings.to_dict()["telemetry_enabled"] is False
    assert settings.theme == "system"


def test_settings_shortcuts_default_and_bounds():
    settings = AppSettings.from_dict({"shortcuts": {}})
    assert settings.shortcuts == default_shortcuts()
    partial = AppSettings.from_dict({"shortcuts": {"next_account": "Ctrl+J"}})
    assert partial.shortcuts["next_account"] == "Ctrl+J"
    assert partial.shortcuts["lock"] == default_shortcuts()["lock"]
    clamped = AppSettings.from_dict({"idle_suspend_minutes": 99999, "http_cache_mb": -5})
    assert clamped.idle_suspend_minutes == 480
    assert clamped.http_cache_mb == 0


def test_settings_chromium_recovery_defaults_and_bounds():
    settings = AppSettings()
    assert settings.js_memory_mb == 0
    assert settings.keep_background_pages_active is True
    raw = settings.to_dict()
    assert raw["js_memory_mb"] == 0
    assert raw["keep_background_pages_active"] is True
    clamped = AppSettings.from_dict({
        "js_memory_mb": 99999,
        "keep_background_pages_active": False,
    })
    assert clamped.js_memory_mb == 4096
    assert clamped.keep_background_pages_active is False


def test_appconfig_roundtrip_and_deduplication():
    raw = {
        "schema_version": 2,
        "accounts": [
            {"id": "acc-1", "name": "One"},
            {"id": "acc-1", "name": "Duplicate"},
            {"id": "bad/../id", "name": "Bad"},
        ],
        "settings": {"theme": "light"},
        "notification_history": [{"account_id": "acc-1", "title": "t", "body": "b", "ts": 1}],
    }
    cfg = AppConfig.from_dict(raw)
    assert SCHEMA_VERSION == cfg.schema_version
    assert len(cfg.accounts) == 1
    assert cfg.settings.theme == "light"
    assert len(cfg.notification_history) == 1
    assert AppConfig.from_dict(cfg.to_dict()).to_dict() == cfg.to_dict()


def test_replace_helper():
    cfg = AppConfig(accounts=[Account("a", "A")])
    other = cfg.replace(settings=AppSettings.from_dict({"theme": "dark"}))
    assert other.settings.theme == "dark"
    assert cfg.settings.theme == "system"


def test_phase2_collections_and_shortcuts():
    raw = {
        "schema_version": 2,
        "accounts": [{"id": "acc-1", "name": "One"}],
        "templates": [
            {"id": "t1", "title": "Greeting", "body": "Hello", "created_ts": 1.0},
            {"id": "", "title": "bad", "body": "bad"},
        ],
        "reminders": [
            {"id": "r1", "account_id": "acc-1", "title": "Check", "due_ts": 10.0, "note": "n"},
            {"id": "r2", "account_id": "acc-1", "title": "", "due_ts": 10.0},
        ],
    }
    cfg = AppConfig.from_dict(raw)
    assert len(cfg.templates) == 1 and cfg.templates[0].title == "Greeting"
    assert len(cfg.reminders) == 1 and cfg.reminders[0].note == "n"
    assert cfg.to_dict()["templates"][0]["id"] == "t1"
    assert cfg.to_dict()["reminders"][0]["id"] == "r1"
    for key in ("find_in_page", "templates", "reminders", "security_center", "ai_tools", "health_report", "data_lifecycle"):
        assert key in default_shortcuts()
        assert key in AppSettings.from_dict({}).shortcuts


def test_phase4_ai_settings_are_additive_bounded_and_secret_free():
    raw = {
        "ai_provider": "openai_compatible",
        "ai_endpoint": "https://ai.example.com/v1",
        "ai_model": "model-x",
        "ai_target_language": "French",
        "api_key": "must-not-be-persisted",
    }
    settings = AppSettings.from_dict(raw)
    assert settings.ai_provider == "openai_compatible"
    assert settings.ai_endpoint == "https://ai.example.com/v1"
    assert settings.ai_model == "model-x"
    assert settings.ai_target_language == "French"
    assert "api_key" not in settings.to_dict()
    assert "must-not-be-persisted" not in str(settings.to_dict())
    assert AppSettings.from_dict({"ai_provider": "bogus"}).ai_provider == "local_text_tools"
    assert default_shortcuts()["ai_tools"] == "Ctrl+Shift+A"

    cfg = AppConfig()
    settings_ref = cfg.settings
    restored = AppConfig.from_dict({"settings": raw})
    cfg.replace_from(restored)
    assert cfg.settings is settings_ref
    assert cfg.settings.ai_provider == "openai_compatible"
    assert cfg.settings.ai_endpoint == "https://ai.example.com/v1"
    assert "api_key" not in cfg.to_dict()["settings"]


def test_replace_from_preserves_object_and_list_identity():
    cfg = AppConfig(accounts=[Account("acc-old", "Old")])
    settings_ref = cfg.settings
    accounts_ref = cfg.accounts
    history_ref = cfg.notification_history
    templates_ref = cfg.templates
    reminders_ref = cfg.reminders

    restored = AppConfig(
        schema_version=SCHEMA_VERSION,
        settings=AppSettings.from_dict({"theme": "dark", "notification_history_limit": 7}),
        accounts=[Account("acc-new", "New")],
        notification_history=[NotificationRecord("acc-new", "t", "b", 1.0)],
        templates=[MessageTemplate("t1", "Title", "Body", 1.0)],
        reminders=[Reminder("r1", "acc-new", "Check", 2.0)],
        pin={"salt": "00", "hash": "11", "iterations": 1000},
    )
    cfg.replace_from(restored)
    assert cfg.settings is settings_ref and cfg.settings.theme == "dark"
    assert cfg.settings.notification_history_limit == 7
    assert cfg.accounts is accounts_ref and cfg.accounts[0].name == "New"
    assert cfg.notification_history is history_ref and len(history_ref) == 1
    assert cfg.templates is templates_ref and templates_ref[0].title == "Title"
    assert cfg.reminders is reminders_ref and reminders_ref[0].title == "Check"
    assert cfg.pin == {"salt": "00", "hash": "11", "iterations": 1000}
    assert cfg.to_dict()["accounts"][0]["id"] == "acc-new"


def test_phase4b_settings_are_bounded_non_secret_and_round_trip():
    settings = AppSettings(
        process_isolation_enabled=True,
        matrix_homeserver="https://matrix.example.org",
    )
    data = settings.to_dict()
    assert data["process_isolation_enabled"] is True
    assert data["matrix_homeserver"] == "https://matrix.example.org"
    assert "access_token" not in data
    assert AppSettings.from_dict(data).to_dict() == data
    assert default_shortcuts()["process_workspace"] == "Ctrl+Shift+P"


def test_account_proxy_round_trip_and_provider_guard():
    account = Account("acc-a", "Work", proxy=ProxyConfig("socks5", "proxy.local", 1080))
    restored = Account.from_dict(account.to_dict())
    assert restored.proxy.type == "socks5"
    assert restored.proxy.chromium_flag() == "--proxy-server=socks5://proxy.local:1080"
    assert "password" not in restored.to_dict()["proxy"]
    assert Account.from_dict({
        "id": "acc-m", "name": "Matrix", "provider": "matrix"
    }).provider == "whatsapp_web"
    assert is_web_provider("whatsapp_web") is True
    assert is_web_provider("matrix") is False


def test_phase5a_setting_and_shortcut_are_additive_and_round_trip():
    settings = AppSettings(update_manifest_url="https://example.org/current.json")
    data = settings.to_dict()
    assert data["update_manifest_url"] == "https://example.org/current.json"
    assert "manifest_signature" not in data
    assert AppSettings.from_dict(data).to_dict() == data
    assert default_shortcuts()["plugins"] == "Ctrl+Shift+E"
    assert default_shortcuts()["health_report"] == "Ctrl+Shift+J"
    assert default_shortcuts()["data_lifecycle"] == "Ctrl+Shift+Y"
    assert default_shortcuts()["session_integrity"] == "Ctrl+Shift+O"
    assert default_shortcuts()["config_conformance"] == "Ctrl+Shift+G"
