"""Account-specific notification sounds.

Uses QtMultimedia's ``QSoundEffect`` (ships with PyQt6) and falls back to a
system player via ``QProcess.startDetached``. No new Python dependency.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QUrl

log = logging.getLogger(__name__)

try:
    from PyQt6.QtMultimedia import QSoundEffect
except ImportError:  # pragma: no cover - depends on the Qt build
    QSoundEffect = None  # type: ignore[assignment]

PLAYERS = ("canberra-gtk-play", "paplay", "pw-play", "aplay", "ffplay")


class SoundPlayer(QObject):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._effect = QSoundEffect(self) if QSoundEffect else None
        self._last_path: str = ""

    def play(self, path: str) -> bool:
        """Play ``path``; returns False when no usable backend exists."""
        if not path:
            return False
        file_path = Path(os.path.expanduser(path))
        if not file_path.is_file():
            log.debug("Notification sound not found: %s", file_path)
            return False
        self._last_path = str(file_path)
        if self._effect is not None:
            try:
                self._effect.setSource(QUrl.fromLocalFile(str(file_path)))
                self._effect.setVolume(0.8)
                self._effect.play()
                return True
            except Exception as exc:  # audio backend may be unavailable
                log.debug("QSoundEffect failed (%s), falling back to a player", exc)
        for player in PLAYERS:
            executable = shutil.which(player)
            if not executable:
                continue
            args = ["-f", str(file_path)] if player == "canberra-gtk-play" else [str(file_path)]
            if player == "ffplay":
                args = ["-nodisp", "-autoexit", "-loglevel", "quiet", str(file_path)]
            if QProcess.startDetached(executable, args):
                return True
        return False

    @property
    def last_path(self) -> str:
        return self._last_path
