"""Explicit, signature-verified release update checks.

No network request happens until the user presses **Check now**. The dialog
never downloads or installs an update; it only shows verified metadata and can
open the signed HTTPS release page.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from .. import __version__
from ..core.releases import (
    ReleaseError,
    fetch_signed_release,
    validate_manifest_url,
    verify_signed_release,
)
from ..core.signing import SignatureError

DISCLOSURE = (
    "Checking for updates fetches one small JSON manifest from the URL below "
    "and verifies its Ed25519 signature before showing anything. No account, "
    "device, chat, cookie or credential data is sent; no telemetry is sent; "
    "nothing is downloaded or installed automatically. Only a signed HTTPS "
    "release page can be opened."
)


class UpdateDialog(QDialog):
    def __init__(
        self,
        settings: Any,
        trusted_keys: Mapping[str, str],
        on_change: Callable[[], None] | None = None,
        opener: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.trusted_keys = dict(trusted_keys)
        self.on_change = on_change
        self.opener = opener
        self.verified_url: str | None = None
        self.setWindowTitle("Check for updates")
        self.resize(600, 420)

        intro = QLabel(DISCLOSURE)
        intro.setWordWrap(True)
        intro.setObjectName("Hint")
        self.url = QLineEdit(getattr(settings, "update_manifest_url", ""))
        self.url.setPlaceholderText("https://example.org/whatsduo/current.json")
        self.check_button = QPushButton("Check now")
        self.check_button.clicked.connect(self.check)
        self.open_button = QPushButton("Open verified release page")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self._open_release)
        # `result` is QDialog.result(); keep the text view under a distinct name.
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setPlaceholderText(
            f"Current version: {__version__}. No update check has been performed."
        )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(QLabel("Manifest URL"))
        row.addWidget(self.url, 1)
        row.addWidget(self.check_button)
        actions = QHBoxLayout()
        actions.addWidget(self.open_button)
        actions.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(row)
        layout.addWidget(self.result_view, 1)
        layout.addLayout(actions)
        layout.addWidget(buttons)

    def check(self) -> None:
        self.open_button.setEnabled(False)
        self.verified_url = None
        raw_url = self.url.text().strip()
        try:
            clean_url = validate_manifest_url(raw_url)
            payload = fetch_signed_release(clean_url, opener=self.opener)
            result = verify_signed_release(payload, self.trusted_keys, __version__)
        except (ValueError, SignatureError, ReleaseError) as exc:
            QMessageBox.warning(self, "Update check", str(exc))
            self.result_view.setPlainText(f"Update check failed: {exc}")
            return
        self.settings.update_manifest_url = clean_url
        if self.on_change:
            self.on_change()
        self.result_view.setPlainText(json.dumps(result.to_dict(), indent=2, sort_keys=True))
        self.verified_url = result.release_url
        self.open_button.setEnabled(True)

    def _open_release(self) -> None:
        if self.verified_url:
            QDesktopServices.openUrl(QUrl(self.verified_url))
