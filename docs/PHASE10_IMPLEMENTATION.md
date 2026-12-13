# Phase 10 implementation report — Local configuration & state conformance audit

**Version:** 1.17.0. **Config schema:** still v2 (two additive settings and one
additive shortcut). **Branch:** `arena/ca90b8e0-whatsduo`. **Date:** 2026-12-11.

## 1. Scope and decision

Phase 10 adds a user-initiated, local-only audit of the *shape* of WhatsDuo's
own configuration, shortcuts, known local JSON state files, known file modes,
quarantine files and encrypted backup metadata. It fills the gap between the
Phase 7 health report, Phase 8 data lifecycle and Phase 9 session integrity
views: a maintainer can now see typed-setting mismatches, unknown or duplicate
shortcut keys, future/invalid state schemas, relaxed known-file permissions and
preserved quarantine/backup files in one bounded report.

The feature deliberately does **not** export configuration contents, account
names or IDs, workspace names or IDs, notification bodies, chat content, DOM
state, credentials, cookies, Chromium profile contents, encrypted backup
plaintext, backup filenames, URLs or absolute home paths. It never decrypts a
backup, opens a socket, sends telemetry, adds a background job or adds a new
runtime dependency. Dry-run is the default. Explicit apply normalises only
known regular non-symlink local file modes to `0600` on POSIX; it never changes
file contents or deletes quarantine/backup files.

## 2. Pure bounded domain layer

`whatsduo/core/config_conformance.py` is Qt-free and defines:

- `FORMAT = "whatsduo-config-conformance-v1"`, report schema v1,
  `MAX_REPORT_BYTES = 512 KiB` inherited from the health-report bounds,
  `MAX_FILES/MAX_FINDINGS/MAX_ACTIONS = 200`, and `EXPECTED_FILE_MODE = 0o600`.
- `ConfigConformancePolicy` with additive settings
  `config_conformance_enabled=True` and `config_conformance_strict=True`;
  `dry_run=True` and `normalize_file_modes=False` are always the generated
  defaults.
- `_read_regular_json()` uses `O_NOFOLLOW` plus `fstat()` and bounded file
  sizes; `_lstat_regular()` records metadata without following a final
  symlink. Missing known files are reported as missing, not silently created.
- `_safe_state_inventory()` uses fixed IDs (`state-001`, `quarantine-001`,
  `backup-001`, …) instead of filenames or paths. It lists the eight
  `KNOWN_STATE_FILES`, quarantine files matching the established suffix
  pattern and `*.whatsduobak` metadata by size/mode only.
- `_config_findings()` reports unsafe/duplicate account IDs, duplicate display
  names, unknown/invalid typed settings, unknown/duplicate/invalid shortcut
  keys. `_file_findings()` reports future schemas, invalid JSON, relaxed file
  modes, quarantine files, backup files and static capability-boundary
  findings.
- `build_config_conformance_report()` performs a dry-run scan and builds a
  bounded document with `app`, `policy`, `summary`, `files`, `findings`,
  `actions`, `checks`, `capability_scan`, `privacy`, `limitations` and
  `redactions` sections.
- `apply_config_conformance_plan()` requires an explicit call, uses
  `O_NOFOLLOW` + `fchmod(fd, 0600)` on regular files, never chmods a parent
  directory and never rewrites file contents.
- `_write_report_atomic()` uses `mkstemp()`, `fchmod(0600)`, `fsync()` and
  `os.replace()`; it does not chmod an existing export directory.
- `validate_config_conformance_report()` checks JSON serialisability, size,
  format/schema, ISO timestamp, app version/source, section shapes, forbidden
  keys, bounded IDs, file/action/finding/check shapes, policy/action/summary
  consistency, privacy flags, forbidden text and account/workspace identifier
  patterns. `validate_config_conformance_markdown()` checks required sections
  and the same privacy invariants.

## 3. Standalone no-Qt verifier CLI

`scripts/verify-config-conformance.py` is executable and imports only the pure
layer, `whatsduo.__version__`, `whatsduo.core.config.data_dir` and the standard
library. It supports `--root`, `--version`, `--source`,
`--generate-json`, `--generate-markdown`, `--verify` and explicit `--apply`.
Generated JSON and Markdown reports are validated before and after writing,
and are atomically written with `0600` permissions. `--verify` accepts one or
more existing JSON/Markdown reports and returns a non-zero exit code for a
tampered or privacy-violating document. The CLI never imports PyQt6, starts a
browser session, decrypts a backup or makes a network request.

## 4. Qt and desktop integration

- `whatsduo/ui/config_conformance_panel.py` adds preview, explicit file-mode
  normalisation, JSON/Markdown export, verifier and Markdown preview controls
  with tables for local files, findings, state schemas, preserved
  backup/quarantine entries and planned actions. An invalid report is rejected
  without a preview.
- `whatsduo/ui/phase6_dialogs.py` registers the twelfth Command Center
  **Config Conformance** tab, wires callbacks and adds an overview/settings
  button. `whatsduo/ui/phase6_panels.py` adds the overview button and privacy
  text.
- `whatsduo/ui/main_window.py` adds five command-registry entries
  (`tools.config_conformance`, `tools.verify_config_conformance_report`,
  `actions.apply_config_conformance_permissions`,
  `actions.export_config_conformance_report_json`,
  `actions.export_config_conformance_report_markdown`), the additive
  `Ctrl+Shift+G` shortcut, Command Center/Tools menu entries, Preferences
  wiring and user-confirmed generate/apply/export/verify methods.
- `whatsduo/desktop/dbus_service.py` exposes `OpenConfigConformance()`;
  `whatsduo/app.py` maps it to `MainWindow.open_config_conformance()`.
- `whatsduo/ui/dialogs.py` adds a Preferences → Config conformance tab with
  two additive checkboxes and an **Open Config Conformance** button.
- `whatsduo/core/models.py` adds `config_conformance_enabled` and
  `config_conformance_strict` to the existing schema-v2 settings and adds the
  `config_conformance: Ctrl+Shift+G` default shortcut. Older v2 configs
  receive these defaults; no migration or key removal is needed.

## 5. Version, release and documentation refresh

Version metadata was refreshed to 1.17.0 in `pyproject.toml`,
`whatsduo/__init__.py`, AppImage/PKGBUILD/DEB/Snap/RPM recipes, AppStream,
README, the user guide, `scripts/update-over-ssh.sh`,
`scripts/verify-ecosystem.py` and `examples/ecosystem/README.md`. The example
release was rotated to `examples/ecosystem/release-1.17.0.json` with a fresh
ephemeral Ed25519 key; `whatsduo/ecosystem/keys.py` received the new public
key and embedded signed release. The private half was discarded and no secret
is stored. Historical 1.16.0/1.15.0 entries remain in the changelog, AppStream
and older implementation reports. Future signed-release tests now use 1.18.0.

`CHANGELOG.md`, `README.md`, `docs/ASSESSMENT.md` (Phase 10 roadmap row and
status), `docs/ARCHITECTURE.md` (ADR-30, title now Phases 1–10),
`docs/USER_GUIDE.md`, `docs/TESTING.md`, `docs/RESTRICTIONS.md`,
`.github/workflows/test.yml` (new standalone CLI step), `tests/test_packaging.py`,
`tests/test_desktop.py`, tab-count expectations, shortcut expectations and
package descriptions were updated. `docs/PHASE10_IMPLEMENTATION.md` is this
report. Phase 5b remains explicitly deferred.

## 6. Tests

`tests/test_phase10_core.py` covers additive settings, bounded/validated
dry-run reports, configuration/shortcut/schema/file-mode findings,
quarantine/backup metadata, strict-off and disabled-control behaviour,
symlink refusal, explicit apply preserving file contents, atomic `0600`
exports without parent-mode changes, validator rejection cases and Markdown
privacy invariants.

`tests/test_phase10_qt.py` covers the twelfth Command Center tab, panel
rendering and invalid-report rejection, Preferences settings and opener,
command/shortcut/menu wiring, user-confirmed apply, JSON/Markdown export and
verification, and disabled-control refusal. Existing D-Bus, packaging,
release, config/model and Phase 6–9 Qt expectations were refreshed for the
additive shortcut, D-Bus method, 12-tab Command Center and 1.17.0 version.

## 7. Validation

Final automated results (this branch):

- Focused Phase 10 pure + offscreen Qt tests: `15 passed in 0.56s`.
- Full offscreen Qt suite: `338 passed in 21.95s`.
- Full no-Qt suite: `225 passed, 11 skipped in 4.67s`.
- Phase 6–10 integration suite: `83 passed in 3.48s`.
- `python -m compileall -q whatsduo whatsduo.py windows`: PASS.
- `scripts/verify-ecosystem.py`: PASS — embedded/example plugins and
  `release 1.17.0` verified; `update_available=False`.
- `PATH=.venv/bin:$PATH bash scripts/validate-packages.sh`: PASS — metadata
  and YAML OK, `rpmspec` unavailable so RPM spec parse was skipped, DEB
  `/home/user/WhatsDuo/pkg/validation/whatsduo_1.17.0_all.deb`.
- Standalone no-Qt config conformance CLI: PASS — dry-run JSON/Markdown
  generation and verification, then explicit `--apply` and verification.
  Exports were `0600`; the data directory stayed `0755`; a `0644`
  `workspaces.json`, quarantine file and encrypted backup became `0600`
  without content changes.
- `git diff --check`: clean.

These are pure-domain, offscreen-Qt stub, packaging-metadata and CLI checks.
They do **not** claim live GNOME/KDE, X11/Wayland, QtWebEngine, WhatsApp Web,
real-network, QR pairing, system D-Bus activation or packaged-install
validation; those remain maintainer desktop checks in `docs/TESTING.md`.

## 8. Limitations and deferred work

The verifier checks structure, bounds and privacy invariants, not every
possible source vulnerability or live desktop behaviour. Reports are not
backups, restore tools, signed attestations, security audits or live WhatsApp
Web connection checks. Encrypted backups are never decrypted; quarantine and
backup files are never deleted. Apply changes only known local file modes, not
directory modes, file contents or schema versions. No network request,
telemetry, background job or new runtime dependency is added. Phase 5b —
OS-confined executable plugins, a network marketplace, signed production
binaries/releases and automatic updates — remains future work.
