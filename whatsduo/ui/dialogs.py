"""Settings, account, notification-centre and download dialogs.

Every control in these dialogs writes to the versioned config or invokes a
real callback; there are no placeholder/disabled "coming soon" widgets.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import Qt, QTime, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QKeySequence
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QTabWidget,
    QTimeEdit, QVBoxLayout, QWidget,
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

DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# ``toggle_sidebar`` is kept as the config key for compatibility; the UI is a
# top navigation bar now.
SHORTCUT_LABELS = {"toggle_sidebar": "Toggle navigation bar"}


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
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.store = store
        self.autostart = autostart
        self.on_clear_data = on_clear_data
        self.settings = config.settings
        self.setWindowTitle("WhatsDuo preferences")
        self.setMinimumSize(560, 520)

        tabs = QTabWidget()
        tabs.addTab(self._general_tab(), "General")
        tabs.addTab(self._notifications_tab(), "Notifications")
        tabs.addTab(self._downloads_tab(), "Downloads")
        tabs.addTab(self._security_tab(), "Security")
        tabs.addTab(self._ai_tab(), "AI")
        tabs.addTab(self._shortcuts_tab(), "Shortcuts")
        tabs.addTab(self._network_tab(), "Network")
        tabs.addTab(self._about_tab(), "About")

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
        return widget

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
            "shortcuts. For system-wide hotkeys use the D-Bus service "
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
            "restart_required": s.global_proxy.to_dict() != old_proxy,
        }
        self.accept()


class NotificationCenterDialog(QDialog):
    """Real, bounded history of notifications received by this application."""

    accountRequested = pyqtSignal(str)

    def __init__(self, service: Any, registry: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.registry = registry
        self.setWindowTitle("Notification centre")
        self.resize(620, 460)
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
        row.addStretch()
        row.addWidget(close)

        note = QLabel(
            "This is the history of notifications received by WhatsDuo, not a "
            "WhatsApp unread-message list. WhatsApp Web does not expose chat state."
        )
        note.setWordWrap(True)
        note.setObjectName("Hint")

        layout = QVBoxLayout(self)
        layout.addLayout(filters)
        layout.addWidget(self.list, 1)
        layout.addWidget(note)
        layout.addLayout(row)
        service.historyChanged.connect(self.refresh)
        self.refresh()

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
    def __init__(self, manager: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle("Download manager")
        self.resize(560, 360)
        self.list = QListWidget()
        cancel = QPushButton("Cancel selected")
        cancel.clicked.connect(self._cancel)
        pause = QPushButton("Pause / resume")
        pause.clicked.connect(self._pause)
        clear = QPushButton("Clear finished")
        clear.clicked.connect(self.manager.clear_finished)
        folder = QPushButton("Open folder")
        folder.clicked.connect(self._open_folder)
        row = QHBoxLayout()
        for button in (cancel, pause, clear, folder):
            row.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.list)
        layout.addLayout(row)
        manager.changed.connect(self.refresh)
        self.refresh()

    def _selected(self):
        row = self.list.currentRow()
        return self.manager.items[row] if 0 <= row < len(self.manager.items) else None

    def _cancel(self) -> None:
        item = self._selected()
        if item:
            self.manager.cancel(item)

    def _pause(self) -> None:
        item = self._selected()
        if item:
            self.manager.toggle_pause(item)

    def _open_folder(self) -> None:
        item = self._selected()
        if item:
            QDesktopServices.openUrl(QUrl.fromLocalFile(item.directory))

    def refresh(self) -> None:
        self.list.clear()
        for item in self.manager.items:
            size = f"{item.received}/{item.total} B" if item.total else f"{item.received} B"
            self.list.addItem(f"{item.filename} — {item.state} — {size}\n    {item.path}")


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
