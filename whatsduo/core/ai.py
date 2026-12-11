"""Consent-gated AI provider contracts (pure Python, no Qt and no network I/O).

This module defines the capability matrix, per-request consent binding and the
service facade. Actual text transformations and HTTP requests live in
``whatsduo.providers.ai``; this layer never reads WhatsApp Web content, never
persists prompts/results, and never stores an API key in the JSON config.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Protocol

from .security import SecretServiceUnavailable, SecretStore

AI_CONSENT_VERSION = 1


class AIOperation:
    REWRITE = "rewrite"
    TRANSLATE = "translate"


AI_OPERATIONS = (AIOperation.REWRITE, AIOperation.TRANSLATE)
AI_OPERATION_LABELS = {
    AIOperation.REWRITE: "Rewrite / tidy text",
    AIOperation.TRANSLATE: "Translate text",
}


class AIError(RuntimeError):
    """Base class for user-safe AI errors (never includes prompt text or keys)."""


class AIRequestError(AIError):
    pass


class AIConsentRequired(AIError):
    pass


class UnsupportedAIOperation(AIError):
    pass


class AIProviderUnavailable(AIError):
    pass


class AIProviderError(AIError):
    pass


@dataclass(frozen=True)
class AIProviderCapabilities:
    """Honest, UI-enforced capability matrix for one AI provider."""

    rewrite: bool = False
    translate: bool = False
    external_network: bool = False
    requires_api_key: bool = False
    max_input_chars: int = 4_000

    def supports(self, operation: str) -> bool:
        return operation in AI_OPERATIONS and bool(getattr(self, operation, False))

    def operations(self) -> tuple[str, ...]:
        return tuple(op for op in AI_OPERATIONS if self.supports(op))


@dataclass(frozen=True)
class AIProviderSpec:
    id: str
    display_name: str
    disclosure: str
    endpoint: str = ""
    model: str = ""
    capabilities: AIProviderCapabilities = field(default_factory=AIProviderCapabilities)
    policy_version: int = AI_CONSENT_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "display_name": self.display_name,
            "disclosure": self.disclosure,
            "endpoint": self.endpoint,
            "model": self.model,
            "capabilities": asdict(self.capabilities),
            "policy_version": self.policy_version,
        }


@dataclass(frozen=True)
class AIRequest:
    operation: str
    text: str
    target_language: str = ""

    def validate(self, spec: AIProviderSpec) -> None:
        if self.operation not in AI_OPERATIONS:
            raise AIRequestError("Choose a supported AI operation.")
        if not spec.capabilities.supports(self.operation):
            raise UnsupportedAIOperation("The selected provider does not support this operation.")
        if not isinstance(self.text, str) or not self.text.strip():
            raise AIRequestError("Paste some text before running an AI operation.")
        if "\x00" in self.text:
            raise AIRequestError("The pasted text contains an unsupported control character.")
        if len(self.text) > spec.capabilities.max_input_chars:
            raise AIRequestError("The pasted text is too long for this provider.")
        if "\x00" in self.target_language or len(self.target_language) > 64:
            raise AIRequestError("The target language is invalid.")
        if self.operation == AIOperation.TRANSLATE and not self.target_language.strip():
            raise AIRequestError("Enter a target language for translation.")

    def fingerprint(self, spec: AIProviderSpec) -> str:
        """Bind consent to the exact text, operation and provider disclosure."""
        canonical = {
            "consent_version": AI_CONSENT_VERSION,
            "provider_id": spec.id,
            "policy_version": spec.policy_version,
            "endpoint": spec.endpoint,
            "model": spec.model,
            "disclosure": spec.disclosure,
            "external_network": spec.capabilities.external_network,
            "requires_api_key": spec.capabilities.requires_api_key,
            "operation": self.operation,
            "target_language": self.target_language,
            "text": self.text,
        }
        payload = json.dumps(
            canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class AIConsent:
    provider_id: str
    fingerprint: str
    confirmed: bool = False
    version: int = AI_CONSENT_VERSION

    def matches(self, spec: AIProviderSpec, request: AIRequest) -> bool:
        return (
            self.confirmed
            and self.version == AI_CONSENT_VERSION
            and self.provider_id == spec.id
            and hmac.compare_digest(self.fingerprint, request.fingerprint(spec))
        )


@dataclass(frozen=True)
class AIResult:
    text: str
    provider_id: str
    operation: str
    warnings: tuple[str, ...] = ()


class AIProvider(Protocol):
    spec: AIProviderSpec

    def run(self, request: AIRequest, *, api_key: str | None = None) -> AIResult:
        ...

    def preview_payload(self, request: AIRequest) -> str:
        ...


class AIAssistant:
    """Facade enforcing capabilities, per-request consent and Secret Service keys."""

    def __init__(
        self,
        providers: Iterable[AIProvider],
        secret_store: Any | None = None,
    ) -> None:
        self._providers: dict[str, AIProvider] = {}
        for provider in providers:
            if provider.spec.id in self._providers:
                raise ValueError(f"Duplicate AI provider {provider.spec.id!r}")
            self._providers[provider.spec.id] = provider
        if not self._providers:
            raise ValueError("At least one AI provider is required")
        self.secret_store = secret_store if secret_store is not None else SecretStore()

    def specs(self) -> tuple[AIProviderSpec, ...]:
        return tuple(provider.spec for provider in self._providers.values())

    def get_spec(self, provider_id: str) -> AIProviderSpec:
        return self._get_provider(provider_id).spec

    def capabilities(self, provider_id: str) -> AIProviderCapabilities:
        return self.get_spec(provider_id).capabilities

    @staticmethod
    def key_id(provider_id: str) -> str:
        return f"ai.{provider_id}.api_key"

    def has_api_key(self, provider_id: str) -> bool:
        spec = self.get_spec(provider_id)
        if not spec.capabilities.requires_api_key:
            return True
        try:
            return bool(self.secret_store.get(self.key_id(provider_id)))
        except SecretServiceUnavailable:
            return False

    def set_api_key(self, provider_id: str, key: str) -> None:
        spec = self.get_spec(provider_id)
        if not spec.capabilities.requires_api_key:
            raise AIProviderUnavailable("This provider does not use an API key.")
        if not isinstance(key, str) or not key.strip():
            raise AIRequestError("Enter an API key.")
        try:
            if not self.secret_store.available():
                raise AIProviderUnavailable("Secret Service is unavailable; the API key was not stored.")
            self.secret_store.set(self.key_id(provider_id), key)
        except SecretServiceUnavailable as exc:
            raise AIProviderUnavailable("Secret Service is unavailable; the API key was not stored.") from exc

    def delete_api_key(self, provider_id: str) -> bool:
        try:
            return bool(self.secret_store.delete(self.key_id(provider_id)))
        except SecretServiceUnavailable:
            return False

    def preview_payload(self, provider_id: str, request: AIRequest) -> str:
        provider = self._get_provider(provider_id)
        try:
            return provider.preview_payload(request)
        except AIError as exc:
            return str(exc)
        except Exception:  # pragma: no cover - defensive, never leak prompt text
            return "Could not build a request preview."

    def run(self, provider_id: str, request: AIRequest, consent: AIConsent) -> AIResult:
        provider = self._get_provider(provider_id)
        spec = provider.spec
        request.validate(spec)
        if not consent.matches(spec, request):
            raise AIConsentRequired("Confirm consent for this exact text and provider before continuing.")
        api_key: str | None = None
        if spec.capabilities.requires_api_key:
            try:
                api_key = self.secret_store.get(self.key_id(provider_id))
            except SecretServiceUnavailable as exc:
                raise AIProviderUnavailable("Secret Service is unavailable; no API key could be read.") from exc
            if not api_key:
                raise AIProviderUnavailable("Store an API key in Secret Service before using this provider.")
        try:
            return provider.run(request, api_key=api_key)
        except AIError:
            raise
        except Exception as exc:  # no prompt text or key in the user-facing message
            raise AIProviderError("The AI provider failed to complete this request.") from exc

    def _get_provider(self, provider_id: str) -> AIProvider:
        try:
            return self._providers[provider_id]
        except KeyError:
            raise AIProviderUnavailable("Unknown AI provider.") from None
