# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- **Automation → Notification routing crashed as soon as a rule existed**:
  the rule form read `rule.route_center` while the field is
  `route_to_center`, so selecting any row raised `AttributeError` inside the
  Qt signal handler and aborted the app. The same misspelling in
  `collect_selected()` wrote a throwaway attribute instead of the real field,
  so the **Route to notification centre** checkbox was silently never saved.
  Both now use `route_to_center`, which is why rules — including the seeded
  starter rule — finally appear in the *Rules (highest priority first)* pane
  and survive a save.
- **`update.sh` could prompt for a username and password on a public
  repository**: the updater ran a bare `git fetch`, so any authentication
  challenge from the server (or a proxy or captive portal in front of it)
  stopped the update dead waiting for interactive input — and because the
  checkout is public, no credentials were ever required. `scripts/update.sh`
  now forces `GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS=/bin/false` and
  `GCM_INTERACTIVE=never` for its own run, so it can never block on a prompt;
  credentials already stored in a credential helper are still used normally,
  only interactive prompting is disabled. A custom `GIT_SSH_COMMAND` or
  `core.sshCommand` is respected, and otherwise `GIT_SSH_COMMAND` gets
  `-oBatchMode=yes` so an SSH key passphrase cannot hang it either. The fetch
  failure message now states that no username or password is ever needed,
  shows `git remote -v` for inspecting the origin, and gives the one-off
  `git fetch` command that stores credentials for a private mirror.
- **WhatsApp Web page after closing to tray**: the main window had no
  `showEvent`, so nothing resumed a page when the window came back — sessions
  were only resumed on account switch or via the panel's *Load* button, and a
  recovery timer dropped by an idle suspend was never re-armed. Hiding the
  window now pauses the visible page through the QtWebEngine lifecycle (freeze
  only: `is_loaded`, status, timers, browsing context, cookies and the profile
  are all untouched), and showing it again thaws the page, resumes one that was
  suspended, re-arms bounded recovery for one that had failed, and reloads only
  a genuinely blank frame. A healthy page is never reloaded on restore, and a
  page still visible in a detached window is never frozen.
- **Account panel could not be brought back with the mouse**: the panel's only
  control — the header `›` button — lives inside the panel it hides, so once
  collapsed there was no click target to restore it. A thin `‹` edge button
  (`AccountSidebarRestore`) now appears at the right edge of the conversation
  while the panel is hidden, and **View → Account panel** is a new checkable
  menu action. Both mirror the navbar's existing persistent-toggle convention.
- **Account panel tooltip named the wrong shortcut**: it advertised `Alt+S`,
  which is `toggle_sidebar` and collapses the *top navigation bar* — following
  it made the navigation disappear instead of restoring the panel. The panel is
  `Alt+Shift+S`; the hint is now read from the effective configuration
  (so it survives rebinding) and no longer mentions navigation.
- **Desktop notification delivery**: every D-Bus `Notify` attempt now returns a
  structured result instead of a bare ID/`0`. The backend distinguishes a real
  desktop popup from an in-app history record, validates the daemon's reply,
  marshals `urgency` as a D-Bus `uchar` hint (no `int32` mismatch), stops
  leaking the account ID as a hint, and records a fixed reason code for every
  failure. Session-bus, daemon-registration, interface-validity and
  `ActionInvoked`/`NotificationClosed` subscriptions are tracked with a service
  watcher so a daemon that starts late is picked up without a restart, and
  `shutdown()` releases the subscriptions.
- **No duplicate notifications**: fallbacks (`notify-send`, tray) run only when
  the D-Bus attempt is known to have created no popup — never after a call
  failure or an unusable reply — and an identical message notification is
  suppressed for a short window while still being recorded in history.
- **Notification actions**: `Open chat` still calls the official
  `QWebEngineNotification.click()` and focuses the owning account; the
  notification-close mapping is bounded and released on shutdown.
- **Command Center signal lifetime**: Performance and Recovery panels now use
  QObject-bound service slots instead of `self`-capturing lambdas, preventing
  `RuntimeError: wrapped C/C++ object of type QLabel has been deleted` and an
  abort after the dialog is closed. Main-window tray/theme signals are also
  context-bound; Network panel slots are covered by regression tests.
- **Dense dialog layout**: every Command Center tab, Preferences page and
  nested Automation subtab is now a bounded, resizable scroll area. Tab strips
  use scroll buttons without elision, dialogs have smaller usable minimums, and
  Save/Close buttons stay visible outside the scrolled content.
- **Workspace geometry**: the window Width/Height spin boxes no longer shadow
  `QWidget.width()` / `QWidget.height()`.
- **Phase 1–10 signal-lifetime gaps**: application-wide style hints, download
  requests, web-notification close events, diagnostic worker signals and the
  isolated-worker retry timer now use bound QObject slots or weak context
  callbacks. The shared `weak_slot()` helper checks `sip.isdeleted()` so a
  surviving Python wrapper cannot call a deleted C++ object; the reminder timer
  also uses a bound slot.
- **Qt API shadowing**: `DownloadCard`'s size label and `UpdateDialog`'s result
  view are now `size_label` and `result_view`, preserving `QWidget.size()` and
  `QDialog.result()`.
- **Documentation drift**: refreshed README ADR range and implementation-doc
  table, corrected ADR-28/29/30 references, added ADR-31 and updated the
  assessment/testing strategy for the gap audit.

### Added
- **One starter notification-routing rule on install and update**: a fresh
  setup used to open Automation → Notification routing completely empty, which
  made the feature look broken. `scripts/install.sh` and `scripts/update.sh`
  now run `scripts/seed-notification-rule.py`, and startup runs the same
  bootstrap if it has not run yet, so a `.deb` install is covered too. The
  helper always exits 0 and prints one status word (`seeded`, `exists` or
  `unavailable`), because a cosmetic starter rule must never fail an install
  or an update. It adds exactly one rule — *Default routing* — which matches
  every observable context and suppresses nothing, so routing behaviour is
  unchanged; it is an editable starting point. The bootstrap runs once: a rule
  you delete stays deleted and rules you already have are never touched.
- **Unread notification badge on each account button**: the account strip now
  shows `●n` when that account has *n* unread notifications in the
  notification centre, and the tooltip says how many. The count is per
  account — never a global total — and only the number is shown, never a
  title, body or sender. It refreshes from the same `historyChanged` signal
  that drives the tray tooltip, so it stays in step as items are read.
- **One-command installation, update and uninstall**: `scripts/install.sh`
  detects Debian/Ubuntu, Fedora/RHEL and Arch from `os-release`, checks `git`,
  `python3` and venv support and offers to install what is missing, reports
  (without running) the QtWebEngine runtime packages your release needs,
  clones over HTTPS or SSH into the chosen directory, builds `.venv`,
  installs `requirements.txt` and adds the per-user app-menu launcher. It
  refuses to run as root, never writes into a non-WhatsDuo directory, and —
  when a checkout is already present — finishes the setup in place or hands
  off to `scripts/update.sh` instead of cloning over it. `--dry-run` prints
  every step without changing anything.
- **`scripts/update.sh`**: fast-forwards an existing checkout on this machine.
  It refuses to run when the checkout has uncommitted or untracked changes
  (listing them), fetches from the configured `origin` without ever changing
  it, applies `git merge --ff-only` only, reports the old and new version and
  refreshes `.venv`. It never resets, cleans, force-pulls, stashes or switches
  branches, never touches account profiles, QR logins, cookies, configuration
  or downloads, and will not start a second instance when `--launch` sees one
  already running.
- **`scripts/uninstall.sh`**: removes the installation and the desktop
  launcher while keeping all user data, with `--dry-run`, `--keep-launcher`
  and an explicit `--yes` requirement when there is no interactive terminal.
  It refuses to run as root and refuses `/`, `$HOME`, relative paths and any
  directory that is not a WhatsDuo installation.
- **README Quick Start (Ubuntu/Linux)**: copy-and-paste blocks for HTTPS and
  SSH install, update, launch, launcher installation and data-preserving
  uninstall, plus a table of where each kind of data lives; and a scripts
  reference table in the Install section.
- **WhatsApp Business Cloud API — verification and inventory (Phase 2)**:
  **Tools → WhatsApp Business API** (also `Ctrl+K` and the D-Bus slot
  `OpenWhatsappBusiness()`) verifies a permanent access token against the
  fixed `https://graph.facebook.com` origin and reports the phone number's
  verified name, account status and quality rating. With an optional WhatsApp
  Business Account ID it additionally lists up to 100 phone numbers and up to
  200 approved template names (name, language, status, category) as best
  effort, without discarding a good verification.
- **No message endpoints, by construction**: `whatsduo/providers/
  whatsapp_business.py` issues `GET` requests only — there is no `POST`, no
  webhook and no `/{id}/messages` call, and the URL builder refuses that path
  even if reached. Message bodies, chat content, contacts, conversations and
  template bodies are never read. The origin is a module constant rather than
  a field, so a token cannot be redirected to another host, and a redirect
  that leaves `graph.facebook.com` is refused. Resource ids are validated
  against `[A-Za-z0-9_-]{1,64}` before they can reach a URL (no path/query
  injection); errors are reduced to HTTP status plus the API's numeric
  `code`/`type` with the free-text message discarded; responses are capped at
  1 MiB with a 10 s timeout and bounded lists.
- **Capability matrix**: two additive `ProviderCapabilities` fields
  (`phone_number_list`, `message_templates`) and a new `WHATSAPP_BUSINESS`
  `ProviderSpec` declaring `official_api` while excluding
  `message_content_access`, `compose_injection`, `web_wrapper` and every web
  surface — `web_providers()` still returns only `whatsapp_web`.
- **Token handling**: the permanent token is stored only in the freedesktop
  Secret Service, sent as a Bearer header, and never written to the config
  file, a backup, a log, a result pane or an error message. Two additive
  non-secret config fields (`business_phone_number_id`, `business_waba_id`)
  keep the schema at **v2**.
- **GitHub Releases update discovery (Phase 3)**: **Settings → Check for
  updates** now discovers releases from this project's own GitHub Releases
  page by default, so no manifest URL is ever required. Stable and optional
  beta channels (additive `AppSettings.update_channel`, schema still v2),
  correct semantic-version comparison with strict `>` upgrade checks, and
  rejection of drafts, downgrades and non-numeric tags such as `nightly-latest`.
  The result reports the installed and latest version, release date, notes,
  running architecture, published Linux packages with architectures, and each
  asset's published SHA-256 checksum. **Open release page** stays disabled
  until a result has been verified; **Check now** remains the only trigger and
  nothing runs at startup or in the background.
- **Discovery is not trust**: `whatsduo/core/github_releases.py` only *locates*
  a candidate release, downloads that release's small signed manifest (never a
  package, restricted to GitHub-owned hosts and size-capped), validates the
  published checksum, verifies the Ed25519 signature against the pinned
  `TRUSTED_RELEASE_KEYS`, and cross-checks the manifest version against the
  release tag. A release with no signed manifest, a bad checksum, an untrusted
  key or a malformed payload raises `ManifestVerificationError` and is never
  offered. GitHub API rate limits get a dedicated message with the reset time
  and no partial result.
- **Update metadata cache**: `<config root>/update-cache.json` (atomic `0600`
  write, bounded, foreign/corrupt/symlink entries refused) lets a repeat check
  avoid the network. Cached results are revalidated against the installed
  version and channel and are always labelled `metadata_freshness: cached` —
  never presented as a fresh verification.
- **Advanced custom manifest source**: the URL field is retained for a custom
  trusted manifest and is verified with the same pinned keys as the official
  source, so it cannot weaken the official trust model.
- **Contextual account sidebar (Phase 4)**: selecting an account opens a
  right-side panel with observable overview data (masked identifier, page
  state, profile health, loaded flag, bounded cache size, workspace), real
  controls (non-destructive load/unload, reload, focus, notification/startup/
  preview toggles, account settings) and shortcuts into the existing
  diagnostics, recovery, notification-centre, permission-audit, performance and
  workspace views. It never creates or inspects a Chromium profile, so switching
  accounts only re-renders labels.
- **Sidebar persistence and responsiveness**: collapse/expand via the header
  button, `Accounts → Toggle account panel` or `Alt+Shift+S`; remembered
  visibility and width (additive v2 settings), a 560 px conversation minimum,
  and auto-collapse below a 900 px window that restores without overwriting the
  user's own preference.
- New `whatsduo/core/account_sidebar.py` (Qt-free masking, health, formatting
  and snapshot types) and `whatsduo/ui/account_sidebar.py` (the panel widget).
- **Actionable notification diagnostics**: `NotificationService.diagnostics()`
  / `refresh_diagnostics()` return a privacy-safe report (bus/daemon/interface
  state, advertised capabilities, server info, session type, focus/quiet-hours/
  preview policy, last delivery channel and fixed recommendations) with no
  message content, account IDs or daemon error strings. **Preferences →
  Notifications** now shows a *Desktop delivery* row with **Refresh
  diagnostics** and **Send test notification**; `notify_test()` reports success
  only when a desktop popup was actually delivered.
- `whatsduo/core/notification_delivery.py` with
  `NotificationDeliveryResult`, `NotificationDiagnostics`, fixed reason codes
  and safe-fallback predicates.

### Changed
- **Command Center → Overview no longer has an "Open a dedicated panel"
  button row**: the thirteen quick-link buttons (Command palette, Workspaces,
  Notification centre, …, Preferences) were removed from the Overview tab.
  Everything they opened stays available from the menu bar, the Command
  Center tab strip and `Ctrl+K`, so no capability is lost — the tab now shows
  only the workspace status, the explanatory note and the recent/frequent
  command lists.

### Tests and docs
- Added 24 tests for the notification-routing bootstrap, the unread account
  badges and the Overview change: `tests/test_phase6_core.py` (4) proves the
  starter rule is seeded exactly once, leaves rules the user already has
  untouched, stays deleted once removed, and changes no routing outcome;
  `tests/test_install_script.py` (3) runs `scripts/seed-notification-rule.py`
  twice for `seeded` then `exists`, checks it reports `unavailable` instead of
  raising on a blocked root, and asserts both shell scripts call it;
  `tests/test_phase6_qt.py` (5) checks the seeded rule renders and round-trips
  *Route to notification centre* in the form, that a fresh Command Center
  opens on a non-empty Automation panel, that Overview has no buttons left
  but keeps both command lists, and that the `●n` badge is per account and
  clears on mark-all-read. `docs/USER_GUIDE.md` documents the bootstrap, the
  badge and the Overview change.
- Added 15 tests covering the two regressions above:
  `tests/test_phase4_sidebar_qt.py` (12) for the restore edge button, the
  responsive auto-hide path, the View-menu toggle, the corrected shortcut
  hint, and hide/show page freeze–resume including the blank-page reload, the
  healthy-page no-reload guarantee, the hidden-again guard and the
  active-page-only scope; `tests/test_session_adapter.py` (3) for
  `freeze_for_hidden_window`/`thaw_for_shown_window` proving the freeze is
  lifecycle-only, refuses a visible page and ignores a page that never
  loaded. Updated `docs/ACCOUNT_SIDEBAR.md` and `docs/USER_GUIDE.md`
  (restore affordances, the `Alt+S` vs `Alt+Shift+S` distinction, and page
  resume when returning from the tray).
- Added `tests/test_install_script.py` (26 tests) and
  `tests/test_update_script.py` (21 tests) covering shell syntax, executable
  bits, help/usage exit codes, root refusal, refusal to write into or delete
  a non-WhatsDuo directory, dry-runs that change nothing, existing-checkout
  detection and update hand-off, in-place setup of a fresh clone, dirty /
  untracked / diverged / detached refusals with `HEAD` unchanged, an
  unmodified `origin`, preserved branches, untouched XDG data and no second
  launched instance — plus the safety regression where a non-interactive
  stdin could previously confirm an uninstall.
- Documented the install/update/uninstall workflow in `README.md` (new
  Quick Start section) and `docs/USER_GUIDE.md` (quick start, installer
  behaviour, prerequisites, update semantics, data-preserving uninstall and
  install troubleshooting), with an explicit disambiguation between
  `scripts/update.sh` (this machine), `scripts/update-over-ssh.sh` (another
  machine over SSH) and cloning over SSH; refreshed `docs/TESTING.md`.
- Added `tests/test_whatsapp_business_provider.py` (15 Qt-free tests) and
  `tests/test_whatsapp_business_qt.py` (13 offscreen tests) covering input
  validation and injection rejection, the fixed origin, a source-level
  GET-only proof, capability honesty, the verification and listing flow,
  bounds, token non-disclosure, sanitised failures and Secret Service
  behaviour; and `docs/WHATSAPP_BUSINESS_API.md` with refreshed user guide,
  testing strategy, README and D-Bus method list.
- Added `tests/test_phase3_releases_core.py` (19 Qt-free tests) covering
  tag/version normalisation, downgrade/draft/pre-release selection, manifest
  asset preference, package classification, API and asset host allowlists,
  rate-limit detection, checksum validation, the full verification chain with
  five rejection paths and cache replay/invalidation; and
  `tests/test_phase3_releases_qt.py` (16 offscreen tests) for the official
  source default, result fields, cached labelling, channel persistence,
  custom-source parity and the guarantee that no package is ever requested.
- Added `docs/GITHUB_UPDATES.md` and refreshed the user guide, testing
  strategy and README for the official GitHub source.
- Added `tests/test_phase4_sidebar_core.py` (20 pure tests, no Qt required) and
  `tests/test_phase4_sidebar_qt.py` (29 offscreen tests) covering masking,
  privacy, action emission, profile-reuse on account switch, persistence and
  responsive behaviour.
- Added `docs/ACCOUNT_SIDEBAR.md` and offscreen interface screenshots under
  `docs/screenshots/`; refreshed the user guide (sidebar section, menu and
  shortcut tables) and testing strategy.
- Added `tests/test_phase1_notifications.py` for structured delivery results,
  typed D-Bus hints, replacement IDs, Open chat actions, duplicate suppression,
  fallback safety, focus/mute/privacy policy and privacy-safe diagnostics.
- Added `docs/NOTIFICATION_TROUBLESHOOTING.md` (delivery path, reason codes,
  Ubuntu GNOME checklist, Wayland/X11/KDE/dunst compatibility) and refreshed the
  user guide and testing strategy.
- Added `tests/test_ui_lifetime_qt.py` for service emissions after individual
  panel and whole-dialog deletion, scroll-safe layouts, wrapped-panel
  refresh/save flows and bounded scroll-wrapper sizes; updated Phase 7–10 Qt
  tests for wrapped tabs.
- Added `docs/UI_LIFETIME_AND_LAYOUT_FIX.md` and refreshed the user guide and
  testing strategy. No version bump or signed-release change is included.
- Added `whatsduo/desktop/signal_lifetime.py`,
  `tests/test_phase1_10_gap_audit_core.py`,
  `tests/test_phase1_10_gap_audit_qt.py`, `docs/PHASE1_10_GAP_AUDIT.md` and
  ADR-31 for the Phase 1–10 gap audit. Phase 5b remains deferred; this is not a
  new phase, version release or signed-release regeneration.

## [1.17.0] — 2026-12-11 — Phase 10: Local configuration & state conformance audit

### Added
- **Pure bounded domain layer**: `whatsduo/core/config_conformance.py` audits
  configuration shape, typed settings, shortcut keys, known local JSON state
  schemas, file modes, quarantine files and encrypted backup metadata. Reports
  use `whatsduo-config-conformance-v1`, bounded lists, fixed labels and strict
  privacy invariants; encrypted backups are never decrypted and no config
  contents, account identifiers, chat content, credentials, cookies or
  absolute home paths are exported.
- **Standalone no-Qt CLI**: `scripts/verify-config-conformance.py` generates,
  verifies and optionally applies a validated file-mode plan. Dry-run is the
  default; explicit `--apply` normalises known local file modes to `0600` on
  POSIX with `O_NOFOLLOW`/`fchmod`, never modifies file contents and never
  deletes quarantine or backup files.
- **Qt integration**: a twelfth Command Center **Config Conformance** tab,
  five command-registry entries, an additive `Ctrl+Shift+G` shortcut, an
  `OpenConfigConformance()` D-Bus slot, a Preferences → Config conformance
  tab, a Markdown preview and JSON/Markdown export/verify actions.
- **Additive config schema v2 settings**: `config_conformance_enabled=True`
  and `config_conformance_strict=True`; older v2 configurations receive both
  defaults without migration.
- **Docs, tests and release metadata**: ADR-30, a Phase 10 implementation
  report, refreshed roadmap/user guide/testing/restrictions/changelog/CI,
  pure/Qt tests, version `1.17.0` across metadata and a freshly signed
  `examples/ecosystem/release-1.17.0.json` example release.

### Privacy and validation
- No new runtime dependency, network request, telemetry or background job is
  added. No session content, chat content, DOM state, credentials, cookies or
  encrypted backup plaintext is read by the feature.
- Pure, offscreen Qt, no-Qt, packaging/version, CLI, capability-boundary and
  `git diff --check` validation was run. Live GNOME/KDE, QtWebEngine, WhatsApp
  Web, real-network and packaged-install behaviour remain manual desktop
  checks, not claims of this automated validation.

## [1.16.0] — 2026-12-11 — Phase 9: Local session isolation & profile integrity audit

### Added

- **Bounded local session integrity layer**: `core/session_integrity.py` builds
  a pure, versioned `whatsduo-session-integrity-v1` dry-run audit of expected
  account profile directories, the data root, optional isolated-worker roots,
  POSIX permission modes, symlinks, shared-path risks, orphan directories,
  known state-file modes and quarantine files. It never reads Chromium profile
  contents, cookies, caches, chat content, DOM state or credentials. An
  explicit `apply_session_integrity_plan()` normalises only expected directory
  permissions to `0700` on POSIX after user action; file contents, quarantine
  files and orphan directories are never modified or deleted.
- **JSON/Markdown audit reports and verifier**: user-initiated exports, schema,
  size, bounds, action/summary consistency, privacy-flag, forbidden-key,
  identifier-redaction and required-section validators, plus
  `scripts/verify-session-integrity.py`, a standalone no-Qt CLI with dry-run,
  explicit `--apply` and offline verification modes. Reports contain counts and
  fixed labels only; no account/workspace identifiers, chat content,
  credentials, cookies, session tokens or absolute home paths are included.
- **Qt integration**: an eleventh Command Center **Session Integrity** tab
  with preview/normalise/export/verify actions, bounded tables and a redacted
  Markdown preview; five command-registry entries; the additive
  `Ctrl+Shift+O` `session_integrity` shortcut; Command Center/Tools menu
  actions; an `OpenSessionIntegrity()` D-Bus slot; a Preferences → Sessions
  tab; and additive `session_integrity_enabled` /
  `session_integrity_strict_permissions` settings. Config schema remains v2 and
  no new runtime dependency is added.
- **Validation**: pure-domain and offscreen Qt tests, updated
  packaging/version/D-Bus/shortcut/Command-Center tests, a CI step for the new
  CLI, ADR-29 and a Phase 9 implementation report. The full no-Qt and offscreen
  Qt suites, packaging validation and `git diff --check` are run before commit.

### Changed

- Version metadata is refreshed to 1.16.0 across the app, recipes, AppStream
  metadata, README, user guide and scripts. The signed example release manifest
  is rotated to `examples/ecosystem/release-1.16.0.json` with a fresh ephemeral
  Ed25519 key; the private half is discarded.
- Roadmap, user guide, restrictions, testing manual checks, package
  descriptions and CI now describe local session integrity controls and their
  limitations. Phase 5b remains future work; no live GNOME/KDE/QtWebEngine/
  WhatsApp Web validation is claimed. No network request, telemetry or
  background integrity job is added.

---

## [1.15.0] — 2026-12-11 — Phase 8: Local data lifecycle & retention controls

### Added

- **Bounded local retention layer**: `core/data_lifecycle.py` builds a pure,
  versioned `whatsduo-data-lifecycle-v1` dry-run audit from known local JSON
  state documents. It reports a bounded retention policy, ten explicit targets,
  state-file/quarantine inventory, a static capability-boundary scan and
  `ok/warn/error/info` checks. An explicit `apply_retention_plan()` trims only
  known bounded histories after user action; atomic writes remain `0600`.
- **JSON/Markdown audit reports and verifier**: user-initiated exports, schema,
  size, bounds, summary-consistency and privacy-invariant validators, plus
  `scripts/verify-data-lifecycle.py`, a standalone no-Qt CLI with dry-run,
  explicit `--apply` and offline verification modes. Reports contain counts
  and fixed labels only; no account/workspace identifiers, chat content,
  credentials, cookies, session tokens or absolute home paths are included.
- **Qt integration**: a tenth Command Center **Data Lifecycle** tab with
  preview/apply/export/verify actions, bounded tables and a redacted Markdown
  preview; five command-registry entries; the additive `Ctrl+Shift+Y`
  `data_lifecycle` shortcut; Command Center/Tools menu actions; an
  `OpenDataLifecycle()` D-Bus slot; a Preferences → Data tab; and additive
  `data_lifecycle_enabled` / `data_lifecycle_dry_run` settings. Config schema
  remains v2 and no new runtime dependency is added.
- **Validation**: nine pure-domain tests, five offscreen Qt tests, updated
  packaging/version/D-Bus/shortcut/Command-Center tests, a CI step for the new
  CLI, ADR-28 and a Phase 8 implementation report. The full no-Qt and offscreen
  Qt suites, packaging validation and `git diff --check` are run before commit.

### Changed

- Version metadata is refreshed to 1.15.0 across the app, recipes, AppStream
  metadata, README, user guide and scripts. The signed example release manifest
  is rotated to `examples/ecosystem/release-1.15.0.json` with a fresh ephemeral
  Ed25519 key; the private half is discarded.
- Roadmap, user guide, restrictions, testing manual checks, package
  descriptions and CI now describe local data lifecycle controls and their
  limitations. Phase 5b remains future work; no live GNOME/KDE/QtWebEngine/
  WhatsApp Web validation is claimed. No network request, telemetry or
  background retention job is added.

---

## [1.14.0] — 2026-12-11 — Phase 7: Local health reports

### Added

- **Bounded local health reports**: `core/health_report.py` builds a pure,
  versioned `whatsduo-health-report-v1` document from observable local state:
  app/version/platform, settings flags, workspace/command/automation counts,
  page-state/diagnostics/recovery/performance aggregates, downloads, local
  state-file inventory, quarantine files, a static capability-boundary scan and
  `ok/warn/error/info` checks. Reports have explicit size/item/depth limits and
  a no-network, no-telemetry, no-chat-data privacy contract.
- **JSON and Markdown export**: user-initiated `0600` atomic exports from the
  Command Center Health Report panel, plus `scripts/verify-health-report.py`, a
  standalone no-Qt CLI that generates and verifies JSON (schema, bounds,
  required sections, privacy invariants) and Markdown (required sections and
  the same privacy invariants). Exports omit account names/IDs, workspace
  names/IDs, notification bodies, PINs, tokens, cookies, chat content, proxy
  credentials, URLs and absolute home paths.
- **Qt integration**: a ninth Command Center tab, Generate/Export/Verify
  buttons, Overview/Settings shortcuts, four command-registry entries, the
  `Ctrl+Shift+J` `health_report` shortcut, a Command Center menu action, a
  Tools → Verify a health report action, an `OpenHealthReport()` D-Bus slot,
  a Preferences → Health tab and an offline-friendly no-Qt CLI fallback.
- **Validation**: nine pure-domain tests, five offscreen Qt tests, updated
  packaging/version/D-Bus/shortcut tests, a CI step for the standalone CLI,
  ADR-27 and a Phase 7 implementation report. No new runtime dependency.

### Changed

- Version metadata is refreshed to 1.14.0 across the app, recipes, AppStream
  metadata, README, user guide and scripts. The signed example release manifest
  is rotated to `examples/ecosystem/release-1.14.0.json` with a fresh ephemeral
  Ed25519 key; the private half is discarded.
- Roadmap, user guide, restrictions, testing manual checks and package
  descriptions now describe local health reports and their limitations. Phase 5b
  remains future work; no live GNOME/KDE/QtWebEngine/WhatsApp Web validation is
  claimed.

## [1.13.0] — 2026-12-11 — Phase 6: Command Center, workspaces and local intelligence

### Added

- `scripts/update-over-ssh.sh`: a non-destructive helper that updates a clean
  remote source checkout over SSH by fetching a ref and fast-forwarding the
  current branch. Supports dry-run, dependency refresh, DEB rebuild and a
  custom Git URL; documented in the user guide and covered by automated tests.
- `scripts/install-user-desktop.sh`: installs a matching per-user XDG launcher
  and hicolor icons for source checkouts, so Ubuntu/GNOME shows the WhatsDuo
  name and icon instead of the raw app id. Supports dry-run, uninstall and
  custom source/interpreter/data paths; covered by automated tests.
- The notification centre now shows when Focus mode is suppressing desktop
  popups, offers a one-click **Turn off focus mode** action, and includes a
  diagnostic **Test desktop notification** button that bypasses focus mode.
- The download manager now uses a file-manager-style card grid with image
  thumbnails, bounded text-file snippet previews and type tiles/icons for
  other files, progress bars, search/filter, and open-file/open-folder actions.
- Failed WhatsApp Web page loads and abnormal QtWebEngine renderer termination
  are now retried with bounded backoff in both embedded sessions and opt-in
  isolated workers. Manual reload resets the backoff.
- New Preferences → General controls for Chromium's JavaScript memory limit
  and for keeping inactive account pages active; both are covered by tests.
- **Phase 6 foundation**: `core/state_store.py` adds versioned, atomic,
  `0600`/`0700` JSON documents with corruption quarantine and future-version
  protection. `core/phase6.py` adds a pure domain layer for commands,
  workspace profiles, routing rules, schedules, recovery, performance and
  network diagnostics; seven small `core/*` facades re-export the public API.
  Fourteen additive, bounded `AppSettings` fields and seven in-app shortcuts
  are added without changing config schema v2.
- **Command Center**: a central `CommandRegistry` with fuzzy search, usage
  history, availability predicates and execution by ID; a `Ctrl+K` palette
  that works even with a QtWebEngine view focused; an eight-tab Command Center
  for Overview, Workspaces, Network Intelligence, Session Recovery,
  Performance, Automation, Privacy and Settings; token-themed Qt widgets and
  panels; JSON export for diagnostics/performance/recovery/automation reports.
- **Workspace profiles**: create, rename, duplicate, delete, capture, switch
  and restore local profiles with visible-account subsets/ordering, per-profile
  theme, focus, notification policy, account mute, shortcuts, startup behaviour
  and window layout. Five example profiles are created without changing the
  active profile; new accounts are added to `include_all` profiles. The tray
  gains a workspace menu and Preferences gains an **Intelligence** tab.
- **Observable network diagnostics**: user-initiated DNS, TCP proxy, TLS
  certificate/host, HTTPS HEAD and page-state checks with bounded cache,
  per-account and proxy-only results, failure timelines, recovery context,
  persistent history and `QThreadPool` isolation. Certificate validation is
  always on; no `--ignore-certificate-errors`, unverified TLS context, DOM
  access or WhatsApp connection inference is used.
- **Bounded recovery management**: observable `recoveryEvent` signals from
  embedded sessions, loading/blank/renderer-crash/load-failure handling,
  configurable retry/window/interval limits, stable-ready reset, manual
  recovery, per-account history, loop prevention, privacy-aware system alerts
  and a Session Recovery panel.
- **Local performance insights**: `/proc`-based renderer discovery with safe
  `acc-…` token matching and explicit unassigned-renderer reporting,
  low-frequency idle-aware memory/CPU/cache/download/startup sampling, bounded
  history, recommendations, per-account measurable flags and a performance
  dashboard. No new runtime dependency is introduced.
- **Notification routing and automation**: priority rules over observable
  account/workspace/type/focus/quiet-hours/app-state/priority context,
  redacted suppressed-history summaries, D-Bus urgency hints, workspace
  notification policy/account mute, timezone-aware schedules with overnight
  and conflict handling, deterministic restore, manual override and bounded
  audit history.
- **D-Bus and lifecycle integration**: `OpenCommandPalette`,
  `OpenCommandCenter`, `OpenWorkspaces`, `SwitchWorkspace`,
  `OpenNetworkIntelligence`, `OpenSessionRecovery`, `OpenPerformance`,
  `OpenAutomation` and `ResumeWorkspaceSchedule` methods; app composition
  constructs Phase 6 services, applies workspace startup behaviour, persists
  window layout on quit and stops all timers/workers on shutdown.
- `tests/test_phase6_core.py`, `tests/test_phase6_qt.py` and four new
  `tests/test_session_adapter.py` cases cover state migration/quarantine,
  command search, workspace CRUD/session preservation, timezone scheduling,
  diagnostics/routing/recovery/performance, notification routing, Qt adapters,
  palette keyboard flow, MainWindow integration, D-Bus signatures and shutdown.

### Changed

- QtWebEngine now starts with `--disable-quic` and `--disable-gpu` by default,
  in both the main process and opt-in isolated workers, alongside the existing
  hardening flags. A user-supplied `QTWEBENGINE_CHROMIUM_FLAGS` still replaces
  all app defaults.
- The main window replaces the fixed-width left sidebar with a top navigation
  bar: grouped menus, a horizontally scrollable account strip, a plugin-panel
  strip and a compact collapse toggle. `Alt+S` and the `toggle_sidebar`
  config key are retained for compatibility and now collapse the navigation bar.
- Removed the bottom status bar and its account-status/shortcut text. Page
  state remains available in account-button tooltips; shortcuts remain
  documented in the user guide.
- Idle suspension, the loaded-account limit and **Free RAM** now freeze hidden
  pages with QtWebEngine's Page Lifecycle API instead of navigating them to
  `about:blank` and clearing HTTP caches. Explicit cache/session clearing and
  secure wipe remain destructive as before.
- The JavaScript heap limit defaults to Chromium's automatic management rather
  than a hard 256 MB cap. Chromium background timer throttling and renderer
  backgrounding are disabled by default. `--disable-quic` and `--disable-gpu`
  remain defaults in the main process and isolated workers.
- Version metadata, AppStream release notes, DEB/RPM/Snap/Arch/AppImage
  recipes, signed example release manifest, README and user guide updated to
  1.13.0. Bundled example plugin packages remain valid through their declared
  app-version range; the example release trust anchor was regenerated with a
  new ephemeral development key whose private half was discarded.
- `app.py` now times startup, creates `default_phase6_services()`, passes them
  to `MainWindow`, registers Phase 6 D-Bus callbacks and stops services on
  `aboutToQuit`. `MainWindow` routes account CRUD/switching, reminders, find,
  privacy, detach and keyboard shortcuts through the active workspace's
  visible accounts; Ctrl+K is an application-wide shortcut exception.
- Notification priority is now carried on `NotificationDraft` and mapped to
  freedesktop urgency levels and `notify-send -u`. Routing receives only
  observable context; `build_draft()` preview-redaction rules are unchanged.
- `desktop/session.py` gains recovery policy, bounded histories, explicit
  blank-page suppression on data clear/removal and `recovery_state()`;
  `desktop/sessions.py` exposes `page_states()` with no live process IDs.
  `desktop/phase6.py` adds idle-aware sampling, async diagnostics and
  scheduler/recovery adapters.

### Fixed

- Freedesktop desktop notifications now send `org.whatsduo.WhatsDuo` as the
  `desktop-entry` hint, matching the installed launcher. GNOME can therefore
  associate popups with WhatsDuo and retain them in its notification list.
- Reduced WhatsApp Web getting stuck on its initial loading screen after a
  transient network reset, renderer crash or account switch. Recovery reloads
  the official page without inventing chat state or injecting JavaScript.
- Workspace switching no longer treats the global account list as the view:
  commands, account buttons, Alt+1…9, next/previous, reload, find, privacy,
  detach and account CRUD now honour the active workspace without deleting
  Chromium profile directories or QR logins.
- Preferences → Intelligence changes apply recovery, performance, diagnostics,
  routing and scheduler settings without a restart; Phase 6 timers and
  diagnostics workers are stopped on quit. `changeEvent()` is safe during
  early `QMainWindow` construction.
- A one-line `PerformanceHistoryStore` limit bug and a `NetworkDiagnostics`
  proxy-only fallback were fixed; unassigned Chromium renderers are no longer
  misattributed to an account.

### Dependencies

- **None new.** Phase 6 uses the Python standard library plus existing PyQt6
  and `cryptography` dependencies; `/proc` is read directly on Linux.

### Known limitations

- No live GNOME/KDE, WhatsApp Web, real network, system-tray or QtWebEngine
  renderer validation is available in this sandbox. Offscreen Qt-stub tests
  and pure-Python fakes are used; manual desktop checks remain in
  `docs/TESTING.md`.
- `/proc` renderer attribution depends on Chromium cmdline tokens and is best
  effort; unassigned renderers are reported as such. Diagnostics infer page
  load state only, never WhatsApp login/connection/auth state.
- Schedules and routing are local and user-controlled; there is no cloud sync,
  telemetry, marketplace, executable plugin SDK or automatic application
  update. Production release signing keys still need maintainer control.

## [1.12.0] — 2026-12-11 — Phase 5a: signed ecosystem foundation

### Added

- **Signed declarative plugin/theme packages**: small ZIP packages with a
  canonical Ed25519-signed manifest, SHA-256-bound content, API/app version
  compatibility, an explicit permission allowlist and bounded plain-text/token
  content. No plugin code is executed: no `exec`, `eval`, `importlib`, plugin
  subprocess or web-view access exists.
- **Capability-gated local plugin manager**: atomic `plugins.json` registry,
  copied/verified package files, re-verification before use, explicit per-plugin
  permission grants, read-only sidebar panels, a notification-count-only hook,
  signed theme-token application, and a plugin manager dialog with bundled
  signed examples.
- **Signed release manifests**: bounded, user-initiated update checks verify an
  Ed25519-signed release payload before showing version/notes/link; no automatic
  network request, download, install, telemetry or credential is added.
- **D-Bus activation file** and a packaging validation harness/CI workflow for
  DEB metadata, signed example artifacts, shell/Python syntax, AppStream/desktop
  consistency and optional RPM/YAML checks.
- New `docs/PHASE5_IMPLEMENTATION.md`, ADR-21/22, user-guide sections and
  manual checklist items 39–44.

### Changed

- Config remains schema v2 with one additive non-secret setting:
  `update_manifest_url` (default empty). Fresh configs include the
  `plugins` shortcut (`Ctrl+Shift+E`).
- `ThemeManager` can apply bounded custom colour tokens from a verified theme
  package and restore the built-in theme. D-Bus gains `OpenPlugins()` and
  `CheckForUpdates()`.
- Version metadata, AppStream release notes, RPM changelog, DEB/Snap
  descriptions and README/user-guide documentation updated to 1.12.0.

### Dependencies

- **None new.** Signing uses the existing `cryptography>=42` dependency;
  packaging validation uses standard-library modules and optional CI tools.

### Known limitations

- This is a declarative plugin format, not an executable-plugin SDK. A future
  code-plugin SDK requires OS-level confinement (Flatpak/bubblewrap/AppArmor)
  and a separate ADR before it can be enabled.
- No network plugin/theme marketplace, automatic plugin updates, automatic
  application updates, release signing infrastructure or plugin repository is
  implemented. Release URLs are user-configured and manifests are checked only
  on explicit action.
- Bundled example trust anchors were generated with ephemeral development keys
  whose private halves were discarded; production distributors must replace
  them with keys they control.
- Flatpak/Snap/RPM/Arch/AppImage builds are still not fully install-tested on
  real distributions; the new harness validates metadata/syntax and DEB output.
  Live QtWebEngine, accessibility and performance validation remain manual.

## [1.11.0] — 2026-12-11 — Phase 4b: process isolation and official API

### Added

- **Opt-in per-account process isolation**: one QtWebEngine worker process per
  account, each with its own Chromium flags, non-authenticated proxy flag and
  `<data>/isolated/<account-id>` profile. A versioned capability handshake and
  bounded line-delimited JSON IPC negotiate provider capabilities, allowed
  hosts, effective proxy and status before a worker is considered ready.
- **Real per-account proxies**: `Account.proxy` is editable only while the
  isolated workspace is enabled. Proxy hosts are validated against flag
  injection/userinfo; passwords remain unsupported. The default embedded
  window continues to use only the process-wide global proxy, with no fake
  per-account control.
- **Isolated workspace UI**: sidebar action, `Ctrl+Shift+P`, D-Bus
  `OpenIsolatedWorkspace()`, Preferences → Network opt-in, worker status rows,
  launch/stop controls, graceful shutdown before clear/secure-wipe/quit, and
  wiping/purging of both default and isolated profile trees.
- **Official-API Matrix prototype**: a new API-only `ProviderSpec`, token
  verification via `/_matrix/client/v3/account/whoami` and bounded joined-room
  ID listing via `/_matrix/client/v3/joined_rooms`. Exact disclosure, bare
  HTTPS origin validation, 10s timeout, 1 MiB response cap, sanitised errors
  and Secret Service token storage. No message content, `/sync`, sending, E2EE
  or chat rendering is implemented.
- New `docs/PHASE4B_IMPLEMENTATION.md`, ADR-19/20, user-guide sections, manual
  checklist items 33–38, and automated tests for worker plans/IPC, Matrix
  requests and headless Phase 4b UI.

### Changed

- Config remains schema v2 with two additive bounded non-secret settings:
  `process_isolation_enabled` (default `False`) and `matrix_homeserver`
  (default empty). Fresh configs include the `process_workspace` shortcut.
- `ProviderCapabilities` now distinguishes web-wrapper, official-API and
  room-list providers. `Account.from_dict()` falls back to WhatsApp Web for an
  API-only provider id; `ProviderSpec.to_dict()` includes allowed hosts and
  the auth note for negotiation.
- `secure_delete_tree()` accepts a validated descendant of the data root so
  nested worker profiles can be wiped without permitting traversal. Version
  metadata, AppStream release notes, RPM changelog, DEB/Snap descriptions and
  README/user-guide documentation updated to 1.11.0.

### Dependencies

- **None new.** Phase 4b uses existing PyQt6 `QProcess` and Python
  standard-library modules. `cryptography>=42` remains the only Phase 3
  runtime dependency.

### Known limitations

- Worker views are separate windows, not embedded tabs, and require their own
  QR pairing. Only show/hide/reload/quit commands are forwarded; worker
  notifications, downloads, permission prompts and in-page find are not yet
  integrated with the main window.
- Live QtWebEngine worker/proxy routing could not be exercised in the headless
  sandbox; it requires the manual desktop checklist. A parent crash may leave
  a worker until its stdin pipe closes.
- The Matrix prototype is not a full client and does not inherit WhatsDuo's
  QtWebEngine proxy flags. Secret Service availability still depends on
  `secret-tool` and a running keyring. Signed plugins, validated non-DEB
  packages and signed updates remain Phase 5.

## [1.10.0] — 2026-12-11 — Phase 4a: Consent-gated AI text tools

### Added

- **Consent-gated AI text tools**: a capability-driven provider abstraction
  with an offline deterministic text-cleanup provider as the default and an
  optional OpenAI-compatible external provider for rewrite/translation. The
  dialog works only on text the user explicitly pastes; it never reads a
  `QWebEngineView`, injects a result into a chat, or persists prompts/results.
- **Per-request consent and exact disclosure**: every operation shows the exact
  request body (or exact locally processed text), the provider disclosure and
  endpoint/model. Consent is a SHA-256 fingerprint bound to the exact text,
  operation, target language, provider, endpoint, model and disclosure text;
  changing any of these invalidates it. There is no blanket "always allow".
- **Secret Service API keys**: external-provider keys are stored only through
  the existing freedesktop Secret Service adapter, passed on stdin to
  `secret-tool`, and sent separately in the `Authorization` header. No key is
  written to `config.json`, a backup, a log or the request-body preview, and
  there is no plaintext file fallback.
- **Honest AI capability matrix**: the local offline provider offers rewrite
  only; the external provider offers rewrite and translation. Unsupported
  operations are absent from the UI and rejected by the service layer. A
  configured SOCKS5 proxy disables the external provider because Python's
  `urllib` cannot honour it; a configured HTTP proxy is used for external
  requests, while loopback endpoints bypass it.
- New **AI text tools** sidebar action, `Ctrl+Shift+A` shortcut, D-Bus
  `OpenAITools()` method, Preferences → AI tab for non-secret provider/endpoint/
  model/default-language settings, and `docs/PHASE4_IMPLEMENTATION.md`.

### Changed

- Config remains schema v2 with additive, bounded, non-secret AI settings.
  Fresh configs now include **all** default shortcuts (including the new
  `ai_tools` entry) rather than an empty shortcut map until the first restart.
- Preferences → Security and the security centre now state that optional
  external AI requests are consent-gated; telemetry remains hard-disabled and
  no automatic third-party requests were added.
- Version metadata, AppStream release notes and RPM changelog updated to 1.10.0.

### Dependencies

- **None new.** The external provider uses Python's standard `urllib` and
  `json`; the existing `cryptography>=42` dependency is unchanged.

### Known limitations

- Phase 4a is only the first independently testable slice of Phase 4.
  Per-account process isolation (true per-account proxies) and a second
  messenger provider using an official API remain Phase 4b; the signed plugin
  ecosystem, validated non-DEB packages and signed updates remain Phase 5.
- The offline provider is deterministic whitespace cleanup, **not** generative
  AI. External translation/rewrite quality and provider-side retention are
  controlled by the chosen external endpoint, not by WhatsDuo.
- External AI requests are never automatic, but the exact pasted text and a
  fixed instruction do leave the machine after consent. Do not paste secrets.
- Python strings cannot be reliably zeroised in memory; prompts and results are
  cleared from dialog widgets on close but are not written to disk or history.
- Real external AI endpoints, GNOME/KDE Secret Service, notifications, tray,
  audio, X11/Wayland and QtWebEngine runtime behaviour still require the manual
  checklist in `docs/TESTING.md`.

## [1.9.0] — 2026-12-11 — Phase 3: Security

### Added

- **Encrypted configuration backups**: AES-256-GCM authenticated encryption
  with a PBKDF2-HMAC-SHA256 key derived from an explicit user passphrase.
  Backups are atomic `0600` files with a versioned, tamper-bound header. They
  contain WhatsDuo configuration only (accounts, settings, templates, local
  reminders, notification history, PIN verifier) — never WhatsApp chats,
  Chromium session cookies or downloaded files.
- **Best-effort secure cache/session wipe**: clears QtWebEngine caches and
  cookies, releases every session, then overwrites residual profile files with
  random data before deletion. Symlinks are never followed and paths are
  constrained to direct children of the data root.
- **Security & backup centre**: create/restore backup dialogs with passphrase
  confirmation, secure-wipe report, telemetry policy, Secret Service status,
  and a web-feature permission audit with revoke-selected / revoke-all / apply
  controls.
- New `Ctrl+Shift+B` shortcut, sidebar button and D-Bus `OpenSecurity()` method.
- Dedicated Phase 3 implementation report and expanded user/testing docs.

### Changed

- `cryptography>=42` is now a runtime dependency; all packaging recipes and CI
  declare it. No schema change: config remains v2, and restoring a backup
  mutates the existing `AppConfig` in place so all stores keep valid references.
- `AccountRegistry.purge_session_dir()` gained an opt-in `secure=True` mode.
- `SessionManager` gained `secure_clear_all_data()` with ordered teardown.
- Version metadata, AppStream release notes and RPM changelog updated to 1.9.0.

### Known limitations

- Secure wipe is **best effort only**: SSD wear levelling, journaling,
  copy-on-write filesystems and snapshots can retain old blocks. Full-disk
  encryption remains the recommended protection.
- Backup passphrases are never stored; losing one makes the backup
  unrecoverable. Python strings are immutable, so a passphrase cannot be
  reliably zeroised in memory.
- Restoring a backup does not restore WhatsApp QR sessions; scan again.
- Real GNOME/KDE Secret Service, notification, tray, audio, X11/Wayland and
  QtWebEngine runtime behaviour still require the manual checklist in
  `docs/TESTING.md`. Flatpak/Snap/RPM/Arch/AppImage recipes remain untested
  starting points; release signing and automatic updates are not implemented.

## [1.8.0] — 2026-12-11 — Phase 2: Productivity

### Added

- **Clipboard-only message templates**: searchable add/edit/delete manager with
  bounded, validated records. Templates are copied to the system clipboard for
  the user to paste; there is no compose-box injection or fake "insert" button.
- **Local account reminders**: one-off or repeating reminders attached to an
  account, with optional notes. A timer checks due reminders every 30 seconds
  and at startup, emits a native notification with an **Open account** action,
  and persists fired state. These are explicitly *not* WhatsApp conversation
  reminders.
- **In-page find bar**: `Alt+F` / sidebar button uses the official
  `QWebEngineView.findText()` API with forward/backward and case-sensitive
  flags. It is gated by the provider capability matrix and searches only the
  rendered page — not WhatsApp chat history.
- **Notification centre filters**: text search, account filter, unread-only
  toggle and copy-selected-text, all over the existing bounded local history.
- New D-Bus methods `OpenTemplates`, `OpenReminders` and `FindInPage` for
  desktop shortcut binding on X11 and Wayland.
- Dedicated Phase 2 implementation report and expanded user/testing docs.

### Changed

- Config schema is now **v2**: optional `templates` and `reminders` arrays are
  validated, bounded and persisted in the same atomic `0600` `config.json`.
  Existing v1 documents and legacy `accounts.json` migrate additively; no
  account IDs, QR sessions, settings, notification history or PIN data are lost.
- Removing an account also removes its local reminders.
- The sidebar is now a scroll area, so a long account list no longer pushes
  productivity and security controls off-screen.
- Version metadata, AppStream release notes, RPM changelog and DEB/Arch/Snap/
  AppImage recipes updated to 1.8.0. No new runtime dependencies.

### Fixed

- `MessageTemplate` and `Reminder` deserialisation rejects invalid IDs, empty
  titles, non-finite timestamps and invalid account IDs; list bounds are
  enforced on every save.
- The find bar's **Esc** shortcut works even when its line edit has focus.
- The restriction test now distinguishes a real `runJavaScript(...)` call from
  a documentation sentence saying that no such call exists.

### Known limitations

- Templates cannot be inserted into a chat and reminders cannot target a
  conversation: WhatsApp Web exposes no supported compose-box or chat-metadata
  API. See `docs/RESTRICTIONS.md`.
- Repeating reminders reschedule once from the time they fire; missed intervals
  while the app was closed are not replayed. One-off reminders due while closed
  fire at the next launch.
- Focus mode and per-account notification policies also suppress reminder
  notifications, though the event remains in local notification history.
- QtWebEngine profile data is still not encrypted; real WebEngine rendering and
  GNOME/KDE/X11/Wayland notification behaviour still need the manual checklist
  in `docs/TESTING.md`. Flatpak/Snap/RPM/Arch/AppImage recipes remain untested
  starting points; release signing and automatic updates are not implemented.

## [1.7.0] — 2026-12-11 — Phase 1: Foundation

### Added

- Modular package architecture: `core` (pure Python), `desktop` (Qt/Linux
  adapters), `ui` (Qt Widgets), `providers`, and a composition root.
- Versioned, atomic `config.json` (`0600`) with `0700` session directories,
  corrupt-file quarantine, and automatic migration of v1.6.2 `accounts.json`.
- Provider abstraction with an explicit capability matrix; WhatsApp Web
  provider declares all technical restrictions as data.
- Per-account settings: load on startup, notification mute, custom sound,
  preview hiding, accent colour, permission policy.
- Native D-Bus notifications with a working "Open chat" action
  (`QWebEngineNotification.click()`), per-account grouping, sounds, history,
  notification centre, focus mode and scheduled quiet hours.
- Application PIN lock (PBKDF2-HMAC-SHA256 verifier, no plaintext PIN),
  inactivity lock, privacy mode, preview redaction, Secret Service adapter,
  cache/cookie clearing, and explicit web-feature permission consent.
- System tray with account switching, configurable close/minimise/start-hidden
  behaviour, XDG autostart, system/light/dark themes, desktop entry and
  AppStream metadata.
- D-Bus application service (`org.whatsduo.WhatsDuo`) for single-instance
  behaviour and system-wide shortcut binding on Wayland.
- Download manager with custom directory, safe filenames and progress;
  detached windows and a mini always-on-top chat window.
- `pyproject.toml`, pinned dependency declarations, Linux CI, DEB build
  script, Flatpak/Snap/RPM/Arch/AppImage starting points, user guide,
  architecture ADRs, restrictions and testing docs.

### Changed

- `whatsduo.py` is now a compatibility launcher; use `python -m whatsduo` or
  the `whatsduo` console script.
- Sessions are created lazily; `--process-per-site` and
  `--renderer-process-limit=2` Chromium flags were removed to preserve
  per-profile isolation.
- A fresh install now creates **one** account instead of two empty ones.
- Ctrl/Cmd shortcuts are no longer stolen from the WhatsApp Web page.

### Fixed

- All web feature permissions are no longer auto-granted.
- External-link host check no longer accepts `evilwhatsapp.com`.
- Corrupt/truncated configuration no longer crashes startup.
- Session directories are no longer deleted while the Chromium profile is
  alive.
- Duplicate notifications (native + in-page + tray) removed; clicking a
  native notification now opens the chat.
- Close-to-tray is configurable; an explicit Quit action exists when no tray
  is available.
- Dead `__WHATSDUO_NOTIFY__` console hook and unused imports removed.
- Linux autostart is now real and opt-in (README previously claimed it).

### Known limitations

- QtWebEngine profile data (session cookies) is **not encrypted** on disk;
  use filesystem encryption for full at-rest protection.
- Per-account proxies require one process per account (Phase 4); only a
  process-wide proxy is available now.
- Features requiring WhatsApp message content are not implemented
  (`docs/RESTRICTIONS.md`).
- The Windows build still uses the legacy duplicated script and silently
  enables autostart on first run; converging it is a follow-up.
- Flatpak/Snap/RPM/Arch/AppImage recipes are untested starting points;
  release signing and automatic updates are not implemented.

## [1.6.2] — previous release

Native top-of-screen notifications, external browser links, SamraLabs credit.
Monolithic PyQt6 script for Linux plus a duplicated Windows variant.
