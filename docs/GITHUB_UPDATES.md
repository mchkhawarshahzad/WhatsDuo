# GitHub Releases update checks

WhatsDuo discovers updates from the project's **GitHub Releases** page and only
offers one after the release's signed manifest has been verified. The official
repository is configured for you: a normal user never types a manifest URL.

- Source of truth: `mchkhawarshahzad/WhatsDuo` releases
- Trust anchor: the pinned Ed25519 release key exported as
  `TRUSTED_RELEASE_KEYS` from `whatsduo/ecosystem/keys.py`
- Code: `whatsduo/core/github_releases.py` (Qt-free) and
  `whatsduo/ui/update_dialog.py` (Qt)
- Tests: `tests/test_phase3_releases_core.py`,
  `tests/test_phase3_releases_qt.py`

## What the user sees

**Settings → Check for updates** opens the update dialog:

| Control | Behaviour |
| --- | --- |
| **Release channel** | `Stable` (default) or `Stable + Beta`. The choice is stored in `AppSettings.update_channel`. |
| **Custom manifest URL** | Advanced. **Leave it empty** to use the official GitHub source. A non-empty URL selects a custom trusted manifest source. |
| **Source line** | States which source is active: the official repository, or the advanced custom source. |
| **Check now** | Runs one check. Nothing runs at startup or in the background. |
| **Open release page** | Enabled only once a result has been verified; opens the verified HTTPS release page. |

The result pane reports the installed version, the latest verified version, the
release date, the release notes, the running architecture, the published Linux
packages with their architectures, each asset's published SHA-256 checksum, and
whether the metadata was **fetched** just now or replayed from **cache**.

## The trust chain

Discovery never establishes trust. The order below is enforced in
`check_for_update()`:

1. **Locate.** `GET https://api.github.com/repos/<repo>/releases?per_page=30`
   — one bounded request (512 KiB cap, 30 releases parsed). The response is
   untrusted metadata: `DiscoveryResult` says so explicitly and is never
   presented as an update on its own.
2. **Select.** `select_release()` picks the highest *strictly newer* release for
   the channel. Drafts are always skipped; the stable channel also skips
   pre-releases (GitHub's `prerelease` flag **and** semver tags such as
   `v1.19.0-beta.1`). Tags that are not numeric versions — `nightly-latest`,
   `latest` — can never compare as an upgrade.
3. **Fetch the manifest.** Only the small signed JSON asset is downloaded
   (64 KiB cap). **Packages are never downloaded.** The download must stay on
   GitHub-owned hosts (`github.com`, `api.github.com`,
   `objects.githubusercontent.com`, `release-assets.githubusercontent.com`), so a
   redirect to anywhere else is refused.
4. **Check the checksum.** The asset's published SHA-256 (`digest` field) is
   compared with the downloaded bytes before anything else is parsed.
5. **Verify the signature.** The manifest's Ed25519 signature is verified
   against the pinned key in `whatsduo/ecosystem.keys.TRUSTED_RELEASE_KEYS`.
   Unknown key ids, bad signatures, unsupported formats, unknown manifest
   fields and non-canonical payloads are all rejected.
6. **Cross-check.** The signed manifest's version must equal the numeric core
   of the release tag it is attached to, and must be newer than the installed
   version.

Only step 6 succeeding produces `update_available: true`.

### What is rejected, and how it is reported

| Situation | Result |
| --- | --- |
| No release newer than the installed version | `update_available: false`, reason `no_newer_release` — not an error |
| Newer release exists but publishes no signed manifest | `update_available: false`, reason `no_signed_manifest` — **never offered** |
| Published checksum does not match the bytes | error, nothing shown |
| Signature invalid, or signing key not pinned | error, nothing shown |
| Manifest malformed, has unknown fields, or describes a different release tag | error, nothing shown |
| Signed manifest is not newer than the install | `update_available: false`, reason `manifest_version_not_newer` |
| GitHub API rate limited | dedicated message with the reset time and retry delay; **no partial result** |
| Network failure | sanitised message; no crash, no result |

Rejections surface as a warning dialog plus the same text in the result pane.
`ManifestVerificationError` exists so a release that fails verification is
*visible* rather than silently reported as "you are up to date".

## Channels

`normalize_channel()` maps anything unknown to `stable`, so a corrupted config
can never silently switch a user onto pre-releases.

- **Stable** — published stable releases only.
- **Stable + Beta** — also includes pre-releases.

The channel is stored additively in `AppSettings.update_channel`
(default `"stable"`). The config schema stays at **v2**; existing files load
unchanged and simply gain the default.

## Custom manifest sources (advanced)

A non-empty **Custom manifest URL** selects a custom source. It goes through
`validate_manifest_url()` (HTTPS, or loopback HTTP for local tests), then
`fetch_signed_release()` and the *same* `verify_signed_release()` with the
*same* pinned keys. There is therefore no weaker path: the advanced option can
only ever be as strict as the official source.

Clearing the field returns the dialog to the official GitHub source.

## Caching

`AppSettings` has no new secret and nothing is cached in the profile. The
dialog writes one file, `<config root>/update-cache.json`:

- written atomically (`os.replace`) with owner-only `0600` permissions;
- bounded (512 KiB) and rejected if the format is foreign, truncated or corrupt;
- symlinks are refused rather than followed.

A cached entry stores the original `verified_at` timestamp and the verified
result. On read it is revalidated against the installed version and the
selected channel; if either differs it is discarded and the check runs again.

**A cache hit is never a fresh verification.** The result is always labelled
`metadata_freshness: "cached"` with a note that the signature was not checked
again, while still carrying the original `signature_verified: true` from the
verification that produced it.

## Rate limits and network behaviour

- One metadata request plus at most one manifest download per check.
- `X-RateLimit-Remaining: 0`, `X-RateLimit-Reset` and `Retry-After` are read to
  produce a specific message; a plain 403/503 is reported separately.
- All bodies are size-capped and JSON-decoded defensively.
- No account id, cookie, session, credential, chat content or device data is
  ever sent. The only outbound traffic is to `api.github.com` and GitHub's own
  asset hosts, and only after **Check now**.

## What is deliberately not implemented

These are unchanged from the earlier update work and remain out of scope:

- **No automatic update.** Nothing is downloaded or installed by the app, ever.
- **No silent install, no background polling, no startup check.**
- **No package download or execution.** Packages are listed as metadata only,
  so the user can fetch one themselves.
- **No signed binary infrastructure, key rotation or rollback.** A verified
  manifest tells you a release exists and links to it; installing it is the
  user's action.
- **No telemetry or update reporting.**

## Tests

```bash
# Qt-free trust chain
PYTHONPATH=/tmp/noqt:. python -m pytest -o addopts='' -q tests/test_phase3_releases_core.py

# Dialog behaviour (offscreen Qt)
QT_QPA_PLATFORM=offscreen python -m pytest -o addopts='' -q tests/test_phase3_releases_qt.py
```

The core suite covers tag/version normalisation, downgrade and draft
protection, channel selection, manifest-asset preference, package
classification, host allowlists, rate-limit detection, checksum validation,
the full verification chain (good path plus five rejection paths) and cache
replay/invalidation. The Qt suite covers the default official source, the
result fields, cached labelling, channel persistence, custom-source parity,
and the guarantee that no package URL is ever requested.
