# Architecture decisions (Phase 1, 2 and 3)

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
  budget; caches cleared on suspension.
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
isolation, a second messenger provider and signed plugins remain future work.
Config stays schema v2 with additive non-secret AI settings, and no new runtime
dependency is introduced.

## Remaining Phase 4/5 design sketches (not implemented)

* **Multi-messenger / per-account proxy (Phase 4b):** one child process per
  account, each with its own Chromium flags; IPC over a local socket/D-Bus;
  capability negotiation at startup. This is still required for true
  per-account proxies and a second provider prototype using an official API.
* **Plugins (Phase 5):** registration + lifecycle hooks + scoped permissions
  (`notifications.read`, `ui.panel`, …), version compatibility checks, signed
  packages, and a hard rule that plugins never receive `QWebEngineProfile`,
  cookies or session directory paths.

The AI design sketch is now implemented by ADR-18; it is intentionally kept
separate from the messenger capability matrix so the UI never implies that
WhatsApp Web exposes message content.
