#!/usr/bin/env python3
"""Sign a release manifest for explicit WhatsDuo update checks.

The manifest must contain version, date, notes, a bare HTTPS url and key_id.
The Ed25519 private key must be 0600 on POSIX and outside the repository.
The app verifies the output before showing any release metadata.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from whatsduo.core.releases import sign_release_manifest  # noqa: E402


def _load_private_key(path: Path) -> Ed25519PrivateKey:
    if os.name != "nt" and stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("Private key is group/world accessible; chmod it to 0600")
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("An Ed25519 private key is required")
    return key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        fields = json.loads(args.manifest.read_text(encoding="utf-8"))
        signed = sign_release_manifest(fields, _load_private_key(args.key))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(signed, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote signed release manifest {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
