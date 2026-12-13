"""One isolated WhatsApp Web session (QtWebEngine adapter).

Improvements over v1.6.2: exact host allowlist, consent-based feature
permissions, safe download filenames, load-state signalling, ordered teardown,
per-profile cache budget, non-destructive suspension, bounded load/crash
recovery, and no dead JS-console notification hook.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import time
from pathlib import Path

from PyQt6.QtCore import QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEngineNotification, QWebEnginePage, QWebEngineProfile
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QFileDialog

from ..core.capabilities import ProviderSpec, get_provider
from ..core.chromium import is_normal_render_termination
from ..core.config import ConfigStore
from ..core.downloads import expand_dir, sanitize_filename, unique_path
from ..core.models import Account
from ..core.permissions import feature_name
from ..core.session_recovery import RecoveryPolicy
from ..providers.whatsapp_web import chrome_user_agent

log = logging.getLogger(__name__)

LOAD_RETRY_DELAYS_S = (5, 10, 20, 40, 60)
CRASH_RETRY_DELAYS_S = (1, 3, 9, 27, 81)
RECOVERY_STABLE_S = 300.0


def _utc_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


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
    # account_id, kind, detail, automatic. Detail contains observable
    # QtWebEngine state only — never page content, cookies or tokens.
    recoveryEvent = pyqtSignal(str, str, str, bool)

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
        self._page_loaded = False
        self.status = "suspended"
        self.last_active = time.time()
        self._removing = False
        self._last_permission: tuple[str, float] = ("", 0.0)
        self._recovery_timer = QTimer(self)
        self._recovery_timer.setSingleShot(True)
        self._recovery_timer.timeout.connect(self._retry_load)
        self._loading_timer = QTimer(self)
        self._loading_timer.setSingleShot(True)
        self._loading_timer.timeout.connect(self._on_loading_timeout)
        self._recovery_attempts = 0
        self._last_ready_at = 0.0
        self._last_successful_load = ""
        self._failed_navigation_history: list[dict[str, object]] = []
        self._renderer_crashes: list[dict[str, object]] = []
        self._suppress_blank_recovery = False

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
        self._connect_recovery_signals()

    # -- recovery signal wiring -------------------------------------------
    def _connect_recovery_signals(self) -> None:
        terminated = getattr(self.web_page, "renderProcessTerminated", None)
        if terminated is None:
            return
        try:
            terminated.connect(self._on_render_terminated)
        except (AttributeError, RuntimeError, TypeError):
            pass

    def _emit_recovery_event(self, kind: str, detail: str = "", automatic: bool = False) -> None:
        if not self._removing:
            self.recoveryEvent.emit(self.account.id, kind, detail[:256], bool(automatic))

    def _policy(self) -> RecoveryPolicy:
        return RecoveryPolicy.from_settings(self.store.config.settings)

    def suppress_recovery_once(self) -> None:
        """Called before an explicit user-initiated navigation to about:blank."""
        self._suppress_blank_recovery = True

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

    # -- load state and recovery ------------------------------------------
    def _set_status(self, status: str) -> None:
        if status != self.status:
            self.status = status
            self.statusChanged.emit(self.account.id, status)

    def _page_is_visible(self) -> bool:
        page_visible = getattr(self.web_page, "isVisible", None)
        try:
            return bool(page_visible() if callable(page_visible) else self.isVisible())
        except (RuntimeError, TypeError):
            return bool(self.isVisible())

    def _set_lifecycle_state(self, *, frozen: bool) -> None:
        """Freeze a hidden page without discarding its browsing context."""
        setter = getattr(self.web_page, "setLifecycleState", None)
        if not callable(setter) or (frozen and self._page_is_visible()):
            # QtWebEngine requires a visible page to stay Active.
            return
        lifecycle = getattr(QWebEnginePage, "LifecycleState", None)
        if lifecycle is None:
            lifecycle = getattr(self.web_page, "LifecycleState", None)
        state = getattr(lifecycle, "Frozen" if frozen else "Active", None)
        if state is None:
            return
        try:
            setter(state)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            # Older QtWebEngine builds or a visible page can reject the state.
            pass

    def _schedule_recovery(self, delays: tuple[int, ...] = LOAD_RETRY_DELAYS_S) -> None:
        if self._removing or not self.is_loaded or self._recovery_timer.isActive():
            return
        policy = self._policy()
        if not policy.enabled or self._recovery_attempts >= policy.max_retries:
            self._emit_recovery_event(
                "limit_reached",
                f"automatic recovery stopped at {self._recovery_attempts}/{policy.max_retries} attempts",
                automatic=True,
            )
            return
        if delays == LOAD_RETRY_DELAYS_S:
            delay_s = min(300, policy.interval_seconds * (2 ** min(self._recovery_attempts, 5)))
        else:
            delay_s = min(300, delays[min(self._recovery_attempts, len(delays) - 1)] * max(1, policy.interval_seconds // 5))
        self._recovery_attempts += 1
        log.warning(
            "Scheduling bounded page recovery for %s in %ss", self.account.id, delay_s
        )
        self._emit_recovery_event(
            "recovery_scheduled",
            f"attempt {self._recovery_attempts}/{policy.max_retries} in {delay_s}s",
            automatic=True,
        )
        self._recovery_timer.start(int(delay_s * 1000))

    def _retry_load(self) -> None:
        self._recovery_timer.stop()
        if self._removing or not self.is_loaded:
            return
        self._emit_recovery_event("recovery_attempt", "reload without clearing session data", automatic=True)
        self._set_lifecycle_state(frozen=False)
        self.load(QUrl(self.provider.url))

    def _on_loading_timeout(self) -> None:
        if self._removing or self.status != "loading" or not self.is_loaded:
            return
        self._emit_recovery_event("prolonged_loading", "load has not finished", automatic=False)
        self._schedule_recovery()

    def _on_render_terminated(self, status, exit_code) -> None:
        if self._removing or is_normal_render_termination(QWebEnginePage, status):
            return
        kind = getattr(status, "name", str(status))
        log.warning("Renderer for %s terminated; scheduling recovery", self.account.id)
        self._renderer_crashes.append({"ts": _utc_iso(), "kind": str(kind), "exit_code": int(exit_code or 0)})
        del self._renderer_crashes[:-20]
        self._emit_recovery_event("renderer_crash", f"termination status {kind}", automatic=False)
        self._set_status("failed")
        if self.is_loaded:
            self._schedule_recovery(CRASH_RETRY_DELAYS_S)

    def _on_load_started(self) -> None:
        self._recovery_timer.stop()
        if not self._removing:
            self._loading_timer.start(int(self._policy().prolonged_loading_seconds * 1000))
            self._set_status("loading")

    def _on_load_finished(self, ok: bool) -> None:
        if self._removing:
            return
        self._loading_timer.stop()
        now = time.monotonic()
        if (
            self._recovery_attempts
            and self._last_ready_at
            and now - self._last_ready_at >= RECOVERY_STABLE_S
        ):
            # A new failure after a long stable period is a fresh incident.
            self._recovery_attempts = 0
        recovering = bool(self._recovery_attempts) or self.status in ("failed", "loading", "blank")
        if ok:
            self._last_ready_at = now
            self._last_successful_load = _utc_iso()
            self._recovery_timer.stop()
            self._set_status("ready" if self.is_loaded else "suspended")
            if recovering:
                self._emit_recovery_event("ready", "QtWebEngine loadFinished(True)", automatic=False)
        else:
            detail = "QtWebEngine loadFinished(False)"
            self._failed_navigation_history.append({"ts": _utc_iso(), "detail": detail})
            del self._failed_navigation_history[:-20]
            self._emit_recovery_event("load_failed", detail, automatic=False)
            self._set_status("failed")
            if self.is_loaded:
                self._schedule_recovery()

    def _on_url_changed(self, url: QUrl) -> None:
        if self._removing:
            return
        if url.isEmpty() or url.toString() == "about:blank":
            suppressed = self._suppress_blank_recovery
            self._suppress_blank_recovery = False
            if not self.is_loaded or suppressed:
                self._set_status("suspended")
                return
            self._set_status("blank")
            self._emit_recovery_event("blank_page", "main frame is about:blank", automatic=False)
            self._schedule_recovery()
        elif not self.provider.allows_host(url.host()):
            self._set_status("external")

    def recovery_state(self) -> dict[str, object]:
        """Observable WebEngine/recovery state for diagnostics and monitoring."""
        return {
            "account_id": self.account.id,
            "status": self.status,
            "is_loaded": self.is_loaded,
            "last_successful_load": self._last_successful_load,
            "failed_navigation_history": list(self._failed_navigation_history),
            "renderer_crashes": list(self._renderer_crashes),
            "recovery_attempts": self._recovery_attempts,
        }

    def ensure_loaded(self) -> None:
        self.last_active = time.time()
        already_loaded = self._page_loaded
        self._set_lifecycle_state(frozen=False)
        if not already_loaded:
            self.load(QUrl(self.provider.url))
            self._page_loaded = True
        self.is_loaded = True
        if self.status == "failed":
            self._schedule_recovery()
        elif already_loaded and self.status == "suspended":
            self._set_status("ready")

    def suspend(self) -> None:
        """Freeze an inactive hidden page without navigating away or clearing caches."""
        if self._page_is_visible():
            # A visible page (including a detached window) must stay Active.
            return
        if self.is_loaded:
            self._set_lifecycle_state(frozen=True)
        self.is_loaded = False
        self._recovery_timer.stop()
        self._loading_timer.stop()
        self._set_status("suspended")

    def freeze_for_hidden_window(self) -> None:
        """Pause the page while its window is hidden (close/minimise to tray).

        Unlike :meth:`suspend` this changes nothing else: ``is_loaded``,
        ``status``, every recovery timer and the browsing context stay exactly
        as they are, and the profile, cookies and session storage are never
        touched. It only asks QtWebEngine to stop rendering and running
        JavaScript so a hidden page costs nothing — and so
        :meth:`thaw_for_shown_window` can bring the very same page back the
        moment the window returns, instead of leaving a frozen frame on
        screen.
        """
        if not self.is_loaded and not self._page_loaded:
            return  # nothing to pause; never load a page just to freeze it
        self._set_lifecycle_state(frozen=True)

    def thaw_for_shown_window(self) -> None:
        """Resume a page paused by :meth:`freeze_for_hidden_window`."""
        self._set_lifecycle_state(frozen=False)

    def reload_page(self) -> None:
        self._recovery_timer.stop()
        self._loading_timer.stop()
        self._recovery_attempts = 0
        self._last_ready_at = 0.0
        self._suppress_blank_recovery = False
        self.last_active = time.time()
        self.is_loaded = True
        self._page_loaded = True
        self._emit_recovery_event("manual_recovery", "user-requested reload", automatic=False)
        self._set_lifecycle_state(frozen=False)
        self.load(QUrl(self.provider.url))

    def invalidate_loaded_page(self) -> None:
        """Forget the current page after an explicit unload/clear/removal."""
        self._page_loaded = False
        self.is_loaded = False
        self._recovery_timer.stop()
        self._loading_timer.stop()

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
            terminated = getattr(self.web_page, "renderProcessTerminated", None)
            if terminated is not None:
                terminated.disconnect(self._on_render_terminated)
        except (RuntimeError, TypeError):
            pass
        self.suppress_recovery_once()
        self.setUrl(QUrl("about:blank"))
        self.profile.clearHttpCache()
        self.invalidate_loaded_page()
