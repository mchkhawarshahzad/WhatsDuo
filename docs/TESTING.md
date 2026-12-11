# Testing strategy

## Automated

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
QT_QPA_PLATFORM=minimal .venv/bin/python -m pytest tests -q
```

The domain tests need **no Qt and no display**. Qt-based tests call
`pytest.importorskip("PyQt6.QtWidgets")` and are skipped automatically on
machines without a usable Qt runtime. CI runs the same command
(`.github/workflows/test.yml`).

| Test file | Coverage |
| --- | --- |
| `test_models.py` | config validation, unsafe ids, proxy flags, telemetry policy, round-trips |
| `test_config.py` | 0600/0700 permissions, atomic writes, legacy migration, corrupt-file quarantine, in-place history trimming |
| `test_accounts.py` | CRUD, duplicate names, path traversal, session dir purge |
| `test_focus.py` | overnight quiet hours, weekday gating, manual focus |
| `test_notifications.py` | per-account mute, preview redaction, focus suppression, bounded history |
| `test_security.py` | PBKDF2 verifier, tampering, Secret Service unavailability |
| `test_downloads.py` | filename sanitising, deduplication, directory escape |
| `test_capabilities.py` | exact host allowlist (`evilwhatsapp.com` rejected), capability matrix |
| `test_packaging.py` | desktop entry, AppStream XML, version single-sourcing, metadata consistency |
| `test_desktop.py` | XDG autostart file, theme tokens, D-Bus service registration without a bus, sound player behaviour |
| `test_ui_smoke.py` | offscreen `MainWindow` with a fake session provider: construction, switching, add/remove, focus, lock/unlock, privacy mode, preferences save, detached windows |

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
