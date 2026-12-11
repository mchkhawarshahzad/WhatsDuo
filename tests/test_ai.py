"""Pure-Python tests for consent-gated AI providers (no Qt, no real network)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

import whatsduo.providers.ai as ai_module
from whatsduo.core.ai import (
    AIConsent,
    AIConsentRequired,
    AIProviderCapabilities,
    AIProviderError,
    AIProviderUnavailable,
    AIRequest,
    AIRequestError,
    AIAssistant,
    AIOperation,
    UnsupportedAIOperation,
)
from whatsduo.core.capabilities import WHATSAPP_WEB
from whatsduo.core.config import ConfigStore
from whatsduo.core.models import AppSettings, ProxyConfig, SCHEMA_VERSION
from whatsduo.core.security import SecretServiceUnavailable
from whatsduo.providers.ai import (
    EXTERNAL_AI_PROVIDER_ID,
    LOCAL_AI_PROVIDER_ID,
    LocalTextToolsProvider,
    OpenAICompatibleProvider,
    build_ai_assistant,
)


class FakeSecretStore:
    def __init__(self, values=None, *, available: bool = True):
        self.values = dict(values or {})
        self.available_flag = available
        self.calls = []

    def available(self) -> bool:
        return self.available_flag

    def get(self, key: str):
        if not self.available_flag:
            raise SecretServiceUnavailable("unavailable")
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        if not self.available_flag:
            raise SecretServiceUnavailable("unavailable")
        self.values[key] = value
        self.calls.append(("set", key, value))

    def delete(self, key: str) -> bool:
        if not self.available_flag:
            return False
        self.calls.append(("delete", key))
        return self.values.pop(key, None) is not None


class FakeResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self, amount: int = -1) -> bytes:
        return self._body if amount < 0 else self._body[:amount]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    def __init__(self, payload: dict):
        self.payload = payload
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append((request, timeout))
        return FakeResponse(self.payload)


def _external_assistant(*, key: str | None = "sk-secret", proxy=None, available=True):
    provider = OpenAICompatibleProvider(
        "https://api.example.com/v1/chat/completions", "test-model", proxy
    )
    values = {}
    if key is not None:
        values[AIAssistant.key_id(EXTERNAL_AI_PROVIDER_ID)] = key
    store = FakeSecretStore(values, available=available)
    return AIAssistant([provider], store), provider, store


def _consent_for(spec, request: AIRequest, *, confirmed: bool = True) -> AIConsent:
    return AIConsent(
        provider_id=spec.id,
        fingerprint=request.fingerprint(spec),
        confirmed=confirmed,
    )


def test_default_assistant_is_offline_and_settings_have_no_api_key():
    settings = AppSettings()
    assistant = build_ai_assistant(settings, FakeSecretStore())
    assert settings.ai_provider == LOCAL_AI_PROVIDER_ID
    assert assistant.specs()[0].id == LOCAL_AI_PROVIDER_ID
    assert "api_key" not in settings.to_dict()
    assert settings.telemetry_enabled is False


def test_ai_settings_roundtrip_and_config_never_store_api_key(tmp_path):
    settings = AppSettings.from_dict({
        "ai_provider": "not-a-provider",
        "ai_endpoint": "https://ai.example.com/v1",
        "ai_model": "model-x",
        "ai_target_language": "French",
        "api_key": "must-be-ignored",
    })
    assert settings.ai_provider == LOCAL_AI_PROVIDER_ID
    assert "api_key" not in settings.to_dict()
    store = ConfigStore(tmp_path / "data")
    cfg = store.load()
    cfg.settings.ai_endpoint = settings.ai_endpoint
    cfg.settings.ai_model = settings.ai_model
    cfg.settings.ai_target_language = settings.ai_target_language
    store.save(cfg)
    text = store.path.read_text(encoding="utf-8")
    assert "ai_endpoint" in text
    assert "api_key" not in text
    assert "must-be-ignored" not in text
    assert cfg.schema_version == SCHEMA_VERSION


def test_ai_capability_matrices_are_honest_and_enforced():
    local = LocalTextToolsProvider()
    external = OpenAICompatibleProvider(
        "https://api.example.com/v1/chat/completions", "test-model"
    )
    assert local.spec.capabilities.operations() == (AIOperation.REWRITE,)
    assert external.spec.capabilities.operations() == (
        AIOperation.REWRITE, AIOperation.TRANSLATE,
    )
    assert external.spec.capabilities.external_network is True
    assert external.spec.capabilities.requires_api_key is True
    assert WHATSAPP_WEB.capabilities.message_content_access is False

    assistant = AIAssistant([local], FakeSecretStore())
    request = AIRequest(AIOperation.TRANSLATE, "Hello", "French")
    spec = assistant.get_spec(LOCAL_AI_PROVIDER_ID)
    with pytest.raises(UnsupportedAIOperation):
        assistant.run(
            LOCAL_AI_PROVIDER_ID, request, _consent_for(spec, request)
        )


def test_consent_is_bound_to_exact_text_provider_disclosure_and_endpoint():
    provider = OpenAICompatibleProvider(
        "https://api.example.com/v1/chat/completions", "test-model"
    )
    spec = provider.spec
    request = AIRequest(AIOperation.REWRITE, "Hello world")
    consent = _consent_for(spec, request)
    assert consent.matches(spec, request) is True
    assert replace(consent, confirmed=False).matches(spec, request) is False
    assert consent.matches(spec, replace(request, text="Hello world!")) is False
    assert consent.matches(spec, replace(request, operation=AIOperation.TRANSLATE)) is False
    assert consent.matches(replace(spec, endpoint="https://other.example/v1"), request) is False
    assert consent.matches(replace(spec, disclosure="different policy"), request) is False
    assert consent.matches(replace(spec, id="other-provider"), request) is False


def test_local_rewrite_requires_confirmed_consent_and_never_uses_network(monkeypatch):
    monkeypatch.setattr(
        ai_module.urllib.request,
        "build_opener",
        lambda *args, **kwargs: pytest.fail("local provider must not open a network connection"),
    )
    assistant = AIAssistant([LocalTextToolsProvider()], FakeSecretStore())
    spec = assistant.get_spec(LOCAL_AI_PROVIDER_ID)
    request = AIRequest(AIOperation.REWRITE, "  Hello   world \n\n This  is  text  ")
    with pytest.raises(AIConsentRequired):
        assistant.run(
            LOCAL_AI_PROVIDER_ID, request, _consent_for(spec, request, confirmed=False)
        )
    result = assistant.run(
        LOCAL_AI_PROVIDER_ID, request, _consent_for(spec, request)
    )
    assert result.text == "Hello world\n\nThis is text"
    assert "offline" in " ".join(result.warnings).lower()
    assert "Hello   world" in assistant.preview_payload(LOCAL_AI_PROVIDER_ID, request)


def test_external_request_sends_only_exact_text_fixed_instruction_and_key_header(monkeypatch):
    assistant, provider, store = _external_assistant()
    spec = assistant.get_spec(EXTERNAL_AI_PROVIDER_ID)
    request = AIRequest(AIOperation.TRANSLATE, "Hello world", "French")
    consent = _consent_for(spec, request)
    opener = FakeOpener({"choices": [{"message": {"content": "Bonjour"}}]})
    monkeypatch.setattr(
        ai_module.urllib.request, "build_opener", lambda *args, **kwargs: opener
    )

    result = assistant.run(EXTERNAL_AI_PROVIDER_ID, request, consent)

    assert result.text == "Bonjour"
    assert "external" in " ".join(result.warnings).lower()
    assert len(opener.requests) == 1
    req, timeout = opener.requests[0]
    assert timeout == provider.TIMEOUT_SECONDS
    assert req.full_url == provider.endpoint
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer sk-secret"
    body = json.loads(req.data.decode("utf-8"))
    assert body["model"] == "test-model"
    assert body["messages"][0]["role"] == "system"
    assert "French" in body["messages"][0]["content"]
    assert body["messages"][1] == {"role": "user", "content": "Hello world"}
    assert "sk-secret" not in req.data.decode("utf-8")
    assert "account_id" not in body
    assert store.values[AIAssistant.key_id(EXTERNAL_AI_PROVIDER_ID)] == "sk-secret"


def test_external_request_requires_consent_and_secret_service_key(monkeypatch):
    assistant, provider, _ = _external_assistant(key=None)
    spec = assistant.get_spec(EXTERNAL_AI_PROVIDER_ID)
    request = AIRequest(AIOperation.REWRITE, "Hello")
    monkeypatch.setattr(
        ai_module.urllib.request,
        "build_opener",
        lambda *args, **kwargs: pytest.fail("request must not be sent"),
    )
    with pytest.raises(AIConsentRequired):
        assistant.run(
            EXTERNAL_AI_PROVIDER_ID, request, _consent_for(spec, request, confirmed=False)
        )
    with pytest.raises(AIProviderUnavailable):
        assistant.run(EXTERNAL_AI_PROVIDER_ID, request, _consent_for(spec, request))

    unavailable, _, _ = _external_assistant(key=None, available=False)
    with pytest.raises(AIProviderUnavailable):
        unavailable.set_api_key(EXTERNAL_AI_PROVIDER_ID, "sk-secret")
    with pytest.raises(AIProviderUnavailable):
        unavailable.run(
            EXTERNAL_AI_PROVIDER_ID, request, _consent_for(spec, request)
        )


def test_payload_preview_shows_exact_text_but_never_key_or_network(monkeypatch):
    assistant, _, _ = _external_assistant()
    request = AIRequest(AIOperation.REWRITE, "Sensitive pasted text")
    monkeypatch.setattr(
        ai_module.urllib.request,
        "build_opener",
        lambda *args, **kwargs: pytest.fail("preview must not make a request"),
    )
    preview = assistant.preview_payload(EXTERNAL_AI_PROVIDER_ID, request)
    assert "Sensitive pasted text" in preview
    assert "sk-secret" not in preview
    assert '"model": "test-model"' in preview


def test_http_proxy_is_used_for_external_requests_but_loopback_bypasses_it(monkeypatch):
    proxy = ProxyConfig.from_dict({"type": "http", "host": "proxy.local", "port": 8080})
    assistant, _, _ = _external_assistant(proxy=proxy)
    spec = assistant.get_spec(EXTERNAL_AI_PROVIDER_ID)
    request = AIRequest(AIOperation.REWRITE, "Hello")
    opener = FakeOpener({"choices": [{"message": {"content": "Hi"}}]})
    captured = []

    def fake_build_opener(*handlers):
        captured.append(handlers)
        return opener

    monkeypatch.setattr(ai_module.urllib.request, "build_opener", fake_build_opener)
    assistant.run(EXTERNAL_AI_PROVIDER_ID, request, _consent_for(spec, request))
    proxy_handlers = [
        h for h in captured[0]
        if isinstance(h, ai_module.urllib.request.ProxyHandler)
    ]
    assert proxy_handlers
    assert proxy_handlers[0].proxies["https"] == "http://proxy.local:8080"

    loopback_provider = OpenAICompatibleProvider(
        "http://localhost:11434/v1/chat/completions", "local-model", proxy
    )
    loopback_assistant = AIAssistant(
        [loopback_provider],
        FakeSecretStore({AIAssistant.key_id(EXTERNAL_AI_PROVIDER_ID): "sk-secret"}),
    )
    loopback_spec = loopback_assistant.get_spec(EXTERNAL_AI_PROVIDER_ID)
    captured.clear()
    loopback_assistant.run(
        EXTERNAL_AI_PROVIDER_ID, request, _consent_for(loopback_spec, request)
    )
    assert captured[0] == ()


def test_socks5_proxy_disables_external_capabilities_without_faking_controls():
    proxy = ProxyConfig.from_dict({"type": "socks5", "host": "127.0.0.1", "port": 1080})
    provider = OpenAICompatibleProvider(
        "https://api.example.com/v1/chat/completions", "test-model", proxy
    )
    assert provider.spec.capabilities.operations() == ()
    assert "SOCKS5" in provider.spec.disclosure
    with pytest.raises(UnsupportedAIOperation):
        AIRequest(AIOperation.REWRITE, "Hello").validate(provider.spec)

    settings = AppSettings()
    settings.global_proxy = proxy
    assistant = build_ai_assistant(settings, FakeSecretStore())
    assert assistant.get_spec(EXTERNAL_AI_PROVIDER_ID).capabilities.operations() == ()


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://example.com/v1/chat/completions",
        "file:///etc/passwd",
        "https://user:pass@example.com/v1",
        "https://example.com:not-a-port/v1",
    ],
)
def test_external_endpoint_rejects_unsafe_urls(endpoint):
    with pytest.raises(AIProviderError):
        OpenAICompatibleProvider(endpoint, "test-model")


def test_loopback_http_endpoint_is_allowed_for_local_models():
    provider = OpenAICompatibleProvider(
        "http://127.0.0.1:11434/v1/chat/completions", "local-model"
    )
    assert provider.endpoint.startswith("http://127.0.0.1:")
    assert provider.spec.capabilities.operations() == (
        AIOperation.REWRITE, AIOperation.TRANSLATE,
    )


def test_request_validation_bounds_text_and_requires_translation_language():
    spec = OpenAICompatibleProvider(
        "https://api.example.com/v1/chat/completions", "test-model"
    ).spec
    with pytest.raises(AIRequestError):
        AIRequest(AIOperation.REWRITE, " ").validate(spec)
    with pytest.raises(AIRequestError):
        AIRequest(AIOperation.REWRITE, "x" * (spec.capabilities.max_input_chars + 1)).validate(spec)
    with pytest.raises(AIRequestError):
        AIRequest(AIOperation.TRANSLATE, "Hello", "").validate(spec)
    assert AIProviderCapabilities().operations() == ()
