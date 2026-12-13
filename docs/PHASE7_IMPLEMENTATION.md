# Phase 7 implementation — Local health reports

**Version:** 1.14.0. **Config schema:** still v2 (no settings migration; one
additive, bounded shortcut). **Runtime dependencies:** unchanged. **Status:**
implemented, automated tests and packaging validation complete; no live
GNOME/KDE, QtWebEngine, WhatsApp Web or real-network validation is claimed.

## Goal

Give users an explicit, offline way to inspect and export a bounded,
privacy-preserving summary of observable local app state. A report must never
become a telemetry channel, a chat-content reader, a credential dump or a fake
WhatsApp connection indicator. Generation and export are user-initiated; the
standalone verifier works without Qt.

## Domain layer — `whatsduo/core/health_report.py`

The pure module defines `whatsduo-health-report-v1` with schema version 1 and
these required sections: `app`, `summary`, `settings`, `workspaces`, `commands`,
`automation`, `recovery`, `diagnostics`, `performance`, `downloads`, `privacy`,
`capability_scan`, `state_files`, `quarantine_files`, `checks`, `limitations`
and `redactions`. It has no Qt, WebEngine, socket, telemetry or chat imports.

### Aggregation

`build_health_report()` composes only bounded numeric/count summaries:

* app/version/platform/Python/Qt versions, config schema and data-directory
  display name;
* selected settings flags and policy limits;
* workspace profile counts, active-profile presence, include-all/explicit
  counts, history count and manual override;
* command registry category/shortcut counts and usage-history totals;
* routing-rule, schedule, timezone and overnight-schedule counts;
* page-state status counts and loaded/failed/blank totals;
* diagnostics result/latency-free pass counts and last-check timestamp;
* recovery kind counts, automatic/manual/recovered/limit-reached totals;
* performance sample count, RSS/CPU/renderer/cache/download/startup aggregates
  and advisory recommendations;
* download active/completed counts;
* notification-history **count only**.

Account IDs, workspace IDs, account names, workspace names, notification
titles/bodies, chat content, DOM state, PIN verifiers, Secret Service values,
AI keys, proxy hosts/credentials, cookies, tokens, diagnostics hosts/URLs/errors
and absolute home paths are never emitted. Untrusted grouping labels are
normalised with `_safe_group_key()` so they cannot become forbidden keys.
Display strings pass through `_redact_text()`, which replaces the entire value
with `<redacted>` if it contains an account/workspace identifier or a forbidden
text needle. `sanitize_path()` maps home-relative paths to `~/…` and external
paths to `<external:name>`.

### Local state inventory and capability scan

`state_file_inventory()` reads the eight known local JSON documents without
repairing or writing them. It records existence, byte size, POSIX mode, schema
version, JSON validity and a bounded note; quarantine files matching
`.corrupt-<ts>`, `.invalid-<ts>`, `.future-<ts>`, `.migration-<ts>` or
`.migration-invalid-<ts>` are listed by name only. `scan_capability_sources()`
reads up to 500 local `.py` files and reports only relative filenames plus
pattern labels for JavaScript-injection (`runJavaScript(`, `QWebEngineScript(`)
and TLS-bypass call patterns. It never echoes source text.

### Checks, bounds and privacy invariants

`build_health_report()` emits `ok`/`warn`/`error`/`info` checks for
configuration presence/permissions, data-directory mode, state-document
validity/completeness, quarantine files, capability findings, hard-disabled
telemetry, recent diagnostics, recovery limits, memory/startup thresholds,
manual schedule override, page load state, notification-history scope and
report scope. `summary.overall_status` and `summary.check_counts` are derived
from those checks.

`validate_health_report()` enforces:

* exact format/schema/config-schema and ISO generation time;
* required sections/lists, check IDs/statuses/titles, non-empty bounded
  limitations/redactions and consistent overall status/counts;
* a 512 KiB report cap, 200-item list/dict caps, 2,000-character string cap and
  depth cap, plus JSON-serialisability;
* forbidden keys (`pin`, `token`, `cookie`, `account_id`, `host`, `url`, …),
  forbidden text (private-key headers, bearer prefixes, home/temp paths, URL
  schemes) and `acc-…`/`ws-…` identifier patterns;
* all seven privacy booleans set to `false`, including
  `network_request_performed` and `absolute_home_paths_included`;
* state-file entries with no absolute `path` field.

`validate_health_report_markdown()` checks the title, seven required sections,
no-network/no-telemetry invariants, the same forbidden text/identifier patterns
and the size cap. `export_health_report()` validates before atomically writing
`0600` JSON or Markdown through `core.config._write_atomic()`.

### Offline context

`health_report_context_from_root()` builds a read-only context from local JSON
files. It uses `AppSettings.from_dict()`, counts accounts and notification
history records without exposing their contents, and passes bounded histories
to the summarisers. It makes no network request and writes nothing. The live
`MainWindow._health_report_context()` overrides that context with observable
runtime state: current settings, workspace profiles, command registry metadata,
routing/schedule rules, recovery/diagnostics/performance histories, page-state
counts, download counts, startup timings and unassigned renderer count. Raw
identifiers remain in the source objects but never enter the report.

## CLI verifier — `scripts/verify-health-report.py`

The script imports only `whatsduo.__version__`, `whatsduo.core.config.data_dir`
and `whatsduo.core.health_report`. It supports:

```bash
python3 scripts/verify-health-report.py --root ~/.local/share/WhatsDuo \
  --generate-json report.json --generate-markdown report.md \
  --verify report.json report.md
```

`--generate-json` and `--generate-markdown` build one validated document and
write both formats; `--verify` accepts JSON or Markdown files (by suffix or
content sniffing), bounds their size and reports all validation issues. A bad
report exits non-zero. CI runs the CLI on a temporary data directory. This is
the no-Qt fallback: tests execute it with a `PyQt6` stub that records any
import, and assert no Qt import occurred.

## Qt and desktop integration

* `ui/health_report_panel.py`: `HealthReportPanel` with Generate, Export JSON,
  Export Markdown and Verify buttons; status pill, summary, checks table,
  state-file table and Markdown preview. It owns no report logic and delegates
  through callbacks. `refresh()` re-renders without rebuilding.
* `ui/phase6_dialogs.py`: ninth `Health Report` tab; Overview and Settings
  panels gain Health report buttons; health callbacks are wired to MainWindow.
* `ui/phase6_panels.py`: Overview quick-action button.
* `ui/main_window.py`: live context builder, `generate_health_report()`,
  JSON/Markdown export handlers, `verify_health_report()`, four command
  registry entries (`tools.health_report`, `tools.verify_health_report`,
  `actions.export_health_report_json`,
  `actions.export_health_report_markdown`), `Ctrl+Shift+J` shortcut, Command
  Center and Tools menu actions, event-filter shortcut handling and health
  callbacks in `open_command_center()`.
* `ui/dialogs.py`: Preferences → Health tab with scope/limitations and an
  **Open Health Report** button; Intelligence note updated.
* `desktop/dbus_service.py` / `app.py`: `OpenHealthReport()` slot and callback.
* `core/models.py`: additive `health_report` shortcut (`Ctrl+Shift+J`) without
  changing schema v2. `ui/dialogs.py` labels it in Shortcuts.
* No report generation happens at startup, from a timer, from a D-Bus
  activation alone or when the panel is merely shown.

## Version, release metadata and docs

Version metadata was refreshed to 1.14.0 in `whatsduo/__init__.py`,
`pyproject.toml`, DEB/RPM/Snap/Arch/AppImage recipes, AppStream metadata,
README, user guide and scripts. The signed example release was rotated to
`examples/ecosystem/release-1.14.0.json`; `whatsduo/ecosystem/keys.py` contains
the matching embedded manifest and trust anchor. The ephemeral private key was
discarded. Public key:
`MCowBQYDK2VwAyEAqk5lQwIeyaCjTbkWIr3nPORpezkvx/gYyJKbpTOiGHY=`.
`scripts/verify-ecosystem.py` and `examples/ecosystem/README.md` point to the
new file. `CHANGELOG.md`, `docs/ASSESSMENT.md` (roadmap/status),
`docs/ARCHITECTURE.md` (ADR-27), `docs/USER_GUIDE.md`, `docs/TESTING.md`
(manual checks 53–56) and `docs/RESTRICTIONS.md` were updated. Package
descriptions and AppStream release notes describe the phase.

## Tests

* `tests/test_phase7_core.py`: 9 pure tests for schema/required sections,
  no-network/no-write offline context, malicious-value redaction, validator
  failures, state inventory/quarantine, capability scan, path sanitisation,
  atomic `0600` exports and the Qt-free CLI (including invalid-report exit 1).
* `tests/test_phase7_qt.py`: 5 offscreen tests for panel generation/refresh/
  export callbacks, nine-tab Command Center, Preferences Health tab, MainWindow
  command/shortcut/menu wiring, live report privacy, JSON/Markdown export and
  verify callbacks.
* Updated: `tests/test_phase6_qt.py` (9 tabs), `tests/test_desktop.py`
  (`OpenHealthReport()`), `tests/test_config.py` / `tests/test_models.py`
  (new shortcut), `tests/test_packaging.py` (required doc, CLI, workflow,
  Qt-free source), `tests/test_releases.py` / `tests/test_phase5_qt.py` (future
  test release versions), and `.github/workflows/test.yml` (CLI step).

## Final validation

Final validation was run on `arena/d98c9f1c-whatsduo` after the 1.14.0
metadata refresh:

* `.venv/bin/python -m compileall -q whatsduo whatsduo.py windows scripts`
  and `bash -n scripts/*.sh packaging/AppImage/build-appimage.sh`: clean.
* `scripts/verify-ecosystem.py`: embedded `example-panel`/`example-theme`,
  `hello-panel.wdplugin`/`accent-theme.wdplugin` and
  `release 1.14.0: embedded and release-1.14.0.json verified;
  update_available=False`.
* `scripts/verify-health-report.py`: generated JSON and Markdown reports from
  a temporary data directory; both exports verified and the CLI made no Qt
  import under a no-Qt shim.
* Focused packaging/version/domain tests: `55 passed, 1 skipped in 1.18s`.
* Full offscreen Qt suite with local Qt stubs: `289 passed in 13.83s` with
  `PYTHONFAULTHANDLER=1`, repeated as `289 passed in 13.40s`. One earlier
  offscreen Qt-stub run aborted without a Python traceback; both clean reruns
  completed and this is treated as the known intermittent stub-environment
  failure, not an application regression.
* No-Qt suite (`PYTHONPATH=/tmp/noqt:/home/user/WhatsDuo`):
  `192 passed, 8 skipped in 4.55s`.
* `scripts/validate-packages.sh`: syntax/metadata/YAML checks and
  `Packaging validation passed:
  /home/user/WhatsDuo/pkg/validation/whatsduo_1.14.0_all.deb`;
  `rpmspec unavailable; skipping RPM spec parse` as designed.
* `git diff --check`: clean.

No live Ubuntu/GNOME/KDE, QtWebEngine/WhatsApp Web, real-network or packaged
install validation is available here; offscreen stubs/fakes are not live
validation.

## Limitations and deferred work

Reports are not a signed attestation, security audit, live WhatsApp Web
connection/login check or diagnostic of chat content. Diagnostics results may
be cached; renderer attribution is best effort; unassigned renderers are
reported separately. The verifier checks structure and privacy invariants, not
every possible source vulnerability. Missing state files are reported rather
than repaired. No live GNOME/KDE, QtWebEngine, WhatsApp Web or real-network
validation is available in this environment; offscreen stubs/fakes are not live
validation. Phase 5b (OS-confined executable plugins, network marketplace,
signed production binaries/releases and automatic updates) remains future work.
