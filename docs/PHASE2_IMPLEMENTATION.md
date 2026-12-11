# Phase 2 implementation report

Implemented on branch `arena/62c58c8b-whatsduo` after Phase 1 was merged into
`main` as `d71fef5` (v1.7.0). This phase is a small, independently testable
productivity increment — **not** a rewrite.

## Scope decision

The original Phase 2 roadmap in `docs/ASSESSMENT.md` listed notification centre
UI, focus-mode scheduling, shortcut editor, download manager/custom directory/
cache cleanup and detached/mini/always-on-top windows. All of those were already
implemented and shipped in Phase 1, so they are **not duplicated here**. This
phase adds the genuinely remaining work:

| Slice | Content | Tests |
| --- | --- | --- |
| 2a | Pure-Python `MessageTemplate` / `TemplateStore`, `Reminder` / `ReminderStore` | `tests/test_templates.py`, `tests/test_reminders.py` |
| 2b | Additive config schema v2, validation, bounds, account-removal cleanup | `tests/test_phase2_config.py`, `test_models.py`, `test_config.py`, `test_accounts.py` |
| 2c | `ReminderScheduler`, local reminder notifications, new D-Bus slots, capability-gated `findText()` | `tests/test_desktop.py`, `tests/test_session_adapter.py` |
| 2d | Templates/reminders/find dialogs, notification filters, scrollable sidebar, shortcuts | `tests/test_ui_smoke.py` |
| 2e | Version metadata, AppStream/RPM changelog, user guide, testing checklist, ADRs, this report | `tests/test_packaging.py`, `compileall`, `bash -n`, DEB build |

**Version:** 1.8.0. **Dependencies introduced:** none at runtime; no new
`requirements.txt`, `pyproject.toml` or system packages. All new domain code
uses the Python standard library and all new UI code uses PyQt6 modules already
required by Phase 1.

---

## 1. Additive config schema v2

* **Files created/modified:** `whatsduo/core/templates.py`,
  `whatsduo/core/reminders.py`, `whatsduo/core/models.py`,
  `whatsduo/core/config.py`, `whatsduo/core/accounts.py`, `whatsduo/app.py`,
  `tests/test_phase2_config.py`, `tests/test_models.py`,
  `tests/test_config.py`, `tests/test_accounts.py`.
* **Technical details:** `SCHEMA_VERSION = 2`; `AppConfig` gains optional
  `templates: list[MessageTemplate]` and `reminders: list[Reminder]`.
  `from_dict()` ignores malformed records rather than failing the whole load;
  `to_dict()` writes both arrays. Bounded `TemplateStore` / `ReminderStore`
  objects preserve the identity of `AppConfig`'s lists, so CRUD and
  `ConfigStore.save()` trim/write the same objects. Loading a v1 document or a
  legacy `accounts.json` list is additive: accounts, profile directory names,
  QR sessions, settings, notification history and PIN verifiers are preserved.
  `AccountRegistry.remove()` deletes reminders for the removed account.
* **Dependencies:** none.
* **Tests:** v1 → v2 migration with all existing fields intact; v2 round-trip
  of template and reminder text; shortcut defaults; list bounds on save;
  reminder cleanup on account removal.
* **Known limitations:** future schema changes still need explicit migrations;
  unknown keys are ignored. Local template/reminder text inherits `0600`
  config-file permissions but is not separately encrypted.
* **Docs:** `docs/ARCHITECTURE.md` ADR-2/ADR-12, `docs/ASSESSMENT.md` §6/§7,
  `docs/USER_GUIDE.md` (First run), `CHANGELOG.md`.

## 2. Clipboard-only message templates

* **Files created/modified:** `whatsduo/core/templates.py`,
  `whatsduo/ui/templates_dialog.py`, `whatsduo/ui/main_window.py`,
  `whatsduo/app.py`, `tests/test_templates.py`, `tests/test_ui_smoke.py`.
* **Technical details:** `MessageTemplate` validates ID/title/body/timestamp,
  truncates to 120/4,000 characters and rejects non-finite timestamps.
  `TemplateStore` provides bounded add/update/remove/get/search/clear with a
  100-record cap. `TemplatesDialog` has real add/edit/delete/filter controls
  and **Copy to clipboard** via `QApplication.clipboard().setText()`. There is
  deliberately no "insert into chat" control, no `runJavaScript(...)` call and
  no `QWebEngineScript`. Sidebar button + `Ctrl+Shift+T` open the dialog.
* **Dependencies:** none new (`QApplication.clipboard()` is Qt Widgets).
* **Tests:** CRUD, search, limits, empty/oversized/invalid values, serialisation,
  write-through list sharing, and an offscreen dialog test that checks the
  clipboard and persisted config.
* **Known limitations:** the user must paste the copied text manually. WhatsApp
  Web exposes no supported compose-box API; template insertion is a permanent
  technical restriction, not a deferred feature.
* **Docs:** `docs/RESTRICTIONS.md`, `docs/USER_GUIDE.md` §Productivity,
  `docs/ARCHITECTURE.md` ADR-13.

## 3. Local account reminders

* **Files created/modified:** `whatsduo/core/reminders.py`,
  `whatsduo/desktop/reminders.py`, `whatsduo/desktop/notifications.py`,
  `whatsduo/ui/reminders_dialog.py`, `whatsduo/ui/main_window.py`,
  `whatsduo/app.py`, `tests/test_reminders.py`, `tests/test_desktop.py`,
  `tests/test_ui_smoke.py`.
* **Technical details:** `Reminder` stores an account ID, title, optional note,
  due timestamp, repeat interval, done flag and last-fired timestamp, with
  finite-number validation and a 200-record cap. `ReminderScheduler` is a
  `QObject` with a 30-second `QTimer`; its `check(now=...)` method is directly
  testable, emits `reminderDue` exactly once per due time, marks one-offs done
  or advances repeaters from the firing time, and persists via `ConfigStore`.
  `app.py` also calls `check()` once at startup. `NotificationService` gained
  `notify_reminder()` — it reuses the existing draft/redaction/history pipeline
  and requests a native **Open account** action rather than the web
  notification's **Open chat** action. `MainWindow._on_reminder_due()` maps the
  reminder to an account and focuses it through the existing notification
  service. `RemindersDialog` provides add/delete/mark-done/clear-done with a
  clear statement that these are app-level, not conversation, reminders.
  Sidebar button + `Ctrl+Shift+R` open the dialog.
* **Dependencies:** none new.
* **Tests:** due/fired-once semantics, repeating reschedule, validation/bounds,
  account cleanup, serialisation, scheduler emission and persistence, local
  notification draft/history, D-Bus-free service behaviour, offscreen dialog
  and due-notification routing.
* **Known limitations:** repeating reminders reschedule once from the firing
  time; missed intervals while the app was closed are not replayed. One-off
  reminders due while closed fire at next launch. Focus mode, quiet hours and
  per-account mute suppress the native notification (the event is still
  recorded locally). No conversation-level reminders are possible.
* **Docs:** `docs/RESTRICTIONS.md`, `docs/USER_GUIDE.md` §Productivity,
  `docs/ARCHITECTURE.md` ADR-13, `CHANGELOG.md`.

## 4. Capability-gated in-page find

* **Files created/modified:** `whatsduo/desktop/sessions.py`,
  `whatsduo/ui/find_bar.py`, `whatsduo/ui/main_window.py`,
  `whatsduo/core/models.py`, `tests/test_session_adapter.py`,
  `tests/test_ui_smoke.py`.
* **Technical details:** `SessionManager.find_text()` checks the provider's
  `page_search` capability, then calls the official
  `QWebEngineView.findText()` API with `FindBackward` /
  `FindCaseSensitively` flags and a result callback. `clear_find()` removes the
  highlight. `FindBar` provides next/previous, match case, status feedback and
  a real `Esc` shortcut that works while its line edit has focus. Sidebar
  button + `Alt+F` open it; `Esc`/close clears the highlight.
* **Dependencies:** none new (`QWebEnginePage.FindFlag` is already available).
* **Tests:** flag construction and callback on a fake QtWebEngine adapter,
  unsupported/missing account handling, highlight clearing, offscreen find-bar
  interaction (including `Esc` from the focused line edit) and shortcut-free
  direct method calls.
* **Known limitations:** this searches only the currently rendered page. It is
  not global chat search, does not search another account, and does not read
  WhatsApp chat data. Providers must declare `page_search=True`.
* **Docs:** `docs/RESTRICTIONS.md`, `docs/USER_GUIDE.md` §Productivity,
  `docs/ARCHITECTURE.md` ADR-14.

## 5. Notification-centre filtering, scrollable sidebar, shortcuts

* **Files created/modified:** `whatsduo/ui/dialogs.py`,
  `whatsduo/ui/main_window.py`, `whatsduo/core/models.py`,
  `tests/test_ui_smoke.py`.
* **Technical details:** `NotificationCenterDialog` adds text search, account
  filter, unread-only toggle and copy-selected-text over the existing bounded
  local history, plus an explicit note that this is not a WhatsApp unread list.
  `MainWindow._build_sidebar()` now returns a `QScrollArea` with a resizable
  content widget, so a large account list no longer pushes controls off-screen.
  `default_shortcuts()` gains `find_in_page`, `templates` and `reminders`;
  `AppSettings.from_dict()` merges them into existing user shortcut maps, and
  the Preferences shortcut editor picks them up automatically.
* **Dependencies:** none new.
* **Tests:** offscreen filter-by-text/account/unread, mark-read, copy-selected,
  find-bar visibility/status/clear, and persistence through the config store.
* **Known limitations:** "unread" refers to WhatsDuo notification-history
  entries only; it is not a WhatsApp unread-chat filter. Ctrl/Cmd shortcuts
  remain deliberately ignored while the web view has focus and uses a Ctrl/Cmd
  modifier.
* **Docs:** `docs/USER_GUIDE.md` §Sidebar / §Productivity / §Keyboard shortcuts,
  `docs/ARCHITECTURE.md` ADR-14.

## 6. D-Bus actions

* **Files created/modified:** `whatsduo/desktop/dbus_service.py`,
  `whatsduo/app.py`, `tests/test_desktop.py`, `docs/USER_GUIDE.md`.
* **Technical details:** new `@pyqtSlot()` methods `OpenTemplates()`,
  `OpenReminders()` and `FindInPage()` call the corresponding `MainWindow`
  actions through the existing callback map. This keeps the Wayland-safe
  approach from ADR-6/ADR-8: no global key grab, just methods the user can bind
  in GNOME/KDE settings.
* **Dependencies:** none new (QtDBus was already required).
* **Tests:** metaObject signature check without a session bus.
* **Known limitations:** D-Bus activation via a `.service` file is still not
  shipped; the methods are available while the app is running.
* **Docs:** `docs/USER_GUIDE.md` §System-wide shortcuts.

## 7. Version, packaging and documentation

* **Files created/modified:** `whatsduo/__init__.py`, `pyproject.toml`,
  `packaging/deb/DEBIAN/control`, `packaging/snapcraft.yaml`,
  `packaging/PKGBUILD`, `packaging/AppImage/build-appimage.sh`,
  `packaging/whatsduo.spec`,
  `packaging/org.whatsduo.WhatsDuo.appdata.xml`, `README.md`, `CHANGELOG.md`,
  `docs/ASSESSMENT.md`, `docs/ARCHITECTURE.md`, `docs/RESTRICTIONS.md`,
  `docs/USER_GUIDE.md`, `docs/TESTING.md`, `docs/PHASE1_IMPLEMENTATION.md`,
  `docs/PHASE2_IMPLEMENTATION.md`, `tests/test_packaging.py`.
* **Technical details:** version bumped to 1.8.0 across all single-sourced
  metadata; AppStream and RPM changelogs gained a new release entry. The
  historical Phase 1 report now says "1.7.0 at release". The assessment keeps
  its original roadmap but records Phase 2 status and the v2 config shape.
  ADR-12/13/14 document the additive schema, restriction boundary and
  capability-gated find. The restriction test now rejects an actual
  `runJavaScript(...)` call without rejecting a sentence that says no such call
  exists.
* **Dependencies:** none new.
* **Tests:** version single-sourcing, AppStream XML, required docs linked from
  README, shell script syntax, no DOM-injection calls in application source.
* **Known limitations:** Flatpak/Snap/RPM/Arch/AppImage recipes are still
  untested starting points; only the DEB build is exercised here. Release
  signing, automatic updates, a D-Bus activation file and a plugin repository
  remain Phase 5 work.
* **Docs:** this report plus all updated guides above.

---

## WhatsApp restrictions honoured

* No DOM injection, `runJavaScript`, `QWebEngineScript`, unofficial WhatsApp
  API, authentication/encryption bypass or private-message access.
* Templates are clipboard-only; no compose-box insertion.
* Reminders are local account reminders; no conversation reminders.
* Find is per rendered page via `QWebEngineView.findText()`; no global chat
  search, chat folders/pins or unread-chat filters.
* Notification-centre "unread" applies only to WhatsDuo's local notification
  history.
* No external AI, telemetry, analytics or third-party requests were added.
* No plaintext credentials are stored; the existing PBKDF2 PIN verifier and
  `0600` atomic config are unchanged.

## Validation

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest tests` (no usable Qt) | **71 passed, 3 skipped** |
| `LD_LIBRARY_PATH=/tmp/qtstub QT_QPA_PLATFORM=minimal .venv/bin/python -m pytest tests` | **109 passed** |
| `.venv/bin/python -m compileall -q whatsduo whatsduo.py windows` | OK |
| `bash -n scripts/build-deb.sh packaging/AppImage/build-appimage.sh` | OK |
| `./scripts/build-deb.sh /tmp/whatsduo-deb-out` | built `whatsduo_1.8.0_all.deb`; DEB metadata, desktop entry and no `__pycache__` verified |
| D-Bus metaObject signatures with stub Qt | `OpenTemplates()`, `OpenReminders()`, `FindInPage()` present alongside Phase 1 methods |
| Version single-sourcing | `test_packaging.py` passes for 1.8.0 |

Real QtWebEngine rendering, QR pairing, live GNOME/KDE notifications, tray,
audio, X11/Wayland and session D-Bus remain untestable in this sandbox; the
manual checklist in `docs/TESTING.md` items 19–23 covers the new features.

## Known limitations / deferred

* WhatsApp Web still exposes no supported message-content, chat-metadata,
  compose-box, quick-reply or connection-state API.
* Chromium profile cookies remain unencrypted on disk; filesystem encryption
  is still recommended.
* Per-account proxies still require one OS process per account (Phase 4).
* Phase 3 (encrypted backup/restore, deeper Secret Service use, permission
  audit) is implemented in v1.9.0; see `docs/PHASE3_IMPLEMENTATION.md`.
  Phase 4a (consent-gated AI text tools) is implemented in v1.10.0; see
  `docs/PHASE4_IMPLEMENTATION.md`. Phase 4b (per-account process isolation)
  and Phase 5 (signed plugin ecosystem, validated non-DEB packages, signed
  updates) remain future work.
* The legacy `windows/whatsduo_win.py` fork is still unchanged.
