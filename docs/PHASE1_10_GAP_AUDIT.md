# Phase 1–10 gap audit and closure

**Status:** unreleased maintenance work against `1.17.0`. This is not a new
phase, version release or signed-release regeneration. Phase 5b remains
explicitly deferred.

## Scope and method

The audit compared the Phase 1–10 roadmap, implementation reports, architecture
ADRs, user guide, testing strategy, changelog, source and automated tests. It
looked for gaps that were inside completed phases: stale signal lifetimes,
broken/inherited Qt API use, stale documentation and missing regression
coverage. It did **not** implement Phase 5b (OS-confined executable plugins, a
network marketplace, signed production binaries/releases or automatic updates),
and it did not reinterpret technically restricted features as missing work.

## Findings and fixes

### 1. Long-lived signal senders still used `self`-capturing lambdas

PR #17 fixed the reported Command Center abort by converting
`PerformancePanel` / `RecoveryPanel` service connections to bound QObject
slots and covering `NetworkPanel` and main-window tray/theme signals. The wider
audit found the same lifetime pattern in other completed-phase adapters:

| Sender / receiver | Fix |
| --- | --- |
| Application-wide `QStyleHints.colorSchemeChanged` → `ThemeManager` | Bound QObject slot `_on_color_scheme_changed()`; Qt disconnects it with the manager. |
| `QWebEngineDownloadRequest` progress signals → `DownloadManager` | Weak context callback via `weak_slot(self, "_update", item)`. |
| Web-notification `closed` → `NotificationService` | Weak context callback via `weak_slot(self, "_forget", notification_id)`. |
| `_DiagnosticSignals.results` / `failed` → `NetworkDiagnosticsService` | New `_connect_diagnostic_signals()` uses `weak_slot(..., forward_signal_args=True)`, preserving `(payload, source)` argument order. |
| `QTimer.timeout` → `ReminderScheduler` | Bound slot `self.check` instead of a lambda. |
| Isolated-worker retry timer → `QWebEngineView` | Weak view reference in a named `reload_after_retry()` callback. |

`whatsduo/desktop/signal_lifetime.py` provides the dependency-free
`weak_slot()` helper. It holds weak references to the receiver and
weak-referenceable bound arguments, keeps immutable values as constants, and
optionally forwards signal arguments. Crucially, it also checks
`sip.isdeleted()` for Qt wrappers: `sip.delete()` can delete the C++ object
while leaving the Python wrapper alive, so a weak reference alone is not
sufficient to prevent a call into deleted Qt state.

Child-owned widget/action lambdas in dialogs, the tray, the isolated-workspace
launcher and the palette were reviewed and retained: their senders are children
of the receiver and cannot outlive it.

### 2. Controls shadowed inherited Qt APIs

`DownloadCard` assigned a `QLabel` to `self.size`, shadowing `QWidget.size()`.
`UpdateDialog` assigned a `QPlainTextEdit` to `self.result`, shadowing
`QDialog.result()`. They are now `self.size_label` and `self.result_view`.
The earlier `WorkspacePanel.width` / `height` spin-box shadowing fix from PR
#17 is covered by the same audit principle.

### 3. Documentation and ADR drift

* `README.md` still said “ADR-1 … ADR-27” despite ADR-30; it now says
  “ADR-1 … ADR-31” and lists the Phase 8/9/10, UI-fix and gap-audit reports.
* `docs/ARCHITECTURE.md` said “ADR-28/29 implement the Phase 8/9/10 …”
  boundaries; it now says ADR-28/29/30, adds **ADR-31 — Context-safe Qt signal
  lifetimes and Phase 1–10 gap closure**, and links the two later reports.
* `docs/ASSESSMENT.md` records the gap audit without changing the completed
  Phase 1–10 roadmap or reopening Phase 5b.
* `CHANGELOG.md`, `README.md` and `docs/TESTING.md` list the new files and
  regression coverage. Version `1.17.0` and the signed example release are
  unchanged.

## Regression tests

`tests/test_phase1_10_gap_audit_core.py` (pure, no Qt):

* `weak_slot()` call/forward/immutable-argument semantics, no owner retention,
  no-op after a weak bound argument is collected;
* source guards against the remaining long-lived `lambda` connections and for
  context-bound main-window slots;
* source guards against `DownloadCard.size` / `UpdateDialog.result` shadowing;
* current ADR range and README/architecture documentation references.

`tests/test_phase1_10_gap_audit_qt.py` (offscreen Qt):

* late Qt signal emission after deletion of a `ThemeManager`,
  `DownloadManager`, `NotificationService`, `NetworkDiagnosticsService` and a
  generic QObject receiver;
* `weak_slot()` no-op after `sip.delete()` of a QObject receiver;
* `DownloadCard.size()` and `UpdateDialog.result()` remain callable;
* diagnostic worker payloads still reach `_on_results(payload, source)` while
  the service is alive.

`tests/test_phase5_qt.py` was updated for `UpdateDialog.result_view`.

## Validation

```text
new gap-audit tests                          16 passed in 0.18s
full offscreen Qt suite                       363 passed in 26.39s
full no-Qt suite                              233 passed, 13 skipped in 4.33s
python -m compileall -q whatsduo whatsduo.py windows   PASS
scripts/verify-ecosystem.py                  PASS (release 1.17.0 verified)
scripts/validate-packages.sh                 PASS (whatsduo_1.17.0_all.deb)
git diff --check                             PASS
```

Offscreen Qt uses generated library stubs in this workspace; these results are
not a claim of live GNOME/KDE, X11/Wayland, QtWebEngine, WhatsApp Web,
real-network, QR pairing, system D-Bus activation or packaged-install
validation.

## Safety and remaining work

No new runtime dependency, network request, telemetry, background job, session/
chat/DOM/credential access, encrypted-backup plaintext, quarantine/backup
deletion, config-schema change, version bump or signed-release change is added.
Phase 5b remains future work. All Phase 1–10 privacy and capability boundaries
are unchanged.
