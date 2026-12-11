"""Account registry and session-directory isolation helpers."""

from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path

from .capabilities import get_provider
from .config import ConfigStore
from .models import SAFE_ID, Account, AppConfig
from .reminders import ReminderStore
from .secure_wipe import secure_delete_tree

log = logging.getLogger(__name__)


class InvalidAccountId(ValueError):
    """Raised when an id could escape the session directory."""


def safe_account_id(account_id: str) -> str:
    if not isinstance(account_id, str) or not SAFE_ID.fullmatch(account_id):
        raise InvalidAccountId(f"Unsafe account id: {account_id!r}")
    return account_id


def new_account_id() -> str:
    return f"acc-{uuid.uuid4().hex[:16]}"


class AccountRegistry:
    """CRUD over accounts, plus safe session-directory lifecycle.

    Directory removal is a separate step from account removal so the Qt layer
    can tear down the ``QWebEngineProfile`` *first* (the v1.6.2 bug B7).
    """

    def __init__(self, store: ConfigStore, config: AppConfig) -> None:
        self.store = store
        self.config = config

    # -- queries -----------------------------------------------------------
    def list(self) -> list[Account]:
        return list(self.config.accounts)

    def get(self, account_id: str) -> Account | None:
        return self.config.account_by_id(account_id)

    def index_of(self, account_id: str) -> int:
        for index, account in enumerate(self.config.accounts):
            if account.id == account_id:
                return index
        return -1

    def session_dir(self, account_id: str) -> Path:
        return self.store.session_dir(account_id)

    def isolated_session_dir(self, account_id: str) -> Path:
        return self.store.isolated_session_dir(account_id)

    # -- mutation ----------------------------------------------------------
    def add(self, name: str, provider: str = "whatsapp_web", **overrides: object) -> Account:
        clean = " ".join(name.split())[:64]
        if not clean:
            raise ValueError("Account name must not be empty")
        if not get_provider(provider).capabilities.web_wrapper:
            raise ValueError("Only QtWebEngine web-wrapper providers can be accounts")
        existing = {a.name.casefold() for a in self.config.accounts}
        if clean.casefold() in existing:
            raise ValueError(f"An account named {clean!r} already exists")
        account = Account(id=new_account_id(), name=clean, provider=provider)
        for key, value in overrides.items():
            if hasattr(account, key) and key not in ("id", "provider"):
                setattr(account, key, value)
        self.config.accounts.append(account)
        self.store.save(self.config)
        return account

    def update(self, account_id: str, **changes: object) -> Account:
        account = self.get(account_id)
        if account is None:
            raise KeyError(account_id)
        for key, value in changes.items():
            if not hasattr(account, key) or key in ("id", "provider"):
                continue
            if key == "name":
                clean = " ".join(str(value).split())[:64]
                if not clean:
                    raise ValueError("Account name must not be empty")
                value = clean
            setattr(account, key, value)
        self.store.save(self.config)
        return account

    def remove(self, account_id: str) -> Account:
        """Remove metadata only. Call :meth:`purge_session_dir` after teardown."""
        index = self.index_of(account_id)
        if index < 0:
            raise KeyError(account_id)
        account = self.config.accounts.pop(index)
        self.config.notification_history[:] = [
            r for r in self.config.notification_history if r.account_id != account_id
        ]
        ReminderStore(self.config.reminders).remove_account(account_id)
        self.store.save(self.config)
        return account

    def _purge_one(self, path: Path, parent: Path, *, secure: bool) -> bool:
        try:
            resolved = path.resolve()
        except OSError:
            return False
        if resolved.parent != parent or path.is_symlink():
            log.error("Refusing to remove suspicious session path: %s", path)
            return False
        if not path.exists():
            return False
        if secure:
            report = secure_delete_tree(path, root=self.store.root)
            if report.errors:
                log.warning("Secure wipe reported issues for %s: %s", path, report.errors)
        else:
            # Best-effort: Chromium may still hold handles on some filesystems.
            shutil.rmtree(path, ignore_errors=True)
        return not path.exists()

    def purge_session_dir(self, account_id: str, *, secure: bool = False) -> bool:
        """Delete both in-process and isolated-worker Chromium profiles.

        Refuses anything that is not a direct, safe-named child of its expected
        parent, and never follows symlinks. With ``secure=True`` regular files
        are overwritten with random bytes before unlinking (best effort).
        """
        root = self.store.root.resolve()
        isolated_root = (self.store.root / "isolated").resolve()
        removed = self._purge_one(self.session_dir(account_id), root, secure=secure)
        removed = self._purge_one(
            self.isolated_session_dir(account_id), isolated_root, secure=secure
        ) or removed
        return removed
