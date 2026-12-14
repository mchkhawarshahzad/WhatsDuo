"""Main application window.

This module deliberately does not import QtWebEngine: it talks to a
``SessionManager`` through a small interface, which makes the window logic
testable offscreen with a fake session provider.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
from pathlib import Path
from typing import Any

from PyQt6.QtCore import PYQT_VERSION_STR, QEvent, Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMenuBar, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__
from ..core.accounts import AccountRegistry
from ..core.commands import Command, CommandUsageStore
from ..core.config import ConfigStore
from ..core.ecosystem import PluginManager
from ..core.config_conformance import (
    MAX_REPORT_BYTES as MAX_CONFIG_CONFORMANCE_REPORT_BYTES,
    ConfigConformanceError,
    apply_config_conformance_plan,
    build_config_conformance_report,
    config_conformance_context_from_root,
    export_config_conformance_report,
    validate_config_conformance_markdown,
    validate_config_conformance_report,
)
from ..core.data_lifecycle import (
    DataLifecycleError,
    MAX_REPORT_BYTES as MAX_LIFECYCLE_REPORT_BYTES,
    RetentionPolicy,
    apply_retention_plan,
    build_data_lifecycle_report,
    data_lifecycle_context_from_root,
    export_data_lifecycle_report,
    validate_data_lifecycle_markdown,
    validate_data_lifecycle_report,
)
from ..core.session_integrity import (
    MAX_REPORT_BYTES as MAX_SESSION_INTEGRITY_REPORT_BYTES,
    SessionIntegrityError,
    SessionIntegrityPolicy,
    apply_session_integrity_plan,
    build_session_integrity_report,
    export_session_integrity_report,
    session_integrity_context_from_root,
    validate_session_integrity_markdown,
    validate_session_integrity_report,
)
from ..core.health_report import (
    MAX_REPORT_BYTES,
    HealthReportError,
    build_health_report as build_health_report_document,
    export_health_report as export_health_report_document,
    health_report_context_from_root,
    validate_health_report,
    validate_health_report_markdown,
)
from ..core.focus import is_quiet_now
from ..core.models import AppConfig
from ..core.notification_routing import NotificationRouter, RoutingContext
from ..core.performance import discover_renderers
from ..core.phase6 import default_phase6_services
from ..core.reminders import ReminderStore
from ..core.security import SecretStore, verify_pin
from ..core.templates import TemplateStore
from ..providers.ai import build_ai_assistant
from ..desktop.autostart import AutostartManager
from ..desktop.icons import app_icon
from ..desktop.phase6 import (
    NetworkDiagnosticsService, PerformanceService, SessionRecoveryService,
    WorkspaceScheduler,
)
from ..desktop.theme import ThemeManager
from ..ecosystem.keys import TRUSTED_PLUGIN_KEYS, TRUSTED_RELEASE_KEYS
from .detached_window import DetachedWindow
from .phase6_dialogs import CommandCenterDialog, CommandPalette
from .dialogs import (
    AccountDialog, DownloadsDialog, NotificationCenterDialog, PreferencesDialog, show_about,
)
from .ai_dialog import AIDialog
from .matrix_dialog import MatrixDialog
from .whatsapp_business_dialog import WhatsAppBusinessDialog
from .plugin_dialog import PluginDialog
from .account_sidebar import (
    MIN_CONTENT_WIDTH, RESPONSIVE_BREAKPOINT, SIDEBAR_DEFAULT_WIDTH,
    SIDEBAR_MAX_WIDTH, SIDEBAR_MIN_WIDTH, AccountSidebarPanel,
    AccountSidebarSnapshot, format_bytes, permission_summary,
    profile_health_from_state,
)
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
    "blank": "□ Blank page",
    "external": "↗ External",
}

# Upper bound for the sidebar's cache-size walk so a huge cache directory can
# never block the UI thread.
_CACHE_SIZE_LIMIT = 4096
_CACHE_SIZE_MAX_BYTES = 8 * 1024 * 1024 * 1024


def _directory_size(path: object, *, limit: int = _CACHE_SIZE_LIMIT) -> int:
    """Return a bounded on-disk size in bytes for a cache directory."""
    from pathlib import Path

    try:
        root = Path(str(path))
        if not root.is_dir():
            return 0
        total = 0
        seen = 0
        for entry in root.rglob("*"):
            seen += 1
            if seen > limit or total >= _CACHE_SIZE_MAX_BYTES:
                break
            try:
                if entry.is_file() and not entry.is_symlink():
                    total += entry.stat().st_size
            except OSError:
                continue
        return total
    except Exception:
        return 0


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
        phase6: Any | None = None,
        startup_ms: int = 0,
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
        self.phase6 = phase6 if phase6 is not None else default_phase6_services(self.store, self.config)
        self.phase6_state = {
            "startup_ms": max(0, int(startup_ms)),
            "account_load_ms": 0,
            "last_account_switch_at": time.monotonic(),
        }
        self._workspace_view = None
        self._workspace_shortcuts = dict(self.config.settings.shortcuts)
        self._always_on_top = False
        self._phase6_shutdown = False
        self._phase6_quiet_rule_active = False
        self._last_recovery_notification = 0.0
        self.command_palette: CommandPalette | None = None
        self.command_shortcut: QShortcut | None = None
        self._last_data_lifecycle_report: dict[str, Any] | None = None
        self._last_session_integrity_report: dict[str, Any] | None = None
        self._last_config_conformance_report: dict[str, Any] | None = None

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
        self.status_message = ""
        # Contextual account sidebar state (Phase 4). ``_sidebar_intent`` is
        # the user's own visibility choice; ``_sidebar_auto_hidden`` records a
        # responsive collapse on a narrow window so it can be restored.
        self._sidebar_intent = bool(getattr(self.config.settings, "account_sidebar_visible", True))
        self._sidebar_auto_hidden = False
        self._sidebar_saving = False
        # Tracked explicitly: QWidget.isVisible() is false whenever any ancestor
        # is hidden, so it cannot record our own show/hide intent.
        self._sidebar_shown = False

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

        # The conversation stays the primary workspace; the contextual account
        # panel sits to its right in a splitter so the user can resize or
        # collapse it without touching any Chromium profile.
        self.body_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.body_splitter.setObjectName("AccountBodySplitter")
        self.body_splitter.addWidget(self.content_area)
        self.account_sidebar = AccountSidebarPanel()
        self.body_splitter.addWidget(self.account_sidebar)
        # Collapsible flags must be set after the widgets exist, otherwise
        # Qt reports "Index out of range" and ignores them.
        self.body_splitter.setChildrenCollapsible(False)
        self.body_splitter.setCollapsible(0, False)
        self.body_splitter.setCollapsible(1, False)
        self.body_splitter.setStretchFactor(0, 1)
        self.body_splitter.setStretchFactor(1, 0)
        self.body_splitter.setHandleWidth(1)

        # A collapsed panel must still be reachable with the mouse. This thin
        # edge button mirrors the navbar's persistent toggle: it is shown only
        # while the panel is hidden, so the user always has a click target to
        # bring it back (View → Account panel and Alt+Shift+S work too).
        self.sidebar_restore_button = QPushButton("‹")
        self.sidebar_restore_button.setObjectName("AccountSidebarRestore")
        self.sidebar_restore_button.setAccessibleName("Show account panel")
        self.sidebar_restore_button.setToolTip("Show the account panel")
        self.sidebar_restore_button.setFixedWidth(20)
        self.sidebar_restore_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
        )
        self.sidebar_restore_button.setVisible(False)
        self.sidebar_restore_button.clicked.connect(self._expand_account_sidebar)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)
        body_row.addWidget(self.body_splitter, 1)
        body_row.addWidget(self.sidebar_restore_button, 0)
        main_layout.addLayout(body_row, 1)

        self.account_sidebar.collapseRequested.connect(self._collapse_account_sidebar)
        self.account_sidebar.actionRequested.connect(self._on_account_sidebar_action)
        self.body_splitter.splitterMoved.connect(self._on_sidebar_splitter_moved)

        self.lock_overlay = LockOverlay(self._verify_pin, self.central)
        self.lock_overlay.hide()
        self.lock_overlay.unlocked.connect(self._unlock)

        self._connect_services()
        self._setup_phase6()
        self._rebuild_accounts()
        self._apply_privacy_state()
        self._apply_active_workspace(initial=True)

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
        self.workspace_label = QLabel("Workspace: Default")
        self.workspace_label.setObjectName("StatusLabel")
        self.workspace_label.setToolTip("Active local workspace profile")
        header_layout.addWidget(self.workspace_label)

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

        workspaces = self.menu_bar.addMenu("&Workspaces")
        self.nav_menus["workspaces"] = workspaces
        self._add_action(workspaces, "Manage workspaces…", lambda: self.open_command_center("Workspaces"))
        self._add_action(workspaces, "Create workspace", self.create_workspace)
        self._add_action(workspaces, "Create example workspaces", self.create_example_workspaces)
        self.workspace_switch_menu = workspaces.addMenu("Switch workspace")
        self._add_action(workspaces, "Resume automatic schedule", self.resume_workspace_schedule)

        command_center = self.menu_bar.addMenu("Command &Center")
        self.nav_menus["command_center"] = command_center
        self._add_action(command_center, "Command palette…", self.open_command_palette)
        self._add_action(command_center, "Open Command Center", lambda: self.open_command_center())
        self._add_action(command_center, "Notifications…", self.open_notification_center)
        self._add_action(command_center, "Network Intelligence…", lambda: self.open_command_center("Network Intelligence"))
        self._add_action(command_center, "Session Recovery…", lambda: self.open_command_center("Session Recovery"))
        self._add_action(command_center, "Performance…", lambda: self.open_command_center("Performance"))
        self._add_action(command_center, "Automation…", lambda: self.open_command_center("Automation"))
        self._add_action(command_center, "Health report…", lambda: self.open_command_center("Health Report"))
        self._add_action(command_center, "Data lifecycle…", lambda: self.open_command_center("Data Lifecycle"))
        self._add_action(command_center, "Session integrity…", lambda: self.open_command_center("Session Integrity"))
        self._add_action(command_center, "Config conformance…", lambda: self.open_command_center("Config Conformance"))
        self._add_action(command_center, "Privacy & restrictions…", lambda: self.open_command_center("Privacy"))
        self._add_action(command_center, "Settings & local state…", lambda: self.open_command_center("Settings"))

        tools = self.menu_bar.addMenu("&Tools")
        self.nav_menus["tools"] = tools
        self._add_action(tools, "Templates", self.open_templates)
        self._add_action(tools, "Reminders", self.open_reminders)
        self._add_action(tools, "Downloads", self.open_downloads)
        self._add_action(tools, "AI text tools", self.open_ai_tools)
        self._add_action(tools, "Isolated processes", self.open_isolated_workspace)
        self._add_action(tools, "Matrix API prototype", self.open_matrix_prototype)
        self._add_action(tools, "WhatsApp Business API", self.open_whatsapp_business)
        self._add_action(tools, "Verify a health report…", self.verify_health_report)
        self._add_action(tools, "Verify a data lifecycle report…", self.verify_data_lifecycle_report)
        self._add_action(tools, "Verify a session integrity report…", self.verify_session_integrity_report)
        self._add_action(tools, "Verify a config conformance report…", self.verify_config_conformance_report)

        view = self.menu_bar.addMenu("&View")
        self.nav_menus["view"] = view
        self._add_action(view, "Account panel", self.toggle_account_sidebar)
        self.account_panel_action = self.nav_actions["Account panel"]
        self.account_panel_action.setCheckable(True)
        self.account_panel_action.setChecked(self._sidebar_shown)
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

    def _set_status(self, message: str) -> None:
        """Record transient status text without showing a bottom status bar."""
        self.status_message = message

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
            if hasattr(self.tray, "workspaceRequested"):
                self.tray.workspaceRequested.connect(self._on_tray_workspace_requested)
        if self.theme is not None:
            self.theme.changed.connect(self._on_theme_changed)
        if self.reminder_scheduler is not None and hasattr(self.reminder_scheduler, "reminderDue"):
            self.reminder_scheduler.reminderDue.connect(self._on_reminder_due)

    def _on_tray_workspace_requested(self, workspace_id: Any) -> None:
        self.apply_workspace(workspace_id, manual=True)

    def _on_theme_changed(self, *_tokens: Any) -> None:
        self._refresh_account_buttons()

    # -- Phase 6: command centre, workspaces and local intelligence --------
    def _setup_phase6(self) -> None:
        services = self.phase6
        services.routing.set_enabled(self.config.settings.notification_routing_enabled)
        router = NotificationRouter(services.routing)
        if self.notifications is not None and hasattr(self.notifications, "set_router"):
            self.notifications.set_router(router, self._routing_context)
        services.recovery_service = SessionRecoveryService(
            services.recovery, self.sessions, self.config.settings, self
        )
        services.recovery_service.failure.connect(self._on_recovery_failure)
        services.diagnostics_service = NetworkDiagnosticsService(
            services.diagnostics, services.diagnostics_history, self
        )
        services.performance_service = PerformanceService(
            services.performance, services.performance_history, self.config.settings,
            self._phase6_state_provider, self._phase6_is_idle, self,
        )
        services.scheduler = WorkspaceScheduler(
            services.schedules, self.config.settings,
            lambda: services.workspaces.active_id(), self,
        )
        services.scheduler.activated.connect(self._on_schedule_activated)
        self.command_shortcut = QShortcut(
            QKeySequence(self.config.settings.shortcuts.get("command_palette", "Ctrl+K")), self
        )
        self.command_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self.command_shortcut.activated.connect(self.open_command_palette)
        self._register_commands()

    def _effective_shortcuts(self) -> dict[str, str]:
        return dict(self._workspace_shortcuts or self.config.settings.shortcuts)

    def _workspace_accounts(self) -> list[Any]:
        accounts = list(self.config.accounts)
        if self.phase6 is None:
            return accounts
        services = self.phase6
        services.workspaces.ensure_new_accounts(accounts)
        profile = services.workspaces.active_profile(accounts)
        return services.workspaces.visible_accounts(accounts, profile)

    def _active_account(self) -> Any | None:
        accounts = self._workspace_accounts()
        index = self._current_index()
        return accounts[index] if 0 <= index < len(accounts) else None

    def _register_commands(self) -> None:
        """Register all real actions in the central, UI-independent registry."""
        registry = self.phase6.commands
        for command in list(registry.commands()):
            if command.id.startswith(("account.switch.", "workspace.switch.")):
                registry.unregister(command.id)
        shortcuts = self._effective_shortcuts()
        has_accounts = lambda ctx: ctx.get("accounts", 0) > 0
        has_failure = lambda ctx: ctx.get("failed_accounts", 0) > 0

        def add(
            command_id: str, name: str, description: str, category: str,
            keywords: tuple[str, ...], callback: Any, shortcut_key: str = "",
            available: Any = None,
        ) -> None:
            registry.register(Command(
                id=command_id, name=name, description=description,
                category=category, keywords=keywords,
                shortcut=shortcuts.get(shortcut_key, "") if shortcut_key else "",
                callback=callback, available=available,
            ))

        add("command.palette", "Open command palette", "Search every available action", "Commands",
            ("palette", "search", "run"), self.open_command_palette, "command_palette")
        add("command.center", "Open Command Center", "Workspaces, insights, automation and privacy", "Commands",
            ("command", "center", "insights"), lambda: self.open_command_center(), "command_center")
        add("accounts.add", "Add account", "Create an isolated account session", "Accounts",
            ("account", "create", "add"), self.add_account)
        add("accounts.settings", "Account settings", "Edit the active account", "Accounts",
            ("account", "settings", "mute"), self.edit_active_account, available=has_accounts)
        add("accounts.sidebar", "Toggle account panel", "Show or hide the contextual account panel", "Accounts",
            ("account", "panel", "sidebar", "context"), self.toggle_account_sidebar, "account_sidebar")
        add("accounts.next", "Next account", "Switch to the next visible account", "Accounts",
            ("account", "next"), self.next_account, "next_account", has_accounts)
        add("accounts.previous", "Previous account", "Switch to the previous visible account", "Accounts",
            ("account", "previous"), self.previous_account, "previous_account", has_accounts)
        for account in self.config.accounts:
            add(
                f"account.switch.{account.id}", f"Switch to {account.name}",
                "Focus an account; its workspace is activated if needed", "Accounts",
                ("switch", "account", account.name.casefold()),
                lambda account_id=account.id: self.switch_to_account(account_id),
            )
        add("settings.preferences", "Application settings", "Open Preferences", "Settings",
            ("settings", "preferences"), self.open_preferences)
        add("settings.privacy", "Privacy settings", "Security & backup, permissions and privacy policy", "Settings",
            ("privacy", "security", "backup"), self.open_security_center, "security_center")
        add("settings.shortcuts", "Keyboard shortcuts", "Edit in-app shortcuts", "Settings",
            ("keyboard", "shortcuts"), self.open_preferences)
        add("settings.plugins", "Plugins & themes", "Signed declarative packages and theme tokens", "Settings",
            ("plugins", "themes"), self.open_plugins, "plugins")
        add("tools.notification_center", "Open notification centre", "Review local notification history", "Tools",
            ("notifications", "history", "centre"), self.open_notification_center, "notification_center")
        add("tools.downloads", "Download manager", "Open downloads with progress and file actions", "Tools",
            ("downloads", "files"), self.open_downloads)
        add("tools.whatsapp_business", "WhatsApp Business API",
            "Verify a Business Cloud API token and list account metadata", "Tools",
            ("whatsapp", "business", "cloud", "api", "verify"), self.open_whatsapp_business)
        add("tools.templates", "Message templates", "Clipboard-only templates", "Tools",
            ("templates", "clipboard"), self.open_templates, "templates")
        add("tools.reminders", "Reminders", "Local account reminders", "Tools",
            ("reminders",), self.open_reminders, "reminders")
        add("tools.find", "Find in page", "Search the rendered page (not chats)", "Tools",
            ("find", "search"), self.open_find, "find_in_page", has_accounts)
        add("tools.network", "Network diagnostics", "Run observable DNS/TLS/HTTPS and page-state checks", "Tools",
            ("network", "dns", "tls", "proxy", "diagnostics"), self.run_network_diagnostics,
            "network_diagnostics")
        add("tools.recovery", "Session Recovery Manager", "View recovery history and reload accounts", "Tools",
            ("recovery", "crash", "renderer"), lambda: self.open_command_center("Session Recovery"),
            "session_recovery")
        add("tools.performance", "Performance dashboard", "Local memory, CPU, renderer and cache samples", "Tools",
            ("performance", "memory", "cpu"), lambda: self.open_command_center("Performance"),
            "performance")
        add("tools.automation", "Automation", "Notification routing and local schedules", "Tools",
            ("automation", "routing", "scheduler"), lambda: self.open_command_center("Automation"),
            "automation")
        add("tools.workspaces", "Workspace manager", "Create, edit and switch local workspace profiles", "Tools",
            ("workspace", "profile"), lambda: self.open_command_center("Workspaces"), "workspaces")
        add("tools.health_report", "Local health report", "Generate and export a bounded local JSON/Markdown health report", "Tools",
            ("health", "report", "diagnostics", "privacy", "export"), self.open_health_report, "health_report")
        add("tools.verify_health_report", "Verify a health report", "Check a local JSON or Markdown report for schema and privacy invariants", "Tools",
            ("health", "report", "verify", "privacy"), self.verify_health_report)
        add("actions.export_health_report_json", "Export health report as JSON", "Write a validated local JSON health report", "Actions",
            ("health", "report", "json", "export"), self.export_health_report_json)
        add("actions.export_health_report_markdown", "Export health report as Markdown", "Write a validated local Markdown health report", "Actions",
            ("health", "report", "markdown", "export"), self.export_health_report_markdown)
        add("tools.data_lifecycle", "Local data lifecycle", "Preview and trim bounded local histories with a validated audit report", "Tools",
            ("data", "lifecycle", "retention", "privacy", "audit"), self.open_data_lifecycle, "data_lifecycle")
        add("tools.verify_data_lifecycle_report", "Verify a data lifecycle report", "Check a local JSON or Markdown retention audit for schema and privacy invariants", "Tools",
            ("data", "lifecycle", "verify", "privacy"), self.verify_data_lifecycle_report)
        add("actions.apply_data_lifecycle_retention", "Apply local data lifecycle retention", "Explicitly trim bounded local histories after confirmation", "Actions",
            ("data", "lifecycle", "retention", "apply"), self.apply_data_lifecycle_retention)
        add("actions.export_data_lifecycle_report_json", "Export data lifecycle report as JSON", "Write a validated local JSON retention audit", "Actions",
            ("data", "lifecycle", "json", "export"), self.export_data_lifecycle_report_json)
        add("actions.export_data_lifecycle_report_markdown", "Export data lifecycle report as Markdown", "Write a validated local Markdown retention audit", "Actions",
            ("data", "lifecycle", "markdown", "export"), self.export_data_lifecycle_report_markdown)
        add("tools.session_integrity", "Local session integrity", "Audit local profile directory isolation and permissions with a validated report", "Tools",
            ("session", "integrity", "profile", "permissions", "audit"), self.open_session_integrity, "session_integrity")
        add("tools.verify_session_integrity_report", "Verify a session integrity report", "Check a local JSON or Markdown profile integrity audit for schema and privacy invariants", "Tools",
            ("session", "integrity", "verify", "privacy"), self.verify_session_integrity_report)
        add("actions.apply_session_integrity_permissions", "Normalize local session directory permissions", "Explicitly normalise expected profile directory permissions after confirmation", "Actions",
            ("session", "integrity", "permissions", "apply"), self.apply_session_integrity_permissions)
        add("actions.export_session_integrity_report_json", "Export session integrity report as JSON", "Write a validated local JSON profile integrity audit", "Actions",
            ("session", "integrity", "json", "export"), self.export_session_integrity_report_json)
        add("actions.export_session_integrity_report_markdown", "Export session integrity report as Markdown", "Write a validated local Markdown profile integrity audit", "Actions",
            ("session", "integrity", "markdown", "export"), self.export_session_integrity_report_markdown)
        add("tools.config_conformance", "Local config conformance", "Audit local configuration shape, known state schemas and file modes", "Tools",
            ("config", "conformance", "shortcuts", "schema", "permissions", "audit"), self.open_config_conformance, "config_conformance")
        add("tools.verify_config_conformance_report", "Verify a config conformance report", "Check a local JSON or Markdown configuration conformance audit for schema and privacy invariants", "Tools",
            ("config", "conformance", "verify", "privacy"), self.verify_config_conformance_report)
        add("actions.apply_config_conformance_permissions", "Normalize local config file permissions", "Explicitly normalise known local file modes to 0600 after confirmation", "Actions",
            ("config", "conformance", "permissions", "apply"), self.apply_config_conformance_permissions)
        add("actions.export_config_conformance_report_json", "Export config conformance report as JSON", "Write a validated local JSON configuration conformance audit", "Actions",
            ("config", "conformance", "json", "export"), self.export_config_conformance_report_json)
        add("actions.export_config_conformance_report_markdown", "Export config conformance report as Markdown", "Write a validated local Markdown configuration conformance audit", "Actions",
            ("config", "conformance", "markdown", "export"), self.export_config_conformance_report_markdown)
        add("actions.focus_on", "Enable focus mode", "Suppress desktop notifications", "Actions",
            ("focus", "enable", "quiet"), lambda: self._set_focus_mode(True), "focus_mode",
            lambda ctx: not ctx.get("focus", False))
        add("actions.focus_off", "Disable focus mode", "Resume desktop notifications", "Actions",
            ("focus", "disable"), lambda: self._set_focus_mode(False), "focus_mode",
            lambda ctx: ctx.get("focus", False))
        add("actions.reload", "Reload active account", "Reload the current WhatsApp Web page", "Actions",
            ("reload", "refresh"), self.reload_active, "reload", has_accounts)
        add("actions.free_ram", "Free RAM", "Freeze inactive pages without clearing session data", "Actions",
            ("memory", "freeze", "suspend"), self.free_memory)
        add("actions.restart_failed", "Restart failed session", "Reload accounts whose page load failed", "Actions",
            ("restart", "failed", "recovery"), self.restart_failed_sessions, available=has_failure)
        add("actions.always_on_top", "Toggle always-on-top", "Keep the main window above other windows", "Actions",
            ("window", "always", "top"), self.toggle_always_on_top)
        add("actions.lock", "Lock now", "Hide conversation content behind the PIN", "Actions",
            ("lock", "privacy"), self.lock, "lock")
        add("actions.quit", "Quit WhatsDuo", "Close all services and exit", "Actions",
            ("quit", "exit"), self.quit_app)
        add("workspace.create", "Create and switch workspace", "Create a new local profile and activate it", "Actions",
            ("workspace", "create", "switch"), self.create_workspace)
        for profile in self.phase6.workspaces.list(self.config.accounts):
            add(
                f"workspace.switch.{profile.id}", f"Switch to {profile.name} workspace",
                "Apply a local workspace profile without deleting session data", "Actions",
                ("workspace", "switch", profile.name.casefold()),
                lambda workspace_id=profile.id: self.apply_workspace(workspace_id, manual=True),
            )
        if self.command_shortcut is not None:
            self.command_shortcut.setKey(QKeySequence(shortcuts.get("command_palette", "Ctrl+K")))

    def _command_context(self) -> dict[str, Any]:
        statuses = self.sessions.status_map() if hasattr(self.sessions, "status_map") else {}
        failed = sum(1 for status in statuses.values() if status in ("failed", "blank"))
        return {
            "accounts": len(self._workspace_accounts()),
            "all_accounts": len(self.config.accounts),
            "failed_accounts": failed,
            "active_account": getattr(self.sessions, "active_id", "") or "",
            "workspace": self.phase6.workspaces.active_id(),
            "workspaces": len(self.phase6.workspaces.list(self.config.accounts)),
            "focus": bool(self.config.settings.focus_mode),
            "locked": getattr(self, "_locked", False),
            "app_state": self._phase6_app_state(),
        }

    def _phase6_app_state(self) -> str:
        # Qt can deliver change events while QWidget/QMainWindow properties are
        # first being set, before this subclass has initialised its own state.
        if getattr(self, "_locked", False):
            return "locked"
        return "active" if self.isActiveWindow() else "hidden"

    def _routing_context(self, account_id: str, notification_type: str) -> RoutingContext:
        account = self.registry.get(account_id)
        return RoutingContext(
            account_id=account_id,
            workspace_id=self.phase6.workspaces.active_id(),
            notification_type=notification_type,
            focus_mode=bool(self.config.settings.focus_mode),
            quiet_hours=is_quiet_now(self.config.settings.focus_schedule or {}, dt.datetime.now()),
            app_state=self._phase6_app_state(),
            deliver=True,
            redacted=bool(
                self.config.settings.hide_notification_previews
                or (account.hide_previews if account else False)
            ),
        )

    def _phase6_diagnostics_state(self) -> dict[str, Any]:
        page_states = self.sessions.page_states() if hasattr(self.sessions, "page_states") else {}
        return {
            "proxy": self.config.settings.global_proxy,
            "page_states": page_states,
            "recovery_snapshot": self.phase6.recovery.snapshot(),
        }

    def _phase6_is_idle(self) -> bool:
        return not self.isActiveWindow() or (time.monotonic() - self._last_activity) > 300

    def _phase6_state_provider(self) -> dict[str, Any]:
        account_ids = [str(getattr(account, "id", "")) for account in self.config.accounts]
        renderers = discover_renderers(account_ids, app_root=str(self.store.root))
        by_account = {item["account_id"]: item for item in renderers if item.get("account_id")}
        page_states = self.sessions.page_states() if hasattr(self.sessions, "page_states") else {}
        sessions = []
        for account_id in account_ids:
            page = page_states.get(account_id, {}) if isinstance(page_states, dict) else {}
            renderer = by_account.get(account_id, {})
            sessions.append({
                "account_id": account_id,
                "pid": int(renderer.get("pid", 0) or 0),
                "status": str(page.get("status", "unknown")),
                "is_loaded": bool(page.get("is_loaded", False)),
                "cache_path": str(page.get("cache_path", "")),
            })
        items = list(getattr(self.downloads, "items", []) or [])
        active_states = {"DownloadInProgress", "requested", "DownloadRequested"}
        finished_states = {"DownloadCompleted"}
        active = sum(1 for item in items if str(getattr(item, "state", "")) in active_states)
        completed = sum(1 for item in items if str(getattr(item, "state", "")) in finished_states)
        return {
            "sessions": sessions,
            "unassigned_renderers": sum(1 for item in renderers if not item.get("account_id")),
            "downloads": {"active": active, "completed": completed},
            "recovery": self.phase6.recovery.snapshot(),
            "startup_ms": self.phase6_state.get("startup_ms", 0),
            "account_load_ms": self.phase6_state.get("account_load_ms", 0),
        }

    @staticmethod
    def _phase6_state_paths() -> list[str]:
        return [
            "config.json — schema v2",
            "workspaces.json — schema v1",
            "command-usage.json — schema v1",
            "notification-routing.json — schema v1",
            "workspace-schedules.json — schema v1",
            "session-recovery.json — schema v1",
            "network-diagnostics.json — schema v1",
            "performance-history.json — schema v1",
        ]

    def _capture_workspace_state(self, workspace_id: str) -> None:
        if not workspace_id:
            return
        state = {
            "always_on_top": self._always_on_top,
            "navbar_expanded": self.navbar_expanded,
            "width": max(640, self.width()),
            "height": max(480, self.height()),
            "maximized": self.isMaximized(),
            "preferred_account_id": getattr(self.sessions, "active_id", "") or "",
        }
        self.phase6.workspaces.capture_state(workspace_id, self.config.accounts, state)

    def _apply_active_workspace(self, *, initial: bool = False) -> None:
        view = self.phase6.workspaces.active_view(self.config.accounts, self.config.settings)
        self._apply_workspace_view(view, initial=initial)

    def apply_workspace(self, workspace_id: str, *, manual: bool = True) -> bool:
        """Apply a local workspace profile. Never releases or clears sessions."""
        self._capture_workspace_state(self.phase6.workspaces.active_id())
        profile = self.phase6.workspaces.switch(workspace_id, self.config.accounts)
        if profile is None:
            return False
        if manual:
            self.phase6.schedules.set_manual_override(True)
            self.phase6.workspaces.set_manual_override(True)
            if self.phase6.scheduler is not None:
                self.phase6.scheduler.set_manual_override(True)
        self._apply_active_workspace()
        self._set_status(f"Workspace: {profile.name}")
        return True

    def _apply_workspace_view(self, view: Any, *, initial: bool) -> None:
        self._workspace_view = view
        self._workspace_shortcuts = dict(view.shortcuts)
        self.workspace_label.setText(f"Workspace: {view.profile.name}")
        if view.theme != "inherit":
            self.config.settings.theme = view.theme
            self.store.save()
            if not initial and self.theme is not None:
                self.theme.apply()
        if view.focus_mode is not None and self.config.settings.focus_mode != view.focus_mode:
            self.config.settings.focus_mode = bool(view.focus_mode)
            self.store.save()
            if self.tray is not None and hasattr(self.tray, "set_focus_checked"):
                self.tray.set_focus_checked(bool(view.focus_mode))
        if self.notifications is not None and hasattr(self.notifications, "set_workspace_policy"):
            self.notifications.set_workspace_policy(
                view.profile.id, view.notification_policy, view.account_mute
            )
        layout = view.window_layout or {}
        if layout:
            self._always_on_top = bool(layout.get("always_on_top", False))
            self._set_always_on_top(self._always_on_top, persist=False)
            desired_expanded = bool(layout.get("navbar_expanded", True))
            if desired_expanded != self.navbar_expanded:
                self.toggle_navbar()
            self.resize(
                max(640, int(layout.get("width", 1240) or 1240)),
                max(480, int(layout.get("height", 780) or 780)),
            )
        if self.tray is not None and hasattr(self.tray, "set_workspaces"):
            self.tray.set_workspaces(
                self.phase6.workspaces.list(self.config.accounts), view.profile.id
            )
        self._refresh_workspace_menu()
        self._register_commands()
        self._rebuild_accounts()
        self._switch_workspace_account(view)

    def _switch_workspace_account(self, view: Any) -> None:
        accounts = self._workspace_accounts()
        if not accounts:
            self.stack.setCurrentWidget(self.placeholder)
            return
        index = 0
        if view.preferred_account_id:
            for position, account in enumerate(accounts):
                if str(getattr(account, "id", "")) == view.preferred_account_id:
                    index = position
                    break
        self.switch_account(index)

    def _refresh_workspace_menu(self) -> None:
        menu = getattr(self, "workspace_switch_menu", None)
        if menu is None:
            return
        menu.clear()
        active_id = self.phase6.workspaces.active_id()
        for profile in self.phase6.workspaces.list(self.config.accounts):
            action = QAction(("● " if profile.id == active_id else "  ") + profile.name, self)
            action.triggered.connect(
                lambda checked=False, workspace_id=profile.id: self.apply_workspace(workspace_id, manual=True)
            )
            menu.addAction(action)

    def _refresh_workspace_ui(self) -> None:
        view = self.phase6.workspaces.active_view(self.config.accounts, self.config.settings)
        self._workspace_view = view
        self._workspace_shortcuts = dict(view.shortcuts)
        self.workspace_label.setText(f"Workspace: {view.profile.name}")
        if self.tray is not None and hasattr(self.tray, "set_workspaces"):
            self.tray.set_workspaces(self.phase6.workspaces.list(self.config.accounts), view.profile.id)
        self._refresh_workspace_menu()
        self._register_commands()
        self._refresh_account_sidebar()

    def _set_always_on_top(self, value: bool, *, persist: bool = True) -> None:
        flags = self.windowFlags()
        hint = Qt.WindowType.WindowStaysOnTopHint
        flags = flags | hint if value else flags & ~hint
        visible = self.isVisible()
        self.setWindowFlags(flags)
        if visible:
            self.show()
        self._always_on_top = bool(value)
        if persist:
            self._capture_workspace_state(self.phase6.workspaces.active_id())
            self._set_status("Always-on-top enabled" if value else "Always-on-top disabled")

    def toggle_always_on_top(self) -> None:
        self._set_always_on_top(not self._always_on_top)

    def create_workspace(self) -> Any | None:
        profile = self.phase6.workspaces.create("New workspace", self.config.accounts)
        self.phase6.workspaces.switch(profile.id, self.config.accounts)
        self._refresh_workspace_ui()
        self._apply_active_workspace()
        self._set_status(f"Created workspace: {profile.name}")
        return profile

    def create_example_workspaces(self) -> int:
        created = self.phase6.workspaces.create_examples(self.config.accounts)
        self._refresh_workspace_ui()
        self._set_status(f"Created {len(created)} example workspace(s)")
        return len(created)

    def resume_workspace_schedule(self) -> None:
        self.phase6.schedules.set_manual_override(False)
        self.phase6.workspaces.set_manual_override(False)
        if self.phase6.scheduler is not None:
            self.phase6.scheduler.set_manual_override(False)
        self._set_status("Automatic workspace schedules resumed")

    def phase6_startup_behavior(self) -> str:
        view = self.phase6.workspaces.active_view(self.config.accounts, self.config.settings)
        return view.startup_behavior

    def apply_workspace_startup(self) -> None:
        """Apply maximised state once the window has been shown by app.py."""
        view = self.phase6.workspaces.active_view(self.config.accounts, self.config.settings)
        if bool((view.window_layout or {}).get("maximized", False)):
            self.showMaximized()

    def open_command_palette(self) -> None:
        palette = CommandPalette(self.phase6.commands, self._command_context, self)
        self.command_palette = palette
        try:
            palette.exec()
        finally:
            self.command_palette = None

    def open_command_center(self, tab: str | None = None) -> None:
        callbacks = {
            "accounts": lambda: list(self.config.accounts),
            "workspaces": lambda: self.phase6.workspaces.list(self.config.accounts),
            "state": self._phase6_diagnostics_state,
            "settings": self.config.settings,
            "state_paths": self._phase6_state_paths,
            "open_palette": self.open_command_palette,
            "open_notifications": self.open_notification_center,
            "open_preferences": self.open_preferences,
            "open_security": self.open_security_center,
            "open_shortcuts": self.open_preferences,
            "open_user_guide": self.open_user_guide_document,
            "open_restrictions": self.open_restrictions_document,
            "on_switch": lambda workspace_id: self.apply_workspace(workspace_id, manual=True),
            "on_updated": lambda profile: self._on_workspace_profile_updated(profile),
            "on_created": lambda profile: self._refresh_workspace_ui(),
            "on_deleted": lambda profile: self._refresh_workspace_ui(),
            "on_capture": lambda workspace_id: self._capture_workspace_state(workspace_id),
            "build_health_report": self.generate_health_report,
            "export_health_report_json": self.export_health_report_json,
            "export_health_report_markdown": self.export_health_report_markdown,
            "verify_health_report": self.verify_health_report,
            "build_data_lifecycle_report": self.generate_data_lifecycle_report,
            "apply_data_lifecycle_retention": self.apply_data_lifecycle_retention,
            "export_data_lifecycle_report_json": self.export_data_lifecycle_report_json,
            "export_data_lifecycle_report_markdown": self.export_data_lifecycle_report_markdown,
            "verify_data_lifecycle_report": self.verify_data_lifecycle_report,
            "build_session_integrity_report": self.generate_session_integrity_report,
            "apply_session_integrity_permissions": self.apply_session_integrity_permissions,
            "export_session_integrity_report_json": self.export_session_integrity_report_json,
            "export_session_integrity_report_markdown": self.export_session_integrity_report_markdown,
            "verify_session_integrity_report": self.verify_session_integrity_report,
            "build_config_conformance_report": self.generate_config_conformance_report,
            "apply_config_conformance_permissions": self.apply_config_conformance_permissions,
            "export_config_conformance_report_json": self.export_config_conformance_report_json,
            "export_config_conformance_report_markdown": self.export_config_conformance_report_markdown,
            "verify_config_conformance_report": self.verify_config_conformance_report,
        }
        dialog = CommandCenterDialog(self.phase6, callbacks, self)
        if tab:
            dialog.open_tab(tab)
        dialog.exec()

    def _on_workspace_profile_updated(self, profile: Any) -> None:
        if self.phase6.workspaces.active_id() == profile.id:
            self._apply_active_workspace()
        else:
            self._refresh_workspace_ui()

    def open_workspaces(self) -> None:
        self.open_command_center("Workspaces")

    def open_network_intelligence(self) -> None:
        self.open_command_center("Network Intelligence")

    def open_session_recovery(self) -> None:
        self.open_command_center("Session Recovery")

    def open_performance(self) -> None:
        self.open_command_center("Performance")

    def open_automation(self) -> None:
        self.open_command_center("Automation")

    def open_privacy_center(self) -> None:
        self.open_command_center("Privacy")

    def open_health_report(self) -> None:
        self.open_command_center("Health Report")

    def _health_report_context(self) -> dict[str, Any]:
        """Combine local files and live observable state; no network or chat data."""
        context = health_report_context_from_root(
            self.store.root,
            version=__version__,
            qt_version=PYQT_VERSION_STR,
            source="live-app",
        )
        usage_store = CommandUsageStore(self.store.root / "command-usage.json")
        commands = [
            {
                "id": command.id,
                "name": command.name,
                "category": command.category,
                "shortcut": command.shortcut,
            }
            for command in self.phase6.commands.commands()
        ]
        state = self._phase6_state_provider()
        workspaces_document = self.phase6.workspaces.store.load()
        workspace_history = workspaces_document.get("history", [])
        history = getattr(self.notifications, "history", None)
        context.update({
            "settings": self.config.settings,
            "accounts_count": len(self.config.accounts),
            "notification_history_count": len(getattr(history, "records", []) or []),
            "workspaces": self.phase6.workspaces.list(self.config.accounts),
            "active_workspace_id": self.phase6.workspaces.active_id(),
            "workspace_history_count": len(workspace_history) if isinstance(workspace_history, list) else 0,
            "workspace_manual_override": self.phase6.workspaces.manual_override(),
            "commands": commands,
            "command_usage": {
                "counts": usage_store.counts(),
                "recent": usage_store.recent(),
            },
            "routing_rules": self.phase6.routing.list(),
            "routing_enabled": self.phase6.routing.enabled(),
            "schedules": self.phase6.schedules.list(),
            "schedule_manual_override": self.phase6.schedules.manual_override(),
            "schedule_history_count": len(self.phase6.schedules.history(100)),
            "recovery_events": self.phase6.recovery.recent(limit=100),
            "diagnostics_results": self.phase6.diagnostics_history.recent(60),
            "performance_samples": self.phase6.performance_history.samples(60),
            "page_states": self.sessions.page_states() if hasattr(self.sessions, "page_states") else {},
            "downloads": state.get("downloads", {}),
            "startup_ms": self.phase6_state.get("startup_ms", 0),
            "account_load_ms": self.phase6_state.get("account_load_ms", 0),
            "unassigned_renderers": state.get("unassigned_renderers", 0),
        })
        return context

    def generate_health_report(self) -> dict[str, Any]:
        """Build a bounded, privacy-checked report from local state only."""
        return build_health_report_document(self._health_report_context())

    def _export_health_report(self, fmt: str) -> bool:
        if fmt not in ("json", "markdown"):
            return False
        suffix = "json" if fmt == "json" else "md"
        file_filter = "JSON report (*.json)" if fmt == "json" else "Markdown report (*.md *.markdown)"
        default_name = f"whatsduo-health-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.{suffix}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export local health report", str(Path.home() / default_name), file_filter,
        )
        if not path:
            return False
        try:
            document = self.generate_health_report()
            export_health_report_document(path, document, fmt)
        except (HealthReportError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Health report",
                f"Could not export a validated report: {type(exc).__name__}: {exc}",
            )
            return False
        self._set_status("Local health report exported")
        QMessageBox.information(self, "Health report", f"Saved a validated local report to:\n{path}")
        return True

    def export_health_report_json(self) -> bool:
        return self._export_health_report("json")

    def export_health_report_markdown(self) -> bool:
        return self._export_health_report("markdown")

    def verify_health_report(self) -> list[str]:
        """Verify a user-selected local JSON or Markdown report; no network."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Verify a local health report", str(Path.home()),
            "Health reports (*.json *.md *.markdown);;JSON (*.json);;Markdown (*.md *.markdown)",
        )
        if not path:
            return ["No report selected."]
        target = Path(path)
        try:
            if target.stat().st_size > MAX_REPORT_BYTES:
                issues = [f"Report exceeds {MAX_REPORT_BYTES} bytes"]
            else:
                text = target.read_text(encoding="utf-8")
                if target.suffix.lower() in {".md", ".markdown"} or not text.lstrip().startswith("{"):
                    issues = validate_health_report_markdown(text)
                else:
                    issues = validate_health_report(json.loads(text))
        except (OSError, ValueError, UnicodeError) as exc:
            issues = [f"Could not read or parse report: {type(exc).__name__}"]
        if issues:
            QMessageBox.warning(self, "Health report", "Report is invalid:\n" + "\n".join(issues[:5]))
        else:
            QMessageBox.information(self, "Health report", "Report is valid and passed privacy checks.")
        return issues

    def open_data_lifecycle(self) -> None:
        """Open the local-only data lifecycle and bounded retention panel."""
        self.open_command_center("Data Lifecycle")

    def _data_lifecycle_context(self) -> dict[str, Any]:
        """Build an offline context from local files and live settings only."""
        context = data_lifecycle_context_from_root(
            self.store.root,
            version=__version__,
            qt_version=PYQT_VERSION_STR,
            source="live-app",
            settings=self.config.settings,
        )
        context["policy"] = RetentionPolicy.from_settings(self.config.settings)
        return context

    def generate_data_lifecycle_report(self) -> dict[str, Any]:
        """Build a bounded dry-run retention audit; never writes local state."""
        document = build_data_lifecycle_report(self._data_lifecycle_context())
        self._last_data_lifecycle_report = (
            document if not validate_data_lifecycle_report(document) else None
        )
        return document

    def apply_data_lifecycle_retention(self) -> dict[str, Any] | None:
        """Explicitly trim bounded local histories after user confirmation."""
        if not self.config.settings.data_lifecycle_enabled:
            QMessageBox.information(
                self, "Data lifecycle",
                "Data lifecycle controls are disabled in Preferences → Data.",
            )
            return None
        context = self._data_lifecycle_context()
        preview = build_data_lifecycle_report(context)
        proposed = int(preview.get("summary", {}).get("proposed_trim_count", 0) or 0)
        answer = QMessageBox.question(
            self, "Apply local retention",
            f"This will trim {proposed} bounded local history record(s) from "
            "known JSON state files. Accounts, QR logins, Chromium profiles, "
            "cookies, caches, downloads, chat content and credentials are not "
            "touched. Quarantine files are preserved. A validated audit can "
            "be exported afterwards. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None
        try:
            document = apply_retention_plan(self.store.root, context)
            issues = validate_data_lifecycle_report(document)
            if issues:
                raise DataLifecycleError("; ".join(issues[:3]))
        except (DataLifecycleError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Data lifecycle",
                f"Could not apply a validated retention plan: {type(exc).__name__}: {exc}",
            )
            return None
        self._last_data_lifecycle_report = document
        applied = int(document.get("summary", {}).get("applied_trim_count", 0) or 0)
        self._set_status("Local data lifecycle retention applied")
        QMessageBox.information(
            self, "Data lifecycle",
            f"Applied bounded retention to {applied} local history record(s). "
            "Export a report to keep a local audit of this action.",
        )
        return document

    def _current_data_lifecycle_report(self) -> dict[str, Any]:
        last = self._last_data_lifecycle_report
        if isinstance(last, dict) and not validate_data_lifecycle_report(last):
            return last
        return self.generate_data_lifecycle_report()

    def _export_data_lifecycle_report(self, fmt: str) -> bool:
        if fmt not in ("json", "markdown"):
            return False
        document = self._current_data_lifecycle_report()
        issues = validate_data_lifecycle_report(document)
        if issues:
            QMessageBox.warning(
                self, "Data lifecycle",
                "Could not export an invalid retention report:\n" + "\n".join(issues[:3]),
            )
            return False
        suffix = "json" if fmt == "json" else "md"
        file_filter = "JSON report (*.json)" if fmt == "json" else "Markdown report (*.md *.markdown)"
        default_name = f"whatsduo-data-lifecycle-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.{suffix}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export local data lifecycle report", str(Path.home() / default_name), file_filter,
        )
        if not path:
            return False
        try:
            export_data_lifecycle_report(path, document, fmt)
        except (DataLifecycleError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Data lifecycle",
                f"Could not export a validated report: {type(exc).__name__}: {exc}",
            )
            return False
        self._set_status("Local data lifecycle report exported")
        QMessageBox.information(self, "Data lifecycle", f"Saved a validated local report to:\n{path}")
        return True

    def export_data_lifecycle_report_json(self) -> bool:
        return self._export_data_lifecycle_report("json")

    def export_data_lifecycle_report_markdown(self) -> bool:
        return self._export_data_lifecycle_report("markdown")

    def verify_data_lifecycle_report(self) -> list[str]:
        """Verify a user-selected local JSON or Markdown retention audit."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Verify a local data lifecycle report", str(Path.home()),
            "Data lifecycle reports (*.json *.md *.markdown);;JSON (*.json);;Markdown (*.md *.markdown)",
        )
        if not path:
            return ["No report selected."]
        target = Path(path)
        try:
            if target.stat().st_size > MAX_LIFECYCLE_REPORT_BYTES:
                issues = [f"Report exceeds {MAX_LIFECYCLE_REPORT_BYTES} bytes"]
            else:
                text = target.read_text(encoding="utf-8")
                if target.suffix.lower() in {".md", ".markdown"} or not text.lstrip().startswith("{"):
                    issues = validate_data_lifecycle_markdown(text)
                else:
                    issues = validate_data_lifecycle_report(json.loads(text))
        except (OSError, ValueError, UnicodeError) as exc:
            issues = [f"Could not read or parse report: {type(exc).__name__}"]
        if issues:
            QMessageBox.warning(self, "Data lifecycle", "Report is invalid:\n" + "\n".join(issues[:5]))
        else:
            QMessageBox.information(self, "Data lifecycle", "Report is valid and passed privacy checks.")
        return issues

    def open_session_integrity(self) -> None:
        """Open the local session isolation and profile integrity panel."""
        self.open_command_center("Session Integrity")

    def _session_integrity_context(self) -> dict[str, Any]:
        """Build an offline context from local config and live settings only."""
        context = session_integrity_context_from_root(
            self.store.root,
            version=__version__,
            qt_version=PYQT_VERSION_STR,
            source="live-app",
            settings=self.config.settings,
        )
        context.update({
            "accounts": [
                {"id": account.id}
                for account in self.config.accounts
            ],
            "process_isolation_enabled": bool(
                self.config.settings.process_isolation_enabled
            ),
            "policy": SessionIntegrityPolicy.from_settings(self.config.settings),
        })
        return context

    def generate_session_integrity_report(self) -> dict[str, Any]:
        """Build a bounded dry-run integrity audit; never writes local state."""
        document = build_session_integrity_report(self._session_integrity_context())
        self._last_session_integrity_report = (
            document if not validate_session_integrity_report(document) else None
        )
        return document

    def apply_session_integrity_permissions(self) -> dict[str, Any] | None:
        """Explicitly normalise expected directory permissions after confirmation."""
        if not self.config.settings.session_integrity_enabled:
            QMessageBox.information(
                self, "Session integrity",
                "Session integrity controls are disabled in Preferences → Sessions.",
            )
            return None
        context = self._session_integrity_context()
        preview = build_session_integrity_report(context)
        proposed = int(preview.get("summary", {}).get("proposed_normalization_count", 0) or 0)
        answer = QMessageBox.question(
            self, "Normalize session permissions",
            f"This will normalise permissions for {proposed} expected local "
            "profile director(y/ies) to 0700 on POSIX. Chromium profile "
            "contents, cookies, caches, downloads, chat content and "
            "credentials are never read or modified. Quarantine files and "
            "orphan profile directories are preserved. A validated audit can "
            "be exported afterwards. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None
        try:
            document = apply_session_integrity_plan(self.store.root, context)
            issues = validate_session_integrity_report(document)
            if issues:
                raise SessionIntegrityError("; ".join(issues[:3]))
        except (SessionIntegrityError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Session integrity",
                f"Could not apply a validated permission plan: {type(exc).__name__}: {exc}",
            )
            return None
        self._last_session_integrity_report = document
        applied = int(document.get("summary", {}).get("applied_normalization_count", 0) or 0)
        self._set_status("Local session directory permissions normalised")
        QMessageBox.information(
            self, "Session integrity",
            f"Normalised permissions for {applied} expected local profile "
            "director(y/ies). Export a report to keep a local audit of this action.",
        )
        return document

    def _current_session_integrity_report(self) -> dict[str, Any]:
        last = self._last_session_integrity_report
        if isinstance(last, dict) and not validate_session_integrity_report(last):
            return last
        return self.generate_session_integrity_report()

    def _export_session_integrity_report(self, fmt: str) -> bool:
        if fmt not in ("json", "markdown"):
            return False
        document = self._current_session_integrity_report()
        issues = validate_session_integrity_report(document)
        if issues:
            QMessageBox.warning(
                self, "Session integrity",
                "Could not export an invalid integrity report:\n" + "\n".join(issues[:3]),
            )
            return False
        suffix = "json" if fmt == "json" else "md"
        file_filter = "JSON report (*.json)" if fmt == "json" else "Markdown report (*.md *.markdown)"
        default_name = f"whatsduo-session-integrity-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.{suffix}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export local session integrity report", str(Path.home() / default_name), file_filter,
        )
        if not path:
            return False
        try:
            export_session_integrity_report(path, document, fmt)
        except (SessionIntegrityError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Session integrity",
                f"Could not export a validated report: {type(exc).__name__}: {exc}",
            )
            return False
        self._set_status("Local session integrity report exported")
        QMessageBox.information(self, "Session integrity", f"Saved a validated local report to:\n{path}")
        return True

    def export_session_integrity_report_json(self) -> bool:
        return self._export_session_integrity_report("json")

    def export_session_integrity_report_markdown(self) -> bool:
        return self._export_session_integrity_report("markdown")

    def verify_session_integrity_report(self) -> list[str]:
        """Verify a user-selected local JSON or Markdown integrity audit."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Verify a local session integrity report", str(Path.home()),
            "Session integrity reports (*.json *.md *.markdown);;JSON (*.json);;Markdown (*.md *.markdown)",
        )
        if not path:
            return ["No report selected."]
        target = Path(path)
        try:
            if target.stat().st_size > MAX_SESSION_INTEGRITY_REPORT_BYTES:
                issues = [f"Report exceeds {MAX_SESSION_INTEGRITY_REPORT_BYTES} bytes"]
            else:
                text = target.read_text(encoding="utf-8")
                if target.suffix.lower() in {".md", ".markdown"} or not text.lstrip().startswith("{"):
                    issues = validate_session_integrity_markdown(text)
                else:
                    issues = validate_session_integrity_report(json.loads(text))
        except (OSError, ValueError, UnicodeError) as exc:
            issues = [f"Could not read or parse report: {type(exc).__name__}"]
        if issues:
            QMessageBox.warning(self, "Session integrity", "Report is invalid:\n" + "\n".join(issues[:5]))
        else:
            QMessageBox.information(self, "Session integrity", "Report is valid and passed privacy checks.")
        return issues

    def open_config_conformance(self) -> None:
        """Open the local configuration and state conformance panel."""
        self.open_command_center("Config Conformance")

    def _config_conformance_context(self) -> dict[str, Any]:
        """Build a read-only context from local config and live settings."""
        context = config_conformance_context_from_root(
            self.store.root,
            version=__version__,
            qt_version=PYQT_VERSION_STR,
            source="live-app",
            settings=self.config.settings,
        )
        # Keep the raw on-disk configuration document for shape/setting-key
        # findings while using the live typed settings for policy. Raw values
        # are used only to compute bounded counts and never enter a report.
        return context

    def generate_config_conformance_report(self) -> dict[str, Any]:
        """Build a bounded dry-run conformance audit; never writes local state."""
        document = build_config_conformance_report(self._config_conformance_context())
        self._last_config_conformance_report = (
            document if not validate_config_conformance_report(document) else None
        )
        return document

    def apply_config_conformance_permissions(self) -> dict[str, Any] | None:
        """Explicitly normalise known local file modes after confirmation."""
        if not self.config.settings.config_conformance_enabled:
            QMessageBox.information(
                self, "Config conformance",
                "Config conformance controls are disabled in Preferences → Config conformance.",
            )
            return None
        context = self._config_conformance_context()
        preview = build_config_conformance_report(context)
        proposed = int(preview.get("summary", {}).get("proposed_normalization_count", 0) or 0)
        answer = QMessageBox.question(
            self, "Normalize local file modes",
            f"This will normalise permissions for {proposed} known local "
            "file(s) to 0600 on POSIX. File contents, Chromium profiles, "
            "cookies, caches, downloads, chat content and credentials are "
            "never read or modified. Encrypted backups are never decrypted; "
            "quarantine and backup files are preserved. A validated audit "
            "can be exported afterwards. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None
        try:
            document = apply_config_conformance_plan(self.store.root, context)
            issues = validate_config_conformance_report(document)
            if issues:
                raise ConfigConformanceError("; ".join(issues[:3]))
        except (ConfigConformanceError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Config conformance",
                f"Could not apply a validated file-mode plan: {type(exc).__name__}: {exc}",
            )
            return None
        self._last_config_conformance_report = document
        applied = int(document.get("summary", {}).get("applied_normalization_count", 0) or 0)
        self._set_status("Local config file permissions normalised")
        QMessageBox.information(
            self, "Config conformance",
            f"Normalised permissions for {applied} known local file(s). "
            "Export a report to keep a local audit of this action.",
        )
        return document

    def _current_config_conformance_report(self) -> dict[str, Any]:
        last = self._last_config_conformance_report
        if isinstance(last, dict) and not validate_config_conformance_report(last):
            return last
        return self.generate_config_conformance_report()

    def _export_config_conformance_report(self, fmt: str) -> bool:
        if fmt not in ("json", "markdown"):
            return False
        document = self._current_config_conformance_report()
        issues = validate_config_conformance_report(document)
        if issues:
            QMessageBox.warning(
                self, "Config conformance",
                "Could not export an invalid conformance report:\n" + "\n".join(issues[:3]),
            )
            return False
        suffix = "json" if fmt == "json" else "md"
        file_filter = "JSON report (*.json)" if fmt == "json" else "Markdown report (*.md *.markdown)"
        default_name = f"whatsduo-config-conformance-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.{suffix}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export local config conformance report", str(Path.home() / default_name), file_filter,
        )
        if not path:
            return False
        try:
            export_config_conformance_report(path, document, fmt)
        except (ConfigConformanceError, OSError, ValueError) as exc:
            QMessageBox.warning(
                self, "Config conformance",
                f"Could not export a validated report: {type(exc).__name__}: {exc}",
            )
            return False
        self._set_status("Local config conformance report exported")
        QMessageBox.information(self, "Config conformance", f"Saved a validated local report to:\n{path}")
        return True

    def export_config_conformance_report_json(self) -> bool:
        return self._export_config_conformance_report("json")

    def export_config_conformance_report_markdown(self) -> bool:
        return self._export_config_conformance_report("markdown")

    def verify_config_conformance_report(self) -> list[str]:
        """Verify a user-selected local JSON or Markdown conformance audit."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Verify a local config conformance report", str(Path.home()),
            "Config conformance reports (*.json *.md *.markdown);;JSON (*.json);;Markdown (*.md *.markdown)",
        )
        if not path:
            return ["No report selected."]
        target = Path(path)
        try:
            if target.stat().st_size > MAX_CONFIG_CONFORMANCE_REPORT_BYTES:
                issues = [f"Report exceeds {MAX_CONFIG_CONFORMANCE_REPORT_BYTES} bytes"]
            else:
                text = target.read_text(encoding="utf-8")
                if target.suffix.lower() in {".md", ".markdown"} or not text.lstrip().startswith("{"):
                    issues = validate_config_conformance_markdown(text)
                else:
                    issues = validate_config_conformance_report(json.loads(text))
        except (OSError, ValueError, UnicodeError) as exc:
            issues = [f"Could not read or parse report: {type(exc).__name__}"]
        if issues:
            QMessageBox.warning(self, "Config conformance", "Report is invalid:\n" + "\n".join(issues[:5]))
        else:
            QMessageBox.information(self, "Config conformance", "Report is valid and passed privacy checks.")
        return issues

    def open_restrictions_document(self) -> None:
        path = Path(__file__).resolve().parents[2] / "docs" / "RESTRICTIONS.md"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_user_guide_document(self) -> None:
        path = Path(__file__).resolve().parents[2] / "docs" / "USER_GUIDE.md"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def run_network_diagnostics(self) -> None:
        state = self._phase6_diagnostics_state()
        self.phase6.diagnostics_service.run(
            self.config.accounts,
            proxy=state.get("proxy"),
            page_states=state.get("page_states", {}),
            recovery_snapshot=state.get("recovery_snapshot", {}),
        )
        self.open_command_center("Network Intelligence")

    def restart_failed_sessions(self) -> int:
        statuses = self.sessions.status_map() if hasattr(self.sessions, "status_map") else {}
        failed = [account_id for account_id, status in statuses.items() if status in ("failed", "blank")]
        if self.phase6.recovery_service is not None:
            count = self.phase6.recovery_service.recover_all(failed)
        else:
            count = 0
            for account_id in failed:
                self.sessions.reload(account_id)
                count += 1
        self._set_status(f"Requested reload for {count} failed session(s)")
        return count

    def _set_focus_mode(self, enabled: bool) -> None:
        if bool(self.config.settings.focus_mode) == bool(enabled):
            return
        self.toggle_focus()

    @staticmethod
    def _decision_value(decision: Any, key: str, default: Any = "") -> Any:
        if isinstance(decision, dict):
            return decision.get(key, default)
        return getattr(decision, key, default)

    def _on_schedule_activated(self, decision: Any) -> None:
        action = str(self._decision_value(decision, "action", ""))
        workspace_id = str(self._decision_value(decision, "workspace_id", ""))
        if action in ("workspace", "restore_previous") and workspace_id:
            self.apply_workspace(workspace_id, manual=False)
        if action == "focus_on":
            self._set_focus_mode(True)
        elif action in ("focus_off", "restore_previous"):
            if self._phase6_quiet_rule_active or action == "focus_off":
                self._set_focus_mode(False)
            self._phase6_quiet_rule_active = False
        elif action == "notifications_off":
            self._phase6_quiet_rule_active = True
            self._set_focus_mode(True)

    def _on_recovery_failure(self, account_id: str, reason: str) -> None:
        now = time.monotonic()
        if now - self._last_recovery_notification < 60:
            return
        self._last_recovery_notification = now
        body = "Automatic recovery reached its limit. Open Session Recovery to reload manually. Session data was not cleared."
        if self.notifications is not None and hasattr(self.notifications, "notify_system"):
            self.notifications.notify_system("Session recovery needs attention", body, priority=2)
        elif self.tray is not None and hasattr(self.tray, "show_message"):
            self.tray.show_message("Session recovery needs attention", body)

    def _apply_phase6_settings(self) -> None:
        settings = self.config.settings
        services = self.phase6
        services.routing.set_enabled(bool(settings.notification_routing_enabled))
        if services.recovery_service is not None:
            services.recovery_service.apply_settings(settings)
        if services.performance_service is not None:
            services.performance_service.apply_settings(settings)
            services.performance_history.limit = max(10, min(2000, int(settings.performance_history_limit)))
        if services.scheduler is not None:
            services.scheduler.apply_settings(settings)
        services.diagnostics.timeout = max(1, min(30, int(settings.network_diagnostics_timeout_seconds)))
        services.diagnostics.cache_seconds = max(0, min(600, int(settings.network_diagnostics_cache_seconds)))
        self._workspace_shortcuts = dict(
            self.phase6.workspaces.active_view(self.config.accounts, settings).shortcuts
        )
        self._register_commands()

    def shutdown_phase6(self) -> None:
        if self._phase6_shutdown:
            return
        self._phase6_shutdown = True
        try:
            self._capture_workspace_state(self.phase6.workspaces.active_id())
        except Exception as exc:
            log.debug("Could not capture workspace state: %s", exc)
        for name in ("recovery_service", "performance_service", "scheduler", "diagnostics_service"):
            service = getattr(self.phase6, name, None)
            if service is not None and hasattr(service, "shutdown"):
                service.shutdown()

    # -- account list ------------------------------------------------------
    def _rebuild_accounts(self) -> None:
        while self.account_layout.count():
            item = self.account_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        self.account_buttons.clear()
        for index, account in enumerate(self._workspace_accounts()):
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
            self.tray.rebuild_accounts(self._workspace_accounts(), self.sessions.status_map() if self.sessions else {})
            self.tray.set_focus_checked(self.config.settings.focus_mode)
        self._refresh_account_sidebar()

    def _unread_counts(self) -> dict[str, int]:
        """Unread notification totals per account, for the account-bar badges.

        Only counts are returned — never a title, body or sender — so nothing
        private is rendered into a button label.
        """
        history = getattr(self.notifications, "history", None) if self.notifications else None
        if history is None or not hasattr(history, "unread_for_account"):
            return {}
        counts: dict[str, int] = {}
        for account in self._workspace_accounts():
            try:
                count = int(history.unread_for_account(account.id))
            except Exception:
                count = 0
            if count > 0:
                counts[str(account.id)] = count
        return counts

    def _refresh_account_buttons(self) -> None:
        statuses = self.sessions.status_map() if self.sessions else {}
        accounts = self._workspace_accounts()
        unread = self._unread_counts()
        for index, (button, account) in enumerate(zip(self.account_buttons, accounts)):
            status = statuses.get(account.id, "suspended")
            short = " 💤" if status == "suspended" else ""
            prefix = f"{index + 1}. " if index < 9 else ""
            count = unread.get(str(account.id), 0)
            badge = f"  ●{count}" if count else ""
            button.setText(f"{prefix}{account.name}{short}{badge}")
            tooltip = f"{account.name} — {STATUS_LABELS.get(status, status)} (page state)"
            if count:
                tooltip += f" · {count} unread notification{'s' if count != 1 else ''}"
            button.setToolTip(tooltip)
            button.setStyleSheet(
                f"QPushButton#AccountButton:checked {{ background-color: {account.accent}; color: #111b21; }}"
            )
        if self.focus_button is not None:
            self.focus_button.setText("Focus mode: ON" if self.config.settings.focus_mode else "Focus mode")

    @pyqtSlot(str, str)
    def _on_session_status(self, account_id: str, status: str) -> None:
        if status == "ready" and account_id == getattr(self.sessions, "active_id", None):
            elapsed_ms = int((time.monotonic() - self.phase6_state["last_account_switch_at"]) * 1000)
            self.phase6_state["account_load_ms"] = max(0, min(600000, elapsed_ms))
        self._refresh_account_buttons()
        if self.tray is not None:
            self.tray.rebuild_accounts(self._workspace_accounts(), self.sessions.status_map())
        self._refresh_account_sidebar()

    def _account_context_menu(self, index: int) -> None:
        # A real, small action: open the settings dialog for the right-clicked account.
        if 0 <= index < len(self._workspace_accounts()):
            self.switch_account(index)
            self.edit_active_account()

    # -- contextual account sidebar (Phase 4) ------------------------------
    def _build_account_sidebar_snapshot(self) -> AccountSidebarSnapshot:
        """Assemble a privacy-safe snapshot for the selected account.

        Reads only observable page state, counts and persisted settings — no
        page content, cookies, local storage or authentication material.
        """
        account = self._active_account()
        if account is None:
            return AccountSidebarSnapshot(empty=True)

        # ``sessions`` is a service interface that test doubles also implement,
        # so every optional method is looked up defensively.
        status_map_fn = getattr(self.sessions, "status_map", None)
        statuses = status_map_fn() if callable(status_map_fn) and self.sessions else {}
        page_states_fn = getattr(self.sessions, "page_states", None)
        page_states = page_states_fn() if callable(page_states_fn) and self.sessions else {}
        if not isinstance(page_states, dict):
            page_states = {}
        state = page_states.get(account.id, {})
        if not isinstance(state, dict):
            state = {}
        status = str(statuses.get(account.id, state.get("status", "suspended")))
        health_text, health_kind = profile_health_from_state(
            {**state, "status": status}
        )

        page_labels = {
            "suspended": "💤 Suspended",
            "loading": "◌ Loading",
            "ready": "● Page ready",
            "failed": "▲ Page failed",
            "blank": "□ Blank page",
            "external": "↗ External",
        }
        page_kind = status if status in ("suspended", "loading", "ready", "failed", "blank", "external") else "unknown"

        cache_size = "—"
        cache_path = state.get("cache_path")
        if cache_path:
            cache_size = format_bytes(_directory_size(cache_path))

        sessions_map = getattr(self.sessions, "sessions", None)
        session = sessions_map.get(account.id) if isinstance(sessions_map, dict) else None
        loaded = bool(getattr(session, "is_loaded", False)) if session is not None else False

        notifications = self.notifications
        history = getattr(notifications, "history", None) if notifications else None
        notification_count = len(history.for_account(account.id)) if history is not None else 0

        recovery_service = getattr(self.phase6, "recovery_service", None)
        recovery_events = 0
        if recovery_service is not None and hasattr(recovery_service, "history"):
            try:
                recovery_events = sum(
                    1 for item in recovery_service.history(200)
                    if str(item.get("account_id", "")) == account.id
                )
            except Exception:
                recovery_events = 0

        workspace_name = ""
        view = getattr(self, "_workspace_view", None)
        if view is not None:
            workspace_name = str(getattr(getattr(view, "profile", None), "name", "") or "")

        return AccountSidebarSnapshot(
            account_id=account.id,
            display_name=account.name,
            accent=getattr(account, "accent", "#00a884"),
            provider=getattr(account, "provider", "whatsapp_web"),
            page_state=page_labels.get(status, status.title() or "Unknown"),
            page_state_kind=page_kind,
            profile_health=health_text,
            profile_health_kind=health_kind,
            loaded=loaded,
            cache_size=cache_size,
            workspace=workspace_name,
            notifications_enabled=bool(getattr(account, "notifications_enabled", True)),
            load_on_startup=bool(getattr(account, "load_on_startup", True)),
            hide_previews=bool(getattr(account, "hide_previews", False)),
            has_custom_sound=bool(getattr(account, "notification_sound", "")),
            proxy_configured=getattr(account, "proxy", None) is not None,
            permission_summary=permission_summary(getattr(account, "permission_policy", None)),
            notification_count=notification_count,
            recovery_events=recovery_events,
            empty=False,
        )

    def _refresh_account_sidebar(self) -> None:
        """Re-render the panel and apply visibility; never touches a profile."""
        panel = getattr(self, "account_sidebar", None)
        if panel is None:
            return
        panel.render(self._build_account_sidebar_snapshot())
        self._apply_sidebar_visibility()

    def _apply_sidebar_visibility(self) -> None:
        panel = getattr(self, "account_sidebar", None)
        splitter = getattr(self, "body_splitter", None)
        if panel is None or splitter is None:
            return
        has_account = self._active_account() is not None
        should_show = bool(self._sidebar_intent) and has_account and not self._sidebar_auto_hidden
        was_shown = self._sidebar_shown

        width = 0
        if should_show:
            saved = int(getattr(self.config.settings, "account_sidebar_width", SIDEBAR_DEFAULT_WIDTH))
            # Keep the conversation usable: cap the panel so the web view
            # retains MIN_CONTENT_WIDTH, and clamp to the configured bounds.
            available = max(SIDEBAR_MIN_WIDTH, int(self.width()) - MIN_CONTENT_WIDTH)
            cap = min(SIDEBAR_MAX_WIDTH, available)
            width = max(SIDEBAR_MIN_WIDTH, min(saved, cap))
            panel.setMinimumWidth(SIDEBAR_MIN_WIDTH)
            panel.setMaximumWidth(cap)

        panel.setVisible(should_show)
        self._sidebar_shown = should_show
        self._update_sidebar_affordances(has_account=has_account, shown=should_show)
        if should_show and not was_shown:
            content_width = max(MIN_CONTENT_WIDTH, int(self.width()) - width)
            splitter.setSizes([content_width, width])
        elif not should_show and was_shown:
            splitter.setSizes([max(MIN_CONTENT_WIDTH, int(self.width())), 0])

    def _update_sidebar_affordances(self, *, has_account: bool, shown: bool) -> None:
        """Keep the collapse/restore controls and the View menu honest.

        The panel's own collapse button disappears along with the panel, so a
        thin edge button takes over while it is hidden — without it a mouse
        user who collapses the panel has no way to bring it back. The shortcut
        text is read from the effective configuration rather than hard-coded:
        the default for this panel is ``Alt+Shift+S`` while ``Alt+S`` collapses
        the *top navigation bar*, and naming the wrong one is exactly how a
        user ends up unable to find the panel again.
        """
        sequence = str(self._effective_shortcuts().get("account_sidebar", "") or "")
        hint = f" ({sequence})" if sequence else ""

        restore = getattr(self, "sidebar_restore_button", None)
        if restore is not None:
            restore.setVisible(has_account and not shown)
            restore.setToolTip(f"Show the account panel{hint}")

        panel = getattr(self, "account_sidebar", None)
        collapse = getattr(panel, "collapse_button", None)
        if collapse is not None:
            collapse.setToolTip(f"Hide the account panel{hint}")

        action = getattr(self, "account_panel_action", None)
        if action is not None:
            action.setChecked(shown)

    def _collapse_account_sidebar(self) -> None:
        """User-initiated collapse; remembered as the preferred state."""
        self._sidebar_intent = False
        self._sidebar_auto_hidden = False
        self.config.settings.account_sidebar_visible = False
        self._apply_sidebar_visibility()
        self._persist_sidebar_state()
        self._set_status("Account panel collapsed")

    def _expand_account_sidebar(self) -> None:
        self._sidebar_intent = True
        self._sidebar_auto_hidden = False
        self.config.settings.account_sidebar_visible = True
        self._apply_sidebar_visibility()
        self._persist_sidebar_state()
        self._set_status("Account panel shown")

    def toggle_account_sidebar(self) -> None:
        """Toggle the contextual account panel (command palette / shortcut)."""
        if self._sidebar_intent and not self._sidebar_auto_hidden:
            self._collapse_account_sidebar()
        else:
            self._expand_account_sidebar()

    def _on_sidebar_splitter_moved(self, _pos: int, index: int) -> None:
        if index != 1:
            return
        panel = getattr(self, "account_sidebar", None)
        if panel is None or not self._sidebar_shown:
            return
        width = panel.width()
        if SIDEBAR_MIN_WIDTH <= width <= SIDEBAR_MAX_WIDTH:
            self.config.settings.account_sidebar_width = width
            self._persist_sidebar_state()

    def _persist_sidebar_state(self) -> None:
        """Persist sidebar preferences without an fsync on every drag event."""
        if self._sidebar_saving:
            return
        self._sidebar_saving = True
        QTimer.singleShot(400, self._persist_sidebar_state_now)

    def _persist_sidebar_state_now(self) -> None:
        self._sidebar_saving = False
        try:
            self.store.save()
        except Exception as exc:
            log.debug("Could not persist account sidebar state: %s", exc)

    def _on_account_sidebar_action(self, action: str) -> None:
        """Map a panel action id to an existing application operation."""
        account = self._active_account()
        if account is None:
            return
        try:
            if action == "load_toggle":
                sessions_map = getattr(self.sessions, "sessions", None)
                session = sessions_map.get(account.id) if isinstance(sessions_map, dict) else None
                if session is None:
                    self._widget_for(account.id)
                    self._set_status(f"{account.name}: loading")
                elif getattr(session, "is_loaded", False) and hasattr(session, "suspend"):
                    # Non-destructive: freezes the hidden page, never purges
                    # the profile directory or clears cookies.
                    session.suspend()
                    self._set_status(f"{account.name}: unloaded (page frozen)")
                elif hasattr(session, "ensure_loaded"):
                    session.ensure_loaded()
                    self._set_status(f"{account.name}: loading")
                else:
                    self._set_status(f"{account.name}: load/unload unavailable")
            elif action == "reload":
                reload_fn = getattr(self.sessions, "reload", None)
                if callable(reload_fn):
                    reload_fn(account.id)
                self._set_status(f"Reloading {account.name}")
            elif action == "open_chat":
                # Focus the account's existing page; individual chats are
                # opened inside WhatsApp Web (no chat-selection API exists).
                self.switch_to_account(account.id)
                self.show_normal()
                self.raise_()
                self.activateWindow()
            elif action == "open_settings":
                self.edit_active_account()
            elif action == "toggle_mute":
                self.registry.update(
                    account.id, notifications_enabled=not account.notifications_enabled
                )
                self.store.save()
                self._set_status(
                    f"{account.name}: desktop notifications "
                    f"{'on' if not account.notifications_enabled else 'off'}"
                )
            elif action == "toggle_startup":
                self.registry.update(
                    account.id, load_on_startup=not account.load_on_startup
                )
                self.store.save()
            elif action == "toggle_previews":
                self.registry.update(account.id, hide_previews=not account.hide_previews)
                self.store.save()
            elif action == "diagnostics":
                self.open_command_center()
            elif action == "recovery":
                self.open_command_center("recovery")
            elif action == "notification_history":
                self.open_notification_center()
            elif action == "permission_audit":
                self.edit_active_account()
            elif action == "resources":
                self.open_performance()
            elif action == "workspace":
                self.open_automation()
        except Exception as exc:
            log.warning("Account panel action %s failed: %s", action, exc)
            self._set_status(f"Action unavailable: {exc}")
        self._refresh_account_sidebar()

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
            self._set_status(f"Session unavailable: {exc}")
            return None
        self.stack.addWidget(widget)
        self._stack_widgets[account_id] = widget
        self._stack_ids.append(account_id)
        return widget

    @pyqtSlot(int)
    def switch_account(self, index: int) -> None:
        accounts = self._workspace_accounts()
        if not (0 <= index < len(accounts)):
            return
        account = accounts[index]
        self.phase6_state["last_account_switch_at"] = time.monotonic()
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
        self._refresh_account_sidebar()
        self._set_status(f"{account.name}: {STATUS_LABELS.get(self.sessions.status_map().get(account.id, 'suspended'), '')}")

    @pyqtSlot(str)
    def switch_to_account(self, account_id: str) -> None:
        accounts = self._workspace_accounts()
        if account_id and not any(str(getattr(account, "id", "")) == account_id for account in accounts):
            profiles = self.phase6.workspaces.list(self.config.accounts)
            match = next((profile for profile in profiles if account_id in profile.account_ids), None)
            if match is not None:
                self.apply_workspace(match.id, manual=False)
            else:
                active = self.phase6.workspaces.active_profile(self.config.accounts)
                active.account_ids.append(account_id)
                active.account_order.append(account_id)
                self.phase6.workspaces.update(active, self.config.accounts)
                self._rebuild_accounts()
            accounts = self._workspace_accounts()
        for index, account in enumerate(accounts):
            if str(getattr(account, "id", "")) == account_id:
                self.show_normal()
                self.switch_account(index)
                return

    def next_account(self) -> None:
        accounts = self._workspace_accounts()
        if len(accounts) > 1:
            self.switch_account((self._current_index() + 1) % len(accounts))

    def previous_account(self) -> None:
        accounts = self._workspace_accounts()
        if len(accounts) > 1:
            self.switch_account((self._current_index() - 1) % len(accounts))

    def _current_index(self) -> int:
        accounts = self._workspace_accounts()
        active_id = getattr(self.sessions, "active_id", None)
        for i, account in enumerate(accounts):
            if account.id == active_id:
                return i
        current = self.stack.currentWidget()
        for i, account in enumerate(accounts):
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
        self.phase6.workspaces.include_account(account.id, self.config.accounts)
        self._refresh_workspace_ui()
        self._rebuild_accounts()
        accounts = self._workspace_accounts()
        index = next((i for i, item in enumerate(accounts) if item.id == account.id), len(accounts) - 1)
        self.switch_account(index)
        self._set_status(f"Added {account.name}")

    def edit_active_account(self) -> None:
        account = self._active_account()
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
        accounts = self._workspace_accounts()
        if not accounts:
            return
        index = self._current_index()
        account = accounts[index]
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
        self.phase6.workspaces.remove_account(account.id, self.config.accounts)
        self.sessions.release(account.id, purge=True)
        self._refresh_workspace_ui()
        self._rebuild_accounts()
        remaining = self._workspace_accounts()
        if remaining:
            self.switch_account(min(index, len(remaining) - 1))
        else:
            self.stack.setCurrentWidget(self.placeholder)
        self._set_status(f"Removed {account.name}")

    # -- actions -----------------------------------------------------------
    def reload_active(self) -> None:
        account = self._active_account()
        if account and self.sessions:
            self.sessions.reload(account.id)

    def free_memory(self) -> None:
        count = self.sessions.free_inactive_memory() if self.sessions else 0
        self._refresh_account_buttons()
        self._set_status(f"Froze {count} inactive account page(s)")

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
        self._set_status("Focus mode on" if self.config.settings.focus_mode else "Focus mode off")

    def open_preferences(self) -> None:
        dialog = PreferencesDialog(
            self.config, self.store, self.autostart,
            on_clear_data=self.clear_session_data,
            on_open_health_report=self.open_health_report,
            on_open_data_lifecycle=self.open_data_lifecycle,
            on_open_session_integrity=self.open_session_integrity,
            on_open_config_conformance=self.open_config_conformance,
            on_notification_diagnostics=getattr(self.notifications, "refresh_diagnostics", None),
            on_test_notification=getattr(self.notifications, "notify_test", None),
            parent=self,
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
                "Proxy and Chromium performance changes apply to the whole "
                "application process and take effect the next time WhatsDuo "
                "starts.",
            )
        if dialog.change_report.get("ai_changed"):
            self.ai_assistant = build_ai_assistant(self.config.settings, self.secret_store)
        if dialog.change_report.get("phase6_changed") or dialog.change_report.get("shortcuts_changed"):
            self._apply_phase6_settings()
        if dialog.change_report.get("isolation_changed"):
            self._set_status(
                "Isolated workspace enabled — open it from Tools → Isolated processes"
                if self.config.settings.process_isolation_enabled
                else "Isolated workspace disabled"
            )
        self._rebuild_accounts()
        self._apply_privacy_state()
        self._set_status("Preferences saved")

    def open_notification_center(self) -> None:
        if not self.notifications:
            return
        dialog = NotificationCenterDialog(
            self.notifications,
            self.registry,
            self,
            on_disable_focus=self._disable_focus_mode,
        )
        dialog.accountRequested.connect(self.switch_to_account)
        dialog.exec()

    def _disable_focus_mode(self) -> None:
        if self.config.settings.focus_mode:
            self.toggle_focus()

    def open_downloads(self) -> None:
        if self.downloads:
            DownloadsDialog(self.downloads, self).exec()

    # -- Phase 2: in-page find, templates, reminders -----------------------
    def open_find(self) -> None:
        account = self._active_account()
        if account is None:
            self._set_status("Add an account before searching.")
            return
        if hasattr(self.sessions, "supports_page_search") and not self.sessions.supports_page_search(account.id):
            self._set_status("This provider does not support in-page search.")
            return
        self.find_bar.show_focus()

    @pyqtSlot(str, bool, bool)
    def _on_find_requested(self, text: str, forward: bool, case_sensitive: bool) -> None:
        account = self._active_account()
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
        account = self._active_account()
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

    def open_whatsapp_business(self) -> None:
        """Phase 2: verify a Business Cloud API token; never send a message."""
        WhatsAppBusinessDialog(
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
        self._set_status("Plugin registry updated")

    def open_updates(self) -> None:
        # Phase 3: the official GitHub Releases source is the default, so no
        # manifest URL is required. The cache only replays a previous
        # verification and is always labelled as cached in the dialog.
        UpdateDialog(
            self.config.settings,
            TRUSTED_RELEASE_KEYS,
            on_change=self.store.save,
            parent=self,
            cache_path=self.store.root / "update-cache.json",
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
        self._set_status(f"Encrypted backup created: {Path(path).name}")
        return meta

    def restore_backup(self, path: Path, passphrase: str) -> dict[str, Any]:
        from ..core.backup import read_backup

        restored, meta = read_backup(path, passphrase)
        # Mutate in place: every store and the account registry hold references
        # to this config's lists and settings object.
        self.config.replace_from(restored)
        self.store.save()
        self._reset_after_config_reload()
        self._set_status("Encrypted backup restored")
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
        self._set_status("Secure wipe complete; scan QR codes again")
        return report

    @pyqtSlot(object)
    def _on_reminder_due(self, reminder: object) -> None:
        account_id = str(getattr(reminder, "account_id", ""))
        account = self.config.account_by_id(account_id)
        if account is None or self.notifications is None:
            return
        if hasattr(self.notifications, "notify_reminder"):
            self.notifications.notify_reminder(account, reminder)
            self._set_status(f"Reminder: {getattr(reminder, 'title', '')}")

    def clear_session_data(self) -> None:
        if self._isolated_workspace is not None and hasattr(
            self._isolated_workspace, "clear_all_data"
        ):
            self._isolated_workspace.clear_all_data()
        if hasattr(self.sessions, "clear_all_data"):
            self.sessions.clear_all_data()
        self.store.save()
        self._set_status("Caches and session cookies cleared")

    def _disable_privacy(self) -> None:
        self.config.settings.privacy_mode = False
        self.store.save()
        self._apply_privacy_state()

    def _apply_privacy_state(self) -> None:
        if self.config.settings.privacy_mode:
            self.stack.setCurrentWidget(self.privacy_page)
        elif self._workspace_accounts():
            self.switch_account(self._current_index())
        else:
            self.stack.setCurrentWidget(self.placeholder)

    # -- detached windows --------------------------------------------------
    def _detach(self, mini: bool) -> None:
        accounts = self._workspace_accounts()
        if not accounts:
            return
        account = self._active_account()
        if account is None:
            return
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
            for index, acc in enumerate(self._workspace_accounts()):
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
            self._set_status("App lock is disabled (enable it in Preferences)")
            return
        self._locked = True
        if self.notifications is not None and hasattr(self.notifications, "set_app_state"):
            self.notifications.set_app_state("locked")
        self.stack.hide()
        self.lock_overlay.setGeometry(self.central.rect())
        self.lock_overlay.show()
        self.lock_overlay.raise_()
        self.lock_overlay.reset()

    def _unlock(self) -> None:
        self._locked = False
        if self.notifications is not None and hasattr(self.notifications, "set_app_state"):
            self.notifications.set_app_state("active")
        self.lock_overlay.hide()
        self.stack.show()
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
        if self.notifications is not None and hasattr(self.notifications, "set_app_state"):
            self.notifications.set_app_state("active")

    def _on_idle_tick(self) -> None:
        if self.sessions and hasattr(self.sessions, "suspend_idle"):
            count = self.sessions.suspend_idle()
            if count:
                self._refresh_account_buttons()
                self._set_status(f"Froze {count} idle account page(s)")

    def _update_unread(self) -> None:
        if self.tray and self.notifications:
            self.tray.set_unread(self.notifications.history.unread())
        # Keep the per-account badges on the account bar in step with history.
        self._refresh_account_buttons()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.lock_overlay.isVisible():
            self.lock_overlay.setGeometry(self.central.rect())
        self._apply_responsive_sidebar(int(event.size().width()))

    def _apply_responsive_sidebar(self, window_width: int) -> None:
        """Auto-collapse the account panel on narrow windows, restore later."""
        panel = getattr(self, "account_sidebar", None)
        if panel is None:
            return
        narrow = window_width < RESPONSIVE_BREAKPOINT
        if narrow and self._sidebar_intent and not self._sidebar_auto_hidden:
            self._sidebar_auto_hidden = True
            self._apply_sidebar_visibility()
            return
        if not narrow and self._sidebar_auto_hidden:
            self._sidebar_auto_hidden = False
            self._apply_sidebar_visibility()
        if self._sidebar_shown:
            # Re-cap the maximum so the conversation keeps its minimum width
            # even when the window shrinks while the panel is open.
            available = max(SIDEBAR_MIN_WIDTH, window_width - MIN_CONTENT_WIDTH)
            panel.setMaximumWidth(min(SIDEBAR_MAX_WIDTH, available))

    def _page_sessions(self) -> list[Any]:
        """Sessions the user is actually looking at right now.

        The active account always counts; anything else only if its widget is
        genuinely visible (a detached window). Visibility is never used to
        *decide* which account is active — that is ``active_id`` — because a
        hidden parent window makes every child report ``isVisible() is False``.
        """
        manager = self.sessions
        if manager is None:
            return []
        sessions_map = getattr(manager, "sessions", None)
        if not isinstance(sessions_map, dict):
            return []
        active_id = getattr(manager, "active_id", None)
        found: list[Any] = []
        active = sessions_map.get(active_id) if active_id else None
        if active is not None:
            found.append(active)
        for account_id, session in sessions_map.items():
            if account_id == active_id:
                continue
            visible = getattr(session, "isVisible", None)
            try:
                if callable(visible) and visible():
                    found.append(session)
            except (RuntimeError, TypeError):
                continue
        return found

    def hideEvent(self, event) -> None:
        """Pause page rendering while the window goes to the tray."""
        super().hideEvent(event)
        for session in self._page_sessions():
            freeze = getattr(session, "freeze_for_hidden_window", None)
            if callable(freeze):
                freeze()

    def showEvent(self, event) -> None:
        """Bring pages back when the window returns from the tray.

        Nothing else in the application resumes a page on restore: sessions
        are only resumed on account switch or via the panel's Load button, so
        a page frozen or left suspended while the window was hidden used to
        stay on screen as a dead frame (typically WhatsApp Web stuck on its
        loading screen) until the user switched accounts by hand.
        """
        super().showEvent(event)
        # Deferred until Qt has finished mapping the window: the WebEngine
        # visibility checks below need a mapped widget to be meaningful.
        QTimer.singleShot(0, self._resume_pages_after_show)

    def _resume_pages_after_show(self) -> None:
        if not self.isVisible():
            return  # hidden again before the deferred call ran
        for session in self._page_sessions():
            status = str(getattr(session, "status", "") or "")
            if status == "blank":
                # A blank main frame never comes back on its own and the
                # bounded recovery may already have spent its attempts. One
                # reload is the existing, non-destructive manual recovery
                # path: it never clears cookies or the profile.
                reload_fn = getattr(session, "reload_page", None)
                if callable(reload_fn):
                    reload_fn()
                    continue
            ensure = getattr(session, "ensure_loaded", None)
            if callable(ensure):
                # Thaws a page frozen while hidden, resumes one that was
                # suspended, and re-arms bounded recovery when it had failed.
                # A healthy page is left exactly as it is — no reload.
                ensure()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        notifications = getattr(self, "notifications", None)
        if notifications is not None and hasattr(notifications, "set_app_state"):
            notifications.set_app_state(self._phase6_app_state())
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
        if self.notifications is not None and hasattr(self.notifications, "shutdown"):
            self.notifications.shutdown()
        self.shutdown_phase6()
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
        shortcuts = self._effective_shortcuts()
        # Ctrl+K is an application-wide exception: the palette must work even
        # while a QtWebEngine page has keyboard focus.
        if sequence == shortcuts.get("command_palette"):
            self.open_command_palette()
            return True
        # Do not steal other Ctrl/Cmd shortcuts from the WhatsApp Web page (bug B8).
        if in_web_view and (modifiers & Qt.KeyboardModifier.ControlModifier):
            return super().eventFilter(obj, event)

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
        if sequence == shortcuts.get("workspaces"):
            self.open_workspaces()
            return True
        if sequence == shortcuts.get("command_center"):
            self.open_command_center()
            return True
        if sequence == shortcuts.get("network_diagnostics"):
            self.open_network_intelligence()
            return True
        if sequence == shortcuts.get("session_recovery"):
            self.open_session_recovery()
            return True
        if sequence == shortcuts.get("performance"):
            self.open_performance()
            return True
        if sequence == shortcuts.get("automation"):
            self.open_automation()
            return True
        if sequence == shortcuts.get("health_report"):
            self.open_health_report()
            return True
        if sequence == shortcuts.get("data_lifecycle"):
            self.open_data_lifecycle()
            return True
        if sequence == shortcuts.get("session_integrity"):
            self.open_session_integrity()
            return True
        if sequence == shortcuts.get("config_conformance"):
            self.open_config_conformance()
            return True
        if sequence == shortcuts.get("account_sidebar"):
            self.toggle_account_sidebar()
            return True
        return super().eventFilter(obj, event)
