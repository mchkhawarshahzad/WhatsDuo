"""Consent and status UI for the official-API Matrix provider prototype."""

from __future__ import annotations

import json
from typing import Any, Callable

from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from ..core.models import AppSettings
from ..core.security import SecretStore
from ..providers.matrix import MatrixConnection, normalise_homeserver, verify_connection

MATRIX_TOKEN_KEY = "matrix.access_token"
DISCLOSURE = (
    "This prototype connects directly to the Matrix homeserver you enter using "
    "its official Client-Server API. It verifies your access token with "
    "/_matrix/client/v3/account/whoami and lists joined room IDs with "
    "/_matrix/client/v3/joined_rooms. It does not read or send message content. "
    "Your token is stored only in the freedesktop Secret Service and sent as a "
    "Bearer header over HTTPS. No telemetry is sent. This is not a full Matrix "
    "client and no chat view is provided."
)


class MatrixDialog(QDialog):
    """Explicit user action to save a token, verify it, and list room IDs."""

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
        self.connection: MatrixConnection | None = None
        self.setWindowTitle("Matrix official API — prototype")
        self.resize(580, 460)

        form = QFormLayout()
        self.homeserver = QLineEdit(settings.matrix_homeserver)
        self.homeserver.setPlaceholderText("https://matrix.example.org")
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("Matrix access token (stored in Secret Service)")
        form.addRow("Homeserver", self.homeserver)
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
            "Verification result (user ID, room count and capability matrix) appears here."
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

    def _update_key_status(self) -> None:
        available = self.secret_store.available()
        stored = False
        if available:
            try:
                stored = bool(self.secret_store.get(MATRIX_TOKEN_KEY))
            except Exception:
                stored = False
        self.key_status.setText(
            "Secret Service: available; a token is stored."
            if stored else
            "Secret Service: unavailable or no token is stored."
        )

    def _clear_token(self) -> None:
        try:
            self.secret_store.delete(MATRIX_TOKEN_KEY)
        except Exception:
            pass
        self.token.clear()
        self.result_view.clear()
        self.connection = None
        self._update_key_status()
        QMessageBox.information(self, "Matrix token", "The stored token was removed.")

    def _verify(self) -> None:
        try:
            homeserver = normalise_homeserver(self.homeserver.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Homeserver", str(exc))
            return
        token = self.token.text().strip()
        if not token:
            token = ""
            try:
                token = self.secret_store.get(MATRIX_TOKEN_KEY) or ""
            except Exception:
                token = ""
        if not token:
            QMessageBox.warning(
                self, "Matrix token",
                "Enter an access token. Tokens are never saved to the config file.",
            )
            return
        try:
            self.secret_store.set(MATRIX_TOKEN_KEY, token)
        except Exception:
            QMessageBox.warning(
                self, "Secret Service",
                "The token could not be stored. It will be used for this one "
                "verification only and will not be written to disk.",
            )
        self.token.clear()
        try:
            self.connection = verify_connection(homeserver, token)
        except Exception as exc:
            self.result_view.setPlainText(f"Verification failed: {exc}")
            self._update_key_status()
            return
        self.settings.matrix_homeserver = homeserver
        if self.on_change:
            self.on_change()
        self.result_view.setPlainText(json.dumps(self.connection.to_dict(), indent=2))
        self._update_key_status()
