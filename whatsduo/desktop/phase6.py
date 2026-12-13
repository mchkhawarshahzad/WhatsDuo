"""Qt adapters for Phase 6 services.

All long-running checks are driven by QThreadPool/QTimer and report back via
Qt signals. The GUI thread never performs a socket, TLS, filesystem scan or
``/proc`` sample itself. No adapter reads page content, cookies, tokens or
authentication state.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Iterable

from PyQt6.QtCore import QObject, QThreadPool, QRunnable, QTimer, pyqtSignal

from ..core.config import _write_atomic
from ..core.phase6 import (
    DiagnosticsHistoryStore, NetworkDiagnostics, PerformanceCollector,
    PerformanceHistoryStore, RecoveryPolicy, ScheduleDecision, ScheduleStore,
    SessionRecoveryManager, evaluate_schedules, performance_recommendations,
)
from .signal_lifetime import weak_slot

log = logging.getLogger(__name__)


class _DiagnosticSignals(QObject):
    results = pyqtSignal(object)
    failed = pyqtSignal(str)


def _connect_diagnostic_signals(service: "NetworkDiagnosticsService", signals: _DiagnosticSignals) -> None:
    """Connect worker results without retaining a deleted service.

    A queued worker signal can arrive after the service's C++ QObject has been
    destroyed. Weak context callbacks become no-ops in that case instead of
    keeping the wrapper alive and calling deleted Qt state.
    """
    signals.results.connect(weak_slot(
        service, "_on_results", signals, forward_signal_args=True,
    ))
    signals.failed.connect(weak_slot(
        service, "_on_error", signals, forward_signal_args=True,
    ))


class _DiagnosticTask(QRunnable):
    def __init__(
        self,
        signals: _DiagnosticSignals,
        diagnostics: NetworkDiagnostics,
        accounts: list[Any],
        proxy: Any,
        page_states: dict[str, Any],
        recovery_snapshot: dict[str, Any],
        *,
        force: bool,
    ) -> None:
        super().__init__()
        self.signals = signals
        self.diagnostics = diagnostics
        self.accounts = accounts
        self.proxy = proxy
        self.page_states = page_states
        self.recovery_snapshot = recovery_snapshot
        self.force = force

    def run(self) -> None:
        try:
            if self.force:
                self.diagnostics._cache.clear()
            results = self.diagnostics.run(
                self.accounts, proxy=self.proxy,
                page_states=self.page_states,
                recovery_snapshot=self.recovery_snapshot,
            )
            self.signals.results.emit(results)
        except Exception as exc:
            self.signals.failed.emit(" ".join(str(exc).split())[:200])


class NetworkDiagnosticsService(QObject):
    """User-initiated async network checks; never runs automatically."""

    started = pyqtSignal()
    resultsReady = pyqtSignal(object)
    error = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        diagnostics: NetworkDiagnostics,
        history: DiagnosticsHistoryStore,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.diagnostics = diagnostics
        self.history = history
        self.running = False
        self.last_results: list[Any] = []
        self._pending: list[_DiagnosticSignals] = []

    def run(
        self,
        accounts: Iterable[Any],
        *,
        proxy: Any = None,
        page_states: dict[str, Any] | None = None,
        recovery_snapshot: dict[str, Any] | None = None,
        force: bool = False,
    ) -> bool:
        if self.running:
            return False
        self.running = True
        signals = _DiagnosticSignals()
        self._pending.append(signals)
        _connect_diagnostic_signals(self, signals)
        task = _DiagnosticTask(
            signals, self.diagnostics, list(accounts), proxy,
            dict(page_states or {}), dict(recovery_snapshot or {}), force=force,
        )
        self.started.emit()
        QThreadPool.globalInstance().start(task)
        return True

    def retry(self, *args: Any, **kwargs: Any) -> bool:
        kwargs["force"] = True
        return self.run(*args, **kwargs)

    def _on_results(self, results: list[Any], source: _DiagnosticSignals | None = None) -> None:
        self.running = False
        if source is not None and source in self._pending:
            self._pending.remove(source)
        self.last_results = list(results)
        try:
            self.history.append(results)
        except Exception as exc:
            log.warning("Could not persist diagnostic history: %s", exc)
        self.resultsReady.emit(results)
        self.finished.emit()

    def _on_error(self, message: str, source: _DiagnosticSignals | None = None) -> None:
        self.running = False
        if source is not None and source in self._pending:
            self._pending.remove(source)
        self.error.emit(message)
        self.finished.emit()

    def shutdown(self) -> None:
        """No polling to stop; in-flight QThreadPool work exits with the app."""
        self._pending.clear()

    @staticmethod
    def export(path: str | Path, results: Iterable[Any]) -> Path:
        target = Path(path)
        payload = {
            "schema_version": 1,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "scope": "observable DNS/TLS/HTTPS/proxy and QtWebEngine page state only",
            "results": [item.to_dict() if hasattr(item, "to_dict") else dict(item) for item in results],
        }
        _write_atomic(target, json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True))
        return target


class SessionRecoveryService(QObject):
    """Records observable recovery events and offers non-destructive reloads."""

    eventRecorded = pyqtSignal(object)
    failure = pyqtSignal(str, str)
    historyChanged = pyqtSignal()

    def __init__(
        self,
        manager: SessionRecoveryManager,
        sessions: Any,
        settings: Any,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.manager = manager
        self.sessions = sessions
        self.settings = settings
        self.manager.set_policy(RecoveryPolicy.from_settings(settings))
        signal = getattr(sessions, "recoveryEvent", None)
        if signal is not None and hasattr(signal, "connect"):
            signal.connect(self.on_recovery_event)

    def apply_settings(self, settings: Any) -> None:
        self.settings = settings
        self.manager.set_policy(RecoveryPolicy.from_settings(settings))

    def on_recovery_event(self, account_id: str, kind: str, detail: str, automatic: bool) -> None:
        event = self.manager.record(
            str(account_id), str(kind), detail=str(detail), automatic=bool(automatic)
        )
        self.eventRecorded.emit(event)
        self.historyChanged.emit()
        if kind == "limit_reached":
            self.failure.emit(str(account_id), str(detail or "automatic recovery limit reached"))

    def recover(self, account_id: str) -> bool:
        self.manager.record(account_id, "manual_recovery_request", outcome="requested", automatic=False)
        try:
            self.sessions.reload(account_id)
        except Exception as exc:
            self.manager.record(account_id, "manual_recovery", outcome="failed", detail=str(exc)[:200])
            self.historyChanged.emit()
            return False
        self.historyChanged.emit()
        return True

    def recover_all(self, account_ids: Iterable[str]) -> int:
        return sum(1 for account_id in account_ids if self.recover(account_id))

    def clear(self, account_id: str | None = None) -> None:
        self.manager.clear(account_id)
        self.historyChanged.emit()

    def shutdown(self) -> None:
        signal = getattr(self.sessions, "recoveryEvent", None)
        if signal is not None and hasattr(signal, "disconnect"):
            try:
                signal.disconnect(self.on_recovery_event)
            except (TypeError, RuntimeError):
                pass


class PerformanceService(QObject):
    """Low-frequency sampling, skipped while the app is idle."""

    sampleReady = pyqtSignal(object)

    def __init__(
        self,
        collector: PerformanceCollector,
        history: PerformanceHistoryStore,
        settings: Any,
        state_provider: Callable[[], dict[str, Any]],
        idle_provider: Callable[[], bool] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.collector = collector
        self.history = history
        self.settings = settings
        self.state_provider = state_provider
        self.idle_provider = idle_provider
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sample_once)
        self.apply_settings(settings)

    def apply_settings(self, settings: Any) -> None:
        self.settings = settings
        interval = max(10, min(3600, int(getattr(settings, "performance_sample_interval_seconds", 60) or 60)))
        self.timer.setInterval(interval * 1000)
        if bool(getattr(settings, "performance_enabled", True)):
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        if not self.timer.isActive():
            self.timer.start()

    def stop(self) -> None:
        self.timer.stop()

    def sample_once(self, *, force: bool = False) -> dict[str, Any] | None:
        if not force and not bool(getattr(self.settings, "performance_enabled", True)):
            return None
        if (
            not force
            and bool(getattr(self.settings, "performance_skip_when_idle", True))
            and self.idle_provider is not None
            and self.idle_provider()
        ):
            return None
        try:
            state = self.state_provider() or {}
        except Exception as exc:
            log.debug("Performance state unavailable: %s", exc)
            state = {}
        sample = self.collector.collect(state)
        payload = self.history.add(sample)
        self.sampleReady.emit(payload)
        return payload

    def recommendations(self, sample: dict[str, Any] | Any) -> list[str]:
        from ..core.phase6 import PerformanceSample

        if isinstance(sample, dict):
            restored = PerformanceSample(
                ts=float(sample.get("ts", 0)),
                app_rss_kb=int(sample.get("app_rss_kb", 0)),
                cpu_percent=float(sample.get("cpu_percent", 0)),
                renderer_count=int(sample.get("renderer_count", 0)),
                per_account=dict(sample.get("per_account", {})),
                cache_bytes=int(sample.get("cache_bytes", 0)),
                downloads_active=int(sample.get("downloads_active", 0)),
                downloads_completed=int(sample.get("downloads_completed", 0)),
                recovery_events=int(sample.get("recovery_events", 0)),
                renderer_crashes=int(sample.get("renderer_crashes", 0)),
                startup_ms=int(sample.get("startup_ms", 0)),
                account_load_ms=int(sample.get("account_load_ms", 0)),
                suspended_accounts=int(sample.get("suspended_accounts", 0)),
            )
        else:
            restored = sample
        return performance_recommendations(restored, self.settings)

    @staticmethod
    def export(path: str | Path, history: PerformanceHistoryStore) -> Path:
        target = Path(path)
        payload = {
            "schema_version": 1,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "scope": "local /proc, cache size, download and recovery counters",
            "samples": history.samples(2000),
        }
        _write_atomic(target, json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True))
        return target

    def shutdown(self) -> None:
        self.stop()


PerformanceMonitor = PerformanceService


class WorkspaceScheduler(QObject):
    """Timezone-aware local schedule evaluation on a low-frequency timer."""

    activated = pyqtSignal(object)
    historyChanged = pyqtSignal()

    def __init__(
        self,
        store: ScheduleStore,
        settings: Any,
        current_workspace_provider: Callable[[], str] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.settings = settings
        self.current_workspace_provider = current_workspace_provider
        self._last_rule_id = ""
        self._restore_workspace_id = ""
        self._previous_decision: ScheduleDecision | None = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.apply_settings(settings)

    def apply_settings(self, settings: Any) -> None:
        self.settings = settings
        interval = max(15, min(3600, int(getattr(settings, "workspace_scheduler_interval_seconds", 60) or 60)))
        self.timer.setInterval(interval * 1000)
        if bool(getattr(settings, "workspace_scheduler_enabled", True)):
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        if not self.timer.isActive():
            self.timer.start()

    def stop(self) -> None:
        self.timer.stop()

    def set_manual_override(self, value: bool) -> None:
        self.store.set_manual_override(bool(value))

    def manual_override(self) -> bool:
        return self.store.manual_override()

    def tick(self, now: dt.datetime | None = None) -> ScheduleDecision | None:
        if not bool(getattr(self.settings, "workspace_scheduler_enabled", True)):
            return None
        moment = now or dt.datetime.now(dt.timezone.utc)
        decision = evaluate_schedules(
            self.store.list(), moment, manual_override=self.store.manual_override()
        )
        if decision is None:
            if self._previous_decision and self._previous_decision.rule.restore_previous and self._restore_workspace_id:
                restore = replace(
                    self._previous_decision,
                    action="restore_previous",
                    workspace_id=self._restore_workspace_id,
                    at=moment.astimezone(dt.timezone.utc).isoformat(),
                )
                self._previous_decision = None
                self._last_rule_id = ""
                self._restore_workspace_id = ""
                self.store.add_history({
                    "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "rule_id": restore.rule.id,
                    "action": restore.action,
                    "workspace_id": restore.workspace_id,
                    "outcome": "restore requested",
                })
                self.activated.emit(restore)
                self.historyChanged.emit()
                return restore
            self._last_rule_id = ""
            return None
        if decision.rule.id == self._last_rule_id:
            return None
        if self.current_workspace_provider is not None:
            try:
                self._restore_workspace_id = str(self.current_workspace_provider())
            except Exception:
                self._restore_workspace_id = ""
        self._last_rule_id = decision.rule.id
        self._previous_decision = decision
        self.store.add_history({
            "ts": moment.astimezone(dt.timezone.utc).isoformat(),
            "rule_id": decision.rule.id,
            "rule": decision.rule.name,
            "action": decision.action,
            "workspace_id": decision.workspace_id,
            "conflict_count": decision.conflict_count,
            "outcome": "applied",
        })
        self.activated.emit(decision)
        self.historyChanged.emit()
        return decision

    def history(self, limit: int = 30) -> list[dict[str, Any]]:
        return self.store.history(limit)

    def shutdown(self) -> None:
        self.stop()
