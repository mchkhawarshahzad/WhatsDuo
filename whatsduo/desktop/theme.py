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
            hints.colorSchemeChanged.connect(lambda *_: self.apply())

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
        """
