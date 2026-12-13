"""Headless Qt tests for the signed ecosystem dialogs and theme overlay."""

from __future__ import annotations

import io
import json

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from whatsduo.core.ecosystem import PluginManager, decode_bundled_package
from whatsduo.core.models import AppSettings
from whatsduo.core.releases import sign_release_manifest
from whatsduo.core.signing import public_key_pem
from whatsduo.desktop.theme import LIGHT, ThemeManager
from whatsduo.ecosystem.keys import EXAMPLE_PLUGIN_PACKAGES, TRUSTED_PLUGIN_KEYS
from whatsduo.ui.plugin_dialog import DISCLOSURE, PluginDialog
from whatsduo.ui.update_dialog import UpdateDialog


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False

    def geturl(self):
        return "http://127.0.0.1/current.json"


class FakeOpener:
    def __init__(self, payload: dict):
        self.payload = payload

    def open(self, request, timeout=None):
        return FakeResponse(json.dumps(self.payload).encode("utf-8"))


def _select(dialog: PluginDialog, plugin_id: str) -> None:
    for row in range(dialog.list.count()):
        item = dialog.list.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == plugin_id:
            dialog.list.setCurrentRow(row)
            dialog._show_selected()
            return
    raise AssertionError(f"Missing plugin {plugin_id}")


def test_theme_manager_applies_only_verified_token_overlay(qapp):
    theme = ThemeManager(AppSettings(theme="light"))
    original = theme.apply()
    assert original == LIGHT
    custom = theme.apply_custom({"accent": "#7c5cff", "accent_text": "#ffffff"})
    assert custom["accent"] == "#7c5cff"
    assert custom["bg"] == LIGHT["bg"]
    restored = theme.apply()
    assert restored["accent"] == LIGHT["accent"]


def test_plugin_dialog_install_enable_panel_and_apply_theme(qapp, tmp_path, monkeypatch):
    import whatsduo.ui.plugin_dialog as module

    warnings = []
    monkeypatch.setattr(module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    manager = PluginManager(tmp_path / "data", TRUSTED_PLUGIN_KEYS, "1.12.0")
    theme = ThemeManager(AppSettings(theme="light"))
    theme.apply()
    dialog = PluginDialog(manager, theme)
    assert "not executable code" in DISCLOSURE
    assert any(
        "not executable code" in label.text()
        for label in dialog.findChildren(QLabel)
    )

    dialog._install_examples()
    assert len(manager.records()) == 2
    _select(dialog, "example-panel")
    for box in dialog.permission_boxes.values():
        box.setChecked(True)
    dialog._enable()
    assert manager.panels()[0]["id"] == "example-panel"

    _select(dialog, "example-theme")
    for box in dialog.permission_boxes.values():
        box.setChecked(True)
    dialog._enable()
    dialog._apply_theme()
    assert manager.active_theme_tokens()["accent"] == "#7c5cff"
    assert theme.tokens["accent"] == "#7c5cff"
    dialog._restore_theme()
    assert manager.active_theme_tokens() is None
    assert theme.tokens["accent"] == LIGHT["accent"]
    assert warnings == []
    dialog.close()


def test_plugin_dialog_rejects_missing_permission_consent(qapp, tmp_path, monkeypatch):
    import whatsduo.ui.plugin_dialog as module

    warnings = []
    monkeypatch.setattr(module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    manager = PluginManager(tmp_path / "data", TRUSTED_PLUGIN_KEYS, "1.12.0")
    manager.install_bundled_examples(
        [decode_bundled_package(value) for value in EXAMPLE_PLUGIN_PACKAGES]
    )
    dialog = PluginDialog(manager)
    _select(dialog, "example-panel")
    for box in dialog.permission_boxes.values():
        box.setChecked(False)
    dialog._enable()
    assert warnings
    assert manager.panels() == []
    dialog.close()


def test_update_dialog_verifies_before_showing_metadata(qapp, monkeypatch):
    import whatsduo.ui.update_dialog as module

    warnings = []
    monkeypatch.setattr(module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    key = Ed25519PrivateKey.generate()
    trusted = {"test-release": public_key_pem(key)}
    payload = sign_release_manifest(
        {
            "version": "1.18.0",
            "date": "2026-12-11",
            "notes": "Verified release.",
            "url": "https://github.com/mchkhawarshahzad/WhatsDuo/releases/tag/v1.18.0",
            "key_id": "test-release",
        },
        key,
    )
    settings = AppSettings()
    changes = []
    dialog = UpdateDialog(
        settings,
        trusted,
        on_change=lambda: changes.append(True),
        opener=FakeOpener(payload),
    )
    assert "nothing is downloaded or installed automatically" in module.DISCLOSURE
    dialog.url.setText("http://127.0.0.1/current.json")
    dialog.check()
    assert changes == [True]
    assert settings.update_manifest_url == "http://127.0.0.1/current.json"
    assert '"signature_verified": true' in dialog.result_view.toPlainText()
    assert dialog.open_button.isEnabled() is True
    assert dialog.verified_url.startswith("https://")

    bad = dict(payload)
    bad["signature"] = "AAAA"
    bad_dialog = UpdateDialog(
        AppSettings(), trusted, opener=FakeOpener(bad)
    )
    bad_dialog.url.setText("http://127.0.0.1/current.json")
    bad_dialog.check()
    assert warnings
    assert bad_dialog.open_button.isEnabled() is False
    dialog.close()
    bad_dialog.close()
