"""Pure-Python Phase 6 domain tests: no Qt, network, credentials or WebEngine."""

from __future__ import annotations

import datetime as dt
import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from whatsduo.core.config import ConfigStore
from whatsduo.core.models import Account, AppSettings
from whatsduo.core.notification_history import build_draft
from whatsduo.core.performance import discover_renderers
from whatsduo.core.phase6 import (
    AtomicStateStore, Command, CommandRegistry, CommandUsageStore,
    DiagnosticsHistoryStore, NetworkDiagnostics, NotificationRouter,
    NotificationRule, NotificationRuleStore, PerformanceCollector,
    PerformanceHistoryStore, PerformanceSample, RecoveryPolicy,
    RoutingContext, ScheduleRule, ScheduleStore, SessionRecoveryManager,
    WorkspaceProfile, WorkspaceStore, default_phase6_services,
    evaluate_schedules, performance_recommendations, schedule_is_active,
)
from whatsduo.core.state_store import StateStoreError

ROOT = Path(__file__).resolve().parents[1]


def _accounts() -> list[Account]:
    return [Account("acc-1", "Personal"), Account("acc-2", "Support")]


# -- Command Center ---------------------------------------------------------

def test_command_registry_fuzzy_search_execution_availability_and_persistence(tmp_path):
    usage = CommandUsageStore(tmp_path / "usage.json")
    registry = CommandRegistry(usage)
    calls: list[str] = []
    registry.register(Command(
        id="account.switch.acc-1", name="Switch to Personal",
        description="Focus the Personal account", category="Accounts",
        keywords=("account", "switch", "personal"), shortcut="Alt+1",
        callback=lambda: calls.append("personal"),
    ))
    registry.register(Command(
        id="tools.hidden", name="Hidden diagnostic", category="Tools",
        keywords=("secret",), callback=lambda: calls.append("hidden"),
        available=lambda context: bool(context.get("advanced")),
    ))
    matches = registry.search("swtch prsnl", {"advanced": False})
    assert matches and matches[0].command.id == "account.switch.acc-1"
    assert registry.execute("tools.hidden", {"advanced": False}) is False
    assert registry.execute("tools.hidden", {"advanced": True}) is True
    assert registry.execute("account.switch.acc-1", {}) is True
    assert calls == ["hidden", "personal"]
    assert registry.frequent(2) == ["account.switch.acc-1", "tools.hidden"] or set(registry.frequent(2)) == {"account.switch.acc-1", "tools.hidden"}
    assert registry.suggestions({"advanced": True})[0].command.id in {"account.switch.acc-1", "tools.hidden"}
    reloaded = CommandRegistry(CommandUsageStore(tmp_path / "usage.json"))
    assert reloaded.frequent()[0] in {"account.switch.acc-1", "tools.hidden"}
    assert reloaded.recent(1) == ["account.switch.acc-1"]


def test_palette_source_has_no_command_definitions():
    source = (ROOT / "whatsduo" / "ui" / "phase6_dialogs.py").read_text(encoding="utf-8")
    for forbidden in ("PreferencesDialog(", "open_preferences()", "switch_account(", "AccountDialog("):
        assert forbidden not in source


# -- Workspace profiles -----------------------------------------------------

def test_workspace_crud_switch_capture_and_session_data_preserved(tmp_path):
    accounts = _accounts()
    cookie = tmp_path / "sessions" / "acc-1" / "Cookies"
    cookie.parent.mkdir(parents=True)
    cookie.write_bytes(b"local session bytes")
    store = WorkspaceStore(tmp_path / "workspaces.json")
    store.ensure_default(accounts)
    default = store.active_profile(accounts)
    created = store.create("Business", accounts)
    created.account_ids = ["acc-1"]
    created.account_order = ["acc-1"]
    created.theme = "dark"
    created.focus_mode = "off"
    created.account_mute = {"acc-2": True}
    created.shortcuts = {"next_account": "Alt+Down"}
    store.update(created, accounts)
    assert store.rename(created.id, "Client work", accounts) is True
    duplicate = store.duplicate(created.id, accounts)
    assert duplicate and duplicate.name.startswith("Client work copy")
    assert store.switch(created.id, accounts) is not None
    assert store.active_id() == created.id
    assert [a.id for a in store.visible_accounts(accounts)] == ["acc-1"]
    assert cookie.read_bytes() == b"local session bytes"
    assert [a.id for a in accounts] == ["acc-1", "acc-2"]
    view = store.active_view(accounts, AppSettings())
    assert view.theme == "dark" and view.focus_mode is False
    assert view.account_mute["acc-2"] is True
    assert view.shortcuts["next_account"] == "Alt+Down"
    store.capture_state(created.id, accounts, {
        "always_on_top": True, "navbar_expanded": False,
        "width": 1400, "height": 900, "maximized": True,
        "preferred_account_id": "acc-1",
    })
    assert store.get(created.id, accounts).window_layout["width"] == 1400
    assert store.delete(duplicate.id, accounts) is True
    assert store.delete(default.id, accounts) is True
    for profile in list(store.list(accounts)):
        if profile.id != created.id:
            assert store.delete(profile.id, accounts) is True
    assert len(store.list(accounts)) == 1
    assert store.delete(created.id, accounts) is False  # last workspace is kept


def test_workspace_migration_new_accounts_and_versioned_defaults(tmp_path):
    path = tmp_path / "workspaces.json"
    path.write_text(json.dumps({
        "schema_version": 0,
        "active_workspace_id": "legacy",
        "workspaces": [{"id": "legacy", "name": "Legacy profile"}],
        "history": [],
    }), encoding="utf-8")
    store = WorkspaceStore(path)
    accounts = _accounts()
    profile = store.active_profile(accounts)
    assert profile.include_all is True
    assert len(store.visible_accounts(accounts)) == 2
    third = Account("acc-3", "New")
    accounts.append(third)
    assert store.ensure_new_accounts(accounts) is True
    assert "acc-3" in store.active_profile(accounts).account_ids
    assert path.read_text(encoding="utf-8")


def test_state_store_corrupt_quarantine_and_future_version(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json", encoding="utf-8")
    store = AtomicStateStore(path, default={"items": []})
    assert store.load()["schema_version"] == 1
    assert list(tmp_path.glob("state.json.corrupt-*"))
    path.write_text(json.dumps({"schema_version": 99, "items": [1]}), encoding="utf-8")
    future = AtomicStateStore(path, default={"items": []})
    assert future.load()["items"] == []
    with pytest.raises(StateStoreError):
        future.save({"items": []})


def test_default_phase6_services_and_phase6_settings_roundtrip(tmp_path):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    services = default_phase6_services(store, config)
    names = {profile.name for profile in services.workspaces.list(config.accounts)}
    assert {"Default", "Personal", "Business", "Development", "Customer Support", "Client Management"} <= names
    assert (tmp_path / "data" / "workspaces.json").is_file()
    config.settings.recovery_enabled = False
    config.settings.recovery_max_retries = 3
    config.settings.performance_sample_interval_seconds = 25
    config.settings.notification_routing_enabled = False
    store.save(config)
    reloaded = store.load().settings
    assert reloaded.recovery_enabled is False
    assert reloaded.recovery_max_retries == 3
    assert reloaded.performance_sample_interval_seconds == 25
    assert reloaded.notification_routing_enabled is False
    bounded = AppSettings.from_dict({
        "recovery_max_retries": 999, "performance_sample_interval_seconds": 1,
        "network_diagnostics_cache_seconds": 99999,
    })
    assert bounded.recovery_max_retries == 20
    assert bounded.performance_sample_interval_seconds == 10
    assert bounded.network_diagnostics_cache_seconds == 600
    assert AppSettings.from_dict(bounded.to_dict()).to_dict() == bounded.to_dict()


# -- Scheduler --------------------------------------------------------------

def test_schedule_timezone_overnight_conflicts_manual_override_and_history(tmp_path):
    store = ScheduleStore(tmp_path / "schedules.json")
    overnight = ScheduleRule(
        id="overnight", name="Quiet hours", action="notifications_off",
        days=[0], start="22:00", end="07:00", timezone="UTC", priority=1,
    )
    meeting = ScheduleRule(
        id="meeting", name="Meeting focus", action="focus_on",
        days=[0], start="22:00", end="23:00", timezone="UTC", priority=10,
        restore_previous=True,
    )
    store.save_all([overnight, meeting])
    monday_evening = dt.datetime(2026, 12, 7, 22, 30, tzinfo=dt.timezone.utc)
    assert monday_evening.weekday() == 0
    decision = evaluate_schedules(store.list(), monday_evening)
    assert decision is not None
    assert decision.rule.id == "meeting" and decision.conflict_count == 1
    tuesday_early = dt.datetime(2026, 12, 8, 2, 0, tzinfo=dt.timezone.utc)
    assert schedule_is_active(overnight, tuesday_early) is True
    assert evaluate_schedules(store.list(), monday_evening, manual_override=True) is None
    karachi = ScheduleRule(
        id="karachi", name="Business 9 AM", action="workspace",
        workspace_id="ws-business", days=list(range(7)),
        start="09:00", end="17:00", timezone="Asia/Karachi",
    )
    assert schedule_is_active(karachi, dt.datetime(2026, 12, 11, 4, 0, tzinfo=dt.timezone.utc)) is True
    store.add_history({"ts": "2026-12-07T22:30:00+00:00", "rule_id": "meeting", "outcome": "applied"})
    assert store.history()[0]["rule_id"] == "meeting"
    assert store.manual_override() is False
    store.set_manual_override(True)
    assert store.manual_override() is True


# -- Diagnostics ------------------------------------------------------------

class _FakeSocket:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class _FakeWrappedSocket:
    def __init__(self, host: str):
        self.host = host
        self.closed = False

    def getpeercert(self):
        return {"subject": (("commonName", self.host),)}

    def close(self):
        self.closed = True


class _FakeSSLContext:
    def __init__(self):
        self.calls: list[str] = []

    def wrap_socket(self, sock, server_hostname):
        assert isinstance(sock, _FakeSocket)
        self.calls.append(server_hostname)
        return _FakeWrappedSocket(server_hostname)


def _diagnostics(tmp_path, *, fail_dns=False):
    calls = {"https": 0, "proxy": 0, "tls": 0}
    clock = {"now": 0.0}

    def getaddrinfo(host, port):
        if fail_dns:
            raise OSError("dns unavailable")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.10", port))]

    def create_connection(address, timeout):
        calls["proxy"] += 1
        return _FakeSocket()

    def ssl_context_factory():
        return _FakeSSLContext()

    def https_head(host, timeout, context):
        calls["https"] += 1
        calls["tls"] = len(context.calls)
        return True, 200, ""

    diagnostics = NetworkDiagnostics(
        timeout=2.0, cache_seconds=30.0, getaddrinfo=getaddrinfo,
        create_connection=create_connection, ssl_context_factory=ssl_context_factory,
        https_head=https_head, clock=lambda: clock["now"],
    )
    return diagnostics, calls, clock


def test_network_diagnostics_observable_results_cache_and_proxy(tmp_path):
    diagnostics, calls, clock = _diagnostics(tmp_path)
    proxy = SimpleNamespace(type="http", host="proxy.local", port=8080)
    accounts = _accounts()
    state = {"acc-1": {
        "status": "failed", "last_successful_load": "2026-12-11T08:00:00+00:00",
        "failed_navigation_history": [{"ts": "2026-12-11T09:00:00+00:00", "detail": "loadFinished(False)"}],
        "renderer_crashes": [],
    }}
    recovery = {"events": [{"account_id": "acc-1", "kind": "load_failed", "ts": 1.0}]}
    first = diagnostics.run(accounts, proxy=proxy, page_states=state, recovery_snapshot=recovery)
    assert len(first) == 2
    result = first[0].to_dict()
    assert result["dns_ok"] and result["tls_ok"] and result["https_ok"]
    assert result["https_status"] == 200 and result["proxy_ok"] is True
    assert result["page_status"] == "failed"
    assert result["last_successful_load"].startswith("2026-12-11")
    assert result["recovery_attempts"] == 0
    assert result["connection_failure_timeline"][0]["kind"] == "load_failed"
    clock["now"] = 1.0
    second = diagnostics.run(accounts, proxy=proxy)
    assert second[0].cached is True
    assert calls["https"] == 1  # per-host cache prevents excessive requests
    proxy_only = diagnostics.run([], proxy=proxy)
    assert proxy_only[0].account_id == "__proxy__"
    history = DiagnosticsHistoryStore(tmp_path / "diagnostics.json")
    history.append(first)
    assert history.recent()[0]["account_id"] == "acc-1"
    assert history.latency_history("acc-1")


def test_network_diagnostics_dns_failure_and_no_tls_bypass(tmp_path):
    diagnostics, calls, _clock = _diagnostics(tmp_path, fail_dns=True)
    results = diagnostics.run(_accounts()[:1], proxy=None)
    assert results[0].dns_ok is False
    assert results[0].tls_ok is False
    assert results[0].https_ok is False
    assert "DNS" in results[0].tls_error
    assert results[0].ok is False
    assert calls["https"] == 0
    files = [
        ROOT / "whatsduo" / "core" / "phase6.py",
        ROOT / "whatsduo" / "desktop" / "phase6.py",
        ROOT / "whatsduo" / "core" / "performance.py",
    ]
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert "_create_unverified_context" not in source
        assert "CERT_NONE" not in source
        assert "ignore-certificate-errors" not in source
        assert "runJavaScript(" not in source
        assert "QWebEngineScript(" not in source


# -- Recovery ---------------------------------------------------------------

def test_recovery_policy_limits_loop_prevention_ready_reset_and_clear(tmp_path):
    manager = SessionRecoveryManager(
        tmp_path / "recovery.json",
        RecoveryPolicy(enabled=True, max_retries=2, interval_seconds=5, window_seconds=300),
    )
    manager.record("acc-1", "recovery_scheduled", automatic=True, ts=100.0)
    manager.record("acc-1", "recovery_attempt", automatic=True, ts=101.0)
    allowed, reason = manager.decide("acc-1", "load_failed", now=102.0)
    assert allowed is False and "limit" in reason
    manager.record("acc-1", "ready", outcome="recovered", ts=103.0)
    allowed, reason = manager.decide("acc-1", "load_failed", now=104.0)
    assert allowed is True and "1/2" in reason
    assert manager.snapshot()["counts"]["recovered"] == 1
    manager.clear("acc-1")
    assert manager.recent("acc-1") == []
    manager.set_policy(RecoveryPolicy(enabled=False))
    assert manager.decide("acc-1", "load_failed", now=200.0)[0] is False


def test_recovery_policy_from_settings_is_bounded():
    settings = AppSettings.from_dict({
        "recovery_enabled": False, "recovery_max_retries": 999,
        "recovery_interval_seconds": 0, "recovery_window_seconds": 1,
    })
    policy = RecoveryPolicy.from_settings(settings)
    assert policy.enabled is False
    assert policy.max_retries == 20
    assert policy.interval_seconds == 1
    assert policy.window_seconds == 30


# -- Performance ------------------------------------------------------------

def test_performance_collection_history_recommendations_and_proc_discovery(tmp_path):
    cpu = iter((0.0, 1.0))
    clock = iter((0.0, 1.0))
    collector = PerformanceCollector(
        self_rss=lambda: 2_000_000,
        pid_rss=lambda pid: 750_000 if pid else 0,
        dir_size=lambda path: 4096,
        process_cpu=lambda: next(cpu),
        clock=lambda: next(clock),
    )
    state = {
        "sessions": [{
            "account_id": "acc-1", "pid": 4242, "status": "ready",
            "is_loaded": True, "cache_path": "/tmp/cache",
        }],
        "unassigned_renderers": 2,
        "downloads": {"active": 1, "completed": 3},
        "recovery": {"counts": {"total": 4, "renderer_crash": 3}},
        "startup_ms": 12_000,
        "account_load_ms": 900,
    }
    sample = collector.collect(state)
    assert sample.app_rss_kb == 2_000_000
    assert sample.cpu_percent == pytest.approx(100.0)
    assert sample.renderer_count == 3
    assert sample.per_account["acc-1"]["measurable"] is True
    assert sample.cache_bytes == 4096
    assert sample.downloads_active == 1 and sample.downloads_completed == 3
    assert sample.renderer_crashes == 3 and sample.startup_ms == 12_000
    recommendations = performance_recommendations(sample, AppSettings(max_loaded_sessions=2))
    assert any("memory is high" in item.lower() for item in recommendations)
    assert any("startup took over 10 seconds" in item.lower() for item in recommendations)
    history = PerformanceHistoryStore(tmp_path / "perf.json", limit=5)
    for index in range(8):
        history.add(PerformanceSample(ts=float(index), app_rss_kb=index))
    assert len(history.samples()) == 5
    assert history.latest()["app_rss_kb"] == 7

    proc = tmp_path / "proc"
    mapped = proc / "101"
    mapped.mkdir(parents=True)
    (mapped / "cmdline").write_bytes(b"chromium\0--type=renderer\0--user-data-dir=/tmp/whatsduo/acc-1\0")
    (mapped / "statm").write_text("100 50 1 1 0 0 0\n", encoding="ascii")
    unassigned = proc / "102"
    unassigned.mkdir()
    (unassigned / "cmdline").write_bytes(b"chromium\0--type=renderer\0--user-data-dir=/tmp/whatsduo\0")
    (unassigned / "statm").write_text("100 25 1 1 0 0 0\n", encoding="ascii")
    other = proc / "103"
    other.mkdir()
    (other / "cmdline").write_bytes(b"chromium\0--type=gpu-process\0")
    (other / "statm").write_text("100 25 1 1 0 0 0\n", encoding="ascii")
    renderers = discover_renderers(["acc-1"], proc_root=proc, app_root="/tmp/whatsduo")
    assert len(renderers) == 2
    assert sum(1 for item in renderers if item["account_id"] == "acc-1") == 1
    assert sum(1 for item in renderers if not item["measurable"]) == 1


# -- Notification routing ---------------------------------------------------

def test_notification_routing_priority_context_suppression_and_privacy(tmp_path):
    store = NotificationRuleStore(tmp_path / "routing.json")
    low = NotificationRule(id="low", name="Low", priority=1)
    high = NotificationRule(
        id="high", name="Quiet", priority=10, account_id="acc-1",
        workspace_id="ws-business", notification_type="message",
        focus_mode="on", quiet_hours="active", app_state="hidden",
        show_desktop=False, suppress=True, play_sound=False,
        priority_level=2, route_to_center=False,
    )
    store.save_all([low, high])
    router = NotificationRouter(store)
    context = RoutingContext(
        account_id="acc-1", workspace_id="ws-business", notification_type="message",
        focus_mode=True, quiet_hours=True, app_state="hidden",
        deliver=True, redacted=True,
    )
    decision = router.evaluate(context)
    assert decision.matched_rule_id == "high"
    assert decision.suppress and not decision.show_desktop
    assert decision.play_sound is False and decision.route_to_center is False
    assert decision.priority == 2
    store.set_enabled(False)
    assert router.evaluate(context).show_desktop is True
    draft = build_draft(
        Account("acc-1", "Work"), AppSettings(hide_notification_previews=True),
        "Alice", "Private preview",
    )
    assert draft.redacted is True
    assert "Private preview" not in draft.body


def test_default_routing_rule_is_seeded_exactly_once(tmp_path):
    """Install/update bootstrap: one starter rule, and only ever one."""
    store = NotificationRuleStore(tmp_path / "routing.json")

    seeded = store.ensure_default_rule()
    assert seeded is not None
    assert seeded.id == "rule-default"
    assert store.list() == [seeded]

    # Every later start re-runs the bootstrap and must not stack up rules.
    assert store.ensure_default_rule() is None
    assert len(store.list()) == 1


def test_seeding_leaves_rules_the_user_already_has_untouched(tmp_path):
    store = NotificationRuleStore(tmp_path / "routing.json")
    mine = NotificationRule(id="mine", name="My rule", priority=7)
    store.save_all([mine])

    assert store.ensure_default_rule() is None
    rules = store.list()
    assert [rule.id for rule in rules] == ["mine"]
    assert rules[0].priority == 7


def test_a_deleted_default_rule_stays_deleted(tmp_path):
    store = NotificationRuleStore(tmp_path / "routing.json")
    assert store.ensure_default_rule() is not None
    store.save_all([])

    # Bootstrap already ran, so the user's choice of "no rules" is respected.
    assert store.ensure_default_rule() is None
    assert store.list() == []


def test_seeded_rule_changes_no_routing_behaviour(tmp_path):
    """The starter rule is a visible no-op, not a silent policy change."""
    store = NotificationRuleStore(tmp_path / "routing.json")
    router = NotificationRouter(store)
    context = RoutingContext(
        account_id="acc-1", workspace_id="ws", notification_type="message",
        focus_mode=False, quiet_hours=False, app_state="active",
        deliver=True, redacted=False,
    )
    before = router.evaluate(context)

    store.ensure_default_rule()

    after = router.evaluate(context)
    assert after.matched_rule_id == "rule-default"
    assert (after.show_desktop, after.suppress, after.play_sound,
            after.priority, after.route_to_center) == (
        before.show_desktop, before.suppress, before.play_sound,
        before.priority, before.route_to_center,
    )


def test_phase6_sources_respect_capability_boundaries():
    paths = [
        ROOT / "whatsduo" / "core" / "phase6.py",
        ROOT / "whatsduo" / "desktop" / "phase6.py",
        ROOT / "whatsduo" / "ui" / "phase6_panels.py",
        ROOT / "whatsduo" / "ui" / "phase6_dialogs.py",
    ]
    for path in paths:
        source = path.read_text(encoding="utf-8")
        for forbidden in (
            "runJavaScript(", "QWebEngineScript(", "cookieStore()",
            "_create_unverified_context", "CERT_NONE", "exec(", "eval(",
        ):
            assert forbidden not in source, (path, forbidden)
