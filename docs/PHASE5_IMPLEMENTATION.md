# Phase 5a implementation report — signed ecosystem foundation

**Version:** 1.12.0. **Config schema:** still v2 (one additive, bounded,
non-secret setting). **Dependencies:** none new; signing uses the existing
`cryptography>=42` dependency.

Phase 5a builds the foundation for a signed, capability-gated ecosystem without
executing third-party code. It deliberately stops short of a network
marketplace, automatic updates or an executable-plugin SDK: those require OS
sandboxing and release infrastructure that are documented as Phase 5b.

## 1. Signed declarative plugin and theme packages

**Files created:** `whatsduo/core/signing.py`,
`whatsduo/core/signed_packages.py`, `whatsduo/ecosystem/keys.py`,
`examples/ecosystem/README.md`, two signed example `.wdplugin` packages,
`scripts/generate-ed25519-key.py`, `scripts/sign-package.py`,
`scripts/verify-ecosystem.py`, `tests/test_signed_packages.py`.

**Technical details**

- A package is a bounded ZIP containing `manifest.json`, one JSON content file
  (`panel.json` or `theme.json`) and `signature.sig`. No `.py` member, symlink,
  absolute path or unexpected member is accepted.
- The canonical manifest is signed with Ed25519. The loader verifies the
  signature over the **exact canonical bytes** in the ZIP, rejects non-canonical
  or extra manifest fields, and only then reads content. The manifest binds the
  exact SHA-256 of the content file, a safe plugin id, API version, app-version
  range, package kind, trusted key id and an explicit permission list.
  Signature, hash, version, permission and content checks all fail closed.
- Trusted public keys are shipped as Python string constants in
  `whatsduo/ecosystem/keys.py`. The example keys were generated with ephemeral
  private halves that were discarded; no private key or credential is stored in
  the repository. Maintainers must replace the trust anchors for production.
- Only three permissions exist: `ui.panel` (one bounded plain-text panel in
  the top navigation bar), `notifications.count` (an integer count only) and `theme.tokens`
  (bounded hex colour tokens). Any chat/session/profile/cookie/credential,
  network-any, filesystem-any, DOM-write or webview permission is rejected.
- **No plugin code is executed.** The loader uses `zipfile` and `json` only;
  there is no `exec`, `eval`, `importlib`, plugin subprocess or plugin-supplied
  stylesheet. This is an application-level capability boundary, not an OS
  sandbox for arbitrary code.
- `scripts/sign-package.py` builds deterministic packages from JSON plus a
  `0600` Ed25519 private key kept outside the repository.
  `scripts/generate-ed25519-key.py` creates such a key pair.
  `scripts/verify-ecosystem.py` verifies both embedded and on-disk examples.

## 2. Capability-gated local plugin manager and UI

**Files created:** `whatsduo/core/ecosystem.py`,
`whatsduo/ui/plugin_dialog.py`, `tests/test_ecosystem.py`,
`tests/test_phase5_qt.py`.

**Files modified:** `whatsduo/ui/main_window.py`, `whatsduo/app.py`,
`whatsduo/desktop/theme.py`, `whatsduo/desktop/dbus_service.py`,
`whatsduo/core/models.py`, `tests/test_ui_smoke.py`,
`tests/test_desktop.py`.

**Technical details**

- `PluginStore` keeps a versioned `plugins.json` (`0600`) and copies the exact
  bytes that were verified into a `0700` `plugins/` directory, avoiding a
  read/verify/copy time-of-check-time-of-use race. Metadata contains no
  secrets, cookies, session paths or plugin code. Corrupt registries are
  quarantined rather than crashing startup.
- `PluginManager` re-verifies a package from disk **every time** its data is
  used. Tampering after installation makes panels/theme tokens disappear
  instead of bypassing checks.
- Enabling a package requires an explicit checkbox for every declared
  permission. Disabling clears grants; removing deletes the copied package and
  clears an active theme. A declarative `dispatch()` supports `enable`,
  `disable`, `panel` and `notification` lifecycle events. The notification
  hook accepts only `{"count": int}` — never a title, body or account id.
- `PluginDialog` installs local signed files or bundled signed examples,
  shows manifest metadata, requires per-permission consent, enables/disables/
  removes packages and applies/restores signed themes. There is no network
  marketplace or inert “coming soon” control.
- Enabled panels render in the top navigation strip as `QLabel` widgets
  with `Qt.TextFormat.PlainText`; plugin text can never be interpreted as HTML or
  reach a web view. At most three panels are rendered.
- `ThemeManager.apply_custom()` overlays validated hex colour tokens from a
  verified theme package on the built-in system/light/dark theme.
  `ThemeManager.apply()` restores the built-in theme. No plugin CSS is
  accepted.
- Integration: **Settings → Plugins & themes** top-navigation-bar action,
  `Ctrl+Shift+E`,
  D-Bus `OpenPlugins()`, a startup `apply_active_theme()` call, and clearing
  an active signed theme when the user changes the built-in theme in
  Preferences.

## 3. Signed release manifests and explicit update checks

**Files created:** `whatsduo/core/releases.py`,
`whatsduo/ui/update_dialog.py`, `scripts/sign-release.py`,
`examples/ecosystem/release-1.12.0.json`, `tests/test_releases.py`.

**Files modified:** `whatsduo/core/models.py`, `whatsduo/ui/dialogs.py`,
`whatsduo/ui/main_window.py`, `whatsduo/desktop/dbus_service.py`,
`whatsduo/app.py`.

**Technical details**

- A signed release payload contains a canonical manifest, its base64 Ed25519
  signature and a format marker. The manifest includes a numeric version,
  date, bounded notes, a bare HTTPS release page and a trusted key id.
- `fetch_signed_release()` performs one bounded GET (64 KiB cap, 10s timeout),
  allows HTTPS manifest URLs (or loopback HTTP for local tests), rejects
  credentials/fragments/invalid ports and redirects that change scheme, leave
  HTTPS or change the HTTPS origin, and sanitises HTTP/JSON errors. It is called
  **only** from the dialog's **Check now** button.
- `verify_signed_release()` checks the signature and trusted key before any
  version, note or URL is exposed. The dialog shows a bounded result and can
  open only the verified HTTPS release page. Nothing is downloaded or
  installed automatically; no telemetry, account id, cookie or credential is
  sent.
- `AppSettings.update_manifest_url` is bounded and non-secret; the default is
  empty, so update checks are off until the user configures a URL in
  Preferences → About or the update dialog. D-Bus `CheckForUpdates()` opens
  the dialog but does not perform a network request by itself.
- `scripts/sign-release.py` signs maintainer-supplied release manifests with a
  `0600` private key. The shipped example manifest is signed with an ephemeral
  key whose private half was discarded.

## 4. D-Bus activation and Linux packaging validation

**Files created:** `packaging/org.whatsduo.WhatsDuo.service`,
`scripts/validate-packages.sh`, `scripts/verify-ecosystem.py`,
`.github/workflows/packages.yml`.

**Files modified:** `scripts/build-deb.sh`, `packaging/whatsduo.spec`,
`packaging/PKGBUILD`, `packaging/snapcraft.yaml`,
`packaging/org.whatsduo.WhatsDuo.yml`,
`packaging/AppImage/build-appimage.sh`, `tests/test_packaging.py`.

**Technical details**

- A real D-Bus activation service file declares
  `Name=org.whatsduo.WhatsDuo` and `Exec=/usr/bin/whatsduo`. Every packaging
  recipe now installs it under `share/dbus-1/services/`; the DEB build is
  asserted to contain it.
- `scripts/validate-packages.sh` checks Python/shell syntax, signed ecosystem
  examples, version single-sourcing, desktop/AppStream/service metadata, YAML
  recipes when PyYAML is available, RPM spec parsing when `rpmspec` is
  available, and a fresh DEB build with correct version, dependency metadata,
  service file and no `__pycache__`.
- `.github/workflows/packages.yml` runs this harness on pushes/PRs, installs
  `cryptography`, `PyYAML` and `rpm`, and uploads the validated DEB artifact.
- Flatpak/Snap/RPM/Arch/AppImage recipes are now syntax/metadata-checked where
  tools permit, but full install-testing on real distributions remains a
  manual Phase 5b item.

## 5. Dependencies introduced

**None at runtime.** Signing uses the already-declared `cryptography>=42`;
package parsing uses `zipfile`, `json`, `hashlib`, `base64` and `urllib` from
the standard library. `PyYAML` and `rpm` are optional CI/validation tools, not
application dependencies. `libsecret-tools` remains recommended, not required.

## 6. Tests performed

- Pure-Python package tests: build/verify, manifest/signature/content
  tampering, untrusted keys, app-version range, forbidden permissions, ZIP
  symlink/unexpected-member rejection, bounded theme tokens, bundled examples,
  absence of private keys and absence of plugin-code execution primitives.
- Pure-Python release tests: signature-before-disclosure, tampered payloads,
  untrusted keys, strict manifest/release URLs, bounded one-GET fetch, response
  cap, malformed JSON, sanitised HTTP errors and unsafe redirects.
- Pure-Python ecosystem tests: atomic `0600`/`0700` storage, explicit grants,
  read-only panels, count-only notification hook, signed theme apply/reload/
  clear, post-install tamper rejection, removal, corrupt-registry quarantine
  and no secret/session fields in metadata.
- Headless Qt tests: custom theme overlay/restore, plugin dialog install/enable/
  apply/restore, missing-consent rejection, exact disclosure, and update-dialog
  verification before metadata display.
- Existing model/config/backup/account/secure-wipe/session/UI/D-Bus/packaging
  tests updated for the additive setting, shortcut, D-Bus slots, plugin panels,
  Preferences URL and packaging validation.
- `compileall`, `bash -n`, DEB build, signed-example verification,
  `git diff --check`, and the full no-Qt / stub-Qt pytest suites.
- Final full-suite results: **no-Qt `149 passed, 6 skipped`** and **stub-Qt
  `216 passed`**. `compileall`, `bash -n`, signed-example verification,
  `./scripts/validate-packages.sh` (including YAML recipe parsing and a fresh
  DEB build), and `git diff --check` all passed. The harness reported
  `Packaging validation passed: pkg/validation/whatsduo_1.12.0_all.deb`.

## 7. Known limitations

- This is a **declarative plugin format**, not an executable-plugin SDK. A
  future code-plugin SDK requires OS-level confinement (Flatpak, bubblewrap,
  AppArmor or equivalent), a separate ADR and a threat model before enabling
  third-party code.
- No network plugin/theme marketplace, plugin repository, automatic plugin
  updates, automatic application updates, release hosting, key rotation or
  signed binary distribution is implemented. Update checks are user-initiated
  and informational only.
- Bundled example trust anchors are development keys with discarded private
  halves. Production distributors must replace them with keys they control.
- The update checker does not honour WhatsDuo's QtWebEngine proxy flags; it
  uses Python's `urllib` system proxy environment and default TLS verification.
- D-Bus activation requires the app to be installed at `/usr/bin/whatsduo`;
  source checkouts and AppImage runs do not provide system activation.
  Flatpak/Snap recipes install the same service file, but their sandboxed
  launch paths and bus proxies need package-specific activation validation.
- Non-DEB packages are not install-tested on real Fedora/Arch/Snap/Flatpak
  systems. Live QtWebEngine, accessibility and performance validation remain
  manual.
- Secure wipe still cannot defeat SSD wear levelling, journaling, snapshots or
  copy-on-write filesystems. Chromium session cookies remain unencrypted during
  normal use.

## 8. User documentation

- [`docs/USER_GUIDE.md`](USER_GUIDE.md): signed packages, plugin manager,
  theme packages, update checks, shortcut and D-Bus commands.
- [`docs/RESTRICTIONS.md`](RESTRICTIONS.md): declarative-plugin boundary and
  explicit non-goals.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md): ADR-21 and ADR-22.
- [`docs/TESTING.md`](TESTING.md): automated Phase 5a coverage and manual
  checklist items 39–44.
- [`docs/ASSESSMENT.md`](ASSESSMENT.md) and `README.md`: Phase 5a status and
  remaining Phase 5b work.
- `examples/ecosystem/README.md`: package formats and maintainer signing
  workflow.

## 9. Per-feature file summary

| Feature | Created | Modified |
| --- | --- | --- |
| Signing primitives | `core/signing.py` | — |
| Signed packages | `core/signed_packages.py`, `ecosystem/keys.py`, example packages/scripts | — |
| Plugin manager | `core/ecosystem.py` | `core/models.py`, `desktop/theme.py` |
| Plugin/theme UI | `ui/plugin_dialog.py` | `ui/main_window.py`, `ui/dialogs.py`, `app.py`, `desktop/dbus_service.py` |
| Verified updates | `core/releases.py`, `ui/update_dialog.py`, `scripts/sign-release.py` | `core/models.py`, `ui/dialogs.py`, `ui/main_window.py`, `desktop/dbus_service.py`, `app.py` |
| Packaging/release | `packaging/org.whatsduo.WhatsDuo.service`, `scripts/validate-packages.sh`, `.github/workflows/packages.yml` | DEB/RPM/Arch/Snap/Flatpak/AppImage recipes, `tests/test_packaging.py` |
| Automated tests | `test_signed_packages.py`, `test_releases.py`, `test_ecosystem.py`, `test_phase5_qt.py` | `test_models.py`, `test_config.py`, `test_desktop.py`, `test_ui_smoke.py`, `test_packaging.py` |
| Docs / release | `PHASE5_IMPLEMENTATION.md` | `README.md`, `CHANGELOG.md`, `ASSESSMENT.md`, `ARCHITECTURE.md`, `RESTRICTIONS.md`, `USER_GUIDE.md`, `TESTING.md`, AppStream/RPM/DEB/Snap metadata |

## 10. Subsequent UI layout change

The fixed-width left sidebar described in earlier phase reports was replaced by
a grouped top navigation bar. The menu actions, account buttons and signed
`ui.panel` widgets were moved to the top menu bar, horizontal account strip and
plugin-panel strip respectively. `Alt+S` and the `toggle_sidebar` configuration
key are retained for compatibility but now collapse the navigation rows. The
Phase 5a package format, verification rules and permission allowlist are
unchanged.
