"""Application icon lookup with freedesktop theme fallback."""

from __future__ import annotations

import os
from pathlib import Path

from PyQt6.QtGui import QIcon


def app_icon() -> QIcon:
    source_svg = Path(__file__).resolve().parents[2] / "whatsduo.svg"
    candidates = [
        Path("/usr/share/icons/hicolor/scalable/apps/whatsduo.svg"),
        Path("/usr/share/icons/hicolor/scalable/apps/org.whatsduo.WhatsDuo.svg"),
        Path("/usr/share/pixmaps/whatsduo.png"),
        source_svg,
    ]
    xdg_data = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for base in xdg_data:
        candidates.append(Path(base) / "icons/hicolor/scalable/apps/whatsduo.svg")
    for path in candidates:
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon.fromTheme("internet-chat", QIcon.fromTheme("im-whatsapp"))
