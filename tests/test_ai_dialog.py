"""Offscreen Qt tests for the consent-gated AI dialog (no real network)."""

from __future__ import annotations

import json

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtWidgets import QApplication, QMessageBox

import whatsduo.providers.ai as ai_module
import whatsduo.ui.ai_dialog as ai_dialog_module
from whatsduo.core.ai import AIAssistant
from whatsduo.core.models import AppSettings, ProxyConfig
from whatsduo.core.security import SecretServiceUnavailable
from whatsduo.providers.ai import (
    EXTERNAL_AI_PROVIDER_ID,
    LOCAL_AI_PROVIDER_ID,
    build_ai_assistant,
)
from whatsduo.ui.ai_dialog import AIDialog, AIKeyDialog


class FakeSecretStore:
    def __init__(self, values=None, *, available: bool = True):
        self.values = dict(values or {})
        self.available_flag = available
        self.calls = []

    def available(self) -> bool:
        return self.available_flag

    def get(self, key: str):
        if not self.available_flag:
            raise SecretServiceUnavailable("unavailable")
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        if not self.available_flag:
            raise SecretServiceUnavailable("unavailable")
        self.values[key] = value
        self.calls.append(("set", key, value))

    def delete(self, key: str) -> bool:
        if not self.available_flag:
            return False
        self.calls.append(("delete", key))
        return self.values.pop(key, None) is not None


class FakeResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self, amount: int = -1) -> bytes:
        return self._body if amount < 0 else self._body[:amount]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    def __init__(self, payload: dict):
        self.payload = payload
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append((request, timeout))
        return FakeResponse(self.payload)


def _select(combo, data):
    for index in range(combo.count()):
        if combo.itemData(index) == data:
            combo.setCurrentIndex(index)
            return
    raise AssertionError(f"{data!r} not present in combo")


def _operations(dialog):
    return [dialog.operation_combo.itemData(i) for i in range(dialog.operation_combo.count())]


def test_ai_dialog_capability_matrix_consent_reset_and_local_run(qapp):
    settings = AppSettings()
    store = FakeSecretStore()
    assistant = build_ai_assistant(settings, store)
    changes = []
    dialog = AIDialog(settings, assistant, on_change=lambda: changes.append(True))

    assert dialog.provider_combo.currentData() == LOCAL_AI_PROVIDER_ID
    assert _operations(dialog) == ["rewrite"]
    assert dialog.target_language.isEnabled() is False
    assert "not required" in dialog.key_status.text().lower()

    _select(dialog.provider_combo, EXTERNAL_AI_PROVIDER_ID)
    assert _operations(dialog) == ["rewrite", "translate"]
    assert dialog.target_language.isEnabled() is True
    assert "not stored" in dialog.key_status.text().lower()

    _select(dialog.provider_combo, LOCAL_AI_PROVIDER_ID)
    text = "  Hello   world \n\n This  is  text  "
    dialog.input_text.setPlainText(text)
    assert "Hello   world" in dialog.preview_text.toPlainText()
    assert dialog.run_button.isEnabled() is False

    dialog.consent_check.setChecked(True)
    assert dialog.run_button.isEnabled() is True
    dialog.input_text.setPlainText("different text")
    assert dialog.consent_check.isChecked() is False
    assert dialog.run_button.isEnabled() is False

    dialog.input_text.setPlainText(text)
    dialog.consent_check.setChecked(True)
    dialog._run()
    assert dialog.result_text.toPlainText() == "Hello world\n\nThis is text"
    assert "offline" in dialog.status_label.text().lower()
    assert dialog.consent_check.isChecked() is False
    assert dialog.run_button.isEnabled() is False

    dialog.done(0)
    assert changes
    assert "api_key" not in settings.to_dict()
    assert dialog.input_text.toPlainText() == ""
    assert dialog.result_text.toPlainText() == ""


def test_ai_key_dialog_stores_key_only_in_secret_service(qapp):
    settings = AppSettings()
    store = FakeSecretStore()
    assistant = build_ai_assistant(settings, store)
    dialog = AIKeyDialog(assistant, EXTERNAL_AI_PROVIDER_ID)
    dialog.key_edit.setText("sk-ui-secret")
    dialog._save()
    key_id = AIAssistant.key_id(EXTERNAL_AI_PROVIDER_ID)
    assert store.values[key_id] == "sk-ui-secret"
    assert dialog.key_edit.text() == ""
    assert "api_key" not in settings.to_dict()
    assert "sk-ui-secret" not in json.dumps(settings.to_dict())
    dialog.done(0)


def test_ai_key_dialog_reports_unavailable_secret_service(qapp, monkeypatch):
    settings = AppSettings()
    store = FakeSecretStore(available=False)
    assistant = build_ai_assistant(settings, store)
    warnings = []
    monkeypatch.setattr(
        ai_dialog_module.QMessageBox,
        "warning",
        lambda *args, **kwargs: warnings.append(args),
    )
    dialog = AIKeyDialog(assistant, EXTERNAL_AI_PROVIDER_ID)
    dialog.key_edit.setText("sk-secret")
    dialog._save()
    assert warnings
    assert store.values == {}
    assert "unavailable" in dialog.status_label.text().lower()
    dialog.done(0)


def test_ai_dialog_external_request_shows_payload_and_requires_key_and_consent(qapp, monkeypatch):
    settings = AppSettings()
    settings.ai_endpoint = "https://api.example.com/v1/chat/completions"
    settings.ai_model = "test-model"
    store = FakeSecretStore()
    assistant = build_ai_assistant(settings, store)
    dialog = AIDialog(settings, assistant)

    _select(dialog.provider_combo, EXTERNAL_AI_PROVIDER_ID)
    _select(dialog.operation_combo, "translate")
    dialog.target_language.setText("French")
    dialog.input_text.setPlainText("Hello world")
    assert "Hello world" in dialog.preview_text.toPlainText()
    assert "French" in dialog.preview_text.toPlainText()
    assert "not stored" in dialog.key_status.text().lower()

    dialog.consent_check.setChecked(True)
    assert dialog.run_button.isEnabled() is False  # no API key yet

    assistant.set_api_key(EXTERNAL_AI_PROVIDER_ID, "sk-secret")
    dialog._refresh_key_state()
    dialog._update_run_state()
    assert "stored" in dialog.key_status.text().lower()
    assert "sk-secret" not in dialog.preview_text.toPlainText()
    assert dialog.run_button.isEnabled() is True

    opener = FakeOpener({"choices": [{"message": {"content": "Bonjour"}}]})
    monkeypatch.setattr(
        ai_module.urllib.request, "build_opener", lambda *args, **kwargs: opener
    )
    dialog._run()
    assert dialog.result_text.toPlainText() == "Bonjour"
    assert len(opener.requests) == 1
    assert dialog.consent_check.isChecked() is False
    dialog.done(0)


def test_ai_dialog_forget_key_updates_status(qapp, monkeypatch):
    key_id = AIAssistant.key_id(EXTERNAL_AI_PROVIDER_ID)
    settings = AppSettings()
    store = FakeSecretStore({key_id: "sk-secret"})
    assistant = build_ai_assistant(settings, store)
    dialog = AIDialog(settings, assistant)
    _select(dialog.provider_combo, EXTERNAL_AI_PROVIDER_ID)
    assert "stored" in dialog.key_status.text().lower()
    monkeypatch.setattr(
        ai_dialog_module.QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    dialog._forget_key()
    assert key_id not in store.values
    assert "not stored" in dialog.key_status.text().lower()
    dialog.done(0)


def test_socks5_proxy_disables_external_ai_controls(qapp):
    settings = AppSettings()
    settings.global_proxy = ProxyConfig.from_dict(
        {"type": "socks5", "host": "127.0.0.1", "port": 1080}
    )
    assistant = build_ai_assistant(settings, FakeSecretStore())
    dialog = AIDialog(settings, assistant)
    _select(dialog.provider_combo, EXTERNAL_AI_PROVIDER_ID)
    assert _operations(dialog) == []
    assert dialog.run_button.isEnabled() is False
    assert "SOCKS5" in dialog.disclosure_label.text()
    dialog.done(0)


def test_ai_dialog_paste_and_copy_are_explicit_user_actions(qapp):
    settings = AppSettings()
    assistant = build_ai_assistant(settings, FakeSecretStore())
    dialog = AIDialog(settings, assistant)
    QApplication.clipboard().setText("pasted text")
    dialog._paste()
    assert dialog.input_text.toPlainText() == "pasted text"
    dialog.result_text.setPlainText("result text")
    dialog._copy_result()
    assert QApplication.clipboard().text() == "result text"
    assert "copied" in dialog.status_label.text().lower()
    dialog.done(0)
