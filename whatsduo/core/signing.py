"""Small Ed25519 signing helpers for declarative ecosystem artifacts.

These helpers verify signed plugin/theme packages and release manifests. They
never load a private key from the application data directory and never write a
secret. Private-key helpers exist only for maintainers' signing scripts and
tests. The only runtime dependency is the already-declared ``cryptography``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

MAX_SIGNED_BYTES = 64 * 1024
MAX_SIGNATURE_BYTES = 256
VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,3}$")


class SignatureError(ValueError):
    """Raised when an artifact is unsigned, malformed or not authentic."""


def canonical_json_bytes(value: Any) -> bytes:
    """Stable UTF-8 JSON used as the exact bytes covered by a signature."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def public_key_pem(private_key: Ed25519PrivateKey) -> str:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def sign_bytes(private_key: Ed25519PrivateKey, data: bytes) -> str:
    """Return a base64 Ed25519 signature for exactly ``data``."""
    return base64.b64encode(private_key.sign(data)).decode("ascii")


def verify_signature(public_key_pem_value: str, data: bytes, signature_b64: str) -> bool:
    """Verify a base64 signature; malformed input is never authentic."""
    try:
        key = serialization.load_pem_public_key(public_key_pem_value.encode("ascii"))
        if not isinstance(key, Ed25519PublicKey):
            return False
        signature = base64.b64decode(signature_b64.encode("ascii"), validate=True)
        if not signature or len(signature) > MAX_SIGNATURE_BYTES:
            return False
        key.verify(signature, data)
        return True
    except (InvalidSignature, ValueError, TypeError, UnicodeError):
        return False


def version_tuple(version: str) -> tuple[int, ...]:
    """Parse a bounded dotted numeric version; non-numeric text is rejected."""
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise ValueError(f"Invalid numeric version: {version!r}")
    parts = tuple(int(part) for part in version.split("."))
    if any(part > 99999 for part in parts):
        raise ValueError("Version component is too large")
    return parts + (0,) * (4 - len(parts))


def version_in_range(current: str, minimum: str | None, maximum: str | None) -> bool:
    current_value = version_tuple(current)
    if minimum and current_value < version_tuple(minimum):
        return False
    if maximum and current_value > version_tuple(maximum):
        return False
    return True
