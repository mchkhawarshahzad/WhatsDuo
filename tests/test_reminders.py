from whatsduo.core.reminders import Reminder, ReminderStore


def test_add_due_and_mark_fired_once():
    store = ReminderStore()
    reminder = store.add("acc-1", "  Check   support ", 1000.0, note="Follow up")
    assert reminder.title == "Check support"
    assert store.due(999.0) == []
    assert store.due(1000.0) == [reminder]
    store.mark_fired(reminder, now=1000.0)
    assert reminder.done is True
    assert reminder.last_fired == 1000.0
    assert store.due(9999.0) == []


def test_repeating_reminder_reschedules():
    store = ReminderStore()
    reminder = store.add("acc-1", "Standup", 100.0, repeat_minutes=15)
    store.mark_fired(reminder, now=100.0)
    assert reminder.done is False
    assert reminder.due_ts == 100.0 + 15 * 60
    assert store.due(999.0) == []
    assert store.due(1000.0) == [reminder]


def test_validation_and_account_cleanup():
    store = ReminderStore(max_items=2)
    for kwargs in (
        {"title": ""},
        {"title": "ok", "due_ts": float("nan")},
        {"title": "ok", "due_ts": "bad"},
    ):
        try:
            store.add("acc-1", **kwargs)
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError(f"expected rejection for {kwargs!r}")
    for bad_account in ("", None):
        try:
            store.add(bad_account, "Bad account", 10.0)
        except ValueError:
            pass
        else:
            raise AssertionError("expected invalid account id to be rejected")
    store.add("acc-1", "One", 10.0)
    store.add("acc-2", "Two", 20.0)
    try:
        store.add("acc-1", "Three", 30.0)
    except ValueError:
        pass
    else:
        raise AssertionError("reminder limit not enforced")
    store.remove_account("acc-1")
    assert [r.account_id for r in store.records] == ["acc-2"]
    assert len(store.for_account("acc-1")) == 0


def test_clear_done_and_serialisation():
    store = ReminderStore()
    first = store.add("acc-1", "One", 1.0)
    store.add("acc-1", "Two", 2.0)
    store.update(first.id, done=True)
    store.clear_done()
    assert len(store.records) == 1
    assert store.as_dicts()[0]["title"] == "Two"
    restored = Reminder.from_dict(store.as_dicts()[0])
    assert restored is not None and restored.title == "Two"


def test_store_writes_through_to_config_list():
    config_list = []
    store = ReminderStore(config_list)
    store.add("acc-1", "Check", 10.0)
    assert len(config_list) == 1
    assert config_list[0].title == "Check"


def test_from_dict_rejects_invalid_values():
    assert Reminder.from_dict({"id": "r", "account_id": "a", "title": "t", "due_ts": 1.0}) is not None
    assert Reminder.from_dict({"id": "r", "account_id": "a", "title": "", "due_ts": 1.0}) is None
    assert Reminder.from_dict({"id": "r", "account_id": "a", "title": "t", "due_ts": "x"}) is None
    assert Reminder.from_dict({"id": "r", "account_id": "a", "title": "t", "due_ts": float("inf")}) is None
