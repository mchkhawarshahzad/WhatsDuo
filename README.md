# WhatsDuo

A lightweight, low-RAM multi-account desktop client for WhatsApp Web on **Linux** and **Windows**, built with Python and PyQt6.

## Features
- **Unlimited Isolated Accounts:** Add (`+ Add Account`) or remove accounts anytime with persistent login sessions
- **Low-RAM Engine:** Lazy account loading (`💤`), 15-minute idle tab suspension, and a 1-click **Free RAM** button
- **Collapsible Sidebar:** Click the green **`◀` / `▶`** edge strip or press `Alt+S` / `Ctrl+B` for full-screen chat
- **Instant Shortcuts:** Switch accounts with `Alt+1` through `Alt+9`, cycle with `Alt+Left` / `Alt+Right`, or reload with `F5`
- **Auto-Start & System Tray:** Launches on boot and minimizes cleanly to the system tray

## Installation
### Linux (Linux Mint / Ubuntu / Debian)
Download `whatsduo_1.5.0_all.deb` from Releases and run:
```bash
sudo dpkg -i ./whatsduo_1.5.0_all.deb && sudo apt -f install -y
```

### Windows (Windows 10 / 11)
Download `WhatsDuo.exe` from Releases (or the latest GitHub Actions build artifact) and double-click to run.
