# Phase 1 implementation report

Implemented on branch `arena/6c173adf-whatsduo` after the assessment in
`docs/ASSESSMENT.md`. The work was split into five independently testable
sub-phases; each has its own unit tests and can be reviewed/reverted alone.

| Sub-phase | Content | Tests |
| --- | --- | --- |
| 1a | Pure-Python domain layer (models, config, accounts, capabilities, focus, notifications, permissions, security, downloads) | `tests/test_models.py`, `test_config.py`, `test_accounts.py`, `test_focus.py`, `test_notifications.py`, `test_security.py`, `test_downloads.py`, `test_capabilities.py` |
| 1b | Desktop adapters (D-Bus notifications, sounds, tray, theme, autostart, D-Bus app service, downloads) | `tests/test_desktop.py`, `test_packaging.py` |
| 1c | QtWebEngine session layer (isolated profiles, load status, consent, downloads, teardown, lazy manager) | compile check + manual checklist §3/§4/§7 |
| 1d | UI (main window, dialogs, notification centre, lock, detached windows) | `tests/test_ui_smoke.py` |
| 1e | Packaging, CI, documentation | `tests/test_packaging.py`, `compileall` |

## Feature-by-feature deliverables

### 1. Modular architecture / no rewrite of working code

* **Files:** `whatsduo/` package (`core/`, `desktop/`, `ui/`, `providers/`,
  `app.py`, `__main__.py`), `whatsduo.py` compatibility launcher,
  `pyproject.toml`.
* **Details:** three layers, constructor injection, composition root,
  `python -m whatsduo` and `python whatsduo.py` both work. The legacy Windows
  script is **untouched** (no Windows test environment here); converging it is
  a follow-up.
* **Dependencies:** none new.
* **Tests:** UI smoke test with fake sessions; `compileall`.
* **Limitations:** Windows build still uses the duplicated legacy script.
* **Docs:** `docs/ARCHITECTURE.md` ADR-1.

### 2. Versioned config, migration, atomic writes

* **Files:** `whatsduo/core/models.py`, `core/config.py`.
* **Details:** `schema_version: 1`, atomic `mkstemp`+`fsync`+`os.replace`,
  `0600` file / `0700` dirs, quarantine of corrupt files, automatic migration
  of v1.6.2 `accounts.json`, bounded write-through notification history.
* **Dependencies:** standard library only.
* **Tests:** `test_config.py` (6 tests), `test_models.py`.
* **Limitations:** no forward-compatibility for future schema versions yet;
  unknown keys are ignored.
* **Docs:** `docs/ARCHITECTURE.md` ADR-2/3, `docs/USER_GUIDE.md`.

### 3. Hardened multi-account management & session isolation

* **Files:** `core/accounts.py`, `desktop/session.py`, `desktop/sessions.py`,
  `ui/main_window.py`, `ui/dialogs.py` (`AccountDialog`).
* **Details:** UUID account ids validated against a strict regex; per-account
  `QWebEngineProfile` in `0700` directories; lazy creation; switching without
  restart; per-account load-on-startup, notifications, sound, preview policy,
  accent colour and permission policy; removal teardown ordered as
  disconnect → unload → `deleteLater()` → delayed directory purge.
* **Dependencies:** none new.
* **Tests:** `test_accounts.py`, `test_capabilities.py`, UI smoke test.
* **Limitations:** connection status reflects **page load state only**;
  per-account proxy is impossible in-process (ADR-8); Chromium profiles are
  not encrypted (ADR-10).
* **Docs:** `docs/USER_GUIDE.md`, `docs/RESTRICTIONS.md`.

### 4. Native notifications, actions, sounds, history, focus mode

* **Files:** `desktop/notifications.py`, `desktop/sounds.py`,
  `core/notification_history.py`, `core/focus.py`,
  `ui/dialogs.py` (`NotificationCenterDialog`).
* **Details:** QtDBus `org.freedesktop.Notifications` with `replaces_id`
  grouping, `ActionInvoked` → official `QWebEngineNotification.click()` +
  account focus; fallback `notify-send` via `QProcess.startDetached` → tray
  bubble; `QSoundEffect` with system-player fallback; per-account mute,
  preview redaction, bounded history, manual focus + scheduled quiet hours
  including overnight windows.
* **Dependencies:** `PyQt6.QtDBus`, `PyQt6.QtMultimedia` (both ship with
  PyQt6); optional `notify-send` and a system audio player.
* **Tests:** `test_notifications.py`, `test_focus.py`, `test_desktop.py`
  (sound player with missing file).
* **Limitations:** quick reply is impossible; inline-reply D-Bus extensions
  are nonstandard; GNOME/KDE action button labels vary; no notification daemon
  means no actions (fallback shows text only).
* **Docs:** `docs/RESTRICTIONS.md`, `docs/USER_GUIDE.md`.

### 5. System tray, window behaviour, autostart, themes, desktop metadata

* **Files:** `desktop/tray.py`, `desktop/theme.py`, `desktop/autostart.py`,
  `desktop/icons.py`, `packaging/org.whatsduo.WhatsDuo.desktop`,
  `packaging/org.whatsduo.WhatsDuo.appdata.xml`.
* **Details:** availability check, account switch menu, focus toggle, lock,
  notification centre, quit; configurable close-to-tray / minimise-to-tray /
  start-hidden; explicit Quit action when no tray exists; XDG autostart file
  written/removed on user request (no silent first-run registration);
  `system`/`light`/`dark` themes via `QStyleHints.colorSchemeChanged`; proper
  `.desktop` + AppStream metadata and icon lookup.
* **Dependencies:** none new.
* **Tests:** `test_desktop.py`, `test_packaging.py`, UI smoke test.
* **Limitations:** GNOME needs an AppIndicator/StatusNotifierItem extension
  for a tray icon; X11/Wayland behaviour must be verified manually.
* **Docs:** `docs/USER_GUIDE.md`, `docs/TESTING.md` §8/§9/§10.

### 6. D-Bus integration and global-shortcut binding

* **Files:** `desktop/dbus_service.py`, `app.py`.
* **Details:** registers `org.whatsduo.WhatsDuo` with `Show`, `Hide`,
  `SwitchAccount(int)`, `SwitchTo(string)`, `ToggleFocusMode`,
  `OpenNotifications`, `Quit`; second launch delegates to the running
  instance instead of starting a duplicate.
* **Dependencies:** `PyQt6.QtDBus` (in the PyQt6 wheel).
* **Tests:** `test_desktop.py` verifies graceful behaviour with no session bus.
* **Limitations:** true global key grabs are impossible on Wayland; the user
  must bind a DE shortcut to a `gdbus call`.
* **Docs:** `docs/USER_GUIDE.md` ("System-wide shortcuts").

### 7. Security baseline

* **Files:** `core/security.py`, `core/permissions.py`,
  `ui/lock_overlay.py`, `ui/dialogs.py` (Security tab), `ui/main_window.py`.
* **Details:** PBKDF2-HMAC-SHA256 PIN verifier (600k iterations) with
  constant-time comparison, no plaintext PIN; inactivity lock; privacy mode
  that hides the chat widget; preview redaction; explicit per-feature
  permission consent with remembered per-account decisions; Secret Service
  adapter via `secret-tool` with no plaintext fallback; cache/cookie clearing;
  telemetry hard-disabled; exact host allowlist for external links; removal of
  the dead `__WHATSDUO_NOTIFY__` JS-console hook.
* **Dependencies:** `secret-tool` optional; no crypto package needed.
* **Tests:** `test_security.py`, `test_permissions` (in `test_models.py`),
  `test_capabilities.py`, UI smoke test (lock/unlock, privacy).
* **Limitations:** **QtWebEngine session storage is not encrypted**; the PIN
  is a UI lock, not disk encryption. Encrypted backups, Secret Service use for
  AI keys and a permission audit UI are Phase 3.
* **Docs:** `docs/ARCHITECTURE.md` ADR-10, `docs/RESTRICTIONS.md`.

### 8. Productivity subset (real controls only)

* **Files:** `desktop/downloads.py`, `core/downloads.py`,
  `ui/dialogs.py` (`DownloadsDialog`), `ui/detached_window.py`,
  `ui/main_window.py`, `core/focus.py`.
* **Details:** notification centre, focus mode + schedule, customisable in-app
  shortcuts (`QKeySequenceEdit`), download manager with progress/cancel/pause,
  custom download directory with sanitised non-clobbering filenames,
  multi-window detach + mini always-on-top window, cache cleanup and idle
  suspension.
* **Dependencies:** none new.
* **Tests:** `test_downloads.py`, `test_focus.py`, UI smoke test (detached
  window, shortcuts).
* **Limitations:** no global chat search, folders, pins, unread filter,
  templates-in-compose, reminders or AI — all technically restricted (see
  `docs/RESTRICTIONS.md`).
* **Docs:** `docs/USER_GUIDE.md`, `docs/RESTRICTIONS.md`.

### 9. Provider abstraction (foundation for multi-messenger)

* **Files:** `core/capabilities.py`, `providers/whatsapp_web.py`.
* **Details:** `ProviderSpec` + explicit capability matrix; exact/suffix-safe
  host allowlist; restrictions documented as data; `get_provider()` falls back
  safely for unknown ids.
* **Dependencies:** none.
* **Tests:** `test_capabilities.py`.
* **Limitations:** only WhatsApp Web is implemented; no plugin framework yet
  (Phase 5 design sketch in `docs/ARCHITECTURE.md`).
* **Docs:** `docs/ARCHITECTURE.md` ADR-4, `docs/RESTRICTIONS.md`.

### 10. Packaging, CI, changelog

* **Files:** `pyproject.toml`, `requirements*.txt`, `scripts/build-deb.sh`,
  `packaging/` (DEB control, Flatpak, Snap, RPM spec, PKGBUILD, AppImage
  script), `.github/workflows/test.yml`, `CHANGELOG.md`, `README.md`.
* **Details:** single-sourced version `1.7.0` at release, console entry point, DEB build
  script verified with `dpkg-deb`, AppStream metadata, Linux CI running the
  test suite and `compileall`.
* **Dependencies:** `dpkg-deb` (build-time), `pytest` (dev).
* **Tests:** `test_packaging.py` validates metadata; `bash -n` on scripts.
* **Limitations:** **only the DEB script and metadata have been validated in
  this sandbox.** Flatpak/Snap/RPM/Arch/AppImage recipes and release signing,
  automatic updates and a plugin repository are starting points for Phase 5 —
  they are explicitly marked untested and must not be advertised as ready.
* **Docs:** `docs/USER_GUIDE.md`, `docs/TESTING.md` §18.

## Regression notes (v1.6.2 bugs fixed)

B1 (partial: Linux fork eliminated; Windows fork retained), B2, B3, B4, B5,
B6, B7, B8 (mitigated: Ctrl shortcuts no longer stolen from the web page),
B9, B10, B11, B12, B13, B14, B15 (Linux autostart now real; DEB script now
real), B16 (Windows script unchanged — still needs fixing), B17, B18.

## What was deliberately NOT built

Fake/nonfunctional UI, DOM injection, unofficial WhatsApp APIs, quick reply,
global chat search, chat folders/pins, unread filters, compose-box template
insertion, message-content AI/translation/transcription, per-account proxies
in a single process, KDE Connect controls, encrypted Chromium profiles, and
a plugin system with unrestricted session access.
