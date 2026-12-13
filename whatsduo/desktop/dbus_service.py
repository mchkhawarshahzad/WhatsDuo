"""D-Bus application service for desktop integration and global shortcuts.

Wayland does not allow X11-style global key grabs. The portable approach is to
expose a D-Bus service and let the user bind a shortcut in GNOME/KDE settings:

    gdbus call --session --dest org.whatsduo.WhatsDuo \\
      --object-path /org/whatsduo/WhatsDuo \\
      --method org.whatsduo.WhatsDuo.Show

``SwitchAccount`` takes a 1-based index, ``SwitchTo`` an account id.
``OpenTemplates``, ``OpenReminders`` and ``FindInPage`` open Phase 2
productivity views; ``OpenSecurity`` opens the Phase 3 security centre and
``OpenAITools`` opens the Phase 4a consent-gated text tools.
``OpenIsolatedWorkspace`` and ``OpenMatrixPrototype`` open the Phase 4b
opt-in views; ``OpenPlugins`` and ``CheckForUpdates`` open the Phase 5a
ecosystem and verified-update views. Phase 6 adds the command palette,
Command Center, workspace switch and dedicated insight/automation panels.
Phase 7 adds ``OpenHealthReport`` for the local-only health report panel.
Phase 8 adds ``OpenDataLifecycle`` for local retention controls. Phase 9
adds ``OpenSessionIntegrity`` for local profile integrity audits and
``OpenConfigConformance`` for local configuration conformance audits. All work
without a global key grab.
"""

from __future__ import annotations

import logging
from typing import Callable

from PyQt6.QtCore import QObject, pyqtClassInfo, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusInterface

from .. import APP_ID

log = logging.getLogger(__name__)

SERVICE = APP_ID
PATH = "/org/whatsduo/WhatsDuo"
IFACE = APP_ID


def notify_existing_instance() -> bool:
    """Ask an already running instance to show itself. Returns True if found."""
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    iface = QDBusInterface(SERVICE, PATH, IFACE, bus)
    if not iface.isValid():
        return False
    iface.call("Show")
    return True


@pyqtClassInfo("D-Bus Interface", IFACE)
class AppDBusService(QObject):
    def __init__(self, callbacks: dict[str, Callable[..., None]], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.callbacks = callbacks
        self.registered = False

    def register(self) -> bool:
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            log.info("No session bus; D-Bus integration disabled")
            return False
        if not bus.registerService(SERVICE):
            log.info("D-Bus service %s already registered", SERVICE)
            return False
        self.registered = bus.registerObject(
            PATH, self, QDBusConnection.RegisterOption.ExportAllSlots
        )
        return self.registered

    def _call(self, name: str, *args: object) -> None:
        callback = self.callbacks.get(name)
        if callback:
            try:
                callback(*args)
            except Exception as exc:
                log.warning("D-Bus callback %s failed: %s", name, exc)

    @pyqtSlot()
    def Show(self) -> None:
        self._call("show")

    @pyqtSlot()
    def Hide(self) -> None:
        self._call("hide")

    @pyqtSlot(int)
    def SwitchAccount(self, index: int) -> None:
        self._call("switch_account", int(index))

    @pyqtSlot(str)
    def SwitchTo(self, account_id: str) -> None:
        self._call("switch_to", str(account_id))

    @pyqtSlot()
    def ToggleFocusMode(self) -> None:
        self._call("toggle_focus")

    @pyqtSlot()
    def OpenNotifications(self) -> None:
        self._call("open_notifications")

    @pyqtSlot()
    def OpenTemplates(self) -> None:
        self._call("open_templates")

    @pyqtSlot()
    def OpenReminders(self) -> None:
        self._call("open_reminders")

    @pyqtSlot()
    def FindInPage(self) -> None:
        self._call("find_in_page")

    @pyqtSlot()
    def OpenSecurity(self) -> None:
        self._call("open_security")

    @pyqtSlot()
    def OpenAITools(self) -> None:
        self._call("open_ai_tools")

    @pyqtSlot()
    def OpenIsolatedWorkspace(self) -> None:
        self._call("open_isolated_workspace")

    @pyqtSlot()
    def OpenMatrixPrototype(self) -> None:
        self._call("open_matrix_prototype")

    @pyqtSlot()
    def OpenWhatsappBusiness(self) -> None:
        self._call("open_whatsapp_business")

    @pyqtSlot()
    def OpenPlugins(self) -> None:
        self._call("open_plugins")

    @pyqtSlot()
    def CheckForUpdates(self) -> None:
        self._call("check_for_updates")

    @pyqtSlot()
    def OpenCommandPalette(self) -> None:
        self._call("open_command_palette")

    @pyqtSlot()
    def OpenCommandCenter(self) -> None:
        self._call("open_command_center")

    @pyqtSlot()
    def OpenWorkspaces(self) -> None:
        self._call("open_workspaces")

    @pyqtSlot(str)
    def SwitchWorkspace(self, workspace_id: str) -> None:
        self._call("switch_workspace", str(workspace_id))

    @pyqtSlot()
    def OpenNetworkIntelligence(self) -> None:
        self._call("open_network_intelligence")

    @pyqtSlot()
    def OpenSessionRecovery(self) -> None:
        self._call("open_session_recovery")

    @pyqtSlot()
    def OpenPerformance(self) -> None:
        self._call("open_performance")

    @pyqtSlot()
    def OpenAutomation(self) -> None:
        self._call("open_automation")

    @pyqtSlot()
    def OpenHealthReport(self) -> None:
        self._call("open_health_report")

    @pyqtSlot()
    def OpenDataLifecycle(self) -> None:
        self._call("open_data_lifecycle")

    @pyqtSlot()
    def OpenSessionIntegrity(self) -> None:
        self._call("open_session_integrity")

    @pyqtSlot()
    def OpenConfigConformance(self) -> None:
        self._call("open_config_conformance")

    @pyqtSlot()
    def ResumeWorkspaceSchedule(self) -> None:
        self._call("resume_schedule")

    @pyqtSlot()
    def Quit(self) -> None:
        self._call("quit")
