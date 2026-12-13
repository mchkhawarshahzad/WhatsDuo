# Phase 9 implementation report — Local session isolation & profile integrity audit

**Version:** 1.16.0. **Config schema:** still v2 (two additive settings and one
additive shortcut). **Branch:** `arena/7770c8f4-whatsduo`. **Date:** 2026-12-11.

## Scope

Phase 9 adds a user-initiated, local-only audit of the shape and permissions of
WhatsDuo's own profile directories. It is deliberately metadata-only:

- expected account profile directories under the data root;
- the optional Phase 4b `isolated/` worker root and its account directories;
- POSIX `lstat()` modes, symlink flags, bounded entry counts and device/inode
  collisions that could indicate two expected paths resolving to one directory;
- unreferenced orphan profile directories, known local state-file modes and
  quarantine filenames;
- strict privacy and schema invariants for JSON and Markdown reports.

It never reads Chromium profile contents, cookies, caches, chat content, DOM
state, credentials, Secret Service values, AI keys or proxy credentials. It
never opens a socket, sends telemetry, starts a background job or adds a
runtime dependency. Quarantine files and orphan directories are listed and
preserved. Dry-run is the default; an explicit apply mode may normalise only
expected, existing, non-symlink directory permissions to `0700` on POSIX. File
contents are never rewritten.

## Pure domain layer

`whatsduo/core/session_integrity.py` provides:

- `FORMAT = "whatsduo-session-integrity-v1"` and report schema `1`;
- `SessionIntegrityPolicy` with bounded `enabled`, `strict_permissions`,
  `dry_run`, `normalize_permissions`, `max_accounts` and `max_profiles`;
- `build_session_integrity_report()` for read-only dry-run audits;
- `apply_session_integrity_plan()` for explicit permission normalisation;
- `session_integrity_context_from_root()` for offline CLI/test contexts;
- `report_to_markdown()` and `export_session_integrity_report()` with atomic
  `0600` writes that never chmod an existing parent directory;
- `validate_session_integrity_report()` and
  `validate_session_integrity_markdown()`.

Permission normalisation opens expected directories with `O_DIRECTORY` and
`O_NOFOLLOW` where available and uses `fchmod()` on the directory descriptor,
so a symlink raced into an expected path cannot redirect the permission
change. Report exports use a local atomic writer that creates a `0600`
temporary file and never chmods an existing parent directory, so exporting a
report inside the data root does not silently normalise that directory. The
JSON validator enforces format/schema, timestamp, app
version/source, config schema v2, bounded serialised size, required
object/list sections, policy/action/summary consistency, fixed privacy flags,
forbidden keys and strings, account/workspace identifier patterns,
state-file/quarantine/profile/finding/action/check shapes and bounded list
sizes. The Markdown validator enforces the title, required sections,
no-network/no-telemetry,
session-content and quarantine-preservation invariants plus the same
identifier/forbidden-text checks. Reports contain only counts, fixed labels,
redacted sanitised paths and static capability-scan metadata.

`SessionIntegrityPolicy.from_settings()` reads additive
`session_integrity_enabled` and `session_integrity_strict_permissions` settings.
Existing v2 configs receive safe defaults. The standalone
`scripts/verify-session-integrity.py` imports only the pure layer, supports
`--generate-json`, `--generate-markdown`, `--verify` and explicit `--apply`,
and works with PyQt6 unavailable.

## Qt and desktop integration

- `whatsduo/ui/session_integrity_panel.py` adds the eleventh Command Center
  tab with preview, normalise, export and verify actions, bounded tables and a
  redacted Markdown preview.
- `whatsduo/ui/phase6_dialogs.py` registers the `Session Integrity` tab,
  overview/settings quick actions and panel callbacks.
- `whatsduo/ui/phase6_panels.py` adds the overview quick action and explains
  the Phase 9 privacy boundary.
- `whatsduo/ui/main_window.py` adds five command-registry entries, the
  `Ctrl+Shift+O` `session_integrity` shortcut, Command Center/Tools menu
  actions, report generation/apply/export/verify methods and the Preferences
  callback.
- `whatsduo/ui/dialogs.py` adds a Preferences → Sessions tab with two
  additive settings and an **Open Session Integrity** button.
- `whatsduo/desktop/dbus_service.py` exposes `OpenSessionIntegrity()`;
  `whatsduo/app.py` wires it to the window.
- `whatsduo/core/models.py` keeps config schema v2, adds two settings and the
  additive shortcut without removing any existing key.

No live web view, browser session, network request or D-Bus call is made by the
audit itself; D-Bus only opens the local panel.

## Version, release and documentation

Version metadata was refreshed to 1.16.0 in `whatsduo/__init__.py`,
`pyproject.toml`, DEB/RPM/Snap/Arch/AppImage recipes, AppStream metadata,
README, user guide and scripts. A new AppStream release entry was added while
the historical 1.15.0 entry remains. The signed example release manifest was
rotated to `examples/ecosystem/release-1.16.0.json` with a fresh ephemeral
Ed25519 key; the private half was discarded, the old 1.15.0 manifest was
removed, `whatsduo/ecosystem/keys.py` and `scripts/verify-ecosystem.py` were
updated, and `scripts/verify-ecosystem.py` reports
`release 1.16.0 ... verified; update_available=False`.

Docs updated: `README.md`, `CHANGELOG.md`, `docs/ASSESSMENT.md` (roadmap row
and implementation status), `docs/ARCHITECTURE.md` (ADR-29), this report,
`docs/USER_GUIDE.md`, `docs/TESTING.md`, `docs/RESTRICTIONS.md`,
`examples/ecosystem/README.md`, package descriptions,
`.github/workflows/test.yml` (new CLI step) and the 1.16.0 spec changelog.
Phase 5b remains explicitly deferred.

## Tests

New `tests/test_phase9_core.py` covers additive settings/shortcut, report
schema and privacy flags, no-network/no-write dry-run, symlink safety and a
no-follow symlink-race case, explicit apply preserving file
contents/quarantine/orphans, disabled policy, relaxed strict-permission
reporting, validator tampering, private-mode exports that do not change the
parent directory mode, and a Qt-free subprocess CLI with a PyQt6 import trap.
New
`tests/test_phase9_qt.py` covers the panel, eleventh Command Center tab,
Preferences → Sessions, MainWindow commands/shortcut/callbacks, and
generate/apply/export/verify flows.

Existing tab-count, shortcut, D-Bus method, version and future-release tests
were updated for the 11-tab Command Center, `Ctrl+Shift+O`,
`OpenSessionIntegrity()` and 1.16.0 current version.

Final validation on `arena/7770c8f4-whatsduo`:

- `python -m compileall` and packaging/shell syntax checks: PASS.
- `scripts/verify-ecosystem.py`: PASS — `release 1.16.0: embedded and
  release-1.16.0.json verified; update_available=False`.
- Focused Phase 9 pure + offscreen Qt tests: `18 passed in 0.58s`.
- Phase 6–9 Qt/desktop/model/packaging/release integration subset:
  `73 passed in 3.89s`.
- Full offscreen Qt suite (repeated twice with generated runtime stubs):
  `322 passed in 13.01s` and `322 passed in 13.26s`.
- Full no-Qt suite: `215 passed, 10 skipped in 3.63s`.
- `scripts/validate-packages.sh`: PASS — metadata, YAML, signed examples and
  `pkg/validation/whatsduo_1.16.0_all.deb`; `rpmspec` unavailable, so RPM
  spec parse was skipped.
- Standalone no-Qt CLI smokes: health, data-lifecycle and session-integrity
  JSON/Markdown generation/verification passed; explicit session-integrity
  `--apply` produced a valid audit and `0600` exports.
- `git diff --check`: clean.

## Limitations

The audit is a point-in-time local metadata check, not a backup/restore tool,
signed attestation, security audit, live WhatsApp Web connection check or
proof that a QtWebEngine profile is valid. The verifier checks structure and
privacy invariants, not every possible source vulnerability. Symlinks,
quarantine files and orphan profile directories are reported but preserved;
they are never followed, repaired or deleted by this phase. Offscreen Qt tests
and generated runtime stubs are not live GNOME/KDE, QtWebEngine, WhatsApp Web,
real-network or packaged-install validation. No live desktop validation was
performed in this sandbox.
