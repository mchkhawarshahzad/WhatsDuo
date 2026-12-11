# Testing strategy

## Automated

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
QT_QPA_PLATFORM=minimal .venv/bin/python -m pytest tests
```

The domain tests need **no Qt and no display**. Qt-based tests call
`pytest.importorskip("PyQt6.QtWidgets")` and are skipped automatically on
machines without a usable Qt runtime. CI runs the same command
(`.github/workflows/test.yml`).

| Test file | Coverage |
| --- | --- |
| `test_models.py` | config validation, unsafe ids, proxy flags, telemetry policy, round-trips, v2 collections, in-place backup restore, shortcuts |
| `test_config.py` | 0600/0700 permissions, atomic writes, legacy migration, corrupt-file quarantine, in-place history trimming |
| `test_backup.py` | AES-256-GCM round-trip, wrong passphrase, tampered header/ciphertext, truncated files, `0600` atomic writes, no plaintext config fields, header inspection |
| `test_secure_wipe.py` | overwrite, size cap, symlink/path-traversal refusal, nested directories, special files, report counts |
| `test_ai.py` | AI capability matrices, consent fingerprint binding, local offline rewrite, external payload shape, Secret Service keys, HTTP/SOCKS5 proxy routing, endpoint validation, no plaintext API key in config |
| `test_ai_dialog.py` | offscreen capability-driven operations, exact payload preview, consent reset on text change, API-key management, external request with fake opener, clipboard-only result, SOCKS5-disabled controls |
| `test_phase2_config.py` | additive v1 → v2 migration, preservation of v1 data, template/reminder round-trip |
| `test_templates.py` | CRUD, search, bounds, validation, serialisation of clipboard-only templates |
| `test_reminders.py` | due/fired semantics, repeating reminders, bounds, validation, account cleanup, serialisation |
| `test_accounts.py` | CRUD, duplicate names, path traversal, session dir purge (standard + secure), notification history and reminder cleanup |
| `test_focus.py` | overnight quiet hours, weekday gating, manual focus |
| `test_notifications.py` | per-account mute, preview redaction, focus suppression, bounded history |
| `test_security.py` | PBKDF2 verifier, tampering, Secret Service unavailability |
| `test_downloads.py` | filename sanitising, deduplication, directory escape |
| `test_capabilities.py` | exact host allowlist (`evilwhatsapp.com` rejected), capability matrix |
| `test_packaging.py` | desktop entry, AppStream XML, version single-sourcing, metadata consistency |
| `test_desktop.py` | XDG autostart file, theme tokens, D-Bus service registration without a bus, sound player behaviour, local reminder notifications, scheduler fire/repeat/persistence, Phase 2/3 D-Bus methods |
| `test_session_adapter.py` | fake QtWebEngine adapter, capability-gated `findText()` flags, clearing highlights, ordered secure wipe and directory recreation |
| `test_ui_smoke.py` | offscreen `MainWindow` with a fake session provider: construction, switching, add/remove, focus, lock/unlock, privacy mode, preferences save (including AI tab), detached windows, find bar (including `Esc`), template clipboard, reminders, notification filters, security dialog, backup/restore, secure-wipe callbacks, AI-tools sidebar/shortcut and assistant rebuild |

Also: `python -m compileall -q whatsduo whatsduo.py windows` (syntax check).

## Manual checklist (requires a real Linux desktop)

Run before tagging a release. Results should be recorded in the release PR.

1. **Fresh install:** one default account, `config.json` is `0600`, profile
   dir is `0700`.
2. **Migration:** copy a v1.6.2 `accounts.json` with two accounts into the
   data dir; both accounts and their QR logins survive.
3. **Multi-account:** add 3 accounts, pair each, switch with `Alt+1..3`,
   confirm sessions stay independent after restart.
4. **Removal:** remove an account; confirm its directory is gone and the other
   sessions still work; confirm no Chromium errors in the log.
5. **Notifications:** GNOME + KDE, X11 + Wayland; click a notification and
   confirm the correct chat/account opens; test per-account mute, custom sound,
   preview hiding, focus mode and quiet hours.
6. **No notification daemon:** verify `notify-send` / tray fallback (no crash,
   no zombie processes).
7. **Permissions:** trigger microphone/camera in WhatsApp Web; confirm the
   consent dialog appears, "Remember" works, and denial is respected.
8. **Tray:** close/minimise behaviour with each setting combination; remove
   the tray indicator and confirm the window's Quit action still works.
9. **Theme:** switch GNOME/KDE between light and dark; `system` follows,
   `light`/`dark` override; no unreadable text.
10. **Autostart:** enable, inspect `~/.config/autostart/org.whatsduo.WhatsDuo.desktop`, log
    out/in, disable and confirm the file is removed.
11. **Lock:** set PIN, lock manually and after inactivity, wrong PIN rejected,
    privacy mode hides content, unlock restores the correct account.
12. **Downloads:** custom directory, duplicate filename, cancel/pause, open
    folder; filename with `../` is sanitised.
13. **Multi-window:** detach, always-on-top, mini window, close returns the
    session without losing the login.
14. **D-Bus:** `gdbus call … Show`, `SwitchAccount 2`, `ToggleFocusMode` from
    a terminal and from a bound desktop shortcut.
15. **Proxy:** set HTTP proxy, restart, confirm traffic uses it; unset and
    restart.
16. **Recovery:** kill `-9` the app mid-write; restart and confirm config is
    intact. Corrupt `config.json` manually and confirm quarantine.
17. **Performance:** measure RSS with 1, 3 and 6 accounts using
    `ps -o rss= -p <pid>`; confirm idle suspension reduces RSS and the UI
    stays responsive.
18. **Packaging:** install the built DEB on a clean Ubuntu/Debian VM; verify
    the app menu entry, icon and `whatsduo` command; remove the package.
19. **Schema v2 migration:** copy a v1.7.0 `config.json` with accounts,
    settings, notification history and a PIN verifier into the data dir; start
    the app and confirm `schema_version: 2`, empty `templates`/`reminders`, and
    all existing data intact. Add a template and reminder; restart and confirm
    they survive.
20. **Templates:** add/edit/search/delete a template; copy it with the dialog
    and paste into WhatsApp Web yourself. Confirm no "insert into chat" control
    exists and no page script is injected.
21. **Find in page:** open with `Alt+F` and from the sidebar, search forward,
    backward and with Match case; verify highlight status, `Esc` closes and
    clears highlights. Confirm search is limited to the current page.
22. **Reminders:** create one-off and repeating reminders for two accounts;
    confirm native notification, **Open account** action, done/repeat state
    after restart, focus-mode suppression with history entry, and that removing
    an account removes its reminders.
23. **Notification centre / sidebar / D-Bus:** filter by text, account and
    unread state; copy selected text; add >10 accounts and confirm sidebar
    controls remain reachable by scrolling; call `OpenTemplates`,
    `OpenReminders` and `FindInPage` with `gdbus` on GNOME and KDE, X11 and
    Wayland.
24. **Encrypted backup:** create a backup with a 12+ character passphrase;
    verify the file is `0600`, contains no plaintext account/template text, and
    can be inspected without the passphrase. Restore with the correct
    passphrase on a clean profile; confirm accounts, settings, templates,
    reminders, history and PIN verifier return, then scan QR codes again.
25. **Backup failure modes:** wrong passphrase, one-byte header change, one-byte
    ciphertext change, truncated file and a file from a future schema version
    are all rejected with a clear message and no partial config write.
26. **Secure wipe:** create several accounts, pair them, then run the secure
    wipe. Confirm every session is released, residual profile files are
    overwritten/unlinked according to the report, the UI rebuilds without
    stale widgets, and QR pairing is required again. Test on ext4 and (if
    available) btrfs to confirm the limitation note is accurate.
27. **Permission audit:** remember `allow` and `deny` decisions for two
    accounts; verify they appear in the audit table, change one, revoke one
    selected row and revoke all; restart and confirm only the intended
    decisions persist.
28. **Telemetry / D-Bus / Secret Service:** confirm the policy text says
    disabled-by-default with no toggle; call `OpenSecurity` via `gdbus`; with
    and without `secret-tool` installed confirm the status label is honest and
    no plaintext passphrase file is created.
29. **AI capability matrix:** open AI text tools and confirm the offline local
    provider offers only rewrite/tidy. Select the external provider and confirm
    rewrite and translation appear; with a SOCKS5 proxy configured, confirm the
    external provider has no operations and explains why. Call `OpenAITools`
    via `gdbus` and press `Ctrl+Shift+A`.
30. **AI consent and disclosure:** paste text, confirm the exact request body
    (including the fixed instruction) is shown, and change one character to
    verify consent resets. Confirm Run stays disabled until the one-request
    checkbox is checked and that consent is cleared after a run. Confirm the
    result is read-only and **Copy result** uses the clipboard only.
31. **AI credentials:** with and without GNOME Keyring / KDE Wallet, confirm the
    key status is honest. Store, use and forget an external API key; verify no
    `api_key`, key value, prompt or result appears in `config.json`, a backup or
    logs. Confirm no plaintext fallback is created when Secret Service is
    unavailable.
32. **External AI request:** point the provider at a local mock HTTPS/loopback
    endpoint (or a real test account) and verify the POST body contains only
    the exact pasted text, fixed instruction, model and operation metadata.
    Confirm no WhatsApp cookies, account IDs or profile paths are sent, no
    request occurs without consent, telemetry stays disabled, and a configured
    HTTP proxy is used while loopback endpoints bypass it.
