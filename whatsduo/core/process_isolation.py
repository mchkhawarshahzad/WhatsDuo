"""Pure-Python planning and line protocol for per-account worker processes.

QtWebEngine proxy flags are process-wide. This module builds one launch plan
per account with its own Chromium flags, so a worker process can genuinely use
``Account.proxy``. It contains no Qt, no subprocess execution and no secrets:
plans carry only non-authenticated proxy host/port values and capability data.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .accounts import safe_account_id
from .capabilities import get_provider
from .models import Account, AppSettings, ProxyConfig

WORKER_PROTOCOL_VERSION = 1
WORKER_COMMANDS = frozenset({"show", "hide", "reload", "clear_data", "quit"})
BASE_CHROMIUM_FLAGS: tuple[str, ...] = (
    "--disable-dev-shm-usage",
    "--disable-background-networking",
    "--disable-breakpad",
    "--disable-crash-reporter",
    "--js-flags=--max-old-space-size=256",
    # Match the main process defaults; isolated workers must not silently
    # re-enable QUIC or GPU acceleration.
    "--disable-quic",
    "--disable-gpu",
)


class ProcessIsolationError(RuntimeError):
    pass


class WorkerProtocolError(ValueError):
    pass


def chromium_flags(proxy: ProxyConfig | None) -> tuple[str, ...]:
    """Return Chromium flags for one process; never includes credentials."""
    flag = proxy.chromium_flag() if proxy else None
    return (*BASE_CHROMIUM_FLAGS, flag) if flag else BASE_CHROMIUM_FLAGS


@dataclass(frozen=True)
class WorkerPlan:
    account_id: str
    account_name: str
    provider_id: str
    url: str
    profile_dir: str
    proxy_flag: str | None
    flags: tuple[str, ...]
    capabilities: dict[str, Any]
    allowed_hosts: tuple[str, ...]

    def argv(self, python_executable: str | None = None) -> list[str]:
        executable = python_executable or sys.executable
        return [
            executable,
            "-m",
            "whatsduo.worker",
            "--account-id",
            self.account_id,
            "--account-name",
            self.account_name,
            "--provider",
            self.provider_id,
            "--url",
            self.url,
            "--profile-dir",
            self.profile_dir,
        ]

    def environment(self) -> dict[str, str]:
        return {"QTWEBENGINE_CHROMIUM_FLAGS": " ".join(self.flags)}

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "account_name": self.account_name,
            "provider_id": self.provider_id,
            "url": self.url,
            "profile_dir": self.profile_dir,
            "proxy_flag": self.proxy_flag,
            "flags": list(self.flags),
            "capabilities": dict(self.capabilities),
            "allowed_hosts": list(self.allowed_hosts),
        }


def isolated_profile_dir(account_id: str, store_root: Path) -> Path:
    """Separate profile tree for worker processes; never share a live profile."""
    return Path(store_root) / "isolated" / safe_account_id(account_id)


def build_worker_plan(account: Account, settings: AppSettings, store_root: Path) -> WorkerPlan:
    provider = get_provider(account.provider)
    if not provider.capabilities.web_wrapper:
        raise ProcessIsolationError(
            f"Provider {provider.id!r} is not a QtWebEngine web-wrapper account"
        )
    proxy = account.proxy if settings.process_isolation_enabled else settings.global_proxy
    proxy_flag = proxy.chromium_flag() if proxy else None
    profile_dir = isolated_profile_dir(account.id, store_root)
    return WorkerPlan(
        account_id=account.id,
        account_name=account.name,
        provider_id=provider.id,
        url=provider.url,
        profile_dir=str(profile_dir),
        proxy_flag=proxy_flag,
        flags=chromium_flags(proxy),
        capabilities=asdict(provider.capabilities),
        allowed_hosts=provider.allowed_hosts,
    )


def worker_handshake(plan: WorkerPlan) -> dict[str, Any]:
    """Capability negotiation message emitted once by a worker at startup."""
    return {
        "type": "handshake",
        "version": WORKER_PROTOCOL_VERSION,
        "account_id": plan.account_id,
        "provider_id": plan.provider_id,
        "url": plan.url,
        "capabilities": dict(plan.capabilities),
        "allowed_hosts": list(plan.allowed_hosts),
        "process_isolation": True,
        "per_account_proxy": bool(plan.proxy_flag),
        "proxy_flag": plan.proxy_flag,
    }


def handshake_matches(message: dict[str, Any], plan: WorkerPlan) -> bool:
    return (
        message.get("type") == "handshake"
        and message.get("version") == WORKER_PROTOCOL_VERSION
        and message.get("account_id") == plan.account_id
        and message.get("provider_id") == plan.provider_id
        and message.get("process_isolation") is True
        and message.get("url") == plan.url
        and message.get("capabilities") == plan.capabilities
        and message.get("allowed_hosts") == list(plan.allowed_hosts)
        and message.get("proxy_flag") == plan.proxy_flag
        and message.get("per_account_proxy") == bool(plan.proxy_flag)
    )


def encode_worker_command(command: str, account_id: str) -> str:
    if command not in WORKER_COMMANDS:
        raise WorkerProtocolError(f"Unsupported worker command: {command!r}")
    return json.dumps(
        {
            "type": "command",
            "version": WORKER_PROTOCOL_VERSION,
            "command": command,
            "account_id": account_id,
        },
        separators=(",", ":"),
    ) + "\n"


def encode_worker_status(account_id: str, status: str) -> str:
    return json.dumps(
        {
            "type": "status",
            "version": WORKER_PROTOCOL_VERSION,
            "account_id": account_id,
            "status": status,
        },
        separators=(",", ":"),
    ) + "\n"


def parse_worker_message(line: str | bytes) -> dict[str, Any]:
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="replace")
    if len(line) > 8192:
        raise WorkerProtocolError("Worker message is too long")
    text = line.strip()
    if not text:
        raise WorkerProtocolError("Empty worker message")
    try:
        message = json.loads(text)
    except json.JSONDecodeError as exc:
        raise WorkerProtocolError("Invalid worker JSON") from exc
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise WorkerProtocolError("Worker message must be a typed object")
    if message.get("version") != WORKER_PROTOCOL_VERSION:
        raise WorkerProtocolError("Unsupported worker protocol version")
    return message
