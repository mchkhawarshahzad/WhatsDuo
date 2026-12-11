# WhatsApp Web capability boundary

This document is the single source of truth for what the application will and
will not claim. Rule 10 of the project brief forbids bypassing authentication,
encryption or platform security; rule 9 requires clearly identifying
technically restricted features.

## What QtWebEngine legitimately exposes to a wrapper

| Surface | API | Used for |
| --- | --- | --- |
| Web notifications | `QWebEngineNotification` (title, body, tag, origin, icon, `click()`, `close()`) | Native notifications, notification history, "Open chat" action |
| Page load state | `loadStarted`, `loadFinished`, `urlChanged` | Honest status indicator |
| Feature permissions | `QWebEnginePermission` / `featurePermissionRequested` | Consent dialog |
| Downloads | `QWebEngineDownloadRequest` | Download manager |
| In-page text search | `QWebEngineView.findText()` | Per-page find bar (`Alt+F`) only; no global chat search |
| Persistent profiles | `QWebEngineProfile` | Isolated sessions |

## What WhatsApp Web does NOT expose

| Requested feature | Why it cannot be shipped | What we do instead |
| --- | --- | --- |
| Quick reply from notification | Needs DOM/compose-box injection or an unofficial API. `QWebEngineNotification` has no reply field and freedesktop inline-reply is a nonstandard DE extension. | One real notification action: **Open chat** (`notification.click()` + focus account) |
| Global chat search across accounts | Requires reading WhatsApp's chat database/state. | No global search. An in-page find bar uses `QWebEngineView.findText()` on the rendered page; Chromium's `Ctrl+F` remains available inside the web view |
| Chat folders/categories, favourites/pins, unread chat filter, conversation reminders | Requires chat metadata and write access to WhatsApp's UI state. | Nothing. These are not faked with inert UI controls. The notification centre's "unread" filter applies only to WhatsDuo's local notification history, not WhatsApp chats |
| Message templates inserted into the compose box | Requires DOM injection. | Clipboard-only template manager: search, add, edit, delete and **Copy to clipboard**. The user pastes manually; there is no "insert into chat" control |
| WhatsApp conversation reminders | Requires chat metadata and a provider-side reminder API. | Local **account-level** reminders only: title, note, due time and repeat interval stored in `config.json`; a due reminder focuses an account. They are clearly labelled as app-level, never attached to a conversation |
| Message-content summarisation, suggested replies, grammar correction, rewriting, incoming/outgoing translation, voice transcription | All require message content, which this app deliberately does not read. | Implemented in Phase 4a: optional rewrite/translation on text the user explicitly pastes into a separate AI dialog, with an exact request-body preview, per-request consent and provider disclosure. No automatic conversation AI exists |
| Actual WhatsApp connection/auth state (connected, QR pending, logged out, banned) | Internal application state, not exposed. | Page load state only, clearly labelled |
| Per-account proxy settings in the default embedded window | QtWebEngine has no per-profile proxy API; Chromium proxy flags are process-wide. | Global proxy at startup (restart required). Phase 4b adds an **opt-in isolated workspace** where each account is a separate process with its own proxy flag and profile; no fake per-account control exists in the embedded window |
| Encrypted Chromium session storage | QtWebEngine writes cookies/IndexedDB itself; the app cannot transparently encrypt it. | `0700` dirs, UI lock, explicit cache/session clearing, best-effort secure wipe after teardown, documented fscrypt/LUKS recommendation |
| WhatsApp chat backup / restore | Requires message content and a provider-supported export API. | Encrypted WhatsDuo configuration backups only. They explicitly exclude WhatsApp conversations, Chromium session cookies, profile directories and downloaded files |
| Guaranteed physical erasure of session data | SSD wear levelling, journaling, copy-on-write filesystems and snapshots can retain overwritten blocks. | Best-effort overwrite + unlink after QtWebEngine teardown, with an honest report; full-disk encryption is the real mitigation |
| KDE Connect integration | KDE Connect mirrors notifications on its own; there is no public "reply to WhatsApp" API. | Not applicable; no fake control |
| True global keyboard shortcuts on Wayland | Wayland forbids X11-style global key grabs. | D-Bus service (`org.whatsduo.WhatsDuo`) that the user binds to a DE shortcut |
| Full Matrix client, E2EE, sync, sending or message rendering | The Phase 4b prototype uses only two official Client-Server endpoints and deliberately declares no message-content access. | Token verification and bounded joined-room IDs only, after explicit user action and exact disclosure; the token is stored only in Secret Service |

## Policy

* No JavaScript is injected into `web.whatsapp.com`.
* No unofficial WhatsApp API/library is used.
* No interception or decryption of E2EE content.
* Templates, local reminders and notification history are local data only; the
  app never reads WhatsApp message content to populate them.
* Encrypted backups contain local configuration only; no passphrase, plaintext
  credential, session cookie or chat content is written to a backup file.
* Secure wipe is best effort, not a guarantee of physical erasure; full-disk
  encryption is recommended.
* No telemetry, analytics or automatic third-party requests other than
  WhatsApp Web itself and links the user explicitly opens. Telemetry is
  hard-disabled and cannot be enabled through configuration. Optional external
  AI requests occur only after per-request consent and exact disclosure.
* Phase 4b per-account proxies are real only for opt-in worker processes with
  separate profiles and separate QR pairing. Worker views open as independent
  windows; no child-process window is falsely presented as an embedded tab.
  Authenticated proxies remain unsupported because passwords would be visible
  in Chromium arguments/environment.
* The Matrix official-API prototype verifies a bearer token with
  `/_matrix/client/v3/account/whoami` and lists joined room IDs with
  `/_matrix/client/v3/joined_rooms`. It never calls `/sync` or `/messages`,
  never reads or sends message content, and is not a full Matrix client. No
  token is written to `config.json`, a backup, a log or a URL.
* Phase 4a implements the AI rule: every AI request is opt-in per request,
  displays exactly which text and fixed instruction will be transmitted, and
  binds consent to that exact text, operation, endpoint, model and provider
  disclosure. No AI prompt, result or API key is persisted in config or backups;
  results are clipboard-only and never injected into a chat.
