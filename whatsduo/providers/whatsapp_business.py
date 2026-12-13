"""Bounded official-API WhatsApp Business Cloud API provider (Phase 2).

Only three read-only Graph API endpoints are used:

* ``GET /{phone-number-id}`` — verify the permanent token and return the phone
  number's verified name, account status and quality rating;
* ``GET /{waba-id}/phone_numbers`` — list the phone numbers on the account;
* ``GET /{waba-id}/message_templates`` — list message-template *metadata*
  (name, language, status, category).

**No message is ever sent or received.** This module performs ``GET``
requests only: there is no ``POST``, no webhook, no compose path and no
``/{phone-number-id}/messages`` call anywhere in it. Message bodies, chat
content, contact lists and conversation history are never read. Template
*content* (the body components) is not requested either — only the approved
template's name, language, status and category.

The access token is sent exclusively as a ``Bearer`` header to the fixed
``https://graph.facebook.com`` origin. Unlike the Matrix prototype the origin
is not user-supplied, so a token can never be redirected to another host. The
token is never written to the config file, never logged and never embedded in
an error message.

This module is Qt-free and performs no request until called. It is a
verification and inventory prototype, not a messaging client: WhatsDuo still
renders WhatsApp Web through QtWebEngine for real conversations, and this
provider declares no message-content capability.
"""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from ..core.capabilities import WHATSAPP_BUSINESS

GRAPH_ORIGIN = "https://graph.facebook.com"
GRAPH_API_VERSION = "v21.0"

MAX_RESPONSE_BYTES = 1_048_576  # 1 MiB, per docs/ASSESSMENT.md §8
TIMEOUT_SECONDS = 10
MAX_PHONE_NUMBERS = 100
MAX_TEMPLATES = 200

# Resource ids are injected into the URL path, so they are restricted to a
# bounded alphanumeric/underscore/hyphen alphabet. This structurally forbids
# "/", "?", "#", ".." and whitespace, i.e. path traversal and query injection.
_RESOURCE_ID_RE = re.compile(r"\A[A-Za-z0-9_-]{1,64}\Z")
_TOKEN_RE = re.compile(r"\A[^\s\x00]{1,4096}\Z")

# Statuses/qualities are free-form strings from the API; bound and sanitise
# them before they ever reach the UI.
_STATUS_LIMIT = 40


class BusinessAPIError(RuntimeError):
    """Sanitised API error.

    Never contains the access token, the raw response body or the API's free
    text error message (which can echo identifiers).
    """


# -- input validation -------------------------------------------------------


def validate_resource_id(value: Any, label: str) -> str:
    """Validate a phone-number-id or WhatsApp Business Account id."""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    clean = value.strip()
    if not clean:
        raise ValueError(f"{label} is required")
    if not _RESOURCE_ID_RE.match(clean):
        raise ValueError(
            f"{label} must be 1-64 letters, digits, hyphens or underscores"
        )
    return clean


def validate_token(value: Any) -> str:
    """Validate a permanent access token without ever echoing it back."""
    if not isinstance(value, str):
        raise ValueError("Access token must be a string")
    clean = value.strip()
    if not clean:
        raise ValueError("A permanent access token is required")
    if not _TOKEN_RE.match(clean):
        raise ValueError(
            "Access token must not contain spaces or control characters"
        )
    return clean


def _clean_text(value: Any, limit: int = _STATUS_LIMIT) -> str:
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "").strip()[:limit]


def _clean_id(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:64]


# -- data -------------------------------------------------------------------


@dataclass(frozen=True)
class PhoneNumber:
    """One phone number on a WhatsApp Business Account (metadata only)."""

    id: str
    display_phone_number: str
    verified_name: str
    status: str
    quality_rating: str
    platform_type: str = ""
    is_official_business_account: bool = False

    @classmethod
    def from_dict(cls, data: Any) -> "PhoneNumber | None":
        if not isinstance(data, dict):
            return None
        resource_id = _clean_id(data.get("id"))
        display = _clean_text(data.get("display_phone_number"), 32)
        verified_name = _clean_text(data.get("verified_name"), 256)
        # An object with neither a display number nor a verified name is not a
        # phone-number record we can honestly show, so it is dropped.
        if not display and not verified_name:
            return None
        return cls(
            id=resource_id,
            display_phone_number=display,
            verified_name=verified_name,
            status=_clean_text(data.get("status")),
            quality_rating=_clean_text(data.get("quality_rating")),
            platform_type=_clean_text(data.get("platform_type")),
            is_official_business_account=bool(
                data.get("is_official_business_account")
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "display_phone_number": self.display_phone_number,
            "verified_name": self.verified_name,
            "status": self.status,
            "quality_rating": self.quality_rating,
            "platform_type": self.platform_type,
            "is_official_business_account": self.is_official_business_account,
        }


@dataclass(frozen=True)
class MessageTemplate:
    """Approved message-template *metadata*; never the template body."""

    name: str
    language: str
    status: str
    category: str

    @classmethod
    def from_dict(cls, data: Any) -> "MessageTemplate | None":
        if not isinstance(data, dict):
            return None
        name = _clean_text(data.get("name"), 128)
        if not name:
            return None
        return cls(
            name=name,
            language=_clean_text(data.get("language"), 32),
            status=_clean_text(data.get("status")),
            category=_clean_text(data.get("category")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "language": self.language,
            "status": self.status,
            "category": self.category,
        }


@dataclass(frozen=True)
class BusinessConnection:
    """The verified, bounded result of one explicit verification."""

    phone_number_id: str
    phone_number: PhoneNumber
    phone_numbers: tuple[PhoneNumber, ...] = ()
    templates: tuple[MessageTemplate, ...] = ()
    capabilities: dict[str, Any] = field(default_factory=dict)
    listed_phone_numbers: bool = False
    listed_templates: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "origin": GRAPH_ORIGIN,
            "api_version": GRAPH_API_VERSION,
            "phone_number_id": self.phone_number_id,
            "phone_number": self.phone_number.to_dict(),
            "phone_numbers": [p.to_dict() for p in self.phone_numbers],
            "phone_number_count": len(self.phone_numbers),
            "listed_phone_numbers": self.listed_phone_numbers,
            "templates": [t.to_dict() for t in self.templates],
            "template_count": len(self.templates),
            "listed_templates": self.listed_templates,
            "capabilities": dict(self.capabilities),
        }


# -- transport --------------------------------------------------------------


def _url(path: str) -> str:
    """Build a URL on the fixed Graph API origin only."""
    if not path.startswith("/"):
        raise BusinessAPIError("Refusing an absolute or opaque API path")
    if ".." in path or "\x00" in path or "\n" in path or "\r" in path:
        raise BusinessAPIError("Refusing an unsafe API path")
    # "//" would allow a scheme-relative authority to be spliced in if the
    # origin were ever composed differently; refuse it outright.
    if "//" in path or "\\" in path or "@" in path:
        raise BusinessAPIError("Refusing an unsafe API path")
    # Structural guard: the send endpoint is GET-unavailable and out of scope.
    if path.rstrip("/").endswith("/messages"):
        raise BusinessAPIError(
            "Sending messages is not supported by this provider"
        )
    return f"{GRAPH_ORIGIN}/{GRAPH_API_VERSION}{path}"


def _graph_error(exc: urllib.error.HTTPError) -> BusinessAPIError:
    """Reduce a Graph API failure to a status plus bounded code/type.

    The API's free-text ``message`` is deliberately discarded: it can echo
    identifiers and is not needed to explain the failure to the user.
    """
    code: int | None = None
    err_type = ""
    try:
        with exc:
            raw = exc.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) <= MAX_RESPONSE_BYTES:
            payload = json.loads(raw.decode("utf-8"))
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict):
                numeric = error.get("code")
                if isinstance(numeric, int) and not isinstance(numeric, bool):
                    code = numeric
                err_type = _clean_text(error.get("type"), 40)
    except Exception:
        code, err_type = None, ""
    detail = f" (error {code})" if code is not None else ""
    kind = f" [{err_type}]" if err_type else ""
    return BusinessAPIError(
        f"WhatsApp Business API returned HTTP {exc.code}{detail}{kind}"
    )


def _request(path: str, token: str, *, opener: Any = None) -> Any:
    """One bounded GET against the fixed Graph API origin.

    ``method`` is hard-coded to ``GET``; there is no code path in this module
    that can issue a POST, so no message can be sent from here.
    """
    token = validate_token(token)
    url = _url(path)
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "WhatsDuo-business-verify",
        },
        method="GET",
    )
    context = ssl.create_default_context()
    try:
        if opener is not None:
            response = opener.open(request, timeout=TIMEOUT_SECONDS)
        else:
            response = urllib.request.urlopen(
                request, timeout=TIMEOUT_SECONDS, context=context
            )
        with response:
            final_url = str(getattr(response, "geturl", lambda: url)())
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise _graph_error(exc) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise BusinessAPIError(
            "Could not reach the WhatsApp Business API. Check your network "
            "connection and try again."
        ) from exc

    # The token must never leave for a different host, even on redirect.
    parsed_final = urllib.parse.urlsplit(final_url)
    if parsed_final.scheme != "https" or (
        (parsed_final.hostname or "").lower() != "graph.facebook.com"
    ):
        raise BusinessAPIError(
            "The WhatsApp Business API request left graph.facebook.com"
        )

    if len(raw) > MAX_RESPONSE_BYTES:
        raise BusinessAPIError("WhatsApp Business API response is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BusinessAPIError(
            "WhatsApp Business API returned invalid JSON"
        ) from exc
    if not isinstance(payload, dict):
        raise BusinessAPIError(
            "WhatsApp Business API returned an unexpected response"
        )
    if isinstance(payload.get("error"), dict):
        error = payload["error"]
        numeric = error.get("code") if isinstance(error, dict) else None
        if isinstance(numeric, int) and not isinstance(numeric, bool):
            raise BusinessAPIError(
                f"WhatsApp Business API rejected the request (error {numeric})"
            )
        raise BusinessAPIError("WhatsApp Business API rejected the request")
    return payload


def _data_list(payload: Any, key: str = "data") -> list[Any]:
    """Extract a bounded ``{"data": [...]}`` edge, tolerating a bare list."""
    if isinstance(payload, list):
        return payload[:MAX_TEMPLATES]
    if not isinstance(payload, dict):
        return []
    items = payload.get(key)
    if not isinstance(items, list):
        return []
    return items[:MAX_TEMPLATES]


# -- public API -------------------------------------------------------------


def verify_business_connection(
    phone_number_id: str,
    token: str,
    waba_id: str = "",
    *,
    opener: Any = None,
) -> BusinessConnection:
    """Verify a permanent token and return bounded account metadata.

    The first request always runs. The two listing requests run only when a
    WhatsApp Business Account id is supplied; they are best effort, so a
    listing that fails still returns the verified phone-number identity
    rather than discarding a good verification.
    """
    number_id = validate_resource_id(phone_number_id, "Phone number ID")
    access_token = validate_token(token)
    account_id = (
        validate_resource_id(waba_id, "WhatsApp Business Account ID")
        if str(waba_id or "").strip()
        else ""
    )

    identity_payload = _request(f"/{number_id}", access_token, opener=opener)
    number = PhoneNumber.from_dict(identity_payload)
    if number is None:
        raise BusinessAPIError(
            "WhatsApp Business API did not return a phone number"
        )

    numbers: tuple[PhoneNumber, ...] = ()
    templates: tuple[MessageTemplate, ...] = ()
    listed_numbers = False
    listed_templates = False

    if account_id:
        try:
            listing = _request(
                f"/{account_id}/phone_numbers", access_token, opener=opener
            )
        except BusinessAPIError:
            pass
        else:
            parsed = [
                item for item in (
                    PhoneNumber.from_dict(entry) for entry in _data_list(listing)
                )
                if item is not None
            ]
            numbers = tuple(parsed[:MAX_PHONE_NUMBERS])
            listed_numbers = True

        try:
            template_payload = _request(
                f"/{account_id}/message_templates", access_token, opener=opener
            )
        except BusinessAPIError:
            pass
        else:
            parsed_templates = [
                item for item in (
                    MessageTemplate.from_dict(entry)
                    for entry in _data_list(template_payload)
                )
                if item is not None
            ]
            templates = tuple(parsed_templates[:MAX_TEMPLATES])
            listed_templates = True

    return BusinessConnection(
        phone_number_id=number_id,
        phone_number=number,
        phone_numbers=numbers,
        templates=templates,
        capabilities=WHATSAPP_BUSINESS.capabilities.__dict__.copy(),
        listed_phone_numbers=listed_numbers,
        listed_templates=listed_templates,
    )


__all__ = [
    "GRAPH_API_VERSION",
    "GRAPH_ORIGIN",
    "MAX_PHONE_NUMBERS",
    "MAX_RESPONSE_BYTES",
    "MAX_TEMPLATES",
    "TIMEOUT_SECONDS",
    "BusinessAPIError",
    "BusinessConnection",
    "MessageTemplate",
    "PhoneNumber",
    "validate_resource_id",
    "validate_token",
    "verify_business_connection",
]
