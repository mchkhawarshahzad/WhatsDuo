"""Pure-Python tests for application startup configuration."""

import os

from whatsduo import app as app_module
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
