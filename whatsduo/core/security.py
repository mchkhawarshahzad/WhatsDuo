"""Local app-lock verifier and Secret Service adapter.

Design constraints:

* No plaintext PIN/password is ever written to disk. Only a salted PBKDF2
  verifier is stored, which cannot be used as a credential.
* Application secrets (future AI provider keys, proxy passwords) go through
  the freedesktop Secret Service (GNOME Keyring / KDE Wallet) via the
  ``secret-tool`` CLI. There is deliberately **no** plaintext file fallback.
* This module does NOT encrypt Chromium profile directories: QtWebEngine does
  not support that. See docs/ASSESSMENT.md §8 for the residual risk.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import shutil
import subprocess
from typing import Any

PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
MIN_PIN_LENGTH = 4
MAX_PIN_LENGTH = 128


def hash_pin(pin: str, *, iterations: int = PBKDF2_ITERATIONS) -> dict[str, Any]:
    if not isinstance(pin, str) or not (MIN_PIN_LENGTH <= len(pin) <= MAX_PIN_LENGTH):
        raise ValueError(f"PIN must be {MIN_PIN_LENGTH}-{MAX_PIN_LENGTH} characters")
    salt = os.urandom(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)
    return {
        "algorithm": "pbkdf2_hmac_sha256",
        "salt": salt.hex(),
        "hash": digest.hex(),
        "iterations": int(iterations),
    }


def verify_pin(pin: str, verifier: dict[str, Any] | None) -> bool:
    if not isinstance(verifier, dict) or not isinstance(pin, str):
        return False
    try:
        salt = bytes.fromhex(verifier["salt"])
        expected = bytes.fromhex(verifier["hash"])
        iterations = int(verifier.get("iterations", PBKDF2_ITERATIONS))
        if not (1 <= iterations <= 10_000_000):
            return False
        actual = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)
    except (KeyError, TypeError, ValueError):
        return False
    return hmac.compare_digest(actual, expected)


class SecretServiceUnavailable(RuntimeError):
    pass


class SecretStore:
    """Thin, dependency-free Secret Service client (``libsecret`` tool)."""

    SERVICE = "org.whatsduo.WhatsDuo"

    def __init__(self, service: str = SERVICE) -> None:
        self.service = service
        self._tool = shutil.which("secret-tool") if hasattr(shutil, "which") else None

    def available(self) -> bool:
        return bool(self._tool)

    def _attributes(self, key: str) -> list[str]:
        return ["service", self.service, "key", key]

    def get(self, key: str) -> str | None:
        if not self.available():
            raise SecretServiceUnavailable("secret-tool not installed or Secret Service unavailable")
        try:
            result = subprocess.run(
                [self._tool, "lookup", *self._attributes(key)],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SecretServiceUnavailable(str(exc)) from exc
        if result.returncode != 0:
            return None
        return result.stdout.rstrip("\n")

    def set(self, key: str, secret: str) -> None:
        """Store a secret; the value is passed on stdin, never in argv."""
        if not self.available():
            raise SecretServiceUnavailable("secret-tool not installed or Secret Service unavailable")
        if not isinstance(secret, str):
            raise TypeError("secret must be a string")
        try:
            result = subprocess.run(
                [self._tool, "store", "--label", f"WhatsDuo: {key}", *self._attributes(key)],
                input=secret, capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SecretServiceUnavailable(str(exc)) from exc
        if result.returncode != 0:
            raise SecretServiceUnavailable(result.stderr.strip() or "secret-tool store failed")

    def delete(self, key: str) -> bool:
        if not self.available():
            return False
        try:
            result = subprocess.run(
                [self._tool, "clear", *self._attributes(key)],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return result.returncode == 0
