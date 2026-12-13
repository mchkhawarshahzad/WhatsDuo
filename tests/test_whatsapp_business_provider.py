"""Qt-free tests for the bounded official WhatsApp Business Cloud API provider.

The provider must verify credentials and list metadata over GET requests only.
No message endpoint exists, the token must never leak into an error or a
serialised result, and the origin is fixed rather than user-supplied.
"""

from __future__ import annotations

import io
import json
import pathlib
import urllib.error
from typing import Any

import pytest

from whatsduo.core.capabilities import (
    MATRIX,
    WHATSAPP_BUSINESS,
    WHATSAPP_WEB,
    all_providers,
    get_provider,
    web_providers,
)
from whatsduo.core.models import AppSettings
from whatsduo.providers.whatsapp_business import (
    GRAPH_API_VERSION,
    GRAPH_ORIGIN,
    MAX_PHONE_NUMBERS,
    MAX_RESPONSE_BYTES,
    MAX_TEMPLATES,
    TIMEOUT_SECONDS,
    BusinessAPIError,
    BusinessConnection,
    MessageTemplate,
    PhoneNumber,
    validate_resource_id,
    validate_token,
    verify_business_connection,
)

PHONE_ID = "106543219876543"
WABA_ID = "987654321098765"
TOKEN = "EAAG-permanent-access-token-secret"


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, url: str):
        super().__init__(data)
        self._url = url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False

    def geturl(self) -> str:
        return self._url


class FakeRouter:
    """Routes by path on the fixed Graph API origin."""

    def __init__(self, routes: dict[str, Any], *, final_url: str | None = None):
        self.routes = routes
        self.final_url = final_url
        self.requests: list[tuple[str, str]] = []

    def open(self, request, timeout=None):
        url = request.full_url
        self.requests.append((request.get_method(), url))
        path = url[len(GRAPH_ORIGIN):]
        if path not in self.routes:
            raise urllib.error.HTTPError(
                url, 404, "Not Found", {},
                io.BytesIO(json.dumps({
                    "error": {"message": f"Unsupported get request {TOKEN}",
                              "type": "GraphMethodException", "code": 100}
                }).encode("utf-8")),
            )
        body = self.routes[path]
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        return FakeResponse(data, self.final_url or url)


def identity(**overrides) -> dict:
    payload = {
        "id": PHONE_ID,
        "display_phone_number": "+1 555-000-1111",
        "verified_name": "Acme Support",
        "status": "CONNECTED",
        "quality_rating": "GREEN",
        "platform_type": "CLOUD_API",
        "is_official_business_account": True,
    }
    payload.update(overrides)
    return payload


def default_routes() -> dict:
    return {
        f"/{GRAPH_API_VERSION}/{PHONE_ID}": identity(),
        f"/{GRAPH_API_VERSION}/{WABA_ID}/phone_numbers": {"data": [
            {"id": PHONE_ID, "display_phone_number": "+1 555-000-1111",
             "verified_name": "Acme Support", "status": "CONNECTED",
             "quality_rating": "GREEN"},
            {"id": "222333444555666", "display_phone_number": "+1 555-000-2222",
             "verified_name": "Acme Sales", "status": "RESTRICTED",
             "quality_rating": "YELLOW"},
            "garbage-entry", 7, None,
        ]},
        f"/{GRAPH_API_VERSION}/{WABA_ID}/message_templates": {"data": [
            {"name": "order_update", "language": "en_US",
             "status": "APPROVED", "category": "UTILITY"},
            {"name": "welcome", "language": "en_US",
             "status": "REJECTED", "category": "MARKETING"},
            {"name": ""},
        ]},
    }


# -- input validation -------------------------------------------------------


def test_resource_ids_reject_injection_and_are_bounded():
    assert validate_resource_id(f"  {PHONE_ID}  ", "Phone number ID") == PHONE_ID
    assert validate_resource_id("abc_DEF-123", "ID") == "abc_DEF-123"
    # Surrounding whitespace (including a pasted trailing newline) is stripped
    # before validation, so only the cleaned value can reach the URL.
    assert validate_resource_id(f"{PHONE_ID}\n", "Phone number ID") == PHONE_ID
    for bad in (
        "", "   ", "../evil", "12/456", "123?x=1", "123#frag", "a b",
        "x" * 65, "id\x00", "in\x00ternal", "../../etc/passwd", "%2e%2e/x",
        "id?to=x", "id#x", "id/../..", "a\tb",
    ):
        try:
            validate_resource_id(bad, "Phone number ID")
        except ValueError:
            continue
        raise AssertionError(f"resource id {bad!r} should have been rejected")
    with pytest.raises(ValueError):
        validate_resource_id(12345, "Phone number ID")
    with pytest.raises(ValueError):
        validate_resource_id(None, "Phone number ID")


def test_token_validation_never_echoes_the_token():
    assert validate_token(f"  {TOKEN}  ") == TOKEN
    for bad in ("", "   ", "has space", "tab\there", "nul\x00byte", "x" * 5000):
        with pytest.raises(ValueError) as info:
            validate_token(bad)
        assert TOKEN not in str(info.value)
        assert "x" * 5000 not in str(info.value)
    with pytest.raises(ValueError):
        validate_token(None)


# -- transport restrictions -------------------------------------------------


def test_origin_is_fixed_and_not_user_suppliable():
    assert GRAPH_ORIGIN == "https://graph.facebook.com"
    assert GRAPH_API_VERSION.startswith("v")
    assert TIMEOUT_SECONDS == 10
    assert MAX_RESPONSE_BYTES == 1_048_576
    # Unlike Matrix there is no host parameter anywhere in the public API.
    import inspect

    signature = inspect.signature(verify_business_connection)
    assert "homeserver" not in signature.parameters
    assert "origin" not in signature.parameters
    assert "host" not in signature.parameters


def test_provider_source_is_get_only_and_has_no_message_endpoint():
    source = pathlib.Path(
        "whatsduo/providers/whatsapp_business.py"
    ).read_text(encoding="utf-8")
    # No POST anywhere: structurally nothing can be sent.
    assert '"POST"' not in source
    assert "'POST'" not in source
    assert "method=\"POST\"" not in source
    # The send endpoint is refused by the URL builder even if reached.
    from whatsduo.providers.whatsapp_business import _url

    assert _url(f"/{PHONE_ID}").startswith(GRAPH_ORIGIN)
    for forbidden in (
        f"/{PHONE_ID}/messages",
        f"/{PHONE_ID}/messages/",
        "/messages",
    ):
        with pytest.raises(BusinessAPIError, match="not supported"):
            _url(forbidden)
    for unsafe in ("//evil.example/x", "../evil", "/a\x00b", "/a\nb", "/a\rb"):
        with pytest.raises(BusinessAPIError):
            _url(unsafe)


def test_capability_matrix_declares_no_message_content():
    caps = WHATSAPP_BUSINESS.capabilities
    assert caps.official_api is True
    assert caps.phone_number_list is True
    assert caps.message_templates is True
    assert caps.connection_state == "native"
    assert caps.web_wrapper is False
    assert caps.message_content_access is False
    for restricted in (
        "quick_reply", "global_search", "chat_folders", "pinned_chats",
        "unread_filter", "compose_injection", "reminders",
        "voice_transcription", "ai_message_summaries", "per_account_proxy",
        "native_notifications", "notification_actions", "attachments",
        "downloads", "page_search", "session_isolation",
    ):
        assert getattr(caps, restricted) is False, restricted
    assert WHATSAPP_BUSINESS.url == ""
    assert WHATSAPP_BUSINESS.allowed_hosts == ("graph.facebook.com",)
    assert WHATSAPP_BUSINESS.restrictions
    joined = " ".join(WHATSAPP_BUSINESS.restrictions).lower()
    assert "no post" in joined or "get requests" in joined
    assert "no message" in joined or "sends and receives no messages" in joined
    # Registered, discoverable, and never treated as a web wrapper.
    assert get_provider("whatsapp_business") is WHATSAPP_BUSINESS
    assert WHATSAPP_BUSINESS in all_providers()
    assert web_providers() == (WHATSAPP_WEB,)
    assert WHATSAPP_BUSINESS not in web_providers()
    assert WHATSAPP_BUSINESS in all_providers() and MATRIX in all_providers()


# -- verification -----------------------------------------------------------


def test_verification_returns_bounded_metadata_over_get_only():
    router = FakeRouter(default_routes())
    connection = verify_business_connection(PHONE_ID, TOKEN, WABA_ID, opener=router)

    assert isinstance(connection, BusinessConnection)
    number = connection.phone_number
    assert number.verified_name == "Acme Support"
    assert number.status == "CONNECTED"
    assert number.quality_rating == "GREEN"
    assert number.is_official_business_account is True
    assert number.display_phone_number == "+1 555-000-1111"

    assert len(connection.phone_numbers) == 2  # garbage entries dropped
    assert [p.status for p in connection.phone_numbers] == ["CONNECTED", "RESTRICTED"]
    assert len(connection.templates) == 2
    assert connection.templates[0].name == "order_update"
    assert connection.templates[0].category == "UTILITY"
    assert connection.listed_phone_numbers is True
    assert connection.listed_templates is True
    assert connection.capabilities["official_api"] is True
    assert connection.capabilities["message_content_access"] is False

    # Exactly three GET requests, all on the fixed origin, never a POST.
    assert len(router.requests) == 3
    for method, url in router.requests:
        assert method == "GET"
        assert url.startswith(f"{GRAPH_ORIGIN}/{GRAPH_API_VERSION}/")
    assert router.requests[0][1].endswith(f"/{PHONE_ID}")
    assert router.requests[1][1].endswith(f"/{WABA_ID}/phone_numbers")
    assert router.requests[2][1].endswith(f"/{WABA_ID}/message_templates")


def test_without_a_waba_id_only_the_identity_is_fetched():
    router = FakeRouter(default_routes())
    connection = verify_business_connection(PHONE_ID, TOKEN, opener=router)
    assert len(router.requests) == 1
    assert connection.listed_phone_numbers is False
    assert connection.listed_templates is False
    assert connection.phone_numbers == ()
    assert connection.templates == ()
    assert connection.phone_number.verified_name == "Acme Support"


def test_listings_are_best_effort_and_never_discard_a_good_verification():
    routes = default_routes()
    del routes[f"/{GRAPH_API_VERSION}/{WABA_ID}/message_templates"]
    router = FakeRouter(routes)
    connection = verify_business_connection(PHONE_ID, TOKEN, WABA_ID, opener=router)
    assert connection.phone_number.verified_name == "Acme Support"
    assert connection.listed_phone_numbers is True
    assert connection.listed_templates is False
    assert connection.templates == ()
    assert len(connection.phone_numbers) == 2


def test_listings_are_bounded():
    routes = default_routes()
    routes[f"/{GRAPH_API_VERSION}/{WABA_ID}/phone_numbers"] = {
        "data": [{"id": str(i), "display_phone_number": f"+1 {i}",
                  "verified_name": f"n{i}", "status": "CONNECTED",
                  "quality_rating": "GREEN"} for i in range(500)]
    }
    routes[f"/{GRAPH_API_VERSION}/{WABA_ID}/message_templates"] = {
        "data": [{"name": f"t{i}", "language": "en_US",
                  "status": "APPROVED", "category": "UTILITY"}
                 for i in range(500)]
    }
    connection = verify_business_connection(
        PHONE_ID, TOKEN, WABA_ID, opener=FakeRouter(routes)
    )
    assert len(connection.phone_numbers) == MAX_PHONE_NUMBERS
    assert len(connection.templates) == MAX_TEMPLATES


def test_result_serialisation_never_contains_the_token():
    connection = verify_business_connection(
        PHONE_ID, TOKEN, WABA_ID, opener=FakeRouter(default_routes())
    )
    text = json.dumps(connection.to_dict())
    assert TOKEN not in text
    assert "EAAG" not in text
    body = connection.to_dict()
    assert body["origin"] == GRAPH_ORIGIN
    assert body["phone_number_id"] == PHONE_ID
    assert "message_content_access" in body["capabilities"]
    assert body["capabilities"]["message_content_access"] is False


# -- failures ---------------------------------------------------------------


def test_http_errors_are_sanitised_and_never_echo_the_token_or_body():
    class Unauthorised:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 401, "Unauthorized", {},
                io.BytesIO(json.dumps({
                    "error": {"message": f"Invalid OAuth access token {TOKEN}",
                              "type": "OAuthException", "code": 190}
                }).encode("utf-8")),
            )

    with pytest.raises(BusinessAPIError) as info:
        verify_business_connection(PHONE_ID, TOKEN, opener=Unauthorised())
    message = str(info.value)
    assert TOKEN not in message
    assert "EAAG" not in message
    assert "Invalid OAuth" not in message  # free-text message discarded
    assert "401" in message
    assert "190" in message
    assert "OAuthException" in message


def test_network_failure_and_oversized_or_malformed_responses():
    class Broken:
        def open(self, request, timeout=None):
            raise urllib.error.URLError("connection refused")

    with pytest.raises(BusinessAPIError, match="Could not reach"):
        verify_business_connection(PHONE_ID, TOKEN, opener=Broken())

    too_large = FakeRouter({f"/{GRAPH_API_VERSION}/{PHONE_ID}": b"x" * (MAX_RESPONSE_BYTES + 1)})
    with pytest.raises(BusinessAPIError, match="too large"):
        verify_business_connection(PHONE_ID, TOKEN, opener=too_large)

    bad_json = FakeRouter({f"/{GRAPH_API_VERSION}/{PHONE_ID}": b"not json"})
    with pytest.raises(BusinessAPIError, match="invalid JSON"):
        verify_business_connection(PHONE_ID, TOKEN, opener=bad_json)

    not_object = FakeRouter({f"/{GRAPH_API_VERSION}/{PHONE_ID}": b'[1, 2, 3]'})
    with pytest.raises(BusinessAPIError, match="unexpected response"):
        verify_business_connection(PHONE_ID, TOKEN, opener=not_object)

    missing_field = FakeRouter({f"/{GRAPH_API_VERSION}/{PHONE_ID}": {"id": PHONE_ID}})
    with pytest.raises(BusinessAPIError, match="did not return a phone number"):
        verify_business_connection(PHONE_ID, TOKEN, opener=missing_field)


def test_redirect_away_from_graph_facebook_com_is_refused():
    router = FakeRouter(
        default_routes(), final_url="https://evil.example/steal"
    )
    with pytest.raises(BusinessAPIError, match="left graph.facebook.com"):
        verify_business_connection(PHONE_ID, TOKEN, opener=router)
    for method, _url in router.requests:
        assert method == "GET"


def test_injection_through_a_resource_id_is_impossible():
    # The id is validated before it can ever reach the URL builder.
    with pytest.raises(ValueError):
        verify_business_connection("../admin", TOKEN, opener=FakeRouter({}))
    with pytest.raises(ValueError):
        verify_business_connection(PHONE_ID, TOKEN, "x/y", opener=FakeRouter({}))


# -- settings ---------------------------------------------------------------


def test_settings_store_only_non_secret_identifiers():
    settings = AppSettings()
    settings.business_phone_number_id = PHONE_ID
    settings.business_waba_id = WABA_ID
    restored = AppSettings.from_dict(settings.to_dict())
    assert restored.business_phone_number_id == PHONE_ID
    assert restored.business_waba_id == WABA_ID
    # The config serialisation has no field that could hold a token.
    body = settings.to_dict()
    assert "business_token" not in body
    assert "access_token" not in body
    assert all(TOKEN not in str(value) for value in body.values())
    # Defaults keep existing v2 configs loading unchanged.
    fresh = AppSettings.from_dict({})
    assert fresh.business_phone_number_id == ""
    assert fresh.business_waba_id == ""
