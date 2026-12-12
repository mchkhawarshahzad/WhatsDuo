"""Versioned local store and capability-gated runtime for declarative packages.

No plugin code is executed. Every installed package is re-verified from its
signed ZIP before its data is used, so tampering after installation cannot
bypass the signature, API-version, app-version or permission checks. Plugin
data is plain JSON and the runtime only exposes bounded, allowlisted data.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from .models import SAFE_ID
from .signing import version_tuple
from .signed_packages import (
    MAX_PACKAGE_BYTES,
    PackageError,
    SignatureError,
    load_signed_package,
    validate_permissions,
)

log = logging.getLogger(__name__)

ECOSYSTEM_SCHEMA_VERSION = 1
ECOSYSTEM_FILENAME = "plugins.json"
LIFECYCLE_EVENTS = frozenset({"enable", "disable", "notification", "panel"})


def _write_private_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".plugins-", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


@dataclass
class PluginRecord:
    id: str
    name: str
    version: str
    kind: str
    permissions: tuple[str, ...]
    key_id: str
    description: str = ""
    author: str = ""
    enabled: bool = False
    granted_permissions: tuple[str, ...] = ()

    @classmethod
    def from_package(cls, package: Any) -> "PluginRecord":
        manifest = package.manifest
        return cls(
            id=manifest.id,
            name=manifest.name,
            version=manifest.version,
            kind=manifest.kind,
            permissions=manifest.permissions,
            key_id=manifest.key_id,
            description=manifest.description,
            author=manifest.author,
        )

    @classmethod
    def from_dict(cls, data: Any) -> "PluginRecord | None":
        if not isinstance(data, dict):
            return None
        try:
            plugin_id = str(data.get("id", ""))[:64]
            if not SAFE_ID.fullmatch(plugin_id):
                return None
            version = str(data.get("version", ""))[:32]
            version_tuple(version)
            kind = str(data.get("kind", ""))[:16]
            if kind not in ("panel", "theme"):
                return None
            permissions = validate_permissions(data.get("permissions"))
            granted = validate_permissions(data.get("granted_permissions", []))
            if not set(granted).issubset(permissions):
                granted = tuple(p for p in granted if p in permissions)
            return cls(
                id=plugin_id,
                name=str(data.get("name", ""))[:80],
                version=version,
                kind=kind,
                permissions=permissions,
                key_id=str(data.get("key_id", ""))[:64],
                description=str(data.get("description", ""))[:300],
                author=str(data.get("author", ""))[:80],
                enabled=bool(data.get("enabled", False)),
                granted_permissions=granted,
            )
        except (TypeError, ValueError):
            return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "kind": self.kind,
            "permissions": list(self.permissions),
            "key_id": self.key_id,
            "description": self.description,
            "author": self.author,
            "enabled": self.enabled,
            "granted_permissions": list(self.granted_permissions),
        }


class PluginStore:
    """Atomic local metadata plus copied, signed package files."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.directory = self.root / "plugins"
        self.path = self.root / ECOSYSTEM_FILENAME
        self.records: dict[str, PluginRecord] = {}
        self.active_theme_id: str | None = None
        self.load()

    def load(self) -> None:
        self.records = {}
        self.active_theme_id = None
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Plugin registry is unreadable (%s); quarantining", exc)
            try:
                self.path.rename(self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}"))
            except OSError:
                pass
            return
        if not isinstance(data, dict) or data.get("schema_version") != ECOSYSTEM_SCHEMA_VERSION:
            log.warning("Unsupported plugin registry schema; starting empty")
            return
        raw_records = data.get("installed")
        if isinstance(raw_records, list):
            for item in raw_records[:100]:
                record = PluginRecord.from_dict(item)
                if record:
                    self.records[record.id] = record
        theme_id = data.get("active_theme_id")
        if isinstance(theme_id, str) and SAFE_ID.fullmatch(theme_id):
            self.active_theme_id = theme_id if theme_id in self.records else None

    def save(self) -> None:
        _write_private_json(self.path, {
            "schema_version": ECOSYSTEM_SCHEMA_VERSION,
            "active_theme_id": self.active_theme_id,
            "installed": [record.to_dict() for record in self.records.values()],
        })

    def package_path(self, plugin_id: str) -> Path:
        if not SAFE_ID.fullmatch(plugin_id):
            raise PackageError("Invalid plugin id")
        return self.directory / f"{plugin_id}.wdplugin"

    def install(
        self,
        source: Path | bytes,
        trusted_keys: Mapping[str, str],
        app_version: str,
    ) -> PluginRecord:
        if isinstance(source, bytes):
            raw = source
        else:
            try:
                path = Path(source)
                if path.stat().st_size > MAX_PACKAGE_BYTES:
                    raise PackageError("Signed package is too large")
                raw = path.read_bytes()
            except OSError as exc:
                raise PackageError(f"Cannot read signed package: {exc}") from exc
        try:
            package = load_signed_package(raw, trusted_keys, app_version)
        except SignatureError as exc:
            raise PackageError(f"Signed package rejected: {exc}") from exc
        plugin_id = package.manifest.id
        if plugin_id in self.records:
            raise PackageError(f"Plugin {plugin_id!r} is already installed")
        self.directory.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            self.directory.chmod(0o700)
        target = self.package_path(plugin_id)
        if target.is_symlink():
            raise PackageError("Refusing to overwrite a symlinked plugin package")
        target.write_bytes(raw)
        if os.name != "nt":
            target.chmod(0o600)
        record = PluginRecord.from_package(package)
        self.records[plugin_id] = record
        self.save()
        return record

    def remove(self, plugin_id: str) -> bool:
        record = self.records.pop(plugin_id, None)
        if record is None:
            return False
        path = self.package_path(plugin_id)
        try:
            if path.is_symlink():
                path.unlink()
            elif path.exists():
                path.unlink()
        except OSError as exc:
            log.warning("Could not remove package file %s: %s", path, exc)
        if self.active_theme_id == plugin_id:
            self.active_theme_id = None
        self.save()
        return True

    def enable(self, plugin_id: str, granted: Iterable[str]) -> PluginRecord:
        record = self.records.get(plugin_id)
        if record is None:
            raise KeyError(plugin_id)
        granted_tuple = validate_permissions(list(granted))
        if not set(record.permissions).issubset(granted_tuple):
            raise PermissionError("All declared plugin permissions must be explicitly granted")
        record.enabled = True
        record.granted_permissions = granted_tuple
        self.save()
        return record

    def disable(self, plugin_id: str) -> PluginRecord:
        record = self.records.get(plugin_id)
        if record is None:
            raise KeyError(plugin_id)
        record.enabled = False
        record.granted_permissions = ()
        if self.active_theme_id == plugin_id:
            self.active_theme_id = None
        self.save()
        return record

    def set_active_theme(self, plugin_id: str) -> PluginRecord:
        record = self.records.get(plugin_id)
        if record is None or record.kind != "theme" or not record.enabled:
            raise PackageError("Theme must be installed, enabled and permission-granted")
        if "theme.tokens" not in record.granted_permissions:
            raise PermissionError("Theme token permission was not granted")
        self.active_theme_id = plugin_id
        self.save()
        return record

    def clear_theme(self) -> None:
        self.active_theme_id = None
        self.save()


class PluginManager:
    """Re-verifying, declarative plugin runtime used by the Qt layer."""

    def __init__(
        self,
        root: Path,
        trusted_keys: Mapping[str, str],
        app_version: str,
    ) -> None:
        self.store = PluginStore(root)
        self.trusted_keys = dict(trusted_keys)
        self.app_version = app_version

    def _verified(self, record: PluginRecord) -> Any | None:
        path = self.store.package_path(record.id)
        try:
            return load_signed_package(path, self.trusted_keys, self.app_version)
        except (PackageError, SignatureError, OSError) as exc:
            log.warning("Ignoring invalid plugin %s: %s", record.id, exc)
            return None

    def install(self, source: Path | bytes) -> PluginRecord:
        return self.store.install(source, self.trusted_keys, self.app_version)

    def install_bundled_examples(self, packages: Iterable[bytes]) -> list[PluginRecord]:
        installed: list[PluginRecord] = []
        for raw in packages:
            package = load_signed_package(raw, self.trusted_keys, self.app_version)
            if package.manifest.id in self.store.records:
                continue
            installed.append(self.store.install(raw, self.trusted_keys, self.app_version))
        return installed

    def records(self) -> list[PluginRecord]:
        return list(self.store.records.values())

    def enable(self, plugin_id: str, granted: Iterable[str]) -> PluginRecord:
        return self.store.enable(plugin_id, granted)

    def disable(self, plugin_id: str) -> PluginRecord:
        return self.store.disable(plugin_id)

    def remove(self, plugin_id: str) -> bool:
        return self.store.remove(plugin_id)

    def panels(self) -> list[dict[str, str]]:
        panels: list[dict[str, str]] = []
        for record in self.store.records.values():
            if not record.enabled or record.kind != "panel":
                continue
            if "ui.panel" not in record.granted_permissions:
                continue
            package = self._verified(record)
            if package is None:
                continue
            panels.append({
                "id": record.id,
                "title": str(package.content["title"]),
                "text": str(package.content["text"]),
            })
        return panels

    def active_theme_tokens(self) -> dict[str, str] | None:
        plugin_id = self.store.active_theme_id
        if not plugin_id:
            return None
        record = self.store.records.get(plugin_id)
        if record is None or not record.enabled or "theme.tokens" not in record.granted_permissions:
            return None
        package = self._verified(record)
        if package is None:
            return None
        return dict(package.content)

    def set_active_theme(self, plugin_id: str) -> dict[str, str]:
        self.store.set_active_theme(plugin_id)
        tokens = self.active_theme_tokens()
        if tokens is None:
            raise PackageError("Signed theme could not be verified")
        return tokens

    def clear_theme(self) -> None:
        self.store.clear_theme()

    def notification_listeners(self) -> tuple[str, ...]:
        return tuple(
            record.id for record in self.store.records.values()
            if record.enabled and "notifications.count" in record.granted_permissions
        )

    def dispatch(self, event: str, payload: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """Capability-gated lifecycle hook; never receives chat/session objects."""
        if event not in LIFECYCLE_EVENTS:
            raise ValueError(f"Unsupported lifecycle event: {event!r}")
        data = dict(payload or {})
        if event == "notification":
            if set(data) != {"count"} or not isinstance(data.get("count"), int):
                raise ValueError("Notification hook accepts only an integer count")
            return [
                {"plugin_id": plugin_id, "event": event, "count": max(0, data["count"])}
                for plugin_id in self.notification_listeners()
            ]
        if event == "panel":
            return [
                {"plugin_id": panel["id"], "event": event, "panel": panel}
                for panel in self.panels()
            ]
        record_id = data.get("plugin_id")
        if not isinstance(record_id, str) or record_id not in self.store.records:
            return []
        return [{
            "plugin_id": record_id,
            "event": event,
            "enabled": self.store.records[record_id].enabled,
        }]


def decode_bundled_package(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"), validate=True)
