"""Dedicated Phase 6 panels: workspaces, diagnostics, recovery, performance,
automation and privacy.

These widgets never import MainWindow and never touch WebEngine sessions
directly. They use explicit callbacks and Qt signals, so each panel can be
tested offscreen with small fake services.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PyQt6.QtCore import Qt, QTime
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog,
    QFormLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
    QSizePolicy, QSpinBox, QTabWidget, QTableWidget, QTimeEdit, QVBoxLayout,
    QWidget,
)

from ..core.models import default_shortcuts
from ..core.phase6 import (
    NotificationRule, RecoveryPolicy, ScheduleRule, WorkspaceProfile,
)
from .phase6_widgets import (
    Card, EmptyState, Heading, MutedLabel, StatusPill, add_scrollable_tab,
    button_row, fill_table, format_bytes, format_timestamp,
)

DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
COMMON_TIMEZONES = (
    "local", "UTC", "Asia/Karachi", "Asia/Dubai", "Europe/London",
    "Europe/Berlin", "America/New_York", "America/Los_Angeles",
)


def _item_id(item: QListWidgetItem | None) -> str:
    return str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else ""


def _account_label(accounts: list[Any], account_id: str) -> str:
    for account in accounts:
        if str(getattr(account, "id", "")) == account_id:
            return str(getattr(account, "name", account_id))
    return account_id or "—"


def _valid_timezone(value: str) -> bool:
    if value in ("local", "system", "UTC"):
        return True
    try:
        ZoneInfo(value)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def _shortcut_overrides(text: str) -> dict[str, str]:
    valid = set(default_shortcuts())
    result: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.strip().startswith("#"):
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key not in valid or not value:
            continue
        sequence = QKeySequence(value).toString()
        if sequence:
            result[key] = sequence
    return result


class OverviewPanel(QWidget):
    def __init__(self, services: Any, callbacks: dict[str, Callable] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.services = services
        self.callbacks = callbacks or {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        top = QHBoxLayout()
        self.workspace_status = StatusPill("Workspace: —")
        top.addWidget(Heading("Command Center"))
        top.addStretch(1)
        top.addWidget(self.workspace_status)
        layout.addLayout(top)
        layout.addWidget(MutedLabel(
            "Advanced desktop tools live here and in their dedicated panels. "
            "The messaging view stays uncluttered. Press Ctrl+K anywhere to "
            "search commands, accounts, settings, tools and actions."
        ))
        grid = QHBoxLayout()
        recent_card = Card("Recent commands")
        self.recent = QListWidget()
        self.recent.setObjectName("Phase6List")
        recent_card.add(self.recent)
        frequent_card = Card("Frequent commands")
        self.frequent = QListWidget()
        self.frequent.setObjectName("Phase6List")
        frequent_card.add(self.frequent)
        grid.addWidget(recent_card, 1)
        grid.addWidget(frequent_card, 1)
        layout.addLayout(grid, 1)
        actions = Card("Open a dedicated panel")
        buttons = [
            ("Command palette", "open_palette"),
            ("Workspaces", "open_workspaces"),
            ("Notification centre", "open_notifications"),
            ("Network Intelligence", "open_network"),
            ("Session Recovery", "open_recovery"),
            ("Performance", "open_performance"),
            ("Automation", "open_automation"),
            ("Health report", "open_health"),
            ("Data lifecycle", "open_data_lifecycle"),
            ("Session integrity", "open_session_integrity"),
            ("Config conformance", "open_config_conformance"),
            ("Privacy", "open_privacy"),
            ("Preferences", "open_preferences"),
        ]
        row = QHBoxLayout()
        row.setSpacing(7)
        for label, key in buttons:
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, name=key: self._callback(name))
            row.addWidget(button)
        actions.add(row)
        layout.addWidget(actions)
        self.refresh()

    def _callback(self, name: str) -> None:
        callback = self.callbacks.get(name)
        if callable(callback):
            callback()

    def refresh(self) -> None:
        commands = getattr(self.services, "commands", None)
        self.recent.clear()
        self.frequent.clear()
        if commands is not None:
            for command_id in commands.recent(8):
                command = commands.get(command_id)
                if command:
                    self.recent.addItem(f"{command.name}  ·  {command.category}")
            for command_id in commands.frequent(8):
                command = commands.get(command_id)
                if command:
                    self.frequent.addItem(f"{command.name}  ·  {command.category}")
        if not self.recent.count():
            self.recent.addItem("No commands used yet")
        if not self.frequent.count():
            self.frequent.addItem("No usage history yet")
        workspaces = getattr(self.services, "workspaces", None)
        name = "—"
        if workspaces is not None:
            try:
                name = workspaces.active_profile([]).name
            except Exception:
                name = "—"
        self.workspace_status.set_state("info", f"Workspace: {name}")


class WorkspacePanel(QWidget):
    def __init__(
        self,
        manager: Any,
        accounts_getter: Callable[[], list[Any]],
        callbacks: dict[str, Callable] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.manager = manager
        self.accounts_getter = accounts_getter
        self.callbacks = callbacks or {}
        self.current_id = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(Heading("Workspace profiles"))
        header.addStretch(1)
        self.active_label = StatusPill("Active: —")
        header.addWidget(self.active_label)
        layout.addLayout(header)
        layout.addWidget(MutedLabel(
            "Profiles change which accounts are visible, their order and local "
            "policy. Switching never releases a WebEngine profile or deletes "
            "cookies, cache or authentication data."
        ))
        body = QHBoxLayout()
        left = Card("Saved profiles")
        self.list = QListWidget()
        self.list.setObjectName("Phase6List")
        self.list.currentItemChanged.connect(lambda *_: self.load_selected())
        left.add(self.list)
        left.add(button_row(
            self._button("New", self.create_workspace),
            self._button("Duplicate", self.duplicate_workspace),
            self._button("Rename", self.rename_workspace),
            self._button("Delete", self.delete_workspace),
        ))
        left.add(button_row(
            self._button("Create examples", self.create_examples),
            self._button("Switch to", self.switch_workspace),
        ))
        body.addWidget(left, 1)

        right = Card("Edit selected workspace")
        form = QFormLayout()
        self.name = QLineEdit()
        form.addRow("Name", self.name)
        self.include_all = QCheckBox("Always include new accounts automatically")
        form.addRow("", self.include_all)
        self.account_list = QListWidget()
        self.account_list.setObjectName("Phase6List")
        self.account_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.account_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.account_list.setMinimumHeight(120)
        form.addRow("Selected accounts / order", self.account_list)
        self.mute_list = QListWidget()
        self.mute_list.setObjectName("Phase6List")
        self.mute_list.setMinimumHeight(80)
        form.addRow("Mute in this workspace", self.mute_list)
        self.desktop = QCheckBox("Desktop notifications")
        self.sound = QCheckBox("Notification sounds")
        self.center = QCheckBox("Notification centre")
        policy_row = QHBoxLayout()
        for widget in (self.desktop, self.sound, self.center):
            policy_row.addWidget(widget)
        form.addRow("Notification policy", policy_row)
        self.focus_mode = QComboBox()
        self.focus_mode.addItems(("inherit", "on", "off"))
        self.theme = QComboBox()
        self.theme.addItems(("inherit", "system", "light", "dark"))
        self.startup = QComboBox()
        self.startup.addItems(("inherit", "show", "hide", "minimize"))
        form.addRow("Focus mode", self.focus_mode)
        form.addRow("Theme", self.theme)
        form.addRow("Startup behaviour", self.startup)
        self.preferred_account = QComboBox()
        form.addRow("Preferred active account", self.preferred_account)
        layout_group = QGroupBox("Window layout")
        layout_form = QFormLayout(layout_group)
        self.always_on_top = QCheckBox("Always on top")
        self.navbar_expanded = QCheckBox("Navigation bar expanded")
        self.maximized = QCheckBox("Maximised")
        layout_form.addRow("", self.always_on_top)
        layout_form.addRow("", self.navbar_expanded)
        layout_form.addRow("", self.maximized)
        self.width_spin = QSpinBox(); self.width_spin.setRange(640, 3840)
        self.height_spin = QSpinBox(); self.height_spin.setRange(480, 2160)
        layout_form.addRow("Width", self.width_spin)
        layout_form.addRow("Height", self.height_spin)
        form.addRow(layout_group)
        self.shortcuts = QPlainTextEdit()
        self.shortcuts.setPlaceholderText("One override per line, e.g.\nnext_account = Alt+Down")
        self.shortcuts.setMaximumHeight(72)
        form.addRow("Workspace shortcut overrides", self.shortcuts)
        right.add(form)
        right.add(button_row(
            self._button("Save changes", self.save_workspace),
            self._button("Capture current layout", self.capture_layout),
        ))
        body.addWidget(right, 2)
        layout.addLayout(body, 1)
        self.status = StatusPill("Ready")
        layout.addWidget(self.status)
        self.refresh()

    def _button(self, label: str, callback: Callable) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False: callback())
        return button

    def _callback(self, name: str, *args: Any) -> None:
        callback = self.callbacks.get(name)
        if callable(callback):
            callback(*args)

    def refresh(self, selected_id: str | None = None) -> None:
        accounts = list(self.accounts_getter())
        if hasattr(self.manager, "ensure_new_accounts"):
            self.manager.ensure_new_accounts(accounts)
        profiles = self.manager.list(accounts) if self.manager else []
        active_id = self.manager.active_id() if self.manager else ""
        active = next((p for p in profiles if p.id == active_id), profiles[0] if profiles else None)
        self.active_label.set_state("info", f"Active: {active.name if active else '—'}")
        wanted = selected_id or self.current_id or active_id
        self.list.clear()
        for profile in profiles:
            item = QListWidgetItem(("● " if profile.id == active_id else "  ") + profile.name)
            item.setData(Qt.ItemDataRole.UserRole, profile.id)
            self.list.addItem(item)
        for row in range(self.list.count()):
            if _item_id(self.list.item(row)) == wanted:
                self.list.setCurrentRow(row)
                break
        else:
            if self.list.count():
                self.list.setCurrentRow(0)
        self.load_selected()

    def _current_profile(self) -> WorkspaceProfile | None:
        item = self.list.currentItem()
        if item is None or self.manager is None:
            return None
        return self.manager.get(_item_id(item), list(self.accounts_getter()))

    def load_selected(self) -> None:
        profile = self._current_profile()
        accounts = list(self.accounts_getter())
        self.current_id = profile.id if profile else ""
        self.name.setText(profile.name if profile else "")
        self.include_all.setChecked(bool(profile.include_all) if profile else False)
        self.account_list.clear()
        self.mute_list.clear()
        self.preferred_account.clear()
        self.preferred_account.addItem("None", "")
        for account in accounts:
            account_id = str(getattr(account, "id", ""))
            label = str(getattr(account, "name", account_id))
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, account_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if profile and (profile.include_all or account_id in profile.account_ids)
                else Qt.CheckState.Unchecked
            )
            self.account_list.addItem(item)
            mute = QListWidgetItem(label)
            mute.setData(Qt.ItemDataRole.UserRole, account_id)
            mute.setFlags(mute.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            mute.setCheckState(
                Qt.CheckState.Checked if profile and profile.account_mute.get(account_id, False)
                else Qt.CheckState.Unchecked
            )
            self.mute_list.addItem(mute)
            self.preferred_account.addItem(label, account_id)
        if profile:
            order = {account_id: index for index, account_id in enumerate(profile.account_order)}
            items = [self.account_list.takeItem(0) for _ in range(self.account_list.count())]
            for item in sorted(items, key=lambda value: order.get(_item_id(value), 9999)):
                self.account_list.addItem(item)
            policy = profile.notification_policy
            self.desktop.setChecked(bool(policy.get("desktop", True)))
            self.sound.setChecked(bool(policy.get("sound", True)))
            self.center.setChecked(bool(policy.get("center", True)))
            self.focus_mode.setCurrentText(profile.focus_mode)
            self.theme.setCurrentText(profile.theme)
            self.startup.setCurrentText(profile.startup_behavior)
            index = self.preferred_account.findData(profile.preferred_account_id)
            self.preferred_account.setCurrentIndex(index if index >= 0 else 0)
            window_layout = profile.window_layout or {}
            self.always_on_top.setChecked(bool(window_layout.get("always_on_top", False)))
            self.navbar_expanded.setChecked(bool(window_layout.get("navbar_expanded", True)))
            self.maximized.setChecked(bool(window_layout.get("maximized", False)))
            self.width_spin.setValue(int(window_layout.get("width", 1240) or 1240))
            self.height_spin.setValue(int(window_layout.get("height", 780) or 780))
            self.shortcuts.setPlainText("\n".join(f"{k} = {v}" for k, v in profile.shortcuts.items()))
        else:
            self.shortcuts.setPlainText("")

    def collect(self) -> WorkspaceProfile | None:
        profile = self._current_profile()
        if profile is None:
            return None
        accounts = list(self.accounts_getter())
        account_ids: list[str] = []
        for row in range(self.account_list.count()):
            item = self.account_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                account_ids.append(_item_id(item))
        mute = {
            _item_id(self.mute_list.item(row)): self.mute_list.item(row).checkState() == Qt.CheckState.Checked
            for row in range(self.mute_list.count())
        }
        profile.name = " ".join(self.name.text().split())[:64] or profile.name
        profile.include_all = self.include_all.isChecked()
        profile.account_ids = account_ids
        profile.account_order = [_item_id(self.account_list.item(row)) for row in range(self.account_list.count()) if _item_id(self.account_list.item(row)) in account_ids]
        profile.account_mute = {key: value for key, value in mute.items() if value}
        profile.notification_policy = {
            "desktop": self.desktop.isChecked(),
            "sound": self.sound.isChecked(),
            "center": self.center.isChecked(),
        }
        profile.focus_mode = self.focus_mode.currentText()
        profile.theme = self.theme.currentText()
        profile.startup_behavior = self.startup.currentText()
        profile.preferred_account_id = str(self.preferred_account.currentData() or "")
        profile.window_layout = {
            "always_on_top": self.always_on_top.isChecked(),
            "navbar_expanded": self.navbar_expanded.isChecked(),
            "maximized": self.maximized.isChecked(),
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
        }
        profile.shortcuts = _shortcut_overrides(self.shortcuts.toPlainText())
        profile.updated_at = dt.datetime.now(dt.timezone.utc).timestamp()
        return profile

    def save_workspace(self) -> None:
        profile = self.collect()
        if profile is None or self.manager is None:
            return
        self.manager.update(profile, list(self.accounts_getter()))
        self._callback("on_updated", profile)
        self.status.set_state("ok", f"Saved “{profile.name}”")
        self.refresh(profile.id)

    def create_workspace(self) -> None:
        if self.manager is None:
            return
        profile = self.manager.create("New workspace", list(self.accounts_getter()))
        self._callback("on_created", profile)
        self.refresh(profile.id)

    def create_examples(self) -> None:
        if self.manager is None or not hasattr(self.manager, "create_examples"):
            return
        created = self.manager.create_examples(list(self.accounts_getter()))
        self.status.set_state("ok", f"Created {len(created)} example workspace(s)")
        self.refresh(created[0].id if created else None)

    def duplicate_workspace(self) -> None:
        profile = self._current_profile()
        if profile is None or self.manager is None:
            return
        duplicate = self.manager.duplicate(profile.id, list(self.accounts_getter()))
        if duplicate:
            self._callback("on_created", duplicate)
            self.refresh(duplicate.id)

    def rename_workspace(self) -> None:
        profile = self._current_profile()
        if profile is None or self.manager is None:
            return
        name, ok = QInputDialog.getText(self, "Rename workspace", "Workspace name", text=profile.name)
        if ok and name.strip():
            self.manager.rename(profile.id, name, list(self.accounts_getter()))
            self._callback("on_updated", profile)
            self.refresh(profile.id)

    def delete_workspace(self) -> None:
        profile = self._current_profile()
        if profile is None or self.manager is None:
            return
        answer = QMessageBox.question(
            self, "Delete workspace", f"Delete workspace “{profile.name}”? Account sessions are not deleted.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.manager.delete(profile.id, list(self.accounts_getter())):
            self._callback("on_deleted", profile)
            self.status.set_state("info", f"Deleted “{profile.name}”")
            self.refresh()
        else:
            self.status.set_state("warn", "Keep at least one workspace")

    def switch_workspace(self) -> None:
        profile = self._current_profile()
        if profile is None:
            return
        self._callback("on_switch", profile.id)
        self.status.set_state("ok", f"Switched to “{profile.name}”")
        self.refresh(profile.id)

    def capture_layout(self) -> None:
        profile = self._current_profile()
        if profile is not None:
            self._callback("on_capture", profile.id)


class NetworkPanel(QWidget):
    def __init__(
        self,
        services: Any,
        accounts_getter: Callable[[], list[Any]],
        state_getter: Callable[[], dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.services = services
        self.accounts_getter = accounts_getter
        self.state_getter = state_getter
        self.service = getattr(services, "diagnostics_service", None)
        self.history = getattr(services, "diagnostics_history", None)
        self.results: list[Any] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(Heading("Network Intelligence"))
        top.addStretch(1)
        self.status = StatusPill("Not tested")
        top.addWidget(self.status)
        layout.addLayout(top)
        layout.addWidget(MutedLabel(
            "User-initiated, cached checks of DNS, verified TLS, HTTPS HEAD, "
            "proxy reachability and QtWebEngine page-load state. This is not "
            "WhatsApp connection/auth state; no traffic, cookies, tokens or "
            "message content is inspected."
        ))
        buttons = button_row(
            self._button("Run diagnostics", self.run),
            self._button("Retry (bypass cache)", self.retry),
            self._button("Account diagnostics", self.account_diagnostics),
            self._button("Test proxy", self.test_proxy),
            self._button("Copy report", self.copy_report),
            self._button("Export JSON…", self.export_report),
            self._button("Clear history", self.clear_history),
        )
        layout.addLayout(buttons)
        self.table = QTableWidget()
        self.table.setObjectName("Phase6Table")
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table.currentCellChanged.connect(lambda *_: self.update_details())
        layout.addWidget(self.table, 2)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("Select an account to inspect its observable report, latency history and failure timeline.")
        self.details.setMaximumHeight(210)
        layout.addWidget(self.details, 1)
        if self.service is not None:
            for signal, slot in (
                (getattr(self.service, "started", None), self.on_started),
                (getattr(self.service, "resultsReady", None), self.refresh),
                (getattr(self.service, "error", None), self.on_error),
            ):
                if signal is not None and hasattr(signal, "connect"):
                    signal.connect(slot)
        self.show_empty()

    def _button(self, label: str, callback: Callable) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False: callback())
        return button

    def show_empty(self) -> None:
        fill_table(self.table, ("Account", "Overall", "Page", "DNS", "TLS", "HTTPS", "Proxy", "Latency", "Last successful load"), [])
        self.details.setPlainText("No diagnostics have been run in this session. Use Run diagnostics or Account diagnostics.")

    def on_started(self) -> None:
        self.status.set_state("info", "Running checks…")

    def on_error(self, message: str) -> None:
        self.status.set_state("error", f"Check failed: {message}")

    def _state(self) -> dict[str, Any]:
        try:
            return self.state_getter() or {}
        except Exception:
            return {}

    def _run(self, accounts: list[Any], *, force: bool = False) -> None:
        if self.service is None:
            self.status.set_state("warn", "Diagnostics service unavailable")
            return
        state = self._state()
        started = self.service.run(
            accounts,
            proxy=state.get("proxy"),
            page_states=state.get("page_states", {}),
            recovery_snapshot=state.get("recovery_snapshot", {}),
            force=force,
        )
        if not started:
            self.status.set_state("warn", "A diagnostic run is already active")

    def run(self) -> None:
        self._run(list(self.accounts_getter()))

    def retry(self) -> None:
        self._run(list(self.accounts_getter()), force=True)

    def account_diagnostics(self) -> None:
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        account_id = str(item.data(Qt.ItemDataRole.UserRole)) if item else ""
        accounts = [a for a in self.accounts_getter() if str(getattr(a, "id", "")) == account_id]
        if not accounts:
            accounts = list(self.accounts_getter())[:1]
        self._run(accounts)

    def test_proxy(self) -> None:
        self._run([], force=True)

    def refresh(self, results: list[Any] | None = None) -> None:
        if results is not None:
            self.results = list(results)
        accounts = {str(getattr(a, "id", "")): str(getattr(a, "name", "")) for a in self.accounts_getter()}
        rows = []
        for result in self.results:
            payload = result.to_dict() if hasattr(result, "to_dict") else dict(result)
            account_id = str(payload.get("account_id", ""))
            label = accounts.get(account_id, "Proxy check" if account_id == "__proxy__" else account_id)
            proxy = "n/a" if payload.get("proxy_ok") is None else ("ok" if payload.get("proxy_ok") else "failed")
            rows.append((
                label,
                "healthy" if payload.get("ok") else "attention",
                payload.get("page_status", "unknown"),
                "ok" if payload.get("dns_ok") else "failed",
                "verified" if payload.get("tls_ok") else "failed",
                payload.get("https_status") if payload.get("https_ok") else "failed",
                proxy,
                f"{float(payload.get('latency_ms', 0) or 0):.0f} ms",
                format_timestamp(payload.get("last_successful_load")) if payload.get("last_successful_load") else "—",
            ))
        fill_table(self.table, ("Account", "Overall", "Page", "DNS", "TLS", "HTTPS", "Proxy", "Latency", "Last successful load"), rows, stretch_column=0)
        for row, result in enumerate(self.results):
            payload = result.to_dict() if hasattr(result, "to_dict") else dict(result)
            item = self.table.item(row, 0)
            if item:
                item.setData(Qt.ItemDataRole.UserRole, payload.get("account_id", ""))
        if rows:
            self.status.set_state("ok" if all(row[1] == "healthy" for row in rows) else "warn", f"{len(rows)} result(s) · {format_timestamp(dt.datetime.now(dt.timezone.utc).timestamp())}")
            self.table.setCurrentCell(0, 0)
        else:
            self.status.set_state("info", "No results")
            self.show_empty()
        self.update_details()

    def _selected_payload(self) -> dict[str, Any]:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.results):
            return {}
        result = self.results[row]
        return result.to_dict() if hasattr(result, "to_dict") else dict(result)

    def update_details(self) -> None:
        payload = self._selected_payload()
        if not payload:
            return
        account_id = str(payload.get("account_id", ""))
        latency = self.history.latency_history(account_id, 20) if self.history else []
        report = {
            "account_id": account_id,
            "checked_at": payload.get("checked_at", ""),
            "host": payload.get("host", ""),
            "url": payload.get("url", ""),
            "network_available": payload.get("network_available", False),
            "dns_addresses": payload.get("dns_addresses", []),
            "tls": {"validated": payload.get("tls_ok", False), "error": payload.get("tls_error", "")},
            "https": {"ok": payload.get("https_ok", False), "status": payload.get("https_status", 0), "error": payload.get("https_error", "")},
            "proxy": {"ok": payload.get("proxy_ok"), "error": payload.get("proxy_error", "")},
            "page_status": payload.get("page_status", "unknown"),
            "last_successful_load": payload.get("last_successful_load", ""),
            "failed_navigation_history": payload.get("failed_navigation_history", []),
            "renderer_crashes": payload.get("renderer_crashes", []),
            "recovery_attempts": payload.get("recovery_attempts", 0),
            "connection_failure_timeline": payload.get("connection_failure_timeline", []),
            "latency_history": latency,
            "cached": payload.get("cached", False),
        }
        self.details.setPlainText(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))

    def _payloads(self) -> list[dict[str, Any]]:
        return [item.to_dict() if hasattr(item, "to_dict") else dict(item) for item in self.results]

    def copy_report(self) -> None:
        QApplication.clipboard().setText(json.dumps(self._payloads(), indent=2, ensure_ascii=False))
        self.status.set_state("info", "Report copied to clipboard")

    def export_report(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export diagnostics", "whatsduo-diagnostics.json", "JSON (*.json)")
        if not path:
            return
        if self.service is not None and hasattr(self.service, "export"):
            self.service.export(path, self.results)
        else:
            Path(path).write_text(json.dumps(self._payloads(), indent=2), encoding="utf-8")
        self.status.set_state("ok", "Local JSON report exported")

    def clear_history(self) -> None:
        if self.history is not None:
            self.history.clear()
        self.results = []
        self.show_empty()
        self.status.set_state("info", "Local diagnostic history cleared")


class RecoveryPanel(QWidget):
    def __init__(
        self,
        services: Any,
        accounts_getter: Callable[[], list[Any]],
        callbacks: dict[str, Callable] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.services = services
        self.accounts_getter = accounts_getter
        self.callbacks = callbacks or {}
        self.service = getattr(services, "recovery_service", None)
        self.manager = getattr(services, "recovery", None)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(Heading("Session Recovery Manager"))
        top.addStretch(1)
        self.status = StatusPill("Ready")
        top.addWidget(self.status)
        layout.addLayout(top)
        settings = self.callbacks.get("settings")
        policy = RecoveryPolicy.from_settings(settings) if settings is not None else RecoveryPolicy()
        layout.addWidget(MutedLabel(
            f"Automatic reloads: {'enabled' if policy.enabled else 'disabled'} · "
            f"limit {policy.max_retries} per incident · base interval {policy.interval_seconds}s · "
            f"prolonged loading after {policy.prolonged_loading_seconds}s. "
            "Reloads never clear cookies, cache or authentication data."
        ))
        layout.addLayout(button_row(
            self._button("Recover selected", self.recover_selected),
            self._button("Recover all accounts", self.recover_all),
            self._button("Clear selected history", self.clear_selected),
            self._button("Clear all history", self.clear_all),
            self._button("Preferences…", lambda: self._callback("open_preferences")),
        ))
        self.table = QTableWidget()
        self.table.setObjectName("Phase6Table")
        layout.addWidget(self.table, 1)
        layout.addWidget(MutedLabel(
            "Observable events: failed loads, blank pages, prolonged loading, "
            "renderer termination, bounded automatic attempts, manual reloads "
            "and successful recovery. A stable ready page resets the incident."
        ))
        if self.service is not None:
            # Connect to QObject-bound slots. Qt automatically drops these
            # connections when this panel is destroyed; a lambda that captures
            # ``self`` would keep the Python wrapper alive after its C++ labels
            # are gone and crash on the next service emission.
            for signal in (getattr(self.service, "historyChanged", None), getattr(self.service, "eventRecorded", None)):
                if signal is not None and hasattr(signal, "connect"):
                    signal.connect(self._on_history_changed)
            failure = getattr(self.service, "failure", None)
            if failure is not None and hasattr(failure, "connect"):
                failure.connect(self._on_failure)
        self.refresh()

    def _on_history_changed(self, *_args: Any) -> None:
        self.refresh()

    def _on_failure(self, account_id: Any, reason: Any) -> None:
        self.status.set_state("error", f"Recovery limit for {account_id}: {reason}")

    def _button(self, label: str, callback: Callable) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False: callback())
        return button

    def _callback(self, name: str, *args: Any) -> None:
        callback = self.callbacks.get(name)
        if callable(callback):
            callback(*args)

    def refresh(self) -> None:
        events = self.manager.recent(limit=200) if self.manager else []
        rows = [(
            format_timestamp(event.ts), event.account_id, event.kind,
            event.detail, event.outcome, "automatic" if event.automatic else "manual/observed",
        ) for event in reversed(events)]
        fill_table(self.table, ("Time", "Account", "Event", "Observable detail", "Outcome", "Type"), rows, stretch_column=3)
        for row, event in enumerate(reversed(events)):
            item = self.table.item(row, 0)
            if item:
                item.setData(Qt.ItemDataRole.UserRole, event.account_id)
        if not rows:
            self.status.set_state("info", "No recovery events")

    def _selected_account(self) -> str:
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else ""

    def recover_selected(self) -> None:
        account_id = self._selected_account()
        if not account_id or self.service is None:
            self.status.set_state("warn", "Select an event first")
            return
        self.service.recover(account_id)
        self.status.set_state("ok", f"Reload requested for {account_id}")

    def recover_all(self) -> None:
        if self.service is None:
            return
        count = self.service.recover_all([str(getattr(a, "id", "")) for a in self.accounts_getter()])
        self.status.set_state("ok", f"Reload requested for {count} account(s)")

    def clear_selected(self) -> None:
        account_id = self._selected_account()
        if self.service and account_id:
            self.service.clear(account_id)
        elif self.manager:
            self.manager.clear(account_id or None)
        self.refresh()

    def clear_all(self) -> None:
        if self.service:
            self.service.clear()
        elif self.manager:
            self.manager.clear()
        self.status.set_state("info", "Recovery history cleared")
        self.refresh()


class PerformancePanel(QWidget):
    def __init__(
        self,
        services: Any,
        callbacks: dict[str, Callable] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.services = services
        self.callbacks = callbacks or {}
        self.service = getattr(services, "performance_service", None)
        self.history = getattr(services, "performance_history", None)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(Heading("Usage & Performance Intelligence"))
        top.addStretch(1)
        self.status = StatusPill("Idle")
        top.addWidget(self.status)
        layout.addLayout(top)
        layout.addWidget(MutedLabel(
            "Low-frequency local samples only. Sampling is skipped while the "
            "app is idle, and no telemetry or report is uploaded. Per-account "
            "renderer memory is shown only when a safe process association is "
            "observable; otherwise the count is reported as unassigned."
        ))
        layout.addLayout(button_row(
            self._button("Sample now", self.sample_now),
            self._button("Export JSON…", self.export_history),
            self._button("Clear history", self.clear_history),
            self._button("Preferences…", lambda: self._callback("open_preferences")),
        ))
        cards = QHBoxLayout()
        current = Card("Current sample")
        self.metrics = QFormLayout()
        self.metric_labels: dict[str, QLabel] = {}
        for key in ("Memory", "CPU", "Renderers", "Cache", "Suspended", "Downloads", "Recovery", "Startup", "Account load"):
            label = QLabel("—")
            label.setObjectName("Phase6Metric")
            self.metric_labels[key] = label
            self.metrics.addRow(key, label)
        current.add(self.metrics)
        recommendations = Card("Actionable recommendations")
        self.recommendations = QListWidget()
        self.recommendations.setObjectName("Phase6List")
        recommendations.add(self.recommendations)
        cards.addWidget(current, 1)
        cards.addWidget(recommendations, 1)
        layout.addLayout(cards)
        self.table = QTableWidget()
        self.table.setObjectName("Phase6Table")
        layout.addWidget(self.table, 1)
        if self.service is not None:
            signal = getattr(self.service, "sampleReady", None)
            if signal is not None and hasattr(signal, "connect"):
                # A bound QObject slot is disconnected with the widget. The old
                # lambda kept this panel alive after its C++ QLabels were
                # deleted, producing a RuntimeError on the next sample.
                signal.connect(self._on_sample_ready)
        self.refresh()

    def _on_sample_ready(self, *_args: Any) -> None:
        self.refresh()

    def _button(self, label: str, callback: Callable) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False: callback())
        return button

    def _callback(self, name: str) -> None:
        callback = self.callbacks.get(name)
        if callable(callback):
            callback()

    def sample_now(self) -> None:
        if self.service is None:
            self.status.set_state("warn", "Performance service unavailable")
            return
        self.service.sample_once(force=True)
        self.status.set_state("ok", "Sample collected")

    def refresh(self) -> None:
        samples = self.history.samples(60) if self.history else []
        latest = samples[-1] if samples else {}
        values = {
            "Memory": format_bytes(latest.get("app_rss_kb", 0) * 1024),
            "CPU": f"{float(latest.get('cpu_percent', 0) or 0):.1f}%",
            "Renderers": str(latest.get("renderer_count", 0)),
            "Cache": format_bytes(latest.get("cache_bytes", 0)),
            "Suspended": str(latest.get("suspended_accounts", 0)),
            "Downloads": f"{latest.get('downloads_active', 0)} active / {latest.get('downloads_completed', 0)} completed",
            "Recovery": f"{latest.get('recovery_events', 0)} events / {latest.get('renderer_crashes', 0)} crashes",
            "Startup": f"{latest.get('startup_ms', 0)} ms",
            "Account load": f"{latest.get('account_load_ms', 0)} ms",
        }
        for key, label in self.metric_labels.items():
            label.setText(str(values.get(key, "—")))
        rows = [(
            format_timestamp(sample.get("timestamp", sample.get("ts"))),
            format_bytes(sample.get("app_rss_kb", 0) * 1024),
            f"{float(sample.get('cpu_percent', 0) or 0):.1f}%",
            sample.get("renderer_count", 0),
            format_bytes(sample.get("cache_bytes", 0)),
            sample.get("suspended_accounts", 0),
            sample.get("recovery_events", 0),
        ) for sample in reversed(samples)]
        fill_table(self.table, ("Time", "Memory", "CPU", "Renderers", "Cache", "Suspended", "Recovery events"), rows, stretch_column=0)
        self.recommendations.clear()
        if latest and self.service is not None:
            for item in self.service.recommendations(latest):
                self.recommendations.addItem(item)
        elif latest:
            self.recommendations.addItem("Sampling service unavailable; historical sample shown.")
        else:
            self.recommendations.addItem("Collect a sample to see recommendations.")
            self.status.set_state("info", "No samples yet")

    def export_history(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export performance history", "whatsduo-performance.json", "JSON (*.json)")
        if not path:
            return
        if self.service is not None and self.history is not None:
            self.service.export(path, self.history)
        elif self.history is not None:
            Path(path).write_text(json.dumps({"schema_version": 1, "samples": self.history.samples(2000)}, indent=2), encoding="utf-8")
        self.status.set_state("ok", "Local JSON history exported")

    def clear_history(self) -> None:
        if self.history is not None:
            self.history.clear()
        self.refresh()
        self.status.set_state("info", "Performance history cleared")


class RoutingPanel(QWidget):
    def __init__(
        self,
        store: Any,
        accounts_getter: Callable[[], list[Any]],
        workspaces_getter: Callable[[], list[Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.accounts_getter = accounts_getter
        self.workspaces_getter = workspaces_getter
        self.rules: list[NotificationRule] = []
        self.current_id = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(9)
        self.enabled = QCheckBox("Enable notification routing rules")
        self.enabled.setChecked(bool(store.enabled()) if store else True)
        self.enabled.toggled.connect(self.toggle_enabled)
        layout.addWidget(self.enabled)
        layout.addWidget(MutedLabel(
            "Rules match only observable context: account ID, workspace, event "
            "type, focus/quiet state and app state. Message content, sender "
            "metadata and WhatsApp internal state are never used. Existing "
            "mute, focus and preview-redaction policy is always applied first."
        ))
        body = QHBoxLayout()
        left = Card("Rules (highest priority first)")
        self.list = QListWidget()
        self.list.setObjectName("Phase6List")
        self.list.currentItemChanged.connect(lambda *_: self.load_selected())
        left.add(self.list)
        left.add(button_row(
            self._button("Add", self.add_rule),
            self._button("Duplicate", self.duplicate_rule),
            self._button("Delete", self.delete_rule),
            self._button("↑", lambda: self.move_priority(1)),
            self._button("↓", lambda: self.move_priority(-1)),
        ))
        body.addWidget(left, 1)
        right = Card("Rule conditions and actions")
        form = QFormLayout()
        self.name = QLineEdit()
        self.account = QComboBox()
        self.workspace = QComboBox()
        self.notification_type = QComboBox()
        self.notification_type.addItems(("*", "message", "reminder", "system"))
        self.focus = QComboBox(); self.focus.addItems(("any", "on", "off"))
        self.quiet = QComboBox(); self.quiet.addItems(("any", "active", "inactive"))
        self.app_state = QComboBox(); self.app_state.addItems(("any", "active", "hidden", "locked"))
        self.priority = QSpinBox(); self.priority.setRange(0, 100)
        self.level = QComboBox(); self.level.addItems(("0 — low", "1 — normal", "2 — critical"))
        self.show_desktop = QCheckBox("Show desktop notification")
        self.suppress = QCheckBox("Suppress desktop notification")
        self.play_sound = QCheckBox("Play configured sound")
        self.route_center = QCheckBox("Route to notification centre")
        form.addRow("Name", self.name)
        form.addRow("Account", self.account)
        form.addRow("Workspace", self.workspace)
        form.addRow("Notification type", self.notification_type)
        form.addRow("Focus mode", self.focus)
        form.addRow("Quiet hours", self.quiet)
        form.addRow("App state", self.app_state)
        form.addRow("Rule priority", self.priority)
        form.addRow("Desktop priority", self.level)
        form.addRow("", self.show_desktop)
        form.addRow("", self.suppress)
        form.addRow("", self.play_sound)
        form.addRow("", self.route_center)
        right.add(form)
        right.add(button_row(self._button("Save rules", self.save_all)))
        body.addWidget(right, 2)
        layout.addLayout(body, 1)
        self.status = StatusPill("Ready")
        layout.addWidget(self.status)
        self.refresh()

    def _button(self, label: str, callback: Callable) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False: callback())
        return button

    def _fill_context_combos(self) -> None:
        self.account.clear(); self.account.addItem("Any account", "*")
        for account in self.accounts_getter():
            self.account.addItem(str(getattr(account, "name", "?")), str(getattr(account, "id", "")))
        self.workspace.clear(); self.workspace.addItem("Any workspace", "*")
        for workspace in self.workspaces_getter():
            self.workspace.addItem(str(getattr(workspace, "name", "?")), str(getattr(workspace, "id", "")))

    def refresh(self) -> None:
        self._fill_context_combos()
        self.rules = sorted(self.store.list() if self.store else [], key=lambda rule: (-rule.priority, rule.id))
        self.list.clear()
        for rule in self.rules:
            item = QListWidgetItem(f"[{rule.priority}] {rule.name}{'' if rule.enabled else ' (disabled)'}")
            item.setData(Qt.ItemDataRole.UserRole, rule.id)
            self.list.addItem(item)
        if self.list.count():
            wanted = self.current_id or _item_id(self.list.item(0))
            for row in range(self.list.count()):
                if _item_id(self.list.item(row)) == wanted:
                    self.list.setCurrentRow(row)
                    break
            else:
                self.list.setCurrentRow(0)
        self.load_selected()

    def _current(self) -> NotificationRule | None:
        item = self.list.currentItem()
        if item is None:
            return None
        self.current_id = _item_id(item)
        return next((rule for rule in self.rules if rule.id == self.current_id), None)

    def load_selected(self) -> None:
        rule = self._current()
        if rule is None:
            return
        self.name.setText(rule.name)
        self.account.setCurrentIndex(max(0, self.account.findData(rule.account_id)))
        self.workspace.setCurrentIndex(max(0, self.workspace.findData(rule.workspace_id)))
        self.notification_type.setCurrentText(rule.notification_type)
        self.focus.setCurrentText(rule.focus_mode)
        self.quiet.setCurrentText(rule.quiet_hours)
        self.app_state.setCurrentText(rule.app_state)
        self.priority.setValue(rule.priority)
        self.level.setCurrentIndex(max(0, min(2, rule.priority_level)))
        self.show_desktop.setChecked(rule.show_desktop)
        self.suppress.setChecked(rule.suppress)
        self.play_sound.setChecked(rule.play_sound)
        self.route_center.setChecked(rule.route_center)

    def collect_selected(self) -> None:
        rule = self._current()
        if rule is None:
            return
        rule.name = " ".join(self.name.text().split())[:64] or rule.name
        rule.account_id = str(self.account.currentData() or "*")
        rule.workspace_id = str(self.workspace.currentData() or "*")
        rule.notification_type = self.notification_type.currentText()
        rule.focus_mode = self.focus.currentText()
        rule.quiet_hours = self.quiet.currentText()
        rule.app_state = self.app_state.currentText()
        rule.priority = self.priority.value()
        rule.priority_level = self.level.currentIndex()
        rule.show_desktop = self.show_desktop.isChecked()
        rule.suppress = self.suppress.isChecked()
        rule.play_sound = self.play_sound.isChecked()
        rule.route_center = self.route_center.isChecked()
        rule.enabled = True

    def save_all(self) -> None:
        self.collect_selected()
        if self.store:
            self.store.save_all(self.rules)
        self.status.set_state("ok", "Routing rules saved locally")
        self.refresh()

    def add_rule(self) -> None:
        self.collect_selected()
        rule = NotificationRule(
            id=f"rule-{uuid.uuid4().hex[:10]}", name="New routing rule", priority=0,
            account_id="*", workspace_id="*", notification_type="*",
        )
        self.rules.append(rule)
        self.current_id = rule.id
        self.save_all()

    def duplicate_rule(self) -> None:
        rule = self._current()
        if rule is None:
            return
        from dataclasses import replace

        duplicate = replace(rule, id=f"rule-{uuid.uuid4().hex[:10]}", name=f"{rule.name} copy")
        self.rules.append(duplicate)
        self.current_id = duplicate.id
        self.save_all()

    def delete_rule(self) -> None:
        rule = self._current()
        if rule is None:
            return
        self.rules = [item for item in self.rules if item.id != rule.id]
        self.current_id = ""
        self.save_all()

    def move_priority(self, delta: int) -> None:
        rule = self._current()
        if rule is None:
            return
        rule.priority = max(0, min(100, rule.priority + delta))
        self.save_all()

    def toggle_enabled(self, value: bool) -> None:
        if self.store:
            self.store.set_enabled(bool(value))
        self.status.set_state("info", "Routing enabled" if value else "Routing disabled")


class SchedulerPanel(QWidget):
    def __init__(
        self,
        store: Any,
        scheduler: Any,
        workspaces_getter: Callable[[], list[Any]],
        callbacks: dict[str, Callable] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.scheduler = scheduler
        self.workspaces_getter = workspaces_getter
        self.callbacks = callbacks or {}
        self.rules: list[ScheduleRule] = []
        self.current_id = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(9)
        self.override = QCheckBox("Manual override — pause automatic workspace/focus schedules")
        self.override.setChecked(bool(scheduler.manual_override() if scheduler and hasattr(scheduler, "manual_override") else (store.manual_override() if store else False)))
        self.override.toggled.connect(self.set_override)
        layout.addWidget(self.override)
        layout.addWidget(MutedLabel(
            "Schedules are local and timezone-aware. Weekday windows may cross "
            "midnight. If rules overlap, the highest priority wins; ties are "
            "resolved deterministically by rule ID. No cloud service is used."
        ))
        body = QHBoxLayout()
        left = Card("Schedules")
        self.list = QListWidget()
        self.list.setObjectName("Phase6List")
        self.list.currentItemChanged.connect(lambda *_: self.load_selected())
        left.add(self.list)
        left.add(button_row(
            self._button("Add", self.add_rule),
            self._button("Duplicate", self.duplicate_rule),
            self._button("Delete", self.delete_rule),
            self._button("Save", self.save_all),
            self._button("Run now", self.run_now),
        ))
        body.addWidget(left, 1)
        right = Card("Rule details")
        form = QFormLayout()
        self.name = QLineEdit()
        self.action = QComboBox(); self.action.addItems(("workspace", "focus_on", "focus_off", "notifications_off"))
        self.workspace = QComboBox()
        self.enabled = QCheckBox("Enabled")
        self.priority = QSpinBox(); self.priority.setRange(0, 100)
        self.start = QTimeEdit(QTime(9, 0)); self.start.setDisplayFormat("HH:mm")
        self.end = QTimeEdit(QTime(17, 0)); self.end.setDisplayFormat("HH:mm")
        self.timezone = QComboBox(); self.timezone.setEditable(True); self.timezone.addItems(COMMON_TIMEZONES)
        self.restore_previous = QCheckBox("Restore previous workspace when the window ends")
        days = QGroupBox("Weekdays")
        days_layout = QHBoxLayout(days)
        self.day_boxes: list[QCheckBox] = []
        for label in DAY_LABELS:
            box = QCheckBox(label); box.setChecked(True)
            self.day_boxes.append(box); days_layout.addWidget(box)
        form.addRow("Name", self.name)
        form.addRow("Action", self.action)
        form.addRow("Workspace", self.workspace)
        form.addRow("From", self.start)
        form.addRow("Until", self.end)
        form.addRow("Timezone", self.timezone)
        form.addRow("Priority", self.priority)
        form.addRow("", self.enabled)
        form.addRow("", self.restore_previous)
        form.addRow(days)
        right.add(form)
        body.addWidget(right, 2)
        layout.addLayout(body, 1)
        history = Card("Execution history")
        self.history_table = QTableWidget()
        self.history_table.setObjectName("Phase6Table")
        self.history_table.setMaximumHeight(160)
        history.add(self.history_table)
        layout.addWidget(history)
        self.status = StatusPill("Ready")
        layout.addWidget(self.status)
        self.refresh()

    def _button(self, label: str, callback: Callable) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False: callback())
        return button

    def _fill_workspaces(self) -> None:
        self.workspace.clear(); self.workspace.addItem("No workspace change", "")
        for workspace in self.workspaces_getter():
            self.workspace.addItem(str(getattr(workspace, "name", "?")), str(getattr(workspace, "id", "")))

    def refresh(self) -> None:
        self._fill_workspaces()
        self.rules = self.store.list() if self.store else []
        self.list.clear()
        for rule in sorted(self.rules, key=lambda item: (-item.priority, item.id)):
            item = QListWidgetItem(f"[{rule.priority}] {rule.name}{'' if rule.enabled else ' (disabled)'}")
            item.setData(Qt.ItemDataRole.UserRole, rule.id)
            self.list.addItem(item)
        if self.list.count():
            wanted = self.current_id or _item_id(self.list.item(0))
            for row in range(self.list.count()):
                if _item_id(self.list.item(row)) == wanted:
                    self.list.setCurrentRow(row)
                    break
            else:
                self.list.setCurrentRow(0)
        self.load_selected()
        history = self.scheduler.history(30) if self.scheduler and hasattr(self.scheduler, "history") else (self.store.history(30) if self.store else [])
        fill_table(
            self.history_table,
            ("Time", "Rule", "Action", "Workspace", "Conflicts", "Outcome"),
            [(
                format_timestamp(entry.get("ts")), entry.get("rule", entry.get("rule_id", "")),
                entry.get("action", ""), entry.get("workspace_id", ""),
                entry.get("conflict_count", 0), entry.get("outcome", ""),
            ) for entry in history],
            stretch_column=1,
        )

    def _current(self) -> ScheduleRule | None:
        item = self.list.currentItem()
        if item is None:
            return None
        self.current_id = _item_id(item)
        return next((rule for rule in self.rules if rule.id == self.current_id), None)

    def load_selected(self) -> None:
        rule = self._current()
        if rule is None:
            return
        self.name.setText(rule.name)
        self.action.setCurrentText(rule.action)
        self.workspace.setCurrentIndex(max(0, self.workspace.findData(rule.workspace_id)))
        self.start.setTime(QTime.fromString(rule.start, "HH:mm"))
        self.end.setTime(QTime.fromString(rule.end, "HH:mm"))
        self.timezone.setCurrentText(rule.timezone)
        self.priority.setValue(rule.priority)
        self.enabled.setChecked(rule.enabled)
        self.restore_previous.setChecked(rule.restore_previous)
        for index, box in enumerate(self.day_boxes):
            box.setChecked(index in rule.days)

    def collect_selected(self) -> bool:
        rule = self._current()
        if rule is None:
            return True
        timezone = self.timezone.currentText().strip() or "UTC"
        if not _valid_timezone(timezone):
            QMessageBox.warning(self, "Timezone", "Enter a valid IANA timezone, UTC or local.")
            return False
        rule.name = " ".join(self.name.text().split())[:64] or rule.name
        rule.action = self.action.currentText()
        rule.workspace_id = str(self.workspace.currentData() or "")
        rule.start = self.start.time().toString("HH:mm")
        rule.end = self.end.time().toString("HH:mm")
        rule.timezone = timezone
        rule.days = [index for index, box in enumerate(self.day_boxes) if box.isChecked()] or list(range(7))
        rule.priority = self.priority.value()
        rule.enabled = self.enabled.isChecked()
        rule.restore_previous = self.restore_previous.isChecked()
        return True

    def save_all(self) -> None:
        if not self.collect_selected() or self.store is None:
            return
        self.store.save_all(self.rules)
        self.status.set_state("ok", "Local schedules saved")
        self.refresh()

    def add_rule(self) -> None:
        self.collect_selected()
        rule = ScheduleRule(
            id=f"schedule-{uuid.uuid4().hex[:10]}", name="New schedule",
            action="workspace", workspace_id="", start="09:00", end="17:00",
            timezone="local",
        )
        self.rules.append(rule)
        self.current_id = rule.id
        self.save_all()

    def duplicate_rule(self) -> None:
        rule = self._current()
        if rule is None:
            return
        from dataclasses import replace

        duplicate = replace(rule, id=f"schedule-{uuid.uuid4().hex[:10]}", name=f"{rule.name} copy")
        self.rules.append(duplicate)
        self.current_id = duplicate.id
        self.save_all()

    def delete_rule(self) -> None:
        rule = self._current()
        if rule is None:
            return
        self.rules = [item for item in self.rules if item.id != rule.id]
        self.current_id = ""
        self.save_all()

    def set_override(self, value: bool) -> None:
        if self.scheduler is not None and hasattr(self.scheduler, "set_manual_override"):
            self.scheduler.set_manual_override(bool(value))
        elif self.store is not None:
            self.store.set_manual_override(bool(value))
        self.status.set_state("info", "Manual override active" if value else "Schedules active")

    def run_now(self) -> None:
        self.collect_selected()
        if self.store is not None:
            self.store.save_all(self.rules)
        if self.scheduler is not None and hasattr(self.scheduler, "tick"):
            self.scheduler.tick(dt.datetime.now(dt.timezone.utc))
        self.status.set_state("ok", "Evaluated active schedules")
        self.refresh()


class AutomationPanel(QWidget):
    def __init__(self, services: Any, callbacks: dict[str, Callable] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(Heading("Automation"))
        layout.addWidget(MutedLabel(
            "Local notification routing and workspace/focus schedules. Rules "
            "are evaluated from observable app state and never from chat "
            "content, tokens or WhatsApp internal connection state."
        ))
        tabs = QTabWidget()
        tabs.setUsesScrollButtons(True)
        tabs.setElideMode(Qt.TextElideMode.ElideNone)
        accounts_getter = callbacks.get("accounts", list) if callbacks else list
        workspaces_getter = callbacks.get("workspaces", list) if callbacks else list
        self.routing = RoutingPanel(
            getattr(services, "routing", None), accounts_getter, workspaces_getter, self
        )
        self.scheduler = SchedulerPanel(
            getattr(services, "schedules", None), getattr(services, "scheduler", None),
            workspaces_getter, callbacks, self,
        )
        add_scrollable_tab(
            tabs, self.routing, "Notification routing",
            minimum_width=820, maximum_width=1200, minimum_height=420,
            maximum_height=1200,
        )
        add_scrollable_tab(
            tabs, self.scheduler, "Workspace scheduler",
            minimum_width=820, maximum_width=1200, minimum_height=420,
            maximum_height=1200,
        )
        layout.addWidget(tabs, 1)

    def refresh(self) -> None:
        self.routing.refresh()
        self.scheduler.refresh()


class PrivacyPanel(QWidget):
    def __init__(self, callbacks: dict[str, Callable] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.callbacks = callbacks or {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(Heading("Privacy & capability boundaries"))
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(
            "Phase 6 reports only observable OS, network, QtWebEngine and app state.\n\n"
            "WhatsDuo does not inject JavaScript into WhatsApp Web, use unofficial "
            "WhatsApp APIs, decrypt or intercept E2EE traffic, extract message "
            "content, read authentication tokens or cookies for diagnostics, "
            "disable TLS verification, upload reports automatically, execute "
            "downloaded plugin code, or claim access to WhatsApp's internal "
            "connection/authentication state.\n\n"
            "Notification routing receives account ID, workspace, notification "
            "type, focus/quiet state and app state only. Existing per-account "
            "mute, global focus mode, quiet hours and preview redaction are "
            "applied before routing. Suppressed history never stores a raw "
            "message preview when redaction is enabled.\n\n"
            "Workspace profiles, command usage, routing rules, schedules, "
            "diagnostic results, recovery events and performance samples are "
            "versioned local JSON files with atomic 0600 writes. No SQL "
            "database, cloud dependency, telemetry or automatic upload is added.\n\n"
            "Workspace switching changes the visible account list and local "
            "policy. It never deletes WebEngine profiles, cookies, cache or "
            "authentication data; explicit Security & backup actions remain the "
            "only destructive paths.\n\n"
            "Phase 9 session integrity audits inspect only directory shape, "
            "permissions, bounded entry counts and known local state-file "
            "modes. They never read Chromium profile contents, cookies, caches, "
            "chat content or credentials. Explicit permission normalisation "
            "changes expected directory modes to 0700 on POSIX only, never "
            "file contents; quarantine files and orphan profile directories "
            "are preserved.\n\n"
            "Phase 10 configuration conformance audits inspect configuration "
            "shape, typed settings, shortcut keys, bounded local JSON state "
            "metadata, file modes, quarantine filenames and encrypted backup "
            "metadata only. They never decrypt backups, read backup plaintext, "
            "read Chromium profile contents, cookies, caches, chat content or "
            "credentials. Explicit apply normalises known local file modes to "
            "0600 on POSIX and never modifies file contents or deletes "
            "quarantine or backup files."
        )
        layout.addWidget(text, 1)
        layout.addLayout(button_row(
            self._button("Open Preferences", "open_preferences"),
            self._button("Open Security & backup", "open_security"),
            self._button("Open notification centre", "open_notifications"),
            self._button("Open restrictions document", "open_restrictions"),
        ))
        layout.addWidget(self._pill())

    def _pill(self) -> StatusPill:
        pill = StatusPill("Local-only · no telemetry")
        pill.set_state("ok")
        return pill

    def _button(self, label: str, name: str) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(lambda checked=False, key=name: self._callback(key))
        return button

    def _callback(self, name: str) -> None:
        callback = self.callbacks.get(name)
        if callable(callback):
            callback()
