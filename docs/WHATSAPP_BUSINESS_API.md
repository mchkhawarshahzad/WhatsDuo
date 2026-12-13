# WhatsApp Business Cloud API — verification and inventory

WhatsDuo can verify a **permanent access token** for Meta's official WhatsApp
Business Cloud API and show you what your business account looks like to the
API. It is deliberately a *verification and inventory* integration: it reads
metadata and **never sends or receives a message**.

- Origin (fixed, not user-supplied): `https://graph.facebook.com`
- Code: `whatsduo/providers/whatsapp_business.py` (Qt-free),
  `whatsduo/ui/whatsapp_business_dialog.py` (Qt)
- Capability spec: `WHATSAPP_BUSINESS` in `whatsduo/core/capabilities.py`
- Tests: `tests/test_whatsapp_business_provider.py` (15),
  `tests/test_whatsapp_business_qt.py` (13)

Open it from **Tools → WhatsApp Business API**, or search "whatsapp" in the
`Ctrl+K` command palette.

## What it does

| Step | Endpoint | Result |
| --- | --- | --- |
| Verify the token | `GET /v21.0/{phone-number-id}` | Verified name, account status (`CONNECTED`, `RESTRICTED`, …), quality rating (`GREEN`/`YELLOW`/`RED`), platform type, official-business flag |
| List phone numbers *(optional)* | `GET /v21.0/{waba-id}/phone_numbers` | Up to 100 numbers with status and quality |
| List templates *(optional)* | `GET /v21.0/{waba-id}/message_templates` | Up to 200 templates: name, language, status, category |

The two listings run only if you also enter a **WhatsApp Business Account
ID**. They are best effort: if one fails, a successful verification is still
shown rather than discarded.

You need two non-secret resource ids from Meta Business Suite
(WhatsApp → API setup): the **Phone number ID** (required) and, for the
listings, the **WhatsApp Business Account ID** (optional).

## What it does not do

This is the important half. The provider:

- **sends no messages** — the module contains no `POST` at all, and its URL
  builder refuses `/{id}/messages` even if reached;
- **receives no messages** — there is no webhook and no polling of message
  history;
- **reads no message bodies, chat content, contacts or conversations**;
- **requests no template bodies** — only each template's name, language,
  status and category;
- is **not** rendered through QtWebEngine and is **not** a web-wrapper
  account — your real conversations stay in WhatsApp Web, exactly as before;
- adds nothing to an existing Chromium profile, cookie jar, session or QR
  login.

Its declared capabilities therefore include `official_api`,
`phone_number_list` and `message_templates`, and exclude
`message_content_access`, `quick_reply`, `compose_injection`,
`web_wrapper` and every other web surface. `web_providers()` still returns
only `whatsapp_web`.

## Trust and privacy model

| Concern | Handling |
| --- | --- |
| Token storage | Freedesktop **Secret Service only** (`secret-tool`), under the key `whatsapp_business.access_token`. Never in the config file, a backup, a log or an environment variable. If Secret Service is unavailable the token is used for that one verification and **never written to disk** — the dialog says so. |
| Token transmission | `Authorization: Bearer` header over HTTPS to the **fixed** `graph.facebook.com` origin. The origin is a module constant, not a field, so it cannot be redirected to another host. A redirect that leaves `graph.facebook.com` is refused. |
| Resource ids | `phone-number-id` and `waba-id` are validated against `[A-Za-z0-9_-]{1,64}` before they can reach a URL, which structurally forbids `/`, `?`, `#`, `..` and whitespace — no path traversal or query injection. |
| Error messages | Reduced to HTTP status plus the API's numeric `code` and `type`. The API's free-text `message` is **discarded** because it can echo identifiers, and the token is never included. |
| Response handling | 1 MiB cap, 10 s timeout, JSON-decoded defensively, unknown fields ignored, list entries that are not objects dropped, lists bounded (100 numbers / 200 templates). |
| Telemetry | None. Nothing is sent until you press **Save token and verify connection**. |
| Config schema | Two additive non-secret fields — `business_phone_number_id` and `business_waba_id` — with schema still at **v2**. Existing configs load unchanged and default to empty. |

## Relationship to the Matrix prototype

Both are official-API providers that verify credentials and list metadata
only. They differ where they must:

| | Matrix | WhatsApp Business |
| --- | --- | --- |
| Origin | User-supplied homeserver (bare HTTPS) | Fixed `graph.facebook.com` |
| Requests | `whoami` + `joined_rooms` | phone number + optional listings |
| Listing capability | `room_list` | `phone_number_list`, `message_templates` |
| Message content | none | none |

Neither is a full client, and neither can be added as a regular web-wrapper
account.

## Validation status

| Check | Result |
| --- | --- |
| `tests/test_whatsapp_business_provider.py` | 15 passed (Qt-free) |
| `tests/test_whatsapp_business_qt.py` | 13 passed (offscreen) |
| Full Qt suite | 506 passed |
| Full no-Qt suite | 287 passed, 17 skipped |

**Not validated:** this sandbox has no Meta access token and no route to
`graph.facebook.com`, so every network path here is exercised through a fake
opener only. The endpoint paths, field names and response shapes follow the
published Graph API but have **not** been confirmed against the live API. If a
field name differs in your API version the value is simply shown empty —
nothing fails open. Treat the first real verification as the actual test.
