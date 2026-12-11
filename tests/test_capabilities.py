from whatsduo.core.capabilities import (
    MATRIX, WHATSAPP_WEB, all_providers, get_provider, web_providers,
)
from whatsduo.core.permissions import decide, feature_name, label_for, remember


def test_exact_host_allowlist_rejects_suffix_confusion():
    # v1.6.2 bug: "evilwhatsapp.com".endswith("whatsapp.com") is True.
    assert WHATSAPP_WEB.allows_host("web.whatsapp.com") is True
    assert WHATSAPP_WEB.allows_host("evilwhatsapp.com") is False
    assert WHATSAPP_WEB.allows_host("whatsapp.com.evil.net") is False
    assert WHATSAPP_WEB.allows_host("mmg.whatsapp.net") is True
    assert WHATSAPP_WEB.allows_host("WEB.WHATSAPP.COM.") is True


def test_whatsapp_capability_matrix_is_honest():
    caps = WHATSAPP_WEB.capabilities
    assert caps.native_notifications is True
    assert caps.notification_actions is True
    assert caps.session_isolation is True
    assert caps.connection_state == "page_load_only"
    for restricted in (
        "message_content_access", "quick_reply", "global_search", "chat_folders",
        "pinned_chats", "unread_filter", "compose_injection", "reminders",
        "voice_transcription", "ai_message_summaries", "per_account_proxy",
    ):
        assert getattr(caps, restricted) is False, restricted
    assert WHATSAPP_WEB.restrictions


def test_provider_registry_fallback():
    assert get_provider("unknown-provider") is WHATSAPP_WEB
    assert WHATSAPP_WEB in all_providers()
    assert "quick reply" in " ".join(WHATSAPP_WEB.restrictions).lower()


def test_permission_policy_defaults_to_ask_and_can_be_remembered():
    from whatsduo.core.models import Account

    account = Account("a", "Work")
    assert decide(account, "MediaAudioCapture") == "ask"
    remember(account, "MediaAudioCapture", "deny")
    assert decide(account, "MediaAudioCapture") == "deny"
    assert account.permission_policy["MediaAudioCapture"] == "deny"


def test_feature_name_normalises_qt_enums():
    class FakeEnum:
        name = "MediaAudioVideoCapture"

    assert feature_name(FakeEnum()) == "MediaAudioVideoCapture"
    assert feature_name("ClipboardReadWrite") == "ClipboardReadWrite"
    assert "camera" in label_for(FakeEnum()).lower()


def test_official_api_matrix_prototype_has_honest_capabilities():
    assert MATRIX.id == "matrix"
    assert MATRIX.url == ""
    assert MATRIX.allowed_hosts == ()
    assert MATRIX.capabilities.official_api is True
    assert MATRIX.capabilities.room_list is True
    assert MATRIX.capabilities.web_wrapper is False
    assert MATRIX.capabilities.message_content_access is False
    assert MATRIX.capabilities.per_account_proxy is False
    assert "does not read or send message" in " ".join(MATRIX.restrictions).lower()
    assert WHATSAPP_WEB.capabilities.web_wrapper is True
    assert web_providers() == (WHATSAPP_WEB,)
    assert MATRIX in all_providers()
