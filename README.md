# WhatsDuo

A lightweight, privacy-focused **Linux messaging workspace** for multiple
WhatsApp Web accounts — not just a browser wrapper. Built with Python and
PyQt6/QtWebEngine.

> Version 1.12.0 is the **Phase 5a ecosystem foundation** release (Phase 1
> shipped as 1.7.0, Phase 2 as 1.8.0, Phase 3 as 1.9.0, Phase 4a as 1.10.0,
> Phase 4b as 1.11.0). See
> [`docs/ASSESSMENT.md`](docs/ASSESSMENT.md) for the full architecture review
> and roadmap, and
> [`docs/PHASE1_IMPLEMENTATION.md`](docs/PHASE1_IMPLEMENTATION.md),
> [`docs/PHASE2_IMPLEMENTATION.md`](docs/PHASE2_IMPLEMENTATION.md),
> [`docs/PHASE3_IMPLEMENTATION.md`](docs/PHASE3_IMPLEMENTATION.md), and
> [`docs/PHASE4_IMPLEMENTATION.md`](docs/PHASE4_IMPLEMENTATION.md),
> [`docs/PHASE4B_IMPLEMENTATION.md`](docs/PHASE4B_IMPLEMENTATION.md), and
> [`docs/PHASE5_IMPLEMENTATION.md`](docs/PHASE5_IMPLEMENTATION.md) for
> exactly what was added, tested and deferred in each phase.

## Features
- **Unlimited Isolated Accounts:** Add (`+ Add Account`) or remove accounts anytime with persistent login sessions
- **Low-RAM Engine:** Lazy account loading (`💤`), 15-minute idle tab suspension, and a 1-click **Free RAM** button
- **Collapsible Sidebar:** Click the green **`◀` / `▶`** edge strip or press `Alt+S` / `Ctrl+B` for full-screen chat
- **Instant Shortcuts:** Switch accounts with `Alt+1` through `Alt+9`, cycle with `Alt+Left` / `Alt+Right`, or reload with `F5`
- **Auto-Start & System Tray:** Launches on boot and minimizes cleanly to the system tray

## Installation
### Linux (Linux Mint / Ubuntu / Debian)
Download `whatsduo_1.8.5_all.deb` from Releases and run:
```bash
sudo dpkg -i ./whatsduo_1.8.5_all.deb && sudo apt -f install -y
```

Domain tests are pure Python and need no display; Qt tests skip themselves
when the Qt runtime is unavailable. Manual desktop checklist:
[`docs/TESTING.md`](docs/TESTING.md).

## Documentation

| Document | Contents |
| --- | --- |
| `docs/ASSESSMENT.md` | Existing feature inventory, gap analysis, architecture review, priority matrix, roadmap, config changes, security assessment, performance plan, testing strategy |
| `docs/ARCHITECTURE.md` | Architecture decision records (ADR-1 … ADR-22) and remaining Phase 5b design work |
| `docs/RESTRICTIONS.md` | Exactly what WhatsApp Web / QtWebEngine do and do not expose |
| `docs/PHASE1_IMPLEMENTATION.md` | Phase 1 files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE2_IMPLEMENTATION.md` | Phase 2 files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE3_IMPLEMENTATION.md` | Phase 3 files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE4_IMPLEMENTATION.md` | Phase 4a consent-gated AI files, implementation details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE4B_IMPLEMENTATION.md` | Phase 4b process isolation, per-account proxies and official-API Matrix prototype: files, details, dependencies, tests, limitations and docs per feature |
| `docs/PHASE5_IMPLEMENTATION.md` | Phase 5a signed declarative ecosystem, capability-gated manager/UI, explicit verified update checks, D-Bus activation and packaging validation: files, details, dependencies, tests, limitations and docs per feature |
| `docs/USER_GUIDE.md` | Installation, configuration, shortcuts, D-Bus commands, troubleshooting |
| `docs/TESTING.md` | Automated + manual test strategy |
| `CHANGELOG.md` | Version history |

## License

MIT — see [`LICENSE`](LICENSE). Developed by SamraLabs.
