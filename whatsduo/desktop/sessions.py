"""Lazy session lifecycle manager.

Profiles/views are created only when an account is first activated (or marked
``load_on_startup``), which keeps startup cost proportional to what the user
actually opens. Removal is ordered: disconnect → unload → deleteLater → purge
the profile directory, fixing the v1.6.2 teardown bug.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QMessageBox

from ..core.accounts import AccountRegistry
from ..core.config import ConfigStore
from ..core.permissions import decide, label_for
from ..core.secure_wipe import secure_delete_tree
from .downloads import DownloadManager
from .notifications import NotificationService
from .session import ChatSession

log = logging.getLogger(__name__)


class QtPermissionGate:
    """Shows a consent dialog for web feature permissions (default: ask)."""

    def ask(self, account: Any, feature_key: str) -> tuple[str, bool]:
        remembered = decide(account, feature_key)
        if remembered in ("allow", "deny"):
            return remembered, False
        box = QMessageBox()
        box.setWindowTitle("Permission request — WhatsDuo")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            f"<b>{account.name}</b> ({account.provider}) is requesting:<br><br>"
            f"{label_for(feature_key)}"
        )
        box.setInformativeText(
            "Only grant this if you initiated the action. The decision can be "
            "changed per account in Preferences."
        )
        remember = QCheckBox("Remember for this account")
        remember.setChecked(False)
        box.setCheckBox(remember)
        allow = box.addButton("Allow", QMessageBox.ButtonRole.AcceptRole)
        deny = box.addButton("Deny", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(deny)
        box.exec()
        return ("allow" if box.clickedButton() is allow else "deny"), remember.isChecked()


class SessionManager(QObject):
    statusChanged = pyqtSignal(str, str)
    downloadStarted = pyqtSignal(object)
    permissionNeeded = pyqtSignal(str, str)
    recoveryEvent = pyqtSignal(str, str, str, bool)

    def __init__(
        self,
        store: ConfigStore,
        registry: AccountRegistry,
        notifications: NotificationService,
        downloads: DownloadManager,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.registry = registry
        self.notifications = notifications
        self.downloads = downloads
        self.gate = QtPermissionGate()
        self.sessions: dict[str, ChatSession] = {}
        self.active_id: str | None = None
        self._pending_purge: set[str] = set()

    # -- acquisition -------------------------------------------------------
    def acquire(self, account_id: str) -> ChatSession:
        existing = self.sessions.get(account_id)
        if existing is not None:
            return existing
        account = self.registry.get(account_id)
        if account is None:
            raise KeyError(account_id)
        session = ChatSession(account, self.store, self.gate)
        session.statusChanged.connect(self.statusChanged.emit)
        if hasattr(session, "recoveryEvent"):
            session.recoveryEvent.connect(self.recoveryEvent.emit)
        session.webNotification.connect(
            lambda notification, acc=account: self.notifications.present(acc, notification)
        )
        session.downloadStarted.connect(self._on_download)
        session.permissionNeeded.connect(self.permissionNeeded.emit)
        self.sessions[account_id] = session
        return session

    def preload_startup_accounts(self) -> None:
        """Load startup accounts without exceeding the configured memory cap."""
        accounts = [a for a in self.registry.list() if a.load_on_startup]
        limit = max(1, int(self.store.config.settings.max_loaded_sessions))
        # Keep the currently active account loaded first.
        accounts.sort(key=lambda a: a.id != self.active_id)
        for account in accounts[:limit]:
            try:
                self.acquire(account.id).ensure_loaded()
            except Exception as exc:  # QtWebEngine may be unavailable (headless)
                log.warning("Could not preload %s: %s", account.id, exc)

    def _on_download(self, request: object) -> None:
        self.downloads.add(request)
        self.downloadStarted.emit(request)

    # -- activation --------------------------------------------------------
    def mark_active(self, account_id: str) -> None:
        self.active_id = account_id
        session = self.sessions.get(account_id)
        if session:
            session.ensure_loaded()  # resume a suspended account on switch
            session.last_active = time.time()
        self._enforce_limit()

    def _enforce_limit(self) -> None:
        limit = max(1, int(self.store.config.settings.max_loaded_sessions))
        loaded = [s for s in self.sessions.values() if s.is_loaded and s.account.id != self.active_id]
        if len(loaded) + (1 if self.active_id in self.sessions else 0) <= limit:
            return
        loaded.sort(key=lambda s: s.last_active)
        for session in loaded[: max(0, len(loaded) - limit + 1)]:
            session.suspend()

    def suspend_idle(self) -> int:
        minutes = int(self.store.config.settings.idle_suspend_minutes)
        if minutes <= 0:
            return 0
        threshold = minutes * 60
        now = time.time()
        count = 0
        for session in self.sessions.values():
            if (
                session.is_loaded
                and session.account.id != self.active_id
                and now - session.last_active > threshold
            ):
                session.suspend()
                count += 1
        return count

    def free_inactive_memory(self) -> int:
        """Freeze inactive pages without discarding their cached assets."""
        count = 0
        for session in self.sessions.values():
            if session.account.id != self.active_id and session.is_loaded:
                session.suspend()
                count += 1
        return count

    def clear_all_data(self) -> int:
        """Clear HTTP caches and cookies for every account (explicit user action)."""
        count = 0
        for session in self.sessions.values():
            try:
                session.profile.clearHttpCache()
                cookie_store = session.profile.cookieStore()
                if cookie_store is not None:
                    cookie_store.deleteAllCookies()
                if hasattr(session, "suppress_recovery_once"):
                    session.suppress_recovery_once()
                session.setUrl(QUrl("about:blank"))
                session.invalidate_loaded_page()
                session._set_status("suspended")
                count += 1
            except Exception as exc:
                log.warning("Could not clear data for %s: %s", session.account.id, exc)
        return count

    def secure_clear_all_data(self) -> dict[str, object]:
        """Unload every profile, then best-effort wipe its on-disk directory.

        The caller must rebuild the UI's session widgets afterwards: this
        releases all QWebEngineViews so Chromium no longer holds the files.
        This is an explicit user action and signs the user out of every
        account (QR pairing is required again).
        """
        for session in self.sessions.values():
            try:
                session.profile.clearHttpCache()
                cookie_store = session.profile.cookieStore()
                if cookie_store is not None:
                    cookie_store.deleteAllCookies()
                if hasattr(session, "suppress_recovery_once"):
                    session.suppress_recovery_once()
                session.setUrl(QUrl("about:blank"))
                session.invalidate_loaded_page()
            except Exception as exc:
                log.warning("Could not clear web data before wipe: %s", exc)
        self.release_all()
        # deleteLater() is deferred; process it before touching profile files.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()

        summary: dict[str, object] = {
            "accounts": 0, "files": 0, "overwritten": 0, "skipped_large": 0,
            "directories": 0, "bytes_overwritten": 0, "errors": [],
        }
        errors: list[str] = []
        for account in self.registry.list():
            paths = (
                self.store.session_dir(account.id),
                self.store.isolated_session_dir(account.id),
            )
            summary["accounts"] = int(summary["accounts"]) + 1
            for path in paths:
                try:
                    report = secure_delete_tree(path, root=self.store.root)
                except (OSError, ValueError) as exc:
                    errors.append(f"{account.id}: {exc}")
                    continue
                for key in ("files", "overwritten", "skipped_large", "directories", "bytes_overwritten"):
                    summary[key] = int(summary[key]) + getattr(report, key)
                errors.extend(f"{account.id}: {msg}" for msg in report.errors)
        summary["errors"] = errors[:20]
        # Recreate 0700 session directories for the next lazy profile load.
        self.store.save()
        return summary

    def reload(self, account_id: str) -> None:
        session = self.sessions.get(account_id)
        if session:
            session.reload_page()

    def supports_page_search(self, account_id: str) -> bool:
        """Capability check before showing the in-page find bar."""
        from ..core.capabilities import get_provider

        account = self.registry.get(account_id)
        return bool(account and get_provider(account.provider).capabilities.page_search)

    def find_text(
        self,
        account_id: str,
        text: str,
        *,
        forward: bool = True,
        case_sensitive: bool = False,
        callback: object = None,
    ) -> bool:
        """Search the rendered page via the official ``QWebEngineView.findText`` API.

        This is per-page text search only — NOT global chat search. It never
        reads WhatsApp's chat data or injects JavaScript.
        """
        session = self.sessions.get(account_id)
        if session is None or not self.supports_page_search(account_id):
            return False
        from PyQt6.QtWebEngineCore import QWebEnginePage

        flags = QWebEnginePage.FindFlag(0)
        if case_sensitive:
            flags |= QWebEnginePage.FindFlag.FindCaseSensitively
        if not forward:
            flags |= QWebEnginePage.FindFlag.FindBackward
        handler = callback if callable(callback) else (lambda _found: None)
        try:
            session.findText(text, flags, handler)
        except Exception as exc:
            log.warning("findText failed for %s: %s", account_id, exc)
            return False
        return True

    def clear_find(self, account_id: str) -> None:
        """Clear the current page highlight (empty search string)."""
        session = self.sessions.get(account_id)
        if session is not None:
            try:
                session.findText("")
            except Exception:
                pass

    def status_map(self) -> dict[str, str]:
        return {aid: session.status for aid, session in self.sessions.items()}

    def page_states(self) -> dict[str, dict[str, object]]:
        """Observable page/recovery state for Phase 6 diagnostics.

        No page content, cookies, local storage or authentication material is
        read. Only QtWebEngine load signals, bounded histories and the public
        cache path are returned.
        """
        states: dict[str, dict[str, object]] = {}
        for account_id, session in self.sessions.items():
            raw = session.recovery_state() if hasattr(session, "recovery_state") else {}
            states[account_id] = {
                "account_id": account_id,
                "status": str(raw.get("status", getattr(session, "status", "unknown"))),
                "is_loaded": bool(raw.get("is_loaded", getattr(session, "is_loaded", False))),
                "last_successful_load": str(raw.get("last_successful_load", "")),
                "failed_navigation_history": list(raw.get("failed_navigation_history", []) or []),
                "renderer_crashes": list(raw.get("renderer_crashes", []) or []),
                "recovery_attempts": int(raw.get("recovery_attempts", 0) or 0),
                "cache_path": str(self.store.session_dir(account_id) / "cache"),
                "pid": 0,
            }
        return states

    # -- removal -----------------------------------------------------------
    def release(self, account_id: str, *, purge: bool = True) -> bool:
        session = self.sessions.pop(account_id, None)
        if session is None:
            return False
        session.prepare_for_removal()
        session.setParent(None)
        session.hide()
        session.deleteLater()
        if self.active_id == account_id:
            self.active_id = None
        if purge:
            self._pending_purge.add(account_id)
            QTimer.singleShot(400, lambda: self._purge(account_id))
        return True

    def _purge(self, account_id: str) -> None:
        if account_id not in self._pending_purge:
            return
        self._pending_purge.discard(account_id)
        removed = self.registry.purge_session_dir(account_id)
        log.info("Session data for %s %s", account_id, "removed" if removed else "not found")

    def release_all(self) -> None:
        for account_id in list(self.sessions):
            session = self.sessions.pop(account_id)
            session.prepare_for_removal()
            session.setParent(None)
            session.deleteLater()
