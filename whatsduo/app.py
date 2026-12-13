"""Application composition root.

Chromium flags MUST be set before any QtWebEngine module is imported, so this
module loads the pure-Python config first and only then imports Qt.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from typing import Sequence

from . import APP_ID, APP_NAME, __version__
from .core.chromium import build_chromium_flags
from .core.config import ConfigStore
from .core.phase6 import default_phase6_services
from .core.ecosystem import PluginManager
from .core.security import SecretStore
from .providers.ai import build_ai_assistant
from .ecosystem.keys import TRUSTED_PLUGIN_KEYS

log = logging.getLogger(__name__)


def _configure_chromium(config) -> None:
    proxy_flag = config.settings.global_proxy.chromium_flag()
    flags = build_chromium_flags(config.settings, proxy_flag)
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", " ".join(flags))


def main(argv: Sequence[str] | None = None) -> int:
    started = time.monotonic()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    store = ConfigStore()
    config = store.load()
    _configure_chromium(config)
    phase6 = default_phase6_services(store, config)

    # Qt imports happen AFTER the Chromium flags are in place.
    from PyQt6.QtWidgets import QApplication

    from .core.accounts import AccountRegistry
    from .core.notification_history import NotificationHistory
    from .core.reminders import ReminderStore
    from .core.templates import TemplateStore
    from .desktop.autostart import AutostartManager
    from .desktop.dbus_service import AppDBusService, notify_existing_instance
    from .desktop.downloads import DownloadManager
    from .desktop.icons import app_icon
    from .desktop.notifications import NotificationService
    from .desktop.reminders import ReminderScheduler
    from .desktop.sessions import SessionManager
    from .desktop.theme import ThemeManager
    from .desktop.tray import TrayController
    from .ui.main_window import MainWindow

    QApplication.setApplicationName(APP_NAME)
    QApplication.setApplicationVersion(__version__)
    QApplication.setOrganizationName("SamraLabs")
    QApplication.setDesktopFileName(APP_ID)
    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())

    if notify_existing_instance():
        log.info("Another WhatsDuo instance is running; asking it to show itself")
        return 0

    registry = AccountRegistry(store, config)
    history = NotificationHistory(config.notification_history, config.settings.notification_history_limit)
    config.notification_history = history.records  # write-through list
    templates = TemplateStore(config.templates)
    reminders = ReminderStore(config.reminders)
    config.templates = templates.records
    config.reminders = reminders.records

    downloads = DownloadManager()
    notifications = NotificationService(store, history)
    sessions = SessionManager(store, registry, notifications, downloads)
    theme = ThemeManager(config.settings)
    autostart = AutostartManager()
    tray = TrayController(app_icon(), app) if TrayController.available() else None
    if tray is None:
        log.warning("No system tray available; the window will offer an explicit Quit action")
    else:
        tray.show()
        notifications.set_tray(tray.icon)

    reminder_scheduler = ReminderScheduler(store, reminders)
    secret_store = SecretStore()
    ai_assistant = build_ai_assistant(config.settings, secret_store)
    plugin_manager = PluginManager(store.root, TRUSTED_PLUGIN_KEYS, __version__)
    window = MainWindow(
        config, store, registry, sessions, notifications, theme, autostart, tray,
        downloads, templates, reminders, reminder_scheduler,
        ai_assistant=ai_assistant, secret_store=secret_store,
        plugin_manager=plugin_manager,
        phase6=phase6, startup_ms=int((time.monotonic() - started) * 1000),
    )

    dbus = AppDBusService(
        {
            "show": window.show_normal,
            "hide": window.hide,
            "switch_account": lambda index: window.switch_account(int(index) - 1),
            "switch_to": window.switch_to_account,
            "toggle_focus": window.toggle_focus,
            "open_notifications": window.open_notification_center,
            "open_templates": window.open_templates,
            "open_reminders": window.open_reminders,
            "find_in_page": window.open_find,
            "open_security": window.open_security_center,
            "open_ai_tools": window.open_ai_tools,
            "open_isolated_workspace": window.open_isolated_workspace,
            "open_matrix_prototype": window.open_matrix_prototype,
            "open_whatsapp_business": window.open_whatsapp_business,
            "open_plugins": window.open_plugins,
            "check_for_updates": window.open_updates,
            "open_command_palette": window.open_command_palette,
            "open_command_center": lambda: window.open_command_center(),
            "open_workspaces": window.open_workspaces,
            "switch_workspace": lambda workspace_id: window.apply_workspace(workspace_id, manual=True),
            "open_network_intelligence": window.open_network_intelligence,
            "open_session_recovery": window.open_session_recovery,
            "open_performance": window.open_performance,
            "open_automation": window.open_automation,
            "open_health_report": window.open_health_report,
            "open_data_lifecycle": window.open_data_lifecycle,
            "open_session_integrity": window.open_session_integrity,
            "open_config_conformance": window.open_config_conformance,
            "resume_schedule": window.resume_workspace_schedule,
            "quit": window.quit_app,
        }
    )
    dbus.register()
    theme.apply()
    window.apply_active_theme()
    app.aboutToQuit.connect(window.shutdown_phase6)

    if config.settings.launch_at_startup:
        autostart.set_enabled(True)
    sessions.preload_startup_accounts()
    reminder_scheduler.start()
    reminder_scheduler.check()  # fire anything that became due while closed
    startup = window.phase6_startup_behavior()
    if startup == "hide" and tray is not None:
        window.hide()
    elif startup == "minimize":
        window.show()
        window.showMinimized()
    elif startup == "show":
        window.show()
    elif config.settings.start_minimized and tray is not None:
        window.hide()
    else:
        window.show()
    if window.isVisible():
        window.apply_workspace_startup()

    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
