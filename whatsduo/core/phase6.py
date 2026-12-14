"""Pure-Python Phase 6 services.

This module contains no Qt, no WebEngine and no network side effects at import
time. It provides the local, versioned, testable domain layer for the command
registry, workspaces, notification routing, scheduling, session recovery,
performance sampling and network diagnostics. Qt adapters live in
``whatsduo.desktop.phase6`` and dialogs in ``whatsduo.ui.phase6_dialogs``.
"""

from __future__ import annotations

import copy
import datetime as dt
import http.client
import json
import logging
import os
import re
import socket
import ssl
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .capabilities import get_provider
from .state_store import AtomicStateStore

log = logging.getLogger(__name__)

PHASE6_STATE_VERSION = 1
SAFE_LOCAL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
VALID_THEMES = {"inherit", "system", "light", "dark"}
VALID_STARTUP = {"inherit", "show", "hide", "minimize"}
VALID_ROUTING_FOCUS = {"any", "on", "off"}
VALID_APP_STATES = {"any", "active", "hidden", "locked"}
VALID_SCHEDULE_ACTIONS = {"workspace", "focus_on", "focus_off", "notifications_off"}


def _text(value: Any, default: str = "", limit: int = 160) -> str:
    if not isinstance(value, str):
        return default
    return " ".join(value.replace("\x00", "").split())[:limit] or default


def _bounded_text(value: Any, default: str = "", limit: int = 4096) -> str:
    if not isinstance(value, str):
        return default
    return value.replace("\x00", "")[:limit]


def _int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return default


def _string_list(value: Any, limit: int = 100) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value[:limit]:
        clean = _text(item, "", 64)
        if clean and clean not in result:
            result.append(clean)
    return result


def _id(value: Any, prefix: str) -> str:
    text = _text(value, "", 64)
    return text if SAFE_LOCAL_ID.fullmatch(text) else f"{prefix}-{uuid.uuid4().hex[:12]}"


def _now() -> float:
    return time.time()


def _iso(ts: float | None = None) -> str:
    return dt.datetime.fromtimestamp(_now() if ts is None else ts, dt.timezone.utc).isoformat()


def _sanitised_error(exc: BaseException, limit: int = 200) -> str:
    return " ".join(str(exc).split())[:limit]


def _fuzzy_score(query: str, text: str) -> int:
    needle = query.casefold().strip()
    haystack = text.casefold()
    if not needle:
        return 0
    if needle == haystack:
        return 120
    if haystack.startswith(needle):
        return 95
    if needle in haystack:
        return 75
    positions: list[int] = []
    index = 0
    for position, char in enumerate(haystack):
        if index < len(needle) and char == needle[index]:
            positions.append(position)
            index += 1
    if index == len(needle):
        bonus = 12 if positions and positions[0] == 0 else 0
        return 35 + max(0, 12 - (positions[-1] - positions[0])) + bonus
    return 0


# -- Command Center ---------------------------------------------------------

@dataclass(frozen=True)
class Command:
    id: str
    name: str
    description: str = ""
    category: str = "General"
    keywords: tuple[str, ...] = ()
    shortcut: str = ""
    callback: Callable[[], Any] | None = None
    available: Callable[[dict[str, Any]], bool] | None = None


@dataclass(frozen=True)
class CommandMatch:
    command: Command
    score: int
    reason: str = ""


class CommandUsageStore:
    """Bounded local command usage: counts and most-recent IDs."""

    def __init__(self, path: Path) -> None:
        self.store = AtomicStateStore(path, default={"counts": {}, "recent": []})

    def counts(self) -> dict[str, int]:
        raw = self.store.load().get("counts", {})
        return {str(k): max(0, int(v)) for k, v in raw.items() if isinstance(k, str)} if isinstance(raw, dict) else {}

    def recent(self) -> list[str]:
        raw = self.store.load().get("recent", [])
        return _string_list(raw, 50)

    def record(self, command_id: str) -> None:
        document = self.store.load()
        counts = document.get("counts") if isinstance(document.get("counts"), dict) else {}
        recent = _string_list(document.get("recent"), 50)
        counts[command_id] = int(counts.get(command_id, 0)) + 1
        recent = [command_id] + [item for item in recent if item != command_id]
        document["counts"] = dict(list(counts.items())[:200])
        document["recent"] = recent[:50]
        self.store.save(document)


class CommandRegistry:
    """Central, UI-independent command registration and fuzzy search."""

    def __init__(self, usage_store: CommandUsageStore | None = None) -> None:
        self._commands: dict[str, Command] = {}
        self._usage = usage_store
        self._counts: dict[str, int] = {}
        self._recent: list[str] = []
        self.last_error = ""
        if self._usage is not None:
            self._counts = self._usage.counts()
            self._recent = self._usage.recent()

    def register(self, command: Command) -> None:
        command_id = _text(command.id, "", 64)
        name = _text(command.name, "", 160)
        if not command_id or not name:
            raise ValueError("A command needs an id and a name")
        clean = Command(
            id=command_id,
            name=name,
            description=_bounded_text(command.description, "", 512),
            category=_text(command.category, "General", 64),
            keywords=tuple(_string_list(list(command.keywords), 20)),
            shortcut=_text(command.shortcut, "", 64),
            callback=command.callback,
            available=command.available,
        )
        self._commands[clean.id] = clean

    def unregister(self, command_id: str) -> bool:
        return self._commands.pop(command_id, None) is not None

    def get(self, command_id: str) -> Command | None:
        return self._commands.get(command_id)

    def commands(self) -> list[Command]:
        return list(self._commands.values())

    def is_available(self, command: Command, context: dict[str, Any] | None = None) -> bool:
        if command.available is None:
            return True
        try:
            return bool(command.available(context or {}))
        except Exception as exc:
            log.debug("Command availability failed for %s: %s", command.id, exc)
            return False

    def record_usage(self, command_id: str) -> None:
        self._counts[command_id] = self._counts.get(command_id, 0) + 1
        self._recent = [command_id] + [item for item in self._recent if item != command_id]
        self._recent = self._recent[:50]
        if self._usage is not None:
            self._usage.record(command_id)

    def execute(self, command_id: str, context: dict[str, Any] | None = None) -> bool:
        command = self.get(command_id)
        self.last_error = ""
        if command is None or not self.is_available(command, context) or command.callback is None:
            self.last_error = "Command is unavailable"
            return False
        try:
            command.callback()
        except Exception as exc:
            self.last_error = _sanitised_error(exc)
            log.warning("Command %s failed: %s", command_id, self.last_error)
            return False
        self.record_usage(command_id)
        return True

    def frequent(self, limit: int = 8) -> list[str]:
        return sorted(self._counts, key=lambda key: (-self._counts[key], key))[:limit]

    def recent(self, limit: int = 8) -> list[str]:
        return self._recent[:limit]

    def _context_blob(self, context: dict[str, Any] | None) -> str:
        if not context:
            return ""
        parts = []
        for key, value in context.items():
            if isinstance(value, bool) and value:
                parts.append(str(key))
            elif isinstance(value, (str, int, float)) and str(value):
                parts.append(f"{key} {value}")
            elif isinstance(value, (list, tuple)) and value:
                parts.append(f"{key} {len(value)}")
        return " ".join(parts).casefold()

    def suggestions(self, context: dict[str, Any] | None = None, limit: int = 10) -> list[CommandMatch]:
        blob = self._context_blob(context)
        frequent = self.frequent(limit)
        recent = self.recent(limit)
        candidates: dict[str, CommandMatch] = {}
        for rank, command_id in enumerate(recent):
            command = self.get(command_id)
            if command and self.is_available(command, context):
                candidates[command.id] = CommandMatch(command, 60 - rank, "recent")
        for rank, command_id in enumerate(frequent):
            command = self.get(command_id)
            if command and self.is_available(command, context):
                match = candidates.get(command.id)
                score = 50 - rank + (match.score if match else 0)
                candidates[command.id] = CommandMatch(command, score, "frequent" if not match else "recent + frequent")
        for command in self.commands():
            if not self.is_available(command, context):
                continue
            haystack = " ".join((command.id, command.name, command.category, " ".join(command.keywords))).casefold()
            if blob and any(token and token in haystack for token in blob.split()):
                match = candidates.get(command.id)
                candidates[command.id] = CommandMatch(
                    command, (match.score if match else 20) + 25, "context" if not match else match.reason + " + context"
                )
        return sorted(candidates.values(), key=lambda item: (-item.score, item.command.name))[:limit]

    def search(self, query: str, context: dict[str, Any] | None = None, limit: int = 60) -> list[CommandMatch]:
        context = context or {}
        blob = self._context_blob(context)
        matches: list[CommandMatch] = []
        for command in self.commands():
            if not self.is_available(command, context):
                continue
            score = _fuzzy_score(query, command.name)
            score = max(score, _fuzzy_score(query, command.id) - 5)
            for keyword in command.keywords:
                score = max(score, _fuzzy_score(query, keyword) - 10)
            score = max(score, _fuzzy_score(query, command.category) - 20)
            if not query.strip():
                score = 10
            if score <= 0:
                continue
            score += min(self._counts.get(command.id, 0), 5)
            if command.id in self._recent[:5]:
                score += 8
            if blob and any(token and token in command.id.casefold() for token in blob.split()):
                score += 12
            matches.append(CommandMatch(command, score, "match" if query.strip() else "all"))
        return sorted(matches, key=lambda item: (-item.score, item.command.category, item.command.name))[:limit]


# -- Workspace profiles -----------------------------------------------------

@dataclass
class WorkspaceProfile:
    id: str
    name: str
    account_ids: list[str] = field(default_factory=list)
    account_order: list[str] = field(default_factory=list)
    include_all: bool = False
    notification_policy: dict[str, bool] = field(default_factory=lambda: {"desktop": True, "sound": True, "center": True})
    focus_mode: str = "inherit"
    theme: str = "inherit"
    window_layout: dict[str, Any] = field(default_factory=dict)
    account_mute: dict[str, bool] = field(default_factory=dict)
    startup_behavior: str = "inherit"
    preferred_account_id: str = ""
    shortcuts: dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=_now)
    updated_at: float = field(default_factory=_now)

    @classmethod
    def from_dict(cls, data: Any, known_account_ids: Iterable[str] | None = None) -> "WorkspaceProfile":
        raw = data if isinstance(data, dict) else {}
        known = list(known_account_ids or [])
        ids = [item for item in _string_list(raw.get("account_ids"), 100) if not known or item in known]
        order = [item for item in _string_list(raw.get("account_order"), 100) if item in ids]
        order += [item for item in ids if item not in order]
        focus = _text(raw.get("focus_mode"), "inherit", 16).lower()
        if focus not in {"inherit", "on", "off"}:
            focus = "inherit"
        theme = _text(raw.get("theme"), "inherit", 16).lower()
        if theme not in VALID_THEMES:
            theme = "inherit"
        startup = _text(raw.get("startup_behavior"), "inherit", 16).lower()
        if startup not in VALID_STARTUP:
            startup = "inherit"
        policy_raw = raw.get("notification_policy") if isinstance(raw.get("notification_policy"), dict) else {}
        policy = {key: _bool(policy_raw.get(key), True) for key in ("desktop", "sound", "center")}
        mute_raw = raw.get("account_mute") if isinstance(raw.get("account_mute"), dict) else {}
        mute = {str(key): bool(value) for key, value in list(mute_raw.items())[:100] if isinstance(key, str)}
        layout_raw = raw.get("window_layout") if isinstance(raw.get("window_layout"), dict) else {}
        layout = {
            "always_on_top": _bool(layout_raw.get("always_on_top"), False),
            "navbar_expanded": _bool(layout_raw.get("navbar_expanded"), True),
            "width": _int(layout_raw.get("width"), 1240, 640, 3840),
            "height": _int(layout_raw.get("height"), 780, 480, 2160),
            "maximized": _bool(layout_raw.get("maximized"), False),
        }
        shortcuts_raw = raw.get("shortcuts") if isinstance(raw.get("shortcuts"), dict) else {}
        shortcuts = {str(k)[:64]: str(v)[:64] for k, v in list(shortcuts_raw.items())[:30] if isinstance(k, str) and isinstance(v, str)}
        return cls(
            id=_id(raw.get("id"), "ws"),
            name=_text(raw.get("name"), "Workspace", 64),
            account_ids=ids,
            account_order=order,
            include_all=_bool(raw.get("include_all"), "account_ids" not in raw),
            notification_policy=policy,
            focus_mode=focus,
            theme=theme,
            window_layout=layout,
            account_mute=mute,
            startup_behavior=startup,
            preferred_account_id=_text(raw.get("preferred_account_id"), "", 64),
            shortcuts=shortcuts,
            created_at=float(raw.get("created_at") or _now()),
            updated_at=float(raw.get("updated_at") or _now()),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "account_ids": list(self.account_ids),
            "account_order": list(self.account_order),
            "include_all": self.include_all,
            "notification_policy": dict(self.notification_policy),
            "focus_mode": self.focus_mode,
            "theme": self.theme,
            "window_layout": dict(self.window_layout),
            "account_mute": dict(self.account_mute),
            "startup_behavior": self.startup_behavior,
            "preferred_account_id": self.preferred_account_id,
            "shortcuts": dict(self.shortcuts),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


EXAMPLE_WORKSPACE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {"name": "Personal", "focus_mode": "inherit", "theme": "system",
     "notification_policy": {"desktop": True, "sound": True, "center": True}},
    {"name": "Business", "focus_mode": "off", "theme": "light",
     "notification_policy": {"desktop": True, "sound": False, "center": True}},
    {"name": "Development", "focus_mode": "inherit", "theme": "dark",
     "notification_policy": {"desktop": False, "sound": False, "center": True}},
    {"name": "Customer Support", "focus_mode": "off", "theme": "light",
     "notification_policy": {"desktop": True, "sound": True, "center": True}},
    {"name": "Client Management", "focus_mode": "inherit", "theme": "system",
     "notification_policy": {"desktop": True, "sound": False, "center": True}},
)


@dataclass
class WorkspaceView:
    profile: WorkspaceProfile
    visible_accounts: list[Any]
    theme: str
    focus_mode: bool | None
    notification_policy: dict[str, bool]
    account_mute: dict[str, bool]
    window_layout: dict[str, Any]
    shortcuts: dict[str, str]
    preferred_account_id: str
    startup_behavior: str


def _migrate_workspaces(document: dict[str, Any], version: int) -> dict[str, Any]:
    if version < 1:
        document.setdefault("active_workspace_id", "")
        document.setdefault("history", [])
        for workspace in document.get("workspaces", []) if isinstance(document.get("workspaces"), list) else []:
            workspace.setdefault("id", f"ws-{uuid.uuid4().hex[:12]}")
            workspace.setdefault("focus_mode", "inherit")
            workspace.setdefault("theme", "inherit")
            if "include_all" not in workspace:
                workspace["include_all"] = "account_ids" not in workspace
    return document


class WorkspaceStore:
    """Versioned workspace document. Switching never mutates account storage."""

    def __init__(self, path: Path) -> None:
        self.store = AtomicStateStore(
            path,
            default={"active_workspace_id": "", "workspaces": [], "history": [], "manual_override": False},
            migrate=_migrate_workspaces,
        )

    def _document(self) -> dict[str, Any]:
        return self.store.load()

    def _profiles(self, document: dict[str, Any], accounts: Iterable[Any] | None = None) -> list[WorkspaceProfile]:
        known = [str(getattr(account, "id", "")) for account in accounts or []]
        raw = document.get("workspaces") if isinstance(document.get("workspaces"), list) else []
        return [WorkspaceProfile.from_dict(item, known) for item in raw[:50]]

    def ensure_default(self, accounts: Iterable[Any]) -> WorkspaceProfile:
        document = self._document()
        profiles = self._profiles(document, accounts)
        if profiles:
            return self.active_profile(accounts)
        ids = [str(getattr(account, "id", "")) for account in accounts]
        default = WorkspaceProfile(
            id="ws-default", name="Default", account_ids=ids,
            account_order=list(ids), include_all=False,
        )
        document["workspaces"] = [default.to_dict()]
        document["active_workspace_id"] = default.id
        document["history"] = [{"ts": _now(), "action": "created", "workspace_id": default.id}]
        document["examples_created"] = True
        self.store.save(document)
        self.create_examples(list(accounts))
        return default

    def list(self, accounts: Iterable[Any] | None = None) -> list[WorkspaceProfile]:
        return self._profiles(self._document(), accounts)

    def get(self, workspace_id: str, accounts: Iterable[Any] | None = None) -> WorkspaceProfile | None:
        for profile in self.list(accounts):
            if profile.id == workspace_id:
                return profile
        return None

    def active_id(self) -> str:
        return _text(self._document().get("active_workspace_id"), "", 64)

    def active_profile(self, accounts: Iterable[Any] | None = None) -> WorkspaceProfile:
        document = self._document()
        profiles = self._profiles(document, accounts)
        active = document.get("active_workspace_id")
        for profile in profiles:
            if profile.id == active:
                return profile
        return profiles[0] if profiles else self.ensure_default(accounts or [])

    def _save_profiles(self, document: dict[str, Any], profiles: list[WorkspaceProfile]) -> None:
        document["workspaces"] = [profile.to_dict() for profile in profiles[:50]]
        self.store.save(document)

    def create(self, name: str, accounts: Iterable[Any], *, source: WorkspaceProfile | None = None) -> WorkspaceProfile:
        document = self._document()
        profiles = self._profiles(document, accounts)
        clean = _text(name, "New workspace", 64)
        existing = {profile.name.casefold() for profile in profiles}
        suffix = 2
        base = clean
        while clean.casefold() in existing:
            clean = f"{base} {suffix}"
            suffix += 1
        ids = [str(getattr(account, "id", "")) for account in accounts]
        profile = WorkspaceProfile(
            id=f"ws-{uuid.uuid4().hex[:12]}",
            name=clean,
            account_ids=list(source.account_ids if source else ids),
            account_order=list(source.account_order if source else ids),
            include_all=bool(source.include_all) if source else False,
            notification_policy=dict(source.notification_policy) if source else {"desktop": True, "sound": True, "center": True},
            focus_mode=source.focus_mode if source else "inherit",
            theme=source.theme if source else "inherit",
            window_layout=dict(source.window_layout) if source else {},
            account_mute=dict(source.account_mute) if source else {},
            startup_behavior=source.startup_behavior if source else "inherit",
            preferred_account_id=source.preferred_account_id if source else "",
            shortcuts=dict(source.shortcuts) if source else {},
        )
        profiles.append(profile)
        self._save_profiles(document, profiles)
        return profile

    def create_examples(self, accounts: Iterable[Any]) -> list[WorkspaceProfile]:
        """Create the documented starter profiles without changing the active one."""
        account_list = list(accounts)
        ids = [str(getattr(account, "id", "")) for account in account_list]
        existing = {profile.name.casefold() for profile in self.list(account_list)}
        created: list[WorkspaceProfile] = []
        for template in EXAMPLE_WORKSPACE_TEMPLATES:
            if str(template["name"]).casefold() in existing:
                continue
            profile = self.create(str(template["name"]), account_list)
            profile.focus_mode = str(template["focus_mode"])
            profile.theme = str(template["theme"])
            profile.notification_policy = dict(template["notification_policy"])
            profile.account_ids = list(ids)
            profile.account_order = list(ids)
            self.update(profile, account_list)
            created.append(profile)
        return created

    def duplicate(self, workspace_id: str, accounts: Iterable[Any]) -> WorkspaceProfile | None:
        source = self.get(workspace_id, accounts)
        if source is None:
            return None
        return self.create(f"{source.name} copy", accounts, source=source)

    def rename(self, workspace_id: str, name: str, accounts: Iterable[Any]) -> bool:
        document = self._document()
        profiles = self._profiles(document, accounts)
        for profile in profiles:
            if profile.id == workspace_id:
                profile.name = _text(name, profile.name, 64)
                profile.updated_at = _now()
                self._save_profiles(document, profiles)
                return True
        return False

    def update(self, profile: WorkspaceProfile, accounts: Iterable[Any]) -> None:
        document = self._document()
        profiles = self._profiles(document, accounts)
        known = {str(getattr(account, "id", "")) for account in accounts}
        profile.account_ids = [item for item in profile.account_ids if item in known]
        profile.account_order = [item for item in profile.account_order if item in profile.account_ids]
        profile.account_order += [item for item in profile.account_ids if item not in profile.account_order]
        profile.updated_at = _now()
        for index, existing in enumerate(profiles):
            if existing.id == profile.id:
                profiles[index] = profile
                break
        else:
            profiles.append(profile)
        self._save_profiles(document, profiles)

    def delete(self, workspace_id: str, accounts: Iterable[Any]) -> bool:
        document = self._document()
        profiles = self._profiles(document, accounts)
        if len(profiles) <= 1:
            return False
        profiles = [profile for profile in profiles if profile.id != workspace_id]
        if document.get("active_workspace_id") == workspace_id:
            document["active_workspace_id"] = profiles[0].id
        self._save_profiles(document, profiles)
        return True

    def switch(self, workspace_id: str, accounts: Iterable[Any]) -> WorkspaceProfile | None:
        document = self._document()
        profile = self.get(workspace_id, accounts)
        if profile is None:
            return None
        document["active_workspace_id"] = profile.id
        history = document.get("history") if isinstance(document.get("history"), list) else []
        history.insert(0, {"ts": _now(), "action": "switched", "workspace_id": profile.id})
        document["history"] = history[:100]
        self.store.save(document)
        return profile

    def capture_state(self, workspace_id: str, accounts: Iterable[Any], state: dict[str, Any]) -> None:
        profile = self.get(workspace_id, accounts)
        if profile is None:
            return
        layout = dict(profile.window_layout)
        for key in ("always_on_top", "navbar_expanded", "width", "height", "maximized"):
            if key in state:
                layout[key] = state[key]
        profile.window_layout = layout
        if "preferred_account_id" in state:
            profile.preferred_account_id = _text(state.get("preferred_account_id"), "", 64)
        self.update(profile, accounts)

    def visible_accounts(self, accounts: Iterable[Any], profile: WorkspaceProfile | None = None) -> list[Any]:
        profile = profile or self.active_profile(accounts)
        by_id = {str(getattr(account, "id", "")): account for account in accounts}
        if profile.include_all:
            return list(accounts)
        if not profile.account_ids:
            return []
        ordered = [by_id[item] for item in profile.account_order if item in by_id]
        ordered += [account for account in accounts if str(getattr(account, "id", "")) in profile.account_ids and account not in ordered]
        return ordered

    def active_view(self, accounts: Iterable[Any], settings: Any) -> WorkspaceView:
        profile = self.active_profile(accounts)
        focus = None if profile.focus_mode == "inherit" else profile.focus_mode == "on"
        return WorkspaceView(
            profile=profile,
            visible_accounts=self.visible_accounts(accounts, profile),
            theme=profile.theme,
            focus_mode=focus,
            notification_policy=dict(profile.notification_policy),
            account_mute=dict(profile.account_mute),
            window_layout=dict(profile.window_layout),
            shortcuts={**dict(getattr(settings, "shortcuts", {})), **profile.shortcuts},
            preferred_account_id=profile.preferred_account_id,
            startup_behavior=profile.startup_behavior,
        )

    def set_focus(self, workspace_id: str, enabled: bool, accounts: Iterable[Any]) -> None:
        profile = self.get(workspace_id, accounts)
        if profile is not None:
            profile.focus_mode = "on" if enabled else "off"
            self.update(profile, accounts)

    def include_account(self, account_id: str, accounts: Iterable[Any]) -> None:
        document = self._document()
        profiles = self._profiles(document, accounts)
        for profile in profiles:
            if account_id not in profile.account_ids:
                profile.account_ids.append(account_id)
                profile.account_order.append(account_id)
                profile.updated_at = _now()
        self._save_profiles(document, profiles)

    def remove_account(self, account_id: str, accounts: Iterable[Any]) -> None:
        document = self._document()
        profiles = self._profiles(document, accounts)
        for profile in profiles:
            profile.account_ids = [item for item in profile.account_ids if item != account_id]
            profile.account_order = [item for item in profile.account_order if item != account_id]
            profile.account_mute.pop(account_id, None)
            if profile.preferred_account_id == account_id:
                profile.preferred_account_id = ""
            profile.updated_at = _now()
        self._save_profiles(document, profiles)

    def manual_override(self) -> bool:
        return _bool(self._document().get("manual_override"), False)

    def set_manual_override(self, value: bool) -> None:
        document = self._document()
        document["manual_override"] = bool(value)
        self.store.save(document)

    def history(self, limit: int = 30) -> list[dict[str, Any]]:
        raw = self._document().get("history", [])
        return [dict(item) for item in raw[:limit] if isinstance(item, dict)] if isinstance(raw, list) else []

    def ensure_new_accounts(self, accounts: Iterable[Any]) -> bool:
        """Add accounts created after the profiles were saved to the active profile."""
        document = self._document()
        profiles = self._profiles(document, accounts)
        if not profiles:
            self.ensure_default(accounts)
            return True
        known = {item for profile in profiles for item in profile.account_ids}
        new_ids = [
            str(getattr(account, "id", "")) for account in accounts
            if str(getattr(account, "id", "")) not in known
        ]
        if not new_ids:
            return False
        active_id = document.get("active_workspace_id")
        target = next((profile for profile in profiles if profile.id == active_id), profiles[0])
        for account_id in new_ids:
            if account_id not in target.account_ids:
                target.account_ids.append(account_id)
                target.account_order.append(account_id)
        target.updated_at = _now()
        self._save_profiles(document, profiles)
        return True


# Public service name used by the Qt layer. The store owns the versioned
# document; ``WorkspaceManager`` is intentionally an alias, not a second model.
WorkspaceManager = WorkspaceStore


# -- Notification routing ---------------------------------------------------

@dataclass
class NotificationRule:
    id: str
    name: str
    enabled: bool = True
    priority: int = 0
    account_id: str = "*"
    workspace_id: str = "*"
    notification_type: str = "*"
    focus_mode: str = "any"
    quiet_hours: str = "any"
    app_state: str = "any"
    show_desktop: bool = True
    suppress: bool = False
    play_sound: bool = True
    priority_level: int = 1
    route_to_center: bool = True

    @classmethod
    def from_dict(cls, data: Any) -> "NotificationRule":
        raw = data if isinstance(data, dict) else {}
        focus = _text(raw.get("focus_mode"), "any", 8).lower()
        quiet = _text(raw.get("quiet_hours"), "any", 12).lower()
        state = _text(raw.get("app_state"), "any", 12).lower()
        return cls(
            id=_id(raw.get("id"), "rule"),
            name=_text(raw.get("name"), "Routing rule", 64),
            enabled=_bool(raw.get("enabled"), True),
            priority=_int(raw.get("priority"), 0, 0, 100),
            account_id=_text(raw.get("account_id"), "*", 64),
            workspace_id=_text(raw.get("workspace_id"), "*", 64),
            notification_type=_text(raw.get("notification_type"), "*", 32),
            focus_mode=focus if focus in VALID_ROUTING_FOCUS else "any",
            quiet_hours=quiet if quiet in {"any", "active", "inactive"} else "any",
            app_state=state if state in VALID_APP_STATES else "any",
            show_desktop=_bool(raw.get("show_desktop"), True),
            suppress=_bool(raw.get("suppress"), False),
            play_sound=_bool(raw.get("play_sound"), True),
            priority_level=_int(raw.get("priority_level"), 1, 0, 2),
            route_to_center=_bool(raw.get("route_to_center"), True),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "enabled": self.enabled, "priority": self.priority,
            "account_id": self.account_id, "workspace_id": self.workspace_id,
            "notification_type": self.notification_type, "focus_mode": self.focus_mode,
            "quiet_hours": self.quiet_hours, "app_state": self.app_state,
            "show_desktop": self.show_desktop, "suppress": self.suppress,
            "play_sound": self.play_sound, "priority_level": self.priority_level,
            "route_to_center": self.route_to_center,
        }


@dataclass(frozen=True)
class RoutingContext:
    account_id: str = "*"
    workspace_id: str = "*"
    notification_type: str = "message"
    focus_mode: bool = False
    quiet_hours: bool = False
    app_state: str = "active"
    deliver: bool = True
    redacted: bool = False


@dataclass(frozen=True)
class RoutingDecision:
    show_desktop: bool
    suppress: bool
    play_sound: bool
    priority: int
    route_to_center: bool
    matched_rule_id: str = ""
    reason: str = ""


#: The one rule installed on first install/update. Every field is the
#: permissive default, so applying it changes no routing outcome — it exists
#: so the Automation → Notification routing pane is never blank.
DEFAULT_ROUTING_RULE: dict[str, Any] = {
    "id": "rule-default",
    "name": "Default routing",
    "enabled": True,
    "priority": 0,
    "account_id": "*",
    "workspace_id": "*",
    "notification_type": "*",
    "focus_mode": "any",
    "quiet_hours": "any",
    "app_state": "any",
    "show_desktop": True,
    "suppress": False,
    "play_sound": True,
    "priority_level": 1,
    "route_to_center": True,
}


class NotificationRuleStore:
    def __init__(self, path: Path) -> None:
        self.store = AtomicStateStore(path, default={"rules": [], "enabled": True})

    def list(self) -> list[NotificationRule]:
        raw = self.store.load().get("rules", [])
        return [NotificationRule.from_dict(item) for item in raw[:100]] if isinstance(raw, list) else []

    def save_all(self, rules: Iterable[NotificationRule]) -> None:
        document = self.store.load()
        document["rules"] = [rule.to_dict() for rule in list(rules)[:100]]
        self.store.save(document)

    def enabled(self) -> bool:
        return _bool(self.store.load().get("enabled"), True)

    def set_enabled(self, value: bool) -> None:
        document = self.store.load()
        document["enabled"] = bool(value)
        self.store.save(document)

    def ensure_default_rule(self) -> NotificationRule | None:
        """Install/update bootstrap: guarantee one starter rule, exactly once.

        A fresh install or an update used to leave the Automation →
        Notification routing pane empty, which made the feature look broken.
        This seeds a single, fully permissive rule the first time the
        document is seen and never touches it again: once ``seeded`` is
        recorded a rule the user deleted stays deleted, and rules created by
        hand or by an older build are left exactly as they are.

        The starter rule matches every observable context and suppresses
        nothing, so it produces the same decision as having no rule at all —
        it is an editable starting point, not a behaviour change.

        Returns the seeded rule, or ``None`` when there was nothing to do.
        """
        document = self.store.load()
        if _bool(document.get("seeded"), False):
            return None
        existing = document.get("rules")
        document["seeded"] = True
        if isinstance(existing, list) and existing:
            # Rules already exist; only record that bootstrap has run.
            self.store.save(document)
            return None
        rule = NotificationRule.from_dict(DEFAULT_ROUTING_RULE)
        document["rules"] = [rule.to_dict()]
        self.store.save(document)
        return rule


def _rule_matches(rule: NotificationRule, context: RoutingContext) -> bool:
    if not rule.enabled:
        return False
    if rule.account_id not in ("*", context.account_id):
        return False
    if rule.workspace_id not in ("*", context.workspace_id):
        return False
    if rule.notification_type not in ("*", context.notification_type):
        return False
    if rule.focus_mode == "on" and not context.focus_mode:
        return False
    if rule.focus_mode == "off" and context.focus_mode:
        return False
    if rule.quiet_hours == "active" and not context.quiet_hours:
        return False
    if rule.quiet_hours == "inactive" and context.quiet_hours:
        return False
    if rule.app_state not in ("any", context.app_state):
        return False
    return True


class NotificationRouter:
    """Rule evaluation over observable app state only — never message content."""

    def __init__(self, store: NotificationRuleStore) -> None:
        self.store = store

    def evaluate(self, context: RoutingContext) -> RoutingDecision:
        if not self.store.enabled():
            return RoutingDecision(context.deliver, False, True, 1, True)
        rules = sorted(self.store.list(), key=lambda rule: (-rule.priority, rule.id))
        for rule in rules:
            if not _rule_matches(rule, context):
                continue
            suppress = rule.suppress or not rule.show_desktop
            return RoutingDecision(
                show_desktop=context.deliver and rule.show_desktop and not rule.suppress,
                suppress=suppress,
                play_sound=rule.play_sound and not suppress,
                priority=rule.priority_level,
                route_to_center=rule.route_to_center,
                matched_rule_id=rule.id,
                reason=f"rule {rule.name}",
            )
        return RoutingDecision(context.deliver, False, True, 1, True)


# -- Workspace scheduler ----------------------------------------------------

@dataclass
class ScheduleRule:
    id: str
    name: str
    action: str = "workspace"
    workspace_id: str = ""
    enabled: bool = True
    days: list[int] = field(default_factory=lambda: list(range(7)))
    start: str = "09:00"
    end: str = "17:00"
    timezone: str = "UTC"
    priority: int = 0
    restore_previous: bool = False

    @classmethod
    def from_dict(cls, data: Any) -> "ScheduleRule":
        raw = data if isinstance(data, dict) else {}
        action = _text(raw.get("action"), "workspace", 32).lower()
        if action not in VALID_SCHEDULE_ACTIONS:
            action = "workspace"
        days_raw = raw.get("days") if isinstance(raw.get("days"), list) else list(range(7))
        days = sorted({_int(day, 0, 0, 6) for day in days_raw[:7]}) or list(range(7))
        return cls(
            id=_id(raw.get("id"), "schedule"),
            name=_text(raw.get("name"), "Schedule", 64),
            action=action,
            workspace_id=_text(raw.get("workspace_id"), "", 64),
            enabled=_bool(raw.get("enabled"), True),
            days=days,
            start=_text(raw.get("start"), "09:00", 5),
            end=_text(raw.get("end"), "17:00", 5),
            timezone=_text(raw.get("timezone"), "UTC", 64),
            priority=_int(raw.get("priority"), 0, 0, 100),
            restore_previous=_bool(raw.get("restore_previous"), False),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "action": self.action,
            "workspace_id": self.workspace_id, "enabled": self.enabled,
            "days": list(self.days), "start": self.start, "end": self.end,
            "timezone": self.timezone, "priority": self.priority,
            "restore_previous": self.restore_previous,
        }


@dataclass(frozen=True)
class ScheduleDecision:
    rule: ScheduleRule
    action: str
    workspace_id: str
    at: str
    conflict_count: int = 0


class ScheduleStore:
    def __init__(self, path: Path) -> None:
        self.store = AtomicStateStore(path, default={"rules": [], "history": [], "manual_override": False})

    def list(self) -> list[ScheduleRule]:
        raw = self.store.load().get("rules", [])
        return [ScheduleRule.from_dict(item) for item in raw[:100]] if isinstance(raw, list) else []

    def save_all(self, rules: Iterable[ScheduleRule]) -> None:
        document = self.store.load()
        document["rules"] = [rule.to_dict() for rule in list(rules)[:100]]
        self.store.save(document)

    def manual_override(self) -> bool:
        return _bool(self.store.load().get("manual_override"), False)

    def set_manual_override(self, value: bool) -> None:
        document = self.store.load()
        document["manual_override"] = bool(value)
        self.store.save(document)

    def add_history(self, entry: dict[str, Any]) -> None:
        document = self.store.load()
        history = document.get("history") if isinstance(document.get("history"), list) else []
        history.insert(0, entry)
        document["history"] = history[:100]
        self.store.save(document)

    def history(self, limit: int = 30) -> list[dict[str, Any]]:
        raw = self.store.load().get("history", [])
        return [dict(item) for item in raw[:limit] if isinstance(item, dict)] if isinstance(raw, list) else []


def _parse_time(value: str, default: str) -> tuple[int, int]:
    try:
        hour, minute = (value or default).split(":", 1)
        h, m = int(hour), int(minute)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except (ValueError, TypeError):
        pass
    return (9, 0) if default == "09:00" else (17, 0)


def _local_now(now: dt.datetime, timezone_name: str) -> dt.datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    if timezone_name in ("local", "system"):
        return now.astimezone()
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        zone = dt.timezone.utc
    return now.astimezone(zone)


def schedule_is_active(rule: ScheduleRule, now: dt.datetime) -> bool:
    if not rule.enabled:
        return False
    local = _local_now(now, rule.timezone)
    start_h, start_m = _parse_time(rule.start, "09:00")
    end_h, end_m = _parse_time(rule.end, "17:00")
    start = start_h * 60 + start_m
    end = end_h * 60 + end_m
    current = local.hour * 60 + local.minute
    if start == end:
        return False
    if start < end:
        return start <= current < end and local.weekday() in rule.days
    if current >= start:
        return local.weekday() in rule.days
    if current < end:
        return (local.weekday() - 1) % 7 in rule.days
    return False


def evaluate_schedules(
    rules: Iterable[ScheduleRule],
    now: dt.datetime,
    *,
    manual_override: bool = False,
) -> ScheduleDecision | None:
    """Return the highest-priority active rule; deterministic conflict handling."""
    if manual_override:
        return None
    active = [rule for rule in rules if schedule_is_active(rule, now)]
    if not active:
        return None
    active.sort(key=lambda rule: (-rule.priority, rule.id))
    winner = active[0]
    return ScheduleDecision(
        rule=winner,
        action=winner.action,
        workspace_id=winner.workspace_id,
        at=now.astimezone(dt.timezone.utc).isoformat() if now.tzinfo else now.replace(tzinfo=dt.timezone.utc).isoformat(),
        conflict_count=len(active) - 1,
    )


# -- Session recovery -------------------------------------------------------

@dataclass
class RecoveryEvent:
    ts: float
    account_id: str
    kind: str
    detail: str = ""
    outcome: str = ""
    automatic: bool = False

    @classmethod
    def from_dict(cls, data: Any) -> "RecoveryEvent | None":
        raw = data if isinstance(data, dict) else None
        if raw is None:
            return None
        try:
            return cls(
                ts=float(raw.get("ts", 0)),
                account_id=_text(raw.get("account_id"), "", 64),
                kind=_text(raw.get("kind"), "event", 40),
                detail=_bounded_text(raw.get("detail"), "", 256),
                outcome=_text(raw.get("outcome"), "", 40),
                automatic=_bool(raw.get("automatic"), False),
            )
        except (TypeError, ValueError):
            return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts, "account_id": self.account_id, "kind": self.kind,
            "detail": self.detail, "outcome": self.outcome, "automatic": self.automatic,
        }


@dataclass(frozen=True)
class RecoveryPolicy:
    enabled: bool = True
    max_retries: int = 5
    interval_seconds: int = 5
    prolonged_loading_seconds: int = 45
    window_seconds: int = 300

    @classmethod
    def from_settings(cls, settings: Any) -> "RecoveryPolicy":
        return cls(
            enabled=_bool(getattr(settings, "recovery_enabled", True), True),
            max_retries=_int(getattr(settings, "recovery_max_retries", 5), 5, 0, 20),
            interval_seconds=_int(getattr(settings, "recovery_interval_seconds", 5), 5, 1, 300),
            prolonged_loading_seconds=_int(getattr(settings, "recovery_prolonged_loading_seconds", 45), 45, 5, 600),
            window_seconds=_int(getattr(settings, "recovery_window_seconds", 300), 300, 30, 3600),
        )


class SessionRecoveryManager:
    """Bounded recovery history and loop prevention. No session data is touched."""

    def __init__(self, path: Path, policy: RecoveryPolicy | None = None) -> None:
        self.store = AtomicStateStore(path, default={"events": []})
        self.policy = policy or RecoveryPolicy()

    def set_policy(self, policy: RecoveryPolicy) -> None:
        self.policy = policy

    def record(
        self,
        account_id: str,
        kind: str,
        *,
        detail: str = "",
        outcome: str = "",
        automatic: bool = False,
        ts: float | None = None,
    ) -> RecoveryEvent:
        document = self.store.load()
        events = [RecoveryEvent.from_dict(item) for item in document.get("events", [])] if isinstance(document.get("events"), list) else []
        event = RecoveryEvent(
            ts=_now() if ts is None else ts,
            account_id=_text(account_id, "", 64),
            kind=_text(kind, "event", 40),
            detail=_bounded_text(detail, "", 256),
            outcome=_text(outcome, "", 40),
            automatic=bool(automatic),
        )
        events = [item for item in events if item is not None]
        events.append(event)
        document["events"] = [item.to_dict() for item in events[-500:]]
        self.store.save(document)
        return event

    def recent(self, account_id: str | None = None, limit: int = 100) -> list[RecoveryEvent]:
        raw = self.store.load().get("events", [])
        events = [RecoveryEvent.from_dict(item) for item in raw] if isinstance(raw, list) else []
        events = [item for item in events if item is not None]
        if account_id:
            events = [item for item in events if item.account_id == account_id]
        return events[-limit:]

    def decide(self, account_id: str, reason: str, *, now: float | None = None) -> tuple[bool, str]:
        if not self.policy.enabled:
            return False, "automatic recovery disabled"
        current = _now() if now is None else now
        events = self.recent(account_id, 200)
        consecutive = 0
        for event in reversed(events):
            if event.ts < current - self.policy.window_seconds:
                break
            if event.kind == "ready":
                break
            if event.automatic and event.kind in {"recovery_scheduled", "recovery_attempt"}:
                consecutive += 1
        if consecutive >= self.policy.max_retries:
            return False, f"recovery limit reached ({consecutive}/{self.policy.max_retries})"
        return True, f"{reason}: attempt {consecutive + 1}/{self.policy.max_retries}"

    def snapshot(self) -> dict[str, Any]:
        events = self.recent(limit=200)
        return {
            "events": [event.to_dict() for event in events],
            "counts": {
                "total": len(events),
                "renderer_crash": sum(1 for event in events if event.kind == "renderer_crash"),
                "load_failed": sum(1 for event in events if event.kind == "load_failed"),
                "recovered": sum(1 for event in events if event.kind == "ready"),
            },
        }

    def clear(self, account_id: str | None = None) -> None:
        document = self.store.load()
        if account_id is None:
            document["events"] = []
        else:
            events = [RecoveryEvent.from_dict(item) for item in document.get("events", [])] if isinstance(document.get("events"), list) else []
            document["events"] = [item.to_dict() for item in events if item and item.account_id != account_id]
        self.store.save(document)


# -- Performance intelligence ----------------------------------------------

@dataclass
class PerformanceSample:
    ts: float
    app_rss_kb: int = 0
    cpu_percent: float = 0.0
    renderer_count: int = 0
    per_account: dict[str, dict[str, Any]] = field(default_factory=dict)
    cache_bytes: int = 0
    downloads_active: int = 0
    downloads_completed: int = 0
    recovery_events: int = 0
    renderer_crashes: int = 0
    startup_ms: int = 0
    account_load_ms: int = 0
    suspended_accounts: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts, "timestamp": _iso(self.ts), "app_rss_kb": self.app_rss_kb,
            "cpu_percent": round(self.cpu_percent, 2), "renderer_count": self.renderer_count,
            "per_account": copy.deepcopy(self.per_account), "cache_bytes": self.cache_bytes,
            "downloads_active": self.downloads_active, "downloads_completed": self.downloads_completed,
            "recovery_events": self.recovery_events, "renderer_crashes": self.renderer_crashes,
            "startup_ms": self.startup_ms, "account_load_ms": self.account_load_ms,
            "suspended_accounts": self.suspended_accounts,
        }


def _self_rss_kb() -> int:
    try:
        fields = Path("/proc/self/statm").read_text(encoding="ascii").split()
        return max(0, int(fields[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024))
    except (OSError, ValueError, IndexError):
        return 0


def _pid_rss_kb(pid: int) -> int:
    try:
        if pid <= 0:
            return 0
        fields = Path(f"/proc/{int(pid)}/statm").read_text(encoding="ascii").split()
        return max(0, int(fields[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024))
    except (OSError, ValueError, IndexError):
        return 0


def _directory_size(path: str | os.PathLike[str], *, max_files: int = 2000) -> int:
    total = 0
    count = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                count += 1
                if count > max_files:
                    return total
                try:
                    total += (Path(root) / name).stat().st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total


class PerformanceCollector:
    """Low-overhead sampler; all OS reads are injectable for tests."""

    def __init__(
        self,
        *,
        self_rss: Callable[[], int] | None = None,
        pid_rss: Callable[[int], int] | None = None,
        dir_size: Callable[[str | os.PathLike[str]], int] | None = None,
        process_cpu: Callable[[], float] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._self_rss = self_rss or _self_rss_kb
        self._pid_rss = pid_rss or _pid_rss_kb
        self._dir_size = dir_size or _directory_size
        self._process_cpu = process_cpu or time.process_time
        self._clock = clock or time.monotonic
        self._last_cpu = self._process_cpu()
        self._last_clock = self._clock()

    def collect(self, state: dict[str, Any] | None = None) -> PerformanceSample:
        state = state or {}
        now_wall = _now()
        now_clock = self._clock()
        now_cpu = self._process_cpu()
        elapsed = max(0.001, now_clock - self._last_clock)
        cpu_percent = max(0.0, ((now_cpu - self._last_cpu) / elapsed) * 100.0)
        self._last_cpu, self._last_clock = now_cpu, now_clock

        per_account: dict[str, dict[str, Any]] = {}
        cache_bytes = 0
        renderer_count = 0
        suspended = 0
        for item in state.get("sessions", [])[:50]:
            account_id = _text(item.get("account_id"), "", 64)
            pid = _int(item.get("pid"), 0, 0, 2**31 - 1)
            rss = self._pid_rss(pid) if pid else 0
            cache_path = _bounded_text(item.get("cache_path"), "", 4096)
            account_cache = self._dir_size(cache_path) if cache_path else 0
            cache_bytes += account_cache
            if pid:
                renderer_count += 1
            status = _text(item.get("status"), "suspended", 32)
            if status == "suspended" or not _bool(item.get("is_loaded"), False):
                suspended += 1
            per_account[account_id] = {
                "pid": pid,
                "rss_kb": rss,
                "status": status,
                "is_loaded": _bool(item.get("is_loaded"), False),
                "cache_bytes": account_cache,
                "measurable": bool(pid and rss),
            }
        # Renderers whose command line has no safe account token are counted,
        # but never attributed to an account.
        renderer_count += _int(state.get("unassigned_renderers"), 0, 0, 1000)
        downloads = state.get("downloads", {}) if isinstance(state.get("downloads"), dict) else {}
        recovery = state.get("recovery", {}) if isinstance(state.get("recovery"), dict) else {}
        counts = recovery.get("counts", {}) if isinstance(recovery.get("counts"), dict) else {}
        return PerformanceSample(
            ts=now_wall,
            app_rss_kb=max(0, int(self._self_rss())),
            cpu_percent=cpu_percent,
            renderer_count=renderer_count,
            per_account=per_account,
            cache_bytes=cache_bytes,
            downloads_active=_int(downloads.get("active"), 0, 0, 100000),
            downloads_completed=_int(downloads.get("completed"), 0, 0, 100000),
            recovery_events=_int(counts.get("total"), 0, 0, 100000),
            renderer_crashes=_int(counts.get("renderer_crash"), 0, 0, 100000),
            startup_ms=_int(state.get("startup_ms"), 0, 0, 600000),
            account_load_ms=_int(state.get("account_load_ms"), 0, 0, 600000),
            suspended_accounts=suspended,
        )


class PerformanceHistoryStore:
    """Bounded local samples; no automatic reporting or telemetry."""

    def __init__(self, path: Path, limit: int = 240) -> None:
        self.store = AtomicStateStore(path, default={"samples": []})
        self.limit = max(1, min(2000, int(limit)))

    def add(self, sample: PerformanceSample | dict[str, Any]) -> dict[str, Any]:
        payload = sample.to_dict() if isinstance(sample, PerformanceSample) else dict(sample)
        document = self.store.load()
        raw = document.get("samples", [])
        samples = [dict(item) for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        samples.append(payload)
        document["samples"] = samples[-self.limit:]
        self.store.save(document)
        return payload

    def samples(self, limit: int = 60) -> list[dict[str, Any]]:
        raw = self.store.load().get("samples", [])
        items = [dict(item) for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        return items[-max(1, int(limit)):]

    def latest(self) -> dict[str, Any]:
        items = self.samples(1)
        return items[-1] if items else {}

    def clear(self) -> None:
        document = self.store.load()
        document["samples"] = []
        self.store.save(document)


def performance_recommendations(sample: PerformanceSample, settings: Any) -> list[str]:
    suggestions: list[str] = []
    if sample.app_rss_kb > 1_500_000:
        suggestions.append("Application memory is high. Use Chat → Free RAM or reduce maximum loaded accounts.")
    limit = _int(getattr(settings, "max_loaded_sessions", 2), 2, 1, 20)
    if sample.renderer_count > limit + 1:
        suggestions.append("More renderer processes than the loaded-account limit are active; review startup accounts.")
    budget_mb = _int(getattr(settings, "http_cache_mb", 40), 40, 0, 1024)
    if budget_mb and sample.cache_bytes > budget_mb * 1024 * 1024:
        suggestions.append("Cache usage exceeds the configured budget; consider an explicit cache clear.")
    if sample.startup_ms > 10_000:
        suggestions.append("Startup took over 10 seconds; disable unnecessary load-on-startup accounts.")
    if sample.renderer_crashes >= 3:
        suggestions.append("A renderer has crashed repeatedly; open Session Recovery and check network diagnostics.")
    high = [item for item in sample.per_account.values() if item.get("rss_kb", 0) > 700_000]
    if high:
        suggestions.append("An account renderer uses unusually high memory; reload that account or review extensions.")
    return suggestions or ["No optimisation recommended. Resource usage is within configured limits."]


# -- Network diagnostics ----------------------------------------------------

@dataclass
class DiagnosticResult:
    account_id: str
    host: str
    url: str
    checked_at: str
    dns_ok: bool = False
    dns_addresses: list[str] = field(default_factory=list)
    tls_ok: bool = False
    tls_error: str = ""
    https_ok: bool = False
    https_status: int = 0
    https_error: str = ""
    latency_ms: float = 0.0
    network_available: bool = False
    proxy_ok: bool | None = None
    proxy_error: str = ""
    page_status: str = "unknown"
    last_successful_load: str = ""
    failed_navigation_history: list[dict[str, Any]] = field(default_factory=list)
    renderer_crashes: list[dict[str, Any]] = field(default_factory=list)
    recovery_attempts: int = 0
    connection_failure_timeline: list[dict[str, Any]] = field(default_factory=list)
    cached: bool = False

    @property
    def ok(self) -> bool:
        return self.dns_ok and self.tls_ok and self.https_ok and self.page_status not in {"failed", "external"}

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id, "host": self.host, "url": self.url,
            "checked_at": self.checked_at, "dns_ok": self.dns_ok,
            "dns_addresses": list(self.dns_addresses), "tls_ok": self.tls_ok,
            "tls_error": self.tls_error, "https_ok": self.https_ok,
            "https_status": self.https_status, "https_error": self.https_error,
            "latency_ms": round(self.latency_ms, 2), "network_available": self.network_available,
            "proxy_ok": self.proxy_ok, "proxy_error": self.proxy_error,
            "page_status": self.page_status, "last_successful_load": self.last_successful_load,
            "failed_navigation_history": copy.deepcopy(self.failed_navigation_history),
            "renderer_crashes": copy.deepcopy(self.renderer_crashes),
            "recovery_attempts": self.recovery_attempts,
            "connection_failure_timeline": copy.deepcopy(self.connection_failure_timeline),
            "cached": self.cached, "ok": self.ok,
        }


def _default_getaddrinfo(host: str, port: int) -> list[Any]:
    return socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)


def _default_create_connection(address: tuple[str, int], timeout: float):
    return socket.create_connection(address, timeout=timeout)


def _default_ssl_context():
    return ssl.create_default_context()


def _default_https_head(host: str, timeout: float, context: Any) -> tuple[bool, int, str]:
    connection = http.client.HTTPSConnection(host, timeout=timeout, context=context)
    try:
        connection.request("HEAD", "/")
        response = connection.getresponse()
        return True, int(response.status), ""
    except Exception as exc:
        return False, 0, _sanitised_error(exc)
    finally:
        try:
            connection.close()
        except Exception:
            pass


class NetworkDiagnostics:
    """Observable DNS/TLS/HTTPS checks with caching and verified TLS only."""

    def __init__(
        self,
        *,
        timeout: float = 5.0,
        cache_seconds: float = 30.0,
        getaddrinfo: Callable[[str, int], list[Any]] | None = None,
        create_connection: Callable[[tuple[str, int], float], Any] | None = None,
        ssl_context_factory: Callable[[], Any] | None = None,
        https_head: Callable[[str, float, Any], tuple[bool, int, str]] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.timeout = max(1.0, float(timeout))
        self.cache_seconds = max(0.0, float(cache_seconds))
        self._getaddrinfo = getaddrinfo or _default_getaddrinfo
        self._create_connection = create_connection or _default_create_connection
        self._ssl_context_factory = ssl_context_factory or _default_ssl_context
        self._https_head = https_head or _default_https_head
        self._clock = clock or time.monotonic
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def _network_check(self, host: str) -> dict[str, Any]:
        now = self._clock()
        cached = self._cache.get(host)
        if cached and now - cached[0] < self.cache_seconds:
            result = copy.deepcopy(cached[1])
            result["cached"] = True
            return result
        started = now
        addresses: list[str] = []
        dns_ok = False
        tls_ok = False
        tls_error = ""
        https_ok = False
        https_status = 0
        https_error = ""
        try:
            infos = self._getaddrinfo(host, 443)
            addresses = sorted({str(info[4][0]) for info in infos if len(info) > 4 and info[4]})[:8]
            dns_ok = bool(addresses)
        except Exception as exc:
            tls_error = f"DNS: {_sanitised_error(exc)}"
        if dns_ok:
            sock = None
            try:
                sock = self._create_connection((host, 443), self.timeout)
                context = self._ssl_context_factory()
                # wrap_socket performs hostname/certificate validation by default.
                wrapped = context.wrap_socket(sock, server_hostname=host)
                wrapped.getpeercert()
                wrapped.close()
                sock = None
                tls_ok = True
            except Exception as exc:
                tls_error = _sanitised_error(exc)
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
            if tls_ok:
                https_ok, https_status, https_error = self._https_head(host, self.timeout, self._ssl_context_factory())
        result = {
            "dns_ok": dns_ok,
            "dns_addresses": addresses,
            "tls_ok": tls_ok,
            "tls_error": tls_error,
            "https_ok": https_ok,
            "https_status": https_status,
            "https_error": https_error,
            "latency_ms": max(0.0, (self._clock() - started) * 1000.0),
            "cached": False,
        }
        self._cache[host] = (self._clock(), copy.deepcopy(result))
        return result

    def test_proxy(self, proxy: Any) -> DiagnosticResult:
        result = DiagnosticResult("__proxy__", "", "", _iso())
        if proxy is None or _text(getattr(proxy, "type", "none"), "none", 16) == "none":
            result.proxy_ok = None
            return result
        host = _text(getattr(proxy, "host", ""), "", 255)
        port = _int(getattr(proxy, "port", 0), 0, 1, 65535)
        if not host or not port:
            result.proxy_ok = False
            result.proxy_error = "Proxy is not configured completely"
            return result
        started = self._clock()
        try:
            sock = self._create_connection((host, port), self.timeout)
            sock.close()
            result.proxy_ok = True
        except Exception as exc:
            result.proxy_ok = False
            result.proxy_error = _sanitised_error(exc)
        result.host = host
        result.latency_ms = max(0.0, (self._clock() - started) * 1000.0)
        result.checked_at = _iso()
        return result

    def run(
        self,
        accounts: Iterable[Any],
        *,
        proxy: Any = None,
        page_states: dict[str, dict[str, Any]] | None = None,
        recovery_snapshot: dict[str, Any] | None = None,
    ) -> list[DiagnosticResult]:
        page_states = page_states or {}
        recovery_snapshot = recovery_snapshot or {}
        events = recovery_snapshot.get("events", []) if isinstance(recovery_snapshot.get("events"), list) else []
        proxy_result = self.test_proxy(proxy)
        results: list[DiagnosticResult] = []
        for account in accounts:
            account_id = _text(getattr(account, "id", ""), "", 64)
            provider = get_provider(_text(getattr(account, "provider", "whatsapp_web"), "whatsapp_web", 64))
            url = provider.url
            host = urlparse(url).hostname or ""
            network = self._network_check(host) if host else {}
            page = page_states.get(account_id, {}) if isinstance(page_states.get(account_id), dict) else {}
            account_events = [event for event in events if isinstance(event, dict) and event.get("account_id") == account_id]
            result = DiagnosticResult(
                account_id=account_id,
                host=host,
                url=url,
                checked_at=_iso(),
                dns_ok=bool(network.get("dns_ok")),
                dns_addresses=list(network.get("dns_addresses", [])),
                tls_ok=bool(network.get("tls_ok")),
                tls_error=_text(network.get("tls_error"), "", 200),
                https_ok=bool(network.get("https_ok")),
                https_status=_int(network.get("https_status"), 0, 0, 999),
                https_error=_text(network.get("https_error"), "", 200),
                latency_ms=float(network.get("latency_ms", 0.0)),
                network_available=bool(network.get("dns_ok") and network.get("tls_ok")),
                proxy_ok=proxy_result.proxy_ok,
                proxy_error=proxy_result.proxy_error,
                page_status=_text(page.get("status"), "unknown", 32),
                last_successful_load=_text(page.get("last_successful_load"), "", 64),
                failed_navigation_history=[dict(item) for item in page.get("failed_navigation_history", [])[:20] if isinstance(item, dict)],
                renderer_crashes=[dict(item) for item in page.get("renderer_crashes", [])[:20] if isinstance(item, dict)],
                recovery_attempts=sum(1 for event in account_events if event.get("kind") in {"recovery_scheduled", "recovery_attempt"}),
                connection_failure_timeline=[dict(item) for item in account_events[-20:] if isinstance(item, dict)],
                cached=bool(network.get("cached")),
            )
            results.append(result)
        if not results:
            # A standalone proxy test is still a real, observable TCP check.
            results.append(proxy_result)
        return results


class DiagnosticsHistoryStore:
    """Local-only diagnostic report history with bounded latency series."""

    def __init__(self, path: Path, limit: int = 200) -> None:
        self.store = AtomicStateStore(path, default={"results": []})
        self.limit = _int(limit, 200, 10, 2000)

    def append(self, results: Iterable[DiagnosticResult]) -> list[dict[str, Any]]:
        document = self.store.load()
        raw = document.get("results", [])
        items = [dict(item) for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        payloads = [item.to_dict() if isinstance(item, DiagnosticResult) else dict(item) for item in results]
        items.extend(payloads)
        document["results"] = items[-self.limit:]
        self.store.save(document)
        return payloads

    def recent(self, limit: int = 60) -> list[dict[str, Any]]:
        raw = self.store.load().get("results", [])
        items = [dict(item) for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        return items[-max(1, int(limit)):]

    def latency_history(self, account_id: str | None = None, limit: int = 60) -> list[dict[str, Any]]:
        return [
            {"checked_at": item.get("checked_at", ""), "latency_ms": float(item.get("latency_ms", 0) or 0),
             "account_id": item.get("account_id", ""), "ok": bool(item.get("ok", False))}
            for item in self.recent(limit * 4)
            if account_id is None or item.get("account_id") == account_id
        ][-max(1, int(limit)):]

    def clear(self) -> None:
        document = self.store.load()
        document["results"] = []
        self.store.save(document)


# -- Composition ------------------------------------------------------------

@dataclass
class Phase6Services:
    commands: CommandRegistry
    workspaces: WorkspaceStore
    routing: NotificationRuleStore
    schedules: ScheduleStore
    recovery: SessionRecoveryManager
    diagnostics: NetworkDiagnostics
    performance: PerformanceCollector
    performance_history: PerformanceHistoryStore
    diagnostics_history: DiagnosticsHistoryStore
    scheduler: Any = None
    diagnostics_service: Any = None
    recovery_service: Any = None
    performance_service: Any = None


def default_phase6_services(store: Any, config: Any) -> Phase6Services:
    """Build pure Phase 6 services from the existing config store."""
    root = Path(store.root)
    settings = config.settings
    services = Phase6Services(
        commands=CommandRegistry(CommandUsageStore(root / "command-usage.json")),
        workspaces=WorkspaceStore(root / "workspaces.json"),
        routing=NotificationRuleStore(root / "notification-routing.json"),
        schedules=ScheduleStore(root / "workspace-schedules.json"),
        recovery=SessionRecoveryManager(root / "session-recovery.json", RecoveryPolicy.from_settings(settings)),
        diagnostics=NetworkDiagnostics(
            timeout=_int(getattr(settings, "network_diagnostics_timeout_seconds", 5), 5, 1, 30),
            cache_seconds=_int(getattr(settings, "network_diagnostics_cache_seconds", 30), 30, 0, 600),
        ),
        performance=PerformanceCollector(),
        performance_history=PerformanceHistoryStore(
            root / "performance-history.json",
            _int(getattr(settings, "performance_history_limit", 240), 240, 10, 2000),
        ),
        diagnostics_history=DiagnosticsHistoryStore(root / "network-diagnostics.json"),
    )
    services.workspaces.ensure_default(config.accounts)
    # Install/update bootstrap: make sure the Automation → Notification
    # routing pane is never empty on a fresh setup. Idempotent, so running
    # this on every start never re-adds a rule the user deleted.
    services.routing.ensure_default_rule()
    return services
