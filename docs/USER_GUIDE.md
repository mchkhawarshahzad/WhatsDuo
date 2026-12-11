# WhatsDuo user guide (v1.7.0)

## Install

### From source (any distribution)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m whatsduo
# or: .venv/bin/python whatsduo.py
```

System packages are also fine (Debian/Ubuntu: `python3-pyqt6`,
`python3-pyqt6.qtwebengine`; Fedora: `python3-pyqt6`,
`python3-pyqt6-webengine`; Arch: `python-pyqt6`,
`python-pyqt6-webengine`). Optional system tools: `libnotify-bin` /
`libnotify` (notification fallback), `libsecret-tools` / `libsecret`
(Secret Service status), and any of `canberra-gtk-play`, `paplay`, `pw-play`,
`aplay` or `ffplay` for custom notification sounds.

### Debian / Ubuntu DEB

```bash
./scripts/build-deb.sh
sudo dpkg -i ./pkg/whatsduo_1.7.0_all.deb
sudo apt -f install -y          # resolve PyQt6 dependencies if needed
whatsduo                        # or launch "WhatsDuo" from the app menu
sudo dpkg -r whatsduo           # removal
```

Other formats (`packaging/`) are **starting points, not yet CI-tested**:
Flatpak manifest, `snapcraft.yaml`, RPM spec, `PKGBUILD`, and an AppImage
build script. See `docs/PHASE1_IMPLEMENTATION.md` for their status.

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

## Sidebar

| Control | What it does |
| --- | --- |
| Account buttons | Switch accounts without restarting. `💤` = suspended (unloaded to save RAM). Right-click opens account settings |
| `+ Add account` | Create an isolated account |
| Account settings | Rename, per-account notification mute, sound file, preview hiding, colour, load-on-startup, permission policy |
| Notification centre | Bounded history of received/suppressed notifications; double-click jumps to the account |
| Downloads | Live download list with cancel, pause/resume, open folder, clear finished |
| Focus mode | Suppress all app notifications (manual or scheduled quiet hours) |
| Preferences | All settings (see below) |
| Detach to window / Mini chat window | Move the active account into a real second window (mini = small + always-on-top); closing it returns the session |
| Lock now | Hide all conversation content behind a PIN |
| Free RAM | Suspend inactive accounts and clear HTTP caches |
| Reload (F5) | Reload the active WhatsApp Web page |
| Remove active | Delete the account **and** its session directory after teardown |
| About / Quit | Version info / actually quit |
| `◀` / `▶` edge strip | Collapse or show the sidebar |

## Notifications

Native freedesktop notifications are delivered over D-Bus. Clicking one calls
WhatsApp Web's own notification click handler and focuses the correct account.
There is **no quick-reply button** — WhatsApp Web does not expose that
capability (see `docs/RESTRICTIONS.md`).

Per account you can: disable notifications, choose a sound file (`.wav`,
`.ogg`, `.mp3`, `.flac` — tested with a "Test" button), and hide message
previews. Globally: hide previews, focus mode, quiet-hours schedule, and
notification history size.

Fallback chain when no notification daemon is present: `notify-send` → tray
bubble. Suppressed and muted notifications are still recorded in the
notification centre (with the reason).

## Privacy & security

* **Preferences → Security:** set/change a PIN (stored only as a PBKDF2
  verifier), enable the lock, set an inactivity timeout, enable privacy mode,
  clear caches and session cookies.
* **Secret Service:** status shown; used for future app secrets. There is no
  plaintext secret fallback.
* **Permission prompts:** camera, microphone, location, clipboard and screen
  capture now require an explicit Allow/Deny, optionally remembered per
  account.
* **Telemetry:** disabled, not configurable, no network calls beyond WhatsApp
  Web and user-opened links.
* **Important limitation:** Chromium session cookies are **not encrypted** on
  disk. Use filesystem encryption (LUKS/fscrypt) for full protection; the PIN
  is a UI lock. See `docs/ARCHITECTURE.md` ADR-10.

## Keyboard shortcuts

Default in-app shortcuts (editable in Preferences → Shortcuts):

| Action | Shortcut |
| --- | --- |
| Switch to account 1–9 | `Alt+1` … `Alt+9` |
| Next / previous account | `Alt+Right` / `Alt+Left` |
| Toggle sidebar | `Alt+S` |
| Reload | `F5` |
| Lock | `Ctrl+Shift+L` |
| Focus mode | `Ctrl+Shift+F` |
| Notification centre | `Ctrl+Shift+N` |

Ctrl/Cmd shortcuts are deliberately ignored while the chat page has keyboard
focus so WhatsApp Web keeps its own shortcuts.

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

Other methods: `Hide`, `SwitchTo <account-id>`, `OpenNotifications`, `Quit`.

## Autostart, tray and themes

* **Preferences → General → Launch at desktop startup** writes/removes
  `~/.config/autostart/org.whatsduo.WhatsDuo.desktop` (XDG spec; GNOME, KDE, XFCE, …).
* **Close button minimises to tray**, **Minimise to tray**, **Start hidden in
  tray** are independent settings. If no tray is available, the sidebar's
  **Quit** action and the D-Bus `Show` method are the recovery paths.
* **Theme:** `system` (follows `QStyleHints.colorScheme` on Qt 6.5+), `light`
  or `dark`. Changes apply immediately.

## Network / proxy

Preferences → Network offers a **process-wide** HTTP or SOCKS5 proxy. It is
applied as a Chromium flag before Qt starts, so a restart is required.
Per-account proxies are not possible with QtWebEngine in a single process and
are therefore not offered. Proxy passwords are never stored in `config.json`.

## Downloads and caches

Downloads go to the configured directory (default `~/Downloads`) with
sanitised, non-clobbering filenames. Optionally ask for a location each time.
The download manager shows progress and can cancel/pause. Idle account
suspension, HTTP cache budgets and "Free RAM" control memory use.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| No tray icon | GNOME needs AppIndicator/KStatusNotifierItem support; otherwise use the sidebar **Quit** and D-Bus `Show` |
| No notifications | Check a notification daemon is running; `notify-send` is the fallback; check focus mode and per-account mute |
| No sound | Install `paplay`/`pw-play`/`canberra-gtk-play` or use a `.wav` file with QtMultimedia |
| Session keeps asking for QR | Check the `0700` profile directory still exists and was not cleared by "Clear caches and session data" |
| Corrupt config | The app quarantines it as `config.json.corrupt-<timestamp>` and starts with defaults; your old file is kept |
