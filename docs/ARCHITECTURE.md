# Architecture decisions (Phases 1–10)

## ADR-1 — Split the monolith into three layers

**Context:** v1.6.2 was a single 409-line script plus a 430-line Windows fork;
all domain logic was inside Qt widgets and therefore untestable without a
display.

**Decision:** `whatsduo/core` (pure Python), `whatsduo/desktop` (Qt adapters),
`whatsduo/ui` (Qt Widgets), `whatsduo/app.py` (composition root). The UI never
imports QtWebEngine; it receives a `SessionManager` through constructor
injection.

**Consequences:** domain logic is unit-testable headlessly; the UI can be smoke
tested with a fake session provider; platform code can be swapped per OS.

## ADR-2 — Versioned atomic JSON instead of a database

**Context:** configuration is a few dozen small records. v1.6.2 wrote a bare
JSON list with `open(..., "w")` and no schema version; a truncated or corrupt
file crashed startup.

**Decision:** single `config.json` (schema v1 in Phase 1; additive v2 in Phase
2 — see ADR-12), atomic `mkstemp` → `fsync` → `os.replace`, `0600` file and
`0700` directories, quarantine-on-corruption, and migration from the legacy
`accounts.json`. Notification history is a bounded list in the same document,
trimmed in place so `NotificationHistory` and `AppConfig` share one list object.

**Consequences:** no SQLite dependency, no write amplification, crash-safe.
If history ever exceeds a few thousand entries it should move to SQLite — not
needed now.

## ADR-3 — Preserve the on-disk session layout

**Decision:** account Chromium profiles stay at
`$XDG_DATA_HOME/WhatsDuo/<account-id>/` (v1.6.2 layout) rather than moving to
a `sessions/` subdirectory.

**Consequence:** existing QR logins survive the upgrade. Directories are
re-chmodded to `0700`. New ids are `acc-<uuid4 hex>`; legacy ids are validated
against a strict regex before use, preventing path traversal.

## ADR-4 — Capability-driven UI and provider abstraction

**Decision:** `core/capabilities.py` defines `ProviderSpec` +
`ProviderCapabilities`. `providers/whatsapp_web.py` declares exactly what a
web wrapper can legitimately do. Controls are only offered when the provider
declares the capability; see `docs/RESTRICTIONS.md`.

**Consequence:** adding Telegram/Signal/Discord later cannot accidentally
present WhatsApp-only or unsupported controls. Providers with official APIs
may declare `message_content_access`, `quick_reply`, etc.; WhatsApp Web may
not.

## ADR-5 — No DOM injection, no unofficial APIs, no scraping

**Decision:** the application reads only `QWebEngineNotification` metadata and
page load signals. It never injects JavaScript into WhatsApp Web (the dead
`__WHATSDUO_NOTIFY__` console hook was removed).

**Consequence:** quick reply, global chat search, chat folders/pins, unread
filters and message-content AI are **not** implemented. This is a product and
security boundary, not an oversight.

## ADR-6 — D-Bus notifications with a single honest action

**Decision:** `org.freedesktop.Notifications` via QtDBus; the only action is
**Open chat**, wired to `QWebEngineNotification.click()` (an official
QtWebEngine API) plus focusing the owning account. Fallback chain:
`notify-send` via `QProcess.startDetached` → tray bubble.

**Consequence:** clicking a native notification now actually opens the chat
(v1.6.2 bug B10). No fake "Reply" button is shown.

## ADR-7 — Explicit permission consent

**Decision:** `QtPermissionGate` asks before granting microphone, camera,
clipboard, geolocation, screen capture, etc.; decisions can be remembered per
account and edited in Preferences.

**Consequence:** fixes the critical v1.6.2 issue where every feature request
was auto-granted.

## ADR-8 — Process-wide proxy only

**Decision:** QtWebEngine 6.x has no per-profile proxy API (verified against
the installed QtWebEngine stubs). Chromium `--proxy-server` flags are applied
once, before Qt is imported, to the whole process. A global proxy setting is
offered and clearly documented as requiring a restart. The `Account.proxy`
field exists as reserved data for Phase 4 but is **not exposed in the UI**.

**Consequence:** no fake per-account proxy control. True isolation requires
one OS process per account, which is a Phase 4 architecture item.

## ADR-9 — Honest connection status

**Decision:** status is derived from `loadStarted` / `loadFinished` /
`urlChanged`: `suspended`, `loading`, `ready`, `failed`, `external`. The UI
labels it "page state".

**Consequence:** we never claim "connected to WhatsApp" or "QR pending" —
WhatsApp Web does not expose that state.

## ADR-10 — Security baseline and its limits

**Decision:** PIN verifier = PBKDF2-HMAC-SHA256 (600k iterations, random
16-byte salt), constant-time comparison; the plaintext PIN is never stored.
`SecretStore` uses `secret-tool` (Secret Service) with **no plaintext file
fallback**. Privacy mode hides the chat widget; preview redaction removes
message bodies from notifications and history. Telemetry is hard-disabled in
the model.

**Known limitation:** QtWebEngine persistent profiles are **not encrypted**.
The app cannot transparently encrypt them; mitigations are `0700`
permissions, the UI lock, and an explicit "clear caches and session data"
action. Full at-rest protection requires filesystem encryption (fscrypt,
LUKS, gocryptfs) — documented, not claimed.

## ADR-11 — Performance model

* Sessions/profiles are created lazily on first activation or when
  `load_on_startup` is set.
* `--process-per-site` was removed (it weakened per-profile isolation);
  `--renderer-process-limit=2` was removed (it thrashed with >2 accounts).
* Configurable idle suspension, max loaded sessions and per-profile HTTP cache
  budget. Hidden pages are frozen with QtWebEngine's Page Lifecycle API when
  available; suspension no longer navigates to `about:blank` or clears HTTP
  caches. **Free RAM** uses the same non-destructive freeze. Explicit cache /
  session clearing and secure wipe remain destructive.
* Failed page loads and abnormal renderer termination are retried with bounded
  backoff; a manual reload resets the backoff. QUIC and GPU acceleration stay
  disabled by default, while the JavaScript heap cap defaults to Chromium's
  automatic management and background throttling is disabled by default.
* No polling for connection state; signals only.
* D-Bus `replaces_id` groups notifications instead of spawning a process per
  message.

## ADR-12 — Additive config schema v2 for local productivity records

**Context:** Phase 2 needs to persist message templates and local reminders.
These are a few hundred small local records; adding SQLite or a second file
would duplicate the existing atomic, permission-safe store. Existing users must
not lose account IDs, QR profile directories, settings, notification history or
PIN verifiers.

**Decision:** `SCHEMA_VERSION = 2`. `AppConfig` gains optional `templates` and
`reminders` arrays, validated by pure-Python `MessageTemplate.from_dict()` and
`Reminder.from_dict()`. Bounded `TemplateStore` / `ReminderStore` objects share
their backing lists with `AppConfig`; `ConfigStore.save()` trims all lists in
place. Loading a v1 document or a legacy `accounts.json` list is additive:
missing arrays become empty lists and all existing fields are preserved. No
profile directory is renamed.

**Consequences:** old data survives without a one-time rewrite; future schema
changes still need explicit migrations. Local template/reminder text is covered
by the existing `0600` config permissions but is not separately encrypted —
filesystem encryption remains the recommendation for full at-rest protection.

## ADR-13 — Clipboard-only templates and app-level reminders

**Context:** the product asks for templates and reminders, but WhatsApp Web
exposes neither a compose-box API nor chat metadata. A fake "insert into chat"
button or a "remind me about this conversation" control would violate the
capability boundary.

**Decision:** `core/templates.py` and `ui/templates_dialog.py` implement CRUD,
search and `QApplication.clipboard().setText()` only. `core/reminders.py`,
`desktop/reminders.py`, `ui/reminders_dialog.py` and
`desktop/notifications.py` implement local reminders attached to an *account*,
not a conversation. A `QTimer` checks due records every 30 seconds and once at
startup, emits a native notification with an **Open account** action, and
persists fired state. Repeating reminders reschedule from firing time; one-off
reminders become done. `AccountRegistry.remove()` deletes reminders for the
removed account.

**Consequences:** no DOM injection, no `runJavaScript`, no message-content
access and no unofficial API. Focus mode / mute still suppress the native
notification; the event remains in local notification history. Missed repeat
intervals are not replayed after a long shutdown.

## ADR-14 — Capability-gated in-page find and local history filtering

**Context:** global chat search and unread-chat filters are impossible without
reading WhatsApp state. QtWebEngine does expose `QWebEngineView.findText()`,
and the app already owns a bounded notification-history list.

**Decision:** `SessionManager.find_text()` checks the provider's `page_search`
capability before calling `findText()` with `FindBackward` /
`FindCaseSensitively` flags; `MainWindow` provides a small `FindBar` with a real
`Esc` shortcut. `NotificationCenterDialog` filters only its own local records by
text, account and read state, and can copy selected text. Both features remain
in the `desktop`/`ui` layers; the core stays pure Python.

**Consequences:** search is per rendered page, not across chats or accounts;
"unread" refers to notification history, not WhatsApp unread counts. New
providers must declare `page_search=True` before the find control is offered.

## ADR-15 — Authenticated configuration backups, not chat backups

**Context:** Phase 3 requires encrypted backup/restore with an explicit
passphrase, but WhatsApp Web exposes no chat-export API and QtWebEngine profile
directories are not app-managed secrets. A "backup" that silently included
Chromium cookies would be misleading and would duplicate unencrypted session
data outside the `0700` profile tree.

**Decision:** `core/backup.py` writes a versioned binary file containing only
`AppConfig.to_dict()` plus metadata. AES-256-GCM provides confidentiality and
integrity; the key is PBKDF2-HMAC-SHA256 (600k iterations, random 16-byte salt)
derived from a user-supplied passphrase of at least 12 characters. The magic,
format version, header length and JSON header are used as AEAD associated data,
so tampering with KDF parameters or metadata fails authentication. Files are
written atomically with `0600` permissions. The passphrase is never stored and
`AppSettings.from_dict()` continues to hard-disable telemetry on restore.
`AppConfig.replace_from()` mutates the live config's settings object and record
lists in place, preserving references held by stores and the UI.

**Consequences:** one new runtime dependency (`cryptography>=42`) is justified
by the need for a vetted AEAD primitive; all packaging recipes declare it.
Backups do not restore QR logins, and losing the passphrase makes the backup
unrecoverable. Python strings are immutable, so passphrases cannot be reliably
zeroised in memory. No schema change was needed: config remains v2.

## ADR-16 — Best-effort secure wipe after ordered teardown

**Context:** Phase 1 already had a standard "clear caches and session data"
action using QtWebEngine APIs. Phase 3 asks for a *secure* wipe, but the app
cannot guarantee physical erasure on modern storage, and deleting live Chromium
profile files would corrupt or crash the session.

**Decision:** `core/secure_wipe.py` provides `secure_delete_tree()` for direct
children of the data root only. It refuses symlinks and path traversal, skips
special files, overwrites regular files up to a configurable size cap with
random bytes, fsyncs, then unlinks. `SessionManager.secure_clear_all_data()`
first clears HTTP caches/cookies through Qt APIs, calls `release_all()`,
processes deferred deletions, and only then wipes each profile directory.
`MainWindow` resets its stack and detached windows and recreates sessions
lazily. `AccountRegistry.purge_session_dir(secure=True)` uses the same helper.

**Consequences:** the UI reports exactly how many files were overwritten or
skipped and never claims guaranteed erasure. SSD wear levelling, journaling,
copy-on-write filesystems and snapshots can retain old blocks; filesystem
encryption remains the documented mitigation. The action signs the user out of
every account.

## ADR-17 — Permission audit and explicit telemetry policy

**Context:** remembered web-feature permissions are security-relevant but were
only editable one account at a time in the account dialog. Telemetry was
hard-disabled in the model but not surfaced as a clear policy in a dedicated
security view.

**Decision:** `ui/security_dialog.py` adds a Privacy & permissions tab listing
only remembered non-default `allow`/`deny` decisions across accounts, with
revoke-selected, revoke-all and apply controls backed by `ConfigStore.save()`.
The same view states that telemetry is disabled by default, not configurable,
and that no third-party requests are made beyond WhatsApp Web and user-opened
links. It also reports Secret Service availability and the PBKDF2 PIN policy.
`OpenSecurity()` is exposed over D-Bus and bound to `Ctrl+Shift+B`.

**Consequences:** no fake toggle is added for telemetry; the audit covers
QtWebEngine feature permissions only, not WhatsApp chat permissions. Phase 4a
implements a separate per-request AI consent flow; plugin permissions remain a
Phase 5 concern.

## ADR-18 — Consent-gated AI text tools and separate capability matrix

**Context:** Phase 4 requires optional AI rewrite/translation without ever
reading WhatsApp message content. The messenger capability matrix correctly
declares `message_content_access = False`, so AI must not be modelled as a
WhatsApp Web capability. External AI also introduces a third-party disclosure,
credential storage and proxy-routing risk that did not exist before.

**Decision:** `core/ai.py` defines a pure-Python `AIProviderSpec`,
`AIProviderCapabilities`, `AIRequest`, `AIConsent` and `AIAssistant` facade.
Consent is a SHA-256 fingerprint over the exact pasted text, operation, target
language, provider id, endpoint, model, policy version and disclosure text; it
is valid for one request only. `providers/ai.py` supplies an offline
deterministic cleanup provider (rewrite only, default) and an optional
OpenAI-compatible provider (rewrite + translate) implemented with standard
`urllib`/`json`. The UI shows the exact request body and disclosure before
enabling Run, and clears prompts/results on close. API keys go only through the
existing Secret Service adapter; no key, prompt or result is persisted in the
versioned JSON config. External requests use a configured HTTP proxy; SOCKS5
disables the external provider instead of silently bypassing it.

**Consequences:** no DOM injection, `runJavaScript`, `QWebEngineScript`,
unofficial API, chat-content access, compose injection or AI history is added.
The messenger matrix remains honest (`message_content_access = False`). The
offline provider is explicitly not generative AI; external provider retention
and output quality are outside WhatsDuo's control. Per-account process
isolation and a second official-API provider prototype are implemented as
ADR-19/20; Phase 5a signed declarative packages are implemented as ADR-21/22,
while executable plugins remain Phase 5b. Config stays schema v2 with additive
non-secret AI settings, and no new runtime dependency is introduced.

## ADR-19 — One QtWebEngine worker process per account for real proxies

**Context:** QtWebEngine has no per-`QWebEngineProfile` proxy API. A
`--proxy-server=` flag applies to the entire process, so a single-process
window can only offer a process-wide proxy. Exposing a per-account proxy in
that window would be a fake control. Wayland also makes embedding a foreign
child-process `QWindow` into the main `QStackedWidget` non-portable.

**Decision:** `core/process_isolation.py` builds a `WorkerPlan` with one
`QTWEBENGINE_CHROMIUM_FLAGS` value and one `<data>/isolated/<account-id>`
profile per account. `desktop/isolated_workspace.py` launches each plan through
`QProcess`; `worker.py` imports QtWebEngine only after those flags are in its
environment and opens an independent window. Parent/worker IPC is bounded
line-delimited JSON with a versioned capability handshake. Workers are opt-in,
use no credentials in command lines; clear-data is forwarded to running
workers, while secure-wipe and quitting stop them. The default
`SessionManager` remains unchanged and continues to
honour only the global proxy. `Account.proxy` is editable only when isolation
is enabled.

**Consequences:** a per-account proxy is real for worker processes, but worker
views are separate windows rather than embedded tabs and require their own QR
pairing. Only show/hide/reload/clear_data/quit are forwarded; worker notifications,
downloads, permission dialogs and in-page find are not yet integrated with the
main window. IPC carries no cookies, tokens or message content. Authenticated
proxies remain unsupported because their passwords would be visible in process
arguments/environment. See `docs/PHASE4B_IMPLEMENTATION.md`.

## ADR-20 — Second provider prototype via an official API

**Context:** the provider matrix previously contained only a WhatsApp Web
wrapper. A second provider must not be simulated with another web view or an
unofficial API, and it must not imply access to WhatsApp chat content.

**Decision:** `core/capabilities.py` registers `MATRIX` as an API-only
`ProviderSpec` with `web_wrapper = False` and no message-content capability.
`providers/matrix.py` uses exactly two official Matrix Client-Server endpoints
(`/account/whoami`, `/joined_rooms`) over HTTPS with a bearer token, a 10s
timeout, a 1 MiB response cap and sanitised errors. `ui/matrix_dialog.py`
discloses the exact endpoints and scope, stores the token only in Secret
Service, and shows a bounded result (user id, device id, room count, up to 20
room IDs and the capability matrix). The homeserver is the only non-secret
setting in `config.json`.

**Consequences:** this is a verified API prototype, not a Matrix client: no
`/sync`, events, message bodies, E2EE, sending, media or room rendering.
`Account.from_dict()` refuses to turn an API-only provider into a regular
`ChatSession`. No new runtime dependency or telemetry is introduced; the
homeserver's retention policy remains outside the application.

## ADR-21 — Signed declarative packages instead of executable plugins

**Context:** the Phase 5 sketch called for plugin registration, lifecycle
hooks, scoped permissions, version compatibility and signed packages. Loading
third-party Python into WhatsDuo's process would give that code access to
`QWebEngineProfile` objects, session cookies, account metadata and the entire
Qt event loop. A pure-Python permission wrapper is not a security boundary
against arbitrary imported code.

**Decision:** Phase 5a implements `.wdplugin` packages as bounded, signed
**declarative data**, not code. `core/signed_packages.py` accepts only a
canonical Ed25519-signed manifest, one content-addressed `panel.json` or
`theme.json` file, `signature.sig` and optional `README.md`. It verifies
the exact canonical manifest bytes, SHA-256, trusted key id, API/app version
range and three explicit permissions:
`ui.panel`, `notifications.count`, `theme.tokens`. `core/ecosystem.py`
re-verifies each package on every read, copies exactly the bytes it verified,
stores grants in an atomic `0600` registry, renders at most three plain-text
panels, accepts only integer
notification counts and overlays bounded hex colour tokens. Enabling requires
a separate checkbox for every declared permission. Neither the loader nor the
manager uses `exec`, `eval`, `importlib` or plugin subprocesses; packages never
receive a web view, profile, cookie, chat content, session path, credential or
network handle. Bounded lifecycle dispatch (`enable`, `disable`, `panel`,
`notification`) is internal to the manager, not plugin-supplied code.

**Consequences:** safe local extensibility, theme customisation and explicit
consent are real features; an executable-plugin SDK is not. A future SDK
requires OS-level confinement (Flatpak/bubblewrap/AppArmor or equivalent),
a new ADR, a threat model, key rotation and publisher identity before any
third-party code is enabled. Bundled example trust anchors are development
keys whose private halves were discarded; production distributors must replace
them. See `docs/PHASE5_IMPLEMENTATION.md`.

## ADR-22 — Signature-verified, user-initiated release checks

**Context:** a marketplace or automatic updater could download code/binaries
or send telemetry without user intent. The project has no production release
key, signed binary infrastructure or rollback mechanism, and hard-disables
telemetry. An inert "Check for updates" control would be a fake feature.

**Decision:** `core/releases.py` verifies a canonical Ed25519-signed release
manifest **before** exposing any version, note or URL. `fetch_signed_release()`
makes one bounded GET only when called by the update dialog's **Check now**
button; HTTPS URLs are required except for loopback HTTP in tests. Release
links are bare HTTPS, redirects must keep the scheme and HTTPS origin, and
HTTP/JSON errors are sanitised. Unsupported manifest fields and non-canonical
signed package manifests are rejected. `ui/update_dialog.py` shows a bounded
verification report and opens only the verified release page. D-Bus
`CheckForUpdates()` opens the dialog; it does not start a network request.
`AppSettings.update_manifest_url` defaults to empty and is non-secret. Nothing
is downloaded, installed, scheduled or reported automatically.

**Amendment (Phase 3):** `core/github_releases.py` adds discovery from this
project's GitHub Releases page as the *default* source, so an empty
`update_manifest_url` means "official repository" rather than "no source".
Discovery is deliberately not trust: it only locates a candidate, after which
the candidate's signed manifest is downloaded (never a package), its published
SHA-256 is checked and the same signature verification runs. A release with no
verifiable manifest is rejected with `ManifestVerificationError` rather than
offered or silently ignored. Metadata is cached in `update-cache.json` with
owner-only permissions and is always labelled as a replay of an earlier
verification. The custom-URL path is unchanged and uses the same pinned keys,
so the advanced option cannot weaken the official source. See
`docs/GITHUB_UPDATES.md`.

**Consequences:** update checks are an honest, verifiable notification path,
not an automatic-update system. Signed production releases, key rotation,
release hosting, binary-signature verification, rollback and automatic updates
remain Phase 5b. The checker uses Python's system proxy environment and does
not inherit QtWebEngine's Chromium proxy flags. See
`docs/PHASE5_IMPLEMENTATION.md`.

## ADR-23 — Versioned local state beside schema-v2 config

**Context:** Phase 6 adds workspace profiles, command usage, routing rules,
schedules and bounded diagnostic/recovery/performance histories. Putting these
inside `config.json` would make every low-frequency sample rewrite the account
and settings document; a SQL database would add a dependency and write
amplification for tiny datasets.

**Decision:** `core/state_store.py` provides `AtomicStateStore`: versioned
JSON, `mkstemp` → `fsync` → `os.replace`, `0600` files inside a `0700`
directory, bounded migration hooks, corruption quarantine and fail-closed
future-version handling. Each Phase 6 domain owns one bounded document.
`config.json` remains the single source of truth for accounts, settings and
PIN verifiers; fourteen additive, validated `AppSettings` fields keep schema
v2. The UI lists state paths and exports JSON, but never exposes credentials
or live Chromium session data.

**Consequences:** Phase 6 state can be tested without Qt, corrupt files do not
delete user data, and a newer on-disk schema is not silently overwritten. No
new dependency or cloud sync is introduced. See
`docs/PHASE6_IMPLEMENTATION.md`.

## ADR-24 — One command registry and non-destructive workspace views

**Context:** features had accumulated ad hoc menu items, shortcuts and dialog
openers. A "workspace" that deletes/re-creates account profiles would also
destroy QR logins, and a palette that hard-codes actions would become stale as
features evolve.

**Decision:** `CommandRegistry` stores id, name, description, category,
keywords, shortcut, callback and availability predicate. Fuzzy search, usage
history and context-aware suggestions live in the pure domain layer. The
`Ctrl+K` palette and Command Center render registry metadata only; modules
register commands by ID. `WorkspaceStore` stores profiles with visible
account IDs/order, `include_all`, theme/focus/notification/shortcut/startup
and window-layout overrides. Switching changes only the view and policy; it
never deletes an `Account` object, Chromium profile directory or QR pairing.
New accounts are added to `include_all` profiles; a workspace with an empty
explicit list shows none. The tray and D-Bus expose switching.

**Consequences:** every palette action is a real, available action; new modules
can register commands without editing the palette. Workspace isolation is an
application-level view, not OS process isolation (ADR-19 remains the only
real per-account process boundary). Existing session data survives every
profile switch.

## ADR-25 — Observable diagnostics, bounded recovery and local sampling

**Context:** transient `net_error -101`, stuck loading screens and renderer
crashes are observable through QtWebEngine signals, but WhatsApp's actual
connection/auth state is not exposed. A fake "connected" badge or TLS bypass
would mislead users and weaken security. `/proc` renderer attribution can also
be ambiguous.

**Decision:** `NetworkDiagnostics` performs user-initiated DNS, optional TCP
proxy, TLS certificate/host, HTTPS HEAD and page-state checks with system
certificate verification, bounded timeout/cache and a `QThreadPool` adapter.
It reports a failure timeline and recovery context, never chat/DOM state.
`SessionRecoveryManager` applies bounded retries/window/interval, stable-ready
reset, manual recovery and explicit blank suppression on data clear/removal.
`PerformanceCollector` reads `/proc` cmdline/statm, matches safe `acc-…`
tokens and reports unassigned renderers separately; sampling is low-frequency,
idle-aware and bounded. All histories are local and exportable.

**Consequences:** diagnostics are honest but limited: DNS/TLS success does not
prove WhatsApp Web login, and renderer mapping is best effort. No
`runJavaScript`, `QWebEngineScript`, unverified TLS context,
`--ignore-certificate-errors`, chat content or telemetry is used. Recovery
reloads the official page; it does not invent connection state.

## ADR-26 — Local-only routing and timezone-aware automation

**Context:** notification rules and schedules need focus, quiet hours, app
state, account and workspace context, but must never receive message content,
cookies, tokens or device identifiers. Overnight and conflicting schedules
need deterministic behaviour and an explicit manual override.

**Decision:** `NotificationRouter` evaluates priority rules over an
observable `RoutingContext` and returns desktop/sound/centre/suppression/
priority decisions; `NotificationService` keeps `build_draft()` redaction and
adds redacted suppressed-history summaries. `ScheduleStore` stores
IANA-timezone day/time rules, supports overnight windows, sorts by priority
then id, records bounded audit history and restores the previous workspace.
`WorkspaceScheduler` runs on a low-frequency Qt timer; D-Bus can resume a
manual override. App/window state is reported as `active`, `hidden` or
`locked` only.

**Consequences:** automation is local, explainable and reversible. It never
syncs to a cloud service, sends telemetry, reads chat content or performs a
network request on its own. A manual override suppresses automatic schedule
activation until explicitly resumed.

## ADR-27 — Bounded, verifiable local health reports

**Context:** users need a point-in-time explanation of local configuration,
state-file health, diagnostics/recovery/performance aggregates and capability
boundaries. A report that silently included account names, notification bodies,
PIN verifiers, cookies, tokens, chat content, proxy credentials or absolute home
paths would create a new exfiltration risk. A report that inferred WhatsApp
login/auth state or ran a network check would also overstate what QtWebEngine
exposes.

**Decision:** `whatsduo.core.health_report` builds a versioned
`whatsduo-health-report-v1` document from observable local state only. It
aggregates counts and bounded numeric summaries, never raw identifiers or
message content; sanitises display paths and grouping labels; scans the local
Python source tree for JavaScript-injection and TLS-bypass call patterns; and
validates schema, size, depth, required sections, check consistency and privacy
invariants before export. JSON and Markdown exports are user-initiated, atomic
and `0600`. `scripts/verify-health-report.py` provides a standalone, Qt-free
generator/verifier; the Command Center Health Report panel, command registry,
shortcut, D-Bus slot and Preferences Health tab all delegate to the pure layer.
No report is sent anywhere and generation performs no network request.

**Consequences:** reports are honest but limited: they are not a signed
attestation, security audit, WhatsApp connection check or live desktop test.
The verifier checks structure and privacy invariants, not every possible source
vulnerability. Diagnostics results may be cached, renderer attribution is best
effort, and missing state files are reported as warnings rather than repaired.
Phase 5b remains future work.

## ADR-28 — User-initiated, bounded local data lifecycle controls

**Context:** Phase 6/7 introduced several bounded local JSON histories and
point-in-time health reports. Users need a local, explainable way to preview
and trim those histories without a background job, cloud sync or destructive
"clear all data" behaviour. A retention tool that touched accounts, QR logins,
Chromium profiles, cookies, caches, downloads, chat content, credentials or
quarantine files would create a new reliability and privacy risk. Automatic
pruning would also surprise users who expect local histories to persist until
they act.

**Decision:** `whatsduo.core.data_lifecycle` builds a versioned
`whatsduo-data-lifecycle-v1` dry-run audit from known local state documents
only. A bounded `RetentionPolicy` and ten explicit `RETENTION_TARGETS` describe
exactly which list/dictionary history fields can be trimmed; missing, invalid
or future-schema files are reported and preserved. `build_data_lifecycle_report()`
never writes state. `apply_retention_plan()` is explicit, rewrites only those
known documents atomically with `0600` permissions, and returns a validated
apply-mode audit. JSON/Markdown exports and validators enforce schema, size,
action/summary consistency, required sections, privacy flags, forbidden keys
and identifier redaction. `scripts/verify-data-lifecycle.py` is Qt-free. The
tenth Command Center tab, command registry, additive `Ctrl+Shift+Y` shortcut,
`OpenDataLifecycle()` D-Bus slot and Preferences → Data tab delegate to this
pure layer; additive settings keep config schema v2. No network request,
telemetry or new runtime dependency is added.

**Consequences:** dry-run is the default and apply requires an explicit user
action plus confirmation in the GUI. Reports contain counts and fixed labels
only, not account/workspace identifiers, chat content, credentials, URLs or
absolute home paths. Quarantine files are listed but never deleted, and
session/account data remain out of scope. The verifier checks structure and
privacy invariants, not every possible source vulnerability or live desktop
behaviour. This is not a backup/restore tool, signed attestation or security
audit; Phase 5b remains future work.

## ADR-29 — User-initiated, bounded local session integrity audits

**Context:** WhatsDuo keeps one Chromium profile per account in a private
directory, and Phase 4b can add separate isolated-worker profile roots. Users
need a local, explainable way to inspect whether those directories are still
private, distinct and free of symlink/shared-path surprises. Reading profile
contents, cookies, caches, DOM state, chat content or credentials for such an
audit would create a new privacy and reliability risk; automatically deleting
orphan or quarantine files would destroy data that may be needed for recovery.

**Decision:** `whatsduo.core.session_integrity` builds a versioned
`whatsduo-session-integrity-v1` dry-run report from directory metadata only:
expected account/isolated profile paths, `lstat()` modes, symlink flags,
bounded entry counts, device/inode collisions, orphan-directory counts, known
local state-file modes and quarantine filenames. It never reads Chromium
profile contents or chat/credential material. `build_session_integrity_report()`
never writes local state. `apply_session_integrity_plan()` is explicit, uses
`os.chmod(..., 0700)` on POSIX only for expected, existing, non-symlink
directories, and never modifies file contents or deletes anything. JSON/Markdown
exports and validators enforce schema, size, bounds, policy/action/summary
consistency, privacy flags, forbidden keys and account/workspace identifier
redaction. `scripts/verify-session-integrity.py` is Qt-free. The eleventh
Command Center tab, command registry, additive `Ctrl+Shift+O` shortcut,
`OpenSessionIntegrity()` D-Bus slot and Preferences → Sessions tab delegate to
this pure layer; additive settings keep config schema v2. No network request,
telemetry, background job or new runtime dependency is added.

**Consequences:** dry-run is the default and apply requires an explicit user
action plus confirmation in the GUI. Reports contain counts and fixed labels
only, not account/workspace identifiers, chat content, credentials, URLs or
absolute home paths. Symlinks, orphan directories and quarantine files are
reported but preserved. The verifier checks structure and privacy invariants,
not every possible source vulnerability, live desktop behaviour or QtWebEngine
profile validity. This is not a backup/restore tool, signed attestation,
security audit or live WhatsApp Web connection check; Phase 5b remains future
work.

## ADR-30 — User-initiated, bounded local configuration conformance audits

**Context:** Phases 7–9 added local health, retention and profile-integrity
audits, but a maintainer still had no single bounded view of config shape,
shortcut collisions, known state schemas, local file modes, quarantine files
and encrypted backup metadata. A useful view must not export config contents,
decrypt backups, inspect Chromium profiles, touch chat content or become an
automatic background job.

**Decision:** add a pure, bounded `whatsduo/core/config_conformance.py` layer
with format `whatsduo-config-conformance-v1`, a standalone no-Qt verifier CLI,
a twelfth Command Center tab, five command-registry entries, an additive
`Ctrl+Shift+G` shortcut, `OpenConfigConformance()` D-Bus slot and a
Preferences → Config conformance tab. Config schema remains v2 with two
additive settings. Dry-run is the default. Explicit apply normalises only
known regular non-symlink local file modes to `0600` on POSIX with
`O_NOFOLLOW` and `fchmod`; it never changes file contents, decrypts encrypted
backups or deletes quarantine/backup files. Exports and validators enforce
schema, size, bounds, policy/action/summary consistency, privacy flags,
forbidden keys and account/workspace identifier redaction.

**Consequences:** reports contain counts and fixed labels only, not
account/workspace identifiers, config contents, chat content, credentials,
URLs, encrypted backup filenames or absolute home paths. The verifier checks
structure and privacy invariants, not every possible source vulnerability,
live desktop behaviour or QtWebEngine profile validity. This is not a
backup/restore tool, signed attestation, security audit or live WhatsApp Web
connection check. No network request, telemetry, background job or new runtime
dependency is added; Phase 5b remains future work.

## ADR-31 — Context-safe Qt signal lifetimes and Phase 1–10 gap closure

**Context:** the Command Center crash fix replaced service-to-panel lambdas
with bound QObject slots, but a Phase 1–10 audit found the same lifetime issue
in other senders that can outlive a receiver: application-wide `QStyleHints`,
`QWebEngineDownloadRequest`, web-notification `closed`, worker diagnostic
signals and the isolated-worker retry timer. Two controls also shadowed
inherited Qt APIs (`DownloadCard.size`, `UpdateDialog.result`), and several
architecture/README references stopped at ADR-27 despite ADR-30 existing.

**Decision:** add a dependency-free `whatsduo/desktop/signal_lifetime.py` with
`weak_slot()`. It holds weak references to the receiver and weak-referenceable
bound arguments, checks `sip.isdeleted()` for Qt wrappers whose C++ object was
deleted, and becomes a no-op after deletion. Use bound QObject slots where the
signal signature permits, weak context slots where a per-item argument is
needed, and a weak view reference for the isolated-worker retry timer. Rename
shadowing control attributes to `size_label` and `result_view`. Refresh ADR
references, the implementation-status paragraph and documentation tables. This
is a gap-closure change, not a new phase or version release.

**Consequences:** late emissions from long-lived senders no longer call deleted
C++ widgets or QObjects. Pure tests cover weak callback semantics and source
guards; offscreen Qt tests delete receivers and emit the remaining signals.
No runtime dependency, network request, telemetry, background job, session/
chat/DOM/credential access, encrypted-backup plaintext, quarantine/backup
deletion or version/signed-release change is added. Phase 5b remains deferred;
offscreen tests are not live desktop validation.

## Remaining Phase 5 work (5b)

* OS-level confined executable-plugin SDK and threat model; no plugin code
  runs until this exists.
* Signed production release hosting, key rotation, binary verification and
  rollback before any automatic-update design is reconsidered.
* Network marketplace only after publisher identity, signing, permissions and
  confinement are production-ready.
* Full DEB/RPM/Arch/Snap/Flatpak/AppImage install tests on real distributions
  and live accessibility/performance audits.

ADR-18 keeps AI capabilities separate from the messenger matrix so the UI never
implies that WhatsApp Web exposes message content. ADR-19/20 implement the
Phase 4b process-isolation and official-API-prototype sketches; ADR-21/22
implement the Phase 5a signed-ecosystem foundation; ADR-23/27 implement the
Phase 6/7 state, command, workspace, diagnostics, recovery, performance,
routing, scheduling and health-report boundaries; ADR-28/29/30 implement the
Phase 8/9/10 local retention, session-integrity and config-conformance
boundaries; ADR-31 records context-safe signal lifetimes and the Phase 1–10
gap audit. Their boundaries are documented in
`docs/PHASE4B_IMPLEMENTATION.md`, `docs/PHASE5_IMPLEMENTATION.md`,
`docs/PHASE6_IMPLEMENTATION.md`, `docs/PHASE7_IMPLEMENTATION.md`,
`docs/PHASE8_IMPLEMENTATION.md`, `docs/PHASE9_IMPLEMENTATION.md`,
`docs/PHASE10_IMPLEMENTATION.md`, `docs/UI_LIFETIME_AND_LAYOUT_FIX.md` and
`docs/PHASE1_10_GAP_AUDIT.md`.
