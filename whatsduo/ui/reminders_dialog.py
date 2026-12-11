"""Local account reminders dialog.

Reminders are app-level and attached to an account — they are NOT WhatsApp
conversation reminders, because WhatsApp Web exposes no chat metadata.
"""

from __future__ import annotations

import datetime as dt
from typing import Callable

from PyQt6.QtCore import QDateTime, Qt
from PyQt6.QtWidgets import (
    QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from ..core.reminders import ReminderStore

REPEAT_CHOICES = (
    ("Once", 0),
    ("Every 15 minutes", 15),
    ("Hourly", 60),
    ("Daily", 1440),
    ("Weekly", 10080),
)


class ReminderEditDialog(QDialog):
    def __init__(self, accounts: list[object], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New account reminder")
        self.setMinimumWidth(400)
        self.account_combo = QComboBox()
        for account in accounts:
            self.account_combo.addItem(str(getattr(account, "name", "?")), str(getattr(account, "id", "")))
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("e.g. Check the support account")
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("Optional note shown in the notification")
        self.due_edit = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.due_edit.setCalendarPopup(True)
        self.due_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.repeat_combo = QComboBox()
        for label, _minutes in REPEAT_CHOICES:
            self.repeat_combo.addItem(label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Account"))
        layout.addWidget(self.account_combo)
        layout.addWidget(QLabel("Reminder"))
        layout.addWidget(self.title_edit)
        layout.addWidget(QLabel("Note"))
        layout.addWidget(self.note_edit)
        layout.addWidget(QLabel("Due"))
        layout.addWidget(self.due_edit)
        layout.addWidget(QLabel("Repeat"))
        layout.addWidget(self.repeat_combo)
        layout.addWidget(buttons)

    def _accept(self) -> None:
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "Reminder", "Please enter a reminder title.")
            return
        if self.account_combo.currentData() in (None, ""):
            QMessageBox.warning(self, "Reminder", "Create an account first.")
            return
        self.accept()

    def values(self) -> dict[str, object]:
        return {
            "account_id": str(self.account_combo.currentData()),
            "title": self.title_edit.text().strip(),
            "note": self.note_edit.text().strip(),
            "due_ts": self.due_edit.dateTime().toSecsSinceEpoch(),
            "repeat_minutes": REPEAT_CHOICES[self.repeat_combo.currentIndex()][1],
        }


class RemindersDialog(QDialog):
    def __init__(
        self,
        store: ReminderStore,
        accounts: list[object],
        on_change: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.accounts = accounts
        self.on_change = on_change
        self.setWindowTitle("Account reminders")
        self.resize(560, 400)

        self.list = QListWidget()
        add = QPushButton("Add")
        add.clicked.connect(self._add)
        delete = QPushButton("Delete")
        delete.clicked.connect(self._delete)
        done = QPushButton("Mark done")
        done.clicked.connect(self._mark_done)
        clear_done = QPushButton("Clear done")
        clear_done.clicked.connect(self._clear_done)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)

        row = QHBoxLayout()
        for button in (add, delete, done, clear_done):
            row.addWidget(button)
        row.addStretch()
        row.addWidget(close)

        note = QLabel(
            "These are local reminders for an account. They are not attached to a "
            "WhatsApp conversation: WhatsApp Web does not expose chat metadata or a "
            "reminder API. A due reminder shows a native notification that opens the account."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")

        layout = QVBoxLayout(self)
        layout.addWidget(self.list, 1)
        layout.addWidget(note)
        layout.addLayout(row)
        self.refresh()

    def _account_name(self, account_id: str) -> str:
        for account in self.accounts:
            if str(getattr(account, "id", "")) == account_id:
                return str(getattr(account, "name", "?"))
        return "Removed account"

    def refresh(self) -> None:
        self.list.clear()
        for reminder in sorted(self.store.records, key=lambda r: r.due_ts):
            when = dt.datetime.fromtimestamp(reminder.due_ts).strftime("%Y-%m-%d %H:%M")
            state = "done" if reminder.done else ("repeats" if reminder.repeat_minutes else "pending")
            text = (
                f"{when}  [{self._account_name(reminder.account_id)}]  {reminder.title}  ({state})"
            )
            if reminder.note:
                text += f"\n    {reminder.note}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, reminder.id)
            self.list.addItem(item)

    def _selected(self):
        row = self.list.currentRow()
        ordered = sorted(self.store.records, key=lambda r: r.due_ts)
        return ordered[row] if 0 <= row < len(ordered) else None

    def _add(self) -> None:
        dialog = ReminderEditDialog(self.accounts, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.store.add(**dialog.values())  # type: ignore[arg-type]
            except ValueError as exc:
                QMessageBox.warning(self, "Reminder", str(exc))
                return
            self.on_change()
            self.refresh()

    def _delete(self) -> None:
        reminder = self._selected()
        if reminder:
            self.store.remove(reminder.id)
            self.on_change()
            self.refresh()

    def _mark_done(self) -> None:
        reminder = self._selected()
        if reminder:
            self.store.update(reminder.id, done=True)
            self.on_change()
            self.refresh()

    def _clear_done(self) -> None:
        self.store.clear_done()
        self.on_change()
        self.refresh()
