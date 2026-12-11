"""Security & backup centre: encrypted backups, secure wipe, permission audit.

All controls here are functional. The dialog never sees WhatsApp message
content, never stores a passphrase, and never claims that QtWebEngine session
cookies are encrypted on disk.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ..core.backup import BACKUP_SUFFIX, BackupError, MIN_PASSPHRASE_LENGTH, inspect_backup
from ..core.models import AppConfig
from ..core.permissions import DECISIONS, FEATURE_LABELS
from ..core.security import SecretStore

BACKUP_FILTER = f"WhatsDuo encrypted backup (*{BACKUP_SUFFIX})"


class PassphraseDialog(QDialog):
    """Ask for a passphrase once, or twice with confirmation for export."""

    def __init__(self, *, confirm: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.confirm = confirm
        self.setWindowTitle("Backup passphrase")
        self.setMinimumWidth(380)

        self.first = QLineEdit()
        self.first.setEchoMode(QLineEdit.EchoMode.Password)
        self.first.setPlaceholderText(f"At least {MIN_PASSPHRASE_LENGTH} characters")
        self.second = QLineEdit()
        self.second.setEchoMode(QLineEdit.EchoMode.Password)
        self.second.setPlaceholderText("Repeat passphrase")
        self.show_box = QCheckBox("Show passphrase")
        self.show_box.stateChanged.connect(self._toggle_echo)
        self.error = QLabel("")
        self.error.setObjectName("StatusLabel")
        self.error.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Passphrase (never stored on disk)"))
        layout.addWidget(self.first)
        if confirm:
            layout.addWidget(QLabel("Confirm passphrase"))
            layout.addWidget(self.second)
        layout.addWidget(self.show_box)
        layout.addWidget(self.error)
        layout.addWidget(buttons)

    def _toggle_echo(self, _state: int) -> None:
        mode = QLineEdit.EchoMode.Normal if self.show_box.isChecked() else QLineEdit.EchoMode.Password
        self.first.setEchoMode(mode)
        self.second.setEchoMode(mode)

    def _accept(self) -> None:
        value = self.passphrase()
        if len(value) < MIN_PASSPHRASE_LENGTH:
            self.error.setText(f"Use at least {MIN_PASSPHRASE_LENGTH} characters.")
            return
        if self.confirm and value != self.second.text():
            self.error.setText("The passphrases do not match.")
            return
        self.accept()

    def passphrase(self) -> str:
        return self.first.text()


class SecurityDialog(QDialog):
    """Backup/restore, secure wipe, telemetry policy and permission audit."""

    def __init__(
        self,
        config: AppConfig,
        store: Any,
        registry: Any,
        *,
        on_create_backup: Callable[[Path, str], dict[str, Any]],
        on_restore_backup: Callable[[Path, str], dict[str, Any]],
        on_secure_clear_data: Callable[[], dict[str, Any]],
        on_permission_change: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.store = store
        self.registry = registry
        self.on_create_backup = on_create_backup
        self.on_restore_backup = on_restore_backup
        self.on_secure_clear_data = on_secure_clear_data
        self.on_permission_change = on_permission_change
        self.setWindowTitle("Security & backup")
        self.resize(680, 560)

        tabs = QTabWidget()
        tabs.addTab(self._backup_tab(), "Backup & restore")
        tabs.addTab(self._privacy_tab(), "Privacy & permissions")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

    # -- backup tab --------------------------------------------------------
    def _backup_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        scope = QLabel(
            "An encrypted backup contains WhatsDuo configuration only: accounts, "
            "settings, templates, local reminders, notification history and the "
            "PBKDF2 PIN verifier. It does NOT contain WhatsApp conversations, "
            "Chromium session cookies, profile directories or downloaded files. "
            "Restoring replaces the current configuration; QR pairing may be "
            "required again."
        )
        scope.setWordWrap(True)
        scope.setObjectName("Hint")
        layout.addWidget(scope)

        create = QPushButton("Create encrypted backup…")
        create.clicked.connect(self._create_backup)
        restore = QPushButton("Restore from backup…")
        restore.clicked.connect(self._restore_backup)
        wipe = QPushButton("Securely wipe caches and session data…")
        wipe.setObjectName("DangerButton")
        wipe.clicked.connect(self._secure_wipe)
        for button in (create, restore, wipe):
            layout.addWidget(button)

        self.security_status = QLabel("")
        self.security_status.setObjectName("SecurityStatus")
        self.security_status.setWordWrap(True)
        layout.addWidget(self.security_status)

        warning = QLabel(
            "Secure wipe clears QtWebEngine caches/cookies, releases all sessions, "
            "then overwrites residual profile files with random data before "
            "deletion. This is best effort only: SSD wear levelling, snapshots "
            "and copy-on-write filesystems can retain old blocks. Use full-disk "
            "encryption for guaranteed at-rest protection. You will need to scan "
            "the QR code for every account again."
        )
        warning.setWordWrap(True)
        warning.setObjectName("Hint")
        layout.addWidget(warning)
        layout.addStretch()
        return widget

    def _set_status(self, text: str) -> None:
        self.security_status.setText(text)

    @staticmethod
    def _ensure_suffix(path: Path) -> Path:
        return path if str(path).endswith(BACKUP_SUFFIX) else Path(str(path) + BACKUP_SUFFIX)

    def _create_backup(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Create encrypted backup", f"whatsduo-backup{BACKUP_SUFFIX}", BACKUP_FILTER
        )
        if not chosen:
            return
        path = self._ensure_suffix(Path(chosen))
        if path.exists() and QMessageBox.question(
            self, "Overwrite backup", f"{path.name} already exists. Overwrite it?"
        ) != QMessageBox.StandardButton.Yes:
            return
        dialog = PassphraseDialog(confirm=True, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            meta = self.on_create_backup(path, dialog.passphrase())
        except Exception as exc:
            QMessageBox.critical(self, "Backup failed", str(exc))
            return
        self._set_status(
            f"Created {path.name} ({meta.get('size', 0)} bytes, AES-256-GCM, "
            f"{meta.get('kdf_iterations', 0)} PBKDF2 iterations)."
        )

    def _restore_backup(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Restore encrypted backup", "", BACKUP_FILTER
        )
        if not chosen:
            return
        path = Path(chosen)
        try:
            meta = inspect_backup(path)
            created = meta.get("created_at")
            when = (
                dt.datetime.fromtimestamp(float(created)).strftime("%Y-%m-%d %H:%M")
                if isinstance(created, (int, float)) else "unknown time"
            )
        except (BackupError, OSError, ValueError, TypeError):
            when = "unknown time"
        answer = QMessageBox.warning(
            self,
            "Restore backup",
            f"Restore the backup created at {when}? This replaces the current "
            "accounts, settings, templates, reminders and notification history. "
            "WhatsApp sessions are not included, so QR pairing may be required.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        dialog = PassphraseDialog(confirm=False, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.on_restore_backup(path, dialog.passphrase())
        except Exception as exc:
            QMessageBox.critical(self, "Restore failed", str(exc))
            return
        QMessageBox.information(
            self, "Backup restored", "The encrypted configuration was restored."
        )
        self.accept()

    def _secure_wipe(self) -> None:
        answer = QMessageBox.warning(
            self,
            "Secure wipe",
            "This clears all browser caches and cookies, releases every session, "
            "and best-effort overwrites residual profile files. You will be "
            "signed out of every account and must scan the QR code again. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            report = self.on_secure_clear_data()
        except Exception as exc:
            QMessageBox.critical(self, "Secure wipe failed", str(exc))
            return
        errors = report.get("errors") or []
        suffix = f" {len(errors)} issue(s) were logged." if errors else ""
        self._set_status(
            f"Wiped {report.get('accounts', 0)} account profile(s): "
            f"{report.get('overwritten', 0)} file(s) overwritten, "
            f"{report.get('skipped_large', 0)} skipped, "
            f"{report.get('directories', 0)} directories removed.{suffix}"
        )

    # -- privacy / permissions tab ----------------------------------------
    def _privacy_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        telemetry = QLabel(
            "Telemetry policy: disabled by default and not configurable. "
            "WhatsDuo collects no analytics and makes no automatic third-party "
            "requests other than WhatsApp Web and links you explicitly open. "
            "Optional external AI requests occur only after per-request consent "
            "and show the exact request body first."
        )
        telemetry.setWordWrap(True)
        layout.addWidget(telemetry)

        secret = SecretStore()
        status = "available (GNOME Keyring / KDE Wallet)" if secret.available() else "not available"
        secret_label = QLabel(
            f"Secret Service: {status}. No plaintext credential or passphrase "
            "fallback is written to disk. The application PIN is stored only as "
            "a PBKDF2 verifier."
        )
        secret_label.setWordWrap(True)
        layout.addWidget(secret_label)

        self.audit_summary = QLabel("")
        self.audit_summary.setObjectName("PermissionAuditSummary")
        layout.addWidget(self.audit_summary)

        self.audit_table = QTableWidget(0, 3)
        self.audit_table.setObjectName("PermissionAuditTable")
        self.audit_table.setHorizontalHeaderLabels(("Account", "Web feature", "Decision"))
        self.audit_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.audit_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.audit_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.audit_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.audit_table, 1)

        self.revoke_selected = QPushButton("Revoke selected")
        self.revoke_selected.clicked.connect(self._revoke_selected)
        self.revoke_all = QPushButton("Revoke all")
        self.revoke_all.clicked.connect(self._revoke_all)
        self.apply_button = QPushButton("Apply changes")
        self.apply_button.clicked.connect(self._apply_permissions)
        row = QHBoxLayout()
        row.addWidget(self.revoke_selected)
        row.addWidget(self.revoke_all)
        row.addStretch()
        row.addWidget(self.apply_button)
        layout.addLayout(row)

        note = QLabel(
            "These are QtWebEngine web-feature permissions (camera, microphone, "
            "clipboard, location, …), not WhatsApp chat permissions. 'ask' is "
            "the secure default; 'allow' and 'deny' are remembered decisions "
            "that can be revoked here."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        layout.addWidget(note)

        self.audit_combos: dict[tuple[str, str], QComboBox] = {}
        self.audit_row_keys: list[tuple[str, str]] = []
        self._refresh_audit()
        return widget

    def _remembered_rows(self) -> list[tuple[str, str, str, str]]:
        rows: list[tuple[str, str, str, str]] = []
        for account in self.registry.list():
            policy = getattr(account, "permission_policy", {}) or {}
            for feature, decision in sorted(policy.items()):
                if decision in DECISIONS and decision != "ask":
                    rows.append((str(account.id), str(account.name), str(feature), str(decision)))
        return rows

    def _refresh_audit(self) -> None:
        rows = self._remembered_rows()
        self.audit_table.setRowCount(len(rows))
        self.audit_combos.clear()
        self.audit_row_keys.clear()
        for row, (account_id, account_name, feature, decision) in enumerate(rows):
            name_item = QTableWidgetItem(account_name)
            name_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            feature_item = QTableWidgetItem(FEATURE_LABELS.get(feature, feature))
            feature_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.audit_table.setItem(row, 0, name_item)
            self.audit_table.setItem(row, 1, feature_item)
            combo = QComboBox()
            combo.addItems(DECISIONS)
            combo.setCurrentText(decision)
            self.audit_table.setCellWidget(row, 2, combo)
            key = (account_id, feature)
            self.audit_combos[key] = combo
            self.audit_row_keys.append(key)
        self.audit_summary.setText(f"Remembered web-feature decisions: {len(rows)}")
        enabled = bool(rows)
        self.revoke_selected.setEnabled(enabled)
        self.revoke_all.setEnabled(enabled)
        self.apply_button.setEnabled(enabled)

    def _apply_permissions(self) -> None:
        for (account_id, feature), combo in self.audit_combos.items():
            account = self.registry.get(account_id)
            if account is None:
                continue
            decision = combo.currentText()
            if decision == "ask":
                account.permission_policy.pop(feature, None)
            elif decision in DECISIONS:
                account.set_permission(feature, decision)
        if self.on_permission_change is not None:
            self.on_permission_change()
        self._refresh_audit()

    def _revoke_selected(self) -> None:
        rows = {index.row() for index in self.audit_table.selectionModel().selectedRows()}
        for row in rows:
            if 0 <= row < len(self.audit_row_keys):
                self.audit_combos[self.audit_row_keys[row]].setCurrentText("ask")
        self._apply_permissions()

    def _revoke_all(self) -> None:
        for combo in self.audit_combos.values():
            combo.setCurrentText("ask")
        self._apply_permissions()
