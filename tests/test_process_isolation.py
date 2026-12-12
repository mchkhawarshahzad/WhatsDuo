"""Pure-Python tests for per-account worker plans and the line protocol."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from whatsduo.core.capabilities import MATRIX, get_provider
from whatsduo.core.models import Account, AppSettings, ProxyConfig
from whatsduo.core.process_isolation import (
    WORKER_PROTOCOL_VERSION,
    ProcessIsolationError,
    WorkerProtocolError,
    build_worker_plan,
    chromium_flags,
    encode_worker_command,
    encode_worker_status,
    handshake_matches,
    isolated_profile_dir,
    parse_worker_message,
    worker_handshake,
)


def _settings(**overrides):
    settings = AppSettings(process_isolation_enabled=True)
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


def test_proxy_hosts_cannot_inject_chromium_flags_or_credentials():
    assert ProxyConfig.from_dict({
        "type": "http", "host": "proxy.local --enable-logging", "port": 8080
    }).type == "none"
    assert ProxyConfig.from_dict({
        "type": "http", "host": "user:pass@proxy.local", "port": 8080
    }).type == "none"
    assert ProxyConfig("http", "proxy.local --evil", 8080).chromium_flag() is None
    assert "password" not in ProxyConfig("http", "proxy.local", 8080).to_dict()


def test_each_isolated_account_gets_its_own_proxy_and_profile(tmp_path):
    settings = _settings(global_proxy=ProxyConfig("http", "global.local", 3128))
    a = Account("acc-a", "Personal", proxy=ProxyConfig("http", "one.local", 8080))
    b = Account("acc-b", "Work", proxy=ProxyConfig("socks5", "two.local", 1080))
    plan_a = build_worker_plan(a, settings, tmp_path)
    plan_b = build_worker_plan(b, settings, tmp_path)

    assert plan_a.proxy_flag == "--proxy-server=http://one.local:8080"
    assert plan_b.proxy_flag == "--proxy-server=socks5://two.local:1080"
    assert plan_a.flags != plan_b.flags
    assert "global.local" not in " ".join(plan_a.flags + plan_b.flags)
    assert "QTWEBENGINE_CHROMIUM_FLAGS" in plan_a.environment()
    assert plan_a.profile_dir == str(isolated_profile_dir("acc-a", tmp_path))
    assert plan_a.profile_dir != plan_b.profile_dir
    assert Path(plan_a.profile_dir).parent.name == "isolated"
    assert plan_a.argv()[1:3] == ["-m", "whatsduo.worker"]
    assert "--account-name" in plan_a.argv()
    assert "Personal" in plan_a.argv()
    assert all("secret" not in flag.lower() for flag in plan_a.flags)


def test_isolation_off_plans_use_process_wide_global_proxy(tmp_path):
    settings = AppSettings(
        process_isolation_enabled=False,
        global_proxy=ProxyConfig("http", "global.local", 3128),
    )
    account = Account("acc-a", "Personal", proxy=ProxyConfig("http", "one.local", 8080))
    plan = build_worker_plan(account, settings, tmp_path)
    assert plan.proxy_flag == "--proxy-server=http://global.local:3128"


def test_non_web_provider_cannot_become_a_worker(tmp_path):
    account = Account("acc-m", "Matrix", provider=MATRIX.id)
    with pytest.raises(ProcessIsolationError):
        build_worker_plan(account, _settings(), tmp_path)
    assert get_provider("matrix").capabilities.web_wrapper is False


def test_handshake_negotiates_capabilities_and_effective_proxy(tmp_path):
    account = Account("acc-a", "Personal", proxy=ProxyConfig("http", "one.local", 8080))
    plan = build_worker_plan(account, _settings(), tmp_path)
    handshake = worker_handshake(plan)
    assert handshake["version"] == WORKER_PROTOCOL_VERSION
    assert handshake["process_isolation"] is True
    assert handshake["per_account_proxy"] is True
    assert handshake["proxy_flag"] == plan.proxy_flag
    assert handshake["capabilities"]["web_wrapper"] is True
    assert handshake_matches(handshake, plan)
    tampered = dict(handshake, capabilities={"web_wrapper": False})
    assert handshake_matches(tampered, plan) is False
    wrong_proxy = dict(handshake, proxy_flag="--proxy-server=http://evil.local:9")
    assert handshake_matches(wrong_proxy, plan) is False


def test_line_protocol_is_bounded_and_typed():
    assert parse_worker_message(encode_worker_command("clear_data", "acc-a"))["command"] == "clear_data"
    line = encode_worker_command("reload", "acc-a")
    assert line.endswith("\n")
    message = parse_worker_message(line.encode())
    assert message["command"] == "reload"
    assert message["account_id"] == "acc-a"
    status = parse_worker_message(encode_worker_status("acc-a", "ready"))
    assert status["status"] == "ready"
    with pytest.raises(WorkerProtocolError):
        encode_worker_command("inject", "acc-a")
    with pytest.raises(WorkerProtocolError):
        parse_worker_message("not json")
    with pytest.raises(WorkerProtocolError):
        parse_worker_message(json.dumps({"type": "command", "version": 99}))
    with pytest.raises(WorkerProtocolError):
        parse_worker_message("x" * 9000)


def test_base_flags_are_hardening_only_and_never_credentialed():
    flags = chromium_flags(None)
    assert "--disable-dev-shm-usage" in flags
    assert "--disable-quic" in flags
    assert "--disable-gpu" in flags
    assert "--disable-background-timer-throttling" in flags
    assert "--disable-renderer-backgrounding" in flags
    assert "--js-flags=--max-old-space-size=256" not in flags
    assert not any(flag.startswith("--js-flags=") for flag in flags)
    assert all(not flag.startswith("--proxy-server=") for flag in flags)
    assert all("password" not in flag and "token" not in flag for flag in flags)


def test_worker_flags_follow_performance_settings():
    settings = _settings(js_memory_mb=1024, keep_background_pages_active=False)
    flags = chromium_flags(None, settings)
    assert "--js-flags=--max-old-space-size=1024" in flags
    assert "--disable-background-timer-throttling" not in flags
    assert "--disable-renderer-backgrounding" not in flags
    assert "--disable-quic" in flags
    assert "--disable-gpu" in flags


def test_worker_cli_rejects_api_only_provider_before_importing_qt():
    root = Path(__file__).resolve().parents[1]
    env = {"PYTHONPATH": str(root)}
    result = subprocess.run(
        [
            sys.executable, "-m", "whatsduo.worker",
            "--account-id", "acc-a", "--account-name", "Personal",
            "--provider", "matrix", "--url", "", "--profile-dir", "/tmp/never-created",
        ],
        cwd=root, env=env, capture_output=True, text=True, check=False, timeout=10,
    )
    assert result.returncode == 2
    message = json.loads(result.stdout.strip())
    assert message["type"] == "error"
    assert "web wrapper" in message["message"]
    assert not Path("/tmp/never-created").exists()
    assert "PyQt6" not in result.stderr


def test_worker_help_does_not_require_qt_runtime():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "whatsduo.worker", "--help"],
        cwd=root, env={"PYTHONPATH": str(root)},
        capture_output=True, text=True, check=False, timeout=10,
    )
    assert result.returncode == 0
    assert "--account-id" in result.stdout
    assert "--profile-dir" in result.stdout
