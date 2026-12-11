"""Application lock overlay: hides all session content until a PIN is entered."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QLineEdit, QPushButton, QVBoxLayout


class LockOverlay(QFrame):
    unlocked = pyqtSignal()

    def __init__(self, verify: Callable[[str], bool], parent=None) -> None:
        super().__init__(parent)
        self.verify = verify
        self.setObjectName("LockOverlay")
        self.setStyleSheet(
            "#LockOverlay { background-color: #0b141a; }"
            "QLabel { color: #e9edef; font-size: 16px; }"
            "#Error { color: #f15c6d; font-size: 12px; }"
            "QLineEdit { background: #202c33; color: #e9edef; border: 1px solid #2a3942;"
            " border-radius: 6px; padding: 8px; font-size: 14px; }"
            "QPushButton { background: #00a884; color: #111b21; border-radius: 6px;"
            " padding: 8px; font-weight: bold; }"
        )
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(12)
        title = QLabel("WhatsDuo is locked")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel("Enter your PIN to show conversation content")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color: #8696a0; font-size: 12px;")
        self.input = QLineEdit()
        self.input.setEchoMode(QLineEdit.EchoMode.Password)
        self.input.setMaxLength(128)
        self.input.setFixedWidth(240)
        self.input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.input.returnPressed.connect(self.try_unlock)
        self.error = QLabel("")
        self.error.setObjectName("Error")
        self.error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        button = QPushButton("Unlock")
        button.setFixedWidth(240)
        button.clicked.connect(self.try_unlock)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(self.input)
        layout.addWidget(self.error)
        layout.addWidget(button)

    def reset(self) -> None:
        self.input.clear()
        self.error.clear()
        self.input.setFocus()

    def try_unlock(self) -> None:
        pin = self.input.text()
        if self.verify(pin):
            self.input.clear()
            self.error.clear()
            self.unlocked.emit()
        else:
            self.error.setText("Incorrect PIN")
            self.input.selectAll()
            self.input.setFocus()
