"""Headless tests for the QtWebEngine session adapter.

QtWebEngine cannot run in this sandbox (missing X11/Wayland system libraries),
so these tests inject minimal fake QtWebEngine modules. This verifies our own
session logic — status signals, consent gating, safe downloads and ordered
teardown — without starting a browser.
"""

import enum
import importlib
import sys
import types
from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtCore import QObject, QUrl
from PyQt6.QtWidgets import QWidget

from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.config import ConfigStore
from whatsduo.core.models import Account


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot=None):
        if slot is None:
            self.slots.clear()
        elif slot in self.slots:
            self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeProfile(QObject):
    class PersistentCookiesPolicy:
        ForcePersistentCookies = 1

    def __init__(self, name=None, parent=None):
        super().__init__(parent)
        self.name = name
        self.downloadRequested = Signal()
        self.presenter = None
        self.paths = {}
        self.cache_cleared = 0

    def setPersistentStoragePath(self, path): self.paths["storage"] = path
    def setCachePath(self, path): self.paths["cache"] = path
    def setHttpCacheMaximumSize(self, size): self.paths["cache_size"] = size
    def setHttpUserAgent(self, ua): self.paths["ua"] = ua
    def setPersistentCookiesPolicy(self, policy): self.paths["cookies"] = policy
    def setNotificationPresenter(self, presenter): self.presenter = presenter
    def clearHttpCache(self): self.cache_cleared += 1
    def cookieStore(self): return None


class FakePage(QObject):
    class NavigationType:
        NavigationTypeLinkClicked = 1

    class FindFlag(enum.Flag):
        FindBackward = enum.auto()
        FindCaseSensitively = enum.auto()

    class PermissionPolicy:
        PermissionGrantedByUser = 1
        PermissionDeniedByUser = 2

    def __init__(self, profile=None, parent=None):
        super().__init__(parent)
        self._profile = profile
        self.loadStarted = Signal()
        self.loadFinished = Signal()
        self.urlChanged = Signal()
        self.permissionRequested = Signal()
        self.featurePermissionRequested = Signal()
        self.permissions = []

    def profile(self): return self._profile
    def setFeaturePermission(self, origin, feature, policy): self.permissions.append(policy)
    def acceptNavigationRequest(self, url, nav_type, is_main_frame): return True
    def createWindow(self, win_type): return None
    def javaScriptConsoleMessage(self, *args): return None


class FakeView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._page = None
        self.urls = []
        self.find_calls = []

    def findText(self, text, options=None, resultCallback=None):
        self.find_calls.append((text, options))
        if callable(resultCallback):
            resultCallback(True)

    def setPage(self, page): self._page = page
    def page(self): return self._page
    def load(self, url): self.urls.append(url.toString())
    def setUrl(self, url): self.urls.append(url.toString())
    def url(self): return QUrl(self.urls[-1] if self.urls else "about:blank")


class FakeDownload:
    def __init__(self, name="photo.jpg"):
        self._name = name
        self.accepted = False
        self.cancelled = False
        self.directory = ""
        self.filename = ""

    def downloadFileName(self): return self._name
    def suggestedFileName(self): return self._name
    def setDownloadDirectory(self, value): self.directory = value
    def setDownloadFileName(self, value): self.filename = value
    def accept(self): self.accepted = True
    def cancel(self): self.cancelled = True


class FakePermission:
    class Type:
        name = "MediaAudioCapture"

    def __init__(self):
        self.granted = False
        self.denied = False

    def permissionType(self): return self.Type()
    def grant(self): self.granted = True
    def deny(self): self.denied = True


@pytest.fixture
def session_module(qapp, monkeypatch):
    core = types.ModuleType("PyQt6.QtWebEngineCore")
    core.QWebEngineProfile = FakeProfile
    core.QWebEnginePage = FakePage
    core.QWebEngineDownloadRequest = FakeDownload
    core.QWebEngineNotification = object
    widgets = types.ModuleType("PyQt6.QtWebEngineWidgets")
    widgets.QWebEngineView = FakeView
    monkeypatch.setitem(sys.modules, "PyQt6.QtWebEngineCore", core)
    monkeypatch.setitem(sys.modules, "PyQt6.QtWebEngineWidgets", widgets)
    sys.modules.pop("whatsduo.desktop.session", None)
    module = importlib.import_module("whatsduo.desktop.session")
    yield module
    sys.modules.pop("whatsduo.desktop.session", None)


@pytest.fixture
def session(session_module, tmp_path):
    store = ConfigStore(tmp_path / "data")
    store.load()
    account = Account("acc-test", "Work")
    store.config.accounts = [account]

    class Gate:
        def __init__(self):
            self.calls = []

        def ask(self, acc, feature):
            self.calls.append((acc.id, feature))
            return "deny", True

    gate = Gate()
    view = session_module.ChatSession(account, store, gate)
    return view, gate, store


def test_session_uses_isolated_private_profile(session, tmp_path):
    view, gate, store = session
    assert view.profile.name == "whatsduo-acc-test"
    assert view.profile.paths["storage"] == str(store.session_dir("acc-test"))
    assert view.profile.paths["cache"].endswith("cache")
    assert view.profile.presenter is not None


def test_load_state_signals_are_honest(session):
    view, gate, store = session
    seen = []
    view.statusChanged.connect(lambda aid, status: seen.append((aid, status)))
    assert view.status == "suspended"
    view.ensure_loaded()
    assert view.is_loaded is True
    assert view.urls[-1] == "https://web.whatsapp.com/"
    view._on_load_started()
    view._on_load_finished(True)
    assert view.status == "ready"
    assert seen[-1] == ("acc-test", "ready")
    view.suspend()
    assert view.status == "suspended"
    assert view.is_loaded is False
    assert view.profile.cache_cleared == 1


def test_failed_load_is_reported(session):
    view, gate, store = session
    view.ensure_loaded()
    view._on_load_finished(False)
    assert view.status == "failed"


def test_permission_gate_denies_and_remembers(session):
    view, gate, store = session
    permission = FakePermission()
    view._on_permission_object(permission)
    assert permission.denied is True
    assert permission.granted is False
    assert gate.calls == [("acc-test", "MediaAudioCapture")]
    assert view.account.permission_for("MediaAudioCapture") == "deny"


def test_download_uses_safe_directory_and_sanitised_name(session, tmp_path):
    view, gate, store = session
    store.config.settings.download_dir = str(tmp_path / "downloads")
    started = []
    view.downloadStarted.connect(started.append)
    download = FakeDownload("../../evil/photo.jpg")
    view.handle_download(download)
    assert download.accepted is True
    assert download.filename == "photo.jpg"
    assert download.directory == str(tmp_path / "downloads")
    assert started == [download]


def test_download_dialog_cancel_does_not_accept(monkeypatch, session):
    view, gate, store = session
    store.config.settings.ask_before_download = True
    monkeypatch.setattr(
        "whatsduo.desktop.session.QFileDialog.getSaveFileName",
        lambda *args, **kwargs: ("", ""),
    )
    download = FakeDownload()
    view.handle_download(download)
    assert download.cancelled is True
    assert download.accepted is False


def test_external_link_allowlist(session_module, session):
    view, gate, store = session
    from PyQt6.QtCore import QUrl

    page = view.web_page
    assert page.provider.allows_host("web.whatsapp.com") is True
    assert page.provider.allows_host("evilwhatsapp.com") is False


def test_prepare_for_removal_disconnects_cleanly(session):
    view, gate, store = session
    view.ensure_loaded()
    view.prepare_for_removal()
    assert view._removing is True
    assert view.is_loaded is False
    assert view.profile.downloadRequested.slots == []


# -- SessionManager (lazy lifecycle) ---------------------------------------
@pytest.fixture
def manager(session_module, tmp_path):
    sys.modules.pop("whatsduo.desktop.sessions", None)
    module = importlib.import_module("whatsduo.desktop.sessions")
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    registry = AccountRegistry(store, config)
    notifications = SimpleNamespace(present=lambda account, note: None)
    downloads = SimpleNamespace(add=lambda request: None)
    mgr = module.SessionManager(store, registry, notifications, downloads)
    yield mgr, store, config, registry
    sys.modules.pop("whatsduo.desktop.sessions", None)


def test_manager_creates_sessions_lazily_and_reuses_them(manager):
    mgr, store, config, registry = manager
    account_id = config.accounts[0].id
    assert mgr.sessions == {}
    first = mgr.acquire(account_id)
    assert mgr.acquire(account_id) is first
    assert len(mgr.sessions) == 1
    assert mgr.status_map() == {account_id: "suspended"}


def test_manager_enforces_max_loaded_sessions(manager):
    mgr, store, config, registry = manager
    second = registry.add("Work")
    store.config.settings.max_loaded_sessions = 1
    first_id = config.accounts[0].id
    a, b = mgr.acquire(first_id), mgr.acquire(second.id)
    a.ensure_loaded()
    b.ensure_loaded()
    mgr.mark_active(first_id)
    assert a.is_loaded is True
    assert b.is_loaded is False  # least recently used was suspended


def test_manager_suspend_idle_and_free_memory(manager):
    mgr, store, config, registry = manager
    account_id = config.accounts[0].id
    view = mgr.acquire(account_id)
    view.ensure_loaded()
    view.last_active -= 3600
    mgr.active_id = "another-account"
    assert mgr.suspend_idle() == 1
    assert view.is_loaded is False
    assert mgr.free_inactive_memory() >= 0


def test_manager_release_purges_directory_after_teardown(manager):
    mgr, store, config, registry = manager
    account_id = config.accounts[0].id
    directory = store.session_dir(account_id)
    (directory / "Cookies").write_bytes(b"session")
    mgr.acquire(account_id)
    registry.remove(account_id)
    assert mgr.release(account_id, purge=True) is True
    assert account_id not in mgr.sessions
    mgr._purge(account_id)  # normally scheduled by QTimer
    assert not directory.exists()


def test_manager_clear_all_data(manager):
    mgr, store, config, registry = manager
    account_id = config.accounts[0].id
    view = mgr.acquire(account_id)
    view.ensure_loaded()
    assert mgr.clear_all_data() == 1
    assert view.is_loaded is False
    assert view.status == "suspended"
    assert view.profile.cache_cleared >= 1


def test_manager_secure_clear_all_data_wipes_and_recreates_dirs(manager):
    mgr, store, config, registry = manager
    account_id = config.accounts[0].id
    directory = store.session_dir(account_id)
    (directory / "Cookies").write_bytes(b"session-cookie")
    view = mgr.acquire(account_id)
    view.ensure_loaded()

    report = mgr.secure_clear_all_data()
    assert report["accounts"] == 1
    assert report["files"] == 1
    assert report["overwritten"] == 1
    assert report["errors"] == []
    assert mgr.sessions == {}
    assert view.profile.cache_cleared >= 1
    # store.save() recreates 0700 directories for the next lazy load.
    assert directory.is_dir()
    assert not (directory / "Cookies").exists()


def test_manager_find_text_uses_official_api_and_flags(manager, session_module):
    mgr, store, config, registry = manager
    account_id = config.accounts[0].id
    view = mgr.acquire(account_id)
    results = []
    assert mgr.supports_page_search(account_id) is True
    assert mgr.find_text(account_id, "invoice", callback=results.append) is True
    text, flags = view.find_calls[-1]
    assert text == "invoice"
    assert flags == session_module.QWebEnginePage.FindFlag(0)
    assert results == [True]
    assert mgr.find_text(account_id, "Invoice", forward=False, case_sensitive=True) is True
    _, flags = view.find_calls[-1]
    assert flags & session_module.QWebEnginePage.FindFlag.FindBackward
    assert flags & session_module.QWebEnginePage.FindFlag.FindCaseSensitively
    mgr.clear_find(account_id)
    assert view.find_calls[-1][0] == ""
    assert mgr.find_text("missing-account", "x") is False
