# WhatsDuo

A lightweight, privacy-focused **Linux messaging workspace** for multiple
WhatsApp Web accounts — not just a browser wrapper. Built with Python and
PyQt6/QtWebEngine.

> Version 1.17.0 is the **Phase 10 local configuration & state conformance audit**
> release (Phase 1 shipped as 1.7.0, Phase 2 as 1.8.0, Phase 3 as 1.9.0,
> Phase 4a as 1.10.0, Phase 4b as 1.11.0, Phase 5a as 1.12.0, Phase 6 as
> 1.13.0, Phase 7 as 1.14.0, Phase 8 as 1.15.0 and Phase 9 as 1.16.0). See
> [`docs/ASSESSMENT.md`](docs/ASSESSMENT.md) for the full architecture review
> and roadmap, and
> [`docs/PHASE1_IMPLEMENTATION.md`](docs/PHASE1_IMPLEMENTATION.md),
> [`docs/PHASE2_IMPLEMENTATION.md`](docs/PHASE2_IMPLEMENTATION.md),
> [`docs/PHASE3_IMPLEMENTATION.md`](docs/PHASE3_IMPLEMENTATION.md), and
> [`docs/PHASE4_IMPLEMENTATION.md`](docs/PHASE4_IMPLEMENTATION.md),
> [`docs/PHASE4B_IMPLEMENTATION.md`](docs/PHASE4B_IMPLEMENTATION.md), and
> [`docs/PHASE5_IMPLEMENTATION.md`](docs/PHASE5_IMPLEMENTATION.md), and
> [`docs/PHASE6_IMPLEMENTATION.md`](docs/PHASE6_IMPLEMENTATION.md), and
> [`docs/PHASE7_IMPLEMENTATION.md`](docs/PHASE7_IMPLEMENTATION.md), and
> [`docs/PHASE8_IMPLEMENTATION.md`](docs/PHASE8_IMPLEMENTATION.md), and
> [`docs/PHASE9_IMPLEMENTATION.md`](docs/PHASE9_IMPLEMENTATION.md), and
> [`docs/PHASE10_IMPLEMENTATION.md`](docs/PHASE10_IMPLEMENTATION.md) for
> exactly what was added, tested and deferred in each phase.

## Quick Start — Ubuntu / Linux

Copy and paste. You do **not** need to know Python, virtual environments or
Git internals, and nothing here needs `sudo` except the one-off package
install below.

**One-time prerequisites** (skip if `git --version` already works):

```bash
sudo apt update && sudo apt install -y git python3 python3-venv
```

### Install — HTTPS (recommended)

```bash
git clone https://github.com/mchkhawarshahzad/WhatsDuo.git ~/WhatsDuo && ~/WhatsDuo/scripts/install.sh
```

### Install — SSH

For you if you have a GitHub SSH key configured:

```bash
git clone git@github.com:mchkhawarshahzad/WhatsDuo.git ~/WhatsDuo && ~/WhatsDuo/scripts/install.sh --ssh
```

Both commands install into `~/WhatsDuo`, create the Python environment,
install the dependencies and add the app-menu launcher. They never run as
root and never touch anything already in the directory.

Preview every step first with no changes made:

```bash
~/WhatsDuo/scripts/install.sh --dry-run
```

### Update

```bash
~/WhatsDuo/scripts/update.sh
```

Fast-forwards your existing checkout and refreshes the dependencies. It
refuses to run if you have local changes, never resets or rewrites your
history, never switches branches, and never deletes your accounts, QR
logins, cookies, settings or downloads.

### Launch

```bash
~/WhatsDuo/.venv/bin/python -m whatsduo
```

Or open **WhatsDuo** from your app menu / Activities overview.

### Install the desktop launcher on its own

Only needed if you installed with `--no-launcher`, or the icon is missing:

```bash
~/WhatsDuo/scripts/install-user-desktop.sh
```

Log out and back in if the icon does not appear straight away.

### Uninstall (keeps your data)

```bash
~/WhatsDuo/scripts/uninstall.sh
```

Removes the application and the app-menu entry. Your accounts, QR logins,
cookies, settings and downloads are **not** deleted — they live outside the
install directory. Use `--dry-run` to preview, `--yes` when scripting.

### Where your data lives

| What | Where |
| --- | --- |
| Accounts, QR logins, cookies, downloads, history | `~/.local/share/WhatsDuo` |
| Settings and shortcuts | `~/.config` |
| The application itself | `~/WhatsDuo` |

Installing, updating and uninstalling only ever change the last row.

> Updating a checkout on **another machine over SSH** is a different tool:
> [`scripts/update-over-ssh.sh`](scripts/update-over-ssh.sh), not
> `scripts/update.sh`. See [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md).

## Features

- **Isolated multi-account sessions** — one `QWebEngineProfile` per account in
  a `0700` directory; lazy loading, non-destructive idle page freezing,
  automatic failed-load/renderer recovery, configurable cache budget and a real
  "Free RAM" action.
- **Per-account settings** — load on startup, mute, custom notification sound,
  hide previews, accent colour, and remembered camera/microphone/clipboard
  permission decisions.
- **Native Linux notifications** — D-Bus `org.freedesktop.Notifications` with
  a working **Open chat** action, per-account grouping, `notify-send` and tray
  fallbacks, and an in-app notification centre/history.
- **Focus mode** — manual or scheduled quiet hours (including overnight).
- **Security baseline** — PIN lock with inactivity timeout, privacy mode,
  preview redaction, PBKDF2 verifier (no plaintext PIN), explicit permission
  consent, Secret Service adapter, AES-256-GCM encrypted configuration
  backups, best-effort secure cache/session wipe, permission audit with revoke
  controls, and **telemetry disabled by default**.
- **Desktop integration** — system tray with account switching, configurable
  close/minimise/start-hidden behaviour, XDG autostart, light/dark/system
  theme, desktop entry + AppStream metadata, and a D-Bus app service for
  system-wide shortcut binding (works on Wayland).
- **Productivity** — customisable in-app shortcuts, download manager with
  custom directory, multiple windows / mini always-on-top chat window,
  searchable/filterable notification centre, in-page find, clipboard-only
  message templates, local account reminders, and exact-host external-link
  handling.
- **Opt-in per-account process isolation** — one worker process per account
  with its own Chromium flags/profile and a real per-account proxy, capability
  negotiation over bounded JSON IPC, and separate worker windows. The default
  embedded views remain unchanged and use only the global proxy.
- **Official-API Matrix prototype** — token verification and joined-room-ID
  listing via two official Client-Server endpoints, exact disclosure, Secret
  Service token storage and an honest capability matrix; no message content is
  read or sent. This is not a full Matrix client.
- **Consent-gated AI text tools** — offline deterministic text cleanup by
  default; optional OpenAI-compatible rewrite/translation only on text you
  paste, with an exact request-body preview, per-request consent, a separate
  AI capability matrix and Secret Service–stored API keys. No conversation
  content is read or injected.
- **Honest capability model** — messenger and AI provider abstractions with
  explicit capability matrices; restricted features are documented, never
  faked.
- **Signed local ecosystem (Phase 5a)** — Ed25519-verified declarative panel
  and theme packages, explicit per-permission consent, read-only panels in the
  top navigation bar, bounded theme tokens, and re-verification before every
  use. No third-party plugin code is executed.
- **Explicit verified update checks (Phase 5a)** — a user-configured signed
  release manifest is fetched and verified only after **Check now**; release
  notes and a bare HTTPS link appear only after verification. No automatic
  download, install or telemetry.
- **GitHub Releases update discovery (Phase 3)** — **Settings → Check for
  updates** discovers releases from this project's own GitHub Releases page by
  default, so no manifest URL is ever required. Stable and optional beta
  channels, correct semantic-version comparison with downgrade/draft
  protection, release date and notes, supported architecture, published Linux
  packages and their SHA-256 checksums. Discovery only *locates* a release: the
  signed manifest is then checksum-checked and signature-verified against the
  pinned release key, and a release with no verifiable manifest is never
  offered. Cached results are replayed without the network and are always
  labelled as cached rather than freshly verified. See
  `docs/GITHUB_UPDATES.md`.
- **WhatsApp Business Cloud API — verify only (Phase 2)** — **Tools →
  WhatsApp Business API** verifies a permanent token against the fixed
  `graph.facebook.com` origin and shows the phone number's verified name,
  account status and quality rating, plus (optionally) the account's phone
  numbers and approved template names. **It sends and receives no messages**:
  GET requests only, no `POST`, no webhook, no `/{id}/messages`, and no
  message bodies, chat content or contacts are read. The token lives only in
  Secret Service, is never written to config, backups or logs, and the
  capability matrix declares no message-content access. See
  `docs/WHATSAPP_BUSINESS_API.md`.
- **Packaging validation (Phase 5a)** — signed-example verification, DEB
  content checks, version single-sourcing, D-Bus activation and Linux recipe
  syntax checks in `./scripts/validate-packages.sh` and CI.
- **Command Center and workspaces (Phase 6)** — a `Ctrl+K` fuzzy command
  palette over a central registry, eleven-tab Command Center, versioned atomic
  local state files, non-destructive workspace profiles with per-workspace
  account views, theme/focus/notification/shortcut/startup/window settings,
  example profiles and a tray workspace menu. Switching a workspace never
  deletes or re-creates an account's Chromium profile or QR login.
- **Observable reliability and performance (Phase 6)** — user-initiated DNS,
  TLS, HTTPS, proxy and page-state diagnostics with certificate verification;
  bounded session-recovery history and policy; low-frequency idle-aware memory,
  CPU, renderer, cache, download and startup sampling; JSON export and honest
  per-account/unassigned renderer reporting. No DOM access, JavaScript
  injection, chat data or TLS bypass is used.
- **Local health reports (Phase 7)** — user-initiated, bounded JSON and
  Markdown reports from observable local state; a standalone no-Qt CLI
  verifier for schema, bounds, required sections and privacy invariants;
  a Command Center Health Report tab, command/shortcut/D-Bus/Preferences
  integration, and a static capability-boundary scan. Reports make no
  network request and omit account identifiers, chat content, credentials,
  cookies, tokens, notification bodies and absolute home paths.
- **Local data lifecycle (Phase 8)** — user-initiated, bounded retention
  controls for known local JSON histories, a dry-run/apply audit plan, a tenth
  Command Center **Data Lifecycle** tab, JSON/Markdown reports and a standalone
  no-Qt CLI with `Ctrl+Shift+Y`, command, D-Bus and Preferences integration.
  Applying retention rewrites only known bounded history fields atomically;
  accounts, QR logins, Chromium profiles, cookies, caches, downloads, chat
  content, credentials and quarantine files are never deleted. Dry-run is the
  default and no network request, telemetry or background job is added.
- **Local session integrity (Phase 9)** — user-initiated, bounded audits of
  local account profile directory shape, POSIX permissions, symlinks,
  shared-path risks, orphan directories, known state-file modes and quarantine
  files; dry-run by default with explicit `0700` directory-permission
  normalisation, an eleventh Command Center **Session Integrity** tab,
  JSON/Markdown reports and a standalone no-Qt CLI with `Ctrl+Shift+O`,
  command, D-Bus and Preferences integration. Chromium profile contents,
  cookies, caches, chat content and credentials are never read or modified;
  quarantine files and orphan directories are preserved. No network request,
  telemetry or background job is added.
- **Local configuration conformance (Phase 10)** — user-initiated, bounded
  audits of configuration shape, typed settings, shortcut keys, known local
  JSON state schemas, file modes, quarantine files and encrypted backup
  metadata; dry-run by default with explicit `0600` known-file permission
  normalisation, a twelfth Command Center **Config Conformance** tab,
  JSON/Markdown reports and a standalone no-Qt CLI with `Ctrl+Shift+G`,
  command, D-Bus and Preferences integration. Encrypted backups are never
  decrypted; file contents, Chromium profile contents, cookies, caches, chat
  content and credentials are never read or modified; quarantine and backup
  files are preserved. No network request, telemetry or background job is added.
- **Local automation (Phase 6)** — priority-based notification routing over
  observable context only, per-workspace notification policy/account mute,
  timezone-aware schedules with deterministic conflict handling and manual
  override, and D-Bus actions for the palette, Command Center, workspace
  switching, insight panels and schedule resumption. All scheduling is local;
  there is no telemetry or automatic external request.

### What this app does **not** do

WhatsApp Web exposes no supported API for message content or chat metadata,
so the following are **not offered**: quick reply from notifications, global
chat search, chat folders/pins, unread *chat* filters, compose-box template
insertion, conversation reminders, message-content summarisation/translation/
transcription, or per-account proxies within one process. Templates are
clipboard-only, reminders are local account reminders, and the find bar searches
the rendered page via `QWebEngineView.findText()` — none of these read WhatsApp
conversation data. Encrypted backups contain WhatsDuo configuration only —
not WhatsApp chats, Chromium session cookies or downloaded files — and secure
wipe is best effort, not a guarantee on SSD/CoW/snapshot filesystems.
QtWebEngine session cookies are not encrypted on disk. Optional consent-gated
AI text tools operate only on text you paste into their own dialog; they do
not read conversations, inject results or send anything automatically. No
automatic third-party requests are made beyond WhatsApp Web and links you
explicitly open; external AI requests require per-request consent. Update checks make a
network request only when you open **Settings → Check for updates** and press
**Check now** — by default to this project's GitHub Releases page, or to a
manifest URL you configure yourself; plugins/themes are local declarative
data, not executable code, and there is no marketplace or automatic
application update. The optional WhatsApp Business Cloud API integration is
verification and inventory only: it reads account metadata over `GET` and can
never send or receive a message. Phase 6 diagnostics
report only observable OS, QtWebEngine and app state: they do not read chat
content, inject JavaScript, infer WhatsApp login state, bypass TLS validation
or send telemetry. Performance renderer attribution is best effort; unassigned
renderers are reported separately rather than guessed. Workspace schedules and
notification routing are local and user-controlled; no cloud service, device
identifier or account credential is used.
See [`docs/RESTRICTIONS.md`](docs/RESTRICTIONS.md).

## Install

Most users want the [Quick Start](#quick-start--ubuntu--linux) above — it is
the shortest path and needs no background. This section covers the scripts,
the manual steps and the packaging route.

### Scripts

| Script | Purpose |
| --- | --- |
| `scripts/install.sh` | One-command install: detects your distro, checks and installs prerequisites, clones, builds the environment and adds the launcher. Refuses to run as root and never overwrites an existing directory. |
| `scripts/update.sh` | Updates an existing checkout on **this** machine: clean check, fetch, fast-forward, refresh dependencies. Never resets, cleans, force-pulls or switches branches. |
| `scripts/uninstall.sh` | Removes the application and launcher while **keeping** user data. |
| `scripts/install-user-desktop.sh` | Installs (or `--uninstall`s) just the app-menu entry and icon. |
| `scripts/update-over-ssh.sh` | Updates a checkout on **another machine over SSH** — a different job from `scripts/update.sh`. |

Run any of them with `--help` for the full option list, or `--dry-run` to
see exactly what would happen without changing anything.

### From source (manual)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m whatsduo      # or: .venv/bin/python whatsduo.py
./scripts/install-user-desktop.sh # optional: Ubuntu app-menu/dock launcher
```

To update this checkout later:

```bash
./scripts/update.sh
```

For remote source checkouts, see `docs/USER_GUIDE.md` → *Updating a source
checkout over SSH* (`scripts/update-over-ssh.sh`).

### Debian / Ubuntu

```bash
./scripts/build-deb.sh
sudo dpkg -i ./pkg/whatsduo_1.17.0_all.deb && sudo apt -f install -y
```

Flatpak, Snap, RPM, Arch and AppImage recipes live in `packaging/` and are
**syntax/metadata validated** by `./scripts/validate-packages.sh` and CI, but
are not install-tested on real distributions. Full instructions, configuration
paths, shortcuts and troubleshooting:
[`docs/USER_GUIDE.md`](docs/USER_GUIDE.md).

## Development

```bash
.venv/bin/pip install -r requirements-dev.txt
QT_QPA_PLATFORM=minimal .venv/bin/python -m pytest tests
python -m compileall -q whatsduo whatsduo.py windows
```

Domain tests are pure Python and need no display; Qt tests skip themselves
when the Qt runtime is unavailable. Manual desktop checklist:
[`docs/TESTING.md`](docs/TESTING.md).

## Documentation

| Document | Contents |
| --- | --- |
| `docs/ASSESSMENT.md` | Existing feature inventory, gap analysis, architecture review, priority matrix, roadmap, config changes, security assessment, performance plan, testing strategy |
| `docs/ARCHITECTURE.md` | Architecture decision records (ADR-1 … ADR-31) and remaining Phase 5b design work |
| `docs/RESTRICTIONS.md` | Exactly what WhatsApp Web / QtWebEngine do and do not expose |
| `docs/PHASE1_IMPLEMENTATION.md` | Phase 1 files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE2_IMPLEMENTATION.md` | Phase 2 files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE3_IMPLEMENTATION.md` | Phase 3 files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE4_IMPLEMENTATION.md` | Phase 4a consent-gated AI files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE4B_IMPLEMENTATION.md` | Phase 4b process isolation, per-account proxies and official-API Matrix prototype: files, details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE5_IMPLEMENTATION.md` | Phase 5a signed declarative ecosystem, capability-gated manager/UI, explicit verified update checks, D-Bus activation and packaging validation: files, details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE6_IMPLEMENTATION.md` | Phase 6 command registry/palette, workspace profiles, diagnostics, recovery, performance, notification routing, schedules, Qt/D-Bus integration, tests and limitations |
| `docs/PHASE7_IMPLEMENTATION.md` | Phase 7 local health report domain, JSON/Markdown exports, standalone verifier, Qt/D-Bus/Preferences integration, privacy invariants, tests and limitations |
| `docs/PHASE8_IMPLEMENTATION.md` | Phase 8 bounded local history retention, dry-run/apply audit plan, standalone verifier, Qt/D-Bus/Preferences integration, tests and limitations |
| `docs/PHASE9_IMPLEMENTATION.md` | Phase 9 local session/profile integrity audit, explicit directory-permission normalisation, standalone verifier, tests and limitations |
| `docs/PHASE10_IMPLEMENTATION.md` | Phase 10 local configuration/state conformance audit, explicit known-file permission normalisation, standalone verifier, tests and limitations |
| `docs/UI_LIFETIME_AND_LAYOUT_FIX.md` | Command Center signal-lifetime crash fix and bounded scroll-safe Command Center/Preferences layouts |
| `docs/PHASE1_10_GAP_AUDIT.md` | Phase 1–10 gap audit, context-safe signal lifetime fixes, Qt API shadowing fixes, regression tests and validation |
| `docs/USER_GUIDE.md` | Installation, configuration, shortcuts, D-Bus commands, troubleshooting |
| `docs/NOTIFICATION_TROUBLESHOOTING.md` | Desktop notification delivery path, diagnostics reason codes, Ubuntu GNOME checklist and Wayland/X11/KDE/dunst compatibility |
| `docs/ACCOUNT_SIDEBAR.md` | Contextual account sidebar: sections, non-destructive controls, privacy rules, persistence/responsive behaviour, tests and screenshots |
| `docs/GITHUB_UPDATES.md` | GitHub Releases update discovery: official source by default, stable/beta channels, the discover → checksum → signature trust chain, rejection and rate-limit behaviour, caching and freshness labelling, custom manifest sources and what is deliberately not implemented |
| `docs/WHATSAPP_BUSINESS_API.md` | WhatsApp Business Cloud API verification and inventory: fixed `graph.facebook.com` origin, GET-only guarantee, endpoint list, capability matrix, Secret Service token handling, bounds, sanitised errors and what is deliberately not implemented |
| `docs/TESTING.md` | Automated + manual test strategy |
| `CHANGELOG.md` | Version history |

## License

MIT — see [`LICENSE`](LICENSE). Developed by SamraLabs.
