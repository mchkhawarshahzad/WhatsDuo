# Contextual account sidebar (Phase 4)

**Status:** unreleased maintenance work against `1.17.0`. This is not a new
version release or signed-release regeneration. Phase 5b remains explicitly
deferred.

## What it is

When an account is selected, a contextual panel opens on the right of the
conversation showing that account's state and its real, existing actions. The
WhatsApp Web view stays the primary workspace; the top navigation bar and the
account switcher are unchanged and are not duplicated.

```text
┌──────────────────────────────────────────────┬──────────────────┐
│ top navbar (menus, workspace, collapse)      │  ● Work        › │
├──────────────────────────────────────────────┤  OVERVIEW        │
│ account bar (switcher + Add account)         │   Identifier     │
├──────────────────────────────────────────────┤   Page state     │
│                                              │   Profile health │
│        WhatsApp Web view (selected account)  │   Loaded / Cache │
│        — primary workspace —                 │  CONTROLS        │
│                                              │   Load · Reload  │
│                                              │   Open chat      │
│                                              │   toggles        │
│                                              │  TOOLS           │
│                                              │   diagnostics …  │
└──────────────────────────────────────────────┴──────────────────┘
```

## Sections

### Overview (observable state only)

| Row | Source | Notes |
| --- | --- | --- |
| Identifier | `mask_identifier(account_id)` | Never the raw id: `acc-0123…ef`. |
| Page state | `SessionManager.status_map()` | Suspended / Loading / Page ready / Page failed / Blank / External. |
| Profile health | `profile_health_from_state()` | Derived only from status, renderer crashes, recovery attempts and failed-navigation counts. |
| Loaded | `ChatSession.is_loaded` | Whether the page is active or frozen. |
| Cache | bounded walk of the profile cache directory | Capped at 4096 entries / 8 GiB so a large cache cannot block the UI. |
| Workspace | active workspace profile name | Local workspace, not a WhatsApp group. |

### Controls (real, persisted operations)

* **Load account / Unload account** — `ensure_loaded()` / `suspend()`. Both are
  **non-destructive**: unload freezes a hidden page without navigating away,
  clearing the cache, touching cookies or purging the profile directory.
* **Reload** — `SessionManager.reload()`, the same path as `F5`.
* **Open chat** — focuses the account's existing page (and raises the window).
  Opening an *individual* chat is not possible: WhatsApp Web exposes no
  chat-selection API, and WhatsDuo does not inject JavaScript. The tooltip says
  so explicitly.
* **Desktop notifications / Load on startup / Hide notification previews** —
  toggles that write straight to the account record via `AccountRegistry.update()`
  and persist immediately.
* **Account settings…** — the existing `AccountDialog` (sound, accent colour,
  proxy, permission policy).

### Tools (shortcuts into existing views)

Account diagnostics → Command Center · Session recovery → recovery tab ·
Notification history → notification centre · Permission audit → account
settings · Resource usage → performance · Workspace visibility → automation.
None of these open a new system or duplicate an existing settings surface.

## Privacy and safety rules

* The panel never creates, releases or inspects a Chromium profile, cookies,
  session storage, local storage or page content. A source-level test asserts
  the module imports no QtWebEngine type and no session manager.
* `AccountSidebarSnapshot.account_id` is declared `repr=False`, so accidental
  logging cannot leak an id; only the masked `identifier` is displayed.
* `permission_summary()` reports counts ("2 allowed, 1 denied") and never
  individual feature names.
* `profile_health_from_state()` uses fixed labels and bounded integers; garbage
  values degrade to a neutral state instead of raising.
* No new runtime dependency, network request, telemetry or background job.

## Layout, persistence and responsiveness

| Behaviour | Implementation |
| --- | --- |
| Opens when an account is selected | `_apply_sidebar_visibility()` shows it only when an account is active and the preference is on. |
| Collapse / expand | Header `›` button, the `accounts.sidebar` command, or `Alt+Shift+S`. |
| Getting it back | The `›` button lives *inside* the panel, so collapsing it also removes the only in-panel control. While the panel is hidden a thin `‹` edge button (`AccountSidebarRestore`) appears at the right edge of the conversation, **View → Account panel** is a checkable menu action, and `Alt+Shift+S` toggles it — a collapsed panel is always reachable with the mouse. |
| Remembered visibility | `settings.account_sidebar_visible` (additive, schema stays v2). |
| Remembered width | `settings.account_sidebar_width`, clamped to 260–420 px, saved on splitter release (debounced). |
| Conversation protection | The panel is capped so the web view keeps at least 560 px. |
| Small displays | Below a 900 px window width the panel auto-collapses and restores when the window grows again — without overwriting the user's own preference. |
| Themes | Object-name styles in `desktop/theme.py`; light/dark/system all apply. |
| Keyboard | Every control is a focusable `QPushButton`/`QCheckBox` with an accessible name; `Alt+Shift+S` toggles the panel. |

Switching accounts re-renders labels in place. It never rebuilds the stack
widget or the `QWebEngineProfile`, so cookies, sessions and QR logins are
untouched — a regression test asserts the widget and session object identities
are identical across switches.

## Files

| File | Change |
| --- | --- |
| `whatsduo/core/account_sidebar.py` | **new** — Qt-free masking, health, formatting, snapshot types and action ids |
| `whatsduo/ui/account_sidebar.py` | **new** — `AccountSidebarPanel` widget |
| `whatsduo/ui/main_window.py` | splitter layout, restore edge button, View-menu toggle, snapshot assembly, action dispatch, persistence, responsive collapse, `Alt+Shift+S` |
| `whatsduo/desktop/theme.py` | `#AccountSidebar*` styles |
| `whatsduo/core/models.py` | additive `account_sidebar_visible` / `account_sidebar_width` |
| `whatsduo/ui/dialogs.py` | shortcut label for the new key |
| `tests/test_phase4_sidebar_core.py` | **new** — 20 pure tests |
| `tests/test_phase4_sidebar_qt.py` | **new** — 29 offscreen tests |
| `docs/screenshots/account-sidebar.png`, `account-sidebar-narrow.png` | interface captures |

## Tests

```text
tests/test_phase4_sidebar_core.py    20 passed   (runs with no Qt installed)
tests/test_phase4_sidebar_qt.py      29 passed   (offscreen)
```

Covered: identifier masking (raw id never displayed or repr'd), bounded
formatting, health derivation, permission-summary privacy, snapshot kind/count
validation, additive v2 settings with clamping, source guard against any
QtWebEngine/session-manager use, panel rendering and enable/disable, action-id
emission, checkbox re-render without spurious signals, account switch reusing
the same widget and session object, mute/startup/preview persistence,
non-destructive load/unload, reload, focus, unknown-action safety, collapse and
width persistence, responsive collapse/restore, and command/shortcut wiring.

## Validation

```text
Phase 4 tests                                 49 passed
full offscreen Qt suite                      443 passed
full no-Qt suite                             253 passed, 15 skipped
python -m compileall -q whatsduo             PASS
scripts/verify-ecosystem.py                  PASS (release 1.17.0)
scripts/validate-packages.sh                 PASS (whatsduo_1.17.0_all.deb)
git diff --check                             PASS
```

Offscreen Qt uses generated library stubs in this workspace. Screenshots were
captured offscreen and are **not** a claim of live GNOME/KDE, X11/Wayland,
QtWebEngine or WhatsApp Web validation.

## Known limitations

* Individual chat selection, quick reply and reading chat metadata remain
  unsupported (see `docs/RESTRICTIONS.md`); the panel does not offer them.
* Cache size is a bounded directory walk, not Chromium's own accounting.
* Proxy rows appear only when process isolation is enabled, because
  QtWebEngine proxy flags are global outside the isolated workspace.
* Live visual verification on GNOME/Wayland and keyboard-only navigation still
  needs a manual desktop pass.
