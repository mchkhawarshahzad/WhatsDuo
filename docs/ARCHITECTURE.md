# Architecture decisions (Phase 1)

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

**Decision:** single `config.json` (`schema_version: 1`), atomic
`mkstemp` → `fsync` → `os.replace`, `0600` file and `0700` directories,
quarantine-on-corruption, and migration from the legacy `accounts.json`.
Notification history is a bounded list in the same document, trimmed in place
so `NotificationHistory` and `AppConfig` share one list object.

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

## Phase 4/5 design sketches (not implemented)

* **Multi-messenger / per-account proxy:** one child process per account, each
  with its own Chromium flags; IPC over a local socket/D-Bus; capability
  negotiation at startup.
* **AI:** provider abstraction with explicit consent per request, showing the
  exact text that will leave the machine. Only user-pasted or user-selected
  text may be sent — never scraped conversations. API keys in Secret Service.
* **Plugins:** registration + lifecycle hooks + scoped permissions
  (`notifications.read`, `ui.panel`, …), version compatibility checks, signed
  packages, and a hard rule that plugins never receive `QWebEngineProfile`,
  cookies or session directory paths.
