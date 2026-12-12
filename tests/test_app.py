"""Pure-Python tests for application startup configuration."""

import os

from whatsduo import app as app_module
from whatsduo.core.chromium import is_normal_render_termination
from whatsduo.core.models import AppConfig, ProxyConfig


def test_configure_chromium_disables_quic_and_gpu_by_default(monkeypatch):
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    app_module._configure_chromium(AppConfig())
    flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
    assert "--disable-quic" in flags
    assert "--disable-gpu" in flags
    assert "--disable-dev-shm-usage" in flags
    assert "--disable-background-networking" in flags
    assert "--disable-breakpad" in flags
    assert "--disable-crash-reporter" in flags


def test_configure_chromium_uses_recovery_friendly_defaults(monkeypatch):
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    app_module._configure_chromium(AppConfig())
    flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
    assert "--disable-background-timer-throttling" in flags
    assert "--disable-renderer-backgrounding" in flags
    # 0 = Chromium's automatic V8 heap management, not the old 256 MB cap.
    assert not any(flag.startswith("--js-flags=") for flag in flags)
    assert "--js-flags=--max-old-space-size=256" not in flags


def test_configure_chromium_honours_performance_settings(monkeypatch):
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    config = AppConfig()
    config.settings.js_memory_mb = 1024
    config.settings.keep_background_pages_active = False
    app_module._configure_chromium(config)
    flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
    assert "--js-flags=--max-old-space-size=1024" in flags
    assert "--disable-background-timer-throttling" not in flags
    assert "--disable-renderer-backgrounding" not in flags
    assert "--disable-quic" in flags
    assert "--disable-gpu" in flags


def test_configure_chromium_includes_configured_proxy(monkeypatch):
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    config = AppConfig()
    config.settings.global_proxy = ProxyConfig("http", "proxy.local", 8080)
    app_module._configure_chromium(config)
    assert "--proxy-server=http://proxy.local:8080" in os.environ[
        "QTWEBENGINE_CHROMIUM_FLAGS"
    ].split()


def test_configure_chromium_respects_existing_environment(monkeypatch):
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--custom-flag")
    app_module._configure_chromium(AppConfig())
    assert os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] == "--custom-flag"


def test_normal_render_termination_handles_pyqt6_nested_enum():
    import enum

    class Termination(enum.Enum):
        NormalTerminationStatus = 0
        AbnormalTerminationStatus = 1
        CrashedTerminationStatus = 2

    class Page:
        RenderProcessTerminationStatus = Termination

    assert is_normal_render_termination(Page, Termination.NormalTerminationStatus) is True
    assert is_normal_render_termination(Page, Termination.CrashedTerminationStatus) is False
    assert is_normal_render_termination(Page, 0) is True

    class LegacyPage:
        NormalTerminationStatus = 0

    assert is_normal_render_termination(LegacyPage, 0) is True
    assert is_normal_render_termination(LegacyPage, 2) is False
