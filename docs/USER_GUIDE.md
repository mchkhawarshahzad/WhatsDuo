# WhatsDuo user guide (v1.17.0)

## Install

### Quick start (Ubuntu / Linux)

You do not need to know Python, virtual environments or Git internals.
Copy and paste each block in order.

**One-time prerequisites** (skip if `git --version` already works):

```bash
sudo apt update && sudo apt install -y git python3 python3-venv
```

**Install — HTTPS (recommended):**

```bash
git clone https://github.com/mchkhawarshahzad/WhatsDuo.git ~/WhatsDuo && ~/WhatsDuo/scripts/install.sh
```

**Install — SSH** (needs a GitHub SSH key):

```bash
git clone git@github.com:mchkhawarshahzad/WhatsDuo.git ~/WhatsDuo && ~/WhatsDuo/scripts/install.sh --ssh
```

**Update an existing install:**

```bash
~/WhatsDuo/scripts/update.sh
```

**Launch:**

```bash
~/WhatsDuo/.venv/bin/python -m whatsduo
```

Or open **WhatsDuo** from the app menu / Activities overview.

**Install the desktop launcher on its own** (only if it is missing):

```bash
~/WhatsDuo/scripts/install-user-desktop.sh
```

**Uninstall without deleting your data:**

```bash
~/WhatsDuo/scripts/uninstall.sh
```

Preview any of these first with `--dry-run`, and answer non-interactively
with `--yes`.

### What the installer does

1. Refuses to run as root or under `sudo` — WhatsDuo is installed per-user.
2. Detects your distribution from `/etc/os-release` (Debian/Ubuntu, Fedora/
   RHEL, Arch) and reports the package manager it found.
3. Checks for `git`, `python3` and virtual-environment support, and offers
   to install anything missing.
4. Reports QtWebEngine runtime libraries that are missing from your
   distribution, with the exact command to install them. It prints the
   command; it does not run it for you.
5. Clones into the target directory — or, if a checkout is already there,
   finishes the setup in place or hands off to `scripts/update.sh` instead
   of cloning over it.
6. Creates `.venv` and installs `requirements.txt`.
7. Installs the per-user app-menu launcher (skip with `--no-launcher`).

It never writes into a directory that already exists and is not a WhatsDuo
checkout, and it never touches your accounts, QR logins, cookies, settings
or downloads.

### Prerequisites

| Requirement | Debian / Ubuntu | Fedora / RHEL | Arch |
| --- | --- | --- | --- |
| Git | `git` | `git` | `git` |
| Python 3 | `python3` | `python3` | `python` |
| venv support | `python3-venv` | included | included |
| Qt WebEngine | `libqt6webengine6` + platform plugins (see below) | `qt6-qtwebengine` | `qt6-webengine` |

QtWebEngine additionally needs, depending on your release: `libasound2`,
`libnss3`, `libxcomposite1`, `libxdamage1`, `libxrandr2`, `libgbm1`,
`libxkbcommon0`, `libcups2`, `libpango`, `libatk` and `libdbus-1`. Recent
Ubuntu releases renamed several of these with a `t64` suffix (for example
`libasound2t64`), which is why the installer reports rather than installs
them. The full list is printed by:

```bash
~/WhatsDuo/scripts/install.sh --dry-run
```

Optional tools: `libnotify-bin` / `libnotify` (notification fallback),
`libsecret-tools` / `libsecret` (Secret Service status), and any of
`canberra-gtk-play`, `paplay`, `pw-play`, `aplay` or `ffplay` for custom
notification sounds. `python3-cryptography` is required only for encrypted
backups and is included by `requirements.txt` and the DEB dependencies.

System packages are also fine if you prefer them over the virtual
environment (Debian/Ubuntu: `python3-pyqt6`, `python3-pyqt6.qtwebengine`,
`python3-cryptography`; Fedora: `python3-pyqt6`,
`python3-pyqt6-webengine`, `python3-cryptography`; Arch: `python-pyqt6`,
`python-pyqt6-webengine`, `python-cryptography`).

### Updating

```bash
~/WhatsDuo/scripts/update.sh
```

`scripts/update.sh` works from your existing checkout and, in order:

1. Verifies the directory is a Git checkout of WhatsDuo.
2. Refuses to continue if there are **uncommitted or untracked changes**,
   listing them by name. Nothing is stashed, cleaned or overwritten.
3. Determines the current branch (or the `--ref` you pass; required if HEAD
   is detached).
4. Fetches from your configured `origin` — whatever URL it uses, HTTPS or
   SSH — without changing it.
5. Fast-forwards with `git merge --ff-only`. If the branches have diverged
   it stops and explains, rather than forcing anything.
6. Prints the old and new version.
7. Refreshes `.venv` from `requirements.txt` (skip with `--skip-deps`).

It never runs `git reset`, `git clean`, `git push --force`, `git checkout`
or `git stash`, never switches branches, and never deletes account profiles,
QR sessions, cookies, configuration or downloads — those all live outside
the checkout. It will not start a second copy of WhatsDuo if one is already
running (use `--launch` to start it when it is not).

Useful options:

```bash
~/WhatsDuo/scripts/update.sh --dry-run          # show the plan, change nothing
~/WhatsDuo/scripts/update.sh --ref main         # fast-forward a specific ref
~/WhatsDuo/scripts/update.sh --skip-deps        # code only, no pip
~/WhatsDuo/scripts/update.sh --launch           # start it afterwards if idle
~/WhatsDuo/scripts/update.sh --git-url <url>    # fetch elsewhere, origin untouched
```

> **Different tool:** `scripts/update-over-ssh.sh` updates a checkout on
> *another machine over SSH*. It is not the local update command — see
> [Updating a source checkout over SSH](#updating-a-source-checkout-over-ssh).

### Uninstalling without deleting your data

```bash
~/WhatsDuo/scripts/uninstall.sh
```

Removes the application checkout and the app-menu entry only. It refuses to
run as root, refuses paths that are not a WhatsDuo installation, refuses
`/` and your home directory, and asks for confirmation — with no
interactive terminal it requires an explicit `--yes`.

Your data is **kept**, because it lives outside the install directory:

| What | Where |
| --- | --- |
| Accounts, QR logins, cookies, downloads, notification history | `~/.local/share/WhatsDuo` (or `$XDG_DATA_HOME/WhatsDuo`) |
| Settings and shortcuts | `~/.config` (or `$XDG_CONFIG_HOME`) |

Use `--dry-run` to preview, `--keep-launcher` to leave the icon in place.
To also remove that data, use the in-app **Security & backup** screen, or
remove those directories yourself once you are sure.

### Common install and update problems

| Symptom | What to do |
| --- | --- |
| `E: Unable to locate package python3-venv` | Run `sudo apt update` first. On very old Ubuntu releases install `virtualenv` instead. |
| The installer says `do not run this installer as root or with sudo` | Re-run it as your normal user. Everything installs into your home directory. |
| `install.sh` says a directory already exists and is not a WhatsDuo installation | That folder holds something else. Use `--dir` to choose another location, or move it aside. Nothing was changed. |
| `update.sh` refuses with "local changes" | Commit, stash or move the listed files, then re-run. The script will not do it for you. |
| `update.sh` says the branches have diverged | Your local branch and `origin` have both moved. Reconcile manually with `git -C ~/WhatsDuo log --oneline --graph --decorate -10`. The script will never force it. |
| Qt fails with `error while loading shared libraries` or a WebEngine/platform-plugin error | Install the QtWebEngine runtime libraries listed under [Prerequisites](#prerequisites), then log out and back in. |
| The app icon is missing from the app menu | Run `~/WhatsDuo/scripts/install-user-desktop.sh`, then log out and back in. |
| Update finished but the running app looks unchanged | Restart WhatsDuo — the code on disk changed, not the running process. |
| Something else | See the full [Troubleshooting](#troubleshooting) section below, [`docs/TESTING.md`](TESTING.md) for the manual checklist, and [`docs/NOTIFICATION_TROUBLESHOOTING.md`](NOTIFICATION_TROUBLESHOOTING.md) for notification delivery. |

### From source (manual)

Advanced: do the steps yourself instead of running `scripts/install.sh`.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m whatsduo
# or: .venv/bin/python whatsduo.py
```

System packages are also fine (Debian/Ubuntu: `python3-pyqt6`,
`python3-pyqt6.qtwebengine`, `python3-cryptography`; Fedora: `python3-pyqt6`,
`python3-pyqt6-webengine`, `python3-cryptography`; Arch: `python-pyqt6`,
`python-pyqt6-webengine`, `python-cryptography`). Optional system tools:
`libnotify-bin` / `libnotify` (notification fallback), `libsecret-tools` /
`libsecret` (Secret Service status), and any of `canberra-gtk-play`, `paplay`,
`pw-play`, `aplay` or `ffplay` for custom notification sounds.
`python3-cryptography` is required only for encrypted backups and is included
by `requirements.txt` and the DEB dependencies.

### Debian / Ubuntu DEB

```bash
./scripts/build-deb.sh
sudo dpkg -i ./pkg/whatsduo_1.17.0_all.deb
sudo apt -f install -y          # resolve PyQt6 dependencies if needed
whatsduo                        # or launch "WhatsDuo" from the app menu
sudo dpkg -r whatsduo           # removal
```

Other formats (`packaging/`) are **starting points, not yet CI-tested**:
Flatpak manifest, `snapcraft.yaml`, RPM spec, `PKGBUILD`, and an AppImage
build script. See `docs/PHASE1_IMPLEMENTATION.md` for their status.

### Updating a source checkout over SSH

> **This is not the local update command.** To update WhatsDuo on *this*
> machine, run `scripts/update.sh` — see [Updating](#updating).
> `scripts/update-over-ssh.sh` is a separate tool that updates a checkout on
> **another machine** over an SSH connection. It also has nothing to do with
> cloning over SSH (`git clone git@github.com:…`), even though both use SSH.

`scripts/update-over-ssh.sh` updates a clean remote source checkout over SSH.
It fetches from `git@github.com:mchkhawarshahzad/WhatsDuo.git` by default and
fast-forwards the remote checkout's **current branch** with
`git merge --ff-only`. It never resets, cleans, switches branches, or changes
the remote's `origin` URL.

```bash
scripts/update-over-ssh.sh deploy@example.org /opt/WhatsDuo
scripts/update-over-ssh.sh --ref v1.17.0 --skip-deps deploy@example.org /srv/whatsduo
scripts/update-over-ssh.sh --dry-run deploy@example.org /srv/whatsduo
```

- SSH key authentication is assumed; configure non-default ports or users in
  `~/.ssh/config`.
- `REMOTE_DIR` must be an absolute path, and the remote checkout must be clean
  (no uncommitted or untracked files).
- If `.venv/bin/pip` and `requirements.txt` exist, dependencies are refreshed;
  use `--skip-deps` to skip that step.
- `--rebuild-deb` rebuilds the DEB after a successful update. The script does
  not install the package or restart the app.
- `--dry-run` prints the exact remote script without connecting.
- `--git-url` overrides the source Git URL, for example to use a mirror.
- This is a maintainer/deployment helper, not the in-app **Check for updates**
  feature (which only verifies a signed release manifest), and not the local
  `scripts/update.sh` command.

### Ubuntu app menu and dock icon

Packaged installs already ship `org.whatsduo.WhatsDuo.desktop` and the hicolor
SVG. A source checkout does not, so Ubuntu/GNOME may show only the Qt app id
`org.whatsduo.WhatsDuo` and a generic dock icon, with no launchable app-menu
entry. Install a per-user launcher that matches the app id:

```bash
scripts/install-user-desktop.sh
scripts/install-user-desktop.sh --source-dir /path/to/WhatsDuo
scripts/install-user-desktop.sh --dry-run
scripts/install-user-desktop.sh --uninstall
```

The helper writes `~/.local/share/applications/org.whatsduo.WhatsDuo.desktop`
(or `$XDG_DATA_HOME/applications/...`) and copies `whatsduo.svg` into the user's
hicolor icon theme. It uses the checkout's `.venv/bin/python` by default;
`--python` overrides the interpreter and `--data-dir` overrides the XDG data
directory. Restart WhatsDuo after installing; log out and back in if GNOME
Shell keeps a cached generic icon.

## First run

1. The app creates one account named **Personal**. Click it and scan the QR
   code with WhatsApp on your phone (Linked devices).
2. `+ Add account` creates another **fully isolated** Chromium profile. Each
   account has its own cookies, cache, notification settings and permission
   decisions.
3. Existing v1.6.2 `accounts.json` files are migrated automatically; your
   profile directories (and therefore QR logins) are preserved.

Configuration lives at `$XDG_DATA_HOME/WhatsDuo/config.json` (default
`~/.local/share/WhatsDuo/`), mode `0600`; session directories are `0700`.
Schema v2 adds optional `templates` and `reminders` arrays and non-secret AI
preferences to the v1 document. Migration is additive: existing accounts,
profile directories, QR logins, settings, notification history and PIN
verifiers are preserved. Template and reminder text stays local in this file;
no AI prompt, result or API key is written here. AI provider keys live only in
the freedesktop Secret Service.

## Top navigation bar

WhatsDuo uses a top navigation bar instead of a left sidebar. The menu bar
groups actions into **Accounts**, **Chat**, **Workspaces**, **Switch workspace**,
**Command Center**, **Tools**, **View**, **Settings** and **Help**. The account
strip below it scrolls horizontally when you have many accounts, so controls
always remain reachable; right-click an account button to open its settings.
A small workspace label shows the active profile. `▲` / `▼` (or `Alt+S`)
collapses the menu and account rows while leaving the compact header visible.
Account button tooltips show each page's state and, when there are unread
notifications, how many belong to that account; the bottom status bar and
shortcut hint have been removed.

| Menu / control | What it does |
| --- | --- |
| Accounts → account buttons | Switch accounts without restarting. `💤` = suspended (unloaded to save RAM). `●n` = that account has *n* unread notifications in the notification centre; the count is per account, never a global total, and only the number is shown — never a title or sender. Right-click opens account settings |
| Accounts → `+ Add account` | Create an isolated account |
| Accounts → Account settings | Rename, per-account notification mute, sound file, preview hiding, colour, load-on-startup, permission policy. When process isolation is enabled, also the account's unauthenticated proxy |
| Accounts → Next / Previous account | Cycle through accounts |
| Accounts → Toggle account panel | Show or hide the contextual account panel on the right (`Alt+Shift+S`) |
| Accounts → Remove active | Delete the account **and** its session directory after teardown; its local reminders are deleted too |
| Chat → Find in page | Search text in the currently rendered page (`Alt+F`); forward/backward, match case, `Esc` to close. Not a global chat search |
| Chat → Notification centre | Bounded local history with text search, account filter, unread-only toggle and copy-selected-text; focus-mode banner, one-click disable, diagnostic desktop-notification test; double-click jumps to the account |
| Chat → Focus mode | Suppress all app notifications (manual or scheduled quiet hours), including reminder notifications |
| Chat → Reload (F5) | Reload the active WhatsApp Web page |
| Chat → Free RAM | Freeze inactive account pages without clearing caches; explicit cache clearing remains in Settings → Security & backup |
| Tools → Templates | Add/edit/delete/search message templates and copy one to the clipboard |
| Tools → Reminders | Add/delete local account reminders, mark them done or clear completed ones |
| Tools → Downloads | File-manager-style card grid with image thumbnails, text snippet previews and type tiles/icons, progress bars, filter, cancel/pause, open file/folder and clear finished |
| Tools → AI text tools | Consent-gated rewrite/translation on text you paste; exact request preview, Secret Service API-key management and clipboard-only results |
| Tools → Isolated processes | Opt-in one-process-per-account workspace with real per-account proxies, capability negotiation and separate worker windows (`Ctrl+Shift+P`) |
| Tools → Matrix API prototype | Verify a Matrix access token and list joined room IDs through two official endpoints; exact disclosure and Secret Service token storage |
| Tools → WhatsApp Business API | Verify a WhatsApp Business Cloud API token, show phone-number status and quality, and optionally list account numbers and template names; GET-only, sends and receives no messages |
| View → Detach to window / Mini chat window | Move the active account into a real second window (mini = small + always-on-top); closing it returns the session |
| View → Lock now | Hide all conversation content behind a PIN |
| Settings → Preferences | All settings (see below) |
| Settings → Security & backup | Encrypted configuration backups, restore, best-effort secure wipe, telemetry policy and permission audit |
| Settings → Plugins & themes | Install local signed declarative packages, grant each permission explicitly, enable read-only panels and apply/restore verified theme tokens (`Ctrl+Shift+E`) |
| Settings → Check for updates | Discover releases from the project's GitHub Releases page (or a custom trusted manifest URL), verify the signed manifest, and report only after **Check now**; stable/beta channel, no automatic download/install |
| Help → About / Quit | Version info / actually quit |
| Plugin-panel strip | Enabled signed `ui.panel` packages render below the account strip as bounded, read-only plain text; at most three panels are displayed |
| `▲` / `▼` toggle | Collapse or show the top navigation rows (also `Alt+S`) |

## Contextual account sidebar

Selecting an account opens a panel on the right of the conversation with that
account's state and its real actions. The WhatsApp Web view stays the primary
workspace; the top navigation bar and the account switcher are unchanged.

* **Overview** — masked identifier (never the raw id), page state, profile
  health, whether the page is loaded, cache size and the active workspace.
* **Controls** — Load/Unload (unload only freezes a hidden page; it never
  clears caches, cookies or the profile), Reload, Open chat (focuses the
  account — individual chats are opened inside WhatsApp Web because no
  chat-selection API exists), toggles for desktop notifications, load-on-startup
  and hidden previews, plus **Account settings…** for sound, colour, proxy and
  permissions.
* **Tools** — shortcuts into Account diagnostics, Session recovery,
  Notification history, Permission audit, Resource usage and Workspace
  visibility.

Collapse it with the header `›` button, **View → Account panel**,
`Accounts → Toggle account panel` in the command palette, or `Alt+Shift+S`.
Because the `›` button disappears with the panel, a thin `‹` button stays at
the right edge of the conversation while the panel is hidden — click it to
bring the panel back. Visibility and width are remembered, the panel is capped
so the conversation keeps at least 560 px, and it auto-collapses on windows
narrower than 900 px (restoring when you widen the window again, without
overriding your own choice; the same `‹` button appears while it is collapsed).
Switching accounts only re-renders the panel — no Chromium profile is
recreated. See [`docs/ACCOUNT_SIDEBAR.md`](docs/ACCOUNT_SIDEBAR.md).

> `Alt+S` is a **different** shortcut: it collapses the top navigation bar.
> The account panel is `Alt+Shift+S`.

## Command Center, workspaces and local intelligence (Phase 6)

### Command palette and Command Center

Press `Ctrl+K` anywhere in the app — including while a WhatsApp Web page has
keyboard focus — to open the command palette. Type part of a command name,
keyword or category (typos are tolerated), use ↑/↓ to move between available
commands, Enter to run one and Escape to close. Recent, frequent and
context-aware suggestions appear when the search box is empty. The palette is
driven by a central command registry: it does not hard-code dialogs or actions,
and unavailable commands are omitted.

The **Command Center** menu (or `Ctrl+Shift+K`) opens twelve tabs:

| Tab | What it contains |
| --- | --- |
| Overview | Active workspace, plus your recent and frequent commands. Panel shortcuts live in the menus and in `Ctrl+K` rather than in a button row on this tab |
| Workspaces | Create, rename, duplicate, delete, capture, switch and edit workspace profiles |
| Network Intelligence | User-initiated DNS/TLS/HTTPS/proxy/page-state diagnostics, timelines, history and JSON export |
| Session Recovery | Bounded recovery events, retry policy, manual reload and per-account history |
| Performance | Low-frequency memory/CPU/renderer/cache/download/startup samples, recommendations and history |
| Automation | Notification routing rules and timezone-aware workspace schedules |
| Health Report | Generate, inspect, export and verify bounded local JSON/Markdown health reports |
| Data Lifecycle | Preview, apply, export and verify bounded local history retention controls |
| Session Integrity | Dry-run local profile/directory integrity audit and explicit permission normalisation |
| Config Conformance | Bounded configuration, shortcut, local state and file-mode conformance audit |
| Privacy | Local-state paths, explicit capability boundaries and links to the restriction/user guides |
| Settings | Current Phase 6–10 policy limits and the related Preferences tabs |

Every tab scrolls independently on small displays; use the tab-strip arrow
buttons when there are more tabs than fit. Preferences pages use the same
scroll-safe layout, so dense forms such as Shortcuts remain fully reachable
while Save/Cancel stay visible.

Diagnostics, reports and exports are local. No tab reads WhatsApp chat content,
injects JavaScript, infers login/connection state, disables TLS verification or
sends telemetry.

### Workspace profiles

A workspace is a **view and policy** over the same underlying accounts, not a
new Chromium profile. Each profile can define:

* visible account IDs and their order, or `include_all` for every account;
* theme, focus mode, notification policy and per-account mute;
* in-app shortcut overrides;
* startup behaviour (`inherit`, show, hide or minimise) and window layout;
* a preferred account and always-on-top/navigation-bar state.

Use **Workspaces → Command Center → Workspaces** to create, rename, duplicate,
capture the current window, switch or delete a profile. Five example profiles
(Personal, Business, Development, Customer Support, Client Management) are
created on first run without changing the active profile. New accounts are added
to `include_all` profiles automatically. The **Switch workspace** menu and tray
**Workspaces** submenu switch profiles without restarting.

Switching never deletes or re-creates an account, its `0700` profile directory,
cookies or QR pairing. It only changes which accounts are visible and which
local policies apply. A profile with an empty explicit account list shows no
accounts; the last remaining profile cannot be deleted. This is an
application-level view, not OS process isolation — see *Isolated account
processes* for real per-account worker processes.

### Network Intelligence, recovery and performance

* **Network Intelligence** runs DNS, optional proxy TCP, TLS certificate/host,
  HTTPS HEAD and QtWebEngine page-state checks only when you press **Run
  diagnostics** (or invoke a D-Bus method you bound yourself). Results are
  cached per host for the configured interval and include last successful load,
  failure timeline and recovery attempts. Successful DNS/TLS/HTTPS does **not**
  mean WhatsApp Web is logged in; the panel reports observable state only.
  Certificate validation is always on.
* **Session Recovery** records load failures, prolonged loading, blank pages,
  renderer crashes, automatic/manual retries, stable-ready resets and
  limit-reached events. Retries are bounded by Preferences → Intelligence;
  manual reload resets the backoff. Explicit cache/session clearing and account
  removal suppress false blank-page recovery. System alerts are redacted when
  notification previews are hidden.
* **Performance** samples app RSS/CPU, `/proc` renderer memory, cache size,
  downloads, recovery counts, startup time and account load time at a bounded,
  idle-aware interval. Renderers are attributed only from safe `acc-…` command
  line tokens; unassigned renderers are reported separately rather than guessed.
  Recommendations are advisory and never clear a QR login or cache.

### Notification routing and schedules

**Automation** manages two local rule types:

* Priority notification rules match observable account, workspace, type, focus,
  quiet-hours, app-state and notification-priority context. They can control
  desktop popups, sounds, notification-centre routing, suppression and D-Bus
  urgency. Rules never receive message bodies, cookies, tokens or chat state;
  existing preview-redaction settings remain in force.

A fresh install and every `scripts/install.sh` / `scripts/update.sh` run seed
**one** starter rule — *Default routing* — so the pane is never blank. It
matches every observable context and suppresses nothing, so it changes no
routing outcome; it is an editable starting point. The bootstrap runs exactly
once: a rule you delete stays deleted, and rules you already created are never
touched. The same bootstrap runs at startup if it has not run yet, so a
`.deb` install gets it too.
* Timezone-aware schedule rules can switch a workspace, toggle focus/notifications
  or request another local action on selected weekdays, including overnight
  windows. Conflicts are resolved by priority then rule ID, the previous
  workspace can be restored, and every activation is recorded in bounded local
  history. **Manual override** pauses automatic activation; **Resume schedule**
  (also a D-Bus method) clears it.

Preferences → **Intelligence** controls recovery, performance, diagnostics,
routing and scheduler limits. All values are bounded and stored in the existing
schema-v2 `config.json`; other Phase 6 documents are versioned, atomic `0600`
JSON files beside it (`workspaces.json`, `command-usage.json`,
`notification-routing.json`, `workspace-schedules.json`,
`session-recovery.json`, `network-diagnostics.json`,
`performance-history.json`). Corrupt files are quarantined under a sibling
`*.corrupt-*` name, not silently deleted. No cloud sync, telemetry, device
identifier or new runtime dependency is used.

## Notifications

Native freedesktop notifications are delivered over D-Bus with the installed
`org.whatsduo.WhatsDuo` desktop-entry hint, so GNOME can show the correct app
name/icon and keep the popup in its notification list. Clicking one calls
WhatsApp Web's own notification click handler and focuses the correct account.
There is **no quick-reply button** — WhatsApp Web does not expose that
capability (see `docs/RESTRICTIONS.md`).

Per account you can: disable notifications, choose a sound file (`.wav`,
`.ogg`, `.mp3`, `.flac` — tested with a "Test" button), and hide message
previews. Globally: hide previews, focus mode, quiet-hours schedule, and
notification history size.

Fallback chain when no notification daemon is present: `notify-send` → tray
bubble; the CLI fallback carries the same desktop-entry hint. WhatsDuo only
uses a fallback when it is certain the D-Bus attempt created no popup, so a
message can never be shown twice. Suppressed and muted notifications are still
recorded in the notification centre (with the reason). The centre shows a
prominent banner when Focus mode is ON, with a **Turn off focus mode** button
and a **Test desktop notification** button that bypasses focus mode once for
diagnostics.

**Preferences → Notifications** shows a live *Desktop delivery* snapshot with
**Refresh diagnostics** and **Send test notification**. It reports whether the
session bus and `org.freedesktop.Notifications` daemon are available, the
daemon's advertised capabilities, the session type (Wayland/X11), current
focus/quiet-hours/preview policy and the last delivery channel with a fixed
reason code. The report never contains message content, account identifiers or
credentials. A notification-centre entry alone does not prove a desktop popup
was shown — use this report for the real delivery channel. See
[`docs/NOTIFICATION_TROUBLESHOOTING.md`](docs/NOTIFICATION_TROUBLESHOOTING.md)
for the full event path, reason codes, GNOME checklist and compatibility notes
for GNOME (Wayland/X11), KDE Plasma and dunst/mako.

## Productivity

### In-page find

Use **Find in page** or `Alt+F` to open a small bar above the active page. It
calls QtWebEngine's official `QWebEngineView.findText()` API with next/previous
and match-case options; `Esc` closes it and clears the highlight. This searches
only the currently rendered page. It does **not** search WhatsApp's chat
history or another account, and it does not inject JavaScript. Chromium's own
`Ctrl+F` remains available inside the web view.

### Message templates

Open **Templates** or press `Ctrl+Shift+T`. You can add, edit, delete and filter
local templates; **Copy to clipboard** puts the template text on the system
clipboard, ready to paste into the chat yourself. WhatsApp Web has no supported
compose-box API, so there is deliberately no "insert into chat" button and no
DOM injection. Templates are capped at 100 records, titles at 120 characters
and bodies at 4,000 characters.

### Local account reminders

Open **Reminders** or press `Ctrl+Shift+R`. A reminder belongs to an account,
has a title, optional note, due date/time and optional repeat interval (15
minutes, hourly, daily or weekly). The app checks due reminders every 30
seconds and once at startup; a due reminder raises a native notification whose
**Open account** action focuses that account. One-off reminders are marked
done after firing; repeating reminders are rescheduled from the firing time.
Use **Mark done** or **Clear done** to manage the list. Removing an account
also removes its reminders.

These are **application-level reminders**, not WhatsApp conversation reminders:
WhatsApp Web exposes no chat metadata or reminder API. Focus mode, quiet hours
and per-account notification policies also apply; suppressed reminders still
appear in notification history with the reason. Missed repeat intervals are not
replayed after a long shutdown — the next due time is computed once when the
app fires the reminder. Records are capped at 200.

### Notification centre

The centre shows notifications this application received or suppressed — not a
WhatsApp unread-message list. Filter by text, account or unread state; double-
click an entry to jump to its account, or use **Copy selected text** to copy the
title and body. A banner explains when desktop popups are suppressed by Focus
mode and lets you disable it or send one diagnostic test notification. The
history limit is configurable in Preferences.

## AI text tools (optional)

Open **Tools → AI text tools** in the top navigation bar, press `Ctrl+Shift+A`, or call the
`OpenAITools` D-Bus method. The tools operate **only on text you paste into
their own dialog**: they never read a `QWebEngineView`, scrape WhatsApp Web,
access cookies, inject a result into the compose box, or send account/profile
metadata.

* **Local text tools (offline)** is the default. It performs deterministic
  whitespace cleanup in-process, uses no API key, makes no network request and
  is explicitly **not** generative AI.
* **OpenAI-compatible endpoint (external)** is optional. Configure a non-secret
  endpoint and model in **Preferences → AI**. It supports rewrite and
  translation, is never used automatically, and is disabled when the freedesktop
  Secret Service is unavailable or a SOCKS5 proxy is configured.
* Before **every** request the dialog shows the provider disclosure and the
  **exact request body** to be sent (or the exact text processed locally). The
  consent checkbox applies only to that exact text, operation, target language,
  provider, endpoint, model and disclosure; changing any of them clears it.
  There is no blanket "always allow" setting.
* **Manage API key…** stores the external key in GNOME Keyring / KDE Wallet
  through Secret Service. There is no plaintext fallback, and the key is never
  written to `config.json`, a backup, a log or the request-body preview.
  **Forget API key** removes it.
* Results appear in a read-only box. **Copy result** puts the text on the
  clipboard for you to paste manually; there is no compose-box injection and no
  AI prompt/result history. Do not paste secrets into an external provider.

External AI is a separate, explicitly consented third-party request; telemetry
remains hard-disabled. A configured HTTP proxy is honoured for external
requests; a SOCKS5 proxy disables the external provider because Python's
`urllib` cannot use it. Loopback endpoints bypass the configured proxy.

## Isolated account processes (optional)

QtWebEngine proxy flags are **process-wide**, so the default embedded account
views can only use the global proxy. A real per-account proxy requires one
process per account:

1. Open **Preferences → Network** and enable *per-account process isolation
   workspace*. The global proxy above still applies to the default embedded
   views; it is ignored by isolated workers.
2. Open **Account settings** for each account and set an unauthenticated
   `none`, `http` or `socks5` proxy host/port. Proxy passwords are not
   supported and are never stored. Hosts are validated to prevent Chromium
   flag injection.
3. Open **Tools → Isolated processes** in the top navigation bar or press
   `Ctrl+Shift+P`. The
   workspace shows each account's effective proxy flag. Use **Launch** or
   **Launch all accounts** to start one worker per account. Each worker gets
   its own Chromium flags, its own profile under
   `~/.local/share/WhatsDuo/isolated/<account-id>/`, and its own window.
4. Scan the QR code separately in each worker window. These profiles do not
   share the default embedded sessions. Worker status and capability
   negotiation are shown in the workspace; no chat content, cookies or tokens
   cross the worker IPC pipe.
5. Use **Stop all** (or close the workspace) to send `quit` to every worker.
   **Clear caches and session data** sends a whitelisted `clear_data` command
   to running workers; a secure wipe or quitting WhatsDuo stops them first.

This is a prototype with separate windows, not transparent embedding. In-page
find, native notifications, downloads and permission prompts from worker
windows are not yet forwarded to the main window; existing top navigation
bar controls continue to apply to default embedded sessions. Do not open the same
Chromium profile directory in another application. Authenticated proxies and
shared QR sessions are deliberately unavailable. See
`docs/PHASE4B_IMPLEMENTATION.md` and `docs/RESTRICTIONS.md`.

## Matrix official API prototype (optional)

Open **Tools → Matrix API prototype** in the top navigation bar or call
`OpenMatrixPrototype()` over D-Bus. This is **not a full Matrix client** and
does not create a WhatsApp-style account. It uses exactly two official Matrix
Client-Server endpoints:

* `GET /_matrix/client/v3/account/whoami` verifies the bearer token.
* `GET /_matrix/client/v3/joined_rooms` returns joined room IDs only.

Enter a bare HTTPS homeserver origin (for example
`https://matrix.example.org`) and an access token, then press **Save token and
verify connection**. The dialog shows the exact disclosure before you act.
The token is stored only in GNOME Keyring / KDE Wallet through the freedesktop
Secret Service, sent only in an `Authorization: Bearer` header, and never
written to `config.json`, a backup, a URL or a log. The result shows your user
id, device id, room count, up to 20 room IDs and the provider capability
matrix; it never shows the token or message content. **Remove stored token**
clears it from Secret Service.

No `/sync`, events, message bodies, E2EE, sending, media or room rendering is
implemented. No telemetry is sent. Only the non-secret homeserver URL is saved
in configuration. This prototype does not use WhatsDuo's global or per-account
QtWebEngine proxy flags; Python's `urllib` uses the system proxy environment
and default certificate verification. Homeserver API retention is outside the
application's control.

## WhatsApp Business Cloud API (optional)

Open **Tools → WhatsApp Business API** in the top navigation bar, search
"whatsapp" in the `Ctrl+K` palette, or call `OpenWhatsappBusiness()` over
D-Bus. This is a **verification and inventory** integration with Meta's
official WhatsApp Business Cloud API — it is *not* a messaging client and
does not create a WhatsApp-style account.

Enter your **Phone number ID** (required) and, if you want the two listings,
your **WhatsApp Business Account ID** (optional), both from Meta Business
Suite → WhatsApp → API setup, plus a **permanent access token**, then press
**Save token and verify connection**.

What you get back:

* the phone number's verified name, account status (`CONNECTED`,
  `RESTRICTED`, …) and quality rating (`GREEN` / `YELLOW` / `RED`);
* with a Business Account ID: up to 100 phone numbers and up to 200 approved
  template names with language, status and category.

What you do **not** get, by design:

* **No messages are sent or received.** The provider issues `GET` requests
  only — there is no `POST`, no webhook and no `/{id}/messages` call — so
  nothing can be sent from this dialog.
* **No message bodies, chat content, contacts or conversations are read**,
  and template *bodies* are not requested either.
* It is not rendered through QtWebEngine and cannot be added as a regular
  web-wrapper account. Your conversations stay in WhatsApp Web exactly as
  before, and no existing Chromium profile, cookie, session or QR login is
  touched.

The token is stored only in GNOME Keyring / KDE Wallet through the freedesktop
Secret Service and sent as an `Authorization: Bearer` header over HTTPS to the
**fixed** `graph.facebook.com` origin, which you cannot change. It is never
written to `config.json`, a backup, a URL or a log, and it never appears in a
result or an error message. If Secret Service is unavailable the dialog says
so and uses the token for that one verification only, without writing it to
disk. Only the two non-secret resource ids are saved in configuration.

**Remove stored token** clears it from Secret Service. No telemetry is sent
and no request happens until you press the button. See
`docs/WHATSAPP_BUSINESS_API.md` for the full endpoint list, bounds and trust
model.

## Privacy & security

* **Preferences → Security:** set/change a PIN (stored only as a PBKDF2
  verifier), enable the lock, set an inactivity timeout, enable privacy mode,
  clear caches and session cookies.
* **Preferences → AI:** choose the default provider, external endpoint, model
  and default target language. API keys are **not** stored here.
* **Secret Service:** status shown; used for AI provider API keys and future
  app secrets. There is no plaintext secret fallback.
* **Permission prompts:** camera, microphone, location, clipboard and screen
  capture now require an explicit Allow/Deny, optionally remembered per
  account.
* **Telemetry:** disabled, not configurable, no automatic network calls beyond
  WhatsApp Web and user-opened links. Optional external AI requests require
  per-request consent and exact disclosure.
* **Important limitation:** Chromium session cookies are **not encrypted** on
  disk. Use filesystem encryption (LUKS/fscrypt) for full protection; the PIN
  is a UI lock. See `docs/ARCHITECTURE.md` ADR-10.

## Security & backup

Open **Settings → Security & backup** in the top navigation bar or press
`Ctrl+Shift+B`.

### Encrypted backups

**Create encrypted backup…** asks for a passphrase twice (minimum 12
characters) and writes a `*.whatsduobak` file with AES-256-GCM authenticated
encryption. The key is derived with PBKDF2-HMAC-SHA256 and a random salt; the
passphrase is never stored. The file is written atomically with `0600`
permissions and its header is authenticated together with the ciphertext.

A backup contains **WhatsDuo configuration only**: accounts, settings,
templates, local reminders, bounded notification history and the PBKDF2 PIN
verifier. It does **not** contain WhatsApp conversations, Chromium session
cookies, profile directories or downloaded files. Restoring replaces the
current configuration and reloads sessions; you will likely need to scan the QR
code again. Keep the passphrase safe — there is no recovery mechanism.

### Best-effort secure wipe

**Securely wipe caches and session data…** first clears QtWebEngine HTTP caches
and cookies, releases every session, then overwrites residual profile files
with random data before deleting them. Symlinks are not followed and only
direct child directories of the data root are touched. The dialog reports how
many files were overwritten, skipped and removed.

This is **best effort**, not a guarantee: SSD wear levelling, journaling,
copy-on-write filesystems and snapshots can retain old blocks. Use full-disk
encryption (fscrypt/LUKS/gocryptfs) for guaranteed at-rest protection. The
action signs you out of every account.

### Permission audit and telemetry

The **Privacy & permissions** tab lists remembered `allow` / `deny` decisions
for QtWebEngine web features (camera, microphone, clipboard, location, …). You
can change a decision, revoke selected rows or revoke all; `ask` is the secure
default. These are browser feature permissions, not WhatsApp chat permissions.

The same tab states the fixed telemetry policy: **disabled by default, not
configurable**, with no analytics and no automatic third-party requests beyond
WhatsApp Web and links you explicitly open. Optional external AI requests
occur only after per-request consent and show the exact request body first.
It also shows whether the freedesktop Secret Service is available (used for AI
API keys) and reminds you that the PIN is stored only as a PBKDF2 verifier.

## Keyboard shortcuts

Default in-app shortcuts (editable in Preferences → Shortcuts):

| Action | Shortcut |
| --- | --- |
| Switch to account 1–9 | `Alt+1` … `Alt+9` |
| Next / previous account | `Alt+Right` / `Alt+Left` |
| Toggle navigation bar | `Alt+S` |
| Toggle account panel | `Alt+Shift+S` |
| Reload | `F5` |
| Lock | `Ctrl+Shift+L` |
| Focus mode | `Ctrl+Shift+F` |
| Notification centre | `Ctrl+Shift+N` |
| Find in page | `Alt+F` |
| Templates | `Ctrl+Shift+T` |
| Reminders | `Ctrl+Shift+R` |
| Security & backup | `Ctrl+Shift+B` |
| AI text tools | `Ctrl+Shift+A` |
| Isolated processes | `Ctrl+Shift+P` |
| Plugins & themes | `Ctrl+Shift+E` |
| Command palette | `Ctrl+K` |
| Command Center | `Ctrl+Shift+K` |
| Workspaces | `Ctrl+Shift+W` |
| Network diagnostics | `Ctrl+Shift+D` |
| Session Recovery | `Ctrl+Shift+H` |
| Performance | `Ctrl+Shift+I` |
| Automation | `Ctrl+Shift+U` |
| Local health report | `Ctrl+Shift+J` |
| Local data lifecycle | `Ctrl+Shift+Y` |
| Local session integrity | `Ctrl+Shift+O` |
| Local config conformance | `Ctrl+Shift+G` |

All of these can be changed in Preferences → Shortcuts. Ctrl/Cmd shortcuts are
deliberately ignored while the chat page has keyboard focus so WhatsApp Web
keeps its own shortcuts; `Alt+F` works there too. `Ctrl+K` is the single
application-wide exception: the command palette must be reachable from a
focused web view. Workspace profiles can override shortcuts for that profile.

### System-wide ("global") shortcuts on GNOME / KDE

Wayland does not permit global key grabs. Bind a desktop shortcut to a D-Bus
call instead:

```bash
# Show / focus the window
gdbus call --session --dest org.whatsduo.WhatsDuo \
  --object-path /org/whatsduo/WhatsDuo \
  --method org.whatsduo.WhatsDuo.Show

# Switch to account 2 (1-based index)
gdbus call --session --dest org.whatsduo.WhatsDuo \
  --object-path /org/whatsduo/WhatsDuo \
  --method org.whatsduo.WhatsDuo.SwitchAccount 2

# Toggle focus mode / open notification centre
gdbus call --session --dest org.whatsduo.WhatsDuo \
  --object-path /org/whatsduo/WhatsDuo \
  --method org.whatsduo.WhatsDuo.ToggleFocusMode
```

Other methods: `Hide`, `SwitchTo <account-id>`, `OpenNotifications`,
`OpenTemplates`, `OpenReminders`, `FindInPage`, `OpenSecurity`, `OpenAITools`,
`OpenIsolatedWorkspace`, `OpenMatrixPrototype`, `OpenWhatsappBusiness`,
`OpenPlugins`,
`CheckForUpdates`, `OpenCommandPalette`, `OpenCommandCenter`, `OpenWorkspaces`,
`SwitchWorkspace <workspace-id>`, `OpenNetworkIntelligence`,
`OpenSessionRecovery`, `OpenPerformance`, `OpenAutomation`,
`OpenHealthReport`, `OpenDataLifecycle`, `OpenSessionIntegrity`,
`OpenConfigConformance`, `ResumeWorkspaceSchedule`, `Quit`. For example:

```bash
gdbus call --session --dest org.whatsduo.WhatsDuo \
  --object-path /org/whatsduo/WhatsDuo \
  --method org.whatsduo.WhatsDuo.OpenReminders
```

These are ordinary D-Bus calls, so a desktop shortcut bound to one works on
both X11 and Wayland without a global key grab. Installed system packages also
ship `org.whatsduo.WhatsDuo.service`, a D-Bus activation file pointing at
`/usr/bin/whatsduo`; source checkouts and portable AppImage runs do not provide
system activation, and Flatpak/Snap activation paths need package-specific
validation.

## Autostart, tray and themes

* **Tray → Workspaces** lists local workspace profiles and switches the active
  view; the tooltip shows the active profile. The menu is populated from the
  versioned `workspaces.json` document and never changes account profile data.
* **Preferences → General → Launch at desktop startup** writes/removes
  `~/.config/autostart/org.whatsduo.WhatsDuo.desktop` (XDG spec; GNOME, KDE, XFCE, …).
* **Close button minimises to tray**, **Minimise to tray**, **Start hidden in
  tray** are independent settings. If no tray is available, **Help → Quit** in
  the top navigation bar and the D-Bus `Show` method are the recovery paths.
* **Coming back from the tray resumes your page.** While the window is hidden
  the visible account page is only *paused* (QtWebEngine lifecycle freeze) —
  its browsing context, cookies and scroll position are kept, nothing is
  unloaded and no profile is touched. When the window is shown again the page
  is resumed; a page that was left suspended is loaded again, a page that had
  failed has its bounded recovery re-armed, and only a genuinely blank frame is
  reloaded. A healthy page is never reloaded on restore. If a page still looks
  stuck, use the sidebar's **Reload** or press `F5`.
* **Theme:** `system` (follows `QStyleHints.colorScheme` on Qt 6.5+), `light`
  or `dark`. Changes apply immediately.
* **Preferences → General → JavaScript memory limit** sets Chromium's V8
  old-space limit. `0` (automatic) is recommended; a value such as `1024` MB
  can help on memory-constrained systems. This is a process-wide Chromium flag
  and requires a restart.
* **Preferences → General → Keep inactive account pages active** adds
  `--disable-background-timer-throttling` and
  `--disable-renderer-backgrounding` so hidden WhatsApp Web pages keep their
  timers and renderer active. It is enabled by default and requires a restart
  after changing.

## Network / proxy

Preferences → Network offers a **process-wide** HTTP or SOCKS5 proxy for the
default embedded views. It is applied as a Chromium flag before Qt starts, so
a restart is required. Per-account proxies are not possible in that single
process and are not offered there. Enabling the opt-in isolated workspace
allows a different unauthenticated proxy per account, applied only to that
account's worker process; see **Isolated account processes** above. Proxy
passwords are never stored in `config.json` or passed to Chromium.
External AI requests honour a configured HTTP proxy through Python's
`urllib`; a configured SOCKS5 proxy disables the external AI provider because
`urllib` cannot use it. Loopback AI endpoints bypass the configured proxy. The
Matrix official-API prototype is independent of these QtWebEngine proxy
settings.

WhatsDuo also starts QtWebEngine with QUIC and GPU acceleration disabled by
default (`--disable-quic` and `--disable-gpu`), in addition to its existing
hardening flags. The JavaScript heap limit defaults to Chromium's automatic
management instead of a fixed 256 MB cap, and background timer/renderer
throttling is disabled by default. These are applied before Qt is imported and
the performance values are configurable in Preferences → General. Failed page
loads and abnormal renderer termination are retried with bounded backoff;
pressing **F5 / Chat → Reload** resets the backoff. If you set
`QTWEBENGINE_CHROMIUM_FLAGS` yourself, your value replaces **all** app
defaults — including any configured proxy flag — so include them manually in
custom debug runs.

## Downloads and caches

Downloads go to the configured directory (default `~/Downloads`) with
sanitised, non-clobbering filenames. Optionally ask for a location each time.
The download manager presents a file-manager-style card grid: images show a
scaled thumbnail, text files show a bounded snippet preview and other files show a type tile/icon, and each card includes
status, progress, size and destination. Search/filter, cancel/pause, open file,
open folder and clear-finished actions remain available. Idle account
suspension now freezes hidden pages non-destructively; it does not navigate to
`about:blank` or clear HTTP caches. **Free RAM** uses the same freeze. Explicit
**Clear caches and session data** and **Securely wipe caches and session data**
still clear QtWebEngine caches/cookies as documented above.

## Signed plugins, themes and verified updates

Phase 5a adds a **local, signed declarative ecosystem**. A `.wdplugin` file is
a bounded ZIP containing a canonical Ed25519-signed manifest, one SHA-256-bound
`panel.json` or `theme.json` file and a signature. It contains **no executable
code**. Bundled example packages use development trust anchors whose private
keys were discarded; distributors replacing the keys in
`whatsduo/ecosystem/keys.py` must sign their own packages.

### Install and enable a package

1. Open **Tools → Plugins & themes**, or press `Ctrl+Shift+E`. Read the
   disclosure: packages are declarative data, not code, and cannot access
   chats, accounts, web views, cookies, sessions, credentials or the network.
2. Choose **Install from file…** to select a local `.wdplugin`, or **Install
   bundled examples** to load two signed examples shipped with the app. A
   package is accepted only after its signature, content hash, app-version
   range and allowed permissions are verified.
3. Select a package and inspect its name, id, version, declared permissions
   and verification status. To enable it, check **each** permission separately;
   a single unchecked permission prevents activation. Disable or remove it at
   any time. Removing a package deletes its verified local copy and clears any
   active theme it supplied.

The only supported permissions are:

| Permission | What the package can do |
| --- | --- |
| `ui.panel` | Show one bounded, read-only, plain-text panel in the top navigation bar's plugin strip. At most three panels are displayed. |
| `notifications.count` | Receive an integer count in a local lifecycle hook. It never receives a title, body, account id or chat metadata. |
| `theme.tokens` | Supply bounded hex colour tokens that overlay the built-in theme. No CSS, font, URL or plugin stylesheet is accepted. |

Packages are re-verified **every time** their data is used. If a local package
or its signature is changed after installation, its panel/theme is ignored.
The plugin registry (`plugins.json`) and local package copies are stored under
your app data directory with `0600`/`0700` POSIX permissions and contain no
session data or credentials. A corrupt registry is quarantined and the app
starts with an empty plugin list rather than crashing.

### Apply or restore a signed theme

After enabling a verified theme package, press **Apply theme** in its details.
The verified hex tokens are overlaid on the current built-in system/light/dark
palette. **Restore built-in theme** removes the overlay. Changing the built-in
theme in Preferences also clears an active signed theme, so you can always
recover the standard appearance.

### Check for a signed update

**No update request is made at startup or in the background.** Open
**Settings → Check for updates** and press **Check now** when you want to look.

By default WhatsDuo uses the project's own **GitHub Releases** page
(`mchkhawarshahzad/WhatsDuo`), so there is nothing to configure. Pick
**Stable** or **Stable + Beta** in the *Release channel* box if you want
pre-release builds; the choice is remembered.

WhatsDuo then makes one bounded request to the GitHub releases API, selects the
newest eligible release, downloads only that release's small signed manifest
(a JSON file — **never a package**), checks the published SHA-256 checksum and
verifies the canonical Ed25519 signature against its pinned release key. Only
after all of that does it show the installed version, the latest verified
version, the release date, the notes, the running architecture, the published
Linux packages and their checksums. If verification fails, no release metadata
is shown and you are told why.

**Open release page** becomes available only for a verified bare HTTPS link.
The app never downloads or installs an update, never executes a release
artifact, and installing one is always your own action. No account id, cookie,
credential, telemetry or automatic request is sent. D-Bus `CheckForUpdates()`
opens this dialog but does not perform the request itself.

Results are cached in `update-cache.json` so a repeat check can avoid the
network. A cached result is always labelled **cached** and is never presented
as a fresh verification.

#### Advanced: a custom trusted manifest source

If you host your own signed manifest, paste its HTTPS URL (loopback HTTP is
allowed for local testing) into **Custom manifest URL**. It is verified with
the *same* pinned key as the official source, so this option cannot weaken the
official trust model. Leave the field empty to return to the official GitHub
source. See `docs/GITHUB_UPDATES.md` for the full trust chain.

Maintainers can create a release manifest with `scripts/sign-release.py` and a
private key kept outside the repository. See `examples/ecosystem/README.md`.
Automatic updates, signed binary distribution and key rotation are not
implemented.

## Local health reports (Phase 7)

A health report is a **point-in-time, local-only** summary of observable
WhatsDuo state. It is generated only when you ask for it; nothing is uploaded,
synced, sent as telemetry or attached to an automatic request.

Open **Command Center → Health Report** (or press `Ctrl+Shift+J`) and press
**Generate report**. The panel shows an overall `ok`/`warn`/`error` status,
bounded checks, the local state-file inventory and a redacted Markdown preview.
Use **Export JSON** or **Export Markdown** to write a `0600` file to a location
you choose. The report includes:

* app/version/platform, config schema and selected settings flags;
* workspace, command, automation and notification-history **counts**;
* page-state, diagnostics, recovery, performance and download aggregates;
* local state-file sizes, modes, schema versions and quarantine files;
* a static source scan for JavaScript-injection and TLS-bypass call patterns;
* `ok`/`warn`/`error`/`info` checks and explicit limitations.

It never includes account names or IDs, workspace names or IDs, notification
titles/bodies, chat content, DOM state, PIN verifiers, Secret Service values,
AI keys, proxy credentials, cookies, tokens, URLs, or absolute home paths. Data
directory names are displayed relative to your home directory or as
`<external:…>`. A successful diagnostics result is not a claim that WhatsApp
Web is logged in, and the report is not a signed attestation or security audit.

### Verify a report without the GUI

`scripts/verify-health-report.py` imports only the pure-Python layer, so it works
with PyQt6 unavailable:

```bash
python3 scripts/verify-health-report.py \
  --root ~/.local/share/WhatsDuo \
  --generate-json report.json --generate-markdown report.md \
  --verify report.json report.md
```

The verifier checks the JSON schema, size/depth/item bounds, required sections,
check-status consistency, privacy flags, forbidden keys/strings and account or
workspace identifier patterns. For Markdown it checks required sections and the
same privacy invariants. A tampered or privacy-violating report produces a
non-zero exit code. You can also verify an existing report from **Tools →
Verify a health report…**, the command palette or the Health Report panel.

D-Bus `OpenHealthReport()` opens the panel but does not generate or send a
report. Preferences → Health explains the scope and provides a shortcut to the
panel. No new runtime dependency is added.

## Local data lifecycle & retention controls (Phase 8)

The **Data Lifecycle** tab (Command Center → Data Lifecycle or `Ctrl+Shift+Y`)
audits and optionally trims the app's *bounded local JSON histories*. It is
user-initiated and local-only: dry-run is the default, no background job runs,
and no network request, telemetry or external sync is added.

Press **Preview retention** to generate a `whatsduo-data-lifecycle-v1` audit.
The panel shows the active policy, ten bounded targets, counts for each
proposed trim, the local state-file inventory, quarantine files and a redacted
Markdown preview. **Export JSON** and **Export Markdown** write a validated
`0600` report to a location you choose; **Verify an existing report** checks an
offline JSON or Markdown report for schema, bounds, summary consistency and
privacy invariants.

Press **Apply retention** only when you want to trim bounded local history
records. The app asks for confirmation and rewrites only known local state
documents atomically with `0600` permissions. It never deletes accounts, QR
logins, Chromium profiles, cookies, caches, downloads, chat content,
credentials or quarantine files, and it never modifies a state file whose
schema is newer than the app supports. Reports contain counts and fixed labels
only — no account/workspace identifiers, notification bodies, secrets, URLs or
absolute home paths.

Preferences → Data exposes additive **Enable bounded local history retention
controls** and **Use dry-run by default** settings plus a button that opens the
panel. Config schema remains v2; existing configs receive safe defaults. The
`Ctrl+Shift+Y` shortcut, five command-palette entries, Command Center/Tools
menu actions and D-Bus `OpenDataLifecycle()` open local views without
generating, applying or sending anything automatically.

### Audit or apply retention without the GUI

`scripts/verify-data-lifecycle.py` imports only the pure-Python layer, so it
works with PyQt6 unavailable:

```bash
python3 scripts/verify-data-lifecycle.py \
  --root ~/.local/share/WhatsDuo \
  --generate-json report.json --generate-markdown report.md \
  --verify report.json report.md

# Explicit apply mode; dry-run remains the default without --apply.
python3 scripts/verify-data-lifecycle.py \
  --root ~/.local/share/WhatsDuo --apply \
  --generate-json applied.json
```

The verifier checks the JSON schema, size/item bounds, required sections,
policy/action/summary consistency, privacy flags, forbidden keys/strings and
account or workspace identifier patterns. For Markdown it checks required
sections and the same privacy invariants. A tampered or privacy-violating
report produces a non-zero exit code. The report is a local audit, not a
backup/restore tool, signed attestation, security audit or live WhatsApp
connection check.

## Local session integrity & profile isolation (Phase 9)

The **Session Integrity** tab (Command Center → Session Integrity or
`Ctrl+Shift+O`) audits the shape and permissions of local account profile
directories. It is user-initiated and local-only: dry-run is the default, no
background job runs, and no network request, telemetry or external sync is
added. The audit inspects directory metadata and bounded entry counts only —
never Chromium profile contents, cookies, caches, chat content, DOM state or
credentials.

Press **Preview audit** to generate a `whatsduo-session-integrity-v1` report.
The panel shows the active policy, expected profile directories, permission
modes, symlink/shared-path findings, orphan-directory counts, known state-file
modes, quarantine files and a redacted Markdown preview. **Export JSON** and
**Export Markdown** write a validated `0600` report to a location you choose;
**Verify an existing report** checks an offline JSON or Markdown report for
schema, bounds, summary consistency and privacy invariants.

Press **Normalize permissions** only when you want to normalise expected
directory permissions. The app asks for confirmation and changes directory
modes to `0700` on POSIX only. It never reads or modifies file contents,
Chromium profile data, cookies, caches, downloads, chat content or
credentials, and it never deletes quarantine files or orphan profile
directories. Symlinked or missing profile paths are reported and left
untouched. Reports contain counts and fixed labels only — no account/workspace
identifiers, notification bodies, secrets, URLs or absolute home paths.

Preferences → Sessions exposes additive **Enable local profile integrity
audits** and **Report group/world-accessible profile directories** settings
plus a button that opens the panel. Config schema remains v2; existing configs
receive safe defaults. The `Ctrl+Shift+O` shortcut, five command-palette
entries, Command Center/Tools menu actions and D-Bus
`OpenSessionIntegrity()` open local views without generating, applying or
sending anything automatically.

### Audit or normalize permissions without the GUI

`scripts/verify-session-integrity.py` imports only the pure-Python layer, so it
works with PyQt6 unavailable:

```bash
python3 scripts/verify-session-integrity.py \
  --root ~/.local/share/WhatsDuo \
  --generate-json report.json --generate-markdown report.md \
  --verify report.json report.md

# Explicit apply mode; dry-run remains the default without --apply.
python3 scripts/verify-session-integrity.py \
  --root ~/.local/share/WhatsDuo --apply \
  --generate-json applied.json
```

The verifier checks the JSON schema, size/item bounds, required sections,
policy/action/summary consistency, privacy flags, forbidden keys/strings and
account or workspace identifier patterns. For Markdown it checks required
sections and the same privacy invariants. A tampered or privacy-violating
report produces a non-zero exit code. The report is a local audit, not a
backup/restore tool, signed attestation, security audit, live WhatsApp
connection check or proof that a QtWebEngine profile is valid.

## Local configuration & state conformance (Phase 10)

The **Config Conformance** tab (Command Center → Config Conformance or
`Ctrl+Shift+G`) audits the shape of WhatsDuo's own configuration and local
state files. It is user-initiated, point-in-time and local-only: dry-run is the
default, no background job runs, and no network request, telemetry or external
sync is added. The audit inspects configuration shape, typed settings,
shortcut keys, known local JSON state schemas and file modes, plus quarantine
filenames and encrypted backup file metadata only — never Chromium profile
contents, cookies, caches, chat content, DOM state, credentials or encrypted
backup plaintext.

Press **Preview conformance** to generate a
`whatsduo-config-conformance-v1` report. The panel shows the active policy,
bounded local file rows, configuration findings, state schemas, preserved
backup/quarantine entries, planned file-mode actions and a redacted Markdown
preview. **Export JSON** and **Export Markdown** write a validated `0600`
report to a location you choose; **Verify an existing report** checks an
offline JSON or Markdown report for schema, bounds, summary consistency and
privacy invariants.

Press **Normalize file modes** only when you want to normalise known local
file permissions. The app asks for confirmation and changes known regular
file modes to `0600` on POSIX only. It never reads or modifies file contents,
Chromium profile data, cookies, caches, downloads, chat content or
credentials; it never decrypts encrypted backups and never deletes quarantine
or backup files. Symlinked or non-regular paths are reported and left
untouched. Reports contain counts and fixed labels only — no account/workspace
identifiers, notification bodies, secrets, URLs, absolute home paths, backup
filenames or config contents.

Preferences → Config conformance exposes additive **Enable local
configuration conformance audits** and **Report group/world-accessible known
local files** settings plus a button that opens the panel. Config schema
remains v2; existing configs receive safe defaults. The `Ctrl+Shift+G`
shortcut, five command-palette entries, Command Center/Tools menu actions and
D-Bus `OpenConfigConformance()` open local views without generating, applying
or sending anything automatically.

### Audit or normalize file modes without the GUI

`scripts/verify-config-conformance.py` imports only the pure-Python layer, so
it works with PyQt6 unavailable:

```bash
python3 scripts/verify-config-conformance.py \
  --root ~/.local/share/WhatsDuo \
  --generate-json report.json --generate-markdown report.md \
  --verify report.json report.md

# Explicit apply mode; dry-run remains the default without --apply.
python3 scripts/verify-config-conformance.py \
  --root ~/.local/share/WhatsDuo --apply \
  --generate-json applied.json
```

The verifier checks the JSON schema, size/item bounds, required sections,
policy/action/summary consistency, privacy flags, forbidden keys/strings and
account or workspace identifier patterns. For Markdown it checks required
sections and the same privacy invariants. A tampered or privacy-violating
report produces a non-zero exit code. The report is a local audit, not a
backup/restore tool, signed attestation, security audit, live WhatsApp
connection check or proof that a QtWebEngine profile is valid.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Ubuntu dock shows `org.whatsduo.WhatsDuo` or a generic icon | For a source checkout, run `scripts/install-user-desktop.sh`, restart the app, and log out/in if GNOME keeps a cached icon. Packaged installs already include the launcher and icon |
| No desktop notification popups | Check the notification-centre banner: Focus mode, quiet hours or an account mute may be suppressing them. Use **Turn off focus mode** or **Test desktop notification**; also verify a freedesktop notification daemon is running |
| WhatsApp Web stays on the loading logo | Press **F5 / Chat → Reload** once; failed loads and renderer crashes also retry automatically. In Preferences → General set **JavaScript memory limit** to `0` (automatic) or `1024` MB, keep **Keep inactive account pages active** enabled, then restart. Compare QtWebEngine/Chromium versions if another client works on the same network |
| No tray icon | GNOME needs AppIndicator/KStatusNotifierItem support; otherwise use **Help → Quit** in the top navigation bar and D-Bus `Show` |
| No notifications | Check a notification daemon is running; `notify-send` is the fallback; check focus mode and per-account mute |
| No sound | Install `paplay`/`pw-play`/`canberra-gtk-play` or use a `.wav` file with QtMultimedia |
| Reminder did not appear | Check focus mode, quiet hours and the account's notification mute; suppressed events are still recorded in the notification centre. Repeating reminders do not replay missed intervals while the app was closed |
| Backup will not restore | Use the exact passphrase; the file is authenticated, so a wrong passphrase or any tampering is rejected. Backups do not restore QR logins |
| Secure wipe did not remove every trace | Overwriting is best effort on SSD/CoW/journaling/snapshot filesystems; use full-disk encryption for guaranteed erasure. Check the wipe report for skipped files or errors |
| Template was not inserted | By design: use **Copy to clipboard**, then paste into WhatsApp Web yourself. Compose-box injection is not supported |
| Session keeps asking for QR | Check the `0700` profile directory still exists and was not cleared by "Clear caches and session data" |
| Corrupt config | The app quarantines it as `config.json.corrupt-<timestamp>` and starts with defaults; your old file is kept |
| Plugin will not enable | Install a signed `.wdplugin` with a compatible app-version range; tick every declared permission checkbox; check the package has not been modified after installation |
| Command Center/Preferences controls overlap or are clipped | Resize the dialog; each tab now scrolls independently and the tab strip shows arrow buttons when needed. The Save/Close buttons remain outside the scrolled page |
| App aborts after closing the Command Center | This build connects long-lived service signals to QObject-bound panel slots, so closed panels no longer receive samples. No configuration change is needed |
| Signed theme looks wrong | Use **Restore built-in theme** in Plugins & themes, or change the built-in theme in Preferences; only bounded hex tokens from verified packages are applied |
| Update check does nothing | Configure a non-empty HTTPS manifest URL, then press **Check now**. An invalid signature or HTTP error shows a sanitised warning; nothing is downloaded |
| `update.sh` asks for a username and password | It must not: the repository is public and `scripts/update.sh` forces `GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS=/bin/false` and `GCM_INTERACTIVE=never`, so it can never block on a prompt. If you saw one, something else was prompting — a credential helper, a proxy or a captive portal, or an `origin` that is not the public URL. Check with `git -C ~/WhatsDuo remote -v`; a failed fetch prints how to authenticate once against a private mirror, after which the stored credentials are reused automatically |
