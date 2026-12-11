# Phase 4a implementation report — consent-gated AI text tools

Implemented on branch `arena/88072b3a-whatsduo` after Phase 3 was merged into
`main` as `f38cd49` (v1.9.0). This is the **first independently testable slice**
of Phase 4, not the whole phase. The full Phase 4 roadmap also includes
per-account process isolation and a second provider prototype using an official
API; those remain Phase 4b.

**Version:** 1.10.0. **Config schema:** still v2; additive, bounded, non-secret
AI preferences only. **Dependencies introduced:** none. The optional external
provider uses Python's standard `urllib` and `json`; the existing
`cryptography>=42` dependency is unchanged.

| Slice | Content | Tests |
| --- | --- | --- |
| 4a.1 | Pure-Python `core/ai.py` capability matrix, per-request consent binding and `AIAssistant` facade | `tests/test_ai.py` |
| 4a.2 | `providers/ai.py` offline local provider + optional OpenAI-compatible external provider | `tests/test_ai.py` |
| 4a.3 | `ui/ai_dialog.py` exact disclosure, consent UI, API-key management and clipboard-only results | `tests/test_ai_dialog.py` |
| 4a.4 | Sidebar/shortcut/D-Bus/Preferences wiring, config fields, fresh-config shortcut fix | `tests/test_models.py`, `tests/test_config.py`, `tests/test_desktop.py`, `tests/test_ui_smoke.py` |
| 4a.5 | Version/packaging metadata, ADR-18, assessment/restrictions/user/testing docs, this report | `tests/test_packaging.py`, `compileall`, `bash -n`, DEB build |

---

## Scope decision

The original Phase 4 roadmap in `docs/ASSESSMENT.md` lists four deliverables:
consent-gated AI provider abstraction, translation/rewrite, per-account process
isolation enabling true per-account proxies, and a second provider prototype
using an official API. The exit criteria are an explicit consent UI +
disclosure and an enforced capability matrix.

This slice implements the **AI** deliverable and its exit criteria. It does
**not** attempt process isolation in the same increment: QtWebEngine proxy flags
are process-wide, so honest per-account proxies require one OS process per
account plus IPC and lifecycle work. That remains a separate Phase 4b design,
not a fake UI control. No second messenger provider is added.

| Roadmap item | Action here |
| --- | --- |
| Consent-gated AI provider abstraction | Implemented |
| Translation / rewrite on user-pasted text | Implemented (external provider; offline provider offers rewrite/tidy only) |
| Explicit consent UI + disclosure | Implemented |
| Capability matrix enforced | Implemented as a separate AI capability matrix |
| Per-account process isolation / per-account proxies | Deferred to Phase 4b |
| Second provider prototype using official API | Deferred to Phase 4b |
| Signed plugin ecosystem / validated non-DEB packages / signed updates | Deferred to Phase 5 |

---

## 1. Consent, capability and provider contracts

* **Files created/modified:** `whatsduo/core/ai.py`,
  `whatsduo/providers/ai.py`, `whatsduo/providers/__init__.py`,
  `whatsduo/core/models.py`, `tests/test_ai.py`, `tests/test_models.py`,
  `tests/test_config.py`, `docs/ARCHITECTURE.md`.
* **Technical details:** `AIProviderCapabilities` declares `rewrite`,
  `translate`, `external_network`, `requires_api_key` and `max_input_chars`.
  `AIAssistant.run()` validates the request against the selected provider's
  matrix, checks a per-request `AIConsent`, and only then calls the provider.
  `AIConsent` is a SHA-256 fingerprint over the exact pasted text, operation,
  target language, provider id, endpoint, model, policy version, capability
  flags and disclosure text. Changing any of these invalidates consent; there
  is no blanket "always allow" setting. `AIRequest.validate()` bounds text and
  target-language length and requires a language for translation.
* **Config:** `AppSettings` gains `ai_provider`, `ai_endpoint`, `ai_model` and
  `ai_target_language`. They are bounded, NUL-free, non-secret and additive;
  schema stays v2. `AppSettings.shortcuts` now uses `default_shortcuts()` as
  its dataclass default, fixing a fresh-install regression where the in-memory
  config had an empty shortcut map until the first restart. The new default is
  `ai_tools = Ctrl+Shift+A`. `AppConfig.replace_from()` automatically carries
  the new fields through backup restore.
* **Dependencies:** none. `core/ai.py` imports only the existing
  `SecretStore` adapter.
* **Tests:** capability matrices for both providers; unsupported operations
  rejected; consent bound to text, operation, provider, endpoint and
  disclosure; request length/language validation; additive settings round-trip;
  no `api_key` or key value in `AppSettings.to_dict()` or `config.json`;
  fresh-config default shortcuts; backup-restore settings identity.
* **Known limitations:** Python strings are immutable, so a pasted prompt
  cannot be reliably zeroised in memory. Prompts/results are cleared from
  dialog widgets on close but are never written to config, history or a log.
* **Docs:** ADR-18, `docs/ASSESSMENT.md` §7–8, `docs/RESTRICTIONS.md`,
  `docs/USER_GUIDE.md` §AI text tools, `docs/TESTING.md` items 29–32.

## 2. Offline and optional external providers

* **Files created/modified:** `whatsduo/providers/ai.py`,
  `tests/test_ai.py`, `docs/ARCHITECTURE.md`, `docs/RESTRICTIONS.md`.
* **Technical details:** `LocalTextToolsProvider` is the default. It performs
  deterministic whitespace cleanup, preserves blank lines as paragraphs, makes
  no network request, uses no API key, and is explicitly labelled **not
  generative AI**. `OpenAICompatibleProvider` posts an OpenAI-compatible
  chat-completions JSON body with a fixed instruction and the exact pasted text
  as the user message. It validates HTTPS endpoints (or loopback HTTP for local
  models), rejects embedded credentials and unsafe schemes, caps response size
  and output length, and uses a 15-second timeout. API keys are supplied only
  in an `Authorization: Bearer …` header, never in the URL, body, argv or a
  config file.
* **Proxy handling:** external requests honour a configured HTTP proxy via
  `urllib.request.ProxyHandler`; loopback endpoints bypass it. A configured
  SOCKS5 proxy disables the external provider's capabilities because standard
  `urllib` cannot use SOCKS5 — the UI then offers no external operations
  instead of silently bypassing the proxy.
* **Dependencies:** none new (standard `urllib`, `json`, `re`, `logging`).
* **Tests:** deterministic offline rewrite; external payload contains only
  exact text, fixed instruction and model metadata; key is in the header but
  not the body; wrong/missing consent and missing/unavailable Secret Service
  block requests; endpoint validation; HTTP-proxy handler; loopback bypass;
  SOCKS5-disabled capabilities; response size/format failures; no network call
  during payload preview.
* **Known limitations:** the external provider's retention policy, model
  quality and availability are outside WhatsDuo's control. The exact pasted
  text and a fixed instruction do leave the machine after consent; users are
  told not to paste secrets. `urllib` does not support SOCKS5 here.
* **Docs:** ADR-18, `docs/USER_GUIDE.md` §AI text tools and §Network / proxy,
  `docs/RESTRICTIONS.md`, `docs/TESTING.md` item 32.

## 3. AI text tools dialog and Secret Service keys

* **Files created/modified:** `whatsduo/ui/ai_dialog.py`,
  `tests/test_ai_dialog.py`, `whatsduo/ui/security_dialog.py`,
  `docs/USER_GUIDE.md`, `docs/TESTING.md`.
* **Technical details:** `AIDialog` populates its operation combo only from the
  selected provider's capability matrix. It offers **Paste from clipboard** as
  an explicit user action, never reads a `QWebEngineView`, and shows the exact
  local text or exact external JSON request body before enabling Run. The
  consent checkbox is cleared whenever provider, operation, target language or
  text changes, and after every run. Results are read-only; **Copy result**
  uses the system clipboard and there is no compose-box injection. Closing the
  dialog clears prompt, preview and result widgets and persists only the
  selected provider and default target language.
  `AIKeyDialog` stores/forgets external API keys through `AIAssistant` →
  `SecretStore`. It uses a password field, never displays a stored key, and
  reports honestly when Secret Service is unavailable. The security centre's
  telemetry text now distinguishes automatic third-party requests from
  optional consent-gated external AI.
* **Dependencies:** none new.
* **Tests:** local/external capability-driven operation lists; exact preview;
  consent reset on text change; run disabled without consent or key; offline
  local run; external run with a fake opener; API-key store/forget; unavailable
  Secret Service; SOCKS5-disabled controls; paste/copy clipboard actions;
  no prompt/result/key persisted on close.
* **Known limitations:** real GNOME/KDE keyring behaviour, real external AI
  endpoints and clipboard managers require the manual checklist. No AI history
  is kept by design.
* **Docs:** `docs/USER_GUIDE.md` §AI text tools / §Privacy & security,
  `docs/TESTING.md` items 29–31, `CHANGELOG.md`.

## 4. Application wiring, version and packaging

* **Files created/modified:** `whatsduo/ui/main_window.py`,
  `whatsduo/ui/dialogs.py`, `whatsduo/app.py`,
  `whatsduo/desktop/dbus_service.py`, `tests/test_desktop.py`,
  `tests/test_ui_smoke.py`, `tests/test_packaging.py`, `README.md`,
  `CHANGELOG.md`, `docs/ASSESSMENT.md`, `docs/ARCHITECTURE.md`,
  `docs/RESTRICTIONS.md`, `docs/USER_GUIDE.md`, `docs/TESTING.md`,
  `docs/PHASE2_IMPLEMENTATION.md`, `docs/PHASE3_IMPLEMENTATION.md`,
  `docs/PHASE4_IMPLEMENTATION.md`, `whatsduo/__init__.py`, `pyproject.toml`,
  `packaging/deb/DEBIAN/control`, `packaging/whatsduo.spec`,
  `packaging/PKGBUILD`, `packaging/snapcraft.yaml`,
  `packaging/AppImage/build-appimage.sh`,
  `packaging/org.whatsduo.WhatsDuo.appdata.xml`.
* **Technical details:** `app.py` builds one `SecretStore` and one
  `AIAssistant` and injects them into `MainWindow`. The sidebar gains **AI text
  tools**, `Ctrl+Shift+A` is handled by the existing shortcut filter, and
  D-Bus gains `OpenAITools()`. Preferences gains an **AI** tab for non-secret
  default provider/endpoint/model/target-language settings; saving those
  settings rebuilds the assistant. Restoring an encrypted backup also rebuilds
  it so restored AI preferences take effect without stale endpoint/model state.
  Version metadata is 1.10.0 across Python, DEB, RPM, Arch, Snap, AppImage,
  AppStream and README; AppStream and RPM changelogs gained a new release
  entry. Dependency declarations are unchanged.
* **Dependencies:** none new; CI still installs only `pytest` and
  `cryptography`.
* **Tests:** D-Bus `OpenAITools()` signature; MainWindow AI dialog injection,
  sidebar button and shortcut; assistant rebuild after AI preferences;
  Preferences AI tab persists only non-secret settings; required report linked
  from README; version single-sourcing and AppStream XML; DEB build and shell
  syntax.
* **Known limitations:** Flatpak/Snap/RPM/Arch/AppImage recipes remain
  untested starting points; only the DEB build is exercised here. Release
  signing, automatic updates, a D-Bus activation file and a plugin repository
  remain Phase 5 work.
* **Docs:** `README.md`, `CHANGELOG.md`, `docs/PHASE4_IMPLEMENTATION.md`,
  `docs/USER_GUIDE.md`, `docs/TESTING.md`, `docs/ARCHITECTURE.md` ADR-18.

---

## WhatsApp restrictions honoured

* No DOM injection, `runJavaScript(`, `QWebEngineScript(`, unofficial WhatsApp
  API, authentication/encryption bypass or private-message access.
* AI tools operate only on text explicitly pasted into their own dialog; no
  `QWebEngineView`, chat list, message body, compose box, cookie, account id or
  profile path is read for AI.
* Results are clipboard-only; there is no compose-box injection and no AI
  prompt/result history.
* Messenger `ProviderCapabilities.message_content_access` remains `False`; the
  AI capability matrix is separate so the UI never implies WhatsApp Web
  exposes message content.
* Telemetry remains hard-disabled. No automatic third-party request was added;
  external AI requests require per-request consent and exact disclosure.
* No plaintext API key, prompt or result is written to `config.json`, a backup,
  a log or the request-body preview; there is no plaintext key fallback.

## Validation

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest tests` (no usable Qt) | **103 passed, 4 skipped** |
| `LD_LIBRARY_PATH=/tmp/qtstub QT_QPA_PLATFORM=minimal .venv/bin/python -m pytest tests` | **155 passed** |
| `.venv/bin/python -m compileall -q whatsduo whatsduo.py windows` | OK |
| `bash -n scripts/build-deb.sh packaging/AppImage/build-appimage.sh` | OK |
| `./scripts/build-deb.sh /tmp/whatsduo-deb-out` | built `whatsduo_1.10.0_all.deb`; DEB metadata, `python3-cryptography` dependency, desktop entry and no `__pycache__` verified |
| D-Bus metaObject signatures with stub Qt | `OpenAITools()` present alongside Phase 1/2/3 methods |
| Version single-sourcing / AppStream / required docs / `git diff --check` | OK |

Real QtWebEngine rendering, QR pairing, live GNOME/KDE Secret Service,
notifications, tray, audio, X11/Wayland, session D-Bus and real external AI
endpoints remain untestable in this sandbox; manual checklist items 29–32 in
`docs/TESTING.md` cover the new features.

## Known limitations / deferred

* This is Phase 4a only. Per-account process isolation (true per-account
  proxies), a second messenger provider using an official API, plugin
  isolation and a signed plugin ecosystem are not implemented.
* The offline provider is deterministic whitespace cleanup, not generative AI.
* External AI provider retention, model behaviour and availability are outside
  WhatsDuo's control. Do not paste secrets.
* Python strings cannot be reliably zeroised in memory; prompts/results are
  cleared from UI widgets on close but are not persisted.
* External AI is unavailable when Secret Service is unavailable or a SOCKS5
  proxy is configured. A configured HTTP proxy is honoured; loopback endpoints
  bypass it.
* Chromium profile cookies remain unencrypted on disk during normal use.
* Flatpak/Snap/RPM/Arch/AppImage recipes are untested starting points; release
  signing and automatic updates are not implemented.
* The legacy `windows/whatsduo_win.py` fork is still unchanged.
