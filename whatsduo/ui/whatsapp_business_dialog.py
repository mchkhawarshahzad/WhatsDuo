"""Consent, verification and inventory UI for the WhatsApp Business provider.

Verification only: this dialog can read account metadata over the official
Cloud API but can never send or receive a message. See
``whatsduo/providers/whatsapp_business.py``.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..core.models import AppSettings
from ..core.security import SecretStore
from ..providers.whatsapp_business import (
    BusinessAPIError,
    BusinessConnection,
    validate_resource_id,
    verify_business_connection,
)

BUSINESS_TOKEN_KEY = "whatsapp_business.access_token"

DISCLOSURE = (
    "This connects directly to Meta's official WhatsApp Business Cloud API at "
    "the fixed graph.facebook.com origin using a permanent access token you "
    "provide. It verifies the token, shows your phone number's verified name, "
    "account status and quality rating, and — if you also enter a WhatsApp "
    "Business Account ID — lists the account's phone numbers and approved "
    "message-template names. It sends and receives NO messages: only GET "
    "requests are made, there is no webhook, and message bodies, chat content "
    "and contacts are never read. Your token is stored only in the freedesktop "
    "Secret Service, sent as a Bearer header over HTTPS, and never written to "
    "the config file or a backup. No telemetry is sent. This is not a "
    "messaging client; your conversations stay in WhatsApp Web."
)


class WhatsAppBusinessDialog(QDialog):
    """Explicit user action to save a token, verify it, and list metadata."""

    def __init__(
        self,
        settings: AppSettings,
        secret_store: SecretStore | None = None,
        on_change: Callable[[], None] | None = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.secret_store = secret_store if secret_store is not None else SecretStore()
        self.on_change = on_change
        self.connection: BusinessConnection | None = None
        self.setWindowTitle("WhatsApp Business Cloud API — verify only")
        self.resize(620, 540)

        form = QFormLayout()
        self.phone_number_id = QLineEdit(settings.business_phone_number_id)
        self.phone_number_id.setPlaceholderText("106543219876543")
        self.phone_number_id.setToolTip(
            "From Meta Business Suite → WhatsApp → API setup. This is a "
            "non-secret resource id and is saved in your config file."
        )
        self.waba_id = QLineEdit(settings.business_waba_id)
        self.waba_id.setPlaceholderText("Optional — enables the two listings")
        self.waba_id.setToolTip(
            "WhatsApp Business Account id. Optional: without it only the "
            "phone number itself is verified."
        )
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("Permanent access token (stored in Secret Service)")
        self.token.setToolTip(
            "Never written to the config file, a backup or a log. Sent only "
            "to graph.facebook.com."
        )
        form.addRow("Phone number ID", self.phone_number_id)
        self.waba_row_label = QLabel("Business Account ID")
        form.addRow(self.waba_row_label, self.waba_id)
        form.addRow("Access token", self.token)

        disclosure = QLabel(DISCLOSURE)
        disclosure.setWordWrap(True)
        disclosure.setObjectName("Hint")

        verify = QPushButton("Save token and verify connection")
        verify.clicked.connect(self._verify)
        clear = QPushButton("Remove stored token")
        clear.clicked.connect(self._clear_token)
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setPlaceholderText(
            "Verification result (phone number status, quality rating, "
            "listed numbers and template metadata) appears here."
        )

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(disclosure)
        layout.addWidget(verify)
        layout.addWidget(clear)
        layout.addWidget(self.result_view, 1)
        layout.addWidget(buttons)
        self.key_status = QLabel()
        layout.addWidget(self.key_status)
        self._update_key_status()

    # -------------------------------------------------------------- status --
    def _update_key_status(self) -> None:
        available = self.secret_store.available()
        stored = False
        if available:
            try:
                stored = bool(self.secret_store.get(BUSINESS_TOKEN_KEY))
            except Exception:
                stored = False
        if not available:
            text = "Secret Service: unavailable — the token will be used for " \
                   "this one verification only and never written to disk."
        elif stored:
            text = "Secret Service: available; a token is stored."
        else:
            text = "Secret Service: available; no token is stored."
        self.key_status.setText(text)

    # ------------------------------------------------------------- actions --
    def _clear_token(self) -> None:
        try:
            self.secret_store.delete(BUSINESS_TOKEN_KEY)
        except Exception:
            pass
        self.token.clear()
        self.result_view.clear()
        self.connection = None
        self._update_key_status()
        QMessageBox.information(
            self, "WhatsApp Business token", "The stored token was removed."
        )

    def _verify(self) -> None:
        try:
            phone_number_id = validate_resource_id(
                self.phone_number_id.text(), "Phone number ID"
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Phone number ID", str(exc))
            return

        waba_id = self.waba_id.text().strip()
        if waba_id:
            try:
                waba_id = validate_resource_id(
                    waba_id, "WhatsApp Business Account ID"
                )
            except ValueError as exc:
                QMessageBox.warning(self, "Business Account ID", str(exc))
                return

        token = self.token.text().strip()
        if not token:
            try:
                token = self.secret_store.get(BUSINESS_TOKEN_KEY) or ""
            except Exception:
                token = ""
        if not token:
            QMessageBox.warning(
                self,
                "WhatsApp Business token",
                "Enter a permanent access token. Tokens are never saved to "
                "the config file.",
            )
            return

        try:
            self.secret_store.set(BUSINESS_TOKEN_KEY, token)
        except Exception:
            QMessageBox.warning(
                self,
                "Secret Service",
                "The token could not be stored. It will be used for this one "
                "verification only and will not be written to disk.",
            )
        self.token.clear()

        try:
            self.connection = verify_business_connection(
                phone_number_id, token, waba_id
            )
        except (BusinessAPIError, ValueError) as exc:
            self.result_view.setPlainText(f"Verification failed: {exc}")
            self._update_key_status()
            return
        except Exception as exc:  # never let an unexpected error show a token
            self.result_view.setPlainText(
                "Verification failed: an unexpected error occurred. No token "
                "is shown here or written to disk."
            )
            self._update_key_status()
            return

        self.settings.business_phone_number_id = phone_number_id
        self.settings.business_waba_id = waba_id
        if self.on_change:
            self.on_change()
        self.result_view.setPlainText(
            json.dumps(self.connection.to_dict(), indent=2, sort_keys=True)
        )
        self._update_key_status()


__all__ = ["BUSINESS_TOKEN_KEY", "DISCLOSURE", "WhatsAppBusinessDialog"]
