# Command Center and Preferences UI lifetime/layout fix

**Status:** unreleased bugfix against `1.17.0`; no version bump, config schema
change, new feature phase or signed-release regeneration.

## Problem

A user-reported abort happened after the short-lived Command Center was closed
but an app-lifetime Phase 6 service continued emitting samples. The reported
failure was:

```text
RuntimeError: wrapped C/C++ object of type QLabel has been deleted
Aborted (core dumped)
```

`PerformancePanel` connected `performance_service.sampleReady` to a
`lambda *_: self.refresh()` closure. The closure kept the Python panel wrapper
alive while Qt destroyed the dialog's C++ child widgets. Qt cannot disconnect a
plain Python closure when its receiver disappears, so the next sample reached
`QLabel.setText()` on a deleted C++ object. `RecoveryPanel` had the same
service-outlives-widget pattern for `historyChanged`, `eventRecorded` and
`failure`. `NetworkPanel` already used bound panel methods and was retained as
a regression case.

Screenshots also showed dense Automation, Workspaces, Data Lifecycle and
Preferences → Shortcuts forms compressed below their usable height: form rows
overlapped, lower buttons and explanatory text were clipped, and long tab
strips had no safe way to scroll. `WorkspacePanel` additionally assigned
`QSpinBox` objects to `self.width` and `self.height`, shadowing
`QWidget.width()` / `QWidget.height()`.

## Fix

### Signal lifetime

* `PerformancePanel.sampleReady`, `RecoveryPanel.historyChanged`,
  `RecoveryPanel.eventRecorded` and `RecoveryPanel.failure` now connect to
  bound `QObject` slots on the panel (`_on_sample_ready`,
  `_on_history_changed`, `_on_failure`). Qt disconnects these automatically
  when the receiver is destroyed; no weak-reference helper or new runtime
  dependency is needed.
* `NetworkPanel` continues to connect `started`, `resultsReady` and `error` to
  bound panel methods. The new tests emit all three after deleting the panel.
* `MainWindow` tray workspace requests and theme changes also use bound slots
  instead of `self`-capturing lambdas, so their connections follow the window's
  QObject lifetime.

### Scroll-safe layout

* `phase6_widgets.PanelScrollArea` wraps a tab page with a resizable
  `QScrollArea`, scrollbars as needed, an explicit `panel` reference and a
  bounded minimum size derived from the panel's preferred size. Caps prevent a
  very tall report preview from creating an unbounded scroll region.
* `add_scrollable_tab()` wraps each Command Center tab, Preferences page and
  nested Automation subtab. `CommandCenterDialog.panel_at()`, `panel()` and
  `refresh_all()` reach the real panel through the wrapper; existing Phase 7–10
  Qt tests were updated accordingly.
* Both dialogs and the nested Automation tab widget enable tab-strip scroll
  buttons and disable text elision. Command Center now has a `900 × 560`
  minimum and a `1120 × 720` default; Preferences has a `640 × 520` minimum
  and a `760 × 620` default. Save/Close buttons remain outside the scroll
  area.
* `WorkspacePanel` window-dimension spin boxes are now `width_spin` and
  `height_spin`, so the inherited QWidget geometry methods remain callable.

## Regression tests

`tests/test_ui_lifetime_qt.py` covers:

* explicit `sip.delete()` of Performance, Recovery and Network panels followed
  by every associated long-lived service signal emission, plus deletion of a
  fully constructed Command Center dialog before all service signals fire;
* source guards against reintroducing `signal.connect(lambda ...)` in the Phase
  6 panels and context-bound tray/theme slots in `MainWindow`;
* all twelve Command Center tabs and thirteen Preferences pages being bounded
  `PanelScrollArea` instances, with tab-strip scroll buttons and no elision;
* `refresh_all()` still reaching the wrapped Performance panel, dense Workspaces
  and Data Lifecycle pages scrolling vertically at the minimum dialog size, and
  nested Automation subtabs scrolling without overlap;
* Preferences → Shortcuts scrolling while the wrapped Theme/History controls
  still save through the existing dialog API;
* callable `WorkspacePanel.width()` / `height()` geometry methods and bounded
  wrapper minimum sizes.

## Validation

Offscreen Qt validation in this workspace:

```text
tests/test_ui_lifetime_qt.py                 9 passed in 0.50s
full Qt suite (QT_QPA_PLATFORM=offscreen)    347 passed in 34.89s
full no-Qt suite                             225 passed, 12 skipped in 4.83s
python -m compileall -q whatsduo whatsduo.py windows   PASS
scripts/verify-ecosystem.py                  PASS (release 1.17.0 verified)
scripts/validate-packages.sh                 PASS (whatsduo_1.17.0_all.deb)
git diff --check                             PASS
```

The Qt runtime here uses offscreen generated library stubs; it is not a claim of
live GNOME/KDE, X11/Wayland, QtWebEngine, WhatsApp Web, real-network, QR
pairing, system D-Bus activation or packaged-install validation.

## Scope and safety

This change does not add a runtime dependency, network request, telemetry or
background job. It does not access session content, chat content, DOM state,
credentials, cookies, Chromium profile contents or encrypted backup plaintext,
and it does not delete quarantine or backup files. Config schema remains v2 and
all Phase 6–10 privacy/capability boundaries are unchanged.
