"""Local manager for signed declarative plugin and theme packages.

There is no network marketplace and no executable plugin code. Installation is
from a local signed file (or bundled signed examples); enabling requires an
explicit checkbox for every declared permission.
"""

from __future__ import annotations

import json
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGroupBox,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from ..core.ecosystem import PluginManager, decode_bundled_package
from ..desktop.theme import ThemeManager
from ..ecosystem.keys import EXAMPLE_PLUGIN_PACKAGES

DISCLOSURE = (
    "Plugins are signed declarative data packages, not executable code. They "
    "cannot read chats, cookies, Chromium profiles, session directories or "
    "Secret Service keys. Only three permissions exist: ui.panel adds a "
    "read-only plain-text panel in the top navigation bar, notifications.count "
    "receives a count only, and theme.tokens overrides bounded colour tokens. "
    "Every permission must be granted explicitly before a package is enabled."
)


class PluginDialog(QDialog):
    def __init__(
        self,
        manager: PluginManager,
        theme: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.manager = manager
        self.theme = theme
        self.permission_boxes: dict[str, QCheckBox] = {}
        self.setWindowTitle("Plugins & signed themes")
        self.resize(680, 520)

        intro = QLabel(DISCLOSURE)
        intro.setWordWrap(True)
        intro.setObjectName("Hint")

        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show_selected)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("Select a signed package to inspect its manifest.")

        self.permission_group = QGroupBox("Permissions (explicit consent)")
        self.permission_layout = QVBoxLayout(self.permission_group)

        install = QPushButton("Install signed package…")
        install.clicked.connect(self._install_file)
        examples = QPushButton("Install bundled examples")
        examples.clicked.connect(self._install_examples)
        enable = QPushButton("Enable selected")
        enable.clicked.connect(self._enable)
        disable = QPushButton("Disable selected")
        disable.clicked.connect(self._disable)
        remove = QPushButton("Remove selected")
        remove.clicked.connect(self._remove)
        apply_theme = QPushButton("Apply as theme")
        apply_theme.clicked.connect(self._apply_theme)
        restore = QPushButton("Restore default theme")
        restore.clicked.connect(self._restore_theme)

        top = QHBoxLayout()
        top.addWidget(install)
        top.addWidget(examples)
        top.addStretch()
        actions = QHBoxLayout()
        for button in (enable, disable, remove, apply_theme, restore):
            actions.addWidget(button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.details, 1)
        layout.addWidget(self.permission_group)
        layout.addLayout(actions)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self) -> None:
        selected = self._selected_id()
        self.list.blockSignals(True)
        self.list.clear()
        ids: list[str] = []
        for record in self.manager.records():
            state = "enabled" if record.enabled else "disabled"
            item = QListWidgetItem(f"{record.name} v{record.version} · {record.kind} · {state}")
            item.setData(Qt.ItemDataRole.UserRole, record.id)
            self.list.addItem(item)
            ids.append(record.id)
        self.list.blockSignals(False)
        row = ids.index(selected) if selected in ids else (0 if ids else -1)
        if row >= 0:
            self.list.setCurrentRow(row)
        self._show_selected()

    def _selected_id(self) -> str | None:
        item = self.list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _record(self, plugin_id: str) -> Any | None:
        return next(
            (record for record in self.manager.records() if record.id == plugin_id),
            None,
        )

    def _show_selected(self, *_args: object) -> None:
        while self.permission_layout.count():
            item = self.permission_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        self.permission_boxes = {}
        plugin_id = self._selected_id()
        record = self._record(plugin_id) if plugin_id else None
        if record is None:
            self.details.setPlainText("No package selected.")
            return
        self.details.setPlainText(json.dumps(record.to_dict(), indent=2, sort_keys=True))
        for permission in record.permissions:
            box = QCheckBox(permission)
            box.setChecked(permission in record.granted_permissions)
            self.permission_boxes[permission] = box
            self.permission_layout.addWidget(box)

    def _granted(self) -> list[str]:
        return [name for name, box in self.permission_boxes.items() if box.isChecked()]

    def _warn(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    def _install_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Install signed package", "", "WhatsDuo package (*.wdplugin)"
        )
        if not path:
            return
        try:
            self.manager.install(path)
        except Exception as exc:
            self._warn("Install package", f"The package was rejected: {exc}")
            return
        self.refresh()

    def _install_examples(self) -> None:
        packages = [decode_bundled_package(value) for value in EXAMPLE_PLUGIN_PACKAGES]
        try:
            installed = self.manager.install_bundled_examples(packages)
        except Exception as exc:
            self._warn("Bundled examples", f"The examples were rejected: {exc}")
            return
        if not installed:
            self._warn("Bundled examples", "Both signed examples are already installed.")
        self.refresh()

    def _enable(self) -> None:
        plugin_id = self._selected_id()
        record = self._record(plugin_id) if plugin_id else None
        if record is None:
            return
        granted = self._granted()
        missing = set(record.permissions) - set(granted)
        if missing:
            self._warn(
                "Permission consent",
                "Grant every declared permission explicitly: " + ", ".join(sorted(missing)),
            )
            return
        try:
            self.manager.enable(record.id, granted)
        except Exception as exc:
            self._warn("Enable package", str(exc))
        self.refresh()

    def _disable(self) -> None:
        plugin_id = self._selected_id()
        if not plugin_id:
            return
        try:
            self.manager.disable(plugin_id)
        except Exception as exc:
            self._warn("Disable package", str(exc))
        self.refresh()

    def _remove(self) -> None:
        plugin_id = self._selected_id()
        if not plugin_id:
            return
        self.manager.remove(plugin_id)
        self.refresh()

    def _apply_theme(self) -> None:
        plugin_id = self._selected_id()
        record = self._record(plugin_id) if plugin_id else None
        if record is None or record.kind != "theme":
            self._warn("Apply theme", "Select a signed theme package first.")
            return
        if not record.enabled or "theme.tokens" not in record.granted_permissions:
            self._warn("Apply theme", "Enable the theme and grant theme.tokens first.")
            return
        try:
            tokens = self.manager.set_active_theme(record.id)
            if self.theme is not None:
                self.theme.apply_custom(tokens)
        except Exception as exc:
            self._warn("Apply theme", str(exc))
        self.refresh()

    def _restore_theme(self) -> None:
        self.manager.clear_theme()
        if self.theme is not None:
            self.theme.apply()
        self.refresh()
