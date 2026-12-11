# Phase 3 implementation report

Implemented on branch `arena/4633c256-whatsduo` after Phase 2 was merged into
`main` as `39531e0` (v1.8.0). This is a small, independently testable security
increment — **not** a rewrite.

## Scope decision

The original Phase 3 roadmap in `docs/ASSESSMENT.md` listed:

| Roadmap item | Status before this phase | Action here |
| --- | --- | --- |
| Secret Service (GNOME Keyring / KDE Wallet) adapter | Already implemented in Phase 1 (`core/security.py`, `PreferencesDialog`) | **Not duplicated**; surfaced in the new security centre and documented |
| Encrypted backup/restore with explicit passphrase | Absent | Implemented |
| Secure cache/session wipe | Only standard QtWebEngine cache/cookie clearing existed | Implemented as a separate, honest best-effort action |
| Telemetry policy | Hard-disabled in `AppSettings`, mentioned in About/README | Surfaced as an explicit, non-configurable policy in a dedicated view |
| Permission audit UI | Per-account combos only in `AccountDialog` | Implemented as a cross-account audit with revoke controls |

**Version:** 1.9.0. **Config schema:** still v2; no migration needed.
**Dependencies introduced:** one — `cryptography>=42` for a vetted AES-256-GCM
implementation. No DOM injection, unofficial API, telemetry, external AI or
plaintext credential storage was added.

| Slice | Content | Tests |
| --- | --- | --- |
| 3a | Pure-Python `core/backup.py`, `core/secure_wipe.py`, `AppConfig.replace_from()` | `tests/test_backup.py`, `tests/test_secure_wipe.py`, `tests/test_models.py` |
| 3b | `SessionManager.secure_clear_all_data()`, `AccountRegistry.purge_session_dir(secure=True)`, D-Bus `OpenSecurity()` | `tests/test_session_adapter.py`, `tests/test_accounts.py`, `tests/test_desktop.py` |
| 3c | `ui/security_dialog.py`, `MainWindow` backup/restore/wipe/reset plumbing, sidebar + shortcut | `tests/test_ui_smoke.py` |
| 3d | Version/dependency metadata, AppStream/RPM changelog, ADR-15/16/17, user guide, testing checklist, this report | `tests/test_packaging.py`, `compileall`, `bash -n`, DEB build |

---

## 1. Encrypted configuration backups

* **Files created/modified:** `whatsduo/core/backup.py`,
  `whatsduo/core/models.py` (`AppConfig.replace_from`), `whatsduo/app.py`,
  `whatsduo/ui/security_dialog.py`, `whatsduo/ui/main_window.py`,
  `tests/test_backup.py`, `tests/test_models.py`, `tests/test_ui_smoke.py`,
  `requirements.txt`, `pyproject.toml`, all packaging dependency recipes,
  `.github/workflows/test.yml`.
* **Technical details:** binary format `MAGIC | uint16 version | uint32 header
  length | JSON header | AES-256-GCM ciphertext`. The key is
  PBKDF2-HMAC-SHA256 (600,000 iterations, random 16-byte salt, 32-byte output)
  derived from an explicit passphrase of at least 12 characters; the nonce is
  random 12 bytes. The entire prefix through the header is AEAD associated
  data, so changing KDF parameters, app id, timestamps or schema metadata
  invalidates the tag. Files are written atomically with `0600` permissions.
  The payload is `AppConfig.to_dict()` plus metadata — accounts, settings,
  templates, local reminders, bounded notification history and the PBKDF2 PIN
  verifier. `inspect_backup()` reads non-sensitive header metadata without a
  passphrase. `read_backup()` validates format/app id/schema version before
  decrypting, then returns a fresh `AppConfig`.
* **Restore integration:** `MainWindow.restore_backup()` calls
  `AppConfig.replace_from()` to mutate the live settings object and record
  lists in place. This preserves references held by `NotificationHistory`,
  `TemplateStore`, `ReminderStore`, `ReminderScheduler`, `AccountRegistry`,
  `ThemeManager` and the UI. It then saves, resets detached/session widgets,
  rebuilds accounts and reapplies theme/privacy state. QR logins are not
  restored because Chromium profile directories are deliberately excluded.
* **Dependencies:** `cryptography>=42` (new); declared in `requirements.txt`,
  `pyproject.toml`, DEB, RPM, Arch, Snap, Flatpak and CI. AppImage uses
  `requirements.txt`.
* **Tests:** round-trip equality; `0600` atomic file; no plaintext account,
  template, reminder, history or passphrase bytes in the file; header
  inspection; wrong passphrase; tampered header and ciphertext; truncated,
  wrong-magic and future-schema files; short passphrase and unsafe targets;
  in-place restore preserving object/list identity; MainWindow backup → mutate
  → restore → persist flow.
* **Known limitations:** backups are configuration only, not WhatsApp chat
  backups and not QR-session backups. Losing the passphrase makes the file
  unrecoverable. Python strings are immutable, so the passphrase cannot be
  reliably zeroised in memory. Backups created by a future schema version are
  rejected rather than partially interpreted.
* **Docs:** `docs/ARCHITECTURE.md` ADR-15, `docs/RESTRICTIONS.md`,
  `docs/USER_GUIDE.md` §Security & backup, `docs/TESTING.md` items 24–25,
  `CHANGELOG.md`.

## 2. Best-effort secure cache/session wipe

* **Files created/modified:** `whatsduo/core/secure_wipe.py`,
  `whatsduo/core/accounts.py`, `whatsduo/desktop/sessions.py`,
  `whatsduo/ui/security_dialog.py`, `whatsduo/ui/main_window.py`,
  `tests/test_secure_wipe.py`, `tests/test_accounts.py`,
  `tests/test_session_adapter.py`, `tests/test_ui_smoke.py`.
* **Technical details:** `secure_delete_tree()` accepts only a direct child
  directory of the data root, refuses symlinks and path traversal, never
  follows symlinked directories, skips special files, and overwrites regular
  files up to a 64 MiB cap with `os.urandom()` before `fsync` and unlink. It
  returns a bounded `WipeReport` (files, overwritten, skipped, symlinks,
  special files, directories, bytes and errors). `SessionManager` first calls
  QtWebEngine's `clearHttpCache()` / `deleteAllCookies()`, releases every view,
  processes `DeferredDelete` events, then wipes each profile directory and
  saves config to recreate `0700` directories. `MainWindow` closes detached
  windows, clears its stack widget map and rebuilds sessions lazily.
  `AccountRegistry.purge_session_dir(secure=True)` uses the same helper.
* **Dependencies:** none new; standard library + existing Qt lifecycle APIs.
* **Tests:** overwrite changes file content; nested files/directories and
  symlink files; large-file skip; FIFO/special file; missing target; symlink
  and outside-root refusal; registry secure purge; `SessionManager` ordered
  wipe/report/directory recreation; `MainWindow` fake-session wipe report and
  status.
* **Known limitations:** **best effort only**. SSD wear levelling, journaling,
  copy-on-write filesystems (btrfs/ZFS) and snapshots can retain old blocks;
  full-disk encryption remains the real mitigation. Files above the size cap
  are unlinked without overwriting. The action signs the user out of every
  account and requires QR pairing again.
* **Docs:** `docs/ARCHITECTURE.md` ADR-16, `docs/RESTRICTIONS.md`,
  `docs/USER_GUIDE.md` §Security & backup, `docs/TESTING.md` item 26,
  `CHANGELOG.md`.

## 3. Security & backup centre, permission audit, telemetry policy

* **Files created/modified:** `whatsduo/ui/security_dialog.py`,
  `whatsduo/ui/main_window.py`, `whatsduo/ui/dialogs.py`,
  `whatsduo/desktop/dbus_service.py`, `whatsduo/app.py`,
  `whatsduo/core/models.py` (`default_shortcuts`), `tests/test_ui_smoke.py`,
  `tests/test_desktop.py`, `tests/test_models.py`, `docs/USER_GUIDE.md`.
* **Technical details:** `SecurityDialog` has two tabs. Backup & restore offers
  real create/restore/secure-wipe buttons with `QFileDialog`, a
  `PassphraseDialog` (confirmation on export, minimum 12 characters, optional
  show/hide), overwrite confirmation, restore warning, `inspect_backup()`
  metadata display, and a wipe report. Privacy & permissions shows the fixed
  telemetry policy (disabled, not configurable, no fake toggle), Secret Service
  availability and the PBKDF2 PIN policy, plus a `QTableWidget` audit of
  remembered non-default `allow`/`deny` QtWebEngine feature decisions with
  per-row combos, revoke-selected, revoke-all and apply controls that persist
  through `ConfigStore.save()`. Sidebar button + `Ctrl+Shift+B` +
  D-Bus `OpenSecurity()` open the centre. Preferences → Security points to it
  instead of duplicating controls.
* **Dependencies:** none new.
* **Tests:** passphrase length/mismatch/acceptance; audit table population,
  change, revoke-all and persistence callback; file-flow monkeypatch test for
  create/restore/wipe callbacks and status text; MainWindow backup/restore/wipe
  integration; new shortcut key; D-Bus metaObject signature.
* **Known limitations:** the audit covers QtWebEngine web-feature permissions,
  not WhatsApp chat permissions. Secret Service availability is reported, not
  emulated; there is still no plaintext fallback. Real GNOME/KDE keyring
  behaviour needs the manual checklist.
* **Docs:** `docs/ARCHITECTURE.md` ADR-17, `docs/USER_GUIDE.md` §Security &
  backup / §Keyboard shortcuts / §System-wide shortcuts, `docs/TESTING.md`
  items 27–28, `CHANGELOG.md`.

## 4. Version, packaging and documentation

* **Files created/modified:** `whatsduo/__init__.py`, `pyproject.toml`,
  `requirements.txt`, `.github/workflows/test.yml`, `README.md`,
  `CHANGELOG.md`, `docs/ASSESSMENT.md`, `docs/ARCHITECTURE.md`,
  `docs/RESTRICTIONS.md`, `docs/USER_GUIDE.md`, `docs/TESTING.md`,
  `docs/PHASE2_IMPLEMENTATION.md`, `docs/PHASE3_IMPLEMENTATION.md`,
  `packaging/deb/DEBIAN/control`, `packaging/whatsduo.spec`,
  `packaging/PKGBUILD`, `packaging/snapcraft.yaml`,
  `packaging/org.whatsduo.WhatsDuo.yml`,
  `packaging/AppImage/build-appimage.sh`,
  `packaging/org.whatsduo.WhatsDuo.appdata.xml`, `tests/test_packaging.py`.
* **Technical details:** version bumped to 1.9.0 across all single-sourced
  metadata; AppStream and RPM changelogs gained a new release entry. The
  assessment records Phase 3 status and its security-update note; ADR-15/16/17
  document backup crypto, wipe limits and the audit/telemetry boundary.
  `tests/test_packaging.py` now requires this report from the README and
  verifies the `cryptography` dependency in every packaging recipe and CI.
* **Dependencies:** `cryptography>=42` only.
* **Tests:** version single-sourcing, AppStream XML, required docs linked from
  README, dependency declarations, CI install line, shell syntax, no
  `runJavaScript(...)` / `QWebEngineScript(...)` calls in application source.
* **Known limitations:** Flatpak/Snap/RPM/Arch/AppImage recipes are still
  untested starting points; only the DEB build is exercised here. Release
  signing, automatic updates, a D-Bus activation file and a plugin repository
  remain Phase 5 work.

---

## WhatsApp restrictions honoured

* No DOM injection, `runJavaScript`, `QWebEngineScript`, unofficial WhatsApp
  API, authentication/encryption bypass or private-message access.
* Encrypted backups contain local configuration only — no WhatsApp chats,
  session cookies, profile directories or downloaded files.
* Secure wipe operates on app-managed profile/cache directories after
  QtWebEngine teardown; it does not read or decrypt E2EE content.
* Permission audit covers browser feature permissions, not chat permissions.
* Telemetry remains hard-disabled; no external AI or third-party requests were
  added in Phase 3. Phase 4a later adds optional consent-gated external AI;
  see `docs/PHASE4_IMPLEMENTATION.md`.
* No plaintext credentials or backup passphrases are stored; the PIN remains a
  PBKDF2 verifier only.

## Validation

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest tests` (no usable Qt) | **85 passed, 3 skipped** |
| `LD_LIBRARY_PATH=/tmp/qtstub QT_QPA_PLATFORM=minimal .venv/bin/python -m pytest tests` | **128 passed** |
| `.venv/bin/python -m compileall -q whatsduo whatsduo.py windows` | OK |
| `bash -n scripts/build-deb.sh packaging/AppImage/build-appimage.sh` | OK |
| `./scripts/build-deb.sh /tmp/whatsduo-deb-out` | built `whatsduo_1.9.0_all.deb`; DEB metadata, `python3-cryptography` dependency, desktop entry and no `__pycache__` verified |
| D-Bus metaObject signatures with stub Qt | `OpenSecurity()` present alongside Phase 1/2 methods |
| Version single-sourcing / AppStream / dependency declarations / `git diff --check` | OK |

Real QtWebEngine rendering, QR pairing, live GNOME/KDE Secret Service,
notifications, tray, audio, X11/Wayland and session D-Bus remain untestable in
this sandbox; manual checklist items 24–28 in `docs/TESTING.md` cover the new
features.

## Known limitations / deferred

* Secure wipe is not guaranteed physical erasure; use filesystem encryption.
* Backup passphrases cannot be recovered and cannot be zeroised in memory.
* Chromium profile cookies remain unencrypted on disk during normal use.
* Per-account proxies still require one OS process per account (Phase 4).
* Phase 4a (consent-gated AI text tools) is implemented in v1.10.0; see
  `docs/PHASE4_IMPLEMENTATION.md`. Phase 4b (per-account process isolation)
  and Phase 5 (signed plugin ecosystem, validated non-DEB packages, signed
  updates) remain future work.
* The legacy `windows/whatsduo_win.py` fork is still unchanged.
