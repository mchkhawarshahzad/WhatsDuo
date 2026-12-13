"""System light/dark theme integration with a small token-based stylesheet.

No animations, no QML, no extra dependencies. ``QStyleHints.colorScheme`` is
available on Qt 6.5+; older builds fall back to the palette's window colour.
"""

from __future__ import annotations

import logging
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication

from ..core.signed_packages import validate_theme_tokens

log = logging.getLogger(__name__)

DARK: dict[str, str] = {
    "bg": "#111b21",
    "surface": "#202c33",
    "surface_alt": "#182229",
    "border": "#2a3942",
    "text": "#e9edef",
    "muted": "#8696a0",
    "accent": "#00a884",
    "accent_text": "#111b21",
    "danger": "#f15c6d",
    "info": "#53bdeb",
    "web_bg": "#0b141a",
}
LIGHT: dict[str, str] = {
    "bg": "#f0f2f5",
    "surface": "#ffffff",
    "surface_alt": "#e9edef",
    "border": "#d1d7db",
    "text": "#111b21",
    "muted": "#667781",
    "accent": "#008069",
    "accent_text": "#ffffff",
    "danger": "#c4314b",
    "info": "#027eb5",
    "web_bg": "#ffffff",
}


class ThemeManager(QObject):
    """Applies the selected theme and follows the desktop colour scheme."""

    changed = pyqtSignal(dict)

    def __init__(self, settings: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.tokens = dict(DARK)
        hints = QApplication.styleHints() if QApplication.instance() else None
        if hints is not None and hasattr(hints, "colorSchemeChanged"):
            # QStyleHints is application-wide and can outlive this QObject. A
            # bound slot is disconnected automatically when the manager dies;
            # a lambda would keep calling apply() on deleted C++ state.
            hints.colorSchemeChanged.connect(self._on_color_scheme_changed)

    def _on_color_scheme_changed(self, *_args: Any) -> None:
        self.apply()

    def system_is_dark(self) -> bool:
        app = QApplication.instance()
        if app is None:
            return True
        hints = app.styleHints()
        scheme = getattr(hints, "colorScheme", None)
        if scheme is not None:
            # Qt.ColorScheme.Light == 1, Dark == 2 in Qt 6.5+
            try:
                return int(scheme) != 1
            except (TypeError, ValueError):
                pass
        window = app.palette().color(QPalette.ColorRole.Window)
        return window.lightness() < 128

    def resolve(self) -> dict[str, str]:
        mode = getattr(self.settings, "theme", "system")
        if mode == "light":
            return dict(LIGHT)
        if mode == "dark":
            return dict(DARK)
        return dict(DARK if self.system_is_dark() else LIGHT)

    def apply(self) -> dict[str, str]:
        self.tokens = self.resolve()
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(self.stylesheet(self.tokens))
        self.changed.emit(dict(self.tokens))
        return dict(self.tokens)

    def apply_custom(self, tokens: dict[str, str]) -> dict[str, str]:
        """Overlay bounded tokens from a verified signed theme package.

        The overlay is runtime-only: ``apply()`` restores the built-in
        system/light/dark theme. The plugin store persists which signed theme
        is active; no plugin-supplied CSS or executable code is accepted.
        """
        clean = validate_theme_tokens(tokens)
        self.tokens = self.resolve()
        self.tokens.update(clean)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(self.stylesheet(self.tokens))
        self.changed.emit(dict(self.tokens))
        return dict(self.tokens)

    @staticmethod
    def stylesheet(t: dict[str, str]) -> str:
        return f"""
        QMainWindow, QDialog {{ background-color: {t['bg']}; color: {t['text']}; }}
        QWidget {{ color: {t['text']}; }}
        QWidget#TopNavbar {{ background-color: {t['surface_alt']}; border-bottom: 1px solid {t['border']}; }}
        QWidget#NavbarHeader {{ background-color: {t['surface_alt']}; }}
        QWidget#AccountBar {{ background-color: {t['bg']}; border-top: 1px solid {t['border']}; }}
        QWidget#AccountSidebar {{ background-color: {t['surface']}; border-left: 1px solid {t['border']}; }}
        QWidget#AccountSidebarHeader {{ background-color: {t['surface_alt']}; border-bottom: 1px solid {t['border']}; }}
        QLabel#AccountSidebarTitle {{ color: {t['text']}; font-size: 14px; font-weight: 700; }}
        QLabel#AccountSidebarAccent {{ background-color: {t['accent']}; border-radius: 5px; }}
        QPushButton#AccountSidebarCollapse {{
            color: {t['text']}; background-color: {t['surface']}; border: 1px solid {t['border']};
            border-radius: 4px; font-weight: 700; padding: 2px 6px;
        }}
        QPushButton#AccountSidebarCollapse:hover {{ border-color: {t['accent']}; color: {t['accent']}; }}
        QScrollArea#AccountSidebarScroll {{ background: transparent; border: none; }}
        QWidget#AccountSidebarBody {{ background: transparent; }}
        QFrame#AccountSidebarSection {{
            background-color: {t['surface_alt']}; border: 1px solid {t['border']};
            border-radius: 8px;
        }}
        QLabel#AccountSidebarHeading {{
            color: {t['accent']}; font-size: 11px; font-weight: 700;
            text-transform: uppercase; letter-spacing: 1px;
        }}
        QLabel#AccountSidebarKey {{ color: {t['muted']}; font-size: 11px; }}
        QLabel#AccountSidebarValue {{ color: {t['text']}; font-size: 12px; font-weight: 600; }}
        QLabel#AccountSidebarValue[stateKind="ok"] {{ color: {t['accent']}; }}
        QLabel#AccountSidebarValue[stateKind="warn"] {{ color: #e9b949; }}
        QLabel#AccountSidebarValue[stateKind="error"] {{ color: {t['danger']}; }}
        QLabel#AccountSidebarCounts {{ color: {t['muted']}; font-size: 11px; }}
        QPushButton#AccountSidebarButton, QPushButton#AccountSidebarTool {{
            color: {t['text']}; background-color: {t['surface']}; border: 1px solid {t['border']};
            border-radius: 6px; padding: 6px 8px; text-align: left; font-weight: 600;
        }}
        QPushButton#AccountSidebarButton:hover, QPushButton#AccountSidebarTool:hover {{
            border-color: {t['accent']}; background-color: {t['surface']};
        }}
        QPushButton#AccountSidebarTool {{ font-weight: 500; color: {t['accent']}; }}
        QCheckBox#AccountSidebarCheck {{ color: {t['text']}; }}
        QSplitter::handle {{ background-color: {t['border']}; width: 1px; }}
        QWidget#PluginPanelRow {{ background-color: {t['surface']}; border-top: 1px solid {t['border']}; }}
        QScrollArea#AccountScroll {{ background: transparent; border: none; }}
        QWidget#AccountScrollContent {{ background: transparent; }}
        QMenuBar {{ background-color: transparent; color: {t['text']}; }}
        QMenuBar::item {{ background: transparent; padding: 6px 10px; }}
        QMenuBar::item:selected {{ background: {t['surface']}; border-radius: 4px; }}
        QMenu {{ background-color: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; }}
        QMenu::item {{ padding: 6px 22px; }}
        QMenu::item:selected {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
        #Brand {{ color: {t['accent']}; font-size: 16px; font-weight: bold; padding: 0 6px; }}
        #Hint {{ color: {t['muted']}; font-size: 11px; }}
        #StatusLabel {{ color: {t['muted']}; font-size: 11px; }}
        QPushButton#AccountButton {{
            color: {t['text']}; background-color: {t['surface']}; border: 1px solid {t['border']};
            border-radius: 6px; padding: 6px 10px; text-align: center; font-weight: 600;
        }}
        QPushButton#AccountButton:hover {{ background-color: {t['surface_alt']}; }}
        QPushButton#AccountButton:checked {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
        QPushButton#SideButton, QPushButton#NavButton {{
            color: {t['text']}; background-color: {t['surface']}; border: 1px solid {t['border']};
            border-radius: 6px; padding: 7px;
        }}
        QPushButton#SideButton:hover, QPushButton#NavButton:hover {{ border-color: {t['accent']}; }}
        QPushButton#AccentButton {{
            color: {t['accent']}; background-color: transparent; border: 1px dashed {t['accent']};
            border-radius: 6px; padding: 6px 10px; font-weight: bold;
        }}
        QPushButton#AccentButton:hover {{ background-color: {t['surface_alt']}; }}
        QPushButton#EdgeButton {{
            background-color: {t['surface']}; color: {t['accent']}; border: 1px solid {t['border']};
            border-radius: 6px; font-weight: bold; font-size: 14px;
        }}
        QPushButton#EdgeButton:hover {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
        QLabel#Placeholder {{ color: {t['muted']}; font-size: 14px; }}
        QListWidget, QLineEdit, QComboBox, QSpinBox, QKeySequenceEdit, QPlainTextEdit {{
            background-color: {t['surface']}; color: {t['text']};
            border: 1px solid {t['border']}; border-radius: 4px; padding: 4px;
        }}
        QListWidget::item:selected {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
        QFrame#NotificationStatus {{ background-color: {t['surface_alt']}; border: 1px solid {t['border']}; border-radius: 8px; }}
        QFrame#NotificationStatus QLabel {{ color: {t['muted']}; }}
        QListWidget#DownloadGrid {{ background: transparent; border: none; padding: 4px; }}
        QListWidget#DownloadGrid::item {{ background: transparent; border: none; margin: 2px; }}
        QListWidget#DownloadGrid::item:selected {{ background: transparent; }}
        QWidget#DownloadCard {{ background-color: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}
        QWidget#DownloadCard:hover {{ border-color: {t['accent']}; }}
        QWidget#DownloadCard[selected="true"] {{ background-color: {t['surface_alt']}; border: 2px solid {t['accent']}; }}
        QLabel#DownloadTitle {{ color: {t['accent']}; font-size: 18px; font-weight: bold; }}
        QLabel#DownloadPreview {{ background-color: {t['surface_alt']}; border-radius: 8px; }}
        QLabel#DownloadName {{ font-weight: 600; }}
        QLabel#DownloadMeta {{ color: {t['muted']}; font-size: 11px; }}
        QLabel#DownloadEmpty {{ color: {t['muted']}; font-size: 14px; }}
        QProgressBar {{ background-color: {t['surface_alt']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px; text-align: center; min-height: 14px; }}
        QProgressBar::chunk {{ background-color: {t['accent']}; border-radius: 5px; }}
        QLineEdit#DownloadSearch, QComboBox#DownloadFilter {{ background-color: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px; padding: 6px; }}
        QTabWidget::pane {{ border: 1px solid {t['border']}; }}
        QTabBar::tab {{ background: {t['surface']}; color: {t['text']}; padding: 6px 10px; }}
        QTabBar::tab:selected {{ background: {t['surface_alt']}; }}
        QCheckBox, QRadioButton {{ color: {t['text']}; }}
        QToolTip {{ background-color: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; }}
        QDialog#Phase6Dialog, QDialog#Phase6Palette {{ background-color: {t['bg']}; }}
        QDialog#Phase6Dialog QPushButton, QDialog#Phase6Palette QPushButton {{
            color: {t['text']}; background-color: {t['surface']}; border: 1px solid {t['border']};
            border-radius: 6px; padding: 6px 10px; font-weight: 600;
        }}
        QDialog#Phase6Dialog QPushButton:hover, QDialog#Phase6Palette QPushButton:hover {{ border-color: {t['accent']}; }}
        QFrame#Phase6Card {{ background-color: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}
        QFrame#Phase6Empty {{ background-color: {t['surface_alt']}; border: 1px dashed {t['border']}; border-radius: 10px; }}
        QLabel#Phase6Heading {{ color: {t['text']}; font-size: 15px; font-weight: 700; }}
        QLabel#Phase6Muted, QLabel#Hint {{ color: {t['muted']}; font-size: 11px; }}
        QLabel#Phase6Metric {{ color: {t['text']}; font-weight: 600; }}
        QLabel#Phase6Status {{ color: {t['muted']}; background-color: {t['surface_alt']}; border: 1px solid {t['border']}; border-radius: 10px; padding: 3px 9px; }}
        QLabel#Phase6Status[phase6State="ok"] {{ color: {t['accent']}; border-color: {t['accent']}; }}
        QLabel#Phase6Status[phase6State="warn"] {{ color: #e9b949; border-color: #e9b949; }}
        QLabel#Phase6Status[phase6State="error"] {{ color: {t['danger']}; border-color: {t['danger']}; }}
        QLabel#Phase6Status[phase6State="info"] {{ color: {t['info']}; border-color: {t['info']}; }}
        QLineEdit#Phase6Search {{ font-size: 14px; padding: 9px; border-radius: 7px; }}
        QListWidget#Phase6List {{ background-color: {t['surface_alt']}; border: 1px solid {t['border']}; border-radius: 7px; padding: 5px; }}
        QListWidget#Phase6List::item {{ padding: 6px; border-radius: 5px; }}
        QListWidget#Phase6List::item:selected {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
        QListWidget#Phase6List::item:disabled {{ color: {t['muted']}; font-size: 10px; font-weight: 700; letter-spacing: 1px; }}
        QTableWidget#Phase6Table, QPlainTextEdit {{ background-color: {t['surface_alt']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 7px; gridline-color: {t['border']}; }}
        QTableWidget#Phase6Table::item {{ padding: 5px; }}
        QTableWidget#Phase6Table::item:selected {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
        QHeaderView::section {{ background-color: {t['surface']}; color: {t['muted']}; border: 0; border-bottom: 1px solid {t['border']}; padding: 6px; font-weight: 600; }}
        QGroupBox {{ color: {t['muted']}; border: 1px solid {t['border']}; border-radius: 7px; margin-top: 9px; padding-top: 8px; }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; }}
        """
