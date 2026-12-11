"""Additive v1 -> v2 config migration (templates + reminders)."""

import json

from whatsduo.core.config import ConfigStore
from whatsduo.core.models import SCHEMA_VERSION
from whatsduo.core.reminders import ReminderStore
from whatsduo.core.templates import TemplateStore


def test_v1_config_migrates_without_losing_data(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    v1 = {
        "schema_version": 1,
        "settings": {"theme": "light", "focus_mode": True},
        "accounts": [{"id": "acc-1", "name": "Personal"}],
        "notification_history": [{"account_id": "acc-1", "title": "Alice", "body": "Hi", "ts": 5}],
        "pin": {"salt": "00", "hash": "11", "iterations": 1000},
    }
    (root / "config.json").write_text(json.dumps(v1), encoding="utf-8")
    store = ConfigStore(root)
    config = store.load()
    assert SCHEMA_VERSION == 2
    assert config.schema_version == 2
    assert config.settings.theme == "light"
    assert config.settings.focus_mode is True
    assert [a.id for a in config.accounts] == ["acc-1"]
    assert config.notification_history[0].title == "Alice"
    assert config.pin["salt"] == "00"
    assert config.templates == []
    assert config.reminders == []
    assert "find_in_page" in config.settings.shortcuts


def test_v2_data_roundtrips_through_config(tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    templates = TemplateStore(config.templates)
    reminders = ReminderStore(config.reminders)
    config.templates = templates.records
    config.reminders = reminders.records
    templates.add("Greeting", "Hello there")
    reminders.add(config.accounts[0].id, "Check in", 123456.0, note="Reminder note")
    store.save(config)

    reloaded = ConfigStore(tmp_path / "data").load()
    assert reloaded.templates[0].title == "Greeting"
    assert reloaded.reminders[0].note == "Reminder note"
    assert reloaded.schema_version == 2
