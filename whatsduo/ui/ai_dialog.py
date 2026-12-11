"""Consent-gated AI text tools.

The dialog only accepts text the user explicitly pastes. It never reads a
``QWebEngineView``, never injects a result into a chat, and never persists
prompts or results. External requests require a stored Secret Service key, a
per-request consent checkbox and an exact request-body preview.
"""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from ..core.ai import (
    AI_OPERATION_LABELS,
    AIOperation,
    AIConsent,
    AIError,
    AIRequest,
)


class AIKeyDialog(QDialog):
    """Store one external provider's API key in the Secret Service only."""

    def __init__(self, assistant: Any, provider_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self.provider_id = provider_id
        spec = assistant.get_spec(provider_id)
        self.setWindowTitle("AI provider API key")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        note = QLabel(
            f"API key for {spec.display_name}. The key is stored in the "
            "freedesktop Secret Service (GNOME Keyring / KDE Wallet). WhatsDuo "
            "never writes it to config.json, a backup, a log or the request-body "
            "preview, and there is no plaintext file fallback."
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        self.key_edit = QLineEdit()
        self.key_edit.setObjectName("AIKeyEdit")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste API key")
        layout.addWidget(self.key_edit)

        self.show_key = QCheckBox("Show key")
        self.show_key.toggled.connect(self._toggle_echo)
        layout.addWidget(self.show_key)

        self.status_label = QLabel("")
        self.status_label.setObjectName("AIKeyStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _toggle_echo(self, checked: bool) -> None:
        self.key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _save(self) -> None:
        key = self.key_edit.text()
        if not key.strip():
            QMessageBox.warning(self, "API key", "Paste a non-empty API key.")
            return
        try:
            self.assistant.set_api_key(self.provider_id, key)
        except AIError as exc:
            self.status_label.setText(str(exc))
            QMessageBox.warning(self, "API key", str(exc))
            return
        self.key_edit.clear()
        self.accept()

    def done(self, result: int) -> None:
        self.key_edit.clear()
        super().done(result)

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()


class AIDialog(QDialog):
    """Explicit-consent, capability-driven text rewrite/translation dialog."""

    def __init__(
        self,
        settings: Any,
        assistant: Any,
        on_change: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.assistant = assistant
        self.on_change = on_change
        self.specs = assistant.specs()
        if not self.specs:
            raise ValueError("No AI providers are available")
        self.setWindowTitle("AI text tools")
        self.setMinimumSize(760, 660)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.provider_combo = QComboBox()
        self.provider_combo.setObjectName("AIProviderCombo")
        for spec in self.specs:
            self.provider_combo.addItem(spec.display_name, spec.id)
        selected = next(
            (i for i, spec in enumerate(self.specs) if spec.id == settings.ai_provider), 0
        )
        self.provider_combo.setCurrentIndex(selected)
        form.addRow("Provider", self.provider_combo)

        self.operation_combo = QComboBox()
        self.operation_combo.setObjectName("AIOperationCombo")
        form.addRow("Operation", self.operation_combo)

        self.target_language = QLineEdit(settings.ai_target_language)
        self.target_language.setObjectName("AITargetLanguage")
        self.target_language.setPlaceholderText("e.g. French (translation only)")
        form.addRow("Target language", self.target_language)
        layout.addLayout(form)

        self.disclosure_label = QLabel("")
        self.disclosure_label.setObjectName("AIDisclosure")
        self.disclosure_label.setWordWrap(True)
        layout.addWidget(self.disclosure_label)

        actions = QHBoxLayout()
        self.paste_button = QPushButton("Paste from clipboard")
        self.paste_button.setObjectName("AIPasteButton")
        self.clear_button = QPushButton("Clear")
        self.clear_button.setObjectName("AIClearButton")
        self.manage_key_button = QPushButton("Manage API key…")
        self.manage_key_button.setObjectName("AIManageKeyButton")
        self.forget_key_button = QPushButton("Forget API key")
        self.forget_key_button.setObjectName("AIForgetKeyButton")
        for button in (
            self.paste_button, self.clear_button,
            self.manage_key_button, self.forget_key_button,
        ):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

        self.key_status = QLabel("")
        self.key_status.setObjectName("AIKeyStatus")
        self.key_status.setWordWrap(True)
        layout.addWidget(self.key_status)

        layout.addWidget(QLabel("Paste text here — chats are never read automatically:"))
        self.input_text = QPlainTextEdit()
        self.input_text.setObjectName("AIInput")
        self.input_text.setPlaceholderText("Paste or type the exact text to process…")
        self.input_text.setMinimumHeight(100)
        layout.addWidget(self.input_text)

        self.payload_caption = QLabel("")
        self.payload_caption.setObjectName("AIPayloadCaption")
        self.payload_caption.setWordWrap(True)
        layout.addWidget(self.payload_caption)
        self.preview_text = QPlainTextEdit()
        self.preview_text.setObjectName("AIPayloadPreview")
        self.preview_text.setReadOnly(True)
        self.preview_text.setMaximumHeight(150)
        layout.addWidget(self.preview_text)

        self.consent_check = QCheckBox("")
        self.consent_check.setObjectName("AIConsent")
        layout.addWidget(self.consent_check)

        run_row = QHBoxLayout()
        self.run_button = QPushButton("Run one request")
        self.run_button.setObjectName("AIRunButton")
        self.run_button.setEnabled(False)
        self.copy_result_button = QPushButton("Copy result")
        self.copy_result_button.setObjectName("AICopyResultButton")
        self.copy_result_button.setEnabled(False)
        run_row.addWidget(self.run_button)
        run_row.addWidget(self.copy_result_button)
        run_row.addStretch()
        layout.addLayout(run_row)

        self.result_text = QPlainTextEdit()
        self.result_text.setObjectName("AIResult")
        self.result_text.setReadOnly(True)
        self.result_text.setPlaceholderText("Result appears here; copy it manually.")
        self.result_text.setMaximumHeight(150)
        layout.addWidget(self.result_text)

        self.status_label = QLabel("")
        self.status_label.setObjectName("AIStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        self.operation_combo.currentIndexChanged.connect(self._refresh_preview_and_consent)
        self.input_text.textChanged.connect(self._refresh_preview_and_consent)
        self.target_language.textChanged.connect(self._refresh_preview_and_consent)
        self.consent_check.toggled.connect(self._update_run_state)
        self.paste_button.clicked.connect(self._paste)
        self.clear_button.clicked.connect(self._clear)
        self.manage_key_button.clicked.connect(self._manage_key)
        self.forget_key_button.clicked.connect(self._forget_key)
        self.run_button.clicked.connect(self._run)
        self.copy_result_button.clicked.connect(self._copy_result)

        self._refresh_operations()
        self._update_disclosure()
        self._update_consent_label()
        self._refresh_key_state()
        self._refresh_preview_and_consent()

    # -- view state --------------------------------------------------------
    def _current_spec(self):
        index = self.provider_combo.currentIndex()
        return self.specs[index] if 0 <= index < len(self.specs) else self.specs[0]

    def _refresh_operations(self) -> None:
        spec = self._current_spec()
        self.operation_combo.blockSignals(True)
        self.operation_combo.clear()
        for operation in spec.capabilities.operations():
            self.operation_combo.addItem(AI_OPERATION_LABELS[operation], operation)
        self.operation_combo.blockSignals(False)
        self.target_language.setEnabled(spec.capabilities.translate)

    def _update_disclosure(self) -> None:
        spec = self._current_spec()
        self.disclosure_label.setText(spec.disclosure)
        if spec.capabilities.external_network:
            self.payload_caption.setText(
                "Exact request body to be sent (the API key is sent separately "
                "in the Authorization header and is never shown here):"
            )
        else:
            self.payload_caption.setText("Exact text to be processed locally (no network request):")

    def _update_consent_label(self) -> None:
        spec = self._current_spec()
        if spec.capabilities.external_network:
            self.consent_check.setText(
                f"I consent to sending this exact request body to "
                f"{spec.display_name} once."
            )
        else:
            self.consent_check.setText(
                "I confirm this exact text for one local, offline request."
            )

    def _refresh_key_state(self) -> None:
        spec = self._current_spec()
        if not spec.capabilities.requires_api_key:
            self.key_status.setText("API key: not required for this offline provider.")
            self.manage_key_button.setEnabled(False)
            self.forget_key_button.setEnabled(False)
            return
        self.manage_key_button.setEnabled(True)
        self.forget_key_button.setEnabled(True)
        store = getattr(self.assistant, "secret_store", None)
        available = bool(store and hasattr(store, "available") and store.available())
        if not available:
            self.key_status.setText(
                "Secret Service: not available. External AI cannot be used; "
                "no plaintext API-key fallback exists."
            )
        elif self.assistant.has_api_key(spec.id):
            self.key_status.setText(
                "API key: stored in Secret Service (not shown; not in config.json or backups)."
            )
        else:
            self.key_status.setText(
                "API key: not stored. Use Manage API key… before an external request."
            )

    def _build_request(self, *, validate: bool = False) -> AIRequest:
        operation = self.operation_combo.currentData() or ""
        request = AIRequest(
            operation=str(operation),
            text=self.input_text.toPlainText(),
            target_language=self.target_language.text(),
        )
        if validate:
            request.validate(self._current_spec())
        return request

    def _refresh_preview_and_consent(self) -> None:
        self.consent_check.blockSignals(True)
        self.consent_check.setChecked(False)
        self.consent_check.blockSignals(False)
        self.result_text.clear()
        self.copy_result_button.setEnabled(False)
        self.status_label.clear()
        spec = self._current_spec()
        request = self._build_request(validate=False)
        try:
            preview = self.assistant.preview_payload(spec.id, request)
        except AIError as exc:  # pragma: no cover - assistant already returns safe text
            preview = str(exc)
        self.preview_text.setPlainText(preview)
        self._update_run_state()

    def _update_run_state(self) -> None:
        spec = self._current_spec()
        operation = self.operation_combo.currentData()
        ready = (
            bool(operation)
            and bool(self.input_text.toPlainText().strip())
            and self.consent_check.isChecked()
        )
        if operation == AIOperation.TRANSLATE:
            ready = ready and bool(self.target_language.text().strip())
        if spec.capabilities.requires_api_key:
            store = getattr(self.assistant, "secret_store", None)
            available = bool(store and hasattr(store, "available") and store.available())
            ready = ready and available and self.assistant.has_api_key(spec.id)
        self.run_button.setEnabled(bool(ready))

    # -- actions -----------------------------------------------------------
    def _on_provider_changed(self) -> None:
        spec = self._current_spec()
        self.settings.ai_provider = spec.id
        if self.on_change:
            self.on_change()
        self._refresh_operations()
        self._update_disclosure()
        self._update_consent_label()
        self._refresh_key_state()
        self._refresh_preview_and_consent()

    def _run(self) -> None:
        spec = self._current_spec()
        try:
            request = self._build_request(validate=True)
            consent = AIConsent(
                provider_id=spec.id,
                fingerprint=request.fingerprint(spec),
                confirmed=self.consent_check.isChecked(),
            )
            result = self.assistant.run(spec.id, request, consent)
        except AIError as exc:
            self.status_label.setText(str(exc))
            return
        self.result_text.setPlainText(result.text)
        self.copy_result_button.setEnabled(bool(result.text))
        message = "Request completed."
        if result.warnings:
            message += " " + " ".join(result.warnings)
        self.status_label.setText(message)
        self.consent_check.blockSignals(True)
        self.consent_check.setChecked(False)
        self.consent_check.blockSignals(False)
        self._update_run_state()

    def _manage_key(self) -> None:
        spec = self._current_spec()
        if not spec.capabilities.requires_api_key:
            return
        dialog = AIKeyDialog(self.assistant, spec.id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._refresh_key_state()
            self._update_run_state()

    def _forget_key(self) -> None:
        spec = self._current_spec()
        if not spec.capabilities.requires_api_key:
            return
        answer = QMessageBox.question(
            self, "Forget API key",
            "Remove the stored API key from the Secret Service?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        removed = self.assistant.delete_api_key(spec.id)
        self.status_label.setText("API key removed." if removed else "No API key was removed.")
        self._refresh_key_state()
        self._update_run_state()

    def _paste(self) -> None:
        text = QApplication.clipboard().text()
        if text:
            self.input_text.setPlainText(text)

    def _clear(self) -> None:
        self.input_text.clear()
        self.result_text.clear()
        self.preview_text.clear()
        self.consent_check.setChecked(False)
        self.status_label.clear()
        self.copy_result_button.setEnabled(False)
        self._update_run_state()

    def _copy_result(self) -> None:
        QApplication.clipboard().setText(self.result_text.toPlainText())
        self.status_label.setText("Result copied to clipboard; paste it yourself.")

    def done(self, result: int) -> None:
        # Persist only non-secret preferences. Prompts/results are cleared.
        spec = self._current_spec()
        self.settings.ai_provider = spec.id
        self.settings.ai_target_language = (
            self.target_language.text().replace("\x00", "").strip()[:64]
        )
        if self.on_change:
            self.on_change()
        self.input_text.clear()
        self.preview_text.clear()
        self.result_text.clear()
        super().done(result)

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()
