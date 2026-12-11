"""Independent window for per-account QtWebEngine worker processes.

This is a real opt-in workspace, not a fake per-account proxy control inside
the default in-process SessionManager. Each worker gets its own OS process,
own ``QTWEBENGINE_CHROMIUM_FLAGS`` (including a proxy flag), its own profile
directory and its own window. The default app remains unchanged unless the
user enables and opens this workspace.

Line-delimited JSON is used for worker handshake/status/command messages over
pipes. Only non-secret metadata is exchanged; access tokens, cookies and chat
content never cross this IPC boundary.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QProcess, QProcessEnvironment, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from ..core.capabilities import get_provider
from ..core.config import ConfigStore
from ..core.models import AppSettings
from ..core.process_isolation import (
    WorkerPlan,
    build_worker_plan,
    encode_worker_command,
    handshake_matches,
    parse_worker_message,
)

log = logging.getLogger(__name__)


class WorkerProcess(QProcess):
    """One account's worker process, negotiated through line-delimited JSON."""

    ready = pyqtSignal(str, dict)
    statusChanged = pyqtSignal(str, str)
    failed = pyqtSignal(str, str)

    def __init__(self, plan: WorkerPlan, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.plan = plan
        self.negotiated = False
        self._buffer = b""
        self.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        environment = QProcessEnvironment.systemEnvironment()
        for key, value in plan.environment().items():
            environment.insert(key, value)
        self.setProcessEnvironment(environment)
        self.setProgram(plan.argv()[0])
        self.setArguments(plan.argv()[1:])
        self.readyRead.connect(self._read_output)
        self.finished.connect(self._on_finished)

    def launch(self) -> None:
        if self.state() != QProcess.ProcessState.NotRunning:
            return
        self._buffer = b""
        self.negotiated = False
        self.start()
        if not self.waitForStarted(3000):
            self.failed.emit(self.plan.account_id, "Worker process did not start")
        else:
            self.statusChanged.emit(self.plan.account_id, "starting")

    def _read_output(self) -> None:
        self._buffer += bytes(self.readAll())
        if len(self._buffer) > 65536:
            self._buffer = b""
            self.failed.emit(self.plan.account_id, "Worker output exceeded the IPC limit")
            return
        while b"\n" in self._buffer:
            raw, self._buffer = self._buffer.split(b"\n", 1)
            try:
                message = parse_worker_message(raw)
            except ValueError as exc:
                self.failed.emit(self.plan.account_id, str(exc))
                return
            if message.get("type") == "handshake":
                if not handshake_matches(message, self.plan):
                    self.failed.emit(self.plan.account_id, "Worker capability negotiation failed")
                    self.send("quit")
                    return
                self.negotiated = True
                self.statusChanged.emit(self.plan.account_id, "ready")
                self.ready.emit(self.plan.account_id, message)
            elif message.get("type") == "status" and message.get("account_id") == self.plan.account_id:
                status = message.get("status")
                if isinstance(status, str):
                    self.statusChanged.emit(self.plan.account_id, status[:64])
            elif message.get("type") == "log":
                # Worker stdout is metadata only. Bound what is copied to logs.
                text = str(message.get("message", ""))[:200]
                log.info("worker %s: %s", self.plan.account_id, text)

    def send(self, command: str) -> bool:
        if self.state() == QProcess.ProcessState.NotRunning:
            return False
        try:
            line = encode_worker_command(command, self.plan.account_id)
        except ValueError:
            return False
        self.write(line.encode("utf-8"))
        return True

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        status = "crashed" if exit_status != QProcess.ExitStatus.NormalExit else "exited"
        self.statusChanged.emit(self.plan.account_id, f"{status} ({exit_code})")

    def stop(self) -> None:
        self.send("quit")
        if self.state() != QProcess.ProcessState.NotRunning:
            self.waitForFinished(3000)
            if self.state() != QProcess.ProcessState.NotRunning:
                self.terminate()
                self.waitForFinished(1000)
                if self.state() != QProcess.ProcessState.NotRunning:
                    self.kill()
                    self.waitForFinished(1000)


class IsolatedWorkspaceWindow(QMainWindow):
    """A separate controller window listing accounts and their worker states."""

    def __init__(
        self,
        config: Any,
        store: ConfigStore,
        settings: AppSettings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.store = store
        self.settings = settings
        self.workers: dict[str, WorkerProcess] = {}
        self.handshakes: dict[str, dict[str, Any]] = {}
        self.setWindowTitle("WhatsDuo — isolated account processes")
        self.resize(560, 360)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        intro = QLabel(
            "Each account below runs in its own process with its own Chromium "
            "flags and a separate profile under <data>/isolated. A per-account "
            "proxy is applied only to that worker; the global proxy is ignored "
            "here. Worker views open as separate windows (no embedding). They "
            "need their own QR pairing and do not share the default in-process "
            "sessions. This workspace does not read message content or cookies."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.list_layout = QVBoxLayout()
        layout.addLayout(self.list_layout)
        row = QHBoxLayout()
        launch = QPushButton("Launch all accounts")
        launch.clicked.connect(self.launch_all)
        stop = QPushButton("Stop all")
        stop.clicked.connect(self.close)
        row.addWidget(launch)
        row.addWidget(stop)
        row.addStretch()
        layout.addLayout(row)
        self.status_label = QLabel("Idle")
        layout.addWidget(self.status_label)
        self._build_rows()
        if not self.settings.process_isolation_enabled:
            self.list_layout.addWidget(QLabel(
                "Per-account process isolation is off. Enable it in Preferences "
                "→ Network, set a proxy in Account settings, then reopen this "
                "workspace."
            ))
            self.status_label.setText("Process isolation is disabled")

    def plans(self) -> list[WorkerPlan]:
        if not self.settings.process_isolation_enabled:
            return []
        result: list[WorkerPlan] = []
        for account in self.config.accounts:
            provider = get_provider(account.provider)
            if not provider.capabilities.web_wrapper:
                continue
            result.append(build_worker_plan(account, self.settings, self.store.root))
        return result

    def _build_rows(self) -> None:
        self.rows: dict[str, QLabel] = {}
        for plan in self.plans():
            widget = QWidget()
            row = QHBoxLayout(widget)
            name = QLabel(plan.account_name)
            proxy = plan.proxy_flag or "no proxy (direct)"
            label = QLabel(f"{plan.provider_id} · {proxy}")
            status = QLabel("not running")
            button = QPushButton("Launch")
            button.clicked.connect(lambda _checked=False, aid=plan.account_id: self.launch(aid))
            row.addWidget(name, 1)
            row.addWidget(label, 2)
            row.addWidget(status, 1)
            row.addWidget(button)
            self.list_layout.addWidget(widget)
            self.rows[plan.account_id] = status

    def clear_all_data(self) -> int:
        """Ask every running worker to clear its own caches/cookies in-process."""
        count = 0
        for worker in self.workers.values():
            if worker.negotiated and worker.send("clear_data"):
                count += 1
        return count

    def launch_all(self) -> None:
        if not self.settings.process_isolation_enabled:
            self.status_label.setText("Enable process isolation in Preferences first")
            return
        for plan in self.plans():
            self.launch(plan.account_id)

    def launch(self, account_id: str) -> None:
        if not self.settings.process_isolation_enabled:
            self.status_label.setText("Enable process isolation in Preferences first")
            return
        worker = self.workers.get(account_id)
        if worker and worker.state() != QProcess.ProcessState.NotRunning:
            self.status_label.setText(f"Already running: {account_id}")
            return
        try:
            plan = next(p for p in self.plans() if p.account_id == account_id)
        except StopIteration:
            self.status_label.setText("Unknown or non-web account")
            return
        if not Path(sys.executable).is_file():
            QMessageBox.warning(self, "Isolated workspace", "Python executable is unavailable.")
            return
        worker = WorkerProcess(plan, self)
        worker.ready.connect(self._on_ready)
        worker.statusChanged.connect(self._on_status)
        worker.failed.connect(self._on_failure)
        self.workers[account_id] = worker
        worker.launch()

    def _on_ready(self, account_id: str, message: dict[str, Any]) -> None:
        self.handshakes[account_id] = message
        self.status_label.setText(f"Negotiated capabilities for {account_id}")

    def _on_status(self, account_id: str, status: str) -> None:
        label = self.rows.get(account_id)
        if label:
            label.setText(status)

    def _on_failure(self, account_id: str, message: str) -> None:
        self._on_status(account_id, f"failed: {message}")
        self.status_label.setText(message)

    def closeEvent(self, event: Any) -> None:
        for worker in self.workers.values():
            worker.stop()
        super().closeEvent(event)
