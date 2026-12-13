"""Offscreen regressions for service-signal lifetimes and dense dialog layouts.

The Command Center is short-lived, but its services live for the whole app
session. A service signal connected to a ``lambda`` that captures a panel keeps
the Python wrapper alive after Qt has deleted the panel's C++ children; the next
sample then calls ``QLabel.setText()`` on a deleted object and aborts. These
tests delete panels explicitly and emit their long-lived signals afterwards.
"""

from __future__ import annotations

from pathlib import Path

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QTabWidget

from whatsduo.core.config import ConfigStore
from whatsduo.core.phase6 import default_phase6_services
from whatsduo.ui import main_window as main_window_module
from whatsduo.ui import phase6_panels as phase6_panels_module
from whatsduo.ui.dialogs import PreferencesDialog
from whatsduo.ui.phase6_dialogs import CommandCenterDialog
from whatsduo.ui.phase6_panels import (
    AutomationPanel, NetworkPanel, PerformancePanel, RecoveryPanel,
)
from whatsduo.ui.phase6_widgets import PanelScrollArea


class _LiveServiceSignals(QObject):
    """Signals with the same argument shapes as the real desktop services."""

    sampleReady = pyqtSignal(object)
    historyChanged = pyqtSignal()
    eventRecorded = pyqtSignal(object)
    failure = pyqtSignal(str, str)
    started = pyqtSignal()
    resultsReady = pyqtSignal(object)
    error = pyqtSignal(str)


@pytest.fixture
def local_services(tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    return store, config, default_phase6_services(store, config)


@pytest.fixture
def live_signals():
    return _LiveServiceSignals()


def test_performance_sample_after_panel_deletion_is_disconnected(qapp, local_services, live_signals):
    _store, _config, services = local_services
    services.performance_service = live_signals
    panel = PerformancePanel(services)
    label = panel.metric_labels["Memory"]

    live_signals.sampleReady.emit({"app_rss_kb": 4096})
    assert not sip.isdeleted(label)

    sip.delete(panel)
    assert sip.isdeleted(panel)
    assert sip.isdeleted(label)

    # This used to raise RuntimeError: wrapped C/C++ object of type QLabel has
    # been deleted. A bound QObject slot is disconnected with its receiver.
    live_signals.sampleReady.emit({"app_rss_kb": 8192})


def test_recovery_signals_after_panel_deletion_are_disconnected(qapp, local_services, live_signals):
    _store, _config, services = local_services
    services.recovery_service = live_signals
    panel = RecoveryPanel(services, accounts_getter=list)
    status = panel.status

    live_signals.failure.emit("acc-1", "automatic recovery limit reached")
    assert "automatic recovery limit reached" in status.text()
    live_signals.historyChanged.emit()
    live_signals.eventRecorded.emit({"kind": "manual_recovery_request"})

    sip.delete(panel)
    assert sip.isdeleted(status)
    live_signals.historyChanged.emit()
    live_signals.eventRecorded.emit({"kind": "manual_recovery_request"})
    live_signals.failure.emit("acc-1", "automatic recovery limit reached")


def test_network_service_slots_remain_bound_to_the_panel(qapp, local_services, live_signals):
    _store, _config, services = local_services
    services.diagnostics_service = live_signals
    panel = NetworkPanel(services, accounts_getter=list, state_getter=dict)
    details = panel.details

    live_signals.started.emit()
    assert "Running checks" in panel.status.text()
    live_signals.resultsReady.emit([])
    live_signals.error.emit("unavailable")

    sip.delete(panel)
    assert sip.isdeleted(details)
    live_signals.started.emit()
    live_signals.resultsReady.emit([])
    live_signals.error.emit("unavailable")


def test_closing_command_center_disconnects_live_service_signals(qapp, local_services, live_signals):
    _store, config, services = local_services
    services.performance_service = live_signals
    services.recovery_service = live_signals
    services.diagnostics_service = live_signals
    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": dict,
        "settings": config.settings,
    })
    performance = dialog.panel("Performance")
    assert isinstance(performance, PerformancePanel)
    label = performance.metric_labels["Memory"]
    dialog.show()
    qapp.processEvents()

    live_signals.sampleReady.emit({"app_rss_kb": 4096})
    live_signals.historyChanged.emit()
    live_signals.eventRecorded.emit({"kind": "manual_recovery_request"})
    live_signals.failure.emit("acc-1", "automatic recovery limit reached")
    live_signals.started.emit()
    live_signals.resultsReady.emit([])
    live_signals.error.emit("unavailable")

    # Mimic the Qt C++ deletion that occurred when the dialog was closed.
    sip.delete(dialog)
    assert sip.isdeleted(performance)
    assert sip.isdeleted(label)

    live_signals.sampleReady.emit({"app_rss_kb": 8192})
    live_signals.historyChanged.emit()
    live_signals.eventRecorded.emit({"kind": "manual_recovery_request"})
    live_signals.failure.emit("acc-1", "automatic recovery limit reached")
    live_signals.started.emit()
    live_signals.resultsReady.emit([])
    live_signals.error.emit("unavailable")


def test_long_lived_service_connections_do_not_use_self_capturing_lambdas():
    panels_source = Path(phase6_panels_module.__file__).read_text(encoding="utf-8")
    assert "signal.connect(lambda" not in panels_source
    assert "failure.connect(lambda" not in panels_source

    main_source = Path(main_window_module.__file__).read_text(encoding="utf-8")
    assert "theme.changed.connect(self._on_theme_changed)" in main_source
    assert "workspaceRequested.connect(self._on_tray_workspace_requested)" in main_source


def test_command_center_tabs_are_scrollable_and_refresh_real_panels(qapp, local_services):
    _store, config, services = local_services
    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": dict,
        "settings": config.settings,
    })
    dialog.resize(900, 560)
    dialog.show()
    qapp.processEvents()

    assert dialog.minimumWidth() <= 900
    assert dialog.tabs.usesScrollButtons() is True
    assert dialog.tabs.elideMode() == Qt.TextElideMode.ElideNone
    assert dialog.tabs.count() == 12
    for index in range(dialog.tabs.count()):
        scroll = dialog.tabs.widget(index)
        assert isinstance(scroll, PanelScrollArea)
        assert dialog.panel_at(index) is scroll.panel

    calls: list[str] = []
    performance = dialog.panel("Performance")
    assert isinstance(performance, PerformancePanel)
    original_refresh = performance.refresh
    performance.refresh = lambda: (calls.append("performance"), original_refresh())[1]
    dialog.refresh_all()
    assert calls == ["performance"]

    workspace = dialog.panel("Workspaces")
    assert workspace is not None
    # Spin boxes used to shadow QWidget.width()/height(), which made Qt's
    # Python-side geometry helpers unusable for this dense panel.
    assert callable(workspace.width)
    assert callable(workspace.height)

    for name in ("Workspaces", "Data Lifecycle"):
        dialog.open_tab(name)
        qapp.processEvents()
        scroll = dialog.tabs.currentWidget()
        assert isinstance(scroll, PanelScrollArea)
        assert scroll.panel.height() > scroll.viewport().height()
        assert scroll.verticalScrollBar().maximum() > 0


def test_automation_subtabs_scroll_instead_of_overlapping(qapp, local_services):
    _store, config, services = local_services
    dialog = CommandCenterDialog(services, {
        "accounts": lambda: list(config.accounts),
        "state": dict,
        "settings": config.settings,
    })
    dialog.resize(900, 560)
    dialog.show()
    dialog.open_tab("Automation")
    qapp.processEvents()

    automation = dialog.panel("Automation")
    assert isinstance(automation, AutomationPanel)
    tabs = automation.findChild(QTabWidget)
    assert tabs is not None
    assert tabs.usesScrollButtons() is True
    for index, panel_type in ((0, type(automation.routing)), (1, type(automation.scheduler))):
        tabs.setCurrentIndex(index)
        qapp.processEvents()
        scroll = tabs.currentWidget()
        assert isinstance(scroll, PanelScrollArea)
        assert isinstance(scroll.panel, panel_type)
        assert scroll.panel.height() > scroll.viewport().height()
        assert scroll.verticalScrollBar().maximum() > 0


def test_preferences_shortcuts_scroll_and_controls_still_work(qapp, local_services):
    store, config, _services = local_services
    dialog = PreferencesDialog(config, store, None, on_clear_data=lambda: None)
    dialog.resize(640, 520)
    dialog.show()
    qapp.processEvents()

    tabs = dialog.tabs
    assert tabs.objectName() == "PreferencesTabs"
    assert tabs.usesScrollButtons() is True
    assert tabs.elideMode() == Qt.TextElideMode.ElideNone
    assert tabs.count() == 13
    assert all(isinstance(tabs.widget(i), PanelScrollArea) for i in range(tabs.count()))

    shortcut_index = next(i for i in range(tabs.count()) if tabs.tabText(i) == "Shortcuts")
    tabs.setCurrentIndex(shortcut_index)
    qapp.processEvents()
    scroll = tabs.currentWidget()
    assert isinstance(scroll, PanelScrollArea)
    assert scroll.panel.height() > scroll.viewport().height()
    assert scroll.verticalScrollBar().maximum() > 0

    dialog.theme.setCurrentText("light")
    dialog.history_limit.setValue(42)
    dialog._save()
    assert config.settings.theme == "light"
    assert config.settings.notification_history_limit == 42
    assert store.load().settings.theme == "light"


def test_scroll_wrapper_keeps_a_bounded_minimum_size(qapp):
    from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

    class _TallPanel(QWidget):
        def __init__(self) -> None:
            super().__init__()
            layout = QVBoxLayout(self)
            for index in range(40):
                layout.addWidget(QLabel(f"Row {index}"))

    panel = _TallPanel()
    scroll = PanelScrollArea(
        panel,
        minimum_width=520,
        maximum_width=800,
        minimum_height=260,
        maximum_height=600,
    )
    assert scroll.panel is panel
    assert panel.minimumWidth() >= 520
    assert panel.minimumWidth() <= 800
    assert panel.minimumHeight() >= 260
    assert panel.minimumHeight() <= 600
