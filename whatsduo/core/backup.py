"""Encrypted, authenticated configuration backups.

The backup contains **WhatsDuo configuration only**: accounts, settings,
templates, local reminders, bounded notification history and the PBKDF2 PIN
verifier. It deliberately does NOT contain Chromium profile directories,
WhatsApp session cookies, downloaded files or any WhatsApp conversation data.
See docs/RESTRICTIONS.md.

Format (all binary, little-endian free)::

    MAGIC (4 bytes) | version (uint16 BE) | header_len (uint32 BE) |
    header JSON (UTF-8) | AES-256-GCM ciphertext

The whole prefix through the header is used as AEAD associated data, so
changing the header (KDF parameters, app id, creation time, etc.) invalidates
the authentication tag. The passphrase is never stored in the file.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import tempfile
import time
from pathlib import Path
from typing import Any

from .. import APP_ID
from .models import SCHEMA_VERSION, AppConfig

MAGIC = b"WDUB"
FORMAT_VERSION = 1
MIN_PASSPHRASE_LENGTH = 12
KDF_ITERATIONS = 600_000
SALT_BYTES = 16
NONCE_BYTES = 12
KEY_BYTES = 32
MAX_HEADER_BYTES = 16 * 1024
MAX_BACKUP_BYTES = 8 * 1024 * 1024
BACKUP_SUFFIX = ".whatsduobak"

HEADER_PREFIX = struct.pack(">4sHI", MAGIC, FORMAT_VERSION, 0)  # length filled per file


class BackupError(Exception):
    """Base class for backup/restore failures."""


class BackupFormatError(BackupError):
    """The file is not a supported, well-formed WhatsDuo backup."""


class BackupAuthenticationError(BackupError):
    """Wrong passphrase, corrupted ciphertext or tampered header."""


class BackupDependencyError(BackupError):
    """The optional cryptography backend is unavailable."""


def _aesgcm_classes() -> tuple[Any, Any]:
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover - depends on installation
        raise BackupDependencyError(
            "The 'cryptography' package is required for encrypted backups"
        ) from exc
    return AESGCM, InvalidTag


def _validate_passphrase(passphrase: str, *, require_length: bool = True) -> None:
    if not isinstance(passphrase, str) or not passphrase:
        raise ValueError("A passphrase is required")
    if require_length and len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(f"Use at least {MIN_PASSPHRASE_LENGTH} characters")


def _derive_key(passphrase: str, salt_hex: str, iterations: int) -> bytes:
    try:
        salt = bytes.fromhex(salt_hex)
    except (TypeError, ValueError) as exc:
        raise BackupFormatError("Invalid KDF salt in backup header") from exc
    if len(salt) != SALT_BYTES or not (1 <= iterations <= 10_000_000):
        raise BackupFormatError("Invalid KDF parameters in backup header")
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, iterations, dklen=KEY_BYTES
    )


def _atomic_write(path: Path, payload: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise BackupError("Refusing to overwrite a symbolic link")
    if path.exists() and path.is_dir():
        raise BackupError("Backup target is a directory")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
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


def create_backup(
    config: AppConfig,
    path: Path | str,
    passphrase: str,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Write an encrypted backup of ``config``; return non-sensitive metadata."""
    _validate_passphrase(passphrase)
    created = time.time() if now is None else float(now)
    if not math.isfinite(created):
        raise ValueError("Invalid creation time")
    payload = {
        "app_id": APP_ID,
        "schema_version": SCHEMA_VERSION,
        "created_at": created,
        "config": config.to_dict(),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, sort_keys=True).encode("utf-8")
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    header = {
        "format": "whatsduo-backup",
        "version": FORMAT_VERSION,
        "app_id": APP_ID,
        "created_at": created,
        "schema_version": SCHEMA_VERSION,
        "kdf": {
            "algorithm": "pbkdf2_hmac_sha256",
            "iterations": KDF_ITERATIONS,
            "salt": salt.hex(),
        },
        "cipher": {"algorithm": "AES-256-GCM", "nonce": nonce.hex()},
    }
    header_bytes = json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(header_bytes) > MAX_HEADER_BYTES:
        raise BackupError("Backup header is too large")
    prefix = MAGIC + struct.pack(">HI", FORMAT_VERSION, len(header_bytes)) + header_bytes
    AESGCM, _ = _aesgcm_classes()
    key = _derive_key(passphrase, salt.hex(), KDF_ITERATIONS)
    ciphertext = AESGCM(key).encrypt(nonce, payload_bytes, prefix)
    data = prefix + ciphertext
    if len(data) > MAX_BACKUP_BYTES:
        raise BackupError("Configuration is too large for a single backup")
    _atomic_write(Path(path), data)
    return {
        "path": str(path),
        "created_at": created,
        "schema_version": SCHEMA_VERSION,
        "kdf_iterations": KDF_ITERATIONS,
        "cipher": "AES-256-GCM",
        "size": len(data),
    }


def _read_file(path: Path) -> bytes:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise BackupError(f"Cannot read backup: {exc}") from exc
    if size > MAX_BACKUP_BYTES:
        raise BackupFormatError("Backup file is too large")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise BackupError(f"Cannot read backup: {exc}") from exc


def _parse_backup(path: Path | str) -> tuple[dict[str, Any], bytes, bytes]:
    raw = _read_file(Path(path))
    if len(raw) < len(HEADER_PREFIX):
        raise BackupFormatError("Backup file is truncated")
    magic, version, header_len = struct.unpack(">4sHI", raw[:10])
    if magic != MAGIC or version != FORMAT_VERSION:
        raise BackupFormatError("Unrecognised backup format or version")
    if not (0 < header_len <= MAX_HEADER_BYTES) or len(raw) < 10 + header_len:
        raise BackupFormatError("Invalid or truncated backup header")
    header_bytes = raw[10 : 10 + header_len]
    prefix = raw[: 10 + header_len]
    ciphertext = raw[10 + header_len :]
    try:
        header = json.loads(header_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupFormatError("Invalid backup header") from exc
    if not isinstance(header, dict):
        raise BackupFormatError("Invalid backup header")
    if header.get("format") != "whatsduo-backup" or header.get("app_id") != APP_ID:
        raise BackupFormatError("Backup was created for a different application")
    if header.get("version") != FORMAT_VERSION:
        raise BackupFormatError("Unsupported backup version")
    kdf = header.get("kdf")
    cipher = header.get("cipher")
    if not isinstance(kdf, dict) or not isinstance(cipher, dict):
        raise BackupFormatError("Backup header is missing crypto parameters")
    if kdf.get("algorithm") != "pbkdf2_hmac_sha256" or cipher.get("algorithm") != "AES-256-GCM":
        raise BackupFormatError("Unsupported backup crypto algorithm")
    try:
        iterations = int(kdf.get("iterations", 0))
        nonce = bytes.fromhex(cipher.get("nonce", ""))
    except (TypeError, ValueError) as exc:
        raise BackupFormatError("Invalid backup crypto parameters") from exc
    if len(nonce) != NONCE_BYTES or not (1 <= iterations <= 10_000_000):
        raise BackupFormatError("Invalid backup crypto parameters")
    try:
        schema_version = int(header.get("schema_version", 0))
    except (TypeError, ValueError) as exc:
        raise BackupFormatError("Invalid backup schema version") from exc
    if not (1 <= schema_version <= SCHEMA_VERSION):
        raise BackupFormatError("Backup was created by a newer WhatsDuo version")
    return header, prefix, ciphertext


def inspect_backup(path: Path | str) -> dict[str, Any]:
    """Return non-sensitive header metadata without asking for a passphrase."""
    header, _prefix, ciphertext = _parse_backup(path)
    return {
        "path": str(path),
        "format": header.get("format"),
        "version": header.get("version"),
        "app_id": header.get("app_id"),
        "created_at": header.get("created_at"),
        "schema_version": header.get("schema_version"),
        "kdf_iterations": header.get("kdf", {}).get("iterations"),
        "cipher": header.get("cipher", {}).get("algorithm"),
        "ciphertext_bytes": len(ciphertext),
    }


def read_backup(path: Path | str, passphrase: str) -> tuple[AppConfig, dict[str, Any]]:
    """Decrypt and validate a backup, returning a fresh :class:`AppConfig`."""
    if not isinstance(passphrase, str) or not passphrase:
        raise BackupAuthenticationError("A passphrase is required")
    header, prefix, ciphertext = _parse_backup(path)
    AESGCM, InvalidTag = _aesgcm_classes()
    key = _derive_key(passphrase, header["kdf"]["salt"], int(header["kdf"]["iterations"]))
    nonce = bytes.fromhex(header["cipher"]["nonce"])
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, prefix)
    except InvalidTag as exc:
        raise BackupAuthenticationError("Wrong passphrase or tampered backup") from exc
    try:
        payload = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupFormatError("Backup payload is not valid JSON") from exc
    if not isinstance(payload, dict) or payload.get("app_id") != APP_ID:
        raise BackupFormatError("Backup payload was created for a different application")
    config_data = payload.get("config")
    if not isinstance(config_data, dict):
        raise BackupFormatError("Backup payload has no configuration")
    config = AppConfig.from_dict(config_data)
    config.schema_version = SCHEMA_VERSION
    metadata = {
        "path": str(path),
        "created_at": payload.get("created_at", header.get("created_at")),
        "schema_version": SCHEMA_VERSION,
        "kdf_iterations": int(header["kdf"]["iterations"]),
        "cipher": header["cipher"]["algorithm"],
        "ciphertext_bytes": len(ciphertext),
    }
    return config, metadata
