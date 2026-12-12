# Signed ecosystem examples

These files demonstrate the Phase 5a package formats. They are **declarative
data**, not executable plugin code.

- `hello-panel.wdplugin` — a signed read-only top-navigation-bar panel and a
  notification-count-only lifecycle hook.
- `accent-theme.wdplugin` — a signed theme overriding three colour tokens.
- `release-1.12.0.json` — a signed release manifest for an explicit update
  check. It is metadata only; the app never downloads or installs an update
  automatically.

The bundled trust anchors live in `whatsduo/ecosystem/keys.py`. They were
created with ephemeral development keys whose private halves were discarded.
Production distributors must replace them with keys they control. To make your
own packages:

```bash
python3 scripts/generate-ed25519-key.py --private /secure/path/plugin.pem --public ./my-plugin.pub
python3 scripts/sign-package.py --manifest manifest.json --content panel.json \
  --key /secure/path/plugin.pem --output my-plugin.wdplugin
python3 scripts/sign-release.py --manifest release.json \
  --key /secure/path/release.pem --output current.json
```

Keep private keys outside the repository and protected with `0600` permissions.
The package verifier accepts only public keys already trusted by the app.
