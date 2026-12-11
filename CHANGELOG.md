# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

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
