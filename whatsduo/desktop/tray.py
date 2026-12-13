"""System tray / app indicator controller."""

from __future__ import annotations

import logging

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

log = logging.getLogger(__name__)


class TrayController(QObject):
    openRequested = pyqtSignal()
    quitRequested = pyqtSignal()
    accountRequested = pyqtSignal(str)
    workspaceRequested = pyqtSignal(str)
    focusToggled = pyqtSignal()
    centerRequested = pyqtSignal()
    lockRequested = pyqtSignal()

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.icon = QSystemTrayIcon(icon, parent)
        self.icon.setToolTip("WhatsDuo")
        self.menu = QMenu()
        self.accounts_menu = QMenu("Switch account")
        self.workspaces_menu = QMenu("Switch workspace")
        self.menu.addMenu(self.accounts_menu)
        self.menu.addMenu(self.workspaces_menu)
        self.active_workspace = ""
        self.open_action = self.menu.addAction("Open WhatsDuo")
        self.center_action = self.menu.addAction("Notification centre")
        self.focus_action = self.menu.addAction("Focus mode")
        self.focus_action.setCheckable(True)
        self.lock_action = self.menu.addAction("Lock now")
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("Quit")
        self.icon.setContextMenu(self.menu)

        self.open_action.triggered.connect(self.openRequested.emit)
        self.center_action.triggered.connect(self.centerRequested.emit)
        self.focus_action.triggered.connect(self.focusToggled.emit)
        self.lock_action.triggered.connect(self.lockRequested.emit)
        self.quit_action.triggered.connect(self.quitRequested.emit)
        self.icon.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.openRequested.emit()

    @staticmethod
    def available() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def show(self) -> None:
        self.icon.show()

    def rebuild_accounts(self, accounts: list[object], statuses: dict[str, str] | None = None) -> None:
        self.accounts_menu.clear()
        statuses = statuses or {}
        for account in accounts:
            account_id = str(getattr(account, "id", ""))
            name = str(getattr(account, "name", "?"))
            status = statuses.get(account_id, "")
            label = f"{name} — {status}" if status else name
            action = self.accounts_menu.addAction(label)
            action.triggered.connect(lambda checked=False, aid=account_id: self.accountRequested.emit(aid))
        if not accounts:
            placeholder = self.accounts_menu.addAction("No accounts")
            placeholder.setEnabled(False)

    def set_workspaces(self, workspaces: list[object], active_id: str = "") -> None:
        """Expose the local workspace switcher in the tray context menu."""
        self.workspaces_menu.clear()
        self.active_workspace = ""
        for workspace in workspaces:
            workspace_id = str(getattr(workspace, "id", ""))
            name = str(getattr(workspace, "name", "?"))
            if workspace_id == active_id:
                self.active_workspace = name
            action = self.workspaces_menu.addAction(("● " if workspace_id == active_id else "  ") + name)
            action.triggered.connect(
                lambda checked=False, wid=workspace_id: self.workspaceRequested.emit(wid)
            )
        if not workspaces:
            placeholder = self.workspaces_menu.addAction("No workspaces")
            placeholder.setEnabled(False)

    def set_focus_checked(self, checked: bool) -> None:
        self.focus_action.setChecked(checked)

    def set_unread(self, count: int) -> None:
        prefix = f"WhatsDuo — {self.active_workspace}" if self.active_workspace else "WhatsDuo"
        self.icon.setToolTip(f"{prefix} — {count} unread" if count else prefix)

    def show_message(self, title: str, body: str, msecs: int = 6000) -> None:
        if self.icon.isVisible():
            self.icon.showMessage(title, body, self.icon.icon(), msecs)
