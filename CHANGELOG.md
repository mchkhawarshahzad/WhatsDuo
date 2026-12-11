# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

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
