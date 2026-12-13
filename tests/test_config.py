import json
import os
import stat

import pytest

from whatsduo.core.accounts import InvalidAccountId
from whatsduo.core.config import ConfigStore
from whatsduo.core.models import NotificationRecord


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_fresh_config_is_private_and_has_one_account(tmp_path):
    store = ConfigStore(tmp_path / "data")
    cfg = store.load()
    assert len(cfg.accounts) == 1
    assert cfg.accounts[0].name == "Personal"
    assert store.path.is_file()
    if os.name != "nt":
        assert _mode(store.path) == 0o600
        assert _mode(store.root) == 0o700
        assert _mode(store.session_dir(cfg.accounts[0].id)) == 0o700


def test_fresh_config_contains_all_default_shortcuts(tmp_path):
    cfg = ConfigStore(tmp_path / "data").load()
    assert cfg.settings.shortcuts["find_in_page"] == "Alt+F"
    assert cfg.settings.shortcuts["security_center"] == "Ctrl+Shift+B"
    assert cfg.settings.shortcuts["ai_tools"] == "Ctrl+Shift+A"
    assert cfg.settings.shortcuts["process_workspace"] == "Ctrl+Shift+P"
    assert cfg.settings.shortcuts["plugins"] == "Ctrl+Shift+E"
    assert cfg.settings.shortcuts["health_report"] == "Ctrl+Shift+J"
    assert cfg.settings.shortcuts["data_lifecycle"] == "Ctrl+Shift+Y"
    assert cfg.settings.shortcuts["session_integrity"] == "Ctrl+Shift+O"
    assert cfg.settings.shortcuts["config_conformance"] == "Ctrl+Shift+G"


def test_legacy_migration_preserves_ids_and_directories(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "profile_1").mkdir()
    (root / "profile_2").mkdir()
    (root / "accounts.json").write_text(
        json.dumps([{"id": "profile_1", "name": "Personal"}, {"id": "profile_2", "name": "Work"}]),
        encoding="utf-8",
    )
    store = ConfigStore(root)
    cfg = store.load()
    assert [a.id for a in cfg.accounts] == ["profile_1", "profile_2"]
    assert cfg.schema_version == 2  # legacy list is migrated to the current schema
    assert store.path.is_file()
    # The old directories are reused, so existing QR logins survive.
    assert store.session_dir("profile_1").is_dir()
    assert store.session_dir("profile_2").is_dir()


def test_corrupt_config_is_quarantined_not_fatal(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "config.json").write_text("{not-json", encoding="utf-8")
    store = ConfigStore(root)
    cfg = store.load()
    assert cfg.accounts
    assert list(root.glob("config.json.corrupt-*"))
    assert store.path.read_text(encoding="utf-8").startswith("{")


def test_save_is_atomic_and_trims_history_in_place(tmp_path):
    store = ConfigStore(tmp_path / "data")
    cfg = store.load()
    cfg.settings.notification_history_limit = 3
    original_list = cfg.notification_history
    original_list.extend(NotificationRecord("a", f"t{i}", "b", float(i)) for i in range(10))
    store.save(cfg)
    assert cfg.notification_history is original_list
    assert len(cfg.notification_history) == 3
    assert json.loads(store.path.read_text(encoding="utf-8"))["notification_history"][0]["title"] == "t7"


def test_zero_history_limit_clears_history(tmp_path):
    store = ConfigStore(tmp_path / "data")
    cfg = store.load()
    cfg.settings.notification_history_limit = 0
    cfg.notification_history.append(NotificationRecord("a", "t", "b", 1))
    store.save(cfg)
    assert cfg.notification_history == []


def test_session_dir_rejects_path_traversal(tmp_path):
    store = ConfigStore(tmp_path / "data")
    store.load()
    with pytest.raises(InvalidAccountId):
        store.session_dir("../../etc")
    with pytest.raises(InvalidAccountId):
        store.session_dir("acc/evil")


def test_isolated_profile_dirs_are_private_and_nested_under_data_root(tmp_path):
    store = ConfigStore(tmp_path / "data")
    cfg = store.load()
    cfg.settings.process_isolation_enabled = True
    store.save(cfg)
    path = store.isolated_session_dir(cfg.accounts[0].id)
    assert path.parent == store.root / "isolated"
    assert path.is_dir()
    if os.name != "nt":
        assert _mode(path) == 0o700


def test_encrypted_config_backup_can_include_new_settings(tmp_path):
    from whatsduo.core.backup import create_backup, read_backup

    store = ConfigStore(tmp_path / "data")
    cfg = store.load()
    cfg.settings.process_isolation_enabled = True
    cfg.settings.matrix_homeserver = "https://matrix.example.org"
    path = tmp_path / "settings.whatsduobak"
    create_backup(cfg, path, "correct horse battery staple")
    restored, meta = read_backup(path, "correct horse battery staple")
    assert restored.settings.process_isolation_enabled is True
    assert restored.settings.matrix_homeserver == "https://matrix.example.org"
    assert "access_token" not in restored.to_dict()["settings"]
    assert meta["schema_version"] == 2
