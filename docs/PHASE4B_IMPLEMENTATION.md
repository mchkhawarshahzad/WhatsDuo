# Phase 4b implementation report — process isolation and official-API prototype

**Version:** 1.11.0. **Config schema:** still v2 (additive, bounded, non-secret
fields only). **Dependencies:** none new. Phase 4a (v1.10.0) remains unchanged.

Phase 4b addresses two remaining items from the Phase 4 roadmap: real
per-account proxies through **one Chromium process per account**, and a
**second-provider prototype using an official API**. Both are opt-in and
deliberately scoped; neither weakens WhatsApp Web's capability boundary.

## 1. Honest provider capability matrix

**Files created/modified:** `whatsduo/core/capabilities.py`,
`whatsduo/core/models.py`, `whatsduo/providers/__init__.py`,
`whatsduo/providers/matrix.py`, `tests/test_capabilities.py`,
`tests/test_models.py`.

- `ProviderCapabilities` gained `web_wrapper`, `official_api` and `room_list`.
  `WHATSAPP_WEB` declares `web_wrapper=True`; `MATRIX` declares
  `official_api=True`, `room_list=True`, `connection_state="native"` and
  **no** `message_content_access`, `compose_injection`,
  `ai_message_summaries` or `web_wrapper`.
- `web_providers()` returns only providers that can be rendered through
  QtWebEngine. `Account.from_dict()` now falls back to `whatsapp_web` for an
  API-only provider id, so a hand-edited config cannot create a broken
  `ChatSession` for Matrix.
- `ProviderSpec.to_dict()` now includes `allowed_hosts` and `auth_note` for
  capability negotiation/disclosure. Exact/suffix-safe host matching is
  unchanged.
- `MATRIX` has no URL, no allowed web hosts, and restrictions that explicitly
  describe it as a token-verification / joined-room-ID prototype, not a client.

## 2. Per-account process isolation with true per-account proxies

**Files created:** `whatsduo/core/process_isolation.py`, `whatsduo/worker.py`,
`whatsduo/desktop/isolated_workspace.py`, `tests/test_process_isolation.py`,
`tests/test_phase4b_qt.py`.

**Files modified:** `whatsduo/core/models.py`, `whatsduo/core/config.py`,
`whatsduo/core/accounts.py`, `whatsduo/core/secure_wipe.py`,
`whatsduo/desktop/sessions.py`, `whatsduo/ui/dialogs.py`,
`whatsduo/ui/main_window.py`, `whatsduo/desktop/dbus_service.py`,
`whatsduo/app.py`, `tests/test_config.py`, `tests/test_ui_smoke.py`,
`tests/test_desktop.py`.

### Technical details

- QtWebEngine proxy flags are process-wide. The default embedded
  `SessionManager` therefore continues to use only the **global** proxy. No
  inert per-account proxy control was added to those views.
- `process_isolation_enabled` (default `False`) enables a separate opt-in
  workspace. `Account.proxy` (already present but previously reserved) is now
  editable in Account settings **only** while isolation is enabled. It is a
  bounded `ProxyConfig` with `none` / `http` / `socks5`, host and port; there
  is no password field and no plaintext credential fallback.
- `ProxyConfig` host validation was tightened to hostnames / bracketed IPv6
  literals, rejecting whitespace, userinfo, paths and flag injection such as
  `proxy.local --enable-logging`. `chromium_flag()` also validates directly
  constructed objects.
- `build_worker_plan()` creates one `WorkerPlan` per web-provider account.
  Each plan has its own `QTWEBENGINE_CHROMIUM_FLAGS`, its own
  `--proxy-server=` flag when configured, and its own profile directory at
  `<XDG_DATA_HOME>/WhatsDuo/isolated/<safe-account-id>`. The global proxy is
  **not** inherited by enabled workers. A configured worker proxy never
  contains credentials.
- `WorkerProcess` (a `QProcess`) sets that plan's environment before launching
  `python -m whatsduo.worker ...`. The standalone worker imports QtWebEngine
  only after its flags are already in the environment, creates a separate
  persistent `QWebEngineProfile`, and opens its own window. It uses the same
  `ExternalLinkPage` exact host allowlist and does not inject JavaScript.
- Worker/parent IPC is line-delimited JSON over pipes, bounded to 8 KiB per
  message and 64 KiB per buffered chunk. A versioned `handshake` negotiates
  account id, provider, URL, capability matrix, allowed hosts, effective proxy
  flag and `process_isolation`; mismatches fail closed. `status`, `log` and a
  five-command whitelist (`show`, `hide`, `reload`, `clear_data`, `quit`) is
  supported. Cookies, tokens, chat content and profiles never cross IPC.
- Worker profiles are intentionally separate from default embedded profiles:
  two processes must never open one Chromium profile concurrently. Isolated
  sessions require their own QR pairing. `ConfigStore` creates `0700`
  isolated directories only when the workspace is enabled.
- `AccountRegistry.purge_session_dir()` now removes both profile trees, and
  `SessionManager.secure_clear_all_data()` wipes both with the existing
  best-effort overwrite/unlink helper. `secure_delete_tree()` was generalised
  from a direct child to a validated descendant of the data root while still
  refusing symlinks and traversal. Explicit clear-data is forwarded to running
  workers; the main window closes the workspace before secure-wiping data or
  quitting.

### UI, shortcuts and D-Bus

- Sidebar: **Isolated processes** and **Matrix API prototype**.
- Shortcut: `process_workspace = Ctrl+Shift+P` (all fresh configs get it).
- D-Bus: `OpenIsolatedWorkspace()` and `OpenMatrixPrototype()`.
- Preferences → Network: an explicit opt-in checkbox with an exact explanation
  of the global-proxy / worker-proxy split, separate QR pairing and no
  authenticated-proxy support.
- Account settings: per-account proxy fields appear only when isolation is
  enabled; otherwise a label explains why the control is absent.
- The isolated workspace lists each account, its effective proxy flag and its
  worker status; it never launches a browser at construction. When isolation
  is off it explains how to enable it instead of presenting a fake control.

## 3. Matrix official Client-Server API prototype

**Files created:** `whatsduo/providers/matrix.py`,
`whatsduo/ui/matrix_dialog.py`, `tests/test_matrix_provider.py`,
`tests/test_phase4b_qt.py`.

**Files modified:** `whatsduo/core/capabilities.py`,
`whatsduo/core/models.py`, `whatsduo/providers/__init__.py`,
`whatsduo/ui/main_window.py`, `whatsduo/desktop/dbus_service.py`,
`whatsduo/app.py`.

### Technical details

- Uses only two official endpoints: `GET /_matrix/client/v3/account/whoami`
  and `GET /_matrix/client/v3/joined_rooms`. It verifies a bearer token and
  returns bounded **room IDs**, never events, message bodies, member lists,
  `/sync` data or media.
- `normalise_homeserver()` accepts only a bare HTTPS origin (optional explicit
  port); HTTP, userinfo, paths, queries, fragments and other schemes are
  rejected. IDNA hostnames are normalised and IPv6 literals are bracketed.
- Requests use `urllib` from the standard library, a 10-second timeout, the
  default certificate store, a 1 MiB response cap, JSON object validation,
  bounded/filtered room IDs (at most 500) and sanitised errors that never echo
  a response body or token. The token is sent only in an
  `Authorization: Bearer` header; it is never placed in a URL or log.
- `MatrixDialog` shows an exact disclosure before the user acts: the two
  endpoints, what is transmitted, that no message content is read/sent, that
  this is not a full Matrix client, and that no telemetry is sent. The user
  explicitly enters a homeserver/token and presses **Save token and verify
  connection**. Tokens are stored only in the freedesktop Secret Service under
  `matrix.access_token` via the existing `SecretStore`; there is no plaintext
  config fallback. **Remove stored token** calls `secret-tool clear`.
- The result view shows user id, device id, room count, up to 20 room IDs and
  the provider capability matrix. It never shows the token. The homeserver URL
  is the only new Matrix setting saved in `config.json`; it is non-secret.
- This prototype does not create a regular `Account`, does not use
  QtWebEngine, does not render rooms, and does not inherit WhatsDuo's global
  or per-account proxy settings. `urllib` uses the system proxy environment
  and default TLS verification.

## 4. Dependencies introduced

**None.** Phase 4b uses PyQt6 `QProcess` / `QProcessEnvironment` from the
existing Qt dependency and Python standard-library `argparse`, `json`,
`select`, `ssl`, `urllib`, `uuid` and `subprocess`. The only project runtime
dependencies remain `PyQt6`, `PyQt6-WebEngine` and `cryptography>=42`.
`libsecret-tools` remains a recommended, not required, package for Secret
Service integration.

## 5. Tests performed

- Pure-Python worker plan/protocol tests: independent proxy flags and
  profiles, global-proxy exclusion, API-only-provider rejection, capability
  handshake tampering, bounded JSON parsing, command whitelist, proxy-host
  injection rejection, no credential fields, and worker CLI rejection of an
  API-only provider before importing Qt.
- Matrix provider tests with a fake opener: HTTPS-origin normalisation, exact
  official endpoints, bearer header, GET method, timeout, no `/sync` or
  `/messages` calls, bounded room IDs, response cap, malformed JSON, HTTP error
  sanitisation and token validation. No live network requests.
- Headless Qt tests: `QProcess` environment/argv, disabled/enabled workspace
  behaviour, one plan per web account, no workers launched on construction,
  Matrix disclosure, Secret Service fake, token clearing and bounded result
  view.
- Existing model/config/backup/account/secure-wipe/session/UI/D-Bus/packaging
  tests updated for the additive settings, nested isolated profile wipe,
  backup round trip, new shortcut, new D-Bus slots, Account settings proxy
  values, Preferences opt-in and workspace lifetime.
- `python -m compileall -q whatsduo`, `bash -n` for build scripts, DEB build
  and metadata checks, `git diff --check`.
- Final full-suite results: **no-Qt 123 passed, 5 skipped**; **stub-Qt
  184 passed**. QtWebEngine runtime itself remains unavailable in this
  sandbox (see limitations).

## 6. Known limitations

- This is an **opt-in separate-window prototype**, not transparent embedding
  of child-process web views into the main `QStackedWidget`. X11 `QWindow`
  embedding is not portable to Wayland; the worker windows are therefore
  independent and are explicitly labelled as such.
- Default embedded accounts and isolated worker accounts have separate
  Chromium profiles and separate QR logins. Both sets can be open at once; the
  global proxy still applies to the former, while each worker uses its own
  configured proxy. A future full replacement would need an XDG-compliant
  portal/window-embedding design and per-worker notification/download IPC.
- Authenticated proxies remain unsupported: a Chromium proxy password would
  have to appear in a command line or environment variable. No password is
  accepted, stored or transmitted by WhatsDuo.
- Worker `show` / `hide` / `reload` / `clear_data` / `quit` commands are the
  only IPC controls. In-page find, native notifications, downloads and permission
  dialogs are not yet forwarded from worker windows to the main workspace.
  The main window's existing controls continue to apply to default embedded
  sessions only.
- Clear session data is forwarded to running workers as a whitelisted
  `clear_data` command. Worker processes are stopped when the workspace is
  closed, when the app quits, and before a secure wipe. A hard crash of the
  parent may leave worker processes running; they exit when their stdin pipe
  closes.
- The Matrix prototype verifies a token and lists room IDs only. It is not a
  full Matrix client, does not implement E2EE, sync, sending, membership or
  media, and does not honour the app's QtWebEngine proxy flags. A homeserver's
  own API retention policy is outside the application's control.
- Secret Service availability depends on `secret-tool` and a running
  GNOME Keyring / KDE Wallet. If unavailable, verification can use the token
  once in memory but shows a warning; no plaintext fallback is written.
- QtWebEngine could not be launched in this sandbox (missing X11/Wayland and
  other system libraries). Worker process creation, capability negotiation and
  UI logic are tested with headless stubs; live multi-process Chromium proxy
  routing still requires manual verification on a desktop session.
- Non-DEB packaging recipes, signed releases and automatic updates remain
  Phase 5 / untested starting points. Secure wipe still cannot defeat SSD wear
  levelling, journaling, snapshots or copy-on-write filesystems.

## 7. User documentation

- [`docs/USER_GUIDE.md`](USER_GUIDE.md): enabling the workspace, per-account
  proxy setup, separate QR pairing, worker windows, Matrix token
  verification/removal, shortcuts and D-Bus commands.
- [`docs/RESTRICTIONS.md`](RESTRICTIONS.md): updated per-account proxy status
  and explicit Matrix prototype scope.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md): ADR-19 (worker process isolation)
  and ADR-20 (official-API provider prototype).
- [`docs/TESTING.md`](TESTING.md): manual checklist for live desktop proxy,
  worker lifecycle, Secret Service and Matrix verification.
- [`docs/ASSESSMENT.md`](ASSESSMENT.md) and `README.md`: roadmap/status and
  documentation index updated for v1.11.0.

## 8. Per-feature file summary

| Feature | Created | Modified |
| --- | --- | --- |
| Capability matrix | — | `core/capabilities.py`, `core/models.py`, `providers/__init__.py` |
| Worker plans / IPC | `core/process_isolation.py`, `worker.py` | `core/models.py`, `core/config.py`, `core/accounts.py`, `core/secure_wipe.py` |
| Isolated workspace | `desktop/isolated_workspace.py` | `ui/main_window.py`, `ui/dialogs.py`, `desktop/sessions.py`, `desktop/dbus_service.py`, `app.py` |
| Matrix official API | `providers/matrix.py`, `ui/matrix_dialog.py` | `core/capabilities.py`, `core/models.py`, `providers/__init__.py`, `ui/main_window.py`, `desktop/dbus_service.py`, `app.py` |
| Automated tests | `test_process_isolation.py`, `test_matrix_provider.py`, `test_phase4b_qt.py` | `test_capabilities.py`, `test_models.py`, `test_config.py`, `test_desktop.py`, `test_ui_smoke.py`, `test_packaging.py` |
| Docs / release | `PHASE4B_IMPLEMENTATION.md` | `README.md`, `CHANGELOG.md`, `ASSESSMENT.md`, `ARCHITECTURE.md`, `RESTRICTIONS.md`, `USER_GUIDE.md`, `TESTING.md`, AppStream/RPM/DEB/Snap/Arch/AppImage/pyproject/`__init__.py` |
