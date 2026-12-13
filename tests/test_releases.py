"""Pure-Python tests for signed release manifests and explicit update checks."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from whatsduo.core.releases import (
    MAX_SIGNED_BYTES,
    ReleaseError,
    fetch_signed_release,
    sign_release_manifest,
    validate_manifest_url,
    validate_release_page_url,
    verify_signed_release,
)
from whatsduo.core.signing import (
    SignatureError,
    canonical_json_bytes,
    public_key_pem,
    sign_bytes,
)
from whatsduo import __version__
from whatsduo.ecosystem.keys import EXAMPLE_SIGNED_RELEASE, TRUSTED_RELEASE_KEYS


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, url: str = "http://127.0.0.1/current.json"):
        super().__init__(data)
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False

    def geturl(self):
        return self.url


class FakeOpener:
    def __init__(self, data: bytes, url: str = "http://127.0.0.1/current.json"):
        self.data = data
        self.url = url
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append((request, timeout))
        return FakeResponse(self.data, self.url)


def _release_fields(**overrides):
    fields = {
        "version": "1.17.0",
        "date": "2026-12-11",
        "notes": "A verified test release.",
        "url": "https://github.com/mchkhawarshahzad/WhatsDuo/releases/tag/v1.17.0",
        "key_id": "test-release",
        "min_supported_version": "1.7.0",
    }
    fields.update(overrides)
    return fields


def test_signed_release_is_verified_before_metadata_is_exposed():
    key = Ed25519PrivateKey.generate()
    trusted = {"test-release": public_key_pem(key)}
    payload = sign_release_manifest(_release_fields(), key)
    result = verify_signed_release(payload, trusted, __version__)
    assert result.update_available is True
    assert result.latest_version == "1.17.0"
    assert result.signature_verified is True
    assert result.release_url.startswith("https://")
    assert "A verified test release." in result.notes
    tampered = json.loads(json.dumps(payload))
    tampered["manifest"]["notes"] = "tampered"
    with pytest.raises(SignatureError):
        verify_signed_release(tampered, trusted, __version__)
    bad_signature = json.loads(json.dumps(payload))
    bad_signature["signature"] = "AAAA"
    with pytest.raises(SignatureError):
        verify_signed_release(bad_signature, trusted, __version__)
    with pytest.raises(SignatureError, match="Untrusted"):
        verify_signed_release(payload, {"other": public_key_pem(key)}, __version__)
    extra_fields = dict(_release_fields())
    extra_fields["unexpected"] = "ignored"
    extra_payload = {
        "format": "whatsduo-release-v1",
        "manifest": extra_fields,
        "signature": sign_bytes(key, canonical_json_bytes(extra_fields)),
    }
    with pytest.raises(SignatureError, match="unsupported fields"):
        verify_signed_release(extra_payload, trusted, __version__)


def test_bundled_example_release_verifies_and_no_update_when_current():
    result = verify_signed_release(
        EXAMPLE_SIGNED_RELEASE, TRUSTED_RELEASE_KEYS, __version__
    )
    assert result.latest_version == __version__
    assert result.update_available is False
    assert result.key_id == "whatsduo-example-release"


def test_manifest_and_release_page_urls_are_strict():
    assert validate_manifest_url("https://example.org/current.json").startswith("https://")
    assert validate_manifest_url("http://127.0.0.1:8765/current.json").startswith("http://")
    for bad in (
        "http://example.org/current.json",
        "https://user:pass@example.org/current.json",
        "https://example.org/current.json#frag",
        "file:///etc/passwd",
        "https://example.org:99999/current.json",
        "not a url",
    ):
        with pytest.raises(ValueError):
            validate_manifest_url(bad)
    with pytest.raises(ValueError):
        validate_release_page_url("http://example.org/release")
    with pytest.raises(ValueError):
        sign_release_manifest(_release_fields(url="http://example.org/release"), Ed25519PrivateKey.generate())


def test_fetch_is_bounded_and_uses_one_get_request():
    key = Ed25519PrivateKey.generate()
    payload = sign_release_manifest(_release_fields(), key)
    raw = json.dumps(payload).encode("utf-8")
    opener = FakeOpener(raw)
    result = fetch_signed_release("http://127.0.0.1:8765/current.json", opener=opener)
    assert result == payload
    assert len(opener.requests) == 1
    request, timeout = opener.requests[0]
    assert request.get_method() == "GET"
    assert request.get_header("Accept") == "application/json"
    assert timeout == 10
    big = FakeOpener(b"x" * (MAX_SIGNED_BYTES + 1))
    with pytest.raises(ReleaseError, match="too large"):
        fetch_signed_release("http://127.0.0.1/current.json", opener=big)
    malformed = FakeOpener(b"not json")
    with pytest.raises(ReleaseError, match="not valid JSON"):
        fetch_signed_release("http://127.0.0.1/current.json", opener=malformed)


def test_http_error_and_unsafe_redirect_are_sanitised():
    class BadOpener:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 503, "Unavailable", {}, io.BytesIO(b'{"token":"secret"}')
            )

    with pytest.raises(ReleaseError, match="503") as info:
        fetch_signed_release("https://example.org/current.json", opener=BadOpener())
    assert "secret" not in str(info.value)
    key = Ed25519PrivateKey.generate()
    payload = sign_release_manifest(_release_fields(), key)
    redirect = FakeOpener(
        json.dumps(payload).encode("utf-8"), "http://evil.example/current.json"
    )
    with pytest.raises(ReleaseError, match="left HTTPS"):
        fetch_signed_release("https://example.org/current.json", opener=redirect)


def test_https_redirects_must_keep_scheme_and_origin():
    key = Ed25519PrivateKey.generate()
    payload = sign_release_manifest(_release_fields(), key)
    raw = json.dumps(payload).encode("utf-8")
    for final_url, message in (
        ("https://evil.example/current.json", "changed origin"),
        ("https://example.org:8443/current.json", "changed origin"),
        ("http://127.0.0.1/current.json", "left HTTPS"),
        ("file:///etc/passwd", "left HTTPS"),
    ):
        opener = FakeOpener(raw, final_url)
        with pytest.raises(ReleaseError, match=message):
            fetch_signed_release("https://example.org/current.json", opener=opener)
    same_origin = FakeOpener(raw, "https://example.org/redirected.json")
    assert fetch_signed_release(
        "https://example.org/current.json", opener=same_origin
    ) == payload
