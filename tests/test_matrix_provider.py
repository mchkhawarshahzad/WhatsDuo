"""Tests for the bounded official-API Matrix prototype (no live network)."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from whatsduo.core.capabilities import MATRIX
from whatsduo.providers.matrix import (
    MAX_RESPONSE_BYTES,
    MatrixAPIError,
    MatrixConnection,
    MatrixIdentity,
    normalise_homeserver,
    verify_connection,
)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False


class FakeOpener:
    def __init__(self, payloads: list[dict]):
        self.payloads = [json.dumps(p).encode("utf-8") for p in payloads]
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append((request, timeout))
        return FakeResponse(self.payloads.pop(0))


def test_homeserver_accepts_only_bare_https_origins():
    assert normalise_homeserver("matrix.example.org") == "https://matrix.example.org"
    assert normalise_homeserver("https://matrix.example.org/") == "https://matrix.example.org"
    assert normalise_homeserver("https://matrix.example.org:8448") == "https://matrix.example.org:8448"
    for bad in (
        "http://matrix.example.org",
        "https://user:pass@matrix.example.org",
        "https://matrix.example.org/_matrix/client",
        "https://matrix.example.org/?x=1",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            normalise_homeserver(bad)


def test_verification_uses_only_official_identity_and_joined_room_endpoints():
    opener = FakeOpener([
        {"user_id": "@alice:example.org", "device_id": "DEV"},
        {"joined_rooms": ["!room:example.org", "!other:example.org", "", 7]},
    ])
    connection = verify_connection("matrix.example.org", "s3cret-token", opener=opener)
    assert isinstance(connection, MatrixConnection)
    assert connection.identity.homeserver == "https://matrix.example.org"
    assert connection.identity.user_id == "@alice:example.org"
    assert connection.joined_room_ids == ("!room:example.org", "!other:example.org")
    assert connection.capabilities["official_api"] is True
    assert connection.capabilities["message_content_access"] is False
    urls = [request.full_url for request, _timeout in opener.requests]
    assert urls == [
        "https://matrix.example.org/_matrix/client/v3/account/whoami",
        "https://matrix.example.org/_matrix/client/v3/joined_rooms",
    ]
    assert all("/sync" not in url and "/messages" not in url for url in urls)
    assert all(
        request.get_header("Authorization") == "Bearer s3cret-token"
        for request, _timeout in opener.requests
    )
    assert all(request.get_method() == "GET" for request, _timeout in opener.requests)
    assert all(timeout == 10 for _request, timeout in opener.requests)


def test_response_cap_and_malformed_payload_are_sanitised():
    opener = FakeOpener([{"user_id": "@a:b"}])
    opener.payloads[0] = b"x" * (MAX_RESPONSE_BYTES + 1)
    with pytest.raises(MatrixAPIError, match="too large"):
        verify_connection("matrix.example.org", "token", opener=opener)

    opener = FakeOpener([{"user_id": "@a:b"}])
    opener.payloads[0] = b"not json"
    with pytest.raises(MatrixAPIError, match="invalid JSON"):
        verify_connection("matrix.example.org", "token", opener=opener)

    class BadOpener:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"token"}')
            )

    with pytest.raises(MatrixAPIError) as info:
        verify_connection("matrix.example.org", "s3cret-token", opener=BadOpener())
    assert "s3cret-token" not in str(info.value)
    assert "401" in str(info.value)


def test_token_validation_rejects_whitespace_and_nul():
    with pytest.raises(ValueError):
        verify_connection("matrix.example.org", "token with spaces", opener=FakeOpener([{}]))
    with pytest.raises(ValueError):
        verify_connection("matrix.example.org", "token\x00", opener=FakeOpener([{}]))


def test_connection_to_dict_is_bounded_and_has_no_token_field():
    connection = MatrixConnection(
        MatrixIdentity("https://matrix.example.org", "@a:b"),
        tuple(f"!r{i}:example.org" for i in range(600)),
        MATRIX.capabilities.__dict__.copy(),
    )
    data = connection.to_dict()
    assert data["joined_room_count"] == 600
    assert len(data["joined_room_ids"]) == 20
    assert "token" not in data
    assert "s3cret" not in json.dumps(data)
