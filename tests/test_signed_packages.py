"""Pure-Python tests for signed declarative plugin/theme packages."""

from __future__ import annotations

import base64
import io
import json
import re
import stat
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from whatsduo.core.ecosystem import decode_bundled_package
from whatsduo.core.signing import SignatureError, public_key_pem
from whatsduo.core.signed_packages import (
    ALLOWED_MEMBERS,
    PackageError,
    PackageValidationError,
    build_signed_package,
    load_signed_package,
    validate_permissions,
    validate_theme_tokens,
)
from whatsduo.ecosystem.keys import EXAMPLE_PLUGIN_PACKAGES, TRUSTED_PLUGIN_KEYS


def _panel_fields(**overrides):
    fields = {
        "id": "test-panel",
        "name": "Test panel",
        "version": "1.0.0",
        "kind": "panel",
        "permissions": ["ui.panel", "notifications.count"],
        "key_id": "test-key",
        "description": "A test package",
        "author": "Tester",
        "min_app_version": "1.12.0",
        "max_app_version": "1.99.0",
    }
    fields.update(overrides)
    return fields


def _signed_package(private_key=None, **overrides):
    key = private_key or Ed25519PrivateKey.generate()
    raw = build_signed_package(
        _panel_fields(**overrides),
        {"title": "Hello", "text": "Signed plain text only."},
        key,
    )
    return key, raw


def _rewrite_zip(raw: bytes, replacements: dict[str, bytes]) -> bytes:
    with zipfile.ZipFile(io.BytesIO(raw)) as source:
        items = [(info, source.read(info.filename)) for info in source.infolist()]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for info, data in items:
            clone = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            clone.external_attr = info.external_attr
            clone.create_system = info.create_system
            target.writestr(clone, replacements.get(info.filename, data))
    return buffer.getvalue()


def test_build_and_verify_signed_panel_package():
    key, raw = _signed_package()
    trusted = {"test-key": public_key_pem(key)}
    package = load_signed_package(raw, trusted, "1.12.0")
    assert package.manifest.id == "test-panel"
    assert package.manifest.kind == "panel"
    assert package.manifest.permissions == ("ui.panel", "notifications.count")
    assert package.content == {"title": "Hello", "text": "Signed plain text only."}
    assert package.signature
    assert package.metadata()["source_name"] == "<bytes>"


def test_tampering_with_manifest_signature_or_content_is_rejected():
    key, raw = _signed_package()
    trusted = {"test-key": public_key_pem(key)}
    with pytest.raises(SignatureError):
        load_signed_package(_rewrite_zip(raw, {"signature.sig": b"AAAA"}), trusted, "1.12.0")
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(raw)).read("manifest.json"))
    manifest["description"] = "tampered"
    changed_manifest = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(SignatureError):
        load_signed_package(
            _rewrite_zip(raw, {"manifest.json": changed_manifest}), trusted, "1.12.0"
        )
    with pytest.raises(PackageValidationError, match="hash"):
        load_signed_package(
            _rewrite_zip(raw, {"panel.json": b'{"title":"X","text":"Y"}'}), trusted, "1.12.0"
        )
    with pytest.raises(SignatureError, match="Untrusted"):
        load_signed_package(raw, {"other-key": public_key_pem(key)}, "1.12.0")


def test_non_canonical_manifest_is_rejected_even_with_a_valid_signature():
    key, raw = _signed_package()
    trusted = {"test-key": public_key_pem(key)}
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(raw)).read("manifest.json"))
    pretty = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
    with pytest.raises(PackageValidationError, match="canonical"):
        load_signed_package(
            _rewrite_zip(raw, {"manifest.json": pretty}), trusted, "1.12.0"
        )


def test_version_range_and_forbidden_permissions_are_enforced():
    key, raw = _signed_package()
    trusted = {"test-key": public_key_pem(key)}
    with pytest.raises(PackageValidationError, match="compatible"):
        load_signed_package(raw, trusted, "1.11.0")
    with pytest.raises(PackageValidationError, match="Unsupported plugin permission"):
        build_signed_package(
            _panel_fields(permissions=["chat.read"]),
            {"title": "X", "text": "Y"},
            key,
        )
    with pytest.raises(PackageValidationError, match="Missing required permission"):
        build_signed_package(
            _panel_fields(kind="theme", permissions=["ui.panel"]),
            {"accent": "#112233"},
            key,
        )
    assert validate_permissions(["theme.tokens"]) == ("theme.tokens",)
    with pytest.raises(PackageValidationError):
        validate_permissions(["network.any"])


def test_zip_hygiene_rejects_symlinks_and_unexpected_members():
    key, raw = _signed_package()
    trusted = {"test-key": public_key_pem(key)}
    with zipfile.ZipFile(io.BytesIO(raw)) as source:
        items = [(info, source.read(info.filename)) for info in source.infolist()]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for info, data in items:
            clone = zipfile.ZipInfo(info.filename)
            clone.create_system = 3
            if info.filename == "panel.json":
                clone.external_attr = (stat.S_IFLNK | 0o777) << 16
            else:
                clone.external_attr = info.external_attr
            target.writestr(clone, data)
    with pytest.raises(PackageValidationError, match="symlink"):
        load_signed_package(buffer.getvalue(), trusted, "1.12.0")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for info, data in items:
            target.writestr(info, data)
        target.writestr("plugin.py", b"print('never run')")
    with pytest.raises(PackageValidationError, match="unexpected member"):
        load_signed_package(buffer.getvalue(), trusted, "1.12.0")
    assert "plugin.py" not in ALLOWED_MEMBERS


def test_theme_tokens_are_bounded_hex_colours():
    assert validate_theme_tokens({"accent": "#7c5cff"}) == {"accent": "#7c5cff"}
    with pytest.raises(PackageValidationError):
        validate_theme_tokens({"accent": "red"})
    with pytest.raises(PackageValidationError):
        validate_theme_tokens({"unknown": "#ffffff"})


def test_bundled_examples_verify_and_contain_no_private_keys():
    for value in EXAMPLE_PLUGIN_PACKAGES:
        package = load_signed_package(
            decode_bundled_package(value), TRUSTED_PLUGIN_KEYS, "1.12.0"
        )
        assert package.manifest.key_id in TRUSTED_PLUGIN_KEYS
    keys_source = Path("whatsduo/ecosystem/keys.py").read_text(encoding="utf-8")
    assert "PRIVATE KEY" not in keys_source
    assert base64.b64decode(EXAMPLE_PLUGIN_PACKAGES[0])


def test_no_plugin_code_execution_primitives_are_used():
    for name in (
        "whatsduo/core/signed_packages.py",
        "whatsduo/core/ecosystem.py",
        "whatsduo/ui/plugin_dialog.py",
    ):
        source = Path(name).read_text(encoding="utf-8")
        assert not re.search(r"\bexec\s*\(", source), name
        assert not re.search(r"\beval\s*\(", source), name
        assert not re.search(r"^\s*(?:from|import)\s+importlib", source, re.M), name
