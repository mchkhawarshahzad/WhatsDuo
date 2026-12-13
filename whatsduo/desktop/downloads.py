"""In-memory download manager backed by QWebEngineDownloadRequest signals."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from PyQt6.QtCore import QObject, pyqtSignal

from .signal_lifetime import weak_slot

log = logging.getLogger(__name__)


@dataclass
class DownloadItem:
    request: object
    filename: str
    directory: str
    received: int = 0
    total: int = 0
    state: str = "requested"

    @property
    def path(self) -> str:
        import os

        return os.path.join(self.directory, self.filename)


class DownloadManager(QObject):
    """Tracks progress; does not invent downloads or fake controls."""

    changed = pyqtSignal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.items: list[DownloadItem] = []

    def add(self, request: object) -> DownloadItem:
        item = DownloadItem(
            request=request,
            filename=str(request.downloadFileName()),  # type: ignore[attr-defined]
            directory=str(request.downloadDirectory()),  # type: ignore[attr-defined]
            received=int(request.receivedBytes()),  # type: ignore[attr-defined]
            total=int(request.totalBytes()),  # type: ignore[attr-defined]
        )
        self.items.append(item)
        for signal_name in (
            "receivedBytesChanged", "totalBytesChanged", "stateChanged",
            "isFinishedChanged", "downloadFileNameChanged", "downloadDirectoryChanged",
        ):
            signal = getattr(request, signal_name, None)
            if signal is not None:
                try:
                    # A QWebEngineDownloadRequest can outlive this manager. Do
                    # not let its progress signals retain the manager's Python
                    # wrapper after Qt has deleted the manager.
                    signal.connect(weak_slot(self, "_update", item))
                except Exception:
                    pass
        self.changed.emit()
        return item

    def _update(self, item: DownloadItem) -> None:
        request = item.request
        try:
            item.received = int(request.receivedBytes())  # type: ignore[attr-defined]
            item.total = int(request.totalBytes())  # type: ignore[attr-defined]
            item.filename = str(request.downloadFileName())  # type: ignore[attr-defined]
            item.directory = str(request.downloadDirectory())  # type: ignore[attr-defined]
            state = request.state()  # type: ignore[attr-defined]
            item.state = getattr(state, "name", str(state))
        except (RuntimeError, AttributeError):
            item.state = "gone"
        self.changed.emit()

    def cancel(self, item: DownloadItem) -> None:
        try:
            item.request.cancel()  # type: ignore[attr-defined]
        except (RuntimeError, AttributeError):
            pass
        self._update(item)

    def toggle_pause(self, item: DownloadItem) -> None:
        try:
            if item.request.isPaused():  # type: ignore[attr-defined]
                item.request.resume()  # type: ignore[attr-defined]
            else:
                item.request.pause()  # type: ignore[attr-defined]
        except (RuntimeError, AttributeError):
            pass
        self._update(item)

    def clear_finished(self) -> None:
        self.items = [
            i for i in self.items
            if i.state not in ("DownloadCompleted", "DownloadCancelled", "DownloadInterrupted", "gone")
        ]
        self.changed.emit()
