"""Standalone QtWebEngine worker for one account (Phase 4b isolated workspace).

Invoked by :mod:`whatsduo.desktop.isolated_workspace`; the parent sets
``QTWEBENGINE_CHROMIUM_FLAGS`` *before* this process starts, giving this
account a genuinely independent proxy configuration.

IPC is line-delimited JSON on stdin/stdout. It carries only account metadata,
capability negotiation and load status — never cookies, tokens or message
content. The worker does not access Secret Service or the application config.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import weakref
from pathlib import Path
from typing import Any

from .core.process_isolation import (
    WORKER_PROTOCOL_VERSION,
    WorkerPlan,
    parse_worker_message,
    worker_handshake,
)

log = logging.getLogger(__name__)


class _StdinPoller:
    """Small poll-based stdin reader; avoids QSocketNotifier portability traps."""

    def __init__(self, on_command: Any) -> None:
        self.on_command = on_command
        self.buffer = b""

    def poll(self) -> None:
        from PyQt6.QtCore import QTimer

        try:
            import select

            while select.select([sys.stdin], [], [], 0)[0]:
                chunk = os.read(sys.stdin.fileno(), 4096)
                if not chunk:
                    QTimer.singleShot(0, lambda: self.on_command("quit"))
                    return
                self.buffer += chunk
                if len(self.buffer) > 65536:
                    self.buffer = b""
                    return
                while b"\n" in self.buffer:
                    raw, self.buffer = self.buffer.split(b"\n", 1)
                    try:
                        message = parse_worker_message(raw)
                    except ValueError:
                        continue
                    if message.get("type") == "command":
                        self.on_command(str(message.get("command", "")))
        except (OSError, ValueError):
            QTimer.singleShot(0, lambda: self.on_command("quit"))


def _emit(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="WhatsDuo isolated account worker")
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--account-name", default="")
    parser.add_argument("--provider", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--profile-dir", required=True)
    return parser.parse_args(argv)


def _plan(args: argparse.Namespace) -> WorkerPlan:
    from .core.capabilities import get_provider

    provider = get_provider(args.provider)
    if not provider.capabilities.web_wrapper:
        raise ValueError("Worker provider must be a QtWebEngine web wrapper")
    if args.url != provider.url:
        raise ValueError("Worker URL does not match its provider")
    profile_dir = Path(args.profile_dir).resolve()
    flags = tuple(
        flag for flag in os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split()
        if not flag.startswith("--proxy-server=")
    )
    # The proxy flag is inherited from the parent environment. Re-add only a
    # non-authenticated Chromium proxy flag for the handshake; no credentials.
    proxy_flag = next(
        (flag for flag in os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split()
         if flag.startswith("--proxy-server=")),
        None,
    )
    from dataclasses import asdict

    return WorkerPlan(
        account_id=args.account_id,
        account_name=args.account_name[:64] or args.account_id,
        provider_id=provider.id,
        url=provider.url,
        profile_dir=str(profile_dir),
        proxy_flag=proxy_flag,
        flags=flags + ((proxy_flag,) if proxy_flag else ()),
        capabilities=asdict(provider.capabilities),
        allowed_hosts=provider.allowed_hosts,
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    args = _parse_args(list(argv) if argv is not None else sys.argv[1:])
    try:
        plan = _plan(args)
    except Exception as exc:
        _emit({"type": "error", "version": WORKER_PROTOCOL_VERSION, "message": str(exc)})
        return 2

    # Chromium flags are already in the environment before any Qt import.
    from PyQt6.QtCore import QTimer, QUrl
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWidgets import QApplication

    from .desktop.session import ExternalLinkPage
    from .core.capabilities import get_provider
    from .core.chromium import is_normal_render_termination

    app = QApplication([])
    app.setApplicationName(f"WhatsDuo Worker {plan.account_id}")
    profile_dir = Path(plan.profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        profile_dir.chmod(0o700)
    profile = QWebEngineProfile(f"whatsduo-worker-{plan.account_id}", app)
    profile.setPersistentStoragePath(str(profile_dir))
    profile.setCachePath(str(profile_dir / "cache"))
    profile.setPersistentCookiesPolicy(
        QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
    )
    view = QWebEngineView()
    page = ExternalLinkPage(profile, get_provider(plan.provider_id), view)
    view.setPage(page)
    view.setWindowTitle(f"{plan.account_name} — isolated {plan.provider_id}")
    view.resize(1100, 740)
    retry_timer = QTimer()
    retry_timer.setSingleShot(True)
    retry_attempts = [0]
    retry_delays = (1, 3, 9, 27, 81)

    def schedule_retry() -> None:
        delay_ms = retry_delays[min(retry_attempts[0], len(retry_delays) - 1)] * 1000
        retry_attempts[0] += 1
        retry_timer.start(delay_ms)

    view_ref = weakref.ref(view)
    retry_url = QUrl(plan.url)

    def reload_after_retry() -> None:
        widget = view_ref()
        if widget is not None:
            widget.load(retry_url)

    retry_timer.timeout.connect(reload_after_retry)

    def on_load_finished(ok: bool) -> None:
        _emit({
            "type": "status", "version": WORKER_PROTOCOL_VERSION,
            "account_id": plan.account_id,
            "status": "page ready" if ok else "page failed",
        })
        if ok:
            retry_timer.stop()
            retry_attempts[0] = 0
        else:
            schedule_retry()

    page.loadFinished.connect(on_load_finished)
    terminated = getattr(page, "renderProcessTerminated", None)
    if terminated is not None:
        def on_render_terminated(status, exit_code) -> None:
            if not is_normal_render_termination(QWebEnginePage, status):
                schedule_retry()
        terminated.connect(on_render_terminated)
    view.load(QUrl(plan.url))
    view.show()
    _emit(worker_handshake(plan))

    def on_command(command: str) -> None:
        if command == "show":
            view.show()
            view.raise_()
        elif command == "hide":
            view.hide()
        elif command == "reload":
            retry_timer.stop()
            retry_attempts[0] = 0
            view.reload()
        elif command == "clear_data":
            retry_timer.stop()
            profile.clearHttpCache()
            cookie_store = profile.cookieStore()
            if cookie_store is not None:
                cookie_store.deleteAllCookies()
            view.setUrl(QUrl("about:blank"))
            _emit({
                "type": "status", "version": WORKER_PROTOCOL_VERSION,
                "account_id": plan.account_id, "status": "data cleared",
            })
        elif command == "quit":
            app.quit()

    poller = _StdinPoller(on_command)
    timer = QTimer()
    timer.timeout.connect(poller.poll)
    timer.start(100)
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
