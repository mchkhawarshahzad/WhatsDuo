#!/usr/bin/env python3
"""Install/update bootstrap: make sure one notification-routing rule exists.

Automation -> Notification routing used to come up empty on a fresh setup,
which made the feature look broken. This seeds a single, fully permissive
starter rule the first time the local state is seen.

The contract is deliberately forgiving: this script always exits 0 and prints
exactly one status word on stdout, because failing to seed a cosmetic starter
rule must never block or fail an install or a update. Rules the user already
has - or deletes later - are never touched.

Usage:
    seed-notification-rule.py [ROOT]

ROOT defaults to the normal WhatsDuo data directory (``$XDG_DATA_HOME/WhatsDuo``
or ``~/.local/share/WhatsDuo``).
"""
from __future__ import annotations

import sys
from pathlib import Path

# Allow `python3 scripts/seed-notification-rule.py` from any working directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from whatsduo.core.config import data_dir  # noqa: E402
from whatsduo.core.notification_routing import NotificationRuleStore  # noqa: E402

SEEDED = "seeded"
EXISTS = "exists"
UNAVAILABLE = "unavailable"


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else data_dir()
    try:
        store = NotificationRuleStore(root / "notification-routing.json")
        rule = store.ensure_default_rule()
    except Exception as exc:  # defensive: never break an install or update
        print(UNAVAILABLE)
        print(f"    could not seed the default routing rule: {exc}", file=sys.stderr)
        return 0
    print(SEEDED if rule is not None else EXISTS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
