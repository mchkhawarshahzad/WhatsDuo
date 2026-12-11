"""Message template manager — copy to clipboard only, never injects into a chat."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from ..core.templates import TemplateStore


class TemplateEditDialog(QDialog):
    def __init__(self, title: str = "", body: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Message template")
        self.setMinimumWidth(420)
        self.title_edit = QLineEdit(title)
        self.title_edit.setPlaceholderText("Short name, e.g. 'Out of office'")
        self.body_edit = QPlainTextEdit(body)
        self.body_edit.setPlaceholderText("Text to copy into the clipboard…")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Title"))
        layout.addWidget(self.title_edit)
        layout.addWidget(QLabel("Message"))
        layout.addWidget(self.body_edit, 1)
        layout.addWidget(buttons)

    def _accept(self) -> None:
        if not self.title_edit.text().strip() or not self.body_edit.toPlainText().strip():
            QMessageBox.warning(self, "Template", "Both a title and a message are required.")
            return
        self.accept()

    def values(self) -> tuple[str, str]:
        return self.title_edit.text().strip(), self.body_edit.toPlainText().strip()


class TemplatesDialog(QDialog):
    """Real CRUD + clipboard copy. No fake 'insert into chat' button."""

    def __init__(
        self,
        store: TemplateStore,
        on_change: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.on_change = on_change
        self.setWindowTitle("Message templates")
        self.resize(520, 420)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter templates…")
        self.search.textChanged.connect(self.refresh)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _item: self._copy_selected())

        add = QPushButton("Add")
        add.clicked.connect(self._add)
        edit = QPushButton("Edit")
        edit.clicked.connect(self._edit)
        delete = QPushButton("Delete")
        delete.clicked.connect(self._delete)
        copy = QPushButton("Copy to clipboard")
        copy.clicked.connect(self._copy_selected)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)

        row = QHBoxLayout()
        for button in (add, edit, delete, copy):
            row.addWidget(button)
        row.addStretch()
        row.addWidget(close)

        note = QLabel(
            "Templates are copied to the clipboard — paste them into the chat yourself. "
            "WhatsApp Web exposes no supported compose-box API, so WhatsDuo never "
            "injects text into a conversation."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        self.status = QLabel("")
        self.status.setObjectName("StatusLabel")

        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.list, 1)
        layout.addWidget(note)
        layout.addWidget(self.status)
        layout.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        for template in self.store.search(self.search.text()):
            preview = " ".join(template.body.split())[:70]
            item = QListWidgetItem(f"{template.title}\n    {preview}")
            item.setData(Qt.ItemDataRole.UserRole, template.id)
            self.list.addItem(item)

    def _selected(self):
        row = self.list.currentRow()
        items = self.store.search(self.search.text())
        return items[row] if 0 <= row < len(items) else None

    def _add(self) -> None:
        dialog = TemplateEditDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            title, body = dialog.values()
            try:
                self.store.add(title, body)
            except ValueError as exc:
                QMessageBox.warning(self, "Template", str(exc))
                return
            self.on_change()
            self.refresh()

    def _edit(self) -> None:
        template = self._selected()
        if template is None:
            return
        dialog = TemplateEditDialog(template.title, template.body, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            title, body = dialog.values()
            self.store.update(template.id, title=title, body=body)
            self.on_change()
            self.refresh()

    def _delete(self) -> None:
        template = self._selected()
        if template is None:
            return
        self.store.remove(template.id)
        self.on_change()
        self.refresh()

    def _copy_selected(self) -> None:
        template = self._selected()
        if template is None:
            self.status.setText("Select a template first.")
            return
        clipboard = QApplication.clipboard()
        if clipboard is None:
            self.status.setText("No clipboard available on this platform.")
            return
        clipboard.setText(template.body)
        self.status.setText(f"Copied “{template.title}” to the clipboard.")
