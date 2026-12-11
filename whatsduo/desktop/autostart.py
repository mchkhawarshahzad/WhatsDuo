"""Launch-at-startup integration.

Linux: ``$XDG_CONFIG_HOME/autostart/org.whatsduo.WhatsDuo.desktop`` (XDG Autostart spec,
works on GNOME, KDE Plasma, XFCE, …). Windows: HKCU Run key (used by the
legacy Windows build). Enabling/disabling is explicit user action; v1.6.2
silently enabled autostart on first Windows launch.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path

log = logging.getLogger(__name__)

DESKTOP_FILENAME = "org.whatsduo.WhatsDuo.desktop"


def default_exec_command() -> str:
    installed = shutil.which("whatsduo")
    if installed:
        return "whatsduo"
    script = Path(__file__).resolve().parents[2] / "whatsduo.py"
    return f'"{sys.executable}" "{script}"'


class AutostartManager:
    def __init__(self, config_home: Path | None = None, exec_command: str | None = None) -> None:
        if config_home is None:
            if os.name == "nt":
                config_home = Path(os.environ.get("APPDATA", Path.home())) 
            else:
                config_home = Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
        self.config_home = Path(config_home)
        self.exec_command = exec_command or default_exec_command()

    @property
    def path(self) -> Path:
        return self.config_home / "autostart" / DESKTOP_FILENAME

    def desktop_contents(self) -> str:
        return (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Version=1.0\n"
            "Name=WhatsDuo\n"
            "GenericName=Messaging Workspace\n"
            "Comment=Multi-account WhatsApp Web client\n"
            f"Exec={self.exec_command}\n"
            "Icon=whatsduo\n"
            "Terminal=false\n"
            "Categories=Network;InstantMessaging;\n"
            "StartupNotify=false\n"
            "X-GNOME-Autostart-enabled=true\n"
            "X-GNOME-UsesNotifications=true\n"
        )

    def is_enabled(self) -> bool:
        if os.name == "nt":
            return self._windows_registry_value() is not None
        if not self.path.is_file():
            return False
        try:
            return "Hidden=true" not in self.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log.warning("Could not read autostart entry %s: %s", self.path, exc)
            return False

    def set_enabled(self, enabled: bool) -> bool:
        if os.name == "nt":
            return self._set_windows(enabled)
        try:
            if enabled:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(self.desktop_contents(), encoding="utf-8")
                self.path.chmod(0o644)
            else:
                self.path.unlink(missing_ok=True)
            return True
        except OSError as exc:
            log.warning("Could not update autostart entry: %s", exc)
            return False

    # -- Windows backend (used by the legacy build only) -------------------
    @staticmethod
    def _windows_registry_value() -> str | None:
        if os.name != "nt":
            return None
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_READ,
            ) as key:
                return str(winreg.QueryValueEx(key, "WhatsDuo")[0])
        except OSError:
            return None

    def _set_windows(self, enabled: bool) -> bool:
        if os.name != "nt":
            return False
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_ALL_ACCESS,
            ) as key:
                if enabled:
                    winreg.SetValueEx(key, "WhatsDuo", 0, winreg.REG_SZ, self.exec_command)
                else:
                    try:
                        winreg.DeleteValue(key, "WhatsDuo")
                    except FileNotFoundError:
                        pass
            return True
        except OSError as exc:
            log.warning("Could not update Windows autostart: %s", exc)
            return False
