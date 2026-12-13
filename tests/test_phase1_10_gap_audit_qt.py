"""Offscreen Qt regressions for the Phase 1–10 gap audit.

These tests delete receivers while a longer-lived signal sender is still
connected, then emit the signal. Before the audit, the remaining lambdas could
keep Python wrappers alive after Qt deleted their C++ objects.
"""

from __future__ import annotations

import gc
import weakref
from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QDialog

from whatsduo.core.config import ConfigStore
from whatsduo.core.models import Account, AppSettings
from whatsduo.core.notification_history import NotificationHistory, build_draft
from whatsduo.core.phase6 import DiagnosticsHistoryStore, NetworkDiagnostics
from whatsduo.desktop import phase6 as phase6_module
from whatsduo.desktop.downloads import DownloadManager
from whatsduo.desktop.notifications import NotificationService
from whatsduo.desktop.signal_lifetime import weak_slot
from whatsduo.desktop.theme import ThemeManager
from whatsduo.ui.dialogs import DownloadCard
from whatsduo.ui.update_dialog import UpdateDialog


class _Owner:
    def __init__(self) -> None:
        self.calls: list[object] = []

    def record(self, value: object) -> None:
        self.calls.append(value)


class _WeakArg:
    pass


class _Emitter(QObject):
    sig = pyqtSignal(object)


class _QObjectOwner(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[object] = []

    def record(self, value: object) -> None:
        self.calls.append(value)


class _FakeDownloadRequest(QObject):
    receivedBytesChanged = pyqtSignal(int)
    totalBytesChanged = pyqtSignal(int)
    stateChanged = pyqtSignal(object)
    isFinishedChanged = pyqtSignal()
    downloadFileNameChanged = pyqtSignal()
    downloadDirectoryChanged = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.received = 1
        self.total = 2

    def receivedBytes(self) -> int:
        return self.received

    def totalBytes(self) -> int:
        return self.total

    def downloadFileName(self) -> str:
        return "example.txt"

    def downloadDirectory(self) -> str:
        return "/tmp"

    def state(self) -> object:
        return SimpleNamespace(name="in_progress")


class _FakeBackend(QObject):
    actionInvoked = pyqtSignal(int, str)
    notificationClosed = pyqtSignal(int)

    def notify(self, draft: object, actions: list[str], replace_id: int = 0) -> int:
        return 42


class _FakeWebNotification(QObject):
    closed = pyqtSignal()


def test_weak_slot_qt_signal_noops_after_owner_deletion(qapp):
    emitter = _Emitter()
    owner = _Owner()
    arg = _WeakArg()
    owner_ref = weakref.ref(owner)
    emitter.sig.connect(weak_slot(owner, "record", arg))

    emitter.sig.emit(None)
    assert owner.calls == [arg]

    del owner
    gc.collect()
    assert owner_ref() is None
    emitter.sig.emit(None)  # no stale owner callback


def test_weak_slot_qt_signal_noops_after_qobject_cpp_deletion(qapp):
    emitter = _Emitter()
    owner = _QObjectOwner()
    arg = _WeakArg()
    emitter.sig.connect(weak_slot(owner, "record", arg))

    emitter.sig.emit(None)
    assert owner.calls == [arg]

    sip.delete(owner)
    assert sip.isdeleted(owner)
    emitter.sig.emit(None)  # weak reference may survive; C++ object must not be touched


def test_theme_manager_global_color_scheme_signal_after_deletion(qapp):
    manager = ThemeManager(AppSettings())
    changes: list[dict[str, str]] = []
    manager.changed.connect(lambda tokens: changes.append(dict(tokens)))
    hints = qapp.styleHints()
    assert hasattr(hints, "colorSchemeChanged")

    hints.colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert changes

    sip.delete(manager)
    assert sip.isdeleted(manager)
    hints.colorSchemeChanged.emit(Qt.ColorScheme.Light)  # bound slot disconnected


def test_download_request_signals_after_manager_deletion(qapp):
    manager = DownloadManager()
    request = _FakeDownloadRequest()
    changes: list[int] = []
    manager.changed.connect(lambda: changes.append(1))
    item = manager.add(request)
    assert item.filename == "example.txt"

    request.receivedBytesChanged.emit(3)
    assert len(changes) >= 2

    sip.delete(manager)
    assert sip.isdeleted(manager)
    request.receivedBytesChanged.emit(4)
    request.totalBytesChanged.emit(5)
    request.stateChanged.emit(None)
    request.isFinishedChanged.emit()
    request.downloadFileNameChanged.emit()
    request.downloadDirectoryChanged.emit()


def test_web_notification_close_after_notification_service_deletion(qapp, tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    history = NotificationHistory(config.notification_history, 50)
    service = NotificationService(store, history)
    service.backend = _FakeBackend(service)
    service.sounds.play = lambda *_args, **_kwargs: None
    web_notification = _FakeWebNotification()

    account = Account("acc-1", "Work")
    draft = build_draft(account, AppSettings(), "Alice", "Hello")
    service._deliver(account, draft, web_notification)
    assert service._web_by_id[42] is web_notification

    sip.delete(service)
    assert sip.isdeleted(service)
    web_notification.closed.emit()


def test_diagnostic_worker_signals_after_service_deletion(qapp, tmp_path):
    service = phase6_module.NetworkDiagnosticsService(
        NetworkDiagnostics(),
        DiagnosticsHistoryStore(tmp_path / "network-diagnostics.json"),
    )
    signals = phase6_module._DiagnosticSignals()
    service._pending.append(signals)
    phase6_module._connect_diagnostic_signals(service, signals)
    results: list[object] = []
    service.resultsReady.connect(lambda value: results.append(value))

    signals.results.emit([])
    assert results == [[]]

    sip.delete(service)
    assert sip.isdeleted(service)
    signals.results.emit([])
    signals.failed.emit("late worker error")


def test_download_card_does_not_shadow_qwidget_size(qapp, tmp_path):
    item = SimpleNamespace(
        filename="example.txt",
        directory=str(tmp_path),
        received=1,
        total=2,
        state="in_progress",
        path=str(tmp_path / "example.txt"),
    )
    card = DownloadCard(item, QIcon())

    assert callable(card.size)
    assert card.size().width() == 220
    assert "B" in card.size_label.text()


def test_update_dialog_does_not_shadow_qdialog_result(qapp):
    dialog = UpdateDialog(AppSettings(), {})

    assert callable(dialog.result)
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert dialog.result_view.toPlainText() == ""
    dialog.close()
