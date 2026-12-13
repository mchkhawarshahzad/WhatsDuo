"""Reusable, token-themed widgets for the Phase 6 command centre."""

from __future__ import annotations

import datetime as dt
from typing import Any, Iterable

from PyQt6.QtCore import QPropertyAnimation, QAbstractAnimation, Qt
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel, QLayout,
    QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)


class Card(QFrame):
    """A consistent surface with spacing used by every Phase 6 panel."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Phase6Card")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)
        if title:
            layout.addWidget(Heading(title))
        self.body = layout

    def add(self, widget: QWidget | QLayout) -> None:
        if isinstance(widget, QLayout):
            self.body.addLayout(widget)
        else:
            self.body.addWidget(widget)


class Heading(QLabel):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Phase6Heading")
        self.setWordWrap(True)


class MutedLabel(QLabel):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Phase6Muted")
        self.setWordWrap(True)


class StatusPill(QLabel):
    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Phase6Status")
        self.set_state("neutral", text)

    def set_state(self, state: str, text: str | None = None) -> None:
        if text is not None:
            self.setText(text)
        self.setProperty("phase6State", state)
        self.style().unpolish(self)
        self.style().polish(self)


class PanelScrollArea(QScrollArea):
    """A resizable scroll area that keeps the inner panel directly reachable.

    Dense Command Center/Preferences tabs used to be compressed by the dialog
    height, which clipped form rows and made lower controls overlap. Wrapping
    each tab in this area lets Qt show scrollbars instead of squeezing a layout
    below its usable size. ``panel`` is kept so dialogs and tests can call the
    real widget's methods without reaching through QScrollArea internals.
    """

    def __init__(
        self,
        panel: QWidget,
        *,
        minimum_width: int = 900,
        maximum_width: int = 1400,
        minimum_height: int = 320,
        maximum_height: int = 1600,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.panel = panel
        self.setObjectName("Phase6ScrollArea")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        panel.setSizePolicy(
            QSizePolicy.Policy.MinimumExpanding,
            QSizePolicy.Policy.MinimumExpanding,
        )
        # Use the panel's preferred size as a floor so Qt scrolls instead of
        # compressing rows. Caps keep an unusually large report preview from
        # creating an effectively endless scroll region.
        hint = panel.sizeHint()
        if hint.width() > 0 and hint.height() > 0:
            width = min(max(hint.width(), minimum_width), maximum_width)
            height = min(max(hint.height(), minimum_height), maximum_height)
            panel.setMinimumSize(
                max(panel.minimumWidth(), width),
                max(panel.minimumHeight(), height),
            )
        self.setWidget(panel)


def add_scrollable_tab(
    tabs: Any,
    panel: QWidget,
    label: str,
    **kwargs: Any,
) -> int:
    """Add one panel as a scrollable tab and return its tab index."""
    return int(tabs.addTab(PanelScrollArea(panel, **kwargs), label))


class EmptyState(QFrame):
    def __init__(self, title: str, detail: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Phase6Empty")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(5)
        heading = Heading(title)
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        if detail:
            note = MutedLabel(detail)
            note.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(note)


def fade_in(widget: QWidget, duration_ms: int = 110) -> None:
    """Subtle, lightweight dialog transition; safely skipped without a QApp."""
    if QApplication.instance() is None:
        return
    try:
        animation = QPropertyAnimation(widget, b"windowOpacity", widget)
        animation.setDuration(duration_ms)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDirection(QAbstractAnimation.Direction.Forward)
        animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        widget._phase6_fade = animation  # keep a reference until it finishes
    except (RuntimeError, TypeError):
        pass


def format_bytes(value: Any) -> str:
    amount = float(max(0, int(value or 0)))
    for unit in ("B", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{int(amount)} B" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} GB"


def format_timestamp(value: Any) -> str:
    try:
        if isinstance(value, str):
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        return dt.datetime.fromtimestamp(float(value), dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError, OSError, OverflowError):
        return "—"


def fill_table(
    table: QTableWidget,
    headers: Iterable[str],
    rows: Iterable[Iterable[Any]],
    *,
    stretch_column: int | None = None,
) -> None:
    headers = list(headers)
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setRowCount(0)
    for row_index, row in enumerate(rows):
        table.insertRow(row_index)
        for column_index, value in enumerate(row):
            item = QTableWidgetItem("" if value is None else str(value))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row_index, column_index, item)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    header = table.horizontalHeader()
    if stretch_column is not None and 0 <= stretch_column < len(headers):
        header.setSectionResizeMode(stretch_column, QHeaderView.ResizeMode.Stretch)
    else:
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)


def button_row(*widgets: QWidget) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(7)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch(1)
    return layout
