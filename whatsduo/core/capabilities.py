"""Provider abstraction and capability matrix.

The UI is capability-driven: a control is only shown when the active provider
declares support for it. This is what keeps multi-messenger support honest —
Telegram/Signal/Discord do not expose the same integration surfaces, and
WhatsApp Web exposes very few of them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ProviderCapabilities:
    # Integration surfaces QtWebEngine legitimately provides
    native_notifications: bool = False
    notification_actions: bool = False  # "open" action via QWebEngineNotification.click()
    attachments: bool = False
    downloads: bool = False
    page_search: bool = False           # QWebEngineView.findText(), per page only
    session_isolation: bool = False     # separate QWebEngineProfile per account
    per_account_proxy: bool = False     # requires process isolation in QtWebEngine
    connection_state: str = "none"      # none | page_load_only | native

    # Surfaces that need a supported provider API. All default to False.
    message_content_access: bool = False
    quick_reply: bool = False
    global_search: bool = False
    chat_folders: bool = False
    pinned_chats: bool = False
    unread_filter: bool = False
    compose_injection: bool = False
    reminders: bool = False                # conversation reminders; app-level local reminders need no provider API
    voice_transcription: bool = False
    ai_message_summaries: bool = False


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    display_name: str
    url: str
    allowed_hosts: tuple[str, ...]
    capabilities: ProviderCapabilities
    restrictions: tuple[str, ...] = ()
    auth_note: str = ""

    def allows_host(self, host: str) -> bool:
        """Exact/suffix-safe host check (fixes v1.6.2 ``endswith`` bug)."""
        host = host.lower().rstrip(".")
        return any(host == allowed or host.endswith("." + allowed) for allowed in self.allowed_hosts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "display_name": self.display_name,
            "capabilities": self.capabilities.__dict__,
            "restrictions": list(self.restrictions),
        }


WHATSAPP_WEB = ProviderSpec(
    id="whatsapp_web",
    display_name="WhatsApp Web",
    url="https://web.whatsapp.com/",
    allowed_hosts=(
        "whatsapp.com",
        "whatsapp.net",
        "fbcdn.net",
        "facebook.com",
        "facebook.net",
        "giphy.com",
        "tenor.com",
    ),
    capabilities=ProviderCapabilities(
        native_notifications=True,
        notification_actions=True,
        attachments=True,
        downloads=True,
        page_search=True,
        session_isolation=True,
        connection_state="page_load_only",
    ),
    restrictions=(
        "No official API for chat lists, message bodies, unread counts or the compose box.",
        "Notification quick reply, global chat search, chat folders, pins and unread filters "
        "are NOT available; implementing them would require DOM injection or an unofficial API.",
        "Application-level connection status reflects page load state only, not WhatsApp's "
        "authenticated/connected state.",
        "Per-account proxy settings require one process per account: QtWebEngine proxy flags "
        "are process-wide.",
        "Message content must never be scraped for AI features without explicit user consent.",
    ),
    auth_note="QR-code pairing inside the web view; session state is stored only in the "
              "isolated Chromium profile.",
)

_REGISTRY: dict[str, ProviderSpec] = {WHATSAPP_WEB.id: WHATSAPP_WEB}


def register_provider(spec: ProviderSpec) -> None:
    if spec.id in _REGISTRY:
        raise ValueError(f"Provider {spec.id!r} is already registered")
    _REGISTRY[spec.id] = spec


def get_provider(provider_id: str) -> ProviderSpec:
    return _REGISTRY.get(provider_id, WHATSAPP_WEB)


def all_providers() -> tuple[ProviderSpec, ...]:
    return tuple(_REGISTRY.values())
