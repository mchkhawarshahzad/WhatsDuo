#!/usr/bin/env python3
"""Build a signed declarative plugin/theme package.

Inputs are a JSON manifest, a JSON content file and an unencrypted Ed25519
private key PEM. The private key must be 0600 on POSIX and must not be stored
in the repository. The output is a deterministic .wdplugin ZIP.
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

from whatsduo.core.signed_packages import build_signed_package  # noqa: E402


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
    parser.add_argument("--content", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        content = json.loads(args.content.read_text(encoding="utf-8"))
        raw = build_signed_package(manifest, content, _load_private_key(args.key))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(raw)
    print(f"Wrote signed package {args.output} ({len(raw)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
