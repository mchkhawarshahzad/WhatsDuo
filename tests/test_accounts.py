import pytest

from whatsduo.core.accounts import AccountRegistry, InvalidAccountId, safe_account_id
from whatsduo.core.config import ConfigStore
from whatsduo.core.models import NotificationRecord
from whatsduo.core.reminders import Reminder


@pytest.fixture
def registry(tmp_path):
    store = ConfigStore(tmp_path / "data")
    cfg = store.load()
    return AccountRegistry(store, cfg), store, cfg


def test_add_update_remove(registry):
    reg, store, cfg = registry
    account = reg.add("  Work   Support  ", load_on_startup=False, notifications_enabled=False)
    assert account.name == "Work Support"
    assert account.id.startswith("acc-")
    assert account.load_on_startup is False
    assert reg.get(account.id).notifications_enabled is False
    reg.update(account.id, name="Work", notifications_enabled=True)
    assert reg.get(account.id).name == "Work"
    assert reg.get(account.id).notifications_enabled is True
    assert reg.index_of(account.id) == 1
    removed = reg.remove(account.id)
    assert removed.id == account.id
    assert reg.get(account.id) is None
    assert len(store.load().accounts) == 1


def test_duplicate_names_and_empty_names_rejected(registry):
    reg, _, _ = registry
    with pytest.raises(ValueError):
        reg.add("personal")  # case-insensitive duplicate of default
    with pytest.raises(ValueError):
        reg.add("   ")
    with pytest.raises(ValueError):
        reg.update(reg.list()[0].id, name="   ")


def test_remove_also_drops_notification_history(registry):
    reg, _, cfg = registry
    account = reg.add("Work")
    cfg.notification_history.append(NotificationRecord(account.id, "t", "b", 1))
    cfg.notification_history.append(NotificationRecord(cfg.accounts[0].id, "t", "b", 2))
    reg.remove(account.id)
    assert all(r.account_id != account.id for r in cfg.notification_history)
    assert len(cfg.notification_history) == 1


def test_remove_also_drops_local_reminders(registry):
    reg, store, cfg = registry
    account = reg.add("Work")
    cfg.reminders.append(Reminder("r1", account.id, "Check support", 100.0))
    cfg.reminders.append(Reminder("r2", cfg.accounts[0].id, "Personal", 200.0))
    reg.remove(account.id)
    assert [r.id for r in cfg.reminders] == ["r2"]
    assert [r.id for r in store.load().reminders] == ["r2"]


def test_secure_purge_overwrites_profile_files(registry):
    reg, store, _ = registry
    account = reg.add("Work")
    directory = reg.session_dir(account.id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "Cookies").write_bytes(b"fake-session-cookie")
    assert reg.purge_session_dir(account.id, secure=True) is True
    assert not directory.exists()
    assert store.load().accounts[0].id != account.id


def test_purge_session_dir_only_removes_direct_children(registry, tmp_path):
    reg, store, _ = registry
    account = reg.add("Work")
    directory = reg.session_dir(account.id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "Cookies").write_bytes(b"fake-session")
    assert reg.purge_session_dir(account.id) is True
    assert not directory.exists()
    assert reg.purge_session_dir(account.id) is False
    with pytest.raises(InvalidAccountId):
        reg.purge_session_dir("../../etc")


def test_safe_account_id():
    assert safe_account_id("acc-123_ABC") == "acc-123_ABC"
    for bad in ("", ".", "..", "../x", "a/b", "a b", "x" * 100):
        with pytest.raises(InvalidAccountId):
            safe_account_id(bad)


def test_api_only_provider_cannot_be_added_as_a_web_account(registry):
    reg, _, _ = registry
    with pytest.raises(ValueError, match="web-wrapper"):
        reg.add("Matrix prototype", provider="matrix")
