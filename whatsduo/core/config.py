"""Atomic, permission-safe configuration storage with legacy migration."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from .models import Account, AppConfig, SCHEMA_VERSION
from .reminders import MAX_REMINDERS
from .templates import MAX_TEMPLATES

log = logging.getLogger(__name__)

CONFIG_FILENAME = "config.json"
LEGACY_FILENAME = "accounts.json"


def data_dir() -> Path:
    """XDG data directory for WhatsDuo (also used on non-Linux platforms)."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "WhatsDuo"


def config_dir() -> Path:
    if os.name == "nt":
        return data_dir()
    return Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))


def _secure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            path.chmod(0o700)
        except OSError:
            log.debug("Could not chmod %s", path)


def _write_atomic(path: Path, payload: str) -> None:
    _secure_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        if os.name != "nt":
            try:
                dir_fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


class ConfigStore:
    """Loads/saves :class:`AppConfig`.

    * ``0600`` files and ``0700`` directories on POSIX
    * atomic replace + fsync (no truncated config after a crash)
    * corrupt files are quarantined instead of crashing startup
    * migrates the v1.6.2 ``accounts.json`` list without losing QR sessions
    """

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else data_dir()
        self.path = self.root / CONFIG_FILENAME
        self.legacy_path = self.root / LEGACY_FILENAME
        self.config: AppConfig | None = None

    # -- loading -----------------------------------------------------------
    def load(self) -> AppConfig:
        _secure_dir(self.root)
        if self.path.exists():
            try:
                raw = _read_json(self.path)
            except (OSError, ValueError) as exc:
                log.warning("Config %s is unreadable (%s); starting from defaults", self.path, exc)
                self._quarantine(self.path)
                raw = None
            if isinstance(raw, dict):
                previous_version = raw.get("schema_version", 1)
                self.config = AppConfig.from_dict(raw)
                try:
                    migrated_from = int(previous_version)
                except (TypeError, ValueError):
                    migrated_from = 1
                if migrated_from < SCHEMA_VERSION:
                    log.info(
                        "Migrating config schema v%s -> v%s (additive: templates, reminders)",
                        migrated_from, SCHEMA_VERSION,
                    )
                self.config.schema_version = SCHEMA_VERSION
                self._ensure_session_dirs()
                return self.config

        if self.legacy_path.exists():
            migrated = self._migrate_legacy()
            if migrated is not None:
                self.config = migrated
                self.save(migrated)
                self._ensure_session_dirs()
                return migrated

        self.config = self._default_config()
        self.save(self.config)
        self._ensure_session_dirs()
        return self.config

    def _default_config(self) -> AppConfig:
        # A fresh install starts with ONE account, not two empty ones.
        return AppConfig(accounts=[Account(id="acc-default", name="Personal")])

    def _migrate_legacy(self) -> AppConfig | None:
        try:
            raw = _read_json(self.legacy_path)
        except (OSError, ValueError) as exc:
            log.warning("Legacy config unreadable (%s)", exc)
            return None
        if not isinstance(raw, list):
            return None
        accounts: list[Account] = []
        for item in raw:
            account = Account.from_dict(item)
            if account:
                accounts.append(account)
        if not accounts:
            return None
        log.info("Migrated %d account(s) from %s", len(accounts), self.legacy_path)
        return AppConfig(accounts=accounts)

    def _quarantine(self, path: Path) -> None:
        target = path.with_name(f"{path.name}.corrupt-{int(time.time())}")
        try:
            path.rename(target)
            if os.name != "nt":
                target.chmod(0o600)
        except OSError as exc:
            log.warning("Could not quarantine %s: %s", path, exc)

    # -- saving ------------------------------------------------------------
    def save(self, config: AppConfig | None = None) -> AppConfig:
        cfg = config or self.config
        if cfg is None:
            raise ValueError("No configuration loaded")
        cfg.schema_version = SCHEMA_VERSION
        # Trim in place: NotificationHistory holds a reference to this list.
        limit = max(0, cfg.settings.notification_history_limit)
        if limit == 0:
            cfg.notification_history.clear()
        elif len(cfg.notification_history) > limit:
            del cfg.notification_history[:-limit]
        # Trim in place: TemplateStore / ReminderStore share these lists.
        if len(cfg.templates) > MAX_TEMPLATES:
            del cfg.templates[:-MAX_TEMPLATES]
        if len(cfg.reminders) > MAX_REMINDERS:
            del cfg.reminders[:-MAX_REMINDERS]
        _write_atomic(self.path, json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False))
        self.config = cfg
        self._ensure_session_dirs()
        return cfg

    # -- paths -------------------------------------------------------------
    def session_dir(self, account_id: str) -> Path:
        """Directory holding one account's Chromium profile.

        The v1.6.2 layout (``<data>/<account id>``) is kept on purpose so an
        existing QR login survives the upgrade without moving files.
        """
        from .accounts import safe_account_id  # local import avoids a cycle

        return self.root / safe_account_id(account_id)

    def isolated_session_dir(self, account_id: str) -> Path:
        """Profile directory used only by a Phase 4b worker process.

        Worker profiles are kept under ``<data>/isolated`` so a QtWebEngine
        profile is never open in both the main application and a worker at the
        same time. They require their own QR pairing.
        """
        from .accounts import safe_account_id  # local import avoids a cycle

        return self.root / "isolated" / safe_account_id(account_id)

    def _ensure_session_dirs(self) -> None:
        if not self.config:
            return
        for account in self.config.accounts:
            _secure_dir(self.session_dir(account.id))
            if self.config.settings.process_isolation_enabled:
                _secure_dir(self.isolated_session_dir(account.id))
