from whatsduo.core.models import Account, AppSettings, NotificationRecord
from whatsduo.core.notification_history import NotificationHistory, build_draft


def test_draft_prefixes_account_and_keeps_body():
    draft = build_draft(Account("a", "Work"), AppSettings(), "Alice", "Hello there")
    assert draft.deliver is True
    assert draft.summary == "[Work] Alice"
    assert draft.body == "Hello there"
    assert draft.redacted is False


def test_draft_account_muted():
    account = Account("a", "Work", notifications_enabled=False)
    draft = build_draft(account, AppSettings(), "Alice", "Hello")
    assert draft.deliver is False
    assert draft.reason == "account muted"


def test_draft_focus_mode_suppresses():
    settings = AppSettings(focus_mode=True)
    draft = build_draft(Account("a", "Work"), settings, "Alice", "Hello")
    assert draft.deliver is False
    assert draft.reason == "focus mode"


def test_draft_preview_redaction_global_and_per_account():
    account = Account("a", "Work")
    global_settings = AppSettings(hide_notification_previews=True)
    draft = build_draft(account, global_settings, "Alice", "Secret message")
    assert draft.redacted is True
    assert draft.body == "New message (preview hidden)"
    account.hide_previews = True
    draft = build_draft(account, AppSettings(), "Alice", "Secret message")
    assert draft.redacted is True
    assert "Secret" not in draft.body


def test_draft_scheduled_focus_uses_now():
    import datetime as dt

    settings = AppSettings(focus_schedule={"enabled": True, "start": "22:00", "end": "07:00", "days": [0]})
    assert build_draft(Account("a", "Work"), settings, "A", "B", now=dt.datetime(2026, 12, 7, 23, 0)).deliver is False
    assert build_draft(Account("a", "Work"), settings, "A", "B", now=dt.datetime(2026, 12, 7, 12, 0)).deliver is True


def test_history_is_bounded_and_in_place():
    records = [NotificationRecord("a", str(i), "b", float(i)) for i in range(5)]
    history = NotificationHistory(records, limit=3)
    assert [r.title for r in history.records] == ["2", "3", "4"]
    history.add(build_draft(Account("a", "Work"), AppSettings(), "New", "Body"), ts=10)
    assert len(history.records) == 3
    assert history.records[-1].title == "[Work] New"
    history.set_limit(1)
    assert len(history.records) == 1
    history.set_limit(0)
    assert history.records == []


def test_history_read_and_account_filters():
    history = NotificationHistory(limit=10)
    history.add(build_draft(Account("a", "A"), AppSettings(), "One", "x"), ts=1)
    history.add(build_draft(Account("b", "B"), AppSettings(), "Two", "x"), ts=2)
    assert history.unread() == 2
    history.mark_all_read()
    assert history.unread() == 0
    assert len(history.for_account("a")) == 1
    history.remove_account("a")
    assert len(history.records) == 1
    history.clear()
    assert history.as_dicts() == []
