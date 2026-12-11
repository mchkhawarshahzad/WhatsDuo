"""A real second window for one account (multi-window / mini-chat support)."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QMainWindow


class DetachedWindow(QMainWindow):
    """Owns a ChatSession widget temporarily; returns it on close."""

    returning = pyqtSignal(object, str)  # widget, account_id

    def __init__(
        self,
        widget,
        account_id: str,
        account_name: str,
        icon: QIcon,
        *,
        mini: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.account_id = account_id
        self.widget = widget
        self.setWindowTitle(f"WhatsDuo — {account_name}")
        self.setWindowIcon(icon)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.resize(420, 640) if mini else self.resize(1024, 720)

        view_menu = self.menuBar().addMenu("Window")
        self.on_top_action = QAction("Always on top", self)
        self.on_top_action.setCheckable(True)
        self.on_top_action.setChecked(mini)
        self.on_top_action.triggered.connect(self.set_always_on_top)
        view_menu.addAction(self.on_top_action)
        return_action = QAction("Return to main window", self)
        return_action.triggered.connect(self.close)
        view_menu.addAction(return_action)

        self.setCentralWidget(widget)
        self.set_always_on_top(mini)
        self.show()

    def set_always_on_top(self, enabled: bool) -> None:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(enabled))
        self.on_top_action.setChecked(bool(enabled))
        self.show()

    def closeEvent(self, event) -> None:
        widget = self.takeCentralWidget()
        if widget is not None:
            widget.setParent(None)
            self.returning.emit(widget, self.account_id)
        event.accept()
