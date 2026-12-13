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
| Executable third-party plugins or arbitrary plugin code | A Python plugin inside the app process can reach Qt objects, Chromium profiles, cookies and config; an in-process permission wrapper is not an OS security boundary. | Phase 5a supports only Ed25519-signed declarative `.wdplugin` data: bounded plain-text panels, integer notification counts and hex theme tokens, with explicit per-permission consent and re-verification. An executable SDK is deferred until OS-level confinement exists |
| Network plugin/theme marketplace or automatic plugin updates | Requires publisher identity, production key rotation, network fetching and safe installation/rollback. | Local package install and bundled verified examples only; no marketplace, remote plugin installation or automatic plugin update |
| Automatic application updates / silent binary download | Would download and execute code without an explicit action, and no signed-binary/rollback infrastructure exists. | Discovery reads this project's GitHub Releases metadata and a signed release manifest is fetched only after **Check now**; the manifest is checksum- and signature-verified before display, packages are never downloaded, and the only action is opening a verified HTTPS release page. Nothing is downloaded or installed automatically |
| Reading WhatsApp connection/auth state for "smart" recovery | QtWebEngine exposes page load and renderer termination, not WhatsApp's internal connected/QR-pending/logged-out/banned state. | Phase 6 reports load state, renderer termination, DNS/TLS/HTTPS/proxy results and a failure timeline; it never labels a result as WhatsApp connection state or injects JavaScript/DOM code |
| Guaranteed per-account Chromium renderer memory attribution | Chromium renderer cmdlines do not always contain a safe account token; guessing from unrelated processes would be misleading. | `/proc` matching uses only `acc-[A-Za-z0-9]{1,32}` tokens from known account IDs and reports unassigned renderers separately |
| Automatic network diagnostics / telemetry | Background probes would create unsolicited third-party requests and could leak device/account identifiers. | Diagnostics run only after an explicit user action (or D-Bus command bound by the user), use bounded cached results and system certificate verification, and never disable TLS validation or send telemetry |
| Cloud-synced workspace rules, schedules or command usage | Would require accounts, credentials, device identifiers and a service with access to local behaviour. | All Phase 6 state is local, versioned JSON under the app data directory; schedules/routing are local timers/rules and exports are user-initiated files |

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
* Phase 5a implements a declarative plugin boundary: packages contain signed
  JSON data, not executable code; permissions are explicitly granted by the
  user; panels are plain text and read-only; notification hooks receive an
  integer count only; theme tokens are bounded hex colours. No package receives
  a web view, profile, cookie, session path, credential or chat content. No
  network marketplace or executable-plugin SDK exists.
* Phase 5a update checks are user-initiated: no request occurs on startup, from
  a timer or from D-Bus activation alone. Only a verified manifest's bare HTTPS
  release page can be opened; no binary is downloaded or installed.
* Phase 6 commands, workspaces, routing rules, schedules, recovery events,
  diagnostics and performance samples are local. No telemetry, cloud sync,
  marketplace, device identifier, credential or automatic external request is
  added.
* Phase 6 diagnostics keep Python's system certificate verification on. They
  do not use `runJavaScript`, `QWebEngineScript`, `_create_unverified_context`,
  `CERT_NONE` or `--ignore-certificate-errors`, and they do not read WhatsApp
  DOM, chat content, cookies, tokens or auth state. A successful DNS/TLS/HTTPS
  check is not a claim that WhatsApp Web is logged in.
* Workspace profiles are application-level views over existing accounts. They
  never delete/re-create Chromium profile directories, QR pairings or account
  metadata; they are not OS process isolation. Per-workspace notification
  routing receives observable context and `build_draft()` privacy rules remain
  in force. Suppressed-history summaries are redacted when preview hiding is
  enabled.
* `/proc` renderer discovery uses only safe account tokens and reports
  unassigned renderers separately. Performance sampling is low-frequency,
  idle-aware and bounded; it does not inspect browser memory contents, chat
  data or network payloads.
* Phase 6 D-Bus methods open local views or apply local policies. They do not
  trigger an automatic update, install a package, send an account identifier
  off-device or start a background network diagnostic on activation alone.
* Phase 4a implements the AI rule: every AI request is opt-in per request,
  displays exactly which text and fixed instruction will be transmitted, and
  binds consent to that exact text, operation, endpoint, model and provider
  disclosure. No AI prompt, result or API key is persisted in config or backups;
  results are clipboard-only and never injected into a chat.
* Phase 7 health reports are local, point-in-time aggregates of observable app
  state, not a security audit, signed attestation, live WhatsApp Web
  connection/login check or diagnostic of chat content. They make no network
  request and send no telemetry. The JSON/Markdown verifier checks schema,
  bounds, required sections and privacy invariants; it does not prove the source
  tree is free of every vulnerability, that cached diagnostics are current, or
  that renderer/process attribution is complete. Reports omit account names/IDs,
  workspace names/IDs, notification bodies, PIN verifiers, Secret Service
  values, AI keys, proxy credentials, cookies, tokens, chat/DOM content and
  absolute home paths. Generation is user-initiated; no report is uploaded,
  synced or attached to an automatic request.
* Phase 8 data lifecycle controls are local, user-initiated and bounded. A
  dry-run audit is the default; an explicit **Apply retention** action trims
  only known bounded history fields in known local JSON state documents,
  atomically and with `0600` permissions. Accounts, QR logins, Chromium
  profiles, cookies, caches, downloads, chat content, DOM state, credentials,
  Secret Service values, AI keys, proxy credentials and quarantine files are
  never deleted or read into a report. State files with a newer schema are left
  untouched. Reports omit account/workspace identifiers, notification bodies,
  URLs and absolute home paths; generation performs no network request and
  sends no telemetry. No background retention job, automatic update, cloud
  sync or new runtime dependency is added. Reports are not backups, restore
  tools, signed attestations, security audits or live WhatsApp connection
  checks; the verifier checks structure and privacy invariants, not every
  possible source vulnerability or live desktop behaviour.
* Phase 9 session integrity audits are local, user-initiated, point-in-time
  metadata checks, not a security audit, signed attestation, backup/restore
  tool, live WhatsApp Web connection check or proof that a QtWebEngine profile
  is valid. Dry-run is the default; explicit **Normalize permissions** changes
  only expected existing non-symlink directory modes to `0700` on POSIX. The
  audit never reads or modifies Chromium profile contents, cookies, caches,
  downloads, chat content, DOM state, credentials, Secret Service values, AI
  keys or proxy credentials. Symlinks, quarantine files and orphan profile
  directories are reported and preserved, never followed, deleted or repaired.
  Reports omit account/workspace identifiers, notification bodies, URLs and
  absolute home paths; generation performs no network request and sends no
  telemetry. No background integrity job, automatic update, cloud sync or new
  runtime dependency is added. The verifier checks structure and privacy
  invariants, not every possible source vulnerability or live desktop
  behaviour.
* Phase 10 configuration conformance audits are local, user-initiated,
  point-in-time shape and metadata checks, not a security audit, signed
  attestation, backup/restore tool, live WhatsApp Web connection check or proof
  that a QtWebEngine profile is valid. Dry-run is the default; explicit
  **Normalize file modes** changes only known existing regular non-symlink
  local file modes to `0600` on POSIX. The audit never reads or modifies file
  contents, Chromium profile contents, cookies, caches, downloads, chat
  content, DOM state, credentials, Secret Service values, AI keys, proxy
  credentials or encrypted backup plaintext. Encrypted backups are never
  decrypted; quarantine and backup files are reported and preserved, never
  deleted or repaired. Reports omit account/workspace identifiers,
  notification bodies, URLs, config contents, encrypted backup filenames and
  absolute home paths; generation performs no network request and sends no
  telemetry. No background conformance job, automatic update, cloud sync or
  new runtime dependency is added. The verifier checks structure and privacy
  invariants, not every possible source vulnerability or live desktop
  behaviour.
