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
| `test_models.py` | config validation, unsafe ids, proxy flags, telemetry policy, round-trips, v2 collections, in-place backup restore, shortcuts, Chromium performance-setting defaults and bounds |
| `test_config.py` | 0600/0700 permissions, atomic writes, legacy migration, corrupt-file quarantine, in-place history trimming |
| `test_backup.py` | AES-256-GCM round-trip, wrong passphrase, tampered header/ciphertext, truncated files, `0600` atomic writes, no plaintext config fields, header inspection |
| `test_secure_wipe.py` | overwrite, size cap, symlink/path-traversal refusal, nested directories, special files, report counts |
| `test_ai.py` | AI capability matrices, consent fingerprint binding, local offline rewrite, external payload shape, Secret Service keys, HTTP/SOCKS5 proxy routing, endpoint validation, no plaintext API key in config |
| `test_ai_dialog.py` | offscreen capability-driven operations, exact payload preview, consent reset on text change, API-key management, external request with fake opener, clipboard-only result, SOCKS5-disabled controls |
| `test_process_isolation.py` | independent worker proxy/performance flags and profiles, global-proxy exclusion, API-only-provider rejection, handshake tampering, bounded typed IPC, command whitelist, proxy-host injection, worker CLI before Qt import |
| `test_app.py` | main-process Chromium flag defaults, including `--disable-quic`, `--disable-gpu`, automatic JS heap, anti-throttling flags, configurable performance settings, PyQt6/legacy renderer-termination status handling, proxy composition and respect for a user-supplied `QTWEBENGINE_CHROMIUM_FLAGS` |
| `test_update_ssh_script.py` | update-over-SSH helper syntax, executable bit, help/argument validation, dry-run output, fast-forward against a local bare repo and refusal to touch a dirty checkout |
| `test_user_desktop_script.py` | per-user Linux launcher/icon installer: syntax, executable bit, help/arguments, dry-run, app-id desktop filename, quoted `Exec` paths, icon copies and uninstall |
| `test_install_script.py` | `scripts/install.sh` and `scripts/uninstall.sh`: syntax, executable bit, help/usage exit codes, root refusal, refusal to write into or delete a non-WhatsDuo directory, dry-run creates nothing, existing-checkout detection and update hand-off, in-place setup of a freshly cloned checkout, SSH/`--git-url` clone sources, uninstall guards (`/`, `$HOME`, relative paths), no-confirmation refusal on a non-tty, and user data surviving `--yes` |
| `test_update_script.py` | `scripts/update.sh`: syntax, executable bit, help/usage, dry-run changes nothing, fast-forward with old/new version reporting, no-op when current, venv refresh and `--skip-deps`, refusal on uncommitted/untracked/diverged/detached/non-WhatsDuo states with HEAD unchanged, origin never modified, current branch preserved, unknown-ref reporting, XDG data and config untouched, and no second instance launched when `--launch` sees one running |
| `test_matrix_provider.py` | bare-HTTPS homeserver validation, exact official endpoints, bearer header, timeout, no `/sync` or `/messages`, response cap, room-ID bounds, malformed JSON and sanitised HTTP errors with a fake opener |
| `test_phase4b_qt.py` | offscreen `QProcess` environment with recovery-friendly worker flags, disabled/enabled workspace, independent plans, Matrix disclosure, Secret Service fake and bounded result view |
| `test_signed_packages.py` | canonical Ed25519 package signing, trusted keys, exact content hashes, app-version range, permission allowlist, bounded ZIP/content parsing, symlink and tampering rejection, no plugin-code execution |
| `test_releases.py` | signed release manifests, signature-before-disclosure, untrusted/tampered payloads, bare HTTPS/loopback URL validation, one bounded GET, response caps, malformed JSON, sanitised HTTP errors and unsafe redirects |
| `test_whatsapp_business_provider.py` | Qt-free WhatsApp Business Cloud API provider: resource-id and token validation (path/query/newline/NUL injection rejected), fixed non-user-suppliable `graph.facebook.com` origin, source-level GET-only proof with a `/{id}/messages` refusal, capability matrix honesty (no message content, not a web wrapper), three-GET verification flow, optional best-effort listings, list bounds, token absent from serialised results, sanitised HTTP/network/oversized/malformed errors, redirect-off-origin refusal and config fields that cannot hold a token |
| `test_whatsapp_business_qt.py` | offscreen verification dialog: disclosure wording, validation before any request, ids/token persistence (config holds only non-secret ids, token only in Secret Service), optional WABA id, API and unexpected failure rendering without token leakage, token removal, Secret Service unavailable, and no settings write on failure |
| `test_phase3_releases_core.py` | GitHub Releases discovery (Qt-free): tag/version normalisation and non-numeric tag rejection, downgrade/draft/pre-release selection rules, stable vs beta channels, manifest-asset preference, Linux package classification and architecture detection, `api.github.com`-only discovery and GitHub-owned asset host allowlists, rate-limit detection vs plain HTTP errors, SHA-256 checksum validation, the full discover → fetch → checksum → signature chain with five rejection paths, and cache replay/invalidation with `0600` atomic writes and corrupt/symlink/foreign-format refusal |
| `test_phase3_releases_qt.py` | offscreen update dialog: official GitHub source as the default with no URL required, version/date/notes/architecture/packages/checksums in the result, cached results labelled `cached` and never as fresh, rate-limit and network failure messaging, bad signature / untrusted key / missing manifest / up-to-date handling, channel persistence across a settings round-trip, custom manifest URL parity with the same verification, and a guarantee that no package URL is ever requested |
| `test_ecosystem.py` | atomic plugin registry, `0600`/`0700` storage, explicit grants, read-only panels, count-only notification hook, signed theme overlay, post-install tamper rejection, removal, corrupt-registry quarantine and no secret/session metadata |
| `test_phase5_qt.py` | offscreen plugin/update dialogs, exact disclosure, per-permission consent refusal, install/enable/apply/restore, theme overlay and signature-before-metadata verification |
| `test_phase2_config.py` | additive v1 → v2 migration, preservation of v1 data, template/reminder round-trip |
| `test_templates.py` | CRUD, search, bounds, validation, serialisation of clipboard-only templates |
| `test_reminders.py` | due/fired semantics, repeating reminders, bounds, validation, account cleanup, serialisation |
| `test_accounts.py` | CRUD, duplicate names, path traversal, session dir purge (standard + secure), notification history and reminder cleanup |
| `test_focus.py` | overnight quiet hours, weekday gating, manual focus |
| `test_notifications.py` | per-account mute, preview redaction, focus suppression, bounded history |
| `test_phase1_notifications.py` | structured D-Bus delivery results and fixed reason codes, typed `urgency` hints (uchar, no account-id leak), replacement-ID propagation, Open chat action/click mapping, closed-signal cleanup, short-window duplicate suppression, fallback safety (no fallback on uncertain D-Bus outcomes), focus/mute/privacy policy, `notify_test` success only on real delivery, privacy-safe actionable diagnostics and shutdown cleanup |
| `test_security.py` | PBKDF2 verifier, tampering, Secret Service unavailability |
| `test_downloads.py` | filename sanitising, deduplication, directory escape |
| `test_capabilities.py` | exact host allowlist (`evilwhatsapp.com` rejected), capability matrix |
| `test_packaging.py` | desktop entry, AppStream XML, version single-sourcing, metadata consistency, Phase 5a docs, signed examples, validation scripts/workflow and D-Bus activation in every packaging recipe |
| `test_desktop.py` | XDG autostart file, theme tokens, freedesktop desktop-entry hints, diagnostic test notification, D-Bus service registration without a bus, sound player behaviour, local reminder notifications, scheduler fire/repeat/persistence, Phase 2/3/4a/4b/6 D-Bus methods |
| `test_session_adapter.py` | fake QtWebEngine adapter, non-destructive page freezing (visible pages remain Active), bounded failed-load/renderer-crash recovery, manual-reload and stable-period backoff reset, Phase 6 observable recovery events/limits/blank suppression, capability-gated `findText()` flags, clearing highlights, ordered secure wipe and directory recreation |
| `test_phase6_core.py` | pure-Python versioned state store/quarantine, command registry fuzzy search/usage/availability, workspace CRUD/migration/session preservation, bounded settings, timezone/overnight/conflict scheduling, faked DNS/TLS/HTTPS/proxy diagnostics and no TLS bypass, recovery policy/loop prevention, `/proc` renderer discovery, performance recommendations/history and notification routing/privacy |
| `test_phase6_qt.py` | offscreen palette keyboard flow, eight-tab Command Center, MainWindow command/workspace/shutdown integration, notification routing, QThreadPool diagnostics export, idle-aware performance sampling, recovery signal disconnection and scheduler activation/restore/manual override |
| `test_ui_smoke.py` | offscreen `MainWindow` with a fake session provider: construction, switching, add/remove, focus, lock/unlock, privacy mode, preferences save (including AI, Network and Chromium performance controls with restart reporting), detached windows, find bar (including `Esc`), template clipboard, reminders, notification filters, security dialog, backup/restore, secure-wipe callbacks, top-navbar layout/toggle, absence of the bottom status bar, focus-mode notification banner, download card grid with image/text previews, type tiles and filters, and grouped menu actions, AI-tools menu/shortcut and assistant rebuild, Phase 4b workspace/Matrix wiring and per-account proxy values, Phase 5a menu/shortcut/dialog wiring, plain-text signed panels in the top strip and theme-overlay clearing |
| `test_phase10_core.py` | pure config conformance policy, bounded reports, configuration/shortcut/schema/file-mode findings, quarantine/backup metadata, dry-run/apply safety, symlink refusal, atomic `0600` exports, privacy invariants and validator rejection cases |
| `test_phase10_qt.py` | offscreen twelfth Command Center tab, conformance panel rendering, Preferences integration, command/shortcut/D-Bus wiring and user-confirmed export/apply/verify flows |
| `test_ui_lifetime_qt.py` | offscreen service-signal emissions after panel and whole-dialog deletion, context-bound slot guards, scrollable Command Center/Automation/Preferences layouts, wrapped-panel refresh/save flows and bounded scroll-wrapper sizes |
| `test_phase1_10_gap_audit_core.py` | pure weak-slot semantics, source guards against long-lived signal lambdas, QWidget API-shadowing guards and current ADR/documentation references |
| `test_phase1_10_gap_audit_qt.py` | offscreen deletion of theme/download/notification/diagnostic receivers before late signal emission, weak-slot `sip.isdeleted()` handling, and callable `DownloadCard.size()` / `UpdateDialog.result()` APIs |
| `test_phase4_sidebar_core.py` | pure account-id masking, bounded byte formatting, observable-state profile health, permission-summary privacy, snapshot kind/count validation, additive v2 sidebar settings with clamping and a source guard forbidding any QtWebEngine/session-manager use in the panel |
| `test_phase4_sidebar_qt.py` | offscreen sidebar rendering and masked identifier output, action-id emission, checkbox re-render without spurious signals, account switch reusing the same page widget and session object, mute/startup/preview persistence, non-destructive load/unload, reload/focus, collapse and width persistence, responsive collapse/restore and command/shortcut wiring |

Also: `python -m compileall -q whatsduo whatsduo.py windows` (syntax check),
`bash -n` on shell recipes, `./scripts/verify-ecosystem.py` for bundled signed
artifacts and `./scripts/validate-packages.sh` for the full local packaging
harness. CI also runs the standalone no-Qt
`scripts/verify-config-conformance.py` dry-run and verifier steps. CI mirrors
the packaging checks in `.github/workflows/packages.yml`.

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
17. **Performance/recovery:** measure RSS with 1, 3 and 6 accounts using
    `ps -o rss= -p <pid>`; confirm idle freezing reduces CPU/RSS where
    supported, preserves the login and does not clear the cache, and that the
    UI stays responsive. Briefly interrupt the network or terminate the
    QtWebEngine renderer, then confirm the page reloads automatically with
    bounded retries; **F5** resets the backoff. Switching accounts should not
    show `about:blank` or force a full WhatsApp Web bootstrap.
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
21. **Find in page:** open with `Alt+F` and from Chat → Find in page, search
    forward, backward and with Match case; verify highlight status, `Esc` closes and
    clears highlights. Confirm search is limited to the current page.
22. **Reminders:** create one-off and repeating reminders for two accounts;
    confirm native notification, **Open account** action, done/repeat state
    after restart, focus-mode suppression with history entry, and that removing
    an account removes its reminders.
23. **Notification centre / top navigation bar / D-Bus:** filter by text,
    account and unread state; copy selected text; add >10 accounts and confirm
    the top account strip remains reachable by horizontal scrolling; call `OpenTemplates`,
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
33. **Opt-in isolation:** with the setting off, confirm the workspace explains
    how to enable it and offers no launchable account rows. Enable it in
    Preferences → Network, set two different HTTP/SOCKS5 proxies in two Account
    settings dialogs, and reopen the workspace. Confirm the displayed flags
    differ, both profile paths are under `isolated/`, and no worker starts
    until **Launch** is pressed.
34. **Live worker proxy routing:** on GNOME and KDE, X11 and Wayland, launch
    two accounts with two reachable test proxies (or two local mock proxies on
    different ports). Confirm each worker has its own OS process, its own
    Chromium flags, its own QR pairing and its own window. Verify each account
    reaches WhatsApp Web through the expected proxy; confirm the global proxy
    is not inherited by an enabled worker. Check `ps`/environment for the
    absence of proxy passwords.
35. **Worker lifecycle and IPC:** verify the workspace shows a capability
    handshake and page status, tamper with a worker handshake in a development
    build to confirm fail-closed behaviour, and send
    show/hide/reload/clear_data/quit. Close the workspace, quit the app, run
    clear session data and run secure wipe; confirm clear-data reaches running
    workers, quit/secure-wipe leave no worker, and both default and
    `isolated/` profile trees are handled. Verify an oversized or malformed
    IPC line is rejected.
36. **Matrix disclosure and token:** with GNOME Keyring / KDE Wallet available,
    open Matrix API prototype and read the exact disclosure. Enter a bare HTTPS
    homeserver and a test token; verify the token is stored via Secret Service,
    never appears in `config.json`, a backup, the result view, logs or a URL,
    and can be removed. Confirm the result contains only user/device/room-ID
    metadata and the capability matrix.
37. **Matrix request boundary:** point the prototype at a mock HTTPS server
    (or inspect a local proxy) and confirm exactly `/account/whoami` and
    `/joined_rooms` are requested with GET + `Authorization: Bearer`; no
    `/sync`, `/messages`, media or event endpoint is called. Confirm HTTP,
    userinfo, path/query homeservers, malformed/oversized responses and 401
    errors are rejected without echoing the token or response body.
38. **No Secret Service / no QtWebEngine runtime:** remove `secret-tool` from
    `PATH` in a test environment and confirm Matrix verification shows an
    honest warning with no plaintext token file. On a headless machine confirm
    Qt tests skip or use stubs and the app does not claim live Chromium proxy
    validation.

39. **Signed package verification:** build a panel and a theme with
    `scripts/sign-package.py`, install each through Plugins & themes, and
    confirm the manifest, exact SHA-256, trusted key, API/app-version range and
    permission allowlist are enforced. Tamper with content, signature, manifest
    and ZIP members (including symlinks/unexpected files); confirm each is
    rejected without crashing and without exposing plugin-supplied text.
40. **Consent and lifecycle:** install the bundled examples, try to enable a
    package with one permission unchecked and confirm activation is refused.
    Grant every permission, confirm a read-only plain-text panel in the
    top navigation strip, count-only notification hook, bounded theme overlay and bounded lifecycle
    dispatch. Disable/remove packages and confirm grants, panels, active theme
    and local copies are cleared. Modify an installed package on disk and
    confirm re-verification fails closed.
41. **Theme recovery:** apply a signed theme on system/light/dark, then use
    **Restore built-in theme** and Preferences theme changes. Confirm every
    built-in palette returns, no plugin CSS/font/URL is accepted, and the
    active-theme setting is cleared on restore.
42. **Explicit verified update check:** with no manifest URL configured, start
    the app and confirm no update request occurs. Configure a local mock
    manifest, press **Check now**, and confirm exactly one bounded GET,
    signature-before-metadata display, a sanitised result and a verified
    bare-HTTPS open button. Try tampered/untrusted/malformed/oversized
    manifests, unsafe redirects and HTTP errors; confirm no link is enabled,
    no download/install occurs and no account/cookie/telemetry data is sent.
43. **D-Bus activation:** install a DEB on a real session bus and confirm
    `gdbus call --session --dest org.whatsduo.WhatsDuo --object-path
    /org/whatsduo/WhatsDuo --method org.whatsduo.WhatsDuo.OpenPlugins`
    activates the app or opens the plugin manager. Check `CheckForUpdates()`
    opens the dialog but makes no network request by itself. Verify
    `share/dbus-1/services/org.whatsduo.WhatsDuo.service` is present in each
    package format and uses `/usr/bin/whatsduo`; separately validate
    Flatpak/Snap launch paths and bus proxies before claiming activation there.
44. **Packaging and production keys:** run `./scripts/validate-packages.sh`
    and confirm the CI package workflow succeeds. Install/test DEB, RPM, Arch,
    Snap, Flatpak and AppImage builds on real distributions; verify D-Bus
    activation, X11/Wayland, GNOME/KDE, theme and update dialogs. Replace
    bundled example trust anchors with maintainer-controlled production keys,
    sign real packages/release manifests, and verify key rotation and rollback
    before any executable SDK, marketplace or automatic-update design.
45. **Command palette:** with a QtWebEngine account focused, press `Ctrl+K` and
    confirm the palette opens without stealing other Ctrl shortcuts from the
    page. Search with a typo, use ↑/↓, Enter and Escape, and verify recent/
    frequent suggestions, unavailable commands and every registered action's
    availability. Confirm no palette action is hard-coded in the dialog source.
46. **Command Center and workspace CRUD:** open all ten tabs, create, rename,
    duplicate, capture, switch and delete example profiles; verify the last
    profile cannot be deleted. Scan two accounts' QR codes, switch between a
    profile with one visible account and `include_all`, and confirm account
    buttons, Alt+1…9, next/previous, reload, find, reminders, privacy, detach
    and CRUD follow the active view. Confirm both QR logins and every profile
    directory survive, and that the tray menu/label shows the active workspace.
47. **Workspace policy and startup:** set per-profile theme, focus, notification
    policy/account mute, shortcut overrides, startup behaviour, always-on-top
    and window geometry; switch away and back, restart, and confirm only those
    local view/policy values change. New accounts must appear in `include_all`
    profiles and not in an explicit one-account profile. Quit and verify the
    active profile's window layout and preferred account are persisted.
48. **Network diagnostics:** with a working connection, a deliberately invalid
    DNS setup and an unreachable proxy, run diagnostics from the Command Center.
    Confirm DNS, TLS, HTTPS, proxy, page status, last successful load, failure
    timeline and recovery attempts are reported without claiming WhatsApp
    login/connection state. Verify per-host caching, proxy-only results, JSON
    export, bounded history and that certificate verification remains enabled.
49. **Recovery manager:** disconnect the network, force a failed load, an
    abnormal renderer termination, a prolonged loading state and an
    `about:blank` navigation. Confirm bounded automatic retries, stable-ready
    reset, manual reload resets the backoff, explicit cache/session clear does
    not trigger blank recovery, and each account's history/events are shown.
    Verify limit-reached system notifications are redacted when previews are
    hidden and no loop continues after the configured maximum.
50. **Performance dashboard:** leave the app idle, load several accounts, start
    a download and sample performance. Confirm low-frequency samples record app
    RSS, CPU, cache, downloads, startup time, per-account measurable flags and
    unassigned renderer count. Verify recommendations are advisory only and
    **Free RAM** still freezes hidden pages without clearing QR logins/caches.
51. **Notification routing and schedules:** create priority rules for account,
    workspace, type, focus, quiet hours, app state and priority; confirm desktop/
    sound/centre/suppression decisions, D-Bus urgency, preview redaction and
    redacted suppressed-history summaries. Create an overnight timezone schedule
    plus a conflicting higher-priority rule; verify deterministic activation,
    restore-previous behaviour, bounded history and manual override/resume.
52. **Phase 6/7/8 D-Bus, lifecycle and no-Qt mode:** bind DE shortcuts to
    `OpenCommandPalette`, `OpenCommandCenter`, `OpenWorkspaces`,
    `SwitchWorkspace`, `OpenNetworkIntelligence`, `OpenSessionRecovery`,
    `OpenPerformance`, `OpenAutomation`, `OpenHealthReport`,
    `OpenDataLifecycle` and `ResumeWorkspaceSchedule`. Confirm
    they open local views without automatic diagnostics/update requests. Quit
    and verify all timers/workers stop and state files are atomically saved.
    Run the domain suite with PyQt6 unavailable and confirm Qt tests skip; no
    live GNOME/KDE, WhatsApp Web or real-network validation is claimed.
53. **Health report panel and exports:** open Command Center → Health Report
    (or `Ctrl+Shift+J`), press **Generate report** and confirm the status pill,
    summary, bounded checks table, state-file table and Markdown preview render.
    Export JSON and Markdown to a local directory and verify both files are
    `0600` on POSIX. Confirm no account name/ID, workspace name/ID,
    notification body, PIN, token, cookie, URL, chat content or absolute home
    path appears in either file. Generation must make no network request.
54. **Standalone CLI verifier:** with PyQt6 unavailable, run
    `scripts/verify-health-report.py --root <data-dir> --generate-json
    report.json --generate-markdown report.md --verify report.json report.md`.
    Confirm both exports verify, the CLI imports no Qt module, and a tampered
    report with a forbidden key, URL, account ID or wrong overall status is
    rejected with a non-zero exit code.
55. **Health report commands and Preferences:** search the command palette for
    "health" and confirm the panel opener, JSON export, Markdown export and
    verifier commands execute. Open Preferences → Health and confirm the
    explanation and **Open Health Report** button. Bind a desktop shortcut to
    `OpenHealthReport()` and confirm it opens the panel without generating or
    sending a report automatically.
56. **Health report privacy checks and limitations:** create a corrupt state
    file, a quarantine file and a source file containing a JavaScript-injection
    or TLS-bypass pattern in an isolated test tree. Confirm the report records
    the aggregate findings and an `error`/`warn` status without echoing source
    content or paths. Confirm the report explicitly states it is not a signed
    attestation, security audit or live WhatsApp connection check. Do not claim
    live GNOME/KDE, QtWebEngine, WhatsApp Web or real-network validation from
    offscreen tests.
57. **Data Lifecycle panel and dry-run:** open Command Center → Data Lifecycle
    (or `Ctrl+Shift+Y`) and press **Preview retention**. Confirm the policy,
    ten bounded actions, state-file table, quarantine table, status pill and
    Markdown preview render. Export JSON and Markdown locally and verify both
    files are `0600` on POSIX. Confirm no account name/ID, workspace name/ID,
    notification body, PIN, token, cookie, URL, chat content or absolute home
    path appears in either file. No state file may change during the preview.
58. **Explicit retention apply:** create over-limit notification, workspace,
    command-usage, routing, schedule, recovery, diagnostics and performance
    histories in a temporary data directory. Press **Apply retention** and
    confirm the explicit warning; verify only the known bounded fields shrink,
    other keys and account metadata survive, quarantine and unknown files are
    untouched, rewritten files are `0600`, and the resulting audit validates.
    Disable data lifecycle controls in Preferences → Data and confirm apply is
    refused. A future-schema state file must be reported and left untouched.
59. **Standalone data lifecycle CLI:** with PyQt6 unavailable, run
    `scripts/verify-data-lifecycle.py --root <data-dir> --generate-json
    report.json --generate-markdown report.md --verify report.json report.md`.
    Confirm both exports verify, no Qt module is imported and no state file is
    written. Repeat with `--apply --generate-json applied.json` and confirm only
    bounded histories are trimmed. A tampered report with a forbidden key, URL,
    account ID, wrong privacy flag or inconsistent summary must be rejected
    with a non-zero exit code.
60. **Phase 8 commands, Preferences and limitations:** search the command
    palette for "lifecycle" and confirm the panel opener, apply, JSON export,
    Markdown export and verifier commands execute. Open Preferences → Data and
    confirm the two additive settings and **Open Data Lifecycle** button.
    Bind a desktop shortcut to `OpenDataLifecycle()` and confirm it opens the
    panel without generating or applying a plan automatically. Create a corrupt
    state file and a quarantine file; confirm the report records the bounded
    findings and preserves the quarantine file. Do not claim live GNOME/KDE,
    QtWebEngine, WhatsApp Web or real-network validation from offscreen tests.
61. **Session Integrity panel and dry-run:** open Command Center → Session
    Integrity (or `Ctrl+Shift+O`) and press **Preview audit**. Confirm the
    policy, expected profile rows, findings table, state-file table,
    quarantine table, status pill and Markdown preview render. Export JSON and
    Markdown locally and verify both files are `0600` on POSIX. Confirm no
    account name/ID, workspace name/ID, notification body, PIN, token, cookie,
    URL, chat content or absolute home path appears in either file. No file or
    directory mode may change during the preview.
62. **Explicit permission normalisation:** create an expected profile
    directory with `0755` permissions, a quarantine file, an orphan profile
    directory and a symlinked profile path in a temporary data directory. Press
    **Normalize permissions** and confirm the explicit warning; verify only
    expected non-symlink directory modes become `0700`, file contents are
    unchanged, quarantine and orphan entries survive, and the symlink is
    reported but never followed or modified. Disable session integrity
    controls in Preferences → Sessions and confirm apply is refused.
63. **Standalone session integrity CLI:** with PyQt6 unavailable, run
    `scripts/verify-session-integrity.py --root <data-dir> --generate-json
    report.json --generate-markdown report.md --verify report.json report.md`.
    Confirm both exports verify, no Qt module is imported and no state file is
    written. Repeat with `--apply --generate-json applied.json` and confirm
    only expected directory modes are normalised. A tampered report with a
    forbidden key, URL, account ID, wrong privacy flag or inconsistent summary
    must be rejected with a non-zero exit code.
64. **Phase 9 commands, Preferences and limitations:** search the command
    palette for "integrity" and confirm the panel opener, normalise, JSON
    export, Markdown export and verifier commands execute. Open Preferences →
    Sessions and confirm the two additive settings and **Open Session
    Integrity** button. Bind a desktop shortcut to `OpenSessionIntegrity()`
    and confirm it opens the panel without generating or applying a plan
    automatically. Do not claim live GNOME/KDE, QtWebEngine, WhatsApp Web or
    real-network validation from offscreen tests.
65. **Config Conformance panel and dry-run:** open Command Center → Config
    Conformance (or `Ctrl+Shift+G`) and press **Preview conformance**. Confirm
    the policy, local file rows, findings table, state schema table,
    backup/quarantine table, planned action table, status pill and Markdown
    preview render. Export JSON and Markdown locally and verify both files are
    `0600` on POSIX. Confirm no account name/ID, workspace name/ID,
    notification body, PIN, token, cookie, URL, chat content, config contents,
    encrypted backup filename or absolute home path appears in either file. No
    file or directory mode may change during the preview.
66. **Explicit file-mode normalisation:** create a known state file with `0644`
    permissions, a quarantine file, an encrypted `.whatsduobak` file and a
    symlinked known state path in a temporary data directory. Press
    **Normalize file modes** and confirm the explicit warning; verify only
    known regular non-symlink file modes become `0600`, file contents are
    unchanged, quarantine and backup entries survive, and the symlink is
    reported but never followed or modified. Disable config conformance
    controls in Preferences → Config conformance and confirm apply is refused.
67. **Standalone config conformance CLI:** with PyQt6 unavailable, run
    `scripts/verify-config-conformance.py --root <data-dir> --generate-json
    report.json --generate-markdown report.md --verify report.json report.md`.
    Confirm both exports verify, no Qt module is imported and no state file is
    written. Repeat with `--apply --generate-json applied.json` and confirm
    only known file modes are normalised. A tampered report with a forbidden
    key, URL, account ID, wrong privacy flag or inconsistent summary must be
    rejected with a non-zero exit code.
68. **Phase 10 commands, Preferences and limitations:** search the command
    palette for "conformance" and confirm the panel opener, normalise, JSON
    export, Markdown export and verifier commands execute. Open Preferences →
    Config conformance and confirm the two additive settings and **Open Config
    Conformance** button. Bind a desktop shortcut to
    `OpenConfigConformance()` and confirm it opens the panel without
    generating or applying a plan automatically. Do not claim live GNOME/KDE,
    QtWebEngine, WhatsApp Web or real-network validation from offscreen tests.
