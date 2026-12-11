import json
import os
import stat
import struct

import pytest

from whatsduo import APP_ID
from whatsduo.core.backup import (
    BACKUP_SUFFIX, FORMAT_VERSION, MAGIC, MIN_PASSPHRASE_LENGTH,
    BackupAuthenticationError, BackupError, BackupFormatError, create_backup,
    inspect_backup, read_backup,
)
from whatsduo.core.models import Account, AppConfig, AppSettings, NotificationRecord
from whatsduo.core.reminders import Reminder
from whatsduo.core.templates import MessageTemplate

PASSPHRASE = "correct horse battery staple"


def _sample_config() -> AppConfig:
    return AppConfig(
        accounts=[Account("acc-1", "Personal"), Account("acc-2", "Work Support")],
        settings=AppSettings.from_dict({"theme": "dark", "notification_history_limit": 17}),
        notification_history=[NotificationRecord("acc-1", "Alice", "Invoice ready", 1.0)],
        templates=[MessageTemplate("t1", "Greeting", "Sensitive template body", 2.0)],
        reminders=[Reminder("r1", "acc-2", "Check support", 3.0, note="Secret note")],
        pin={"salt": "00", "hash": "11", "iterations": 1000},
    )


def test_backup_roundtrip_is_encrypted_and_atomic(tmp_path):
    config = _sample_config()
    path = tmp_path / "backup.whatsduobak"
    meta = create_backup(config, path, PASSPHRASE, now=123456.0)
    assert path.is_file()
    assert meta["cipher"] == "AES-256-GCM"
    assert meta["schema_version"] == config.schema_version
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    raw = path.read_bytes()
    assert raw.startswith(MAGIC)
    for secret_text in (b"Personal", b"Work Support", b"Invoice ready", b"Sensitive template body", b"Secret note", PASSPHRASE.encode()):
        assert secret_text not in raw

    info = inspect_backup(path)
    assert info["app_id"] == APP_ID
    assert info["version"] == FORMAT_VERSION
    assert info["created_at"] == 123456.0
    assert info["cipher"] == "AES-256-GCM"
    assert info["ciphertext_bytes"] > 0

    restored, read_meta = read_backup(path, PASSPHRASE)
    assert restored.to_dict() == config.to_dict()
    assert restored.settings.telemetry_enabled is False
    assert read_meta["kdf_iterations"] == meta["kdf_iterations"]
    assert read_meta["ciphertext_bytes"] == info["ciphertext_bytes"]


def test_wrong_passphrase_and_tampering_are_rejected(tmp_path):
    config = _sample_config()
    path = tmp_path / "backup.whatsduobak"
    create_backup(config, path, PASSPHRASE, now=1.0)
    raw = path.read_bytes()

    with pytest.raises(BackupAuthenticationError):
        read_backup(path, "wrong passphrase")

    # Change a digit in a JSON number: the header stays syntactically valid,
    # but the AEAD associated data changes and authentication must fail.
    marker = b'"created_at":1.0'
    marker_index = raw.find(marker)
    assert marker_index != -1
    digit_index = marker_index + len(b'"created_at":')
    tampered_header = bytearray(raw)
    tampered_header[digit_index] = ord("2")
    (tmp_path / "header.whatsduobak").write_bytes(tampered_header)
    with pytest.raises(BackupAuthenticationError):
        read_backup(tmp_path / "header.whatsduobak", PASSPHRASE)

    tampered_ciphertext = bytearray(raw)
    tampered_ciphertext[-1] ^= 0x01
    (tmp_path / "cipher.whatsduobak").write_bytes(tampered_ciphertext)
    with pytest.raises(BackupAuthenticationError):
        read_backup(tmp_path / "cipher.whatsduobak", PASSPHRASE)


def test_invalid_and_future_files_are_rejected(tmp_path):
    config = _sample_config()
    path = tmp_path / "backup.whatsduobak"
    create_backup(config, path, PASSPHRASE, now=1.0)
    raw = path.read_bytes()

    (tmp_path / "short.whatsduobak").write_bytes(raw[:9])
    with pytest.raises(BackupFormatError):
        read_backup(tmp_path / "short.whatsduobak", PASSPHRASE)

    wrong_magic = b"NOPE" + raw[4:]
    (tmp_path / "magic.whatsduobak").write_bytes(wrong_magic)
    with pytest.raises(BackupFormatError):
        read_backup(tmp_path / "magic.whatsduobak", PASSPHRASE)

    header_len = struct.unpack(">I", raw[6:10])[0]
    header = json.loads(raw[10 : 10 + header_len].decode("utf-8"))
    header["schema_version"] = 999
    new_header = json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    future = MAGIC + struct.pack(">HI", FORMAT_VERSION, len(new_header)) + new_header + raw[10 + header_len :]
    (tmp_path / "future.whatsduobak").write_bytes(future)
    with pytest.raises(BackupFormatError):
        read_backup(tmp_path / "future.whatsduobak", PASSPHRASE)


def test_passphrase_validation_and_unsafe_targets(tmp_path):
    config = _sample_config()
    with pytest.raises(ValueError):
        create_backup(config, tmp_path / "short.whatsduobak", "x" * (MIN_PASSPHRASE_LENGTH - 1))
    with pytest.raises(ValueError):
        create_backup(config, tmp_path / "nan.whatsduobak", PASSPHRASE, now=float("nan"))
    with pytest.raises(BackupError):
        create_backup(config, tmp_path, PASSPHRASE)

    target = tmp_path / "link.whatsduobak"
    victim = tmp_path / "victim.txt"
    victim.write_text("do not overwrite", encoding="utf-8")
    os.symlink(victim, target)
    with pytest.raises(BackupError):
        create_backup(config, target, PASSPHRASE)
    assert victim.read_text(encoding="utf-8") == "do not overwrite"


def test_backup_suffix_constant():
    assert BACKUP_SUFFIX == ".whatsduobak"
