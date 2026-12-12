"""Pure-Python tests for the capability-gated local plugin manager."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from whatsduo.core.ecosystem import PluginManager, PluginStore, decode_bundled_package
from whatsduo.core.signing import public_key_pem
from whatsduo.core.signed_packages import PackageError, build_signed_package
from whatsduo.ecosystem.keys import EXAMPLE_PLUGIN_PACKAGES, TRUSTED_PLUGIN_KEYS


def _manager(tmp_path):
    return PluginManager(tmp_path / "data", TRUSTED_PLUGIN_KEYS, "1.12.0")


def _bundled():
    return [decode_bundled_package(value) for value in EXAMPLE_PLUGIN_PACKAGES]


def test_install_bundled_examples_with_private_permissions(tmp_path):
    manager = _manager(tmp_path)
    installed = manager.install_bundled_examples(_bundled())
    assert [record.id for record in installed] == ["example-panel", "example-theme"]
    assert manager.install_bundled_examples(_bundled()) == []
    registry = tmp_path / "data/plugins.json"
    assert registry.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(registry.stat().st_mode) == 0o600
        assert stat.S_IMODE((tmp_path / "data/plugins").stat().st_mode) == 0o700
        assert stat.S_IMODE((tmp_path / "data/plugins/example-panel.wdplugin").stat().st_mode) == 0o600
    text = registry.read_text(encoding="utf-8").lower()
    for forbidden in ("cookie", "session_dir", "api_key", "access_token", "private_key"):
        assert forbidden not in text


def test_enable_requires_explicit_grants_and_panels_are_read_only(tmp_path):
    manager = _manager(tmp_path)
    manager.install_bundled_examples(_bundled())
    with pytest.raises(PermissionError):
        manager.enable("example-panel", ["ui.panel"])
    manager.enable("example-panel", ["ui.panel", "notifications.count"])
    panels = manager.panels()
    assert len(panels) == 1
    assert panels[0]["id"] == "example-panel"
    assert "cannot read chats" in panels[0]["text"]
    assert manager.dispatch("panel")[0]["panel"] == panels[0]
    assert manager.notification_listeners() == ("example-panel",)
    assert manager.dispatch("notification", {"count": 4}) == [
        {"plugin_id": "example-panel", "event": "notification", "count": 4}
    ]
    with pytest.raises(ValueError):
        manager.dispatch("notification", {"count": 1, "body": "private"})
    manager.disable("example-panel")
    assert manager.panels() == []
    assert manager.notification_listeners() == ()


def test_signed_theme_tokens_are_applied_only_with_permission(tmp_path):
    manager = _manager(tmp_path)
    manager.install_bundled_examples(_bundled())
    with pytest.raises(PackageError):
        manager.set_active_theme("example-theme")
    manager.enable("example-theme", ["theme.tokens"])
    tokens = manager.set_active_theme("example-theme")
    assert tokens["accent"] == "#7c5cff"
    assert manager.active_theme_tokens() == tokens
    reloaded = PluginManager(tmp_path / "data", TRUSTED_PLUGIN_KEYS, "1.12.0")
    assert reloaded.active_theme_tokens() == tokens
    reloaded.clear_theme()
    assert reloaded.active_theme_tokens() is None


def test_tampered_installed_package_is_ignored_on_reverification(tmp_path):
    manager = _manager(tmp_path)
    manager.install_bundled_examples(_bundled())
    manager.enable("example-panel", ["ui.panel", "notifications.count"])
    manager.enable("example-theme", ["theme.tokens"])
    manager.set_active_theme("example-theme")
    path = manager.store.package_path("example-panel")
    path.write_bytes(b"not a signed zip")
    theme_path = manager.store.package_path("example-theme")
    theme_path.write_bytes(b"not a signed zip")
    assert manager.panels() == []
    assert manager.active_theme_tokens() is None


def test_remove_clears_package_file_and_active_theme(tmp_path):
    manager = _manager(tmp_path)
    manager.install_bundled_examples(_bundled())
    manager.enable("example-theme", ["theme.tokens"])
    manager.set_active_theme("example-theme")
    assert manager.remove("example-theme") is True
    assert not manager.store.package_path("example-theme").exists()
    assert manager.store.active_theme_id is None
    assert manager.remove("missing") is False


def test_custom_package_signature_and_unsafe_permissions_are_enforced(tmp_path):
    key = Ed25519PrivateKey.generate()
    trusted = {"custom": public_key_pem(key)}
    fields = {
        "id": "custom-panel",
        "name": "Custom",
        "version": "1.0.0",
        "kind": "panel",
        "permissions": ["ui.panel"],
        "key_id": "custom",
    }
    with pytest.raises(PackageError, match="Unsupported plugin permission"):
        build_signed_package(
            {**fields, "permissions": ["ui.panel", "credentials.read"]},
            {"title": "Custom", "text": "Should not load."},
            key,
        )
    raw = build_signed_package(
        fields, {"title": "Custom", "text": "Signed custom panel."}, key
    )
    manager = PluginManager(tmp_path / "data", trusted, "1.12.0")
    assert manager.install(raw).id == "custom-panel"
    untrusted = PluginManager(tmp_path / "other", {"other": public_key_pem(key)}, "1.12.0")
    with pytest.raises(PackageError):
        untrusted.install(raw)


def test_corrupt_registry_is_quarantined_not_fatal(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "plugins.json").write_text("{not-json", encoding="utf-8")
    manager = PluginManager(root, TRUSTED_PLUGIN_KEYS, "1.12.0")
    assert manager.records() == []
    assert list(root.glob("plugins.json.corrupt-*"))
