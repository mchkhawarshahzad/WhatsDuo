"""In-page find bar backed by QWebEngineView.findText (no DOM injection)."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget


class FindBar(QWidget):
    """A small, animation-free search strip for the currently rendered page."""

    findRequested = pyqtSignal(str, bool, bool)  # text, forward, case-sensitive
    closed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FindBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)

        layout.addWidget(QLabel("Find in page"))
        self.input = QLineEdit()
        self.input.setPlaceholderText("Search the rendered page…")
        self.input.setClearButtonEnabled(True)
        self.input.returnPressed.connect(self.find_next)
        self.input.textChanged.connect(lambda _text: self.find_next())
        layout.addWidget(self.input, 1)

        self.case_box = QCheckBox("Match case")
        self.case_box.stateChanged.connect(lambda _state: self.find_next())
        layout.addWidget(self.case_box)

        previous = QPushButton("‹ Previous")
        previous.clicked.connect(self.find_previous)
        next_button = QPushButton("Next ›")
        next_button.clicked.connect(self.find_next)
        layout.addWidget(previous)
        layout.addWidget(next_button)

        self.status = QLabel("")
        self.status.setObjectName("StatusLabel")
        self.status.setMinimumWidth(90)
        layout.addWidget(self.status)

        close = QPushButton("✕")
        close.setFixedWidth(28)
        close.setToolTip("Close find bar (Esc)")
        close.clicked.connect(self.close_bar)
        layout.addWidget(close)

        self.setStyleSheet(
            "#FindBar { border-bottom: 1px solid palette(mid); }"
            "QPushButton { padding: 4px 8px; }"
        )
        # Works even when the QLineEdit (rather than this widget) has focus.
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(self.close_bar)

    def show_focus(self) -> None:
        self.show()
        self.input.setFocus()
        self.input.selectAll()

    def find_next(self) -> None:
        self._search(True)

    def find_previous(self) -> None:
        self._search(False)

    def _search(self, forward: bool) -> None:
        text = self.input.text()
        if not text:
            self.status.setText("")
            self.findRequested.emit("", forward, self.case_box.isChecked())
            return
        self.status.setText("Searching…")
        self.findRequested.emit(text, forward, self.case_box.isChecked())

    def set_match_state(self, found: bool | None) -> None:
        if found is None:
            self.status.setText("")
        elif found:
            self.status.setText("Match found")
        else:
            self.status.setText("No match")

    def close_bar(self) -> None:
        self.input.clear()
        self.hide()
        self.closed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        if event.key() == Qt.Key.Key_Return and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.find_previous()
            return
        super().keyPressEvent(event)
