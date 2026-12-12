#!/usr/bin/env python3
"""Verify shipped example plugin/theme packages and the signed release file."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from whatsduo import __version__  # noqa: E402
from whatsduo.core.ecosystem import decode_bundled_package  # noqa: E402
from whatsduo.core.releases import verify_signed_release  # noqa: E402
from whatsduo.core.signed_packages import load_signed_package  # noqa: E402
from whatsduo.ecosystem.keys import (  # noqa: E402
    EXAMPLE_PLUGIN_PACKAGES,
    EXAMPLE_SIGNED_RELEASE,
    TRUSTED_PLUGIN_KEYS,
    TRUSTED_RELEASE_KEYS,
)


def main() -> int:
    for raw_b64 in EXAMPLE_PLUGIN_PACKAGES:
        package = load_signed_package(
            decode_bundled_package(raw_b64), TRUSTED_PLUGIN_KEYS, __version__
        )
        print(f"embedded {package.manifest.id}: {package.manifest.kind} verified")
    for path in sorted((ROOT / "examples/ecosystem").glob("*.wdplugin")):
        package = load_signed_package(path, TRUSTED_PLUGIN_KEYS, __version__)
        print(f"{path.name}: {package.manifest.kind} verified")
    embedded = verify_signed_release(
        EXAMPLE_SIGNED_RELEASE, TRUSTED_RELEASE_KEYS, __version__
    )
    release_path = ROOT / "examples/ecosystem/release-1.12.0.json"
    from_file = verify_signed_release(
        json.loads(release_path.read_text(encoding="utf-8")),
        TRUSTED_RELEASE_KEYS,
        __version__,
    )
    print(
        f"release {embedded.latest_version}: embedded and {release_path.name} verified; "
        f"update_available={from_file.update_available}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
