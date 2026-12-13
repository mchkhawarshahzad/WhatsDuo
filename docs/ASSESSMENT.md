# WhatsDuo — Existing Project Assessment & Development Roadmap

**Assessment date:** 2026-12-11  
**Repository state inspected:** commit `ff75ff4` ("Release v1.6.2"), branch `arena/6c173adf-whatsduo`  
**Scope of inspection:** all 8 tracked files; `whatsduo.py` (409 lines), `windows/whatsduo_win.py` (430 lines), `README.md`, `.gitignore`, `.github/workflows/build.yml`, `whatsduo.svg`, `LICENSE`, `windows/whatsduo.ico`. No other source, tests, packaging or configuration files exist.

> This document was produced **before** any implementation work. It is the baseline against which the Phase 1 work in this branch is measured.

---

## 1. Existing feature inventory

### 1.1 Language, frameworks and repository shape

| Item | Verified finding |
| --- | --- |
| Language | Python 3 (no `pyproject.toml`, `setup.py`, `requirements.txt` or version metadata in code; version `1.6.2` only appears as UI strings and README text) |
| GUI toolkit | PyQt6, Qt Widgets + **QtWebEngine** (`PyQt6-WebEngine`); `QWebEngineView`, `QWebEngineProfile`, `QWebEnginePage`, `QWebEngineDownloadRequest` |
| Structure | Two monolithic scripts. `whatsduo.py` (Linux, 409 lines) and `windows/whatsduo_win.py` (Windows, 430 lines) are ~95% identical — a manual fork, not shared code. There is no Python package, no modules, no tests, no type hints, no logging framework. |
| Entry point | `python whatsduo.py`; `__main__` block constructs `QApplication`, `WhatsDuoWindow`, `QSystemTrayIcon` and runs the event loop |
| CI | GitHub Actions workflow builds **only** a Windows PyInstaller EXE. No Linux CI, no lint, no tests, no release/signing step. |
| License / icon | MIT (`LICENSE`), `whatsduo.svg` (SVG app icon), `windows/whatsduo.ico` |

### 1.2 Application architecture

```
__main__
  └─ QApplication (setQuitOnLastWindowClosed=False)
      ├─ WhatsDuoWindow (QMainWindow, single instance)
      │    ├─ sidebar QWidget (fixed 155 px, hard-coded dark palette)
      │    ├─ toggle button (collapse sidebar)
      │    └─ QStackedWidget
      │         └─ N × ChatSession (QWebEngineView)  ← ALL created at startup
      │              └─ QWebEngineProfile(profile_id) → ~/.local/share/WhatsDuo/<id>/
      └─ QSystemTrayIcon (Open / Quit)
```

- **Four classes only:** `ExternalLinkPage(QWebEnginePage)`, `ChatSession(QWebEngineView)`, `WhatsDuoWindow(QMainWindow)`, plus module-level helpers `get_icon()`.
- No separation between domain logic, platform integration and UI. Configuration, session lifecycle, notification delivery, tray behaviour and styling all live inside `WhatsDuoWindow`/`ChatSession`.
- No interfaces/abstractions: WhatsApp Web is hard-wired (`WA_URL`), so a second messenger cannot be added without editing the window class.

### 1.3 Current features (verified in code, not assumed)

| Feature | Status | Implementation detail |
| --- | --- | --- |
| Multi-account | **Present** | `+ Add Account` → `QInputDialog`, random profile id `profile_<slug>_<4 hex>`, `QStackedWidget` + one sidebar `QPushButton` per account. Persisted as a JSON list in `accounts.json`. |
| Independent sessions | **Present, with caveats** | One `QWebEngineProfile(profile_id)` per account, each with its own `setPersistentStoragePath()` and `setCachePath()` under `~/.local/share/WhatsDuo/<id>/`; `ForcePersistentCookies`. |
| Switching without restart | **Present** | `switch_account()` → `QStackedWidget.setCurrentIndex()` + `ensure_loaded()`. Shortcuts `Alt+1..9`, `Alt+Left/Right` (also `Ctrl+...` because the filter checks either modifier), `Alt+S`/`Ctrl+B` to collapse sidebar, `F5` reload. Implemented via `QApplication.installEventFilter()`. |
| Authentication | **Delegated** | QR pairing inside WhatsApp Web. The app stores **no** WhatsApp credentials or tokens itself; session state lives in the Chromium profile. |
| Lazy loading / RAM | **Present** | Views are created at startup but `load()` is deferred until first activation (`is_loaded` flag). `suspend_session()` navigates to `about:blank` and clears HTTP cache. A 180 s `QTimer` suspends inactive sessions after 900 s idle; "Free RAM" button suspends all inactive sessions. HTTP cache capped at 40 MB/profile. |
| Notifications | **Present, basic** | `QWebEngineProfile.setNotificationPresenter()` → title prefixed with `[account]`, `notify-send` subprocess (`-a WhatsDuo -i whatsduo -u normal -t 6000`), fallback `QSystemTrayIcon.showMessage()`, plus `notification.show()` (in-page). A `javaScriptConsoleMessage()` hook parses `__WHATSDUO_NOTIFY__:` but **no script ever emits that string** — dead code. `QWebEngineScript` is imported but unused. |
| System tray | **Present, basic** | `QSystemTrayIcon` with `Open WhatsDuo` / `Quit`; `closeEvent()` always `ignore()` + `hide()` (forced close-to-tray). No availability check, no account menu, no status/badge. |
| Downloads | **Present, minimal** | `downloadRequested` → `QFileDialog.getSaveFileName()` defaulting to `~/Downloads`, then `accept()`. No manager, history, custom directory, progress, cancellation or filename sanitisation. |
| External links | **Present, buggy** | Non-`whatsapp.com` link clicks and `target="_blank"` popups are handed to `QDesktopServices`. Host check is `host.endswith("whatsapp.com")`, which also accepts `evilwhatsapp.com`. |
| Feature permissions | **Present, unsafe** | `on_permission()` unconditionally calls `setFeaturePermission(..., PermissionGrantedByUser)` for **every** requested feature (camera, microphone, geolocation, clipboard, notifications). No user prompt. |
| Chromium tuning | **Present** | `QTWEBENGINE_CHROMIUM_FLAGS` via `os.environ.setdefault`: `--process-per-site --renderer-process-limit=2 --disable-dev-shm-usage --disable-background-networking --disable-breakpad --disable-crash-reporter --js-flags=--max-old-space-size=256`. |
| Startup on boot | **Windows only** | `set_windows_autostart()` writes `HKCU\...\Run` **silently on first launch** (opt-out impossible from the UI). README claims auto-start on Linux; **no Linux autostart code exists in the repository**. |
| Theme / appearance | **Hard-coded dark** | Fixed hex colours (`#111b21`, `#202c33`, `#00a884`, …) in inline stylesheets. No light theme, no system-theme detection, no user themes, no responsive layout. |
| About / credits | **Present** | `QMessageBox` with version, SamraLabs link (`samralabs.com`). |
| Multi-window / always-on-top / mini chat | **Absent** | Single `QMainWindow`. |
| Search, folders, pins, unread filter, templates, reminders, notification history, focus mode, clipboard integration | **Absent** | No code, no data model, no storage. |
| Application lock, privacy mode, keyring, encrypted config/backups, telemetry controls | **Absent** | No code. Telemetry is absent (so effectively off), but there is no explicit policy or control. |
| AI features, plugins, multi-messenger abstraction | **Absent** | No code. |
| D-Bus, portals, KDE Connect, global shortcuts | **Absent** | Only `notify-send` CLI is used. KDE Connect, Secret Service, global shortcut registration and file-chooser portal integration are not implemented. |
| Native file picker | **Partial** | `QFileDialog` (Qt's platform dialog; on Linux it may use a GTK/portal theme depending on the Qt platform plugin). Not an explicit portal integration. |
| Crash recovery / reconnect / DB | **Absent** | No database, no crash handler, no reconnect logic, no state restoration beyond the Chromium profiles. |

### 1.4 Desktop compatibility

- Qt abstracts X11/Wayland, but the code contains **no** platform detection, no Wayland-specific handling, no `XDG_*` environment handling beyond `~/.local/share`.
- GNOME/KDE differences are not considered: notifications rely on `notify-send` (present on most GNOME/KDE setups but not guaranteed), tray relies on Qt's StatusNotifierItem/xembed support (GNOME needs an extension), no `KStatusNotifierItem`/AppIndicator-specific code.
- Icon lookup is hard-coded to three paths, one of which is `~/WhatsDuo/whatsduo.svg` (only works in a source checkout in the home directory).
- No `.desktop` file, no AppStream metadata, no `Icon=` installation path, no MIME registration, no man page.

### 1.5 Security & privacy posture (as-is)

1. **All web feature permissions auto-granted** — highest-severity issue.
2. **Chromium session data is unencrypted at rest.** WhatsApp Web session tokens/cookies live in `~/.local/share/WhatsDuo/<id>/` with permissions inherited from the user's umask (commonly `0755` directories / `0644` files). Anyone with local file access can copy a live session.
3. **`accounts.json` written with default permissions** (`open(..., "w")`), no atomic write, no fsync, no schema version; a corrupt file crashes startup (`json.load` has no `try/except`).
4. **External-link allowlist bug** (`endswith("whatsapp.com")` suffix confusion).
5. **No app lock, no inactivity lock, no privacy mode, no preview hiding, no Secret Service/keyring integration, no secure deletion.**
6. **Notification bodies are always shown** (`notify-send` receives the full message body) and are also written into shell arguments of a spawned process.
7. **Dead `__WHATSDUO_NOTIFY__` console hook** suggests an intended JS-injection path; no injection is performed (good), but the hook is an unmaintained attack surface / false signal.
8. **No telemetry** — positive; no third-party requests beyond WhatsApp Web itself and `samralabs.com` opened only on user click.
9. `QWebEngineProfile` names are derived from user input via a regex and a random suffix; `remove_current_account()` deletes the profile directory with `shutil.rmtree()` **while the `QWebEngineProfile`/view may still be alive** (`deleteLater()`), so Chromium can recreate or corrupt the directory.

### 1.6 Performance & memory

- One `QWebEngineView` **and** one `QWebEngineProfile` per account are constructed at startup even though pages load lazily; memory grows roughly linearly with the number of accounts.
- `--renderer-process-limit=2` combined with `--process-per-site` can cause renderer thrashing with >2 active accounts and weakens per-profile process separation.
- 40 MB HTTP cache per account, no automatic cleanup of IndexedDB/Service Worker storage (only `clearHttpCache()`), no cache budget across accounts.
- `notify-send` is spawned per notification with `Popen` and never reaped; no deduplication, grouping or rate limiting.
- No startup timing, no memory telemetry, no crash recovery, no backoff on reload.

### 1.7 Bugs / technical debt (concrete)

| # | Issue | Evidence |
| --- | --- | --- |
| B1 | Duplicate implementation of the whole app | `diff whatsduo.py windows/whatsduo_win.py` = only ~22 lines differ |
| B2 | Dead notification console hook + unused imports | `javaScriptConsoleMessage`, `QWebEngineScript` |
| B3 | Domain-suffix allowlist bug | `host.endswith("whatsapp.com")` |
| B4 | All permissions auto-granted | `on_permission()` |
| B5 | Corrupt/unversioned config crashes startup | `load_accounts()` |
| B6 | Non-atomic config writes, no `0600` | `save_accounts()` |
| B7 | Session dir deleted while profile alive | `remove_current_account()` |
| B8 | Global event filter hijacks `Ctrl+1..9`, `Ctrl+Tab`, `Alt+Left/Right` inside the web page, breaking WhatsApp Web's own shortcuts | `eventFilter()` |
| B9 | Duplicate notifications: native + in-page `notification.show()` + tray fallback | `show_notification()` |
| B10 | `notification.show()` plus `notify-send` means clicking a native notification does nothing (no `notification.click()` wiring) | `show_notification()` |
| B11 | Close-to-tray is forced; no way to actually close/quit from the window | `closeEvent()` |
| B12 | Tray availability never checked; on desktops without a tray the app can become unreachable | `__main__` |
| B13 | `createWindow()` helper deletes the popup page on the first `urlChanged` and is overwritten on each popup | `ExternalLinkPage` |
| B14 | Two default accounts ("Personal", "Work") are created even if the user wants none | `load_accounts()` |
| B15 | README claims Linux autostart and a `.deb` that the repository cannot build | `README.md` vs `.github/workflows/build.yml` |
| B16 | `set_windows_autostart(True)` on first run with no consent and no UI to disable | `windows/whatsduo_win.py` |
| B17 | No pinned dependency versions, no Linux dependency declaration | whole repo |
| B18 | Hard-coded version strings in three places | `show_about()`, tooltip, README |

---

## 2. Missing feature analysis

Legend: **P** = already present · **B** = buildable without touching WhatsApp internals · **R** = technically restricted by WhatsApp Web / QtWebEngine · **N** = not applicable / out of scope.

### 2.1 Multi-account

| Requirement | Status | Notes |
| --- | --- | --- |
| Multiple accounts, independent sessions, switching without restart | **P** | Works, needs hardening (see B5–B8) |
| Separate notifications per account | **P** (title prefix only) / **B** (real per-account policy) | Needs mute, sound, preview policy, grouping |
| Account-specific notification sounds | **B** | `QSoundEffect` or a system player; no new Python dependency |
| Account-specific proxy settings | **R in-process** | Verified against QtWebEngine 6.12 stubs: `QWebEngineProfile` has **no** `setProxy()`. Chromium proxy flags are process-wide. True per-account proxy requires **one OS process per account** (Phase 4/5). A *global* proxy setting is buildable now. **This must not be faked in the UI.** |
| Account connection status | **Partial B** | QtWebEngine exposes page load state, not WhatsApp's authenticated/connected state. We can honestly show *Suspended / Loading / Ready / Failed*. Actual "connected / QR pending / banned" requires WhatsApp internal state and will **not** be claimed. |
| Individual account startup preferences | **B** | `load_on_startup` per account + global `start_minimized` |
| Account removal and session cleanup | **P but broken** (B7) | Needs ordered teardown before deleting the directory |
| Session isolation hardening | **B** | `0700` dirs, `0600` config, unique profile names, no `--process-per-site` |

### 2.2 Native Linux integration

| Requirement | Status | Notes |
| --- | --- | --- |
| Ubuntu/Debian/Fedora/Arch, GNOME/KDE, X11/Wayland | **B** | Use Qt platform abstraction, XDG paths, portal-friendly file dialogs; avoid X11-only APIs |
| System tray / app indicator | **P** (basic) / **B** | Check `isSystemTrayAvailable()`, provide a fallback "show window" action and D-Bus command; GNOME may need AppIndicator support |
| Native notifications + actions | **B** | D-Bus `org.freedesktop.Notifications` via `QtDBus` supports `ActionInvoked`; "Open chat" can legitimately call `QWebEngineNotification.click()` |
| Quick reply from notification | **R** | Not exposed by QtWebEngine's notification API and not possible without injecting into the WhatsApp Web DOM/compose box. **Will not be implemented or shown as a working control.** |
| Launch at startup | **B** (Linux missing) | `~/.config/autostart/org.whatsduo.WhatsDuo.desktop` |
| Minimize-to-tray / close-to-tray option | **B** | Configurable; current behaviour is forced |
| Global keyboard shortcuts | **B via D-Bus / R natively** | Wayland does not allow X11-style global key grabs. Portable solution: expose a D-Bus service (`Show`, `SwitchAccount`, …) and let GNOME/KDE bind a shortcut to `gdbus call`. In-app shortcuts remain. |
| Native file picker | **P (Qt)** / **B** | `QFileDialog` uses the platform theme; explicit portal usage is a later refinement |
| Dark/light system theme | **B** | `QStyleHints.colorSchemeChanged` + palette tokens |
| D-Bus integration | **B** | Notifications + app service |
| KDE Connect | **N/R** | KDE Connect mirrors notifications independently; there is no public "send reply to WhatsApp" API. Not applicable to this app. |
| Desktop entry + metadata | **B** | Missing entirely; `.desktop` + AppStream XML |

### 2.3 Productivity features — honest capability boundary

**WhatsApp Web does not expose a supported API** for chat lists, message bodies, unread counts, compose-box text, chat folders, or message IDs. The only supported integration surface in this codebase is `QWebEngineNotification` (title/body/tag/origin/icon/click/close) plus normal page loading. Therefore:

| Requirement | Verdict | Reason |
| --- | --- | --- |
| Quick reply from notification | **R** | Needs DOM/compose-box injection or an unofficial API. Out of scope (rule 10). |
| Global chat search across accounts | **R** | Requires reading WhatsApp chat data. In-page `Ctrl+F` via `QWebEngineView.findText()` is the only legitimate search and is per-page, not global. |
| Chat folders/categories, favourites/pins, unread filter, conversation reminders | **R** | Requires chat metadata; WhatsApp Web has no official API. Must not be faked. |
| Message templates / clipboard insertion into compose box | **R** | Requires DOM injection. A standalone template manager that copies to the clipboard is buildable, but auto-insertion is not. |
| AI summarisation, suggested replies, grammar correction, rewriting, translation, voice transcription | **R** | All require access to message content, which this app deliberately does not read. Phase 4 must be **explicit-consent, user-paste or user-selected-text** based, with provider disclosure; never silent scraping. |
| Custom keyboard shortcuts | **B** | In-app actions only |
| Notification history | **B** | Store metadata we already receive from `QWebEngineNotification` (with preview-redaction option) |
| Focus mode / scheduled suppression | **B** | Suppress our own notification delivery |
| Download manager, custom download dir, cache cleanup | **B** | `QWebEngineDownloadRequest` exposes state/progress |
| Multiple windows, mini-chat, always-on-top | **B** | Qt widget reparenting + window flags |
| Clipboard integration | **B (limited)** | Copy notification text / templates to clipboard; no compose-box injection |

### 2.4 Privacy & security gaps

All Phase 3 items are **absent**: PIN/password lock, inactivity lock, preview hiding, privacy mode, encrypted config, Secret Service/GNOME Keyring/KDE Wallet, secure session storage, encrypted backup/restore, cache clearing, telemetry policy, extension permissions, token handling policy. Two important constraints:

- **QtWebEngine persistent profiles cannot be transparently encrypted** by this application without either a filesystem encryption layer (fscrypt/gocryptfs, external to the app) or running the whole profile in an encrypted container. The realistic mitigations are `0700` directory permissions, an app lock that hides the UI, a documented "logout & clear session" action, and optional Secret Service storage for *app-level* secrets. This limitation must be stated, not hidden behind a checkbox.
- WhatsApp's end-to-end encryption is untouched; we will not intercept, decrypt or re-transmit message content.

### 2.5 Multi-messenger, plugins, AI

No abstraction exists today. A provider interface with a **capability matrix** is required so the UI never shows a control a provider cannot honour. Plugins must be permission-scoped and must never receive `QWebEngineProfile` objects, cookies or session directories. These are Phase 4/5 designs; they are **not** implemented in Phase 1.

### 2.6 Packaging & distribution

Only a Windows EXE artifact exists. Missing: DEB, AppImage, Flatpak, Snap, RPM, Arch package, desktop entry, AppStream metadata, icon installation, changelog, release signing, update mechanism, install/removal docs, version single-sourcing.

---

## 3. Technical architecture review

**Strengths to preserve:** QtWebEngine profile-per-account isolation is the correct foundation; lazy page loading and idle suspension are genuinely useful; persistent cookies give QR-pairing continuity; the app is small and has no runtime Python dependencies beyond PyQt6; no telemetry; no credential handling in application code.

**Structural weaknesses:** (1) monolith + duplicated Windows fork; (2) no domain layer → all logic untestable without a display; (3) configuration is a bare JSON list with no schema/version/atomicity; (4) platform integrations are hard-coded inside widgets; (5) no provider/capability abstraction; (6) no signal-based session lifecycle; (7) security decisions (permissions, session deletion) made ad hoc inside widget callbacks; (8) version and URLs hard-coded.

**Key constraint discovered during inspection:** QtWebEngine 6.12 `QWebEngineProfile` has no proxy API and Chromium proxy flags are process-wide. This directly determines the multi-account proxy design (process isolation, deferred) and is the reason a per-account proxy control must not be shipped as fake UI.

---

## 4. Recommended architecture improvements

```
whatsduo/
  core/            pure Python, no Qt import — unit-testable domain layer
    models.py            Account, AppSettings, ProxyConfig (versioned dataclasses)
    config.py            atomic 0600 JSON store, migration, XDG paths
    accounts.py          registry, safe ids, 0700 session dirs, cleanup
    capabilities.py      ProviderSpec + ProviderCapabilities (capability matrix)
    notification_history.py  policy, bounded history, focus-mode evaluation
    focus.py             quiet-hours scheduling
    permissions.py       per-account permission policy (ask/allow/deny)
    downloads.py         safe filenames and paths
    security.py          PIN verifier (PBKDF2), Secret Service adapter
  providers/
    whatsapp_web.py      first ProviderSpec; declares all restrictions explicitly
  desktop/         Qt-specific adapters (QtDBus, QtMultimedia, QtWebEngine)
    session.py           ChatSession(QWebEngineView)
    sessions.py          SessionManager: lazy creation, status, teardown
    notifications.py  D-Bus + sound + fallback + history
    session.py, sessions.py, downloads.py
    tray.py, theme.py, autostart.py, dbus_service.py, sounds.py, icons.py
  ui/              Qt Widgets only; receives a SessionManager by injection
    main_window.py, dialogs.py, lock_overlay.py, detached_window.py
  app.py           composition root
```

Design rules: **dependency inversion** (UI never imports QtWebEngine directly), **capability-driven UI** (controls are hidden/disabled when a provider lacks the capability), **atomic versioned config**, **explicit consent** for permissions and any future external AI calls, **no DOM injection**, **no new mandatory Python dependencies** (QtDBus/QtMultimedia ship with PyQt6; `notify-send`/`secret-tool` are optional system tools).

---

## 5. Feature priority matrix

| Priority | Feature | Value | Effort | Risk | Phase |
| --- | --- | --- | --- | --- | --- |
| P0 | Fix permission auto-grant, external-link allowlist, config corruption/atomicity, session teardown | Critical | S | Low | 1 |
| P0 | Versioned config + per-account settings + safe session dirs | High | M | Low | 1 |
| P0 | D-Bus native notifications with working "Open chat" action, per-account mute/sound/preview policy | High | M | Medium | 1 |
| P0 | App lock + inactivity lock + privacy mode + PBKDF2 verifier | High | M | Medium | 3 (pulled into Phase 1 security baseline) |
| P1 | Tray overhaul, close/minimize/startup preferences, theme integration, XDG autostart, `.desktop`/AppStream | High | M | Low | 1 |
| P1 | Provider capability abstraction + WhatsApp Web provider spec | High | S | Low | 1 |
| P1 | Notification history/center, focus mode + schedule, customisable in-app shortcuts | Medium | M | Low | 2 |
| P1 | Download manager, custom download dir, cache cleanup | Medium | M | Low | 2 |
| P1 | Multi-window / always-on-top / mini window | Medium | M | Medium | 2 |
| P2 | Encrypted backups, Secret Service for AI keys, telemetry policy doc | Medium | M | Medium | 3 |
| P2 | AI assistant on **user-pasted/selected** text only, explicit consent, provider config | Medium | L | High | 4 |
| P2 | Multi-messenger process isolation (enables per-account proxy) | High | L | High | 4 |
| P3 | Plugin SDK, signed packages, permissions, repository, theme marketplace | Medium | XL | High | 5 |
| — | Quick reply, global chat search, chat folders/pins/unread filter, message-content AI, voice transcription | **Not planned** | — | — | **Technically restricted** |

---

## 6. Development roadmap

| Phase | Deliverables | Exit criteria |
| --- | --- | --- |
| **1 — Foundation** (this branch) | Core domain package, config v1 migration, hardened session isolation, per-account settings/status/startup, D-Bus notifications + sounds + actions + history, tray overhaul, theme integration, XDG autostart, `.desktop`/AppStream, D-Bus app service for global-shortcut binding, permission prompts, PIN lock/privacy baseline | `pytest` green; offscreen Qt smoke test; old `accounts.json` migrates; no regression in add/switch/remove/reload/suspend |
| **2 — Productivity** | Notification centre UI, focus mode scheduling, shortcut editor, download manager + custom dir + cache cleanup, detached windows / always-on-top / mini-chat, template clipboard manager (no compose injection) | Each feature has its own test + docs; restricted features remain absent |
| **3 — Security** | Secret Service (GNOME Keyring/KDE Wallet) adapter, encrypted backup/restore with explicit passphrase, secure cache/session wipe, telemetry policy + permission audit UI | Crypto primitives tested; no plaintext secrets on disk |
| **4 — Advanced** | Consent-gated AI provider abstraction (user-pasted text only), translation/rewrite, per-account process isolation enabling true per-account proxies, second provider prototype using an official API | Explicit consent UI + disclosure; capability matrix enforced |
| **5 — Ecosystem** | Plugin framework (registration, lifecycle hooks, permission scopes, version compatibility, signed packages), SDK + example plugin, theme marketplace, full packaging + signed updates | Sandboxed plugin cannot access sessions/credentials |
| **6 — Command Center & local intelligence** | Central command registry/palette, versioned atomic state files, non-destructive workspace profiles, user-initiated observable diagnostics, bounded recovery, `/proc` performance insights, notification routing and timezone-aware schedules | Pure-domain tests, offscreen Qt integration, no DOM/JS/telemetry/TLS bypass, existing QR logins preserved |
| **7 — Local health reports** | Bounded, user-initiated JSON/Markdown reports from observable local state; standalone no-Qt CLI verifier; Command Center Health Report panel, command/shortcut/D-Bus/Preferences integration; privacy invariants and capability scan | Pure/offscreen/packaging/version tests, full suites, no network/chat/credential/telemetry, refreshed signed example release metadata |
| **8 — Local data lifecycle** | User-initiated, bounded retention policy; dry-run/apply plan; JSON/Markdown audit reports; standalone no-Qt CLI verifier; tenth Command Center tab, command/shortcut/D-Bus/Preferences integration; additive settings and config schema v2 | Pure/offscreen/packaging/version tests, full suites, no network/telemetry/session-data deletion, refreshed signed example release metadata |
| **9 — Local session isolation & profile integrity** | User-initiated, bounded read-only profile-directory/permission/symlink/shared-path/state-file/quarantine audit; JSON/Markdown reports; standalone no-Qt CLI; explicit directory-permission normalisation only; eleventh Command Center tab, command/shortcut/D-Bus/Preferences integration; additive settings and config schema v2 | Pure/offscreen/packaging/version tests, full suites, no network/telemetry/session-content access, quarantine/orphan preservation, refreshed signed example release metadata |
| **10 — Local configuration & state conformance** | User-initiated, bounded configuration-shape/settings/shortcut/state-schema/file-mode/quarantine/backup-metadata audit; JSON/Markdown reports; standalone no-Qt CLI; explicit known-file permission normalisation only; twelfth Command Center tab, command/shortcut/D-Bus/Preferences integration; additive settings and config schema v2 | Pure/offscreen/packaging/version tests, full suites, no network/telemetry/session-content/backup-plaintext access, quarantine/backup preservation, refreshed signed example release metadata |

**Implementation status (2026-12-11):** Phase 1 shipped as v1.7.0. Most Phase 2
items — notification centre, focus scheduling, shortcut editor, download
manager/custom directory/cache cleanup, detached/mini/always-on-top windows —
were already delivered in Phase 1 and are not duplicated. Phase 2 (v1.8.0)
adds the remaining clipboard-only template manager, local *account-level*
reminders, capability-gated in-page find, richer notification-history filtering
and matching D-Bus actions; see `docs/PHASE2_IMPLEMENTATION.md`. Phase 3
(v1.9.0) adds encrypted configuration backups, best-effort secure cache/
session wipe, a permission audit and an explicit telemetry policy; the Secret
Service adapter was already delivered in Phase 1 and is not duplicated. See
`docs/PHASE3_IMPLEMENTATION.md`. Phase 4a (v1.10.0) implements consent-gated
AI text tools with a separate capability matrix, exact per-request disclosure
and Secret Service–stored API keys; see `docs/PHASE4_IMPLEMENTATION.md`.
Phase 4b (v1.11.0) implements an opt-in one-process-per-account workspace
with real per-account proxies, capability negotiation and a Matrix
official-API prototype (token verification and joined-room-ID listing only);
see `docs/PHASE4B_IMPLEMENTATION.md`. Phase 5a (v1.12.0) implements a signed
declarative plugin/theme ecosystem, capability-gated local manager/UI,
user-initiated signature-verified update checks, D-Bus activation and a
packaging validation harness; see `docs/PHASE5_IMPLEMENTATION.md`. Phase 6
(v1.13.0) implements the Command Center and `Ctrl+K` palette, versioned local
state, non-destructive workspace profiles, observable network diagnostics,
bounded session recovery, local performance insights, priority notification
routing and timezone-aware schedules; see `docs/PHASE6_IMPLEMENTATION.md`.
Phase 7 (v1.14.0) implements local, user-initiated JSON and Markdown health
reports, a standalone no-Qt verifier, a nine-tab Command Center Health Report
panel, command/shortcut/D-Bus/Preferences integration, a static capability
scan and strict privacy invariants; see `docs/PHASE7_IMPLEMENTATION.md`.
Phase 8 (v1.15.0) implements local, user-initiated data lifecycle and bounded
history retention controls, a dry-run/apply audit plan, a tenth Command Center
Data Lifecycle tab, a standalone no-Qt CLI, JSON/Markdown reports, additive
settings and strict privacy invariants; see
`docs/PHASE8_IMPLEMENTATION.md`. Phase 9 (v1.16.0) implements local,
user-initiated session isolation and profile integrity audits, bounded
read-only directory metadata inspection, explicit directory-permission
normalisation, an eleventh Command Center Session Integrity tab, a standalone
no-Qt CLI, JSON/Markdown reports, additive settings and strict privacy
invariants; see `docs/PHASE9_IMPLEMENTATION.md`. Phase 10 (v1.17.0)
implements local, user-initiated configuration and state conformance audits,
bounded configuration-shape/settings/shortcut/state-schema/file-mode/
quarantine/backup-metadata inspection, explicit known-file permission
normalisation, a twelfth Command Center Config Conformance tab, a standalone
no-Qt CLI, JSON/Markdown reports, additive settings and strict privacy
invariants; see `docs/PHASE10_IMPLEMENTATION.md`. A subsequent Phase 1–10 gap
audit closed remaining stale signal-lifetime and Qt API-shadowing gaps and
refreshed ADR/documentation references; see
`docs/UI_LIFETIME_AND_LAYOUT_FIX.md` and `docs/PHASE1_10_GAP_AUDIT.md`.
Phase 5b remains future work: OS-confined executable plugins, a network
marketplace, signed production binaries/releases and automatic updates.

---

## 7. Database and configuration changes

**No SQL database is needed for Phase 1.** The data volume is tiny (account metadata, settings, bounded notification history). Introducing SQLite would add a dependency and write amplification for no benefit. Decision: **single versioned JSON document**, atomic replace, `0600`.

```jsonc
{
  "schema_version": 1,
  "settings": {
    "theme": "system",                 // system | light | dark
    "close_to_tray": true,
    "minimize_to_tray": false,
    "start_minimized": false,
    "launch_at_startup": false,
    "idle_suspend_minutes": 15,
    "http_cache_mb": 40,
    "download_dir": "~/Downloads",
    "ask_before_download": false,
    "notification_history_limit": 200,
    "focus_mode": false,
    "focus_schedule": {"enabled": false, "start": "22:00", "end": "07:00", "days": [0,1,2,3,4,5,6]},
    "lock_enabled": false,
    "lock_timeout_minutes": 0,
    "privacy_mode": false,
    "hide_notification_previews": false,
    "global_proxy": {"type": "none", "host": "", "port": 0},  // process-wide, applied at startup
    "shortcuts": {"switch_next": "Alt+Right", ...},
    "telemetry_enabled": false
  },
  "pin": {"salt": "<hex>", "hash": "<hex>", "iterations": 600000},  // verifier only, never a plaintext PIN
  "accounts": [
    {
      "id": "acc-<uuid4>",
      "name": "Personal",
      "provider": "whatsapp_web",
      "load_on_startup": true,
      "notifications_enabled": true,
      "notification_sound": "",
      "hide_previews": false,
      "permission_policy": {"MediaAudioCapture": "ask"},
      "proxy": null                    // RESERVED; inert until Phase 4 process isolation
    }
  ],
  "notification_history": [ {"account_id": "...", "title": "...", "body": "...", "ts": 0, "read": false} ]
}
```

**Phase 4a update:** config stays at schema `v2`. Four bounded, non-secret AI
preferences are added to `settings`: `ai_provider`, `ai_endpoint`, `ai_model`
and `ai_target_language`. They are additive and default to the offline local
provider. No API key, prompt, result or AI history is written to `config.json`
or to an encrypted backup; external provider keys go only to the freedesktop
Secret Service. The default shortcut map gains `ai_tools`. No database or new
runtime dependency is introduced.

**Phase 4b update:** config still stays at schema `v2`. Additive bounded,
non-secret settings are `process_isolation_enabled` (default `False`) and
`matrix_homeserver` (default empty). The previously reserved `Account.proxy`
becomes editable only in the opt-in isolated workspace; it contains type,
host and port only. The default shortcut map gains `process_workspace`.
Worker profiles live in `<data>/isolated/<safe-account-id>/` and are wiped
alongside default profiles. No Matrix token, proxy password, cookie or chat
content is written to JSON or an encrypted backup; no new dependency is
introduced.

**Phase 2 update:** `schema_version` becomes `2` and two optional bounded arrays
are added: `templates` (`id`, `title`, `body`, `created_ts`) and `reminders`
(`id`, `account_id`, `title`, `due_ts`, `note`, `repeat_minutes`, `done`,
`last_fired`). Migration from schema v1 is additive; v1 files continue to load
with empty arrays. Both arrays are validated and trimmed in place by
`ConfigStore.save()`. No database or new dependency is introduced.

**Filesystem layout:** `$XDG_DATA_HOME/WhatsDuo/` (`0700`) → `config.json` (`0600`), `<account-id>/` (`0700`, Chromium profile — deliberately the same layout as v1.6.2 so existing QR logins survive), `<account-id>/cache/` (`0700`), `isolated/<account-id>/` (`0700`, opt-in worker profile with separate QR login), `backups/` (future). Phase 6 adds bounded `workspaces.json`, `command-usage.json`, `notification-routing.json`, `workspace-schedules.json`, `session-recovery.json`, `network-diagnostics.json` and `performance-history.json` beside `config.json`, with sibling `*.corrupt-*` quarantine files; each is versioned, atomically replaced and `0600`. `$XDG_CONFIG_HOME/autostart/org.whatsduo.WhatsDuo.desktop` for autostart. Migration: legacy `accounts.json` (bare list of `{id,name}`) → the current schema (v2) with defaults, preserving profile directory names so existing logins survive.

---

## 8. Security assessment

| Risk | Severity | Mitigation in Phase 1 | Residual risk |
| --- | --- | --- | --- |
| Auto-granted camera/mic/clipboard permissions | **Critical** | Per-account consent dialog with remember decision; default `ask` | User can still choose "allow" |
| Session cookies readable at rest | **High** | `0700` profile dirs, app lock, documented limitation, explicit "clear session" action | Filesystem-level attacker with same UID; requires fscrypt/gocryptfs or a Secret-Service-backed OS keyring for full protection — documented, not claimed |
| Config leak / corruption | **Medium** | `0600` + atomic replace + fsync + schema migration + backup-on-corruption | None known |
| Message previews in notifications / shell args | **Medium** | Per-account + global preview redaction; D-Bus delivery instead of `notify-send` argv | In-page notification content still rendered by WhatsApp Web itself |
| No app lock / shoulder surfing | **Medium** | PIN verifier (PBKDF2-HMAC-SHA256, 600k), inactivity timer, privacy overlay | PIN is a local UI lock, not disk encryption |
| External-link spoofing | **Medium** | Exact-host allowlist (`web.whatsapp.com` and required WhatsApp domains) | WhatsApp-controlled redirects |
| Notification action abuse | **Low** | Only actions exposed are `Open chat` (mapped to the official `QWebEngineNotification.click()`) and `Open notification centre` | None |
| AI text / future plugin exfiltration | **High (future)** | Phase 4a AI: per-request consent bound to exact text/provider disclosure, separate capability matrix, exact request-body preview, Secret Service keys, no chat/profile/cookie access. Phase 5a: signed declarative packages only, per-permission consent, SHA-256/signature re-verification, plain-text panels, integer-only notification hook, bounded hex tokens, no plugin code | External AI provider retention is outside app control; executable-plugin SDK requires OS-level confinement and is not implemented |
| Telemetry | **Low** | `telemetry_enabled: false`, no automatic network calls except WhatsApp Web + user-initiated link; optional external AI requires per-request consent | User may consent to external AI |
| Per-account proxy / worker IPC | **Medium** | Worker flags are built from validated non-secret host/port values; separate profile dirs; bounded typed JSON IPC; versioned capability handshake; workers stopped before wipe/quit | Worker windows are separate; a parent crash can leave a worker until its stdin closes; live QtWebEngine proxy routing needs desktop validation |
| Official-API bearer token | **Medium** | Bare HTTPS origin (Matrix: user-supplied; WhatsApp Business: fixed `graph.facebook.com`), Secret Service storage, Authorization header only, 10s timeout, 1 MiB cap, sanitised errors (HTTP status + numeric code/type, free-text message discarded), resource-id allowlist before any path is built, redirect-off-origin refusal, **no message endpoints** — the Business provider is source-proven GET-only and refuses `/{id}/messages` | Third-party API retention is outside app control; neither provider is a full client, neither can read message content, and the Business API has not been exercised against the live Meta endpoint |
| Untrusted signed package / release manifest | **High (future)** | Ed25519 trusted-key verification, canonical signed manifests, exact SHA-256 content binding, bounded ZIP/JSON parsing, app/API version checks, permission allowlist and fail-closed re-verification; update notes/links appear only after verification | Bundled trust anchors are development keys with discarded private halves; production key rotation and signed-binary verification are not implemented |

**Phase 3 update:** encrypted backups use AES-256-GCM with a PBKDF2-derived key
and an explicit passphrase that is never stored; the backup header is bound to
the ciphertext as AEAD associated data. Secure wipe overwrites app-managed
profile/cache files after QtWebEngine teardown, but is explicitly documented as
best effort on SSD/CoW/snapshot filesystems. A permission audit exposes and can
revoke remembered web-feature decisions. Telemetry remains hard-disabled. These
controls do **not** encrypt live Chromium profile data or create a WhatsApp chat
backup.

**Phase 4a update:** optional external AI is the first deliberate third-party
request path, and only after an explicit per-request consent that is bound to
the exact pasted text, operation, endpoint, model and provider disclosure. No
message content is read from WhatsApp Web; the offline provider makes no
network request; API keys are never persisted in the config or a backup; and a
SOCKS5 proxy disables the external provider rather than silently bypassing it.
Telemetry remains hard-disabled. Phase 4b adds opt-in per-account worker
processes with bounded IPC and an official-API Matrix prototype; neither reads
WhatsApp chat content. Phase 5a adds Ed25519-signed declarative packages,
explicit per-permission consent, re-verification before use, `0600`/`0700`
plugin storage, count-only notification hooks and read-only plain-text panels.
Packages never receive web views, profiles, cookies, session paths, credentials
or chat content. Update manifests are fetched only after **Check now** and are
verified before any metadata is shown; no automatic download/install exists.
Executable-plugin isolation, a marketplace and automatic updates remain Phase
5b. Phase 6 keeps TLS verification on for user-initiated diagnostics, reports
only observable OS/QtWebEngine/app state, never injects JavaScript or reads
WhatsApp DOM/chat/auth state, redacts suppressed notification summaries,
attributes `/proc` renderers only from safe `acc-…` tokens and reports
unassigned renderers separately. Schedules/routing are local and user-controlled;
no telemetry, cloud sync, device identifier or credential is added.

**Non-goals:** no bypass of WhatsApp authentication, no decryption of E2EE content, no DOM scraping, no unofficial API clients, no storage of WhatsApp credentials by the application.

---

## 9. Performance optimisation plan

1. **Startup:** construct `QWebEngineProfile`/`QWebEngineView` only when an account is first shown or marked `load_on_startup`; keep account metadata in the lightweight domain layer. Remove `--process-per-site` (it conflicts with per-profile isolation); keep a bounded renderer limit only if telemetry shows a benefit.
2. **Memory:** configurable idle suspension (default 15 min), cache budget per profile, `clearHttpCache()` on suspend, explicit "Free RAM" action that also reports what it did without a modal dialog; never keep more than N fully loaded sessions (configurable).
3. **CPU/background:** no polling for connection state; use `loadStarted`/`loadFinished`/`urlChanged` signals; single notification timer; bounded notification history.
4. **Notifications:** D-Bus `replaces_id` grouping per account instead of spawning a process per message; action callbacks via signals; no `Popen` in the hot path.
5. **Downloads:** stream through QtWebEngine, deduplicate filenames, cap concurrent downloads, expose progress via signals.
6. **Reliability:** atomic config writes, corrupt-config recovery, ordered session teardown before directory deletion, D-Bus `Show` recovery path when the tray is unavailable, single-instance guard via D-Bus.
7. **Measurement:** add optional `WHATSDUO_PROFILE=1` startup timing logs; document manual RAM measurement with `smem`/`ps`; no always-on profiling.

---

## 10. Testing strategy

| Layer | Method | What is verified |
| --- | --- | --- |
| Domain (`core/`) | `pytest`, pure Python, no display | schema migration, atomicity, `0600`/`0700`, validation, path-traversal rejection, account CRUD, capability matrix, focus schedule (including overnight windows), permission policy, notification history bounding/redaction, PIN hash/verify, filename sanitisation |
| Desktop adapters | `pytest` with `QT_QPA_PLATFORM=minimal` and fake/injected session objects | notification payload construction, action routing, tray menu actions, theme switching, autostart file contents, D-Bus service method registration, shortcut binding |
| UI | Offscreen Qt smoke test with an injected fake `SessionManager` | window construction, account switching, add/remove, settings persistence, lock/unlock, no crash on empty account list |
| Packaging | Static validation tests + `./scripts/validate-packages.sh` | `.desktop` keys, AppStream XML well-formedness, DEB control fields, version single-sourcing, signed examples, D-Bus activation, Python/shell/YAML/RPM syntax and DEB contents |
| Manual (documented for maintainers, requires a real desktop) | Checklist in `docs/TESTING.md` | QR pairing per account, X11 + Wayland, GNOME + KDE, tray without indicator, notification actions, sound, light/dark switching, autostart, permissions prompt, downloads, lock after idle, crash recovery |
| Regression | Legacy `accounts.json` fixture | existing logins survive migration; profile directory names unchanged |

**Explicitly not testable in this sandbox:** actual WhatsApp Web rendering/QR pairing, real D-Bus notification daemon, audio output, system tray, Wayland/X11 compositor behaviour. These are covered by the manual checklist and must be run by a maintainer on a desktop before release.
