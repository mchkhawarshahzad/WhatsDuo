# Desktop notification troubleshooting

**Scope:** native Linux desktop delivery for WhatsDuo notifications on Ubuntu
GNOME and other freedesktop-compatible environments. This guide explains the
actual delivery path, how to tell whether a notification really reached the
desktop (as opposed to only the in-app notification centre), and what to do
when it did not.

This is documentation for existing functionality hardened in the Phase 1
notification-delivery work. It introduces no new runtime dependency, network
request, telemetry or background job.

## How a message becomes a desktop notification

```text
WhatsApp Web page
  └─ QWebEngineProfile.setNotificationPresenter()      (per-account profile)
       └─ ChatSession._on_web_notification()           (no in-page .show())
            └─ ChatSession.webNotification signal
                 └─ SessionManager → NotificationService.present(account, note)
                      ├─ build_draft(): per-account mute, focus/quiet hours,
                      │                 preview redaction  (privacy policy)
                      ├─ workspace policy + Phase 6 routing rules
                      ├─ short-window duplicate guard
                      └─ desktop delivery attempt:
                           1. D-Bus org.freedesktop.Notifications  (full support)
                           2. notify-send CLI                      (fallback)
                           3. QSystemTrayIcon.showMessage          (last resort)
                      └─ in-app notification history (independent of desktop)
```

The in-app notification centre is **always** updated for routed notifications,
whether or not a desktop popup appeared. An entry in the centre is therefore
**not** proof that the desktop was notified — check *Preferences →
Notifications → Desktop delivery* for the real delivery channel.

## Delivery channels and what each supports

| Channel | Appears in GNOME notification centre | Open chat action | Replacement/grouping | Sounds |
| --- | --- | --- | --- | --- |
| D-Bus `org.freedesktop.Notifications` | Yes | Yes (calls the official `QWebEngineNotification.click()`) | Yes (`replaces_id` per account) | Yes |
| `notify-send` fallback | Usually | No | No | Yes |
| System tray bubble | Only with a tray extension | No | No | Yes |

WhatsDuo prefers the D-Bus path and only falls back when it is **certain** no
popup was created (no session bus, no notification daemon, invalid interface,
or an explicit daemon error reply). If the D-Bus outcome is *uncertain* (call
failure or an unusable reply), no fallback popup is created, so a message can
never be shown twice by two mechanisms.

## Reading the diagnostics

Open **Preferences → Notifications**. The *Desktop delivery* row shows a
live snapshot, with **Refresh diagnostics** to re-check a daemon that started
after WhatsDuo, and **Send test notification** to attempt one real popup.

The report includes:

* `session_bus_connected` — a D-Bus session bus is reachable.
* `notification_service_registered` — `org.freedesktop.Notifications` has an
  owner (GNOME Shell, dunst, mako, …).
* `interface_valid` / `actions_subscribed` / `closed_subscribed` — QtDBus can
  call `Notify` and receives `ActionInvoked` / `NotificationClosed`.
* `server_name` / `server_vendor` / `server_version` / `capabilities` — from
  the daemon's `GetServerInformation` reply.
* `session_type` — `wayland`, `x11` or `unknown` (from `XDG_SESSION_TYPE`).
* `focus_mode` / `quiet_hours_active` / `hide_previews` / `routing_enabled` —
  application-side policy that may suppress or redact delivery.
* `last_delivery` — the most recent structured attempt: channel,
  `notification_id`, fixed reason code, whether a fallback ran.
* `recommendations` — fixed, actionable next steps.

The report never contains message titles or bodies, account names or IDs,
daemon error strings, credentials or D-Bus unique names. Reason codes are a
fixed vocabulary, so arbitrary daemon text cannot leak into logs or reports.

### Reason codes

| Code | Meaning | Typical fix |
| --- | --- | --- |
| `suppressed` | Focus mode, quiet hours, muted account or a routing rule blocked delivery. | Expected behaviour; check the centre for the reason. |
| `duplicate_suppressed` | An identical message notification was delivered within the last few seconds. | Expected; history still records it. |
| `session_bus_connected` false → `session_bus_disconnected` | No D-Bus session bus. | Launch WhatsDuo from a desktop session; check `DBUS_SESSION_BUS_ADDRESS`. |
| `notification_daemon_unavailable` | Nothing owns `org.freedesktop.Notifications`. | Start GNOME Shell or install/enable `dunst` / `mako`. |
| `notification_interface_invalid` | Service exists but QtDBus cannot use it. | Restart WhatsDuo once the daemon is up. |
| `notify_reply_error` | The daemon returned a D-Bus error. | Check Do Not Disturb and per-app notification settings. |
| `notify_call_failed` | The call did not complete; delivery uncertain → no fallback popup. | Refresh diagnostics; check the bus. |
| `daemon_returned_invalid_id` | Success reply without a usable ID; no fallback popup. | Daemon bug or unusual implementation; see `server_name`. |
| `fallback_unavailable` | Neither `notify-send` nor the tray could display anything. | Install `libnotify-bin`, or enable a tray. |

## Why an incoming message might not appear on the desktop

Work through these in order; each maps to a real code path.

1. **Focus mode or quiet hours.** *Chat → Focus mode* or a scheduled quiet
   window suppresses desktop delivery by design. The centre still records the
   item as suppressed. Use **Turn off focus mode** in the centre's banner.
2. **Muted account or hidden previews.** Per-account mute blocks delivery;
   hidden previews replace the body with `New message (preview hidden)` —
   the popup should still appear, just without content.
3. **Workspace policy or routing rules.** Automation → Notification routing can
   suppress desktop popups for specific accounts, workspace, type or focus
   context while still routing to the centre.
4. **No D-Bus session bus.** Headless/SSH launches have no
   `DBUS_SESSION_BUS_ADDRESS`; the report shows
   `session_bus_connected: false`.
5. **No notification daemon.** Minimal WMs may have none running. Install
   `dunst` or `mako`, or use GNOME Shell.
6. **Desktop Do Not Disturb / per-app settings.** GNOME's notification
   settings can mute an app while the D-Bus call still succeeds. WhatsDuo
   reports `delivered_via: dbus` because the daemon accepted it — check the
   desktop's own switch for `WhatsDuo`.
7. **Actions missing.** If the daemon does not advertise the `actions`
   capability, the popup appears but **Open chat** does nothing. The report's
   recommendations call this out.
8. **Duplicate guard.** Two identical messages within ~5 seconds produce one
   popup; the second is recorded with `duplicate_suppressed`.

### Open chat does not open the correct account

* The action only works on the D-Bus path — `notify-send` and tray bubbles
  have no action buttons.
* The daemon must advertise `actions` in its capabilities.
* After a daemon restart, WhatsDuo re-subscribes to `ActionInvoked`; use
  **Refresh diagnostics** if the first click after a restart is missed.
* The click calls the official `QWebEngineNotification.click()` and focuses
  the owning account's existing Chromium profile — it never recreates or
  modifies a profile, cookie store or QR login.

## Ubuntu GNOME checklist

1. Confirm the session bus: `echo "$DBUS_SESSION_BUS_ADDRESS"` is non-empty.
2. Confirm the service: `gdbus call --session --dest org.freedesktop.DBus
   --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.ListNames`
   includes `org.freedesktop.Notifications`.
3. Open **Preferences → Notifications → Send test notification**. If it
   reports delivery but nothing appears, the desktop is muting the app —
   check *Settings → Notifications → WhatsDuo* and Do Not Disturb.
4. Read the `last_delivery` reason code and follow the matching row above.
5. Send a real message to yourself and confirm the popup **and** the centre
   entry; then verify **Open chat** focuses the right account.

## Compatibility with other desktop environments

WhatsDuo speaks only the `org.freedesktop.Notifications` freedesktop
specification plus the `notify-send` and tray fallbacks. It does not use
GNOME-only, KDE-only or systemd notification APIs.

| Environment | Expected behaviour |
| --- | --- |
| **Ubuntu / GNOME on Wayland** | Fully supported path. Popups land in the GNOME notification centre; actions work when GNOME advertises them. `XDG_SESSION_TYPE=wayland` is reported in diagnostics. |
| **Ubuntu / GNOME on X11** | Same D-Bus path; identical behaviour. |
| **KDE Plasma** | Supported via Plasma's freedesktop notification daemon; the `org.whatsduo.WhatsDuo` desktop-entry hint resolves the app icon/name. |
| **dunst / mako (tiling WMs)** | Supported. Dunst and mako advertise `actions`, so **Open chat** works. Confirm they are running and own the service name. |
| **No notification daemon** | Falls back to `notify-send` (if `libnotify-bin` is installed) and then a tray bubble; both lose actions and replacement grouping. The report says so explicitly. |
| **No tray extension on GNOME** | The last-resort tray bubble may not be visible; install the AppIndicator extension or a notification daemon. |

Wayland and X11 differ only in windowing: notification delivery is the same
D-Bus call in both, so this document applies to either. What differs is the
desktop's own notification centre and Do Not Disturb implementation.

## What is deliberately not supported

These are architectural limits, not bugs — see `docs/RESTRICTIONS.md`:

* **Quick reply** from a notification: WhatsApp Web exposes no supported
  compose-box API, and WhatsDuo does not inject JavaScript.
* Reading chat content, cookies, tokens or DOM state to build a notification.
* Sending messages from a personal WhatsApp Web account through any API
  (the official Business Cloud API is a separate, unimplemented capability).
* Bypassing a desktop's Do Not Disturb or per-app mute switches.

## Related documentation

* `docs/USER_GUIDE.md` → *Notifications* — user-facing settings.
* `docs/TESTING.md` → automated notification tests.
* `docs/ARCHITECTURE.md` → ADRs for notification routing and privacy.
* `docs/RESTRICTIONS.md` — what QtWebEngine and WhatsApp Web expose.
