# Phase 6 implementation report

**Version:** 1.13.0. **Config schema:** still v2 (fourteen additive, bounded,
validated settings and seven new shortcut keys). **Dependencies:** none new.
**Date:** 2026-12-11.

Phase 6 turns WhatsDuo from a collection of dialogs and menu actions into a
searchable, workspace-aware application with observable local diagnostics,
bounded recovery, low-frequency performance insight and local automation. It
does not add a database, cloud service, telemetry, DOM/JavaScript injection,
unofficial WhatsApp API, TLS bypass or executable plugin SDK.

The detailed architecture decisions are ADR-23 … ADR-26 in
[`ARCHITECTURE.md`](ARCHITECTURE.md); the exact capability boundaries are in
[`RESTRICTIONS.md`](RESTRICTIONS.md).

---

## 1. Foundation: versioned local state and additive settings

### New

* `whatsduo/core/state_store.py` — `AtomicStateStore` and `StateStoreError`.
  Versioned JSON, `mkstemp` → `fsync` → `os.replace` through the existing
  `core.config._write_atomic()`, `0600` files in a `0700` app-data directory,
  bounded migration hook, corruption/invalid/migration quarantine to a sibling
  `*.corrupt-*` file, and fail-closed handling of a newer schema version.
* `whatsduo/core/phase6.py` — the pure-Python domain layer: commands,
  `WorkspaceStore`/`WorkspaceProfile`/`WorkspaceView`, `NotificationRuleStore`,
  `NotificationRouter`, `ScheduleStore`, `evaluate_schedules()`,
  `schedule_is_active()`, `SessionRecoveryManager`, `PerformanceCollector`,
  `PerformanceHistoryStore`, `NetworkDiagnostics`, `DiagnosticsHistoryStore`,
  `Phase6Services` and `default_phase6_services()`. `WorkspaceManager` is an
  alias of `WorkspaceStore`.
* `whatsduo/core/performance.py` — Linux `/proc` renderer discovery with safe
  `acc-[A-Za-z0-9]{1,32}` tokens and explicit unassigned-renderer reporting.
* Seven small public facades re-export the domain API:
  `core/commands.py`, `core/workspaces.py`, `core/notification_routing.py`,
  `core/scheduler.py`, `core/session_recovery.py`,
  `core/performance_monitor.py`, `core/network_diagnostics.py`.

### State documents

All live beside the existing `config.json` in `$XDG_DATA_HOME/WhatsDuo/`:

| File | Purpose |
| --- | --- |
| `workspaces.json` | Workspace profiles, active ID, switch history, example profiles |
| `command-usage.json` | Recent/frequent command IDs only |
| `notification-routing.json` | Priority rules, enabled flag, bounded audit history |
| `workspace-schedules.json` | Timezone-aware rules, manual override, bounded history |
| `session-recovery.json` | Bounded observable recovery events |
| `network-diagnostics.json` | Bounded user-initiated diagnostic results |
| `performance-history.json` | Bounded local samples and recommendations |

`config.json` remains the source of truth for accounts, settings and PIN
verifiers. Corrupt or future-version Phase 6 files are quarantined, never
silently overwritten or deleted. No SQL database is introduced.

### Settings

`AppSettings` gains exactly fourteen additive fields, all validated and
clamped in `from_dict()` and persisted by `to_dict()`:

| Area | Fields |
| --- | --- |
| Recovery | `recovery_enabled`, `recovery_max_retries`, `recovery_interval_seconds`, `recovery_prolonged_loading_seconds`, `recovery_window_seconds` |
| Performance | `performance_enabled`, `performance_sample_interval_seconds`, `performance_history_limit`, `performance_skip_when_idle` |
| Diagnostics | `network_diagnostics_timeout_seconds`, `network_diagnostics_cache_seconds` |
| Scheduler | `workspace_scheduler_enabled`, `workspace_scheduler_interval_seconds` |
| Routing | `notification_routing_enabled` |

`default_shortcuts()` gains seven keys: `command_palette` (`Ctrl+K`),
`workspaces` (`Ctrl+Shift+W`), `command_center` (`Ctrl+Shift+K`),
`network_diagnostics` (`Ctrl+Shift+D`), `session_recovery` (`Ctrl+Shift+H`),
`performance` (`Ctrl+Shift+I`) and `automation` (`Ctrl+Shift+U`). Existing v2
configs receive all defaults without migration of the schema version.

---

## 2. Command Center and command palette

`CommandRegistry` stores id, name, description, category, keywords,
shortcut, callback and an optional availability predicate. Fuzzy search,
usage counts, recent commands and context-aware suggestions are pure domain
logic. `CommandPalette` (`ui/phase6_dialogs.py`) renders registry metadata
only and executes by ID; it contains no hard-coded `PreferencesDialog`,
`AccountDialog`, `open_preferences()` or `switch_account()` calls.

`MainWindow._register_commands()` registers real actions for accounts,
settings, tools, actions, workspaces and the Command Center. Dynamic
`account.switch.*` and `workspace.switch.*` commands are rebuilt when accounts
or profiles change. `Ctrl+K` is an application-wide `QShortcut` with
`ApplicationShortcut` context and is the one deliberate exception to the
existing rule that lets QtWebEngine keep other Ctrl/Cmd shortcuts while a page
has focus. Up/Down/Enter/Escape are handled by the palette's search box event
filter.

`CommandCenterDialog` has eight tabs, verified by an offscreen test:

```
['Overview', 'Workspaces', 'Network Intelligence', 'Session Recovery',
 'Performance', 'Automation', 'Privacy', 'Settings']
```

`ui/phase6_widgets.py` provides token-themed `Card`, `Heading`, `MutedLabel`,
`StatusPill`, table/fade helpers. `ui/phase6_panels.py` provides dedicated
panels for Overview, Workspaces, Network, Recovery, Performance, Routing,
Scheduler, Automation and Privacy, including JSON export, bounded history
tables and explicit "observable state only" disclosures.
`desktop/theme.py` adds Phase 6 CSS tokens for all new widgets.

---

## 3. Non-destructive workspace profiles

A workspace is an **application-level view and policy** over existing accounts,
not a new Chromium profile and not OS process isolation. `WorkspaceProfile`
supports:

* visible `account_ids`, `account_order` and `include_all`;
* `theme`, `focus_mode`, `notification_policy`, `account_mute` and
  per-profile `shortcuts`;
* `startup_behavior` (`inherit`, `show`, `hide`, `minimize`);
* `window_layout` (`always_on_top`, `navbar_expanded`, width, height,
  maximised, preferred account).

`WorkspaceStore` supports create, rename, duplicate, update, delete (keeping
the last profile), switch, capture, history, `ensure_new_accounts()` and
`create_examples()`. Five example profiles — Personal, Business, Development,
Customer Support and Client Management — are created on first run without
changing the active profile. `visible_accounts()` returns every account for
`include_all` profiles, the explicit ordered subset otherwise, and an empty
list for an empty explicit list.

`MainWindow` routes the account list, buttons, Alt+1…9, next/previous, active
account, add/rename/remove, reminders, find, privacy, detach and command
registry through `_workspace_accounts()`. Switching a workspace never calls
`sessions.release(..., purge=True)` and never deletes an `Account` object,
Chromium profile directory, cookie or QR pairing. `switch_to_account()` can
activate the workspace that owns an account, or add the account to the active
profile, so palette/notification actions remain real.

Integration points:

* `desktop/tray.py` — `workspaceRequested` signal, **Workspaces** submenu,
  `set_workspaces()` and active-workspace tooltip.
* `ui/dialogs.py` — Preferences → **Intelligence** tab with bounded
  recovery/performance/diagnostics/scheduler/routing controls;
  `phase6_changed` is reported on save.
* `ui/main_window.py` — workspace label, **Workspaces**, **Switch workspace**
  and **Command Center** menus; workspace-aware `_effective_shortcuts()`;
  `_apply_active_workspace()`; startup behaviour; layout capture on shutdown.
* `whatsduo/app.py` — constructs `default_phase6_services(store, config)`,
  passes it plus `startup_ms` to `MainWindow`, applies workspace startup
  behaviour after showing the window, and connects `aboutToQuit` to
  `shutdown_phase6()`.

---

## 4. Observable network diagnostics

`NetworkDiagnostics` performs DNS resolution, optional proxy TCP connect,
TLS certificate/host validation, an HTTPS HEAD request and QtWebEngine
page-state correlation. It uses `ssl.create_default_context()` and standard
library networking only. Results include:

* account ID, DNS/TLS/HTTPS/proxy booleans, HTTPS status, TLS error, latency;
* page status, last successful load, failed-navigation timeline, renderer
  crashes, recovery attempts and a proxy-only result when no accounts exist;
* bounded per-host cache, cached-result flag and a bounded diagnostics history.

`desktop/phase6.py` adds `NetworkDiagnosticsService`, which runs checks in
`QThreadPool`, emits `resultsReady`, exports JSON with an explicit observable
scope and clears pending workers on `shutdown()`. The UI's **Network
Intelligence** tab exposes **Run diagnostics**, history, export and privacy
disclosure. Certificate verification is always on: no unverified context,
`CERT_NONE` or `--ignore-certificate-errors` appears in Phase 6 sources. A
successful check is never labelled as WhatsApp login/connection state.

---

## 5. Bounded session recovery

`desktop/session.py` gains `RecoveryPolicy`, `recoveryEvent(account_id, kind,
detail, automatic)`, a loading timer, bounded per-account histories,
`recovery_state()` and explicit blank-page suppression on data clear, secure
wipe or account removal. Event kinds include `recovery_scheduled`,
`recovery_attempt`, `ready`, `load_failed`, `prolonged_loading`, `blank_page`,
`renderer_crash`, `limit_reached` and `manual_recovery`.

`SessionRecoveryManager` applies the configured retry/window/interval limits,
resets after a stable ready state, prevents retry loops, records bounded
history and returns a snapshot for diagnostics. `SessionRecoveryService`
bridges recovery signals to the manager, emits `failure`/`eventRecorded`,
performs manual recovery and disconnects on shutdown. `desktop/sessions.py`
exposes `recoveryEvent` and `page_states()`; `page_states()` deliberately
reports `pid=0` and only status/timestamps/histories/attempts/cache path.

Recovery reloads the official WhatsApp Web page. It does not inject JavaScript,
read DOM/chat/auth state, weaken TLS or claim a "connected" state.

---

## 6. Local performance insights

`PerformanceCollector` samples app RSS, process CPU, `/proc` renderer RSS,
unassigned renderer count, cache size, downloads, recovery counts, startup
time and account load time. `performance.py` filters `--type=renderer`
cmdlines, accepts only safe account tokens and does not attribute a renderer
when no token is present. `PerformanceHistoryStore` is bounded and
configurable; `performance_recommendations()` returns advisory text only.

`PerformanceService` uses a low-frequency `QTimer`, skips sampling while idle
when configured, supports on-demand forced samples, records bounded history
and stops on shutdown. `MainWindow._phase6_state_provider()` exposes only
observable session/page state. The dashboard does not inspect browser memory
contents, chat data or network payloads. **Free RAM** remains a non-destructive
QtWebEngine lifecycle freeze; explicit cache/session clearing and secure wipe
remain destructive as before.

---

## 7. Notification routing and timezone-aware schedules

`NotificationDraft` gains bounded `priority` (0/1/2), mapped to freedesktop
D-Bus urgency and `notify-send -u`. `NotificationService` accepts a router and
context factory, applies workspace policy/account mute and app state
(`active`, `hidden`, `locked`), adds `notify_system()` and redacted
suppressed-history summaries. It never weakens `build_draft()` preview
redaction; routing receives observable context only.

`NotificationRuleStore` / `NotificationRouter` evaluate priority rules over
account, workspace, notification type, focus, quiet hours, app state and
priority level. Decisions control desktop popup, sound, centre routing,
suppression and priority. `ScheduleStore` supports IANA timezones, weekdays,
overnight windows, `restore_previous`, bounded history and manual override.
`evaluate_schedules()` resolves conflicts by priority then rule ID.
`WorkspaceScheduler` runs on a low-frequency Qt timer, records activations,
emits restore requests and can be resumed from the Command Center or D-Bus.

All rules and schedules are local. No cloud sync, telemetry, device identifier,
credential or automatic external request is added.

---

## 8. UI, D-Bus and lifecycle integration

`whatsduo/desktop/dbus_service.py` adds:

```
OpenCommandPalette()  OpenCommandCenter()  OpenWorkspaces()
SwitchWorkspace(QString)  OpenNetworkIntelligence()  OpenSessionRecovery()
OpenPerformance()  OpenAutomation()  ResumeWorkspaceSchedule()
```

`app.py` wires every callback to a real `MainWindow` method. It also times
startup with `time.monotonic()`, persists workspace layout on quit and stops
Phase 6 timers/workers from both `quit_app()` and `aboutToQuit` (guarded
against double shutdown). `changeEvent()` is safe during early `QMainWindow`
construction: it uses `getattr` for Phase 6 state and reports only local
window state to the notification router.

`ui/main_window.py` adds `_setup_phase6()`, command registration, workspace
view/application, routing context, diagnostics/performance state providers,
scheduler/recovery signals, `open_*` actions, `run_network_diagnostics()`,
`restart_failed_sessions()`, `create_workspace()`,
`create_example_workspaces()`, `resume_workspace_schedule()`,
`phase6_startup_behavior()`, `apply_workspace_startup()` and
`shutdown_phase6()`. Preferences changes call `_apply_phase6_settings()`
without a restart.

---

## 9. Tests and validation

### New tests

* `tests/test_phase6_core.py` — 14 pure-Python tests: state-store corruption/
  future-version quarantine, command fuzzy search/usage/availability and
  "no command definitions in palette source", workspace CRUD/migration/
  session preservation, additive settings bounds, timezone/overnight/conflict
  scheduling, faked DNS/TLS/HTTPS/proxy diagnostics and explicit no-TLS-bypass
  source assertions, recovery policy/loop prevention, `/proc` renderer
  discovery, performance recommendations/history, notification routing/privacy
  and capability-boundary source checks.
* `tests/test_phase6_qt.py` — 8 offscreen Qt integration tests: palette
  keyboard flow, eight-tab Command Center, MainWindow registry/workspace/
  shutdown integration, notification routing, async diagnostics export,
  idle-aware performance sampling, recovery signal disconnection and
  scheduler activation/restore/manual override.
* Four additional `tests/test_session_adapter.py` cases cover bounded
  recovery events, prolonged loading/blank detection, explicit data-clear
  suppression and session-manager event forwarding.
* `tests/test_desktop.py` now checks all Phase 6 D-Bus signatures;
  `tests/test_ui_smoke.py` expects the Workspaces/Switch workspace/Command
  Center menus; `tests/test_packaging.py` requires the Phase 6 report;
  `tests/test_releases.py` uses the current app version dynamically.

### Commands and results

```bash
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip pytest PyQt6 PyQt6-WebEngine cryptography PyYAML
# Offscreen Qt-stub suite
LD_LIBRARY_PATH=/tmp/qtstub QT_QPA_PLATFORM=offscreen \
  FONTCONFIG_FILE=/etc/fonts/fonts.conf FONTCONFIG_PATH=/etc/fonts \
  .venv/bin/python -m pytest tests -o addopts='' -q --disable-warnings
# → 274 passed in 11.60s

# Pure-domain/no-Qt suite
PYTHONPATH=/tmp/noqt:/home/user/WhatsDuo \
  .venv/bin/python -m pytest tests -o addopts='' -q --disable-warnings
# → 182 passed, 7 skipped in 3.64s

.venv/bin/python -m compileall -q whatsduo whatsduo.py windows
bash -n scripts/*.sh packaging/AppImage/build-appimage.sh
PATH=/home/user/WhatsDuo/.venv/bin:$PATH .venv/bin/python scripts/verify-ecosystem.py
PATH=/home/user/WhatsDuo/.venv/bin:$PATH ./scripts/validate-packages.sh
git diff --check
```

Final validation output: `compileall`, `bash -n`, ecosystem example
verification (`update_available=False` for 1.13.0), metadata/YAML checks and
`Packaging validation passed: pkg/validation/whatsduo_1.13.0_all.deb`,
`274 passed in 11.60s`, `182 passed, 7 skipped in 3.64s` and a clean
`git diff --check`. `rpmspec` was unavailable, so the optional RPM parse was
skipped as designed.

The offscreen Qt run uses generated no-op ELF stubs for missing desktop
libraries; it is **not** a live GNOME/KDE/QtWebEngine/WhatsApp Web validation.
`scripts/validate-packages.sh` checks Python/shell syntax, signed examples,
version single-sourcing, AppStream/desktop consistency, optional YAML/RPM
parsing and a locally built DEB. No real distribution install test is
claimed.

### Version and signed examples

Version metadata was updated to 1.13.0 in `whatsduo/__init__.py`,
`pyproject.toml`, DEB/RPM/Snap/Arch/AppImage recipes, AppStream release
notes, `README.md`, `CHANGELOG.md`, `docs/USER_GUIDE.md`,
`scripts/update-over-ssh.sh` and `scripts/verify-ecosystem.py`. Package
descriptions now mention Phase 6. The example signed release manifest was
regenerated as `examples/ecosystem/release-1.13.0.json` with a fresh
ephemeral Ed25519 development key; `TRUSTED_RELEASE_KEYS`,
`RELEASE_PUBLIC_KEY` and `EXAMPLE_SIGNED_RELEASE` were updated together, and
the private half was discarded. The existing example plugin/theme packages
remain valid because their declared app-version range is `1.12.0 … 1.99.0`.

---

## 10. Known limitations and deferred work

* No live GNOME/KDE, WhatsApp Web, real-network, system-tray or Chromium
  renderer validation is available in this sandbox. Manual checks 45–52 in
  [`TESTING.md`](TESTING.md) remain required on a real desktop.
* `/proc` renderer attribution depends on Chromium cmdline tokens; unassigned
  renderers are reported separately rather than guessed.
* Diagnostics report observable page load and OS/network state, never WhatsApp
  login/connection/auth state. TLS success is not a logged-in claim.
* Workspace profiles are application-level views, not OS process isolation.
  ADR-19/Phase 4b remains the only real per-account process boundary.
* Phase 5b is still deferred: OS-confined executable plugins, a network
  marketplace, production release signing/key rotation, signed binary
  verification, rollback and automatic updates.
* There is no cloud sync, telemetry, device identifier, automatic external
  request or new runtime dependency. Production distributors must still replace
  the bundled example trust anchors with keys they control.
