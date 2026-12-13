"""Right-side contextual account panel (Phase 4).

The panel renders a privacy-safe :class:`AccountSidebarSnapshot` for the
*selected* account and emits action requests; it never creates, releases or
inspects a Chromium profile, cookies, session storage or page content, so
switching accounts only re-renders labels.

Only controls that already exist elsewhere in the application are offered:
load/unload (non-destructive page freeze), reload, focus, per-account
notification/preview/startup/accent/proxy/permission settings, and shortcuts
into the existing diagnostics, recovery, notification-centre, permission-audit,
performance and workspace views.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

# Pure policy/privacy types live in core so they need no Qt runtime; they are
# re-exported here for existing UI imports.
from ..core.account_sidebar import (  # noqa: F401
    ACTION_DIAGNOSTICS, ACTION_LOAD_TOGGLE, ACTION_NOTIFICATION_HISTORY,
    ACTION_OPEN_CHAT, ACTION_OPEN_SETTINGS, ACTION_PERMISSION_AUDIT,
    ACTION_RECOVERY, ACTION_RELOAD, ACTION_RESOURCES, ACTION_TOGGLE_MUTE,
    ACTION_TOGGLE_PREVIEWS, ACTION_TOGGLE_STARTUP, ACTION_WORKSPACE,
    HEALTH_KINDS, MIN_CONTENT_WIDTH, PAGE_STATE_KINDS,
    RESPONSIVE_BREAKPOINT, SIDEBAR_DEFAULT_WIDTH, SIDEBAR_MAX_WIDTH,
    SIDEBAR_MIN_WIDTH, AccountSidebarSnapshot, format_bytes,
    mask_identifier, permission_summary, profile_health_from_state,
)


class AccountSidebarPanel(QFrame):
    """Contextual right-side panel for the selected account."""

    actionRequested = pyqtSignal(str)
    collapseRequested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AccountSidebar")
        self.setMinimumWidth(SIDEBAR_MIN_WIDTH)
        self.setMaximumWidth(SIDEBAR_MAX_WIDTH)
        self.setAccessibleName("Account details and actions")
        self._section_layouts: dict[int, QVBoxLayout] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # -- header -------------------------------------------------------
        header = QWidget()
        header.setObjectName("AccountSidebarHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 8, 8, 8)
        header_layout.setSpacing(8)

        self.accent_dot = QLabel()
        self.accent_dot.setObjectName("AccountSidebarAccent")
        self.accent_dot.setFixedSize(10, 10)
        self.accent_dot.setAccessibleName("Account colour")
        header_layout.addWidget(self.accent_dot)

        self.title = QLabel("No account selected")
        self.title.setObjectName("AccountSidebarTitle")
        self.title.setAccessibleName("Selected account")
        header_layout.addWidget(self.title, 1)

        self.collapse_button = QPushButton("›")
        self.collapse_button.setObjectName("AccountSidebarCollapse")
        # The real shortcut is filled in by MainWindow from the effective
        # configuration; the static text must never name a different action.
        # Alt+S collapses the top navigation bar — this panel is Alt+Shift+S.
        self.collapse_button.setToolTip("Hide the account panel")
        self.collapse_button.setAccessibleName("Collapse account panel")
        self.collapse_button.setFixedWidth(28)
        self.collapse_button.clicked.connect(self.collapseRequested.emit)
        header_layout.addWidget(self.collapse_button)
        outer.addWidget(header)

        # -- scrollable body ---------------------------------------------
        scroll = QScrollArea()
        scroll.setObjectName("AccountSidebarScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("AccountSidebarBody")
        self._layout = QVBoxLayout(body)
        self._layout.setContentsMargins(10, 8, 10, 12)
        self._layout.setSpacing(8)

        # Overview
        self._overview = self._section("Overview")
        self.overview_rows: dict[str, QLabel] = {}
        for key, label in (
            ("identifier", "Identifier"),
            ("page_state", "Page state"),
            ("health", "Profile health"),
            ("loaded", "Loaded"),
            ("cache", "Cache"),
            ("workspace", "Workspace"),
        ):
            self.overview_rows[key] = self._row(self._overview, label)

        # Controls
        self._controls = self._section("Controls")
        button_row = QWidget()
        button_layout = QHBoxLayout(button_row)
        button_layout.setContentsMargins(0, 0, 0, 0)
        button_layout.setSpacing(6)
        self.load_button = QPushButton("Load account")
        self.load_button.setObjectName("AccountSidebarButton")
        self.load_button.setAccessibleName("Load or unload this account")
        self.load_button.clicked.connect(lambda: self.actionRequested.emit(ACTION_LOAD_TOGGLE))
        button_layout.addWidget(self.load_button)
        self.reload_button = QPushButton("Reload")
        self.reload_button.setObjectName("AccountSidebarButton")
        self.reload_button.setAccessibleName("Reload this account's page")
        self.reload_button.clicked.connect(lambda: self.actionRequested.emit(ACTION_RELOAD))
        button_layout.addWidget(self.reload_button)
        self._add(self._controls, button_row)

        self.open_chat_button = QPushButton("Open chat")
        self.open_chat_button.setObjectName("AccountSidebarButton")
        self.open_chat_button.setToolTip(
            "Focus this account's WhatsApp Web page. Opening an individual chat "
            "happens inside WhatsApp Web — the app cannot select a chat for you."
        )
        self.open_chat_button.setAccessibleName("Focus this account")
        self.open_chat_button.clicked.connect(lambda: self.actionRequested.emit(ACTION_OPEN_CHAT))
        self._add(self._controls, self.open_chat_button)

        self.mute_check = QCheckBox("Desktop notifications")
        self.mute_check.setAccessibleName("Desktop notifications for this account")
        self.mute_check.clicked.connect(lambda: self.actionRequested.emit(ACTION_TOGGLE_MUTE))
        self.startup_check = QCheckBox("Load on startup")
        self.startup_check.setAccessibleName("Load this account at startup")
        self.startup_check.clicked.connect(lambda: self.actionRequested.emit(ACTION_TOGGLE_STARTUP))
        self.previews_check = QCheckBox("Hide notification previews")
        self.previews_check.setAccessibleName("Hide notification previews for this account")
        self.previews_check.clicked.connect(lambda: self.actionRequested.emit(ACTION_TOGGLE_PREVIEWS))
        for check in (self.mute_check, self.startup_check, self.previews_check):
            self._add(self._controls, check)

        self.settings_button = QPushButton("Account settings…")
        self.settings_button.setObjectName("AccountSidebarButton")
        self.settings_button.setToolTip(
            "Sound, accent colour, proxy and permission policy for this account"
        )
        self.settings_button.setAccessibleName("Open account settings")
        self.settings_button.clicked.connect(lambda: self.actionRequested.emit(ACTION_OPEN_SETTINGS))
        self._add(self._controls, self.settings_button)

        # Tools
        self._tools = self._section("Tools")
        self.tool_buttons: dict[str, QPushButton] = {}
        for action, text, tip in (
            (ACTION_DIAGNOSTICS, "Account diagnostics", "Open the Command Center"),
            (ACTION_RECOVERY, "Session recovery", "Open session recovery and reload history"),
            (ACTION_NOTIFICATION_HISTORY, "Notification history", "Open this account's notifications"),
            (ACTION_PERMISSION_AUDIT, "Permission audit", "Review web feature permissions"),
            (ACTION_RESOURCES, "Resource usage", "Open performance and memory sampling"),
            (ACTION_WORKSPACE, "Workspace visibility", "Open workspaces and automation"),
        ):
            button = QPushButton(text)
            button.setObjectName("AccountSidebarTool")
            button.setToolTip(tip)
            button.setAccessibleName(text)
            button.clicked.connect(lambda checked=False, a=action: self.actionRequested.emit(a))
            self._add(self._tools, button)
            self.tool_buttons[action] = button

        self.counts_label = QLabel("")
        self.counts_label.setObjectName("AccountSidebarCounts")
        self.counts_label.setWordWrap(True)
        self._add(self._tools, self.counts_label)

        # The body layout is not a section frame, so add the sections directly.
        self._layout.addWidget(self._overview)
        self._layout.addWidget(self._controls)
        self._layout.addWidget(self._tools)
        self._layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self._snapshot = AccountSidebarSnapshot()
        self.render(self._snapshot)

    # -- construction helpers --------------------------------------------
    def _section(self, title: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("AccountSidebarSection")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)
        heading = QLabel(title)
        heading.setObjectName("AccountSidebarHeading")
        heading.setAccessibleName(f"{title} section")
        layout.addWidget(heading)
        # Remember the inner layout so rows/buttons can be appended later.
        self._section_layouts[id(frame)] = layout
        return frame

    def _add(self, section: QWidget, widget: QWidget) -> None:
        layout = self._section_layouts.get(id(section))
        if layout is not None:
            layout.addWidget(widget)

    def _row(self, section: QWidget, label: str) -> QLabel:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        key = QLabel(label)
        key.setObjectName("AccountSidebarKey")
        value = QLabel("—")
        value.setObjectName("AccountSidebarValue")
        value.setWordWrap(True)
        value.setAccessibleName(label)
        row_layout.addWidget(key)
        row_layout.addWidget(value, 1)
        self._add(section, row)
        return value

    # -- rendering --------------------------------------------------------
    @property
    def snapshot(self) -> AccountSidebarSnapshot:
        return self._snapshot

    def render(self, snapshot: AccountSidebarSnapshot) -> None:
        """Update every field in place; never creates or releases a session."""
        if not isinstance(snapshot, AccountSidebarSnapshot):
            snapshot = AccountSidebarSnapshot()
        self._snapshot = snapshot
        empty = snapshot.empty or not snapshot.account_id

        if empty:
            self.title.setText("No account selected")
            self.accent_dot.setStyleSheet("")
        else:
            self.title.setText(snapshot.display_name or "Account")
            accent = str(snapshot.accent or "#00a884")
            self.accent_dot.setStyleSheet(
                f"background-color: {accent}; border-radius: 5px; border: 1px solid rgba(0,0,0,0.25);"
            )

        self.overview_rows["identifier"].setText("—" if empty else snapshot.identifier)
        self.overview_rows["page_state"].setText("—" if empty else snapshot.page_state)
        self.overview_rows["health"].setText("—" if empty else snapshot.profile_health)
        self.overview_rows["loaded"].setText("—" if empty else ("Yes" if snapshot.loaded else "No"))
        self.overview_rows["cache"].setText("—" if empty else snapshot.cache_size)
        self.overview_rows["workspace"].setText("—" if empty or not snapshot.workspace else snapshot.workspace)

        # Health/page-state colour is driven by dynamic properties so the
        # theme stylesheet can style it without inline colours.
        self.overview_rows["page_state"].setProperty("stateKind", snapshot.page_state_kind)
        self.overview_rows["health"].setProperty("stateKind", snapshot.profile_health_kind)
        for key in ("page_state", "health"):
            widget = self.overview_rows[key]
            widget.style().unpolish(widget)
            widget.style().polish(widget)

        # Controls reflect current state; block signals to avoid action loops.
        for check, value in (
            (self.mute_check, snapshot.notifications_enabled),
            (self.startup_check, snapshot.load_on_startup),
            (self.previews_check, snapshot.hide_previews),
        ):
            check.blockSignals(True)
            check.setChecked(bool(value))
            check.blockSignals(False)

        self.load_button.setText("Unload account" if snapshot.loaded else "Load account")
        self.load_button.setEnabled(not empty)
        self.reload_button.setEnabled(not empty)
        self.open_chat_button.setEnabled(not empty)
        self.settings_button.setEnabled(not empty)
        for check in (self.mute_check, self.startup_check, self.previews_check):
            check.setEnabled(not empty)
        for button in self.tool_buttons.values():
            button.setEnabled(not empty)

        if empty:
            self.counts_label.setText("")
        else:
            extras = []
            if snapshot.has_custom_sound:
                extras.append("custom sound")
            if snapshot.proxy_configured:
                extras.append("proxy set")
            bits = [
                f"{snapshot.notification_count} notification(s)",
                f"{snapshot.recovery_events} recovery event(s)",
            ]
            if extras:
                bits.append(", ".join(extras))
            bits.append(snapshot.permission_summary)
            self.counts_label.setText(" · ".join(bits))

    def set_counts(self, notification_count: int, recovery_events: int) -> None:
        """Refresh only the count line (cheap update on history changes)."""
        from dataclasses import replace as _replace

        self.render(
            _replace(
                self._snapshot,
                notification_count=notification_count,
                recovery_events=recovery_events,
            )
        )
