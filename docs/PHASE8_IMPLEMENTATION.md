# Phase 8 implementation — Local data lifecycle & retention controls

**Version:** 1.15.0. **Config schema:** still v2 (two additive settings and one
additive shortcut). **Branch:** `arena/4361c808-whatsduo`. **Date:** 2026-12-11.
**Scope:** local-only, user-initiated audit and bounded trimming of the app's
own JSON histories. No new runtime dependency, network request, telemetry or
background job is added.

## 1. Pure data lifecycle layer

`whatsduo/core/data_lifecycle.py` contains no Qt, WebEngine, socket or chat
imports. It defines:

- `FORMAT = "whatsduo-data-lifecycle-v1"` and report schema v1;
- a bounded `RetentionPolicy` with defaults (`enabled=True`, `dry_run=True`,
  notification `200`, workspace history `100`, command usage `200`,
  routing/schedule rules/history `100`, recovery `500`, diagnostics `200`,
  performance `240`);
- ten explicit `RETENTION_TARGETS` across `config.json`, `workspaces.json`,
  `command-usage.json`, `notification-routing.json`,
  `workspace-schedules.json`, `session-recovery.json`,
  `network-diagnostics.json` and `performance-history.json`;
- `build_data_lifecycle_report()` — a dry-run audit that never writes state;
- `apply_retention_plan()` — an explicit apply-mode audit that rewrites only
  known local state documents atomically with `0600` permissions;
- `report_to_markdown()`, `export_data_lifecycle_report()`,
  `validate_data_lifecycle_report()` and
  `validate_data_lifecycle_markdown()`.

Missing, oversized, invalid or future-schema state files are reported and left
untouched. Quarantine files are listed but never deleted. Accounts, QR logins,
Chromium profiles, cookies, caches, downloads, chat content, DOM state and
credentials are outside the retention scope. The layer reuses the Phase 7
privacy helpers, state-file inventory and capability-boundary scan without
reading raw history records into the report.

The JSON report has `app`, `policy`, `summary`, `state_files`,
`quarantine_files`, `capability_scan`, `actions`, `checks`, `privacy`,
`limitations` and `redactions`. Privacy flags are all `false`, including
`session_data_modified` and `quarantine_files_deleted`. The validator checks
serializability, size, forbidden keys/text, account/workspace identifier
patterns, timestamps, semantic versions, source labels, config schema,
required sections, policy bounds, action/status/count consistency,
summary/check consistency and privacy invariants. Markdown must contain
`## Summary`, `## Policy`, `## Actions`, `## State files`,
`## Capability scan`, `## Privacy`, `## Limitations`, `## Redactions` and the
no-network, no-telemetry and quarantine-preservation statements.

## 2. Standalone no-Qt CLI

`scripts/verify-data-lifecycle.py` is executable and imports only the pure
layer plus config/version helpers. It can generate a dry-run JSON/Markdown
report, verify existing reports and explicitly apply retention with `--apply`.
Dry-run is the default; `--apply` prints the number of trimmed records and can
write an apply-mode audit. It works with PyQt6 unavailable, makes no network
request and never opens a web session. A tampered report exits non-zero.

## 3. Qt and desktop integration

- `whatsduo/ui/data_lifecycle_panel.py` adds the tenth Command Center tab with
  **Preview retention**, **Apply retention**, **Export JSON**, **Export
  Markdown** and **Verify an existing report** actions. It renders bounded
  action/state/quarantine tables, the policy and summary, and a validated
  Markdown preview.
- `CommandCenterDialog` now has ten tabs; Overview and Settings shortcuts open
  Data Lifecycle. `PreferencesDialog` has a Data tab with two additive
  settings and an **Open Data Lifecycle** button.
- `MainWindow` registers five commands (`tools.data_lifecycle`,
  `tools.verify_data_lifecycle_report`,
  `actions.apply_data_lifecycle_retention`,
  `actions.export_data_lifecycle_report_json`,
  `actions.export_data_lifecycle_report_markdown`), the additive
  `Ctrl+Shift+Y` `data_lifecycle` shortcut, Command Center and Tools menu
  actions, a confirmation-gated apply method, validated exports and an offline
  report verifier.
- `AppDBusService` exposes `OpenDataLifecycle()`; `whatsduo/app.py` wires it to
  `MainWindow.open_data_lifecycle()`. Opening the panel never generates,
  applies or sends a report.
- `AppSettings` gains `data_lifecycle_enabled` and
  `data_lifecycle_dry_run` with safe defaults; `default_shortcuts()` gains
  `data_lifecycle`. Config schema remains v2, so no migration is required.

## 4. Tests

- `tests/test_phase8_core.py`: nine pure-domain tests cover additive settings,
  report schema/privacy flags, no-network/no-write dry run, explicit apply and
  `0600` atomic writes, disabled/future-schema preservation, validator
  rejection paths, Markdown invariants, both export formats and the standalone
  no-Qt CLI's generate/verify/apply/tamper behaviour.
- `tests/test_phase8_qt.py`: five offscreen Qt tests cover the panel, the tenth
  Command Center tab, Preferences → Data, MainWindow commands/shortcut/menus
  and confirmation-gated apply/export/verify integration.
- Existing packaging, version, D-Bus, shortcut and Command-Center tests were
  updated. `.github/workflows/test.yml` runs the new CLI alongside the Phase 7
  verifier.

## 5. Metadata and documentation

Version metadata was refreshed to 1.15.0 in `whatsduo/__init__.py`,
`pyproject.toml`, DEB/RPM/Arch/Snap/AppImage recipes, AppStream metadata,
README, user guide and scripts. A signed example release manifest is rotated to
`examples/ecosystem/release-1.15.0.json` with a fresh ephemeral Ed25519 key;
the private half is discarded. `CHANGELOG.md`, `docs/ASSESSMENT.md`,
`docs/ARCHITECTURE.md` (ADR-28), `docs/RESTRICTIONS.md`, `docs/TESTING.md` and
`docs/USER_GUIDE.md` describe the new controls and their limits. Phase 5b
remains future work.

## 6. Validation

Final validation was run on `arena/4361c808-whatsduo` after the 1.15.0
metadata refresh and signed example release rotation.

- `python -m compileall -q whatsduo whatsduo.py windows
  scripts/verify-data-lifecycle.py`: PASS.
- `bash -n` for all shell scripts: PASS.
- `scripts/verify-ecosystem.py`: PASS — `release 1.15.0: embedded and
  release-1.15.0.json verified; update_available=False`.
- Focused Phase 8 pytest suites: **14 passed in 0.70s**.
- Focused integration/version/packaging suites: **90 passed in 12.99s**.
- Full offscreen Qt suite: **304 passed in 12.44s**; repeated
  **304 passed in 12.12s**.
- Full no-Qt suite (`PYTHONPATH=/tmp/noqt:/home/user/WhatsDuo`):
  **202 passed, 9 skipped in 3.50s**.
- Standalone no-Qt data lifecycle CLI: dry-run generated/verified JSON and
  Markdown reports with `0600` modes; explicit `--apply` trimmed five bounded
  records and produced a valid apply-mode audit.
- `scripts/validate-packages.sh`: PASS —
  `whatsduo_1.15.0_all.deb` validated; `rpmspec` unavailable, so RPM spec
  parsing was skipped.
- `git diff --check`: clean.

No live GNOME/KDE, QtWebEngine, WhatsApp Web, real-network or packaged-install
validation is claimed. Offscreen stubs and fakes are not live validation.
