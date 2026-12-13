"""Small versioned, atomic JSON state files for Phase 6 services.

The main ``config.json`` remains the source of truth for accounts and settings.
Phase 6 adds several bounded local documents (workspaces, routing rules,
schedules, recovery history and command usage). They all share this store so
writes are ``0600``, directories are ``0700``, and corrupt/future files are
quarantined instead of crashing startup.
"""

from __future__ import annotations

import copy
import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

from .config import _write_atomic

log = logging.getLogger(__name__)


class StateStoreError(RuntimeError):
    pass


class AtomicStateStore:
    """Versioned JSON document with safe migration and quarantine."""

    def __init__(
        self,
        path: Path,
        *,
        version: int = 1,
        default: dict[str, Any] | None = None,
        migrate: Callable[[dict[str, Any], int], dict[str, Any]] | None = None,
    ) -> None:
        self.path = Path(path)
        self.version = int(version)
        self._default = copy.deepcopy(default or {})
        self._migrate = migrate
        self._future_version = False

    def default_document(self) -> dict[str, Any]:
        document = copy.deepcopy(self._default)
        document["schema_version"] = self.version
        return document

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self.default_document()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Phase 6 state %s is unreadable (%s); using defaults", self.path, exc)
            self._quarantine("corrupt")
            return self.default_document()
        if not isinstance(raw, dict):
            self._quarantine("invalid")
            return self.default_document()
        try:
            found = int(raw.get("schema_version", 0) or 0)
        except (TypeError, ValueError):
            found = 0
        if found > self.version:
            log.warning("Phase 6 state %s is from a newer version (%s > %s)", self.path, found, self.version)
            self._quarantine("future")
            self._future_version = True
            return self.default_document()
        if found < self.version and self._migrate is not None:
            try:
                raw = self._migrate(raw, found)
            except Exception as exc:
                log.warning("Could not migrate %s: %s", self.path, exc)
                self._quarantine("migration")
                return self.default_document()
        if not isinstance(raw, dict):
            self._quarantine("migration-invalid")
            return self.default_document()
        raw["schema_version"] = self.version
        return raw

    def save(self, document: dict[str, Any]) -> None:
        if self._future_version:
            raise StateStoreError(f"Refusing to overwrite newer state file: {self.path}")
        payload = copy.deepcopy(document)
        payload["schema_version"] = self.version
        _write_atomic(self.path, json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True))

    def _quarantine(self, suffix: str) -> None:
        target = self.path.with_name(f"{self.path.name}.{suffix}-{int(time.time())}")
        try:
            self.path.rename(target)
            target.chmod(0o600)
        except OSError as exc:
            log.debug("Could not quarantine %s: %s", self.path, exc)
