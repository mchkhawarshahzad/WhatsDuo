"""Best-effort local renderer process inspection.

QtWebEngine does not expose a portable renderer PID through QWebEngineProfile.
This module reads only process command lines and ``statm`` from ``/proc``. It
never reads a profile's cookies, tokens, cache contents or message data. When
an account cannot be associated with a renderer process, the result says so
rather than inventing a per-account measurement.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterable

SAFE_ACCOUNT_TOKEN = re.compile(r"\bacc-[A-Za-z0-9]{1,32}\b")


def _read_cmdline(pid_dir: Path) -> list[str]:
    try:
        raw = (pid_dir / "cmdline").read_bytes()
    except OSError:
        return []
    return [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]


def _rss_kb(pid_dir: Path) -> int:
    try:
        fields = (pid_dir / "statm").read_text(encoding="ascii").split()
        return max(0, int(fields[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024))
    except (OSError, ValueError, IndexError):
        return 0


def _renderer_pid_dirs(proc_root: str | os.PathLike[str] = "/proc") -> Iterable[Path]:
    try:
        for child in Path(proc_root).iterdir():
            if child.name.isdigit():
                yield child
    except OSError:
        return


def discover_renderers(
    account_ids: Iterable[str] | None = None,
    *,
    proc_root: str | os.PathLike[str] = "/proc",
    app_root: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    """Return observable Chromium renderer processes.

    ``account_id`` is set only when a safe account token is present in the
    command line; otherwise the renderer is reported as unassigned. ``app_root``
    may be used to filter unrelated Chromium instances without persisting or
    logging the command line.
    """
    known = set(account_ids or [])
    root_text = str(app_root) if app_root else ""
    results: list[dict[str, Any]] = []
    for pid_dir in _renderer_pid_dirs(proc_root):
        args = _read_cmdline(pid_dir)
        if not args or not any(arg.startswith("--type=renderer") for arg in args):
            continue
        joined = "\0".join(args)
        if root_text and root_text not in joined and "whatsduo" not in joined.lower():
            continue
        tokens = [token for token in SAFE_ACCOUNT_TOKEN.findall(joined) if not known or token in known]
        account_id = tokens[0] if tokens else ""
        results.append({
            "pid": int(pid_dir.name),
            "rss_kb": _rss_kb(pid_dir),
            "account_id": account_id,
            "measurable": bool(account_id),
        })
    return results
