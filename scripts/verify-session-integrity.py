#!/usr/bin/env python3
"""Generate, verify and optionally normalise local session integrity metadata.

This standalone tool imports only the pure-Python session integrity layer. It
never imports Qt, opens a browser session, reads Chromium profile contents,
reads chat content or makes a network request. Dry-run is the default;
``--apply`` explicitly normalises expected directory permissions to 0700 on
POSIX and writes an audit report. File contents, quarantine files and orphan
profile directories are never modified or deleted.

Examples:

  python3 scripts/verify-session-integrity.py --root ~/.local/share/WhatsDuo \
      --generate-json report.json --generate-markdown report.md \
      --verify report.json report.md

  python3 scripts/verify-session-integrity.py --root ~/.local/share/WhatsDuo \
      --apply --generate-json applied.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from whatsduo import __version__  # noqa: E402
from whatsduo.core.config import data_dir  # noqa: E402
from whatsduo.core.session_integrity import (  # noqa: E402
    MAX_REPORT_BYTES,
    SessionIntegrityError,
    apply_session_integrity_plan,
    build_session_integrity_report,
    export_session_integrity_report,
    report_to_markdown,
    session_integrity_context_from_root,
    validate_session_integrity_markdown,
    validate_session_integrity_report,
)


def _verify_one(path: Path) -> list[str]:
    try:
        size = path.stat().st_size
    except OSError as exc:
        return [f"cannot read {path}: {type(exc).__name__}"]
    if size > MAX_REPORT_BYTES:
        return [f"report exceeds {MAX_REPORT_BYTES} bytes"]
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown"}:
        kind = "markdown"
    elif suffix == ".json":
        kind = "json"
    else:
        try:
            kind = "json" if path.read_text(encoding="utf-8").lstrip().startswith("{") else "markdown"
        except (OSError, UnicodeError) as exc:
            return [f"cannot read {path}: {type(exc).__name__}"]
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return [f"cannot read {path}: {type(exc).__name__}"]
    if kind == "json":
        try:
            document = json.loads(text)
        except ValueError as exc:
            return [f"invalid JSON: {exc}"]
        return validate_session_integrity_report(document)
    return validate_session_integrity_markdown(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate and verify local WhatsDuo session integrity reports.",
    )
    parser.add_argument("--root", type=Path, default=data_dir(),
                        help="WhatsDuo data directory to audit (default: XDG data dir).")
    parser.add_argument("--version", default=__version__,
                        help="Application version recorded in generated reports.")
    parser.add_argument("--source", choices=("offline-cli", "test"), default="offline-cli",
                        help="Source label for generated reports.")
    parser.add_argument("--generate-json", type=Path, metavar="PATH",
                        help="Generate and atomically write a JSON report to PATH.")
    parser.add_argument("--generate-markdown", type=Path, metavar="PATH",
                        help="Generate and atomically write a Markdown report to PATH.")
    parser.add_argument("--apply", action="store_true",
                        help="Explicitly normalise expected local directory permissions to 0700.")
    parser.add_argument("--verify", nargs="+", type=Path, metavar="PATH",
                        help="Verify one or more existing JSON or Markdown reports.")
    args = parser.parse_args(argv)
    if not (args.generate_json or args.generate_markdown or args.apply or args.verify):
        parser.error("specify --generate-json, --generate-markdown, --apply or --verify")
    status = 0

    if args.generate_json or args.generate_markdown or args.apply:
        context = session_integrity_context_from_root(
            args.root, version=args.version, source=args.source,
        )
        if args.apply:
            document = apply_session_integrity_plan(args.root, context)
            print(f"normalised directory permissions: {document['summary']['applied_normalization_count']} action(s)")
        else:
            document = build_session_integrity_report(context)
            print(f"dry-run audit: {document['summary']['proposed_normalization_count']} action(s) proposed")
        issues = validate_session_integrity_report(document)
        if issues:
            print("Generated report failed validation:", file=sys.stderr)
            for issue in issues:
                print(f"  - {issue}", file=sys.stderr)
            return 1
        outputs: list[Path] = []
        try:
            if args.generate_json:
                outputs.append(export_session_integrity_report(args.generate_json, document, "json"))
            if args.generate_markdown:
                outputs.append(export_session_integrity_report(args.generate_markdown, document, "markdown"))
        except (SessionIntegrityError, OSError) as exc:
            print(f"Could not write report: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        markdown = report_to_markdown(document)
        markdown_issues = validate_session_integrity_markdown(markdown)
        if markdown_issues:
            print("Generated Markdown failed validation:", file=sys.stderr)
            for issue in markdown_issues:
                print(f"  - {issue}", file=sys.stderr)
            return 1
        for path in outputs:
            print(f"generated {path.name}: valid")

    for path in args.verify or []:
        issues = _verify_one(path)
        if issues:
            status = 1
            print(f"{path.name}: invalid")
            for issue in issues:
                print(f"  - {issue}", file=sys.stderr)
        else:
            print(f"{path.name}: valid")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
