"""Headless Qt tests for the Phase 4b workspace and Matrix prototype UI."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from whatsduo.core.accounts import AccountRegistry
from whatsduo.core.capabilities import MATRIX
from whatsduo.core.config import ConfigStore
from whatsduo.core.models import Account, AppSettings, ProxyConfig
from whatsduo.core.process_isolation import build_worker_plan
from whatsduo.desktop.isolated_workspace import IsolatedWorkspaceWindow, WorkerProcess
from whatsduo.providers.matrix import MatrixConnection, MatrixIdentity
from whatsduo.ui.matrix_dialog import DISCLOSURE, MatrixDialog


class FakeSecretStore:
    def __init__(self):
        self.values = {}

    def available(self):
        return True

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value

    def delete(self, key):
        return self.values.pop(key, None) is not None


def _config(tmp_path, *, enabled, proxies=False):
    store = ConfigStore(tmp_path / "data")
    config = store.load()
    config.settings.process_isolation_enabled = enabled
    if proxies:
        config.accounts[0].proxy = ProxyConfig("http", "one.local", 8080)
        config.accounts.append(Account(
            "acc-two", "Work", proxy=ProxyConfig("socks5", "two.local", 1080)
        ))
    store.save(config)
    return store, config


def test_worker_process_has_independent_chromium_environment(qapp, tmp_path):
    account = Account("acc-a", "Personal", proxy=ProxyConfig("http", "one.local", 8080))
    plan = build_worker_plan(account, AppSettings(process_isolation_enabled=True), tmp_path)
    worker = WorkerProcess(plan)
    env = worker.processEnvironment()
    assert "--proxy-server=http://one.local:8080" in env.value("QTWEBENGINE_CHROMIUM_FLAGS")
    assert "--disable-dev-shm-usage" in env.value("QTWEBENGINE_CHROMIUM_FLAGS")
    assert "--disable-quic" in env.value("QTWEBENGINE_CHROMIUM_FLAGS")
    assert "--disable-gpu" in env.value("QTWEBENGINE_CHROMIUM_FLAGS")
    assert "--disable-background-timer-throttling" in env.value("QTWEBENGINE_CHROMIUM_FLAGS")
    assert "--disable-renderer-backgrounding" in env.value("QTWEBENGINE_CHROMIUM_FLAGS")
    assert worker.program() == plan.argv()[0]
    assert worker.arguments() == plan.argv()[1:]
    assert worker.send("reload") is False  # no process launched in this test
    worker.deleteLater()


def test_disabled_workspace_explains_instead_of_offering_fake_controls(qapp, tmp_path):
    store, config = _config(tmp_path, enabled=False, proxies=True)
    window = IsolatedWorkspaceWindow(config, store, config.settings)
    assert window.plans() == []
    assert window.rows == {}
    assert window.status_label.text() == "Process isolation is disabled"
    window.launch_all()
    assert "Enable process isolation" in window.status_label.text()
    labels = [label.text() for label in window.findChildren(type(window.status_label))]
    assert any("Preferences" in text and "off" in text.lower() for text in labels)
    window.close()


def test_enabled_workspace_builds_one_plan_per_web_account(qapp, tmp_path):
    store, config = _config(tmp_path, enabled=True, proxies=True)
    window = IsolatedWorkspaceWindow(config, store, config.settings)
    plans = window.plans()
    assert len(plans) == 2
    assert plans[0].proxy_flag != plans[1].proxy_flag
    assert plans[0].profile_dir != plans[1].profile_dir
    assert all(Path(plan.profile_dir).parent.name == "isolated" for plan in plans)
    assert set(window.rows) == {plan.account_id for plan in plans}
    assert window.workers == {}  # construction never launches a browser
    window.close()


def test_matrix_dialog_discloses_scope_and_uses_secret_service(qapp, monkeypatch):
    import whatsduo.ui.matrix_dialog as module

    settings = AppSettings()
    secrets = FakeSecretStore()
    changes = []
    captured = {}

    def fake_verify(homeserver, token, opener=None):
        captured.update(homeserver=homeserver, token=token, opener=opener)
        return MatrixConnection(
            MatrixIdentity(homeserver, "@alice:example.org", "DEV"),
            ("!room:example.org",),
            MATRIX.capabilities.__dict__.copy(),
        )

    monkeypatch.setattr(module, "verify_connection", fake_verify)
    dialog = MatrixDialog(
        settings, secret_store=secrets,
        on_change=lambda: changes.append(True),
    )
    assert "does not read or send message content" in DISCLOSURE
    assert "Secret Service" in DISCLOSURE
    assert any(
        "does not read or send message content" in label.text()
        for label in dialog.findChildren(type(dialog.key_status))
    )
    dialog.homeserver.setText("matrix.example.org")
    dialog.token.setText("s3cret-token")
    dialog._verify()
    assert captured == {
        "homeserver": "https://matrix.example.org",
        "token": "s3cret-token",
        "opener": None,
    }
    assert secrets.values["matrix.access_token"] == "s3cret-token"
    assert dialog.token.text() == ""
    assert "s3cret-token" not in dialog.result_view.toPlainText()
    assert settings.matrix_homeserver == "https://matrix.example.org"
    assert changes == [True]
    assert "a token is stored" in dialog.key_status.text().lower()
    monkeypatch.setattr(module.QMessageBox, "information", lambda *args, **kwargs: None)
    dialog._clear_token()
    assert "matrix.access_token" not in secrets.values
    assert dialog.result_view.toPlainText() == ""
    dialog.close()
