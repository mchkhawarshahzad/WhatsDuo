"""Signed release manifests and explicit, read-only update checks.

The application never downloads or installs an update automatically. A user
must press **Check now**; the manifest is fetched once, bounded, and verified
with a trusted Ed25519 public key before any version, note or link is shown.
No telemetry, device identifier, account id or credential is sent.
"""

from __future__ import annotations

import http.client
import io
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .signing import (
    MAX_SIGNED_BYTES,
    SignatureError,
    canonical_json_bytes,
    sign_bytes,
    verify_signature,
    version_tuple,
)
from .signed_packages import SAFE_KEY_ID

TIMEOUT_SECONDS = 10
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class ReleaseError(RuntimeError):
    """Sanitised release-fetch/validation error."""


@dataclass(frozen=True)
class ReleaseManifest:
    version: str
    date: str
    notes: str
    url: str
    key_id: str
    min_supported_version: str | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "ReleaseManifest":
        if not isinstance(data, dict):
            raise ValueError("Release manifest must be an object")
        def clean(key: str, limit: int) -> str:
            value = data.get(key)
            if value is None:
                return ""
            if not isinstance(value, str):
                raise ValueError(f"Invalid release field: {key}")
            return value.replace("\x00", "")[:limit].strip()
        version = clean("version", 32)
        version_tuple(version)
        key_id = clean("key_id", 64)
        if not SAFE_KEY_ID.fullmatch(key_id):
            raise ValueError("Invalid release key id")
        minimum = clean("min_supported_version", 32) or None
        if minimum:
            version_tuple(minimum)
        url = clean("url", 2048)
        validate_release_page_url(url)
        notes = clean("notes", 2000)
        if not notes:
            raise ValueError("Release notes must not be empty")
        return cls(
            version=version,
            date=clean("date", 32),
            notes=notes,
            url=url,
            key_id=key_id,
            min_supported_version=minimum,
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "version": self.version,
            "date": self.date,
            "notes": self.notes,
            "url": self.url,
            "key_id": self.key_id,
        }
        if self.min_supported_version:
            result["min_supported_version"] = self.min_supported_version
        return result


@dataclass(frozen=True)
class UpdateCheck:
    current_version: str
    latest_version: str
    update_available: bool
    notes: str
    release_url: str
    key_id: str
    signature_verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "current_version": self.current_version,
            "latest_version": self.latest_version,
            "update_available": self.update_available,
            "notes": self.notes,
            "release_url": self.release_url,
            "key_id": self.key_id,
            "signature_verified": self.signature_verified,
        }


def _check_port(parsed: urllib.parse.SplitResult) -> None:
    try:
        parsed.port
    except ValueError as exc:
        raise ValueError("Release URL has an invalid port") from exc


def validate_manifest_url(url: str) -> str:
    """Allow HTTPS manifest URLs; loopback HTTP is allowed for local tests."""
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise ValueError("A release manifest URL is required")
    clean = url.strip()
    parsed = urllib.parse.urlsplit(clean)
    if parsed.username or parsed.password or parsed.fragment:
        raise ValueError("Release URL must not contain credentials or a fragment")
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ValueError("Release URL must include a host")
    _check_port(parsed)
    if parsed.scheme == "https":
        return clean
    if parsed.scheme == "http" and hostname in LOOPBACK_HOSTS:
        return clean
    raise ValueError("Release manifest URL must use HTTPS (or loopback HTTP for tests)")


def validate_release_page_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("Signed release links must be bare HTTPS URLs")
    if not parsed.hostname:
        raise ValueError("Signed release link must include a host")
    _check_port(parsed)
    return url


def _origin(parsed: urllib.parse.SplitResult) -> tuple[str, int]:
    try:
        port = parsed.port
    except ValueError as exc:
        raise ReleaseError("Release redirect used an invalid URL") from exc
    if port is None:
        port = 443 if parsed.scheme == "https" else 80 if parsed.scheme == "http" else 0
    return (parsed.hostname or "").lower(), port


def sign_release_manifest(
    fields: Mapping[str, Any],
    private_key: Ed25519PrivateKey,
) -> dict[str, Any]:
    """Create a signed release payload; used by release tooling and tests."""
    manifest = ReleaseManifest.from_dict(fields)
    manifest_bytes = canonical_json_bytes(manifest.to_dict())
    return {
        "format": "whatsduo-release-v1",
        "manifest": manifest.to_dict(),
        "signature": sign_bytes(private_key, manifest_bytes),
    }


def verify_signed_release(
    payload: Any,
    trusted_keys: Mapping[str, str],
    current_version: str,
) -> UpdateCheck:
    """Verify a signed payload before exposing any release metadata."""
    if not isinstance(payload, dict) or payload.get("format") != "whatsduo-release-v1":
        raise SignatureError("Unsupported release manifest format")
    manifest_data = payload.get("manifest")
    signature = payload.get("signature")
    if not isinstance(manifest_data, dict) or not isinstance(signature, str):
        raise SignatureError("Release manifest is missing its signature")
    key_id = manifest_data.get("key_id")
    public_key = trusted_keys.get(key_id) if isinstance(key_id, str) else None
    if not public_key:
        raise SignatureError("Untrusted release signing key")
    if not verify_signature(public_key, canonical_json_bytes(manifest_data), signature):
        raise SignatureError("Release signature is invalid")
    try:
        manifest = ReleaseManifest.from_dict(manifest_data)
    except ValueError as exc:
        raise SignatureError(f"Invalid signed release manifest: {exc}") from exc
    if manifest_data != manifest.to_dict():
        raise SignatureError("Signed release manifest contains unsupported fields")
    current_value = version_tuple(current_version)
    latest_value = version_tuple(manifest.version)
    return UpdateCheck(
        current_version=current_version,
        latest_version=manifest.version,
        update_available=latest_value > current_value,
        notes=manifest.notes,
        release_url=manifest.url,
        key_id=manifest.key_id,
    )


def fetch_signed_release(url: str, *, opener: Any = None) -> dict[str, Any]:
    """Fetch one bounded JSON release manifest; no automatic callers."""
    clean_url = validate_manifest_url(url)
    request = urllib.request.Request(
        clean_url, headers={"Accept": "application/json"}, method="GET"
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
            final_url = str(getattr(response, "geturl", lambda: clean_url)())
            parsed_final = urllib.parse.urlsplit(final_url)
            original = urllib.parse.urlsplit(clean_url)
            if parsed_final.username or parsed_final.password or parsed_final.fragment:
                raise ReleaseError("Release redirect used a credential or fragment")
            if original.scheme == "https" and parsed_final.scheme != "https":
                raise ReleaseError("Release redirect left HTTPS")
            if parsed_final.scheme != original.scheme:
                raise ReleaseError("Release redirect changed protocol")
            if parsed_final.scheme == "https":
                if _origin(parsed_final) != _origin(original):
                    raise ReleaseError("Release redirect changed origin")
            elif parsed_final.scheme == "http":
                if (parsed_final.hostname or "").lower() not in LOOPBACK_HOSTS:
                    raise ReleaseError("Release redirect left HTTPS")
            else:
                raise ReleaseError("Release redirect used an unsupported scheme")
            raw = response.read(MAX_SIGNED_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ReleaseError(f"Release server returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        raise ReleaseError("Release manifest request failed") from exc
    if len(raw) > MAX_SIGNED_BYTES:
        raise ReleaseError("Release manifest is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseError("Release manifest is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ReleaseError("Release manifest must be an object")
    return payload
