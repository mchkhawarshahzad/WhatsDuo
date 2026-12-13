"""Command palette and the tabbed Phase 6 command centre."""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from .data_lifecycle_panel import DataLifecyclePanel
from .health_report_panel import HealthReportPanel
from .config_conformance_panel import ConfigConformancePanel
from .session_integrity_panel import SessionIntegrityPanel
from .phase6_panels import (
    AutomationPanel, NetworkPanel, OverviewPanel, PerformancePanel,
    PrivacyPanel, RecoveryPanel, WorkspacePanel,
)
from .phase6_widgets import (
    Card, Heading, MutedLabel, StatusPill, add_scrollable_tab, button_row,
    fade_in,
)

CATEGORY_ORDER = ("Commands", "Accounts", "Settings", "Tools", "Actions", "General")


class CommandPalette(QDialog):
    """Keyboard-first fuzzy search over the central CommandRegistry.

    The palette owns no command definitions. Future modules register commands
    with the registry; this widget only renders metadata and executes by ID.
    """

    def __init__(
        self,
        registry: Any,
        context_provider: Callable[[], dict[str, Any]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.registry = registry
        self.context_provider = context_provider or (lambda: {})
        self._matches: list[Any] = []
        self.setObjectName("Phase6Palette")
        self.setWindowTitle("Command palette")
        self.setModal(True)
        self.setMinimumWidth(680)
        self.setMinimumHeight(430)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(9)
        title = QHBoxLayout()
        title.addWidget(Heading("Command palette"))
        title.addStretch(1)
        title.addWidget(MutedLabel("↑ ↓ navigate · Enter run · Esc close"))
        layout.addLayout(title)
        self.search = QLineEdit()
        self.search.setObjectName("Phase6Search")
        self.search.setPlaceholderText("Search commands, accounts, settings, tools and actions…")
        self.search.textChanged.connect(self.refresh)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("Phase6List")
        self.list.itemActivated.connect(lambda *_: self.execute_current())
        self.list.itemClicked.connect(lambda *_: self.execute_current())
        layout.addWidget(self.list, 1)
        self.message = StatusPill("Type to search, or browse recent, frequent and context-aware suggestions")
        layout.addWidget(self.message)
        self.refresh()

    def context(self) -> dict[str, Any]:
        try:
            return self.context_provider() or {}
        except Exception:
            return {}

    def refresh(self, *_args: Any) -> None:
        query = self.search.text()
        if query.strip():
            matches = self.registry.search(query, self.context(), limit=60)
        else:
            matches = self.registry.suggestions(self.context(), limit=20)
            if not matches:
                matches = self.registry.search("", self.context(), limit=60)
        self._matches = list(matches)
        self.list.clear()
        if not self._matches:
            self.message.set_state("warn", "No matching available commands")
            return
        categories = sorted(
            {match.command.category for match in self._matches},
            key=lambda name: (CATEGORY_ORDER.index(name) if name in CATEGORY_ORDER else len(CATEGORY_ORDER), name.casefold()),
        )
        first_row = -1
        for category in categories:
            separator = QListWidgetItem(category.upper())
            separator.setFlags(Qt.ItemFlag.NoItemFlags)
            separator.setData(Qt.ItemDataRole.UserRole, None)
            self.list.addItem(separator)
            for match in sorted(
                (item for item in self._matches if item.command.category == category),
                key=lambda item: (-item.score, item.command.name.casefold()),
            ):
                command = match.command
                shortcut = f"    {command.shortcut}" if command.shortcut else ""
                detail = command.description or "No description"
                if match.reason and match.reason != "match":
                    detail += f"  ·  {match.reason}"
                item = QListWidgetItem(f"{command.name}{shortcut}\n    {detail}")
                item.setData(Qt.ItemDataRole.UserRole, command.id)
                self.list.addItem(item)
                if first_row < 0:
                    first_row = self.list.count() - 1
        if first_row >= 0:
            self.list.setCurrentRow(first_row)
        self.message.set_state("info", f"{len(self._matches)} available command(s)")

    def _selectable_row(self, start: int, direction: int) -> int:
        row = start
        for _ in range(self.list.count()):
            row += direction
            if row < 0:
                row = self.list.count() - 1
            elif row >= self.list.count():
                row = 0
            item = self.list.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) is not None:
                return row
        return start

    def eventFilter(self, obj: QWidget, event: QEvent) -> bool:
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.list.setCurrentRow(
                    self._selectable_row(self.list.currentRow(), -1 if key == Qt.Key.Key_Up else 1)
                )
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.execute_current()
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def execute_current(self) -> None:
        item = self.list.currentItem()
        command_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not command_id:
            return
        if self.registry.execute(str(command_id), self.context()):
            self.accept()
        else:
            self.message.set_state("error", self.registry.last_error or "Command is unavailable")

    def showEvent(self, event: QEvent) -> None:
        super().showEvent(event)
        self.search.setFocus()
        fade_in(self)


class SettingsPanel(QWidget):
    def __init__(self, settings: Any, callbacks: dict[str, Callable] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.callbacks = callbacks or {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(Heading("Settings & local state"))
        layout.addWidget(MutedLabel(
            "Phase 6 adds versioned local JSON documents; the existing "
            "schema-v2 config.json remains the source of truth for accounts "
            "and settings. No database or cloud dependency is introduced."
        ))
        card = Card("Current policy")
        form = QFormLayout()
        values = (
            ("Recovery", f"{'on' if getattr(settings, 'recovery_enabled', True) else 'off'} · {getattr(settings, 'recovery_max_retries', 5)} retries · {getattr(settings, 'recovery_interval_seconds', 5)}s"),
            ("Performance", f"{'on' if getattr(settings, 'performance_enabled', True) else 'off'} · sample every {getattr(settings, 'performance_sample_interval_seconds', 60)}s"),
            ("Scheduler", f"{'on' if getattr(settings, 'workspace_scheduler_enabled', True) else 'off'} · check every {getattr(settings, 'workspace_scheduler_interval_seconds', 60)}s"),
            ("Diagnostics", f"timeout {getattr(settings, 'network_diagnostics_timeout_seconds', 5)}s · cache {getattr(settings, 'network_diagnostics_cache_seconds', 30)}s"),
            ("Routing", "enabled" if getattr(settings, "notification_routing_enabled", True) else "disabled"),
            ("Telemetry", "disabled by policy"),
        )
        for key, value in values:
            form.addRow(key, QLabel(str(value)))
        card.add(form)
        layout.addWidget(card)
        files = Card("Versioned local files")
        self.file_list = QListWidget()
        self.file_list.setObjectName("Phase6List")
        paths = self.callbacks.get("state_paths")
        state_paths = paths() if callable(paths) else []
        for name in state_paths:
            self.file_list.addItem(str(name))
        if not state_paths:
            self.file_list.addItem("No Phase 6 state paths supplied")
        files.add(self.file_list)
        layout.addWidget(files, 1)
        layout.addLayout(button_row(
            self._button("Preferences", "open_preferences"),
            self._button("Health report", "open_health"),
            self._button("Data lifecycle", "open_data_lifecycle"),
            self._button("Session integrity", "open_session_integrity"),
            self._button("Config conformance", "open_config_conformance"),
            self._button("Security & backup", "open_security"),
            self._button("Keyboard shortcuts", "open_shortcuts"),
            self._button("User guide", "open_user_guide"),
        ))

    def _button(self, label: str, name: str) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False, key=name: self._callback(key))
        return button

    def _callback(self, name: str) -> None:
        callback = self.callbacks.get(name)
        if callable(callback):
            callback()


class CommandCenterDialog(QDialog):
    """A dedicated home for advanced desktop features and insights."""

    def __init__(self, services: Any, callbacks: dict[str, Any] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.services = services
        raw_callbacks = dict(callbacks or {})
        self.setObjectName("Phase6Dialog")
        self.setWindowTitle("WhatsDuo Command Center")
        # Scrollable tab pages let the dialog fit smaller desktops without
        # squeezing dense forms below their minimum usable height.
        self.setMinimumSize(900, 560)
        self.resize(1120, 720)
        accounts_getter = raw_callbacks.get("accounts")
        if not callable(accounts_getter):
            accounts_getter = lambda: []
        state_getter = raw_callbacks.get("state")
        if not callable(state_getter):
            state_getter = lambda: {}
        workspaces_getter = raw_callbacks.get("workspaces")
        if not callable(workspaces_getter):
            workspaces_getter = lambda: (services.workspaces.list(accounts_getter()) if getattr(services, "workspaces", None) else [])
        settings = raw_callbacks.get("settings")

        def call(name: str, *args: Any) -> None:
            callback = raw_callbacks.get(name)
            if callable(callback):
                callback(*args)

        overview_callbacks = {
            "open_palette": lambda: call("open_palette"),
            "open_workspaces": lambda: self.open_tab("Workspaces"),
            "open_notifications": lambda: call("open_notifications"),
            "open_network": lambda: self.open_tab("Network Intelligence"),
            "open_recovery": lambda: self.open_tab("Session Recovery"),
            "open_performance": lambda: self.open_tab("Performance"),
            "open_automation": lambda: self.open_tab("Automation"),
            "open_health": lambda: self.open_tab("Health Report"),
            "open_data_lifecycle": lambda: self.open_tab("Data Lifecycle"),
            "open_session_integrity": lambda: self.open_tab("Session Integrity"),
            "open_config_conformance": lambda: self.open_tab("Config Conformance"),
            "open_privacy": lambda: self.open_tab("Privacy"),
            "open_preferences": lambda: call("open_preferences"),
        }
        workspace_callbacks = {
            "on_switch": lambda workspace_id: call("on_switch", workspace_id),
            "on_updated": lambda profile: call("on_updated", profile),
            "on_created": lambda profile: call("on_created", profile),
            "on_deleted": lambda profile: call("on_deleted", profile),
            "on_capture": lambda workspace_id: call("on_capture", workspace_id),
        }
        recovery_callbacks = {"settings": settings, "open_preferences": lambda: call("open_preferences")}
        performance_callbacks = {"open_preferences": lambda: call("open_preferences")}
        automation_callbacks = {
            "accounts": accounts_getter,
            "workspaces": workspaces_getter,
            "settings": settings,
            "open_preferences": lambda: call("open_preferences"),
        }
        health_callbacks = {
            "build": raw_callbacks.get("build_health_report"),
            "export_json": raw_callbacks.get("export_health_report_json"),
            "export_markdown": raw_callbacks.get("export_health_report_markdown"),
            "verify": raw_callbacks.get("verify_health_report"),
        }
        data_lifecycle_callbacks = {
            "build": raw_callbacks.get("build_data_lifecycle_report"),
            "apply": raw_callbacks.get("apply_data_lifecycle_retention"),
            "export_json": raw_callbacks.get("export_data_lifecycle_report_json"),
            "export_markdown": raw_callbacks.get("export_data_lifecycle_report_markdown"),
            "verify": raw_callbacks.get("verify_data_lifecycle_report"),
        }
        session_integrity_callbacks = {
            "build": raw_callbacks.get("build_session_integrity_report"),
            "apply": raw_callbacks.get("apply_session_integrity_permissions"),
            "export_json": raw_callbacks.get("export_session_integrity_report_json"),
            "export_markdown": raw_callbacks.get("export_session_integrity_report_markdown"),
            "verify": raw_callbacks.get("verify_session_integrity_report"),
        }
        config_conformance_callbacks = {
            "build": raw_callbacks.get("build_config_conformance_report"),
            "apply": raw_callbacks.get("apply_config_conformance_permissions"),
            "export_json": raw_callbacks.get("export_config_conformance_report_json"),
            "export_markdown": raw_callbacks.get("export_config_conformance_report_markdown"),
            "verify": raw_callbacks.get("verify_config_conformance_report"),
        }
        privacy_callbacks = {
            "open_preferences": lambda: call("open_preferences"),
            "open_security": lambda: call("open_security"),
            "open_notifications": lambda: call("open_notifications"),
            "open_restrictions": lambda: call("open_restrictions"),
        }
        settings_callbacks = {
            "state_paths": raw_callbacks.get("state_paths"),
            "open_preferences": lambda: call("open_preferences"),
            "open_health": lambda: self.open_tab("Health Report"),
            "open_data_lifecycle": lambda: self.open_tab("Data Lifecycle"),
            "open_session_integrity": lambda: self.open_tab("Session Integrity"),
            "open_config_conformance": lambda: self.open_tab("Config Conformance"),
            "open_security": lambda: call("open_security"),
            "open_shortcuts": lambda: call("open_shortcuts"),
            "open_user_guide": lambda: call("open_user_guide"),
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.tab_indices: dict[str, int] = {}
        panels = (
            ("Overview", OverviewPanel(services, overview_callbacks, self)),
            ("Workspaces", WorkspacePanel(getattr(services, "workspaces", None), accounts_getter, workspace_callbacks, self)),
            ("Network Intelligence", NetworkPanel(services, accounts_getter, state_getter, self)),
            ("Session Recovery", RecoveryPanel(services, accounts_getter, recovery_callbacks, self)),
            ("Performance", PerformancePanel(services, performance_callbacks, self)),
            ("Automation", AutomationPanel(services, automation_callbacks, self)),
            ("Health Report", HealthReportPanel(health_callbacks, self)),
            ("Data Lifecycle", DataLifecyclePanel(data_lifecycle_callbacks, self)),
            ("Session Integrity", SessionIntegrityPanel(session_integrity_callbacks, self)),
            ("Config Conformance", ConfigConformancePanel(config_conformance_callbacks, self)),
            ("Privacy", PrivacyPanel(privacy_callbacks, self)),
            ("Settings", SettingsPanel(settings, settings_callbacks, self)),
        )
        for name, panel in panels:
            self.tab_indices[name] = add_scrollable_tab(self.tabs, panel, name)
        layout.addWidget(self.tabs, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def open_tab(self, name: str) -> None:
        index = self.tab_indices.get(name)
        if index is not None:
            self.tabs.setCurrentIndex(index)

    def panel_at(self, index: int) -> QWidget | None:
        """Return the real panel widget for a scrollable tab index."""
        widget = self.tabs.widget(index)
        if widget is None:
            return None
        return getattr(widget, "panel", widget)

    def panel(self, name: str) -> QWidget | None:
        index = self.tab_indices.get(name)
        return self.panel_at(index) if index is not None else None

    def refresh_all(self) -> None:
        for index in range(self.tabs.count()):
            panel = self.panel_at(index)
            if hasattr(panel, "refresh"):
                try:
                    panel.refresh()
                except TypeError:
                    panel.refresh(None)

    def showEvent(self, event: QEvent) -> None:
        super().showEvent(event)
        fade_in(self)
