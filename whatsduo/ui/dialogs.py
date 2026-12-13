"""Settings, account, notification-centre and download dialogs.

Every control in these dialogs writes to the versioned config or invokes a
real callback; there are no placeholder/disabled "coming soon" widgets.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QFileInfo, QSize, Qt, QTime, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QColor, QDesktopServices, QIcon, QImageReader, QKeySequence, QPainter,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox,
    QDialog, QDialogButtonBox, QFileDialog, QFileIconProvider, QFormLayout,
    QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QListView,
    QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
    QSpinBox, QTabWidget, QTimeEdit, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__
from ..core.config import ConfigStore
from ..core.models import (
    DEFAULT_AI_ENDPOINT, DEFAULT_AI_MODEL, DEFAULT_AI_PROVIDER, AppConfig,
    ProxyConfig, default_shortcuts,
)
from ..core.permissions import FEATURE_LABELS
from ..core.releases import validate_manifest_url
from ..core.security import SecretStore, hash_pin
from ..providers.ai import AI_PROVIDER_IDS, AI_PROVIDER_LABELS
from ..desktop.autostart import AutostartManager
from .phase6_widgets import add_scrollable_tab

DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# ``toggle_sidebar`` is kept as the config key for compatibility; the UI is a
# top navigation bar now.
SHORTCUT_LABELS = {
    "toggle_sidebar": "Toggle navigation bar",
    "command_palette": "Command palette (application-wide)",
    "workspaces": "Workspace switcher",
    "command_center": "Command Center",
    "network_diagnostics": "Network Intelligence",
    "session_recovery": "Session Recovery",
    "performance": "Performance",
    "automation": "Automation",
    "health_report": "Local health report",
    "data_lifecycle": "Local data lifecycle",
    "session_integrity": "Local session integrity",
    "config_conformance": "Local config conformance",
    "account_sidebar": "Toggle account panel",
}


class AccountDialog(QDialog):
    """Add/edit one account's real, persisted settings."""

    def __init__(
        self,
        account: Any | None = None,
        sound_tester: Callable[[str], bool] | None = None,
        parent: QWidget | None = None,
        isolation_enabled: bool = False,
    ) -> None:
        super().__init__(parent)
        self.account = account
        self.sound_tester = sound_tester
        self.isolation_enabled = bool(isolation_enabled)
        self.setWindowTitle("Account settings" if account else "Add account")
        self.setMinimumWidth(420)
        self.accent = getattr(account, "accent", "#00a884")

        form = QFormLayout()
        self.name = QLineEdit(getattr(account, "name", ""))
        self.name.setPlaceholderText("e.g. Personal, Work, Support")
        form.addRow("Name", self.name)

        self.load_on_startup = QCheckBox("Load this account at startup")
        self.load_on_startup.setChecked(bool(getattr(account, "load_on_startup", True)))
        self.notifications = QCheckBox("Show desktop notifications")
        self.notifications.setChecked(bool(getattr(account, "notifications_enabled", True)))
        self.hide_previews = QCheckBox("Hide message previews in notifications")
        self.hide_previews.setChecked(bool(getattr(account, "hide_previews", False)))
        form.addRow("", self.load_on_startup)
        form.addRow("", self.notifications)
        form.addRow("", self.hide_previews)

        sound_row = QWidget()
        sound_layout = QHBoxLayout(sound_row)
        sound_layout.setContentsMargins(0, 0, 0, 0)
        self.sound = QLineEdit(getattr(account, "notification_sound", ""))
        self.sound.setPlaceholderText("No sound")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._choose_sound)
        test = QPushButton("Test")
        test.clicked.connect(self._test_sound)
        sound_layout.addWidget(self.sound)
        sound_layout.addWidget(browse)
        sound_layout.addWidget(test)
        form.addRow("Notification sound", sound_row)

        self.accent_button = QPushButton("Choose colour")
        self.accent_button.clicked.connect(self._choose_accent)
        self._update_accent_button()
        form.addRow("Account colour", self.accent_button)

        proxy = getattr(account, "proxy", None)
        if self.isolation_enabled:
            self.proxy_type = QComboBox()
            self.proxy_type.addItems(("none", "http", "socks5"))
            self.proxy_type.setCurrentText(getattr(proxy, "type", "none"))
            self.proxy_host = QLineEdit(getattr(proxy, "host", "") or "")
            self.proxy_host.setPlaceholderText("proxy.example.org or [2001:db8::1]")
            self.proxy_port = QSpinBox()
            self.proxy_port.setRange(0, 65535)
            self.proxy_port.setValue(int(getattr(proxy, "port", 0) or 0))
            form.addRow("Isolated proxy type", self.proxy_type)
            form.addRow("Isolated proxy host", self.proxy_host)
            form.addRow("Isolated proxy port", self.proxy_port)
            note = QLabel(
                "This proxy applies only to this account's worker process in "
                "the isolated workspace. It is ignored by the default embedded "
                "view. Authenticated proxies are not supported; no proxy "
                "password is stored. Worker sessions need separate QR pairing."
            )
            note.setWordWrap(True)
            note.setObjectName("Hint")
            form.addRow("", note)
        else:
            form.addRow(
                "Per-account proxy",
                QLabel("Off — enable the isolated workspace in Preferences → Network."),
            )

        self.permission_combos: dict[str, QComboBox] = {}
        policy = getattr(account, "permission_policy", {}) or {}
        for feature, label in FEATURE_LABELS.items():
            combo = QComboBox()
            combo.addItems(("ask", "allow", "deny"))
            combo.setCurrentText(policy.get(feature, "ask"))
            self.permission_combos[feature] = combo
            form.addRow(label, combo)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _choose_sound(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Notification sound", str(Path.home()), "Audio (*.wav *.ogg *.oga *.mp3 *.flac)"
        )
        if path:
            self.sound.setText(path)

    def _test_sound(self) -> None:
        path = self.sound.text().strip()
        ok = bool(self.sound_tester and self.sound_tester(path)) if path else False
        QMessageBox.information(
            self, "Test sound",
            "Sound played." if ok else "No audio backend or file was available for this sound.",
        )

    def _choose_accent(self) -> None:
        colour = QColorDialog.getColor(QColor(self.accent), self, "Account colour")
        if colour.isValid():
            self.accent = colour.name()
            self._update_accent_button()

    def _update_accent_button(self) -> None:
        self.accent_button.setStyleSheet(
            f"background-color: {self.accent}; color: #ffffff; border-radius: 4px; padding: 6px;"
        )
        self.accent_button.setText(f"Choose colour  ({self.accent})")

    def _accept(self) -> None:
        if not self.name.text().strip():
            QMessageBox.warning(self, "Account name", "Please enter a name for this account.")
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        result = {
            "name": self.name.text().strip(),
            "load_on_startup": self.load_on_startup.isChecked(),
            "notifications_enabled": self.notifications.isChecked(),
            "hide_previews": self.hide_previews.isChecked(),
            "notification_sound": self.sound.text().strip(),
            "accent": self.accent,
            "permission_policy": {key: combo.currentText() for key, combo in self.permission_combos.items()},
        }
        if self.isolation_enabled:
            result["proxy"] = ProxyConfig.from_dict({
                "type": self.proxy_type.currentText(),
                "host": self.proxy_host.text().strip(),
                "port": self.proxy_port.value(),
            })
        return result


class PreferencesDialog(QDialog):
    """All application settings; returns a change report to the main window."""

    def __init__(
        self,
        config: AppConfig,
        store: ConfigStore,
        autostart: AutostartManager | None = None,
        on_clear_data: Callable[[], None] | None = None,
        on_open_health_report: Callable[[], None] | None = None,
        on_open_data_lifecycle: Callable[[], None] | None = None,
        on_open_session_integrity: Callable[[], None] | None = None,
        on_open_config_conformance: Callable[[], None] | None = None,
        on_notification_diagnostics: Callable[[], dict[str, object]] | None = None,
        on_test_notification: Callable[[], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.store = store
        self.autostart = autostart
        self.on_clear_data = on_clear_data
        self.on_open_health_report = on_open_health_report
        self.on_open_data_lifecycle = on_open_data_lifecycle
        self.on_open_session_integrity = on_open_session_integrity
        self.on_open_config_conformance = on_open_config_conformance
        self.on_notification_diagnostics = on_notification_diagnostics
        self.on_test_notification = on_test_notification
        self.settings = config.settings
        self.setWindowTitle("WhatsDuo preferences")
        # Tabs are independently scrollable so dense pages (especially the
        # shortcut editor) remain usable on smaller displays.
        self.setMinimumSize(640, 520)
        self.resize(760, 620)

        tabs = QTabWidget()
        tabs.setObjectName("PreferencesTabs")
        tabs.setUsesScrollButtons(True)
        tabs.setElideMode(Qt.TextElideMode.ElideNone)
        for label, page in (
            ("General", self._general_tab()),
            ("Notifications", self._notifications_tab()),
            ("Downloads", self._downloads_tab()),
            ("Security", self._security_tab()),
            ("AI", self._ai_tab()),
            ("Shortcuts", self._shortcuts_tab()),
            ("Network", self._network_tab()),
            ("Intelligence", self._intelligence_tab()),
            ("Health", self._health_tab()),
            ("Data", self._data_tab()),
            ("Sessions", self._sessions_tab()),
            ("Config conformance", self._config_conformance_tab()),
            ("About", self._about_tab()),
        ):
            add_scrollable_tab(
                tabs, page, label,
                minimum_width=520, maximum_width=1100,
                minimum_height=260, maximum_height=1200,
            )
        self.tabs = tabs

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)
        self.change_report: dict[str, bool] = {}

    # -- tab builders ------------------------------------------------------
    def _general_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        self.theme = QComboBox()
        self.theme.addItems(("system", "light", "dark"))
        self.theme.setCurrentText(self.settings.theme)
        form.addRow("Theme", self.theme)
        self.close_tray = QCheckBox("Close button minimises to tray")
        self.close_tray.setChecked(self.settings.close_to_tray)
        self.minimize_tray = QCheckBox("Minimise to tray")
        self.minimize_tray.setChecked(self.settings.minimize_to_tray)
        self.start_minimized = QCheckBox("Start hidden in tray")
        self.start_minimized.setChecked(self.settings.start_minimized)
        self.launch_startup = QCheckBox("Launch at desktop startup")
        self.launch_startup.setChecked(
            self.autostart.is_enabled() if self.autostart else self.settings.launch_at_startup
        )
        form.addRow("", self.close_tray)
        form.addRow("", self.minimize_tray)
        form.addRow("", self.start_minimized)
        form.addRow("", self.launch_startup)
        self.idle = QSpinBox()
        self.idle.setRange(0, 480)
        self.idle.setSuffix(" min (0 = off)")
        self.idle.setValue(self.settings.idle_suspend_minutes)
        form.addRow("Suspend inactive accounts after", self.idle)
        self.max_loaded = QSpinBox()
        self.max_loaded.setRange(1, 20)
        self.max_loaded.setValue(self.settings.max_loaded_sessions)
        form.addRow("Maximum loaded accounts", self.max_loaded)
        self.cache = QSpinBox()
        self.cache.setRange(0, 1024)
        self.cache.setSuffix(" MB / account")
        self.cache.setValue(self.settings.http_cache_mb)
        form.addRow("HTTP cache budget", self.cache)
        self.js_memory = QSpinBox()
        self.js_memory.setRange(0, 4096)
        self.js_memory.setSingleStep(256)
        self.js_memory.setSuffix(" MB (0 = automatic)")
        self.js_memory.setValue(self.settings.js_memory_mb)
        self.js_memory.setToolTip(
            "Chromium's JavaScript heap limit. Automatic is recommended; "
            "requires a restart."
        )
        form.addRow("JavaScript memory limit", self.js_memory)
        self.keep_background = QCheckBox(
            "Keep inactive account pages active (recommended)"
        )
        self.keep_background.setChecked(self.settings.keep_background_pages_active)
        self.keep_background.setToolTip(
            "Adds Chromium flags that prevent timer throttling and renderer "
            "backgrounding for hidden WhatsApp Web pages; requires a restart."
        )
        form.addRow("", self.keep_background)
        return widget

    def _notifications_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        self.hide_previews = QCheckBox("Hide message previews in all notifications")
        self.hide_previews.setChecked(self.settings.hide_notification_previews)
        self.focus_mode = QCheckBox("Focus mode (suppress notifications)")
        self.focus_mode.setChecked(self.settings.focus_mode)
        form.addRow("", self.hide_previews)
        form.addRow("", self.focus_mode)
        schedule = self.settings.focus_schedule or {}
        self.schedule_enabled = QCheckBox("Scheduled quiet hours")
        self.schedule_enabled.setChecked(bool(schedule.get("enabled")))
        form.addRow("", self.schedule_enabled)
        self.schedule_start = QTimeEdit(QTime.fromString(str(schedule.get("start", "22:00")), "HH:mm"))
        self.schedule_end = QTimeEdit(QTime.fromString(str(schedule.get("end", "07:00")), "HH:mm"))
        self.schedule_start.setDisplayFormat("HH:mm")
        self.schedule_end.setDisplayFormat("HH:mm")
        form.addRow("Quiet from", self.schedule_start)
        form.addRow("Quiet until", self.schedule_end)
        days_widget = QWidget()
        days_layout = QHBoxLayout(days_widget)
        days_layout.setContentsMargins(0, 0, 0, 0)
        self.day_boxes: list[QCheckBox] = []
        active_days = schedule.get("days", list(range(7)))
        for index, label in enumerate(DAY_LABELS):
            box = QCheckBox(label)
            box.setChecked(index in active_days if isinstance(active_days, list) else True)
            self.day_boxes.append(box)
            days_layout.addWidget(box)
        form.addRow("Days", days_widget)
        self.history_limit = QSpinBox()
        self.history_limit.setRange(0, 5000)
        self.history_limit.setValue(self.settings.notification_history_limit)
        form.addRow("Notification history entries", self.history_limit)
        self.notification_status = QLabel("Desktop notification diagnostics have not been loaded.")
        self.notification_status.setWordWrap(True)
        form.addRow("Desktop delivery", self.notification_status)
        diagnostics_row = QWidget()
        diagnostics_layout = QHBoxLayout(diagnostics_row)
        diagnostics_layout.setContentsMargins(0, 0, 0, 0)
        self.refresh_notification_diagnostics = QPushButton("Refresh diagnostics")
        self.refresh_notification_diagnostics.clicked.connect(
            self._refresh_notification_diagnostics
        )
        self.test_notification_button = QPushButton("Send test notification")
        self.test_notification_button.clicked.connect(self._test_notification)
        diagnostics_layout.addWidget(self.refresh_notification_diagnostics)
        diagnostics_layout.addWidget(self.test_notification_button)
        form.addRow("", diagnostics_row)
        self._refresh_notification_diagnostics()
        return widget

    def _refresh_notification_diagnostics(self) -> None:
        if self.on_notification_diagnostics is None:
            self.notification_status.setText(
                "Desktop notification diagnostics are unavailable in this context."
            )
            return
        try:
            report = dict(self.on_notification_diagnostics() or {})
        except Exception:
            self.notification_status.setText("Desktop notification diagnostics could not be loaded.")
            return
        if report.get("session_bus_connected") and report.get("notification_service_registered"):
            state = "D-Bus notification service available"
        elif not report.get("session_bus_connected"):
            state = "No D-Bus session bus"
        else:
            state = "No notification daemon registered"
        server = str(report.get("server_name") or "").strip()
        if server:
            state += f" ({server})"
        last = report.get("last_delivery") if isinstance(report.get("last_delivery"), dict) else {}
        delivered_via = str(last.get("delivered_via") or "none")
        reason = str(last.get("reason") or "")
        detail = f"Last delivery: {delivered_via}"
        if reason:
            detail += f" ({reason})"
        recommendations = report.get("recommendations") or []
        first = str(recommendations[0]) if recommendations else ""
        text = f"{state}. {detail}."
        if first:
            text += f" {first}"
        self.notification_status.setText(text)

    def _test_notification(self) -> None:
        if self.on_test_notification is None:
            self.notification_status.setText(
                "Desktop notification testing is unavailable in this context."
            )
            return
        try:
            delivered = bool(self.on_test_notification())
        except Exception:
            delivered = False
        self._refresh_notification_diagnostics()
        if delivered:
            self.notification_status.setText(
                "Test notification delivered to the desktop. "
                + self.notification_status.text()
            )
        else:
            self.notification_status.setText(
                "Test notification was not delivered to the desktop. "
                + self.notification_status.text()
            )

    def _downloads_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        self.download_dir = QLineEdit(self.settings.download_dir)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._choose_download_dir)
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addWidget(self.download_dir)
        row_layout.addWidget(browse)
        form.addRow("Download directory", row)
        self.ask_download = QCheckBox("Ask where to save each download")
        self.ask_download.setChecked(self.settings.ask_before_download)
        form.addRow("", self.ask_download)
        note = QLabel(
            "Downloads are streamed by QtWebEngine. The download manager shows "
            "progress and can cancel or pause active transfers."
        )
        note.setWordWrap(True)
        form.addRow("", note)
        return widget

    def _security_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        self.lock_enabled = QCheckBox("Require a PIN to unlock the app")
        self.lock_enabled.setChecked(self.settings.lock_enabled)
        self.privacy_mode = QCheckBox("Privacy mode (hide conversation content)")
        self.privacy_mode.setChecked(self.settings.privacy_mode)
        form.addRow("", self.lock_enabled)
        form.addRow("", self.privacy_mode)
        self.pin1 = QLineEdit()
        self.pin2 = QLineEdit()
        self.pin1.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin2.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin1.setPlaceholderText("New PIN (leave blank to keep current)")
        self.pin2.setPlaceholderText("Repeat new PIN")
        form.addRow("Set / change PIN", self.pin1)
        form.addRow("Repeat PIN", self.pin2)
        self.lock_timeout = QSpinBox()
        self.lock_timeout.setRange(0, 1440)
        self.lock_timeout.setSuffix(" min (0 = off)")
        self.lock_timeout.setValue(self.settings.lock_timeout_minutes)
        form.addRow("Lock after inactivity", self.lock_timeout)
        secret = SecretStore()
        form.addRow(
            "Secret Service",
            QLabel("Available (GNOME Keyring / KDE Wallet)" if secret.available() else "Not available"),
        )
        clear_button = QPushButton("Clear caches and session data…")
        clear_button.clicked.connect(self._clear_data)
        form.addRow("", clear_button)
        warning = QLabel(
            "Note: QtWebEngine stores WhatsApp session cookies unencrypted in "
            "0700 profile directories. The PIN is a UI lock, not disk encryption. "
            "Use filesystem encryption for full at-rest protection. For encrypted "
            "backups, best-effort secure wipe and the permission audit, use "
            "Settings → Security & backup in the top navigation bar."
        )
        warning.setWordWrap(True)
        form.addRow("", warning)
        return widget

    def _ai_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        self.ai_provider = QComboBox()
        for provider_id in AI_PROVIDER_IDS:
            self.ai_provider.addItem(AI_PROVIDER_LABELS[provider_id], provider_id)
        index = self.ai_provider.findData(self.settings.ai_provider)
        self.ai_provider.setCurrentIndex(index if index >= 0 else 0)
        form.addRow("Default provider", self.ai_provider)
        self.ai_endpoint = QLineEdit(self.settings.ai_endpoint)
        self.ai_endpoint.setPlaceholderText(DEFAULT_AI_ENDPOINT)
        form.addRow("External endpoint", self.ai_endpoint)
        self.ai_model = QLineEdit(self.settings.ai_model)
        self.ai_model.setPlaceholderText(DEFAULT_AI_MODEL)
        form.addRow("Model", self.ai_model)
        self.ai_target_language = QLineEdit(self.settings.ai_target_language)
        self.ai_target_language.setPlaceholderText("e.g. French (optional default)")
        form.addRow("Default target language", self.ai_target_language)
        note = QLabel(
            "AI text tools work only on text you explicitly paste; they never "
            "read WhatsApp conversations. The external provider is optional and "
            "is never used automatically. Its requests show the exact body and "
            "require per-request consent. API keys are managed in AI text tools "
            "and stored only in Secret Service — never in this config file. "
            "External requests honour a configured HTTP proxy; a SOCKS5 proxy "
            "disables the external provider because urllib cannot use it."
        )
        note.setWordWrap(True)
        form.addRow("", note)
        return widget

    def _shortcuts_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        self.shortcut_edits: dict[str, QKeySequenceEdit] = {}
        shortcuts = {**default_shortcuts(), **self.settings.shortcuts}
        for key, sequence in shortcuts.items():
            edit = QKeySequenceEdit(QKeySequence(sequence))
            self.shortcut_edits[key] = edit
            form.addRow(SHORTCUT_LABELS.get(key, key.replace("_", " ").title()), edit)
        note = QLabel(
            "In-app shortcuts are ignored while the chat page has keyboard focus "
            "and a Ctrl/Cmd modifier is used, so WhatsApp Web keeps its own "
            "shortcuts. Ctrl+K is the application-wide command-palette exception. "
            "For system-wide hotkeys use the D-Bus service "
            "(see docs/USER_GUIDE.md)."
        )
        note.setWordWrap(True)
        form.addRow("", note)
        return widget

    def _network_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        proxy = self.settings.global_proxy
        self.proxy_type = QComboBox()
        self.proxy_type.addItems(("none", "http", "socks5"))
        self.proxy_type.setCurrentText(proxy.type)
        self.proxy_host = QLineEdit(proxy.host)
        self.proxy_port = QSpinBox()
        self.proxy_port.setRange(0, 65535)
        self.proxy_port.setValue(proxy.port)
        form.addRow("Proxy type", self.proxy_type)
        form.addRow("Proxy host", self.proxy_host)
        form.addRow("Proxy port", self.proxy_port)
        self.isolation_enabled = QCheckBox(
            "Enable opt-in per-account process isolation workspace"
        )
        self.isolation_enabled.setChecked(self.settings.process_isolation_enabled)
        form.addRow("", self.isolation_enabled)
        warning = QLabel(
            "The global proxy above is PROCESS-WIDE: it applies to the default "
            "embedded accounts and takes effect after a restart. When the "
            "isolated workspace is enabled, use Account settings to configure "
            "an unauthenticated proxy for each account. Each isolated account "
            "runs in its own process with its own Chromium flags and a separate "
            "profile; the global proxy is ignored by those workers. Isolated "
            "views open as separate windows, require their own QR pairing, and "
            "do not share the embedded sessions. Proxy passwords are not "
            "supported because they would have to appear on a command line."
        )
        warning.setWordWrap(True)
        warning.setObjectName("Hint")
        form.addRow("", warning)
        matrix_note = QLabel(
            "The Matrix official-API prototype is independent of these proxy "
            "settings. Open Tools → Matrix API prototype in the top navigation "
            "bar to manage its homeserver and access token in Secret Service."
        )
        matrix_note.setWordWrap(True)
        matrix_note.setObjectName("Hint")
        form.addRow("", matrix_note)
        return widget

    def _intelligence_tab(self) -> QWidget:
        """Phase 6 service limits; all values are bounded and versioned."""
        widget = QWidget()
        form = QFormLayout(widget)
        s = self.settings
        self.recovery_enabled = QCheckBox("Enable bounded automatic page recovery")
        self.recovery_enabled.setChecked(s.recovery_enabled)
        self.recovery_max_retries = QSpinBox()
        self.recovery_max_retries.setRange(0, 20)
        self.recovery_max_retries.setValue(s.recovery_max_retries)
        self.recovery_interval = QSpinBox()
        self.recovery_interval.setRange(1, 300)
        self.recovery_interval.setSuffix(" s")
        self.recovery_interval.setValue(s.recovery_interval_seconds)
        self.recovery_loading = QSpinBox()
        self.recovery_loading.setRange(5, 600)
        self.recovery_loading.setSuffix(" s")
        self.recovery_loading.setValue(s.recovery_prolonged_loading_seconds)
        self.recovery_window = QSpinBox()
        self.recovery_window.setRange(30, 3600)
        self.recovery_window.setSuffix(" s")
        self.recovery_window.setValue(s.recovery_window_seconds)
        form.addRow("Session recovery", self.recovery_enabled)
        form.addRow("Maximum automatic retries per incident", self.recovery_max_retries)
        form.addRow("Base retry interval", self.recovery_interval)
        form.addRow("Prolonged loading after", self.recovery_loading)
        form.addRow("Recovery history window", self.recovery_window)

        self.performance_enabled = QCheckBox("Enable lightweight local performance sampling")
        self.performance_enabled.setChecked(s.performance_enabled)
        self.performance_interval = QSpinBox()
        self.performance_interval.setRange(10, 3600)
        self.performance_interval.setSuffix(" s")
        self.performance_interval.setValue(s.performance_sample_interval_seconds)
        self.performance_history = QSpinBox()
        self.performance_history.setRange(10, 2000)
        self.performance_history.setValue(s.performance_history_limit)
        self.performance_skip_idle = QCheckBox("Skip sampling while the app is idle")
        self.performance_skip_idle.setChecked(s.performance_skip_when_idle)
        form.addRow("Performance monitoring", self.performance_enabled)
        form.addRow("Sampling interval", self.performance_interval)
        form.addRow("History samples", self.performance_history)
        form.addRow("", self.performance_skip_idle)

        self.diagnostics_timeout = QSpinBox()
        self.diagnostics_timeout.setRange(1, 30)
        self.diagnostics_timeout.setSuffix(" s")
        self.diagnostics_timeout.setValue(s.network_diagnostics_timeout_seconds)
        self.diagnostics_cache = QSpinBox()
        self.diagnostics_cache.setRange(0, 600)
        self.diagnostics_cache.setSuffix(" s")
        self.diagnostics_cache.setValue(s.network_diagnostics_cache_seconds)
        form.addRow("Diagnostics timeout", self.diagnostics_timeout)
        form.addRow("Per-host result cache", self.diagnostics_cache)

        self.scheduler_enabled = QCheckBox("Enable local workspace/focus schedules")
        self.scheduler_enabled.setChecked(s.workspace_scheduler_enabled)
        self.scheduler_interval = QSpinBox()
        self.scheduler_interval.setRange(15, 3600)
        self.scheduler_interval.setSuffix(" s")
        self.scheduler_interval.setValue(s.workspace_scheduler_interval_seconds)
        self.routing_enabled = QCheckBox("Enable notification routing rules")
        self.routing_enabled.setChecked(s.notification_routing_enabled)
        form.addRow("Workspace scheduler", self.scheduler_enabled)
        form.addRow("Schedule check interval", self.scheduler_interval)
        form.addRow("Notification routing", self.routing_enabled)
        note = QLabel(
            "Diagnostics run only when you press a button. TLS verification "
            "is always on; no traffic, cookies, tokens or message content is "
            "inspected. Recovery never clears session data. Schedules, usage "
            "history, health reports and exports stay local; telemetry remains "
            "disabled. Use the Health tab or Command Center → Health Report "
            "for a bounded local report, the Data tab for retention controls, "
            "and the standalone CLI verifiers for offline checks."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        form.addRow("", note)
        return widget

    def _health_tab(self) -> QWidget:
        """Explain the local-only report; the action opens the Command Center."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        title = QLabel("<h3>Local health reports</h3>")
        layout.addWidget(title)
        note = QLabel(
            "Generate a point-in-time JSON or Markdown report from observable "
            "local state: configuration/schema, workspace and command counts, "
            "diagnostics/recovery/performance aggregates, local state-file "
            "inventory, quarantine files and capability checks. Reports are "
            "user-initiated, stay on this device and make no network request. "
            "Account names/IDs, notification bodies, chat content, PINs, "
            "tokens, cookies, proxy credentials and absolute home paths are "
            "omitted. The standalone scripts/verify-health-report.py checks "
            "schema, bounds, required sections and privacy invariants."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        layout.addWidget(note)
        button = QPushButton("Open Health Report")
        button.setObjectName("OpenHealthReportButton")
        button.clicked.connect(self._open_health_report)
        layout.addWidget(button)
        layout.addStretch(1)
        return widget

    def _open_health_report(self) -> None:
        if callable(self.on_open_health_report):
            self.on_open_health_report()
        else:
            QMessageBox.information(
                self, "Health report",
                "Open Command Center → Health Report to generate and export a "
                "local, privacy-preserving report.",
            )

    def _data_tab(self) -> QWidget:
        """Phase 8 retention settings; the action opens the Command Center."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(QLabel("<h3>Local data lifecycle</h3>"))
        self.data_lifecycle_enabled = QCheckBox("Enable bounded local history retention controls")
        self.data_lifecycle_enabled.setChecked(self.settings.data_lifecycle_enabled)
        self.data_lifecycle_dry_run = QCheckBox("Use dry-run by default (recommended)")
        self.data_lifecycle_dry_run.setChecked(self.settings.data_lifecycle_dry_run)
        form = QFormLayout()
        form.addRow("", self.data_lifecycle_enabled)
        form.addRow("", self.data_lifecycle_dry_run)
        layout.addLayout(form)
        note = QLabel(
            "Preview or apply bounded retention for local notification, "
            "workspace, command-usage, routing, schedule, recovery, diagnostics "
            "and performance histories from Command Center → Data Lifecycle. "
            "Applying retention rewrites only known local JSON documents "
            "atomically with 0600 permissions. Accounts, QR logins, Chromium "
            "profiles, cookies, caches, downloads, chat content and credentials "
            "are never touched. Quarantine files are listed but never deleted. "
            "Use scripts/verify-data-lifecycle.py for a standalone no-Qt audit."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        layout.addWidget(note)
        button = QPushButton("Open Data Lifecycle")
        button.setObjectName("OpenDataLifecycleButton")
        button.clicked.connect(self._open_data_lifecycle)
        layout.addWidget(button)
        layout.addStretch(1)
        return widget

    def _open_data_lifecycle(self) -> None:
        if callable(self.on_open_data_lifecycle):
            self.on_open_data_lifecycle()
        else:
            QMessageBox.information(
                self, "Data lifecycle",
                "Open Command Center → Data Lifecycle to preview, apply and "
                "export a local retention audit.",
            )

    def _sessions_tab(self) -> QWidget:
        """Phase 9 profile-integrity settings; the action opens the panel."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(QLabel("<h3>Local session integrity</h3>"))
        self.session_integrity_enabled = QCheckBox("Enable local profile integrity audits")
        self.session_integrity_enabled.setChecked(self.settings.session_integrity_enabled)
        self.session_integrity_strict_permissions = QCheckBox(
            "Report group/world-accessible profile directories"
        )
        self.session_integrity_strict_permissions.setChecked(
            self.settings.session_integrity_strict_permissions
        )
        form = QFormLayout()
        form.addRow("", self.session_integrity_enabled)
        form.addRow("", self.session_integrity_strict_permissions)
        layout.addLayout(form)
        note = QLabel(
            "Preview or explicitly normalise expected directory permissions "
            "from Command Center → Session Integrity. The audit inspects "
            "directory metadata and bounded entry counts only; it never reads "
            "Chromium profile contents, cookies, caches, chat content or "
            "credentials. Explicit apply changes directory modes to 0700 on "
            "POSIX, never file contents. Quarantine files and orphan profile "
            "directories are preserved. Use "
            "scripts/verify-session-integrity.py for a standalone no-Qt audit."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        layout.addWidget(note)
        button = QPushButton("Open Session Integrity")
        button.setObjectName("OpenSessionIntegrityButton")
        button.clicked.connect(self._open_session_integrity)
        layout.addWidget(button)
        layout.addStretch(1)
        return widget

    def _open_session_integrity(self) -> None:
        if callable(self.on_open_session_integrity):
            self.on_open_session_integrity()
        else:
            QMessageBox.information(
                self, "Session integrity",
                "Open Command Center → Session Integrity to preview, "
                "normalise and export a local profile integrity audit.",
            )

    def _config_conformance_tab(self) -> QWidget:
        """Phase 10 local configuration conformance settings."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(QLabel("<h3>Local configuration conformance</h3>"))
        self.config_conformance_enabled = QCheckBox("Enable local configuration conformance audits")
        self.config_conformance_enabled.setChecked(self.settings.config_conformance_enabled)
        self.config_conformance_strict = QCheckBox(
            "Report group/world-accessible known local files"
        )
        self.config_conformance_strict.setChecked(self.settings.config_conformance_strict)
        form = QFormLayout()
        form.addRow("", self.config_conformance_enabled)
        form.addRow("", self.config_conformance_strict)
        layout.addLayout(form)
        note = QLabel(
            "Preview or explicitly normalise known local file modes from "
            "Command Center → Config Conformance. The audit inspects "
            "configuration shape, typed settings, shortcut keys, bounded local "
            "JSON state metadata, file modes, quarantine filenames and "
            "encrypted backup metadata only. It never decrypts backups or "
            "reads backup plaintext, Chromium profile contents, cookies, "
            "caches, chat content or credentials. Explicit apply changes "
            "known local file modes to 0600 on POSIX, never file contents. "
            "Quarantine and backup files are preserved. Use "
            "scripts/verify-config-conformance.py for a standalone no-Qt audit."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        layout.addWidget(note)
        button = QPushButton("Open Config Conformance")
        button.setObjectName("OpenConfigConformanceButton")
        button.clicked.connect(self._open_config_conformance)
        layout.addWidget(button)
        layout.addStretch(1)
        return widget

    def _open_config_conformance(self) -> None:
        if callable(self.on_open_config_conformance):
            self.on_open_config_conformance()
        else:
            QMessageBox.information(
                self, "Config conformance",
                "Open Command Center → Config Conformance to preview, "
                "normalise and export a local configuration audit.",
            )

    def _about_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(QLabel(f"<h2>{APP_NAME} {__version__}</h2>"))
        layout.addWidget(QLabel("Lightweight, privacy-focused multi-account messaging workspace."))
        layout.addWidget(QLabel("Telemetry: disabled by default; no analytics are collected."))
        layout.addWidget(QLabel("Optional external AI: per-request consent only; no chat content is read."))
        layout.addWidget(QLabel("License: MIT"))
        form = QFormLayout()
        self.update_url = QLineEdit(self.settings.update_manifest_url)
        self.update_url.setPlaceholderText("https://example.org/whatsduo/current.json")
        form.addRow("Signed release manifest URL", self.update_url)
        layout.addLayout(form)
        note = QLabel(
            "Leave empty to keep update checks off. Checks happen only when you "
            "open Check for updates and press Check now; the manifest signature "
            "is verified before any release information is shown. Nothing is "
            "downloaded or installed automatically."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")
        layout.addWidget(note)
        layout.addStretch()
        return widget

    # -- actions -----------------------------------------------------------
    def _choose_download_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Download directory", self.download_dir.text())
        if path:
            self.download_dir.setText(path)

    def _clear_data(self) -> None:
        if not self.on_clear_data:
            return
        answer = QMessageBox.question(
            self, "Clear session data",
            "This clears all browser caches and cookies for every account. You "
            "will need to scan the QR code again. Continue?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.on_clear_data()

    def _save(self) -> None:
        s = self.settings
        old_theme, old_proxy, old_shortcuts = s.theme, s.global_proxy.to_dict(), dict(s.shortcuts)
        old_ai = (s.ai_provider, s.ai_endpoint, s.ai_model, s.ai_target_language)
        old_isolation = s.process_isolation_enabled
        old_update = s.update_manifest_url
        old_chromium = (s.js_memory_mb, s.keep_background_pages_active)
        old_phase6 = (
            s.recovery_enabled, s.recovery_max_retries, s.recovery_interval_seconds,
            s.recovery_prolonged_loading_seconds, s.recovery_window_seconds,
            s.performance_enabled, s.performance_sample_interval_seconds,
            s.performance_history_limit, s.performance_skip_when_idle,
            s.network_diagnostics_timeout_seconds, s.network_diagnostics_cache_seconds,
            s.workspace_scheduler_enabled, s.workspace_scheduler_interval_seconds,
            s.notification_routing_enabled,
        )
        pin1, pin2 = self.pin1.text(), self.pin2.text()
        if pin1 or pin2:
            if pin1 != pin2:
                QMessageBox.warning(self, "PIN", "The PINs do not match.")
                return
            if len(pin1) < 4:
                QMessageBox.warning(self, "PIN", "Use at least 4 characters.")
                return
            self.config.pin = hash_pin(pin1)
        raw_update = self.update_url.text().strip()
        if raw_update:
            try:
                clean_update = validate_manifest_url(raw_update)
            except ValueError as exc:
                QMessageBox.warning(self, "Update manifest URL", str(exc))
                return
        else:
            clean_update = ""
        if self.lock_enabled.isChecked() and not self.config.pin:
            QMessageBox.warning(self, "PIN", "Set a PIN before enabling the application lock.")
            return

        s.theme = self.theme.currentText()
        s.close_to_tray = self.close_tray.isChecked()
        s.minimize_to_tray = self.minimize_tray.isChecked()
        s.start_minimized = self.start_minimized.isChecked()
        s.launch_at_startup = self.launch_startup.isChecked()
        s.idle_suspend_minutes = self.idle.value()
        s.max_loaded_sessions = self.max_loaded.value()
        s.http_cache_mb = self.cache.value()
        s.js_memory_mb = self.js_memory.value()
        s.keep_background_pages_active = self.keep_background.isChecked()
        s.hide_notification_previews = self.hide_previews.isChecked()
        s.focus_mode = self.focus_mode.isChecked()
        s.focus_schedule = {
            "enabled": self.schedule_enabled.isChecked(),
            "start": self.schedule_start.time().toString("HH:mm"),
            "end": self.schedule_end.time().toString("HH:mm"),
            "days": [i for i, box in enumerate(self.day_boxes) if box.isChecked()],
        }
        s.notification_history_limit = self.history_limit.value()
        s.download_dir = self.download_dir.text().strip() or "~/Downloads"
        s.ask_before_download = self.ask_download.isChecked()
        s.lock_enabled = self.lock_enabled.isChecked()
        s.lock_timeout_minutes = self.lock_timeout.value()
        s.privacy_mode = self.privacy_mode.isChecked()
        s.shortcuts = {key: edit.keySequence().toString() for key, edit in self.shortcut_edits.items()}
        from ..core.models import ProxyConfig

        s.global_proxy = ProxyConfig.from_dict({
            "type": self.proxy_type.currentText(),
            "host": self.proxy_host.text().strip(),
            "port": self.proxy_port.value(),
        })

        s.ai_provider = self.ai_provider.currentData() or DEFAULT_AI_PROVIDER
        s.ai_endpoint = (
            self.ai_endpoint.text().replace("\x00", "").strip()[:2048] or DEFAULT_AI_ENDPOINT
        )
        s.ai_model = (
            self.ai_model.text().replace("\x00", "").strip()[:100] or DEFAULT_AI_MODEL
        )
        s.ai_target_language = (
            self.ai_target_language.text().replace("\x00", "").strip()[:64]
        )
        s.process_isolation_enabled = self.isolation_enabled.isChecked()
        s.update_manifest_url = clean_update
        s.recovery_enabled = self.recovery_enabled.isChecked()
        s.recovery_max_retries = self.recovery_max_retries.value()
        s.recovery_interval_seconds = self.recovery_interval.value()
        s.recovery_prolonged_loading_seconds = self.recovery_loading.value()
        s.recovery_window_seconds = self.recovery_window.value()
        s.performance_enabled = self.performance_enabled.isChecked()
        s.performance_sample_interval_seconds = self.performance_interval.value()
        s.performance_history_limit = self.performance_history.value()
        s.performance_skip_when_idle = self.performance_skip_idle.isChecked()
        s.network_diagnostics_timeout_seconds = self.diagnostics_timeout.value()
        s.network_diagnostics_cache_seconds = self.diagnostics_cache.value()
        s.workspace_scheduler_enabled = self.scheduler_enabled.isChecked()
        s.workspace_scheduler_interval_seconds = self.scheduler_interval.value()
        s.notification_routing_enabled = self.routing_enabled.isChecked()
        s.data_lifecycle_enabled = self.data_lifecycle_enabled.isChecked()
        s.data_lifecycle_dry_run = self.data_lifecycle_dry_run.isChecked()
        s.session_integrity_enabled = self.session_integrity_enabled.isChecked()
        s.session_integrity_strict_permissions = self.session_integrity_strict_permissions.isChecked()
        s.config_conformance_enabled = self.config_conformance_enabled.isChecked()
        s.config_conformance_strict = self.config_conformance_strict.isChecked()
        if self.autostart:
            self.autostart.set_enabled(s.launch_at_startup)
        self.store.save(self.config)
        self.change_report = {
            "theme_changed": s.theme != old_theme,
            "proxy_changed": s.global_proxy.to_dict() != old_proxy,
            "shortcuts_changed": s.shortcuts != old_shortcuts,
            "ai_changed": (
                s.ai_provider, s.ai_endpoint, s.ai_model, s.ai_target_language
            ) != old_ai,
            "isolation_changed": s.process_isolation_enabled != old_isolation,
            "updates_changed": s.update_manifest_url != old_update,
            "chromium_changed": (
                s.js_memory_mb, s.keep_background_pages_active
            ) != old_chromium,
            "phase6_changed": (
                s.recovery_enabled, s.recovery_max_retries, s.recovery_interval_seconds,
                s.recovery_prolonged_loading_seconds, s.recovery_window_seconds,
                s.performance_enabled, s.performance_sample_interval_seconds,
                s.performance_history_limit, s.performance_skip_when_idle,
                s.network_diagnostics_timeout_seconds, s.network_diagnostics_cache_seconds,
                s.workspace_scheduler_enabled, s.workspace_scheduler_interval_seconds,
                s.notification_routing_enabled,
            ) != old_phase6,
            "restart_required": (
                s.global_proxy.to_dict() != old_proxy
                or (s.js_memory_mb, s.keep_background_pages_active) != old_chromium
            ),
        }
        self.accept()


FINISHED_DOWNLOAD_STATES = frozenset({
    "DownloadCompleted", "DownloadCancelled", "DownloadInterrupted", "gone",
})
_IMAGE_READ_LIMIT = 25 * 1024 * 1024
_TEXT_READ_LIMIT = 64 * 1024
_TEXT_PREVIEW_SUFFIXES = frozenset({
    ".txt", ".md", ".log", ".csv", ".json", ".xml", ".html", ".htm",
    ".css", ".js", ".ts", ".py", ".ini", ".conf", ".yaml", ".yml", ".toml",
})
_STATUS_COLORS = {
    "DownloadCompleted": "#25d366",
    "DownloadCancelled": "#f15c6d",
    "DownloadInterrupted": "#f15c6d",
    "gone": "#f15c6d",
}


def _format_bytes(value: int) -> str:
    amount = float(max(0, int(value)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{int(amount)} B" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def _pretty_download_state(state: str) -> str:
    labels = {
        "requested": "Requested",
        "DownloadRequested": "Requested",
        "DownloadInProgress": "Downloading",
        "DownloadCompleted": "Completed",
        "DownloadCancelled": "Cancelled",
        "DownloadInterrupted": "Interrupted",
        "gone": "Unavailable",
    }
    return labels.get(state, state.replace("Download", "").strip().title() or state)


def _letter_icon(path: str) -> QIcon:
    """Draw a bounded type tile when no richer preview is available."""
    suffix = Path(path).suffix.lstrip(".").upper()[:4] or "FILE"
    pixmap = QPixmap(128, 128)
    pixmap.fill(QColor("#e9edef"))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QColor("#aab7bf"))
    painter.setBrush(QColor("#ffffff"))
    painter.drawRoundedRect(36, 14, 56, 82, 6, 6)
    painter.setPen(QColor("#54656f"))
    font = painter.font()
    font.setBold(True)
    font.setPointSize(12)
    painter.setFont(font)
    painter.drawText(20, 108, 88, 16, Qt.AlignmentFlag.AlignCenter, suffix)
    painter.end()
    return QIcon(pixmap)


def _text_preview_icon(path: str) -> QIcon:
    """Render the first few text lines as a small file preview tile."""
    file_path = Path(path)
    if file_path.suffix.lower() not in _TEXT_PREVIEW_SUFFIXES:
        return QIcon()
    try:
        if file_path.stat().st_size > _TEXT_READ_LIMIT:
            return QIcon()
        text = file_path.read_text(encoding="utf-8", errors="replace")[:500]
    except OSError:
        return QIcon()
    lines = [line.strip()[:26] for line in text.splitlines() if line.strip()][:6]
    if not lines:
        return QIcon()
    pixmap = QPixmap(128, 128)
    pixmap.fill(QColor("#ffffff"))
    painter = QPainter(pixmap)
    painter.setPen(QColor("#54656f"))
    font = painter.font()
    font.setPointSize(7)
    painter.setFont(font)
    y = 18
    for line in lines:
        painter.drawText(8, y, line)
        y += 16
    painter.end()
    return QIcon(pixmap)


def _download_thumbnail(path: str, provider: QFileIconProvider) -> QIcon:
    """Return a scaled image thumbnail or a themed/type icon for any file."""
    file_path = Path(path)
    stat = None
    try:
        stat = file_path.stat()
    except OSError:
        pass
    icon = QIcon()
    if stat and stat.st_size <= _IMAGE_READ_LIMIT and file_path.is_file():
        try:
            reader = QImageReader(str(file_path))
            if reader.canRead():
                reader.setAutoTransform(True)
                size = reader.size()
                if size.isValid() and (size.width() > 256 or size.height() > 256):
                    scale = min(256 / max(1, size.width()), 256 / max(1, size.height()))
                    reader.setScaledSize(QSize(
                        max(1, int(size.width() * scale)),
                        max(1, int(size.height() * scale)),
                    ))
                image = reader.read()
                if not image.isNull():
                    pixmap = QPixmap.fromImage(image).scaled(
                        QSize(128, 128),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    icon = QIcon(pixmap)
        except (OSError, RuntimeError):
            icon = QIcon()
    if icon.isNull():
        icon = _text_preview_icon(path)
    if icon.isNull():
        icon = provider.icon(QFileInfo(str(file_path)))
    if icon.isNull():
        icon = _letter_icon(path)
    return icon


class DownloadCard(QFrame):
    """A compact file-manager-style card for one download."""

    def __init__(self, item: Any, icon: QIcon, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setObjectName("DownloadCard")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFixedWidth(220)
        self.setMinimumHeight(240)
        self.setToolTip(str(item.path))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(6)

        self.preview = QLabel()
        self.preview.setObjectName("DownloadPreview")
        self.preview.setFixedHeight(128)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setPixmap(icon.pixmap(120, 120))
        layout.addWidget(self.preview)

        self.name = QLabel(str(item.filename) or "Download")
        self.name.setObjectName("DownloadName")
        self.name.setWordWrap(True)
        self.name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name.setMaximumHeight(36)
        layout.addWidget(self.name)

        self.status = QLabel(_pretty_download_state(str(item.state)))
        self.status.setObjectName("DownloadStatus")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        colour = _STATUS_COLORS.get(str(item.state))
        if colour:
            self.status.setStyleSheet(f"color: {colour}; font-weight: 600;")
        layout.addWidget(self.status)

        self.progress = QProgressBar()
        self.progress.setObjectName("DownloadProgress")
        self.progress.setTextVisible(True)
        total = int(getattr(item, "total", 0) or 0)
        received = int(getattr(item, "received", 0) or 0)
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(min(received, total))
            self.progress.setFormat("%p%")
        elif str(item.state) in FINISHED_DOWNLOAD_STATES:
            self.progress.setRange(0, 100)
            self.progress.setValue(100)
            self.progress.setFormat("%p%")
        else:
            self.progress.setRange(0, 0)
            self.progress.setFormat("Downloading…")
        layout.addWidget(self.progress)

        size_text = _format_bytes(received)
        if total:
            size_text = f"{size_text} / {_format_bytes(total)}"
        # `size` is QWidget.size(); never shadow the inherited geometry API.
        self.size_label = QLabel(size_text)
        self.size_label.setObjectName("DownloadMeta")
        self.size_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.size_label)

        location = Path(str(item.directory)).name or str(item.directory)
        self.location = QLabel(location)
        self.location.setObjectName("DownloadMeta")
        self.location.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.location.setWordWrap(True)
        self.location.setMaximumHeight(28)
        self.location.setToolTip(str(item.path))
        layout.addWidget(self.location)
        layout.addStretch(1)


class NotificationCenterDialog(QDialog):
    """Real, bounded history of notifications received by this application."""

    accountRequested = pyqtSignal(str)

    def __init__(
        self,
        service: Any,
        registry: Any,
        parent: QWidget | None = None,
        *,
        on_disable_focus: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.registry = registry
        self.on_disable_focus = on_disable_focus
        self.setWindowTitle("Notification centre")
        self.resize(660, 500)

        self.focus_banner = QFrame()
        self.focus_banner.setObjectName("NotificationStatus")
        self.focus_banner.setFrameShape(QFrame.Shape.NoFrame)
        self.status_label = QLabel()
        self.status_label.setObjectName("Hint")
        self.status_label.setWordWrap(True)
        self.focus_button = QPushButton("Turn off focus mode")
        self.focus_button.setObjectName("AccentButton")
        self.focus_button.clicked.connect(self._disable_focus)
        self.test_button = QPushButton("Test desktop notification")
        self.test_button.setToolTip("Sends one test notification even while Focus mode is on")
        self.test_button.clicked.connect(self._test_notification)
        banner_layout = QHBoxLayout(self.focus_banner)
        banner_layout.setContentsMargins(10, 8, 10, 8)
        banner_layout.setSpacing(8)
        banner_layout.addWidget(self.status_label, 1)
        banner_layout.addWidget(self.focus_button)
        banner_layout.addWidget(self.test_button)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._open_item)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search notification history…")
        self.search.textChanged.connect(self.refresh)
        self.account_filter = QComboBox()
        self.account_filter.addItem("All accounts", "")
        for account in registry.list():
            self.account_filter.addItem(account.name, account.id)
        self.account_filter.currentIndexChanged.connect(lambda _i: self.refresh())
        self.unread_only = QCheckBox("Unread only")
        self.unread_only.stateChanged.connect(lambda _state: self.refresh())

        filters = QHBoxLayout()
        filters.addWidget(self.search, 1)
        filters.addWidget(self.account_filter)
        filters.addWidget(self.unread_only)

        mark = QPushButton("Mark all read")
        mark.clicked.connect(self._mark_read)
        copy = QPushButton("Copy selected text")
        copy.clicked.connect(self._copy_selected)
        clear = QPushButton("Clear history")
        clear.clicked.connect(self._clear)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(mark)
        row.addWidget(copy)
        row.addWidget(clear)
        row.addStretch(1)
        row.addWidget(close)

        note = QLabel(
            "This is the history of notifications received by WhatsDuo, not a "
            "WhatsApp unread-message list. WhatsApp Web does not expose chat state."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")

        layout = QVBoxLayout(self)
        layout.addWidget(self.focus_banner)
        layout.addLayout(filters)
        layout.addWidget(self.list, 1)
        layout.addWidget(note)
        layout.addLayout(row)
        service.historyChanged.connect(self.refresh)
        self.test_button.setVisible(callable(getattr(service, "notify_test", None)))
        self.refresh()

    def _focus_enabled(self) -> bool:
        settings = getattr(
            getattr(getattr(self.service, "store", None), "config", None),
            "settings",
            None,
        )
        return bool(getattr(settings, "focus_mode", False))

    def _update_banner(self) -> None:
        focus = self._focus_enabled()
        if focus:
            self.status_label.setText(
                "Focus mode is ON — desktop notifications and reminders are "
                "suppressed. Suppressed items are still kept in this history."
            )
        else:
            self.status_label.setText(
                "Desktop notifications are enabled unless quiet hours, focus "
                "mode or an account mute applies."
            )
        self.focus_button.setVisible(focus and callable(self.on_disable_focus))

    def _disable_focus(self) -> None:
        if callable(self.on_disable_focus):
            self.on_disable_focus()
        self._update_banner()

    def _test_notification(self) -> None:
        notify_test = getattr(self.service, "notify_test", None)
        if callable(notify_test):
            notify_test()

    def _visible_records(self) -> list[Any]:
        needle = self.search.text().strip().casefold()
        account_id = self.account_filter.currentData() or ""
        unread_only = self.unread_only.isChecked()
        result = []
        for record in self.service.history.records:
            if account_id and record.account_id != account_id:
                continue
            if unread_only and record.read:
                continue
            if needle and needle not in record.title.casefold() and needle not in record.body.casefold():
                continue
            result.append(record)
        return result

    def refresh(self) -> None:
        self._update_banner()
        self.list.clear()
        for record in reversed(self._visible_records()):
            when = dt.datetime.fromtimestamp(record.ts).strftime("%Y-%m-%d %H:%M")
            marker = "" if record.read else "● "
            text = f"{marker}{when}  {record.title}\n    {record.body}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, record.account_id)
            item.setData(Qt.ItemDataRole.UserRole + 1, f"{record.title}\n{record.body}")
            self.list.addItem(item)

    def _mark_read(self) -> None:
        self.service.mark_history_read()
        self.refresh()

    def _clear(self) -> None:
        self.service.clear_history()

    def _copy_selected(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(item.data(Qt.ItemDataRole.UserRole + 1) or ""))

    def _open_item(self, item: QListWidgetItem) -> None:
        account_id = item.data(Qt.ItemDataRole.UserRole)
        if account_id:
            self.accountRequested.emit(str(account_id))


class DownloadsDialog(QDialog):
    """File-manager-style download view with thumbnails and real controls."""

    def __init__(self, manager: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle("Downloads")
        self.resize(860, 560)
        self.setMinimumSize(720, 480)
        self._file_icons = QFileIconProvider()
        self._icon_cache: dict[tuple[str, int, int], QIcon] = {}

        heading = QLabel("Downloads")
        heading.setObjectName("DownloadTitle")
        self.summary = QLabel()
        self.summary.setObjectName("Hint")
        header = QHBoxLayout()
        header.addWidget(heading)
        header.addStretch(1)
        header.addWidget(self.summary)

        self.search = QLineEdit()
        self.search.setObjectName("DownloadSearch")
        self.search.setPlaceholderText("Filter downloads…")
        self.search.textChanged.connect(self.refresh)
        self.filter = QComboBox()
        self.filter.setObjectName("DownloadFilter")
        self.filter.addItem("All downloads", "all")
        self.filter.addItem("Active", "active")
        self.filter.addItem("Finished", "finished")
        self.filter.currentIndexChanged.connect(lambda _i: self.refresh())
        filters = QHBoxLayout()
        filters.addWidget(self.search, 1)
        filters.addWidget(self.filter)

        self.list = QListWidget()
        self.list.setObjectName("DownloadGrid")
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setSpacing(12)
        self.list.setGridSize(QSize(240, 260))
        self.list.itemDoubleClicked.connect(lambda _item: self._open_file())
        self.list.itemSelectionChanged.connect(self._update_actions)

        self.empty = QLabel("No downloads yet")
        self.empty.setObjectName("DownloadEmpty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.hide()

        self.cancel_button = QPushButton("Cancel selected")
        self.cancel_button.clicked.connect(self._cancel)
        self.pause_button = QPushButton("Pause / resume")
        self.pause_button.clicked.connect(self._pause)
        self.clear_button = QPushButton("Clear finished")
        self.clear_button.clicked.connect(self.manager.clear_finished)
        self.open_file_button = QPushButton("Open file")
        self.open_file_button.clicked.connect(self._open_file)
        self.open_folder_button = QPushButton("Open folder")
        self.open_folder_button.clicked.connect(self._open_folder)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(self.cancel_button)
        row.addWidget(self.pause_button)
        row.addWidget(self.clear_button)
        row.addStretch(1)
        row.addWidget(self.open_file_button)
        row.addWidget(self.open_folder_button)
        row.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addLayout(filters)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.empty, 1)
        layout.addLayout(row)
        manager.changed.connect(self.refresh)
        self.refresh()

    def _thumbnail_for(self, path: str) -> QIcon:
        file_path = Path(path)
        key = None
        try:
            stat = file_path.stat()
            key = (str(file_path), stat.st_mtime_ns, stat.st_size)
            if key in self._icon_cache:
                return self._icon_cache[key]
        except OSError:
            pass
        icon = _download_thumbnail(path, self._file_icons)
        if key is not None:
            if len(self._icon_cache) > 100:
                self._icon_cache.clear()
            self._icon_cache[key] = icon
        return icon

    def _visible_items(self) -> list[tuple[int, Any]]:
        needle = self.search.text().strip().casefold()
        mode = self.filter.currentData() or "all"
        result: list[tuple[int, Any]] = []
        for index, item in enumerate(self.manager.items):
            state = str(item.state)
            finished = state in FINISHED_DOWNLOAD_STATES
            if mode == "active" and finished:
                continue
            if mode == "finished" and not finished:
                continue
            haystack = f"{item.filename} {item.path} {_pretty_download_state(state)}".casefold()
            if needle and needle not in haystack:
                continue
            result.append((index, item))
        return result

    def refresh(self) -> None:
        selected = self._selected()
        selected_path = str(selected.path) if selected is not None else ""
        self.list.clear()
        visible = self._visible_items()
        restore_row = None
        for row, (index, item) in enumerate(visible):
            qitem = QListWidgetItem()
            qitem.setData(Qt.ItemDataRole.UserRole, index)
            qitem.setData(Qt.ItemDataRole.UserRole + 1, item.path)
            qitem.setSizeHint(QSize(230, 250))
            self.list.addItem(qitem)
            card = DownloadCard(item, self._thumbnail_for(item.path))
            # Let the QListWidget viewport handle selection/double-click.
            card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.list.setItemWidget(qitem, card)
            if selected_path and item.path == selected_path:
                restore_row = row

        has_items = bool(visible)
        self.list.setVisible(has_items)
        self.empty.setVisible(not has_items)
        if not has_items:
            self.empty.setText(
                "No downloads yet" if not self.manager.items else "No downloads match this filter"
            )
        if has_items:
            if restore_row is not None:
                self.list.setCurrentRow(restore_row)
            elif self.list.currentRow() < 0:
                self.list.setCurrentRow(0)

        total = len(self.manager.items)
        active = sum(1 for i in self.manager.items if i.state not in FINISHED_DOWNLOAD_STATES)
        self.summary.setText(f"{total} item{'s' if total != 1 else ''} · {active} active")
        self._update_actions()

    def _selected(self):
        item = self.list.currentItem()
        if item is None:
            return None
        index = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(index, int) or not 0 <= index < len(self.manager.items):
            return None
        return self.manager.items[index]

    def _update_actions(self) -> None:
        current_row = self.list.currentRow()
        for row in range(self.list.count()):
            card = self.list.itemWidget(self.list.item(row))
            if isinstance(card, DownloadCard):
                card.setProperty("selected", "true" if row == current_row else "false")
                card.style().unpolish(card)
                card.style().polish(card)
        item = self._selected()
        active = item is not None and str(item.state) not in FINISHED_DOWNLOAD_STATES
        self.cancel_button.setEnabled(active)
        self.pause_button.setEnabled(active)
        self.open_file_button.setEnabled(item is not None and Path(str(item.path)).is_file())
        self.open_folder_button.setEnabled(item is not None)
        self.clear_button.setEnabled(
            any(str(i.state) in FINISHED_DOWNLOAD_STATES for i in self.manager.items)
        )

    def _cancel(self) -> None:
        item = self._selected()
        if item:
            self.manager.cancel(item)

    def _pause(self) -> None:
        item = self._selected()
        if item:
            self.manager.toggle_pause(item)

    def _open_file(self) -> None:
        item = self._selected()
        if item and Path(str(item.path)).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(item.path)))

    def _open_folder(self) -> None:
        item = self._selected()
        if item:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(item.directory)))


def show_about(parent: QWidget | None = None) -> None:
    QMessageBox.about(
        parent,
        f"About {APP_NAME}",
        f"<b>{APP_NAME} {__version__}</b><br>"
        "Multi-account Linux messaging workspace.<br><br>"
        "WhatsApp Web is a third-party service; this application does not "
        "access message content outside the web view.<br>"
        "License: MIT · Developed by SamraLabs",
    )
