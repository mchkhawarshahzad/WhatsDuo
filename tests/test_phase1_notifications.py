"""Phase 1 — native Linux desktop notification delivery regressions.

These tests exercise the D-Bus lifecycle, structured delivery results,
fallback safety, duplicate suppression, privacy/focus policy and actionable
diagnostics using fakes and an offscreen Qt application. They do not require a
live notification daemon, GNOME/Wayland/X11 session or WhatsApp Web page.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtDBus import QDBusMessage, QDBusVariant
from PyQt6.QtWidgets import QApplication

from whatsduo import APP_ID, APP_NAME
from whatsduo.core.models import Account, AppSettings
from whatsduo.core.notification_delivery import (
    FALLBACK_SAFE_REASONS,
    REASON_BACKEND_UNAVAILABLE,
    REASON_DAEMON_RETURNED_INVALID_ID,
    REASON_DUPLICATE_SUPPRESSED,
    REASON_NOTIFY_CALL_FAILED,
    REASON_NOTIFY_REPLY_ERROR,
    REASON_SESSION_BUS_DISCONNECTED,
    REASON_SUPPRESSED,
    NotificationDeliveryResult,
    NotificationDiagnostics,
    coerce_delivery_result,
    notification_dedupe_key,
    recommendations_for,
)
from whatsduo.core.notification_history import NotificationHistory, build_draft
from whatsduo.desktop.notifications import (
    DUPLICATE_WINDOW_S,
    DBusNotificationBackend,
    NotificationService,
    fallback_notify_args,
    notification_hints,
    notification_hints_typed,
)


class _FakeWebNotification(QObject):
    closed = pyqtSignal()
    clicked = pyqtSignal()

    def __init__(self, title: str = "Alice", message: str = "Hello") -> None:
        super().__init__()
        self._title = title
        self._message = message
        self.click_count = 0

    def title(self) -> str:
        return self._title

    def message(self) -> str:
        return self._message

    def click(self) -> None:
        self.click_count += 1
        self.clicked.emit()


class _ScriptedBackend(QObject):
    """Backend double that records calls and returns scripted results."""

    actionInvoked = pyqtSignal(int, str)
    notificationClosed = pyqtSignal(int)

    def __init__(self, parent=None, results=None) -> None:
        super().__init__(parent)
        self.calls: list[tuple] = []
        self._results = list(results or [])
        self._default = NotificationDeliveryResult(
            delivered_via="dbus", notification_id=42,
            attempted_dbus=True, dbus_reply_valid=True,
        )
        self.diagnostics_calls = 0
        self.refresh_calls = 0
        self.shutdown_calls = 0

    def notify(self, draft, actions, replace_id=0, timeout=6000):
        self.calls.append((draft, list(actions), int(replace_id), int(timeout)))
        if self._results:
            value = self._results.pop(0)
            return value() if callable(value) else value
        return self._default

    def diagnostics(self):
        self.diagnostics_calls += 1
        return {
            "session_bus_connected": True,
            "notification_service_registered": True,
            "interface_valid": True,
            "actions_subscribed": True,
            "closed_subscribed": True,
            "capabilities": ["body", "actions", "actions-icons"],
            "server_name": "gnome-shell",
            "server_vendor": "GNOME",
            "server_version": "45",
            "session_type": "wayland",
            "last_delivery": self._default.to_dict(),
        }

    def refresh(self):
        self.refresh_calls += 1
        return self.diagnostics()

    def shutdown(self):
        self.shutdown_calls += 1


def _service(tmp_path, backend=None):
    from whatsduo.core.config import ConfigStore

    store = ConfigStore(tmp_path / "data")
    config = store.load()
    history = NotificationHistory(config.notification_history, 50)
    config.notification_history = history.records
    service = NotificationService(store, history)
    service.sounds.play = lambda *_a, **_k: None
    if backend is not None:
        # Reconnect lifecycle signals: swapping the backend after construction
        # would otherwise leave the service listening to the original object.
        service.backend.actionInvoked.disconnect()
        service.backend.notificationClosed.disconnect()
        service.backend = backend
        backend.actionInvoked.connect(service._on_action)
        backend.notificationClosed.connect(service._forget)
    return service, config


# -- pure delivery result semantics ---------------------------------------


def test_delivery_result_distinguishes_dbus_from_unavailable():
    ok = NotificationDeliveryResult(
        delivered_via="dbus", notification_id=7,
        attempted_dbus=True, dbus_reply_valid=True,
    )
    assert ok.delivered is True
    assert ok.may_fallback is False

    missing = NotificationDeliveryResult(reason=REASON_SESSION_BUS_DISCONNECTED)
    assert missing.delivered is False
    assert missing.may_fallback is True


def test_delivery_result_never_falls_back_on_uncertain_outcome():
    # If a popup may already exist, a fallback would create a duplicate.
    for reason in (REASON_NOTIFY_CALL_FAILED, REASON_DAEMON_RETURNED_INVALID_ID):
        result = NotificationDeliveryResult(reason=reason, attempted_dbus=True)
        assert result.may_fallback is False, reason


def test_fallback_safe_reasons_are_explicit():
    assert REASON_SESSION_BUS_DISCONNECTED in FALLBACK_SAFE_REASONS
    assert REASON_NOTIFY_CALL_FAILED not in FALLBACK_SAFE_REASONS
    assert REASON_DAEMON_RETURNED_INVALID_ID not in FALLBACK_SAFE_REASONS


def test_delivery_result_rejects_unknown_channel_and_sanitizes_reason():
    with pytest.raises(ValueError):
        NotificationDeliveryResult(delivered_via="carrier-pigeon")
    # Arbitrary daemon text is mapped to a fixed code, never echoed back.
    result = NotificationDeliveryResult(reason="secret-token-abc123")
    assert result.reason == "unexpected_delivery_failure"


def test_coerce_delivery_result_accepts_legacy_int_and_mapping():
    assert coerce_delivery_result(9).delivered_via == "dbus"
    assert coerce_delivery_result(9).notification_id == 9
    assert coerce_delivery_result(0).reason == REASON_BACKEND_UNAVAILABLE
    coerced = coerce_delivery_result(
        {"delivered_via": "notify-send", "notification_id": 0, "fallback_used": True}
    )
    assert coerced.delivered_via == "notify-send"
    assert coerced.fallback_used is True
    assert coerce_delivery_result(None).delivered is False


def test_dedupe_key_is_stable_and_content_hashed():
    key_a = notification_dedupe_key("acct", "Title", "Body")
    key_b = notification_dedupe_key("acct", "Title", "Body")
    key_c = notification_dedupe_key("acct", "Title", "Other")
    assert key_a == key_b
    assert key_a != key_c
    assert len(key_a) == 64
    # Raw content must never be recoverable from the key itself.
    assert "Title" not in key_a


# -- D-Bus argument construction ------------------------------------------


def test_notification_hints_use_typed_uchar_urgency():
    draft = build_draft(Account("a", "Work"), AppSettings(), "Alice", "Hello")
    hints = notification_hints_typed(draft)
    assert isinstance(hints["urgency"], QDBusVariant)
    assert isinstance(hints["category"], QDBusVariant)
    assert isinstance(hints["desktop-entry"], QDBusVariant)
    # urgency must marshal as D-Bus 'y' (uchar): a single byte, not int32.
    urgency = hints["urgency"].variant()
    assert isinstance(urgency, bytes)
    assert len(urgency) == 1
    assert urgency == bytes([max(0, min(2, int(draft.priority)))])
    # String hints stay plain strings.
    assert hints["category"].variant() == "im.received"
    # The account id must not leak to the daemon as a hint.
    assert "x-whatsduo-account" not in hints
    assert hints["desktop-entry"].variant() == APP_ID


def test_notification_hints_plain_mapping_is_testable():
    draft = build_draft(Account("a", "Work"), AppSettings(), "Alice", "Hello")
    hints = notification_hints(draft)
    assert hints["desktop-entry"] == APP_ID
    assert hints["category"] == "im.received"
    assert isinstance(hints["urgency"], int)


def test_fallback_args_keep_identity_and_content():
    draft = build_draft(Account("a", "Work"), AppSettings(), "Alice", "Hello")
    args = fallback_notify_args(draft)
    assert f"--hint=STRING:desktop-entry:{APP_ID}" in args
    assert APP_NAME in args
    assert draft.summary in args
    # Odd action lists must be trimmed to complete key/label pairs.
    assert DBusNotificationBackend._pair_actions(["default", "Open chat", "orphan"]) == [
        "default", "Open chat",
    ]


# -- service delivery path -------------------------------------------------


def test_present_delivers_and_tracks_replacement_id(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    account = Account("acc-1", "Work")
    web = _FakeWebNotification()

    draft = service.present(account, web)
    assert draft.deliver is True
    assert len(backend.calls) == 1
    _draft, actions, replace_id, _timeout = backend.calls[0]
    # First delivery uses replace_id 0; a later one must reuse the daemon id.
    assert replace_id == 0
    assert actions == ["default", "Open chat"]
    assert service._replace_ids[account.id] == 42
    assert service._web_by_id[42] is web

    # A distinct follow-up message avoids the short-window duplicate guard and
    # must reuse the daemon's replacement id for the same account.
    service.present(account, _FakeWebNotification("Alice", "Second message"))
    assert len(backend.calls) == 2
    assert backend.calls[1][2] == 42  # replacement id propagated


def test_open_chat_action_clicks_web_and_switches_account(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    account = Account("acc-1", "Work")
    web = _FakeWebNotification()
    service.present(account, web)

    opened: list[str] = []
    service.openAccount.connect(opened.append)
    backend.actionInvoked.emit(42, "default")

    assert web.click_count == 1
    assert opened == ["acc-1"]
    # Mapping is forgotten after the action so a second click is a no-op.
    backend.actionInvoked.emit(42, "default")
    assert web.click_count == 1
    assert opened == ["acc-1"]


def test_unknown_action_key_is_ignored(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    web = _FakeWebNotification()
    service.present(Account("acc-1", "Work"), web)
    opened: list[str] = []
    service.openAccount.connect(opened.append)
    backend.actionInvoked.emit(42, "dismissed")
    assert web.click_count == 0
    assert opened == []


def test_notification_closed_signal_forgets_mapping(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    web = _FakeWebNotification()
    service.present(Account("acc-1", "Work"), web)
    assert 42 in service._web_by_id
    backend.notificationClosed.emit(42)
    assert 42 not in service._web_by_id
    assert "acc-1" not in service._replace_ids


def test_duplicate_identical_message_is_not_delivered_twice(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    account = Account("acc-1", "Work")

    service.present(account, _FakeWebNotification("Alice", "Hello"))
    service.present(account, _FakeWebNotification("Alice", "Hello"))
    # Only the first creates a desktop popup; the second is suppressed.
    assert len(backend.calls) == 1
    assert service._last_delivery["reason"] == REASON_DUPLICATE_SUPPRESSED
    assert service._last_delivery["duplicate_suppressed"] is True

    # A different message still delivers.
    service.present(account, _FakeWebNotification("Alice", "Different"))
    assert len(backend.calls) == 2

    # History still records every notification.
    assert len(service.history.records) == 3


def test_duplicate_window_is_bounded(qapp, tmp_path, monkeypatch):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    account = Account("acc-1", "Work")
    monkeypatch.setattr(
        "whatsduo.desktop.notifications.DUPLICATE_WINDOW_S", 0.0, raising=False
    )
    service.present(account, _FakeWebNotification("Alice", "Hello"))
    service.present(account, _FakeWebNotification("Alice", "Hello"))
    # With a zero-length window both deliveries proceed.
    assert len(backend.calls) == 2
    assert DUPLICATE_WINDOW_S >= 0


# -- fallback safety -------------------------------------------------------


def test_fallback_used_when_no_session_bus(qapp, tmp_path, monkeypatch):
    backend = _ScriptedBackend(
        results=[NotificationDeliveryResult(reason=REASON_SESSION_BUS_DISCONNECTED)]
    )
    service, _config = _service(tmp_path, backend)
    sent: list[list[str]] = []
    monkeypatch.setattr(
        "whatsduo.desktop.notifications.shutil.which", lambda _name: "/usr/bin/notify-send"
    )
    monkeypatch.setattr(
        "whatsduo.desktop.notifications.QProcess.startDetached",
        lambda *a, **k: (sent.append(list(a[1])) or True, 0),
    )
    account = Account("acc-1", "Work")
    service.present(account, _FakeWebNotification())
    assert len(sent) == 1
    assert service._last_delivery["delivered_via"] == "notify-send"
    assert service._last_delivery["fallback_used"] is True


def test_no_fallback_when_dbus_outcome_is_uncertain(qapp, tmp_path, monkeypatch):
    # A call failure may already have shown a popup; fallback would duplicate it.
    backend = _ScriptedBackend(
        results=[NotificationDeliveryResult(reason=REASON_NOTIFY_CALL_FAILED, attempted_dbus=True)]
    )
    service, _config = _service(tmp_path, backend)
    started: list[list[str]] = []
    monkeypatch.setattr(
        "whatsduo.desktop.notifications.shutil.which", lambda _name: "/usr/bin/notify-send"
    )
    monkeypatch.setattr(
        "whatsduo.desktop.notifications.QProcess.startDetached",
        lambda *a, **k: (started.append(list(a[1])) or True, 0),
    )
    service.present(Account("acc-1", "Work"), _FakeWebNotification())
    assert started == []
    assert service._last_delivery["delivered"] is False
    assert service._last_delivery["reason"] == REASON_NOTIFY_CALL_FAILED


def test_tray_fallback_when_notify_send_missing(qapp, tmp_path, monkeypatch):
    backend = _ScriptedBackend(
        results=[NotificationDeliveryResult(reason=REASON_BACKEND_UNAVAILABLE)]
    )
    service, _config = _service(tmp_path, backend)
    monkeypatch.setattr(
        "whatsduo.desktop.notifications.shutil.which", lambda _name: None
    )
    shown: list[tuple] = []

    class _Tray:
        def icon(self):
            return None

        def showMessage(self, *args):
            shown.append(args)

    service.set_tray(_Tray())
    service.present(Account("acc-1", "Work"), _FakeWebNotification())
    assert len(shown) == 1
    assert service._last_delivery["delivered_via"] == "tray"


def test_no_duplicate_when_no_fallback_available(qapp, tmp_path, monkeypatch):
    backend = _ScriptedBackend(
        results=[NotificationDeliveryResult(reason=REASON_BACKEND_UNAVAILABLE)]
    )
    service, _config = _service(tmp_path, backend)
    monkeypatch.setattr("whatsduo.desktop.notifications.shutil.which", lambda _name: None)
    service.set_tray(None)
    service.present(Account("acc-1", "Work"), _FakeWebNotification())
    assert service._last_delivery["delivered"] is False
    assert service._last_delivery["reason"] == "fallback_unavailable"


# -- policy: focus mode, mute, privacy ------------------------------------


def test_focus_mode_suppresses_desktop_but_records_history(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, config = _service(tmp_path, backend)
    config.settings.focus_mode = True
    account = Account("acc-1", "Work")
    draft = service.present(account, _FakeWebNotification("Alice", "Secret"))
    assert draft.deliver is False
    assert backend.calls == []
    assert service._last_delivery["reason"] == REASON_SUPPRESSED
    # Suppressed items still reach the in-app notification centre.
    assert len(service.history.records) == 1
    assert service.history.records[-1].body.startswith("Suppressed")


def test_muted_account_suppresses_desktop(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    account = Account("acc-1", "Work", notifications_enabled=False)
    draft = service.present(account, _FakeWebNotification())
    assert draft.deliver is False
    assert draft.reason == "account muted"
    assert backend.calls == []


def test_hidden_previews_redact_desktop_body(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, config = _service(tmp_path, backend)
    config.settings.hide_notification_previews = True
    account = Account("acc-1", "Work")
    service.present(account, _FakeWebNotification("Alice", "Top secret content"))
    sent_draft = backend.calls[0][0]
    assert sent_draft.redacted is True
    assert "Top secret" not in sent_draft.body
    assert "preview hidden" in sent_draft.body


def test_per_account_preview_redaction(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    account = Account("acc-1", "Work", hide_previews=True)
    service.present(account, _FakeWebNotification("Alice", "Top secret content"))
    sent_draft = backend.calls[0][0]
    assert sent_draft.redacted is True
    assert "Top secret" not in sent_draft.body


# -- notify_test and diagnostics ------------------------------------------


def test_notify_test_reports_real_desktop_delivery(qapp, tmp_path):
    delivered_backend = _ScriptedBackend()
    service, _config = _service(tmp_path, delivered_backend)
    assert service.notify_test() is True
    assert delivered_backend.calls[0][0].account_id == "__whatsduo_test__"

    failing = _ScriptedBackend(
        results=[NotificationDeliveryResult(reason=REASON_SESSION_BUS_DISCONNECTED)]
    )
    service2, _c2 = _service(tmp_path, failing)
    # Even a failing backend with no fallback must not claim success.
    service2.backend = failing
    import whatsduo.desktop.notifications as notifications_module

    original_which = notifications_module.shutil.which
    notifications_module.shutil.which = lambda _name: None
    try:
        assert service2.notify_test() is False
    finally:
        notifications_module.shutil.which = original_which


def test_diagnostics_report_is_privacy_safe_and_actionable(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, config = _service(tmp_path, backend)
    config.settings.focus_mode = True
    report = service.diagnostics()

    assert report["session_bus_connected"] is True
    assert report["notification_service_registered"] is True
    assert report["focus_mode"] is True
    assert report["server_name"] == "gnome-shell"
    assert report["session_type"] == "wayland"
    assert isinstance(report["recommendations"], list)
    assert any("focus" in item.lower() for item in report["recommendations"])

    # Diagnostics must never contain message bodies, titles or account ids.
    flattened = repr(report)
    for forbidden in ("Hello", "Alice", "acc-1", "password", "token="):
        assert forbidden not in flattened


def test_diagnostics_without_daemon_is_actionable(qapp, tmp_path):
    backend = _ScriptedBackend()
    backend.diagnostics = lambda: {
        "session_bus_connected": True,
        "notification_service_registered": False,
        "interface_valid": False,
        "actions_subscribed": False,
        "closed_subscribed": False,
        "capabilities": [],
        "session_type": "x11",
    }
    service, _config = _service(tmp_path, backend)
    report = service.diagnostics()
    assert report["notification_service_registered"] is False
    joined = " ".join(report["recommendations"])
    assert "notification daemon" in joined.lower()


def test_refresh_diagnostics_rechecks_backend(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    service.refresh_diagnostics()
    assert backend.refresh_calls == 1
    assert backend.diagnostics_calls >= 1


def test_shutdown_releases_subscriptions_and_mappings(qapp, tmp_path):
    backend = _ScriptedBackend()
    service, _config = _service(tmp_path, backend)
    service.present(Account("acc-1", "Work"), _FakeWebNotification())
    assert service._web_by_id
    service.shutdown()
    assert backend.shutdown_calls == 1
    assert service._web_by_id == {}
    assert service._replace_ids == {}


def test_diagnostics_from_sources_ignores_unknown_keys():
    report = NotificationDiagnostics.from_sources(
        {"session_bus_connected": True, "evil": "payload"},
        {"focus_mode": True, "account_id": "leak"},
    )
    assert report.session_bus_connected is True
    assert report.focus_mode is True
    assert not hasattr(report, "evil")
    assert "leak" not in repr(report)


def test_recommendations_for_empty_report_has_no_failure_claim():
    items = recommendations_for(NotificationDiagnostics())
    assert items
    # Without a recorded failure there must be no error-sounding reason.
    assert all("failed" not in item.lower() for item in items)


def test_backend_notify_returns_structured_result_when_bus_missing(qapp):
    backend = DBusNotificationBackend()
    if backend.available():
        pytest.skip("A live notification daemon is present in this environment")
    draft = build_draft(Account("a", "Work"), AppSettings(), "Alice", "Hello")
    result = backend.notify(draft, ["default", "Open chat"])
    assert isinstance(result, NotificationDeliveryResult)
    assert result.delivered is False
    assert result.attempted_dbus is False
    assert result.reason in (
        REASON_SESSION_BUS_DISCONNECTED, "notification_daemon_unavailable",
        "notification_interface_invalid", REASON_BACKEND_UNAVAILABLE,
    )
    diagnostics = backend.diagnostics()
    assert diagnostics["session_bus_connected"] is False or diagnostics[
        "notification_service_registered"
    ] is False
