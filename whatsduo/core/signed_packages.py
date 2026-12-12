"""Signed, declarative plugin and theme packages (no executable plugin code).

A package is a small ZIP containing ``manifest.json``, one JSON content file
and ``signature.sig``. The Ed25519 signature covers the canonical manifest,
which in turn binds the SHA-256 of the exact content file. Plugins are data,
not Python modules: the application never uses ``exec``, ``eval``,
``importlib`` or a plugin subprocess, so a package cannot reach a
``QWebEngineProfile``, cookies, session paths, Secret Service or chat content.

This is an application-level capability boundary. A future executable-plugin
SDK must add OS-level confinement (Flatpak/bubblewrap/AppArmor) before it can
be enabled; see ``docs/PHASE5_IMPLEMENTATION.md``.
"""

from __future__ import annotations

import io
import json
import re
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .models import SAFE_ID
from .signing import (
    SignatureError,
    canonical_json_bytes,
    sha256_hex,
    sign_bytes,
    verify_signature,
    version_in_range,
    version_tuple,
)

PLUGIN_API_VERSION = 1
MAX_PACKAGE_BYTES = 1024 * 1024
MAX_MEMBER_BYTES = 256 * 1024
MAX_TOTAL_UNCOMPRESSED = 512 * 1024
MAX_MEMBERS = 12
ALLOWED_MEMBERS = frozenset({
    "manifest.json", "signature.sig", "panel.json", "theme.json", "README.md",
})
SAFE_KEY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")

ALLOWED_PERMISSIONS = frozenset({
    "ui.panel",              # contribute one read-only, plain-text top-navbar panel
    "notifications.count",   # receive a notification count, never title/body
    "theme.tokens",          # contribute a bounded set of colour tokens
})
FORBIDDEN_PERMISSION_TERMS = (
    "chat.read", "message.read", "session.read", "profile.read",
    "credentials.read", "secret.read", "cookie.read", "network.any",
    "filesystem.any", "dom.write", "webview.access",
)
THEME_TOKEN_KEYS = (
    "bg", "surface", "surface_alt", "border", "text", "muted", "accent",
    "accent_text", "danger", "info", "web_bg",
)


class PackageError(ValueError):
    """Base class for malformed or unsafe signed packages."""


class PackageValidationError(PackageError):
    pass


def _clean(value: Any, maximum: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise PackageValidationError("Expected a string")
    return value.replace("\x00", "")[:maximum].strip()


def validate_permissions(values: Any) -> tuple[str, ...]:
    if not isinstance(values, list) or len(values) > len(ALLOWED_PERMISSIONS):
        raise PackageValidationError("Invalid permission list")
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or value not in ALLOWED_PERMISSIONS:
            raise PackageValidationError(f"Unsupported plugin permission: {value!r}")
        lowered = value.lower()
        if any(term in lowered for term in FORBIDDEN_PERMISSION_TERMS):
            raise PackageValidationError(f"Forbidden plugin permission: {value!r}")
        if value not in result:
            result.append(value)
    return tuple(result)


def validate_theme_tokens(content: Any) -> dict[str, str]:
    if not isinstance(content, dict):
        raise PackageValidationError("Theme content must be an object")
    if not content or len(content) > len(THEME_TOKEN_KEYS):
        raise PackageValidationError("Theme token count is out of bounds")
    tokens: dict[str, str] = {}
    for key, value in content.items():
        if key not in THEME_TOKEN_KEYS or not isinstance(value, str):
            raise PackageValidationError(f"Unsupported theme token: {key!r}")
        if not HEX_COLOR.fullmatch(value):
            raise PackageValidationError(f"Invalid colour for {key!r}")
        tokens[key] = value
    return tokens


def validate_panel_content(content: Any) -> dict[str, str]:
    if not isinstance(content, dict) or set(content) != {"title", "text"}:
        raise PackageValidationError("Panel content needs exactly title and text")
    title = _clean(content.get("title"), 80)
    text = _clean(content.get("text"), 2000)
    if not title or not text:
        raise PackageValidationError("Panel title and text must not be empty")
    return {"title": title, "text": text}


def validate_content(kind: str, content: Any) -> dict[str, Any]:
    if kind == "panel":
        return validate_panel_content(content)
    if kind == "theme":
        return validate_theme_tokens(content)
    raise PackageValidationError(f"Unknown package kind: {kind!r}")


@dataclass(frozen=True)
class PluginManifest:
    id: str
    name: str
    version: str
    api_version: int
    kind: str
    entrypoint: str
    permissions: tuple[str, ...]
    key_id: str
    content_sha256: str
    description: str = ""
    author: str = ""
    min_app_version: str | None = None
    max_app_version: str | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "PluginManifest":
        if not isinstance(data, dict):
            raise PackageValidationError("Manifest must be an object")
        try:
            plugin_id = _clean(data.get("id"), 64)
            if not SAFE_ID.fullmatch(plugin_id):
                raise PackageValidationError("Invalid plugin id")
            name = _clean(data.get("name"), 80)
            if not name:
                raise PackageValidationError("Plugin name is required")
            version = _clean(data.get("version"), 32)
            version_tuple(version)
            api_version = int(data.get("api_version"))
            if api_version != PLUGIN_API_VERSION:
                raise PackageValidationError("Unsupported plugin API version")
            kind = _clean(data.get("kind"), 16)
            if kind not in ("panel", "theme"):
                raise PackageValidationError("Unknown package kind")
            expected_entry = "panel.json" if kind == "panel" else "theme.json"
            entrypoint = _clean(data.get("entrypoint"), 64)
            if entrypoint != expected_entry:
                raise PackageValidationError("Entrypoint does not match package kind")
            key_id = _clean(data.get("key_id"), 64)
            if not SAFE_KEY_ID.fullmatch(key_id):
                raise PackageValidationError("Invalid signing key id")
            content_sha256 = _clean(data.get("content_sha256"), 64).lower()
            if not HEX_SHA256.fullmatch(content_sha256):
                raise PackageValidationError("Invalid content hash")
            minimum = _clean(data.get("min_app_version"), 32) or None
            maximum = _clean(data.get("max_app_version"), 32) or None
            if minimum:
                version_tuple(minimum)
            if maximum:
                version_tuple(maximum)
            permissions = validate_permissions(data.get("permissions"))
            required = "ui.panel" if kind == "panel" else "theme.tokens"
            if required not in permissions:
                raise PackageValidationError(f"Missing required permission: {required}")
            return cls(
                id=plugin_id,
                name=name,
                version=version,
                api_version=api_version,
                kind=kind,
                entrypoint=entrypoint,
                permissions=permissions,
                key_id=key_id,
                content_sha256=content_sha256,
                description=_clean(data.get("description"), 300),
                author=_clean(data.get("author"), 80),
                min_app_version=minimum,
                max_app_version=maximum,
            )
        except (TypeError, ValueError) as exc:
            if isinstance(exc, PackageValidationError):
                raise
            raise PackageValidationError(f"Invalid manifest: {exc}") from exc

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "api_version": self.api_version,
            "kind": self.kind,
            "entrypoint": self.entrypoint,
            "permissions": list(self.permissions),
            "key_id": self.key_id,
            "content_sha256": self.content_sha256,
            "description": self.description,
            "author": self.author,
        }
        if self.min_app_version:
            result["min_app_version"] = self.min_app_version
        if self.max_app_version:
            result["max_app_version"] = self.max_app_version
        return result


@dataclass(frozen=True)
class SignedPackage:
    manifest: PluginManifest
    content: dict[str, Any]
    signature: str
    source_name: str

    def metadata(self) -> dict[str, Any]:
        return {
            **self.manifest.to_dict(),
            "content": dict(self.content),
            "source_name": self.source_name,
        }


def build_signed_package(
    manifest_fields: Mapping[str, Any],
    content: Mapping[str, Any],
    private_key: Ed25519PrivateKey,
) -> bytes:
    """Build a deterministic signed ZIP; used by tooling and tests only."""
    kind = manifest_fields.get("kind")
    if kind not in ("panel", "theme"):
        raise PackageValidationError("Unknown package kind")
    clean_content = validate_content(kind, content)
    content_bytes = canonical_json_bytes(clean_content)
    fields = dict(manifest_fields)
    fields["api_version"] = PLUGIN_API_VERSION
    fields["entrypoint"] = "panel.json" if kind == "panel" else "theme.json"
    fields["content_sha256"] = sha256_hex(content_bytes)
    manifest = PluginManifest.from_dict(fields)
    manifest_bytes = canonical_json_bytes(manifest.to_dict())
    signature = sign_bytes(private_key, manifest_bytes)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", manifest_bytes)
        archive.writestr(manifest.entrypoint, content_bytes)
        archive.writestr("signature.sig", signature.encode("ascii"))
    raw = buffer.getvalue()
    if len(raw) > MAX_PACKAGE_BYTES:
        raise PackageValidationError("Signed package is too large")
    return raw


def _source_bytes(source: Path | bytes) -> tuple[bytes, str]:
    if isinstance(source, bytes):
        return source, "<bytes>"
    path = Path(source)
    try:
        if path.stat().st_size > MAX_PACKAGE_BYTES:
            raise PackageValidationError("Signed package is too large")
        return path.read_bytes(), path.name
    except OSError as exc:
        raise PackageError(f"Cannot read signed package: {exc}") from exc


def load_signed_package(
    source: Path | bytes,
    trusted_keys: Mapping[str, str],
    app_version: str,
) -> SignedPackage:
    """Verify and parse a signed package without executing any package data."""
    raw, source_name = _source_bytes(source)
    if not raw or len(raw) > MAX_PACKAGE_BYTES:
        raise PackageValidationError("Signed package is empty or too large")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackageError("Signed package is not a valid ZIP") from exc
    with archive:
        infos = archive.infolist()
        if not infos or len(infos) > MAX_MEMBERS:
            raise PackageValidationError("Invalid ZIP member count")
        names = [info.filename for info in infos]
        if len(set(names)) != len(names) or any(name not in ALLOWED_MEMBERS for name in names):
            raise PackageValidationError("ZIP contains an unexpected member")
        total = 0
        for info in infos:
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise PackageValidationError("ZIP symlinks are not allowed")
            if info.file_size > MAX_MEMBER_BYTES:
                raise PackageValidationError("ZIP member is too large")
            total += info.file_size
            if total > MAX_TOTAL_UNCOMPRESSED:
                raise PackageValidationError("Uncompressed package is too large")
        if "manifest.json" not in names or "signature.sig" not in names:
            raise PackageValidationError("Package is missing manifest or signature")
        try:
            manifest_bytes = archive.read("manifest.json")
            manifest_data = json.loads(manifest_bytes.decode("utf-8"))
            signature = archive.read("signature.sig").decode("ascii").strip()
        except (UnicodeError, json.JSONDecodeError, KeyError, OSError) as exc:
            raise PackageValidationError("Malformed manifest or signature") from exc
        manifest = PluginManifest.from_dict(manifest_data)
        if manifest_bytes != canonical_json_bytes(manifest.to_dict()):
            raise PackageValidationError("Signed manifest must be canonical JSON")
        public_key = trusted_keys.get(manifest.key_id)
        if not public_key:
            raise SignatureError(f"Untrusted signing key: {manifest.key_id}")
        if not verify_signature(public_key, manifest_bytes, signature):
            raise SignatureError("Package signature is invalid")
        if not version_in_range(app_version, manifest.min_app_version, manifest.max_app_version):
            raise PackageValidationError("Package is not compatible with this app version")
        if manifest.entrypoint not in names:
            raise PackageValidationError("Declared content file is missing")
        try:
            content_bytes = archive.read(manifest.entrypoint)
        except (KeyError, OSError) as exc:
            raise PackageValidationError("Package content cannot be read") from exc
        if sha256_hex(content_bytes) != manifest.content_sha256:
            raise PackageValidationError("Package content hash does not match manifest")
        try:
            content_data = json.loads(content_bytes.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise PackageValidationError("Package content is not valid JSON") from exc
        content = validate_content(manifest.kind, content_data)
    return SignedPackage(manifest, content, signature, source_name)
