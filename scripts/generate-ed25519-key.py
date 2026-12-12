#!/usr/bin/env python3
"""Generate an Ed25519 key pair for signing ecosystem artifacts.

The private key is written with 0600 permissions and must stay outside the
repository. This script never stores a private key in the project.
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from whatsduo.core.signing import public_key_pem  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", required=True, type=Path)
    parser.add_argument("--public", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.private.exists() or args.public.exists():
        parser.error("Refusing to overwrite an existing key file")
    key = Ed25519PrivateKey.generate()
    private_bytes = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    args.private.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(args.private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(private_bytes)
    if os.name != "nt":
        os.chmod(args.private, stat.S_IRUSR | stat.S_IWUSR)
    args.public.parent.mkdir(parents=True, exist_ok=True)
    args.public.write_text(public_key_pem(key), encoding="ascii")
    print(f"Wrote private key {args.private} (0600) and public key {args.public}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
