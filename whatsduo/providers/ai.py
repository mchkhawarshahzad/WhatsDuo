"""AI text-tool providers.

The default provider is offline and deterministic. The optional external
provider implements the widely used OpenAI-compatible chat-completions shape
using only the Python standard library. No provider here receives a
``QWebEngineProfile``, a session directory, cookies or WhatsApp message
content: the caller passes explicitly pasted text after per-request consent.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ..core.ai import (
    AI_CONSENT_VERSION,
    AIOperation,
    AIError,
    AIProviderCapabilities,
    AIProviderError,
    AIProviderSpec,
    AIProviderUnavailable,
    AIRequest,
    AIRequestError,
    AIResult,
    AIAssistant,
    UnsupportedAIOperation,
)
from ..core.models import DEFAULT_AI_ENDPOINT, DEFAULT_AI_MODEL, ProxyConfig
from ..core.security import SecretStore

log = logging.getLogger(__name__)

LOCAL_AI_PROVIDER_ID = "local_text_tools"
EXTERNAL_AI_PROVIDER_ID = "openai_compatible"
AI_PROVIDER_IDS = (LOCAL_AI_PROVIDER_ID, EXTERNAL_AI_PROVIDER_ID)
AI_PROVIDER_LABELS = {
    LOCAL_AI_PROVIDER_ID: "Local text tools (offline)",
    EXTERNAL_AI_PROVIDER_ID: "OpenAI-compatible endpoint (external)",
}


def _validate_endpoint(endpoint: str) -> str:
    value = (endpoint or "").strip().replace("\x00", "")
    if not value or len(value) > 2048:
        raise AIProviderError("The AI endpoint is missing or too long.")
    try:
        parsed = urllib.parse.urlparse(value)
        _ = parsed.port  # raises ValueError for a malformed port
    except ValueError as exc:
        raise AIProviderError("The AI endpoint is invalid.") from exc
    if parsed.username or parsed.password:
        raise AIProviderError("Credentials must not be embedded in the AI endpoint.")
    if parsed.scheme == "https" and parsed.hostname:
        return value
    if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
        return value
    raise AIProviderError("The AI endpoint must use HTTPS or loopback HTTP.")


def _validate_model(model: str) -> str:
    value = (model or "").strip().replace("\x00", "")
    if not value or len(value) > 100 or any(ord(char) < 32 for char in value):
        raise AIProviderError("The AI model name is invalid.")
    return value


def _tidy_text(text: str) -> str:
    """Deterministic whitespace cleanup; preserve blank lines as paragraphs."""
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = re.split(r"\n\s*\n", normalised)
    cleaned = [" ".join(paragraph.split()) for paragraph in paragraphs]
    return "\n\n".join(paragraph for paragraph in cleaned if paragraph)


class LocalTextToolsProvider:
    """Offline deterministic text cleanup — explicitly not generative AI."""

    def __init__(self) -> None:
        self.spec = AIProviderSpec(
            id=LOCAL_AI_PROVIDER_ID,
            display_name=AI_PROVIDER_LABELS[LOCAL_AI_PROVIDER_ID],
            disclosure=(
                "Offline text tools run deterministic whitespace cleanup in this "
                "process. No text leaves the machine, no API key is used, and this "
                "is not generative AI. The exact text is shown below before you "
                "confirm the one-off request."
            ),
            capabilities=AIProviderCapabilities(
                rewrite=True,
                translate=False,
                external_network=False,
                requires_api_key=False,
                max_input_chars=10_000,
            ),
            policy_version=AI_CONSENT_VERSION,
        )

    def run(self, request: AIRequest, *, api_key: str | None = None) -> AIResult:
        request.validate(self.spec)
        if request.operation != AIOperation.REWRITE:
            raise UnsupportedAIOperation("The local provider only supports rewriting.")
        return AIResult(
            text=_tidy_text(request.text),
            provider_id=self.spec.id,
            operation=request.operation,
            warnings=("Offline deterministic cleanup only; no generative AI or network request was used.",),
        )

    def preview_payload(self, request: AIRequest) -> str:
        request.validate(self.spec)
        return "No network request. Exact text processed locally:\n\n" + request.text


class OpenAICompatibleProvider:
    """Optional external provider using an OpenAI-compatible chat endpoint."""

    TIMEOUT_SECONDS = 15
    MAX_RESPONSE_BYTES = 1_000_000
    MAX_OUTPUT_CHARS = 20_000

    def __init__(
        self,
        endpoint: str = DEFAULT_AI_ENDPOINT,
        model: str = DEFAULT_AI_MODEL,
        proxy: ProxyConfig | None = None,
    ) -> None:
        self.endpoint = _validate_endpoint(endpoint)
        self.model = _validate_model(model)
        self.proxy = proxy
        socks5_blocked = bool(proxy and proxy.type == "socks5")
        capabilities = AIProviderCapabilities(
            rewrite=not socks5_blocked,
            translate=not socks5_blocked,
            external_network=True,
            requires_api_key=True,
            max_input_chars=8_000,
        )
        if socks5_blocked:
            route = (
                "This provider is disabled while a SOCKS5 proxy is configured: "
                "Python's urllib cannot honour that proxy for AI requests."
            )
        elif proxy and proxy.type == "http" and proxy.host and proxy.port:
            route = (
                f"External AI requests use the configured HTTP proxy "
                f"{proxy.host}:{proxy.port}; loopback endpoints bypass it."
            )
        else:
            route = (
                "External AI requests use standard environment proxy settings; "
                "the Chromium proxy flag does not apply to them."
            )
        disclosure = (
            "External AI. Sends the exact request body shown below to "
            f"{self.endpoint} using model {self.model}. A fixed instruction tells "
            "the model which operation to perform; the API key is sent separately "
            "in the Authorization header and is never shown or written to config. "
            "The provider may retain or process the text under its own policy. "
            "WhatsDuo sends no chats, cookies, account IDs, profile paths or "
            "telemetry. Do not paste secrets. " + route
        )
        self.spec = AIProviderSpec(
            id=EXTERNAL_AI_PROVIDER_ID,
            display_name=AI_PROVIDER_LABELS[EXTERNAL_AI_PROVIDER_ID],
            disclosure=disclosure,
            endpoint=self.endpoint,
            model=self.model,
            capabilities=capabilities,
            policy_version=AI_CONSENT_VERSION,
        )

    def instruction_for(self, request: AIRequest) -> str:
        if request.operation == AIOperation.REWRITE:
            return "Rewrite the user's text clearly and concisely. Return only the rewritten text."
        if request.operation == AIOperation.TRANSLATE:
            return (
                f"Translate the user's text into {request.target_language.strip()}. "
                "Return only the translation."
            )
        raise AIRequestError("Choose a supported AI operation.")

    def build_payload(self, request: AIRequest) -> dict[str, Any]:
        request.validate(self.spec)
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.instruction_for(request)},
                {"role": "user", "content": request.text},
            ],
            "temperature": 0.2,
            "stream": False,
        }

    def preview_payload(self, request: AIRequest) -> str:
        return json.dumps(self.build_payload(request), ensure_ascii=False, indent=2)

    def _should_use_configured_proxy(self) -> bool:
        if not self.proxy or self.proxy.type != "http" or not self.proxy.host or not self.proxy.port:
            return False
        host = urllib.parse.urlparse(self.endpoint).hostname
        return host not in {"localhost", "127.0.0.1", "::1"}

    def _opener(self):
        if self._should_use_configured_proxy():
            proxy_url = f"http://{self.proxy.host}:{self.proxy.port}"
            return urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
            )
        return urllib.request.build_opener()

    def run(self, request: AIRequest, *, api_key: str | None = None) -> AIResult:
        if self.proxy and self.proxy.type == "socks5":
            raise AIProviderUnavailable(
                "External AI is disabled while a SOCKS5 proxy is configured."
            )
        if not api_key:
            raise AIProviderUnavailable("Store an API key before using this provider.")
        payload = self.build_payload(request)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with self._opener().open(req, timeout=self.TIMEOUT_SECONDS) as response:
                raw = response.read(self.MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise AIProviderError(f"The AI provider rejected the request (HTTP {exc.code}).") from exc
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise AIProviderError("Could not reach the AI provider.") from exc
        if len(raw) > self.MAX_RESPONSE_BYTES:
            raise AIProviderError("The AI provider returned too much data.")
        try:
            parsed = json.loads(raw.decode("utf-8"))
            text = parsed["choices"][0]["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError("The AI provider returned an unexpected response.") from exc
        if not isinstance(text, str):
            raise AIProviderError("The AI provider returned an unexpected response.")
        text = text.strip()
        if not text:
            raise AIProviderError("The AI provider returned no text.")
        if len(text) > self.MAX_OUTPUT_CHARS:
            raise AIProviderError("The AI provider returned too much text.")
        return AIResult(
            text=text,
            provider_id=self.spec.id,
            operation=request.operation,
            warnings=("External provider response; review before using or pasting it.",),
        )


def build_ai_assistant(settings: Any, secret_store: Any | None = None) -> AIAssistant:
    """Create the default offline + optional external providers from config."""
    local = LocalTextToolsProvider()
    proxy = getattr(settings, "global_proxy", None)
    try:
        external = OpenAICompatibleProvider(
            getattr(settings, "ai_endpoint", DEFAULT_AI_ENDPOINT),
            getattr(settings, "ai_model", DEFAULT_AI_MODEL),
            proxy,
        )
    except AIError as exc:
        log.warning("Invalid AI endpoint/model in config; using defaults: %s", exc)
        external = OpenAICompatibleProvider(DEFAULT_AI_ENDPOINT, DEFAULT_AI_MODEL, proxy)
    return AIAssistant([local, external], secret_store=secret_store or SecretStore())
