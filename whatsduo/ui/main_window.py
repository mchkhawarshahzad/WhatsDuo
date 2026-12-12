"""Main application window.

This module deliberately does not import QtWebEngine: it talks to a
``SessionManager`` through a small interface, which makes the window logic
testable offscreen with a fake session provider.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSlot
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenuBar,
    QMessageBox, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__
from ..core.accounts import AccountRegistry
from ..core.config import ConfigStore
from ..core.ecosystem import PluginManager
from ..core.models import AppConfig
from ..core.reminders import ReminderStore
from ..core.security import SecretStore, verify_pin
from ..core.templates import TemplateStore
from ..providers.ai import build_ai_assistant
from ..desktop.autostart import AutostartManager
from ..desktop.icons import app_icon
from ..desktop.theme import ThemeManager
from ..ecosystem.keys import TRUSTED_PLUGIN_KEYS, TRUSTED_RELEASE_KEYS
from .detached_window import DetachedWindow
from .dialogs import (
    AccountDialog, DownloadsDialog, NotificationCenterDialog, PreferencesDialog, show_about,
)
from .ai_dialog import AIDialog
from .matrix_dialog import MatrixDialog
from .plugin_dialog import PluginDialog
from .find_bar import FindBar
from .lock_overlay import LockOverlay
from .reminders_dialog import RemindersDialog
from .security_dialog import SecurityDialog
from ..desktop.isolated_workspace import IsolatedWorkspaceWindow
from .templates_dialog import TemplatesDialog
from .update_dialog import UpdateDialog

log = logging.getLogger(__name__)

STATUS_LABELS = {
    "suspended": "💤 Suspended",
    "loading": "◌ Loading",
    "ready": "● Page ready",
    "failed": "▲ Page failed",
    "external": "↗ External",
}


class MainWindow(QMainWindow):
    def __init__(
        self,
        config: AppConfig,
        store: ConfigStore,
        registry: AccountRegistry,
        sessions: Any,
        notifications: Any = None,
        theme: ThemeManager | None = None,
        autostart: AutostartManager | None = None,
        tray: Any = None,
        downloads: Any = None,
        templates: TemplateStore | None = None,
        reminders: ReminderStore | None = None,
        reminder_scheduler: Any = None,
        parent: QWidget | None = None,
        ai_assistant: Any | None = None,
        secret_store: Any | None = None,
        plugin_manager: PluginManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.store = store
        self.registry = registry
        self.sessions = sessions
        self.notifications = notifications
        self.theme = theme
        self.autostart = autostart
        self.tray = tray
        self.downloads = downloads
        self.templates = templates if templates is not None else TemplateStore(config.templates)
        self.reminders = reminders if reminders is not None else ReminderStore(config.reminders)
        config.templates = self.templates.records
        config.reminders = self.reminders.records
        self.reminder_scheduler = reminder_scheduler
        self.secret_store = secret_store if secret_store is not None else SecretStore()
        self.ai_assistant = (
            ai_assistant if ai_assistant is not None
            else build_ai_assistant(self.config.settings, self.secret_store)
        )
        self.plugin_manager = (
            plugin_manager if plugin_manager is not None
            else PluginManager(self.store.root, TRUSTED_PLUGIN_KEYS, __version__)
        )

        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.setWindowIcon(app_icon())
        self.resize(1240, 780)

        self._stack_ids: list[str] = []
        self._stack_widgets: dict[str, QWidget] = {}
        self.account_buttons: list[QPushButton] = []
        self.detached: dict[str, DetachedWindow] = {}
        self._isolated_workspace: Any | None = None
        self._plugin_panels: list[QWidget] = []
        self._locked = False
        self._last_activity = time.monotonic()

        self.central = QWidget()
        self.setCentralWidget(self.central)
        main_layout = QVBoxLayout(self.central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # The old left sidebar is gone. A compact top navbar keeps the menu
        # and account controls reachable without taking horizontal space from
        # the conversation. ``sidebar`` is retained as a null compatibility
        # attribute so older integrations do not raise AttributeError.
        self.sidebar = None
        self.navbar = self._build_navbar()

        self.stack = QStackedWidget()
        self.placeholder = self._make_placeholder(
            "No account selected", "Use “Add account” to create your first isolated session."
        )
        self.privacy_page = self._make_privacy_page()
        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.privacy_page)

        self.find_bar = FindBar()
        self.find_bar.hide()
        self.find_bar.findRequested.connect(self._on_find_requested)
        self.find_bar.closed.connect(self._on_find_closed)
        self.content_area = QWidget()
        self.content_area.setObjectName("ContentArea")
        content_layout = QVBoxLayout(self.content_area)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self.find_bar)
        content_layout.addWidget(self.stack, 1)

        main_layout.addWidget(self.navbar)
        main_layout.addWidget(self.content_area, 1)

        self._build_status_bar()
        self.lock_overlay = LockOverlay(self._verify_pin, self.central)
        self.lock_overlay.hide()
        self.lock_overlay.unlocked.connect(self._unlock)

        self._connect_services()
        self._rebuild_accounts()
        self._apply_privacy_state()
        if self.config.accounts:
            self.switch_account(0)

        QApplication.instance().installEventFilter(self)
        self.refresh_plugin_panels()
        self.idle_timer = QTimer(self)
        self.idle_timer.timeout.connect(self._on_idle_tick)
        self.idle_timer.start(60_000)
        self.activity_timer = QTimer(self)
        self.activity_timer.timeout.connect(self._check_inactivity)
        self.activity_timer.start(10_000)

    # -- construction helpers ---------------------------------------------
    def _build_navbar(self) -> QWidget:
        """Build the top navigation bar that replaces the old left sidebar."""
        navbar = QWidget()
        navbar.setObjectName("TopNavbar")
        outer = QVBoxLayout(navbar)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QWidget()
        header.setObjectName("NavbarHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 6, 10, 6)
        header_layout.setSpacing(10)
        brand = QLabel(APP_NAME)
        brand.setObjectName("Brand")
        brand.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        header_layout.addWidget(brand)

        self.menu_bar = QMenuBar(header)
        self.menu_bar.setObjectName("TopMenuBar")
        self.menu_bar.setNativeMenuBar(False)
        header_layout.addWidget(self.menu_bar)
        header_layout.addStretch(1)

        self.toggle_btn = QPushButton("▲")
        self.toggle_btn.setObjectName("EdgeButton")
        self.toggle_btn.setFixedWidth(30)
        self.toggle_btn.setToolTip("Hide / show navigation bar (Alt+S)")
        self.toggle_btn.clicked.connect(self.toggle_navbar)
        header_layout.addWidget(self.toggle_btn)
        outer.addWidget(header)
        self.navbar_expanded = True

        self.nav_actions: dict[str, QAction] = {}
        self.nav_menus: dict[str, Any] = {}
        accounts = self.menu_bar.addMenu("&Accounts")
        self.nav_menus["accounts"] = accounts
        self._add_action(accounts, "+ Add account", self.add_account)
        self._add_action(accounts, "Account settings", self.edit_active_account)
        self._add_action(accounts, "Next account", self.next_account)
        self._add_action(accounts, "Previous account", self.previous_account)
        self._add_action(accounts, "Remove active", self.remove_active)

        chat = self.menu_bar.addMenu("&Chat")
        self.nav_menus["chat"] = chat
        self._add_action(chat, "Find in page", self.open_find)
        self._add_action(chat, "Notification centre", self.open_notification_center)
        self._add_action(chat, "Focus mode", self.toggle_focus)
        self.focus_button = self.nav_actions["Focus mode"]
        self._add_action(chat, "Reload (F5)", self.reload_active)
        self._add_action(chat, "Free RAM", self.free_memory)

        tools = self.menu_bar.addMenu("&Tools")
        self.nav_menus["tools"] = tools
        self._add_action(tools, "Templates", self.open_templates)
        self._add_action(tools, "Reminders", self.open_reminders)
        self._add_action(tools, "Downloads", self.open_downloads)
        self._add_action(tools, "AI text tools", self.open_ai_tools)
        self._add_action(tools, "Isolated processes", self.open_isolated_workspace)
        self._add_action(tools, "Matrix API prototype", self.open_matrix_prototype)

        view = self.menu_bar.addMenu("&View")
        self.nav_menus["view"] = view
        self._add_action(view, "Detach to window", self.detach_active)
        self._add_action(view, "Mini chat window", self.detach_mini)
        self._add_action(view, "Lock now", self.lock)

        settings = self.menu_bar.addMenu("&Settings")
        self.nav_menus["settings"] = settings
        self._add_action(settings, "Preferences", self.open_preferences)
        self._add_action(settings, "Security & backup", self.open_security_center)
        self._add_action(settings, "Plugins & themes", self.open_plugins)
        self._add_action(settings, "Check for updates", self.open_updates)

        help_menu = self.menu_bar.addMenu("&Help")
        self.nav_menus["help"] = help_menu
        self._add_action(help_menu, "About", lambda: show_about(self))
        self._add_action(help_menu, "Quit", self.quit_app)

        self.navbar_content = QWidget()
        self.navbar_content.setObjectName("NavbarContent")
        content_layout = QVBoxLayout(self.navbar_content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.account_bar = QWidget()
        self.account_bar.setObjectName("AccountBar")
        account_bar_layout = QHBoxLayout(self.account_bar)
        account_bar_layout.setContentsMargins(10, 6, 10, 6)
        account_bar_layout.setSpacing(8)

        self.account_scroll = QScrollArea()
        self.account_scroll.setObjectName("AccountScroll")
        self.account_scroll.setWidgetResizable(True)
        self.account_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.account_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.account_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.account_scroll.setFixedHeight(44)
        self.account_content = QWidget()
        self.account_content.setObjectName("AccountScrollContent")
        self.account_layout = QHBoxLayout(self.account_content)
        self.account_layout.setContentsMargins(0, 0, 0, 0)
        self.account_layout.setSpacing(6)
        self.account_layout.addStretch(1)
        self.account_scroll.setWidget(self.account_content)
        account_bar_layout.addWidget(self.account_scroll, 1)

        self.add_account_button = QPushButton("+ Add account")
        self.add_account_button.setObjectName("AccentButton")
        self.add_account_button.clicked.connect(self.add_account)
        account_bar_layout.addWidget(self.add_account_button)
        content_layout.addWidget(self.account_bar)

        self.plugin_panel_row = QWidget()
        self.plugin_panel_row.setObjectName("PluginPanelRow")
        self.plugin_panel_layout = QHBoxLayout(self.plugin_panel_row)
        self.plugin_panel_layout.setContentsMargins(10, 6, 10, 6)
        self.plugin_panel_layout.setSpacing(10)
        self.plugin_panel_row.hide()
        content_layout.addWidget(self.plugin_panel_row)
        outer.addWidget(self.navbar_content)
        return navbar

    def _add_action(self, menu: Any, label: str, callback: Any) -> QAction:
        action = QAction(label, self)
        action.triggered.connect(lambda checked=False, cb=callback: cb())
        menu.addAction(action)
        self.nav_actions[label] = action
        return action

    def _build_status_bar(self) -> None:
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setWordWrap(True)
        self.navbar_hint = QLabel("Alt+1..9 switch · Alt+S navigation")
        self.navbar_hint.setObjectName("Hint")
        bar = self.statusBar()
        bar.setObjectName("StatusBar")
        bar.setSizeGripEnabled(False)
        bar.addWidget(self.status_label, 1)
        bar.addPermanentWidget(self.navbar_hint)

    def _make_placeholder(self, title: str, detail: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading = QLabel(title)
        heading.setObjectName("Placeholder")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel(detail)
        sub.setObjectName("Placeholder")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        layout.addWidget(sub)
        return page

    def _make_privacy_page(self) -> QWidget:
        page = self._make_placeholder(
            "Privacy mode is on",
            "Conversation content is hidden. Turn it off to show your chats again.",
        )
        button = QPushButton("Show conversation content")
        button.setObjectName("SideButton")
        button.clicked.connect(self._disable_privacy)
        page.layout().addWidget(button)
        return page

    def _connect_services(self) -> None:
        if self.sessions is not None and hasattr(self.sessions, "statusChanged"):
            self.sessions.statusChanged.connect(self._on_session_status)
        if self.notifications is not None and hasattr(self.notifications, "openAccount"):
            self.notifications.openAccount.connect(self.switch_to_account)
        if self.notifications is not None and hasattr(self.notifications, "historyChanged"):
            self.notifications.historyChanged.connect(self._update_unread)
        if self.tray is not None:
            self.tray.openRequested.connect(self.show_normal)
            self.tray.quitRequested.connect(self.quit_app)
            self.tray.accountRequested.connect(self.switch_to_account)
            self.tray.focusToggled.connect(self.toggle_focus)
            self.tray.centerRequested.connect(self.open_notification_center)
            if hasattr(self.tray, "lockRequested"):
                self.tray.lockRequested.connect(self.lock)
        if self.theme is not None:
            self.theme.changed.connect(lambda _tokens: self._refresh_account_buttons())
        if self.reminder_scheduler is not None and hasattr(self.reminder_scheduler, "reminderDue"):
            self.reminder_scheduler.reminderDue.connect(self._on_reminder_due)

    # -- account list ------------------------------------------------------
    def _rebuild_accounts(self) -> None:
        while self.account_layout.count():
            item = self.account_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        self.account_buttons.clear()
        for index, account in enumerate(self.config.accounts):
            button = QPushButton(account.name)
            button.setObjectName("AccountButton")
            button.setCheckable(True)
            button.setMinimumWidth(90)
            button.clicked.connect(lambda checked=False, i=index: self.switch_account(i))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda _pos, i=index: self._account_context_menu(i)
            )
            self.account_layout.addWidget(button)
            self.account_buttons.append(button)
        self.account_layout.addStretch(1)
        self.account_content.adjustSize()
        self.account_content.setMinimumWidth(self.account_content.sizeHint().width())
        self._refresh_account_buttons()
        if self.tray is not None:
            self.tray.rebuild_accounts(self.config.accounts, self.sessions.status_map() if self.sessions else {})
            self.tray.set_focus_checked(self.config.settings.focus_mode)

    def _refresh_account_buttons(self) -> None:
        statuses = self.sessions.status_map() if self.sessions else {}
        for index, (button, account) in enumerate(zip(self.account_buttons, self.config.accounts)):
            status = statuses.get(account.id, "suspended")
            short = " 💤" if status == "suspended" else ""
            prefix = f"{index + 1}. " if index < 9 else ""
            button.setText(f"{prefix}{account.name}{short}")
            button.setToolTip(f"{account.name} — {STATUS_LABELS.get(status, status)} (page state)")
            button.setStyleSheet(
                f"QPushButton#AccountButton:checked {{ background-color: {account.accent}; color: #111b21; }}"
            )
        if self.focus_button is not None:
            self.focus_button.setText("Focus mode: ON" if self.config.settings.focus_mode else "Focus mode")

    @pyqtSlot(str, str)
    def _on_session_status(self, account_id: str, status: str) -> None:
        self._refresh_account_buttons()
        if self.tray is not None:
            self.tray.rebuild_accounts(self.config.accounts, self.sessions.status_map())

    def _account_context_menu(self, index: int) -> None:
        # A real, small action: open the settings dialog for the right-clicked account.
        if 0 <= index < len(self.config.accounts):
            self.switch_account(index)
            self.edit_active_account()

    # -- session hosting ---------------------------------------------------
    def _widget_for(self, account_id: str) -> QWidget | None:
        # QStackedWidget indices include the placeholder and privacy pages, so
        # account ids must be mapped to widgets, not to stack positions.
        existing = self._stack_widgets.get(account_id)
        if existing is not None:
            return existing
        try:
            widget = self.sessions.acquire(account_id)
        except Exception as exc:
            log.warning("Could not create session for %s: %s", account_id, exc)
            self.status_label.setText(f"Session unavailable: {exc}")
            return None
        self.stack.addWidget(widget)
        self._stack_widgets[account_id] = widget
        self._stack_ids.append(account_id)
        return widget

    @pyqtSlot(int)
    def switch_account(self, index: int) -> None:
        if not (0 <= index < len(self.config.accounts)):
            return
        account = self.config.accounts[index]
        if account.id in self.detached:
            self.sessions.mark_active(account.id)
            window = self.detached[account.id]
            window.showNormal()
            window.raise_()
            window.activateWindow()
            return
        widget = self._widget_for(account.id)
        if widget is not None:
            self.stack.setCurrentWidget(widget)
        self.sessions.mark_active(account.id)
        if self.config.settings.privacy_mode:
            self.stack.setCurrentWidget(self.privacy_page)
        for i, button in enumerate(self.account_buttons):
            button.setChecked(i == index)
        self._refresh_account_buttons()
        self.status_label.setText(f"{account.name}: {STATUS_LABELS.get(self.sessions.status_map().get(account.id, 'suspended'), '')}")

    @pyqtSlot(str)
    def switch_to_account(self, account_id: str) -> None:
        for index, account in enumerate(self.config.accounts):
            if account.id == account_id:
                self.show_normal()
                self.switch_account(index)
                return

    def next_account(self) -> None:
        if len(self.config.accounts) > 1:
            self.switch_account((self._current_index() + 1) % len(self.config.accounts))

    def previous_account(self) -> None:
        if len(self.config.accounts) > 1:
            self.switch_account((self._current_index() - 1) % len(self.config.accounts))

    def _current_index(self) -> int:
        active_id = getattr(self.sessions, "active_id", None)
        for i, account in enumerate(self.config.accounts):
            if account.id == active_id:
                return i
        current = self.stack.currentWidget()
        for i, account in enumerate(self.config.accounts):
            if self._stack_widgets.get(account.id) is current:
                return i
        return 0

    # -- account CRUD ------------------------------------------------------
    def add_account(self) -> None:
        dialog = AccountDialog(
            sound_tester=self.notifications.test_sound if self.notifications else None,
            parent=self,
            isolation_enabled=self.config.settings.process_isolation_enabled,
        )
        if dialog.exec() != AccountDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        name = values.pop("name")
        try:
            account = self.registry.add(name, **values)
        except ValueError as exc:
            QMessageBox.warning(self, "Add account", str(exc))
            return
        self._rebuild_accounts()
        self.switch_account(len(self.config.accounts) - 1)
        self.status_label.setText(f"Added {account.name}")

    def edit_active_account(self) -> None:
        account = self.config.accounts[self._current_index()] if self.config.accounts else None
        if account is None:
            return
        dialog = AccountDialog(
            account,
            sound_tester=self.notifications.test_sound if self.notifications else None,
            parent=self,
            isolation_enabled=self.config.settings.process_isolation_enabled,
        )
        if dialog.exec() == AccountDialog.DialogCode.Accepted:
            self.registry.update(account.id, **dialog.values())
            self._rebuild_accounts()

    def remove_active(self) -> None:
        if not self.config.accounts:
            return
        index = self._current_index()
        account = self.config.accounts[index]
        answer = QMessageBox.question(
            self, "Remove account",
            f"Remove “{account.name}” and delete its saved WhatsApp session?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if account.id in self.detached:
            self.detached.pop(account.id).close()
        if account.id in self._stack_widgets:
            widget = self._stack_widgets.pop(account.id)
            self.stack.removeWidget(widget)
            if account.id in self._stack_ids:
                self._stack_ids.remove(account.id)
        self.registry.remove(account.id)
        self.sessions.release(account.id, purge=True)
        self._rebuild_accounts()
        if self.config.accounts:
            self.switch_account(min(index, len(self.config.accounts) - 1))
        else:
            self.stack.setCurrentWidget(self.placeholder)
        self.status_label.setText(f"Removed {account.name}")

    # -- actions -----------------------------------------------------------
    def reload_active(self) -> None:
        account = self.config.accounts[self._current_index()] if self.config.accounts else None
        if account and self.sessions:
            self.sessions.reload(account.id)

    def free_memory(self) -> None:
        count = self.sessions.free_inactive_memory() if self.sessions else 0
        self._refresh_account_buttons()
        self.status_label.setText(f"Suspended {count} inactive account(s); caches cleared")

    def toggle_navbar(self) -> None:
        """Collapse the top menu/account rows while keeping the header visible."""
        # Do not derive state from isVisible(): a hidden parent window makes
        # child widgets report false even when they are not explicitly hidden.
        self.navbar_expanded = not self.navbar_expanded
        self.menu_bar.setVisible(self.navbar_expanded)
        self.navbar_content.setVisible(self.navbar_expanded)
        self.toggle_btn.setText("▲" if self.navbar_expanded else "▼")

    def toggle_sidebar(self) -> None:
        # Backward-compatible name for the shortcut/D-Bus integrations.
        self.toggle_navbar()

    def toggle_focus(self) -> None:
        self.config.settings.focus_mode = not self.config.settings.focus_mode
        self.store.save()
        if self.tray:
            self.tray.set_focus_checked(self.config.settings.focus_mode)
        self._refresh_account_buttons()
        self.status_label.setText("Focus mode on" if self.config.settings.focus_mode else "Focus mode off")

    def open_preferences(self) -> None:
        dialog = PreferencesDialog(
            self.config, self.store, self.autostart,
            on_clear_data=self.clear_session_data, parent=self,
        )
        if dialog.exec() != PreferencesDialog.DialogCode.Accepted:
            return
        if dialog.change_report.get("theme_changed"):
            if self.theme:
                self.theme.apply()
            if hasattr(self.plugin_manager, "clear_theme"):
                self.plugin_manager.clear_theme()
        if self.notifications:
            self.notifications.history.set_limit(self.config.settings.notification_history_limit)
        if dialog.change_report.get("restart_required"):
            QMessageBox.information(
                self, "Restart required",
                "Proxy changes apply to the whole application process and take "
                "effect the next time WhatsDuo starts.",
            )
        if dialog.change_report.get("ai_changed"):
            self.ai_assistant = build_ai_assistant(self.config.settings, self.secret_store)
        if dialog.change_report.get("isolation_changed"):
            self.status_label.setText(
                "Isolated workspace enabled — open it from Tools → Isolated processes"
                if self.config.settings.process_isolation_enabled
                else "Isolated workspace disabled"
            )
        self._rebuild_accounts()
        self._apply_privacy_state()
        self.status_label.setText("Preferences saved")

    def open_notification_center(self) -> None:
        if not self.notifications:
            return
        dialog = NotificationCenterDialog(self.notifications, self.registry, self)
        dialog.accountRequested.connect(self.switch_to_account)
        dialog.exec()

    def open_downloads(self) -> None:
        if self.downloads:
            DownloadsDialog(self.downloads, self).exec()

    # -- Phase 2: in-page find, templates, reminders -----------------------
    def open_find(self) -> None:
        account = self.config.accounts[self._current_index()] if self.config.accounts else None
        if account is None:
            self.status_label.setText("Add an account before searching.")
            return
        if hasattr(self.sessions, "supports_page_search") and not self.sessions.supports_page_search(account.id):
            self.status_label.setText("This provider does not support in-page search.")
            return
        self.find_bar.show_focus()

    @pyqtSlot(str, bool, bool)
    def _on_find_requested(self, text: str, forward: bool, case_sensitive: bool) -> None:
        account = self.config.accounts[self._current_index()] if self.config.accounts else None
        if account is None:
            return
        if not text:
            self.find_bar.set_match_state(None)
            if hasattr(self.sessions, "clear_find"):
                self.sessions.clear_find(account.id)
            return
        callback = lambda found: self.find_bar.set_match_state(bool(found))
        ok = self.sessions.find_text(
            account.id, text, forward=forward, case_sensitive=case_sensitive, callback=callback
        )
        if not ok:
            self.find_bar.set_match_state(False)

    def _on_find_closed(self) -> None:
        account = self.config.accounts[self._current_index()] if self.config.accounts else None
        if account and hasattr(self.sessions, "clear_find"):
            self.sessions.clear_find(account.id)
        self.stack.setFocus()

    def open_templates(self) -> None:
        TemplatesDialog(self.templates, self.store.save, self).exec()

    def open_reminders(self) -> None:
        RemindersDialog(self.reminders, self.config.accounts, self.store.save, self).exec()

    # -- Phase 4a: consent-gated AI text tools ------------------------------
    def open_ai_tools(self) -> None:
        AIDialog(
            self.config.settings,
            self.ai_assistant,
            on_change=self.store.save,
            parent=self,
        ).exec()

    # -- Phase 4b: isolated worker processes and official-API prototype ----
    def open_isolated_workspace(self) -> None:
        if not self.config.settings.process_isolation_enabled:
            QMessageBox.information(
                self, "Isolated processes",
                "Enable the opt-in workspace in Preferences → Network first. "
                "The default embedded views cannot honour per-account proxies "
                "because QtWebEngine proxy flags are process-wide.",
            )
            return
        window = self._isolated_workspace
        if window is not None:
            window.showNormal()
            window.raise_()
            window.activateWindow()
            return
        window = IsolatedWorkspaceWindow(
            self.config, self.store, self.config.settings, self
        )
        self._isolated_workspace = window
        window.destroyed.connect(self._on_workspace_destroyed)
        window.show()

    @pyqtSlot()
    def _on_workspace_destroyed(self) -> None:
        self._isolated_workspace = None

    def open_matrix_prototype(self) -> None:
        MatrixDialog(
            self.config.settings,
            secret_store=self.secret_store,
            on_change=self.store.save,
            parent=self,
        ).exec()

    # -- Phase 5a: signed declarative ecosystem and verified updates ------
    def refresh_plugin_panels(self) -> None:
        """Render enabled signed panels in the top strip as read-only plain text."""
        while self.plugin_panel_layout.count():
            item = self.plugin_panel_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        panels = self.plugin_manager.panels()[:3]
        self.plugin_panel_row.setVisible(bool(panels))
        if not panels:
            return
        heading = QLabel("Signed plugin panels")
        heading.setObjectName("Hint")
        self.plugin_panel_layout.addWidget(heading)
        for panel in panels:
            label = QLabel(f"{panel['title']}\n{panel['text']}")
            label.setObjectName("Hint")
            label.setWordWrap(True)
            label.setMaximumWidth(280)
            label.setTextFormat(Qt.TextFormat.PlainText)
            self.plugin_panel_layout.addWidget(label)
        self.plugin_panel_layout.addStretch(1)

    def apply_active_theme(self) -> None:
        """Reapply a verified signed theme after the built-in theme is set."""
        if self.theme is None or not hasattr(self.plugin_manager, "active_theme_tokens"):
            return
        tokens = self.plugin_manager.active_theme_tokens()
        if tokens:
            self.theme.apply_custom(tokens)

    def open_plugins(self) -> None:
        PluginDialog(self.plugin_manager, self.theme, self).exec()
        self.refresh_plugin_panels()
        self.status_label.setText("Plugin registry updated")

    def open_updates(self) -> None:
        UpdateDialog(
            self.config.settings,
            TRUSTED_RELEASE_KEYS,
            on_change=self.store.save,
            parent=self,
        ).exec()

    # -- Phase 3: encrypted backups, secure wipe, permission audit --------
    def open_security_center(self) -> None:
        SecurityDialog(
            self.config,
            self.store,
            self.registry,
            on_create_backup=self.create_backup,
            on_restore_backup=self.restore_backup,
            on_secure_clear_data=self.secure_clear_session_data,
            on_permission_change=self.store.save,
            parent=self,
        ).exec()

    def create_backup(self, path: Path, passphrase: str) -> dict[str, Any]:
        from ..core.backup import create_backup as write_backup

        meta = write_backup(self.config, path, passphrase)
        self.status_label.setText(f"Encrypted backup created: {Path(path).name}")
        return meta

    def restore_backup(self, path: Path, passphrase: str) -> dict[str, Any]:
        from ..core.backup import read_backup

        restored, meta = read_backup(path, passphrase)
        # Mutate in place: every store and the account registry hold references
        # to this config's lists and settings object.
        self.config.replace_from(restored)
        self.store.save()
        self._reset_after_config_reload()
        self.status_label.setText("Encrypted backup restored")
        return meta

    def _reset_after_config_reload(self) -> None:
        if self.notifications is not None and hasattr(self.notifications, "history"):
            self.notifications.history.set_limit(self.config.settings.notification_history_limit)
        if self.theme is not None and hasattr(self.theme, "apply"):
            self.theme.apply()
        self.ai_assistant = build_ai_assistant(self.config.settings, self.secret_store)
        self._reset_session_widgets()
        self._rebuild_accounts()
        self._apply_privacy_state()

    def _reset_session_widgets(self) -> None:
        """Release all session widgets before rebuilding after a config reload."""
        for window in list(self.detached.values()):
            try:
                window.returning.disconnect(self._return_widget)
            except (TypeError, RuntimeError):
                pass
            window.close()
            window.deleteLater()
        self.detached.clear()
        if hasattr(self.sessions, "release_all"):
            self.sessions.release_all()
        for widget in list(self._stack_widgets.values()):
            self.stack.removeWidget(widget)
            widget.setParent(None)
            widget.deleteLater()
        self._stack_widgets.clear()
        self._stack_ids.clear()
        self.stack.setCurrentWidget(self.placeholder)
        QApplication.processEvents()

    def secure_clear_session_data(self) -> dict[str, Any]:
        if self._isolated_workspace is not None:
            self._isolated_workspace.close()
            self._isolated_workspace = None
        if hasattr(self.sessions, "secure_clear_all_data"):
            report: dict[str, Any] = self.sessions.secure_clear_all_data()
        else:  # pragma: no cover - defensive fallback for injected test doubles
            report = {
                "accounts": 0, "files": 0, "overwritten": 0, "skipped_large": 0,
                "directories": 0, "bytes_overwritten": 0, "errors": [],
            }
        self._reset_session_widgets()
        self._rebuild_accounts()
        self._apply_privacy_state()
        self.store.save()
        self.status_label.setText("Secure wipe complete; scan QR codes again")
        return report

    @pyqtSlot(object)
    def _on_reminder_due(self, reminder: object) -> None:
        account_id = str(getattr(reminder, "account_id", ""))
        account = self.config.account_by_id(account_id)
        if account is None or self.notifications is None:
            return
        if hasattr(self.notifications, "notify_reminder"):
            self.notifications.notify_reminder(account, reminder)
            self.status_label.setText(f"Reminder: {getattr(reminder, 'title', '')}")

    def clear_session_data(self) -> None:
        if self._isolated_workspace is not None and hasattr(
            self._isolated_workspace, "clear_all_data"
        ):
            self._isolated_workspace.clear_all_data()
        if hasattr(self.sessions, "clear_all_data"):
            self.sessions.clear_all_data()
        self.store.save()
        self.status_label.setText("Caches and session cookies cleared")

    def _disable_privacy(self) -> None:
        self.config.settings.privacy_mode = False
        self.store.save()
        self._apply_privacy_state()

    def _apply_privacy_state(self) -> None:
        if self.config.settings.privacy_mode:
            self.stack.setCurrentWidget(self.privacy_page)
        elif self.config.accounts:
            self.switch_account(self._current_index())
        else:
            self.stack.setCurrentWidget(self.placeholder)

    # -- detached windows --------------------------------------------------
    def _detach(self, mini: bool) -> None:
        if not self.config.accounts:
            return
        account = self.config.accounts[self._current_index()]
        if account.id in self.detached:
            self.detached[account.id].showNormal()
            return
        if account.id not in self._stack_widgets:
            return
        widget = self._stack_widgets.pop(account.id)
        self.stack.removeWidget(widget)
        if account.id in self._stack_ids:
            self._stack_ids.remove(account.id)
        widget.setParent(None)
        window = DetachedWindow(widget, account.id, account.name, self.windowIcon(), mini=mini, parent=self)
        window.returning.connect(self._return_widget)
        self.detached[account.id] = window
        if not self._stack_ids:
            self.stack.setCurrentWidget(self.placeholder)
        else:
            first_id = self._stack_ids[0]
            for index, acc in enumerate(self.config.accounts):
                if acc.id == first_id:
                    self.switch_account(index)
                    break

    def detach_active(self) -> None:
        self._detach(False)

    def detach_mini(self) -> None:
        self._detach(True)

    @pyqtSlot(object, str)
    def _return_widget(self, widget: QWidget, account_id: str) -> None:
        self.detached.pop(account_id, None)
        self.stack.addWidget(widget)
        self._stack_widgets[account_id] = widget
        self._stack_ids.append(account_id)
        self.switch_to_account(account_id)

    # -- lock --------------------------------------------------------------
    def _verify_pin(self, pin: str) -> bool:
        return verify_pin(pin, self.config.pin)

    def lock(self) -> None:
        if not self.config.settings.lock_enabled or not self.config.pin:
            self.status_label.setText("App lock is disabled (enable it in Preferences)")
            return
        self._locked = True
        self.stack.hide()
        # The status bar sits outside the central widget, so the overlay does
        # not cover it. Hide it while locked to avoid leaking account/status
        # text next to the PIN screen.
        self.statusBar().hide()
        self.lock_overlay.setGeometry(self.central.rect())
        self.lock_overlay.show()
        self.lock_overlay.raise_()
        self.lock_overlay.reset()

    def _unlock(self) -> None:
        self._locked = False
        self.lock_overlay.hide()
        self.stack.show()
        self.statusBar().show()
        self._last_activity = time.monotonic()

    def _check_inactivity(self) -> None:
        minutes = self.config.settings.lock_timeout_minutes
        if (
            self.config.settings.lock_enabled
            and minutes > 0
            and not self._locked
            and time.monotonic() - self._last_activity > minutes * 60
        ):
            self.lock()

    # -- tray / window lifecycle ------------------------------------------
    @pyqtSlot()
    def show_normal(self) -> None:
        self.show()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_idle_tick(self) -> None:
        if self.sessions and hasattr(self.sessions, "suspend_idle"):
            count = self.sessions.suspend_idle()
            if count:
                self._refresh_account_buttons()
                self.status_label.setText(f"Suspended {count} idle account(s)")

    def _update_unread(self) -> None:
        if self.tray and self.notifications:
            self.tray.set_unread(self.notifications.history.unread())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.lock_overlay.isVisible():
            self.lock_overlay.setGeometry(self.central.rect())

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self.config.settings.minimize_to_tray
            and self.tray is not None
        ):
            QTimer.singleShot(0, self.hide)

    def closeEvent(self, event) -> None:
        if self.config.settings.close_to_tray and self.tray is not None:
            event.ignore()
            self.hide()
            return
        event.accept()
        self.quit_app()

    @pyqtSlot()
    def quit_app(self) -> None:
        if self._isolated_workspace is not None:
            self._isolated_workspace.close()
            self._isolated_workspace = None
        if self.reminder_scheduler is not None and hasattr(self.reminder_scheduler, "stop"):
            self.reminder_scheduler.stop()
        if hasattr(self.sessions, "release_all"):
            self.sessions.release_all()
        self.store.save()
        QApplication.instance().quit()

    # -- keyboard ----------------------------------------------------------
    def eventFilter(self, obj, event) -> bool:
        if event.type() in (
            QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseMove, QEvent.Type.Wheel,
        ):
            self._last_activity = time.monotonic()
        if event.type() != QEvent.Type.KeyPress or self._locked:
            return super().eventFilter(obj, event)
        if not self.isActiveWindow():
            return super().eventFilter(obj, event)

        focus = QApplication.focusWidget()
        focus_class = focus.metaObject().className() if focus else ""
        in_web_view = "QWebEngine" in focus_class
        sequence = QKeySequence(event.keyCombination()).toString()
        modifiers = event.modifiers()
        # Do not steal Ctrl/Cmd shortcuts from the WhatsApp Web page (bug B8).
        if in_web_view and (modifiers & Qt.KeyboardModifier.ControlModifier):
            return super().eventFilter(obj, event)

        shortcuts = self.config.settings.shortcuts
        if Qt.Key.Key_1 <= event.key() <= Qt.Key.Key_9 and (modifiers & Qt.KeyboardModifier.AltModifier):
            index = event.key() - Qt.Key.Key_1
            if index < len(self.account_buttons):
                self.switch_account(index)
                return True
        if sequence == shortcuts.get("next_account"):
            self.next_account()
            return True
        if sequence == shortcuts.get("previous_account"):
            self.previous_account()
            return True
        if sequence == shortcuts.get("toggle_sidebar"):
            self.toggle_navbar()
            return True
        if sequence == shortcuts.get("reload"):
            self.reload_active()
            return True
        if sequence == shortcuts.get("lock"):
            self.lock()
            return True
        if sequence == shortcuts.get("focus_mode"):
            self.toggle_focus()
            return True
        if sequence == shortcuts.get("notification_center"):
            self.open_notification_center()
            return True
        if sequence == shortcuts.get("find_in_page"):
            self.open_find()
            return True
        if sequence == shortcuts.get("templates"):
            self.open_templates()
            return True
        if sequence == shortcuts.get("reminders"):
            self.open_reminders()
            return True
        if sequence == shortcuts.get("security_center"):
            self.open_security_center()
            return True
        if sequence == shortcuts.get("ai_tools"):
            self.open_ai_tools()
            return True
        if sequence == shortcuts.get("process_workspace"):
            self.open_isolated_workspace()
            return True
        if sequence == shortcuts.get("plugins"):
            self.open_plugins()
            return True
        return super().eventFilter(obj, event)
