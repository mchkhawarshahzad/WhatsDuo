"""One isolated WhatsApp Web session (QtWebEngine adapter).

Improvements over v1.6.2: exact host allowlist, consent-based feature
permissions, safe download filenames, load-state signalling, ordered teardown,
per-profile cache budget, and no dead JS-console notification hook.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from PyQt6.QtCore import QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEngineNotification, QWebEnginePage, QWebEngineProfile
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QFileDialog

from ..core.capabilities import ProviderSpec, get_provider
from ..core.config import ConfigStore
from ..core.downloads import expand_dir, sanitize_filename, unique_path
from ..core.models import Account
from ..core.permissions import feature_name
from ..providers.whatsapp_web import chrome_user_agent

log = logging.getLogger(__name__)


class ExternalLinkPage(QWebEnginePage):
    """External links go to the default browser; exact host allowlist."""

    def __init__(self, profile: QWebEngineProfile, provider: ProviderSpec, parent=None) -> None:
        super().__init__(profile, parent)
        self.provider = provider
        self._popup_helpers: list[QWebEnginePage] = []

    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
        # Do not log web page console output: it can contain message content.
        return

    def acceptNavigationRequest(self, url: QUrl, nav_type, is_main_frame: bool) -> bool:
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            host = url.host().lower()
            if url.scheme() in ("http", "https") and host and not self.provider.allows_host(host):
                QDesktopServices.openUrl(url)
                return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def createWindow(self, win_type):
        helper = QWebEnginePage(self.profile(), self)
        self._popup_helpers.append(helper)

        def _open_and_cleanup(url: QUrl) -> None:
            if url.isValid() and url.scheme() in ("http", "https"):
                QDesktopServices.openUrl(url)
            self._popup_helpers.remove(helper) if helper in self._popup_helpers else None
            helper.deleteLater()

        helper.urlChanged.connect(_open_and_cleanup)
        return helper


class ChatSession(QWebEngineView):
    """A single account's web view with an isolated persistent profile."""

    statusChanged = pyqtSignal(str, str)
    webNotification = pyqtSignal(object)
    downloadStarted = pyqtSignal(object)
    permissionNeeded = pyqtSignal(str, str)

    def __init__(
        self,
        account: Account,
        store: ConfigStore,
        permission_gate: object,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.account = account
        self.store = store
        self.permission_gate = permission_gate
        self.provider = get_provider(account.provider)
        self.is_loaded = False
        self.status = "suspended"
        self.last_active = time.time()
        self._removing = False
        self._last_permission: tuple[str, float] = ("", 0.0)

        storage = Path(store.session_dir(account.id))
        storage.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                storage.chmod(0o700)
            except OSError:
                pass

        settings = store.config.settings
        self.profile = QWebEngineProfile(f"whatsduo-{account.id}", self)
        self.profile.setPersistentStoragePath(str(storage))
        self.profile.setCachePath(str(storage / "cache"))
        self.profile.setHttpCacheMaximumSize(max(0, settings.http_cache_mb) * 1024 * 1024)
        self.profile.setHttpUserAgent(chrome_user_agent())
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        self.profile.setNotificationPresenter(self._on_web_notification)
        self.profile.downloadRequested.connect(self.handle_download)

        self.web_page = ExternalLinkPage(self.profile, self.provider, self)
        self.web_page.loadStarted.connect(self._on_load_started)
        self.web_page.loadFinished.connect(self._on_load_finished)
        self.web_page.urlChanged.connect(self._on_url_changed)
        self.setPage(self.web_page)
        self._connect_permission_signals()

    # -- permissions -------------------------------------------------------
    def _connect_permission_signals(self) -> None:
        try:
            self.web_page.permissionRequested.connect(self._on_permission_object)
        except (AttributeError, TypeError):
            pass
        try:
            self.web_page.featurePermissionRequested.connect(self._on_legacy_permission)
        except (AttributeError, TypeError):
            pass

    def _deduplicate(self, key: str) -> bool:
        now = time.monotonic()
        if key == self._last_permission[0] and now - self._last_permission[1] < 1.0:
            return True
        self._last_permission = (key, now)
        return False

    def _ask(self, key: str) -> str:
        self.permissionNeeded.emit(self.account.id, key)
        try:
            decision, remember = self.permission_gate.ask(self.account, key)
        except Exception as exc:
            log.warning("Permission gate failed: %s", exc)
            return "deny"
        if remember and decision in ("allow", "deny"):
            self.account.set_permission(key, decision)
            self.store.save()
        return decision if decision in ("allow", "deny") else "deny"

    def _on_permission_object(self, permission) -> None:
        key = feature_name(permission.permissionType())
        if self._deduplicate(key):
            return
        decision = self._ask(key)
        try:
            if decision == "allow":
                permission.grant()
            else:
                permission.deny()
        except (RuntimeError, AttributeError):
            pass

    def _on_legacy_permission(self, origin, feature) -> None:
        key = feature_name(feature)
        if self._deduplicate(key):
            return
        decision = self._ask(key)
        policy = (
            QWebEnginePage.PermissionPolicy.PermissionGrantedByUser
            if decision == "allow"
            else QWebEnginePage.PermissionPolicy.PermissionDeniedByUser
        )
        try:
            self.web_page.setFeaturePermission(origin, feature, policy)
        except (RuntimeError, AttributeError):
            pass

    # -- load state --------------------------------------------------------
    def _set_status(self, status: str) -> None:
        if status != self.status:
            self.status = status
            self.statusChanged.emit(self.account.id, status)

    def _on_load_started(self) -> None:
        if not self._removing:
            self._set_status("loading")

    def _on_load_finished(self, ok: bool) -> None:
        if not self._removing:
            self._set_status("ready" if ok else "failed")

    def _on_url_changed(self, url: QUrl) -> None:
        if self._removing:
            return
        if url.isEmpty() or url.toString() == "about:blank":
            self._set_status("suspended")
        elif not self.provider.allows_host(url.host()):
            self._set_status("external")

    def ensure_loaded(self) -> None:
        self.last_active = time.time()
        if not self.is_loaded:
            self.load(QUrl(self.provider.url))
            self.is_loaded = True

    def suspend(self) -> None:
        if self.is_loaded:
            self.setUrl(QUrl("about:blank"))
            self.profile.clearHttpCache()
            self.is_loaded = False
        self._set_status("suspended")

    def reload_page(self) -> None:
        self.last_active = time.time()
        self.is_loaded = True
        self.load(QUrl(self.provider.url))

    # -- web notifications -------------------------------------------------
    def _on_web_notification(self, notification: QWebEngineNotification) -> None:
        # We do NOT call notification.show(): that would render a second,
        # in-page notification in addition to the native one (v1.6.2 bug B9).
        if not self._removing:
            self.webNotification.emit(notification)

    # -- downloads ---------------------------------------------------------
    def handle_download(self, download: QWebEngineDownloadRequest) -> None:
        settings = self.store.config.settings
        suggested = sanitize_filename(download.downloadFileName() or download.suggestedFileName())
        target_dir = expand_dir(settings.download_dir)
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                target_dir.chmod(0o700)
        except OSError as exc:
            log.warning("Download directory unavailable (%s); falling back to ~/Downloads", exc)
            target_dir = expand_dir("~/Downloads")
            target_dir.mkdir(parents=True, exist_ok=True)

        if settings.ask_before_download:
            chosen, _ = QFileDialog.getSaveFileName(self, "Save File", str(target_dir / suggested))
            if not chosen:
                download.cancel()
                return
            target_dir = Path(chosen).parent
            suggested = sanitize_filename(Path(chosen).name)
        try:
            final_name = unique_path(target_dir, suggested).name
        except FileExistsError:
            download.cancel()
            return
        download.setDownloadDirectory(str(target_dir))
        download.setDownloadFileName(final_name)
        download.accept()
        self.downloadStarted.emit(download)

    # -- teardown ----------------------------------------------------------
    def prepare_for_removal(self) -> None:
        """Disconnect, unload and detach before the profile directory is deleted."""
        self._removing = True
        try:
            self.profile.setNotificationPresenter(lambda *_: None)
            self.profile.downloadRequested.disconnect(self.handle_download)
            self.web_page.loadStarted.disconnect(self._on_load_started)
            self.web_page.loadFinished.disconnect(self._on_load_finished)
            self.web_page.urlChanged.disconnect(self._on_url_changed)
        except (RuntimeError, TypeError):
            pass
        self.setUrl(QUrl("about:blank"))
        self.profile.clearHttpCache()
        self.is_loaded = False
