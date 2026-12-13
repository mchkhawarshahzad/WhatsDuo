"""Headless Qt tests for the WhatsApp Business Cloud API verification dialog.

The dialog must store the token only in Secret Service, persist only the
non-secret resource ids, and must never render a token into its result pane.
"""

from __future__ import annotations

import json

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from whatsduo.core.models import AppSettings
from whatsduo.providers.whatsapp_business import (
    BusinessAPIError,
    BusinessConnection,
    MessageTemplate,
    PhoneNumber,
)
from whatsduo.ui.whatsapp_business_dialog import (
    BUSINESS_TOKEN_KEY,
    DISCLOSURE,
    WhatsAppBusinessDialog,
)

PHONE_ID = "106543219876543"
WABA_ID = "987654321098765"
TOKEN = "EAAG-permanent-access-token-secret"


class FakeSecretStore:
    def __init__(self, available: bool = True, initial: dict | None = None):
        self._available = available
        self.data = dict(initial or {})
        self.calls: list[str] = []

    def available(self) -> bool:
        return self._available

    def get(self, key: str):
        self.calls.append(f"get:{key}")
        if not self._available:
            raise RuntimeError("secret-tool not installed")
        return self.data.get(key)

    def set(self, key: str, secret: str) -> None:
        self.calls.append(f"set:{key}")
        if not self._available:
            raise RuntimeError("secret-tool not installed")
        self.data[key] = secret

    def delete(self, key: str) -> bool:
        self.calls.append(f"delete:{key}")
        if not self._available:
            raise RuntimeError("secret-tool not installed")
        return self.data.pop(key, None) is not None


def sample_connection() -> BusinessConnection:
    return BusinessConnection(
        phone_number_id=PHONE_ID,
        phone_number=PhoneNumber(
            id=PHONE_ID,
            display_phone_number="+1 555-000-1111",
            verified_name="Acme Support",
            status="CONNECTED",
            quality_rating="GREEN",
            platform_type="CLOUD_API",
            is_official_business_account=True,
        ),
        phone_numbers=(
            PhoneNumber(PHONE_ID, "+1 555-000-1111", "Acme Support",
                        "CONNECTED", "GREEN"),
        ),
        templates=(
            MessageTemplate("order_update", "en_US", "APPROVED", "UTILITY"),
        ),
        capabilities={
            "official_api": True,
            "phone_number_list": True,
            "message_templates": True,
            "message_content_access": False,
            "web_wrapper": False,
            "connection_state": "native",
        },
        listed_phone_numbers=True,
        listed_templates=True,
    )


@pytest.fixture
def no_warning(monkeypatch):
    warnings: list[tuple] = []
    monkeypatch.setattr(
        "whatsduo.ui.whatsapp_business_dialog.QMessageBox.warning",
        lambda *args, **kwargs: warnings.append(args),
    )
    monkeypatch.setattr(
        "whatsduo.ui.whatsapp_business_dialog.QMessageBox.information",
        lambda *args, **kwargs: warnings.append(args),
    )
    return warnings


@pytest.fixture
def fake_verify(monkeypatch):
    """Replace the network call with a recorder."""
    calls: list[dict] = []
    result: dict = {"connection": sample_connection(), "error": None}

    def _verify(phone_number_id, token, waba_id="", opener=None):
        calls.append(
            {"phone_number_id": phone_number_id, "token": token,
             "waba_id": waba_id}
        )
        if result["error"] is not None:
            raise result["error"]
        return result["connection"]

    monkeypatch.setattr(
        "whatsduo.ui.whatsapp_business_dialog.verify_business_connection", _verify
    )
    return {"calls": calls, "result": result}


def make_dialog(settings=None, store=None, on_change=None):
    return WhatsAppBusinessDialog(
        settings if settings is not None else AppSettings(),
        secret_store=store if store is not None else FakeSecretStore(),
        on_change=on_change,
    )


def result_json(dialog) -> dict:
    return json.loads(dialog.result_view.toPlainText())


# -- defaults and disclosure ------------------------------------------------


def test_dialog_defaults_to_empty_and_does_not_shadow_qdialog_result(
    qapp, no_warning
):
    dialog = make_dialog()
    assert callable(dialog.result)
    assert dialog.result_view.toPlainText() == ""
    assert dialog.connection is None
    assert dialog.phone_number_id.text() == ""
    assert dialog.waba_id.text() == ""
    dialog.close()


def test_disclosure_states_no_messaging_and_token_handling(qapp, no_warning):
    assert "sends and receives NO messages" in DISCLOSURE
    assert "graph.facebook.com" in DISCLOSURE
    assert "Secret Service" in DISCLOSURE
    assert "never written to the config file" in DISCLOSURE
    assert "webhook" in DISCLOSURE


# -- validation before any request ------------------------------------------


def test_missing_token_warns_and_makes_no_request(qapp, no_warning, fake_verify):
    dialog = make_dialog(store=FakeSecretStore())
    dialog.phone_number_id.setText(PHONE_ID)
    dialog._verify()
    assert fake_verify["calls"] == []
    assert no_warning
    assert dialog.result_view.toPlainText() == ""
    dialog.close()


def test_invalid_resource_id_warns_and_makes_no_request(qapp, no_warning, fake_verify):
    dialog = make_dialog(store=FakeSecretStore(initial={BUSINESS_TOKEN_KEY: TOKEN}))
    for bad in ("", "../evil", "12/456", "has space"):
        dialog.phone_number_id.setText(bad)
        dialog._verify()
    assert fake_verify["calls"] == []
    assert len(no_warning) == 4
    dialog.close()


def test_invalid_waba_id_warns_and_makes_no_request(qapp, no_warning, fake_verify):
    dialog = make_dialog(store=FakeSecretStore(initial={BUSINESS_TOKEN_KEY: TOKEN}))
    dialog.phone_number_id.setText(PHONE_ID)
    dialog.waba_id.setText("bad/id")
    dialog._verify()
    assert fake_verify["calls"] == []
    assert no_warning
    dialog.close()


# -- successful verification ------------------------------------------------


def test_successful_verification_saves_ids_token_and_result(
    qapp, no_warning, fake_verify
):
    settings = AppSettings()
    store = FakeSecretStore()
    changes: list[bool] = []
    dialog = make_dialog(settings, store, on_change=lambda: changes.append(True))

    dialog.phone_number_id.setText(f"  {PHONE_ID} ")
    dialog.waba_id.setText(WABA_ID)
    dialog.token.setText(TOKEN)
    dialog._verify()

    assert changes == [True]
    # Only non-secret identifiers reach the config file.
    assert settings.business_phone_number_id == PHONE_ID
    assert settings.business_waba_id == WABA_ID
    body = settings.to_dict()
    assert TOKEN not in json.dumps(body)
    # The token went to Secret Service only, and the field is cleared.
    assert store.data[BUSINESS_TOKEN_KEY] == TOKEN
    assert dialog.token.text() == ""

    body = result_json(dialog)
    assert body["phone_number"]["verified_name"] == "Acme Support"
    assert body["phone_number"]["status"] == "CONNECTED"
    assert body["phone_number"]["quality_rating"] == "GREEN"
    assert body["phone_number_count"] == 1
    assert body["template_count"] == 1
    assert body["templates"][0]["name"] == "order_update"
    assert body["capabilities"]["message_content_access"] is False
    assert body["capabilities"]["web_wrapper"] is False
    assert TOKEN not in dialog.result_view.toPlainText()
    assert fake_verify["calls"][0]["phone_number_id"] == PHONE_ID
    assert fake_verify["calls"][0]["token"] == TOKEN
    assert fake_verify["calls"][0]["waba_id"] == WABA_ID
    assert "stored" in dialog.key_status.text()
    dialog.close()


def test_ids_round_trip_into_a_reloaded_dialog(qapp, no_warning, fake_verify):
    settings = AppSettings()
    settings.business_phone_number_id = PHONE_ID
    settings.business_waba_id = WABA_ID
    reloaded = AppSettings.from_dict(settings.to_dict())
    dialog = make_dialog(reloaded, store=FakeSecretStore(
        initial={BUSINESS_TOKEN_KEY: TOKEN}
    ))
    assert dialog.phone_number_id.text() == PHONE_ID
    assert dialog.waba_id.text() == WABA_ID
    # No token typed: the stored one is reused.
    dialog._verify()
    assert fake_verify["calls"][0]["token"] == TOKEN
    assert fake_verify["calls"][0]["waba_id"] == WABA_ID
    dialog.close()


def test_waba_id_is_optional_and_passed_through(qapp, no_warning, fake_verify):
    dialog = make_dialog(store=FakeSecretStore())
    dialog.phone_number_id.setText(PHONE_ID)
    dialog.token.setText(TOKEN)
    dialog._verify()
    assert fake_verify["calls"][0]["waba_id"] == ""
    assert dialog.result_view.toPlainText()  # identity result still rendered
    dialog.close()


# -- failures ---------------------------------------------------------------


def test_api_failure_is_shown_without_leaking_the_token(
    qapp, no_warning, fake_verify
):
    fake_verify["result"]["error"] = BusinessAPIError(
        "WhatsApp Business API returned HTTP 401 (error 190) [OAuthException]"
    )
    store = FakeSecretStore()
    dialog = make_dialog(store=store, settings=AppSettings())
    dialog.phone_number_id.setText(PHONE_ID)
    dialog.token.setText(TOKEN)
    dialog._verify()

    text = dialog.result_view.toPlainText()
    assert text.startswith("Verification failed:")
    assert "401" in text
    assert TOKEN not in text
    assert "EAAG" not in text
    # The token was still stored for a later retry, and the field is cleared.
    assert store.data[BUSINESS_TOKEN_KEY] == TOKEN
    assert dialog.token.text() == ""
    assert dialog.connection is None
    assert not no_warning  # reported in the result pane, not a modal
    dialog.close()


def test_unexpected_error_never_renders_a_token(qapp, no_warning, fake_verify):
    fake_verify["result"]["error"] = RuntimeError(f"boom {TOKEN}")
    dialog = make_dialog(store=FakeSecretStore())
    dialog.phone_number_id.setText(PHONE_ID)
    dialog.token.setText(TOKEN)
    dialog._verify()
    text = dialog.result_view.toPlainText()
    assert "unexpected error" in text
    assert TOKEN not in text
    dialog.close()


def test_removed_token_is_forgotten(qapp, no_warning, fake_verify):
    store = FakeSecretStore(initial={BUSINESS_TOKEN_KEY: TOKEN})
    dialog = make_dialog(store=store)
    dialog.phone_number_id.setText(PHONE_ID)
    dialog._verify()  # uses the stored token
    assert fake_verify["calls"][0]["token"] == TOKEN

    dialog._clear_token()
    assert BUSINESS_TOKEN_KEY not in store.data
    assert dialog.result_view.toPlainText() == ""
    assert dialog.connection is None
    assert "no token is stored" in dialog.key_status.text()
    dialog.close()


def test_secret_service_unavailable_still_verifies_without_writing_to_disk(
    qapp, no_warning, fake_verify
):
    store = FakeSecretStore(available=False)
    dialog = make_dialog(store=store)
    dialog.phone_number_id.setText(PHONE_ID)
    dialog.token.setText(TOKEN)
    dialog._verify()

    # Verification proceeded with the typed token.
    assert fake_verify["calls"][0]["token"] == TOKEN
    assert store.data == {}  # nothing could be persisted
    assert "never written to disk" in dialog.key_status.text()
    assert result_json(dialog)["phone_number"]["verified_name"] == "Acme Support"
    dialog.close()


def test_settings_are_saved_only_after_a_successful_verification(
    qapp, no_warning, fake_verify
):
    settings = AppSettings()
    fake_verify["result"]["error"] = BusinessAPIError("HTTP 500")
    dialog = make_dialog(settings, store=FakeSecretStore())
    dialog.phone_number_id.setText(PHONE_ID)
    dialog.waba_id.setText(WABA_ID)
    dialog.token.setText(TOKEN)
    dialog._verify()
    assert settings.business_phone_number_id == ""
    assert settings.business_waba_id == ""
    dialog.close()
