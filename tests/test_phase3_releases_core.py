"""Qt-free tests for Phase 3: GitHub Releases discovery + signed verification.

These cover the trust chain end to end: GitHub Releases only *locates* a
candidate, the candidate's signed manifest is downloaded and checksum-checked,
and only a manifest whose Ed25519 signature verifies against the pinned keys
can produce ``update_available``.
"""

from __future__ import annotations

import io
import json
import pathlib
import urllib.error

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from whatsduo import __version__
from whatsduo.core.github_releases import (
    CHANNEL_BETA,
    CHANNEL_STABLE,
    OFFICIAL_REPOSITORY,
    CachedUpdate,
    DiscoveryResult,
    GitHubRateLimitError,
    GitHubRelease,
    GitHubReleaseError,
    ManifestVerificationError,
    ReleaseAsset,
    UpdateOutcome,
    check_for_update,
    describe_linux_packages,
    detect_architecture,
    discover_release,
    find_manifest_asset,
    github_releases_url,
    is_official_source,
    is_prerelease_tag,
    load_update_cache,
    normalize_channel,
    parse_tag_version,
    save_update_cache,
    select_release,
    strip_tag_prefix,
    supported_architectures,
    validate_asset_url,
    validate_github_api_url,
    verify_digest,
)
from whatsduo.core.releases import sign_release_manifest
from whatsduo.core.signing import public_key_pem, sha256_hex

# -- fixtures ---------------------------------------------------------------

KEY = Ed25519PrivateKey.generate()
TRUSTED = {"test-release": public_key_pem(KEY)}

ASSET_URL = (
    "https://github.com/mchkhawarshahzad/WhatsDuo/releases/download/"
    "v1.18.0/release-1.18.0.json"
)
RELEASE_PAGE = (
    "https://github.com/mchkhawarshahzad/WhatsDuo/releases/tag/v1.18.0"
)


def manifest_bytes(version: str = "1.18.0", key_id: str = "test-release") -> bytes:
    payload = sign_release_manifest(
        {
            "version": version,
            "date": "2026-12-11",
            "notes": "A verified test release.",
            "url": RELEASE_PAGE,
            "key_id": key_id,
        },
        KEY,
    )
    return json.dumps(payload).encode("utf-8")


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, url: str):
        super().__init__(data)
        self._url = url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False

    def geturl(self) -> str:
        return self._url


class FakeRouter:
    """Serves the releases API and the manifest asset by URL."""

    def __init__(self, releases, manifest: bytes, final_manifest_url: str = ""):
        self.releases = releases
        self.manifest = manifest
        self.final_manifest_url = final_manifest_url
        self.requests: list[str] = []

    def open(self, request, timeout=None):
        url = request.full_url
        self.requests.append(url)
        if "api.github.com" in url:
            return FakeResponse(json.dumps(self.releases).encode("utf-8"), url)
        return FakeResponse(self.manifest, self.final_manifest_url or url)


def release_json(tag: str, *, pre: bool = False, draft: bool = False, assets=()):
    return {
        "tag_name": tag,
        "name": tag,
        "draft": draft,
        "prerelease": pre,
        "published_at": "2026-12-11T00:00:00Z",
        "body": "Release notes for " + tag,
        "html_url": f"https://github.com/{OFFICIAL_REPOSITORY}/releases/tag/{tag}",
        "assets": list(assets),
    }


def manifest_asset(digest: str = "") -> dict:
    return {
        "name": "release-1.18.0.json",
        "size": 512,
        "content_type": "application/json",
        "browser_download_url": ASSET_URL,
        "digest": digest or ("sha256:" + sha256_hex(manifest_bytes())),
    }


def package_assets() -> list[dict]:
    return [
        {
            "name": "whatsduo_1.18.0_amd64.deb",
            "size": 1_000,
            "content_type": "application/vnd.debian.binary-package",
            "browser_download_url": (
                f"https://github.com/{OFFICIAL_REPOSITORY}/releases/download/"
                "v1.18.0/whatsduo_1.18.0_amd64.deb"
            ),
            "digest": "sha256:" + "a" * 64,
        },
        {
            "name": "whatsduo_1.18.0_arm64.rpm",
            "size": 2_000,
            "content_type": "application/x-rpm",
            "browser_download_url": (
                f"https://github.com/{OFFICIAL_REPOSITORY}/releases/download/"
                "v1.18.0/whatsduo_1.18.0_arm64.rpm"
            ),
            "digest": "sha256:" + "b" * 64,
        },
        {
            "name": "README.txt",
            "size": 10,
            "content_type": "text/plain",
            "browser_download_url": (
                f"https://github.com/{OFFICIAL_REPOSITORY}/releases/download/"
                "v1.18.0/README.txt"
            ),
            "digest": "",
        },
    ]


def default_releases() -> list[dict]:
    return [
        release_json("v1.17.0", assets=[manifest_asset()]),
        release_json("v1.18.0", assets=[manifest_asset()] + package_assets()),
        release_json("v1.19.0-beta.1", pre=True, assets=[manifest_asset()]),
        release_json("v2.0.0", draft=True, assets=[manifest_asset()]),
    ]


def run_check(opener, *, channel="stable", current=__version__, trusted=None,
              cache_path=None):
    return check_for_update(
        channel=channel,
        current_version=current,
        trusted_keys=trusted if trusted is not None else TRUSTED,
        opener=opener,
        cache_path=cache_path,
    )


# -- tag / version handling ------------------------------------------------


def test_tag_versions_normalise_and_reject_non_numeric():
    assert parse_tag_version("v1.18.0") == "1.18.0"
    assert parse_tag_version("1.18.0") == "1.18.0"
    assert strip_tag_prefix("V1.18.0") == "1.18.0"
    # A semver pre-release tag still compares on its numeric core.
    assert parse_tag_version("v1.19.0-beta.1") == "1.19.0"
    assert is_prerelease_tag("v1.19.0-beta.1") is True
    assert is_prerelease_tag("v1.19.0") is False
    for bad in ("nightly-latest", "latest", "", "v", "abc", "1.2.3.4.5"):
        with pytest.raises(ValueError):
            parse_tag_version(bad)


def test_channel_is_normalised_and_official_source_is_the_default():
    assert normalize_channel("BETA") == CHANNEL_BETA
    assert normalize_channel("nightly") == CHANNEL_STABLE
    assert normalize_channel(None) == CHANNEL_STABLE
    # Empty URL == official GitHub source; anything else is a custom source.
    assert is_official_source("") is True
    assert is_official_source("  ") is True
    assert is_official_source("https://example.org/current.json") is False
    assert OFFICIAL_REPOSITORY in github_releases_url()


def test_select_release_blocks_downgrades_drafts_and_stable_prereleases():
    releases = [
        GitHubRelease.from_dict(release_json(t, pre=p, draft=d))
        for t, p, d in (
            ("v1.17.0", False, False),
            ("v1.18.0", False, False),
            ("v1.19.0-beta.1", True, False),
            ("v2.0.0", False, True),
        )
    ]
    stable = select_release(releases, channel="stable", current_version="1.17.0")
    assert stable is not None and stable.tag_name == "v1.18.0"

    beta = select_release(releases, channel="beta", current_version="1.17.0")
    assert beta is not None and beta.tag_name == "v1.19.0-beta.1"

    # Drafts are never selectable, even on the beta channel.
    assert select_release(releases, channel="beta", current_version="2.0.0-rc1") is None

    # Strictly greater than the running version: no downgrade, no same-version loop.
    assert select_release(releases, channel="stable", current_version="9.0.0") is None
    assert select_release(releases, channel="stable", current_version="1.18.0") is None
    assert select_release(releases, channel="stable", current_version="1.18.0-beta") is None

    # A tag that is not a numeric version can never compare as an upgrade.
    unparseable = [GitHubRelease.from_dict(release_json("nightly-latest"))]
    assert select_release(unparseable, channel="beta", current_version="1.0.0") is None

    # At the same core version the stable build wins over its pre-release.
    tied = [
        GitHubRelease.from_dict(release_json("1.19.0-beta.1", pre=True)),
        GitHubRelease.from_dict(release_json("1.19.0")),
    ]
    assert select_release(tied, channel="beta", current_version="1.18.0").tag_name == "1.19.0"


def test_manifest_asset_is_located_in_preference_order():
    exact = GitHubRelease.from_dict(
        release_json("v1.18.0", assets=[
            manifest_asset(),
            {"name": "other.json", "size": 1, "content_type": "application/json",
             "browser_download_url": ASSET_URL},
        ])
    )
    assert find_manifest_asset(exact).name == "release-1.18.0.json"

    pre_release = GitHubRelease.from_dict(
        release_json("v1.19.0-beta.1", assets=[{
            "name": "release-1.19.0-beta.1.json", "size": 1,
            "content_type": "application/json", "browser_download_url": ASSET_URL,
        }])
    )
    assert find_manifest_asset(pre_release).name == "release-1.19.0-beta.1.json"

    no_json = GitHubRelease.from_dict(
        release_json("v1.18.0", assets=[{
            "name": "app.deb", "size": 1, "content_type": "x",
            "browser_download_url": ASSET_URL,
        }])
    )
    assert find_manifest_asset(no_json) is None


def test_linux_packages_are_described_but_never_downloaded():
    release = GitHubRelease.from_dict(release_json("v1.18.0", assets=package_assets()))
    packages = describe_linux_packages(release.assets)
    assert [p.filename for p in packages] == [
        "whatsduo_1.18.0_amd64.deb",
        "whatsduo_1.18.0_arm64.rpm",
    ]
    assert [p.architecture for p in packages] == ["amd64", "arm64"]
    assert [p.kind for p in packages] == ["deb", "rpm"]
    assert supported_architectures(packages) == ("amd64", "arm64")
    assert detect_architecture("whatsduo_1.17.0_arm64.deb") == "arm64"
    assert detect_architecture("whatsduo-1.17.0-x86_64.AppImage") == "amd64"
    assert detect_architecture("mystery.bin") == "unknown"
    # The README is not a package and is excluded.
    assert all(p.url.startswith("https://") for p in packages)


# -- network guards ---------------------------------------------------------


def test_api_discovery_is_restricted_to_the_github_api_host():
    assert validate_github_api_url(github_releases_url()).startswith("https://api.github.com")
    for bad in (
        "http://api.github.com/repos/x/y/releases",
        "https://evil.example/repos/x/y/releases",
        "https://github.com/mchkhawarshahzad/WhatsDuo/releases",
        "file:///etc/passwd",
        "not a url",
    ):
        with pytest.raises(GitHubReleaseError):
            validate_github_api_url(bad)


def test_asset_downloads_are_restricted_to_github_owned_hosts():
    assert validate_asset_url(ASSET_URL) == ASSET_URL
    assert validate_asset_url(
        "https://objects.githubusercontent.com/github-production-release-asset-2e65be/x"
    ).startswith("https://objects.githubusercontent.com/")
    for bad in (
        "http://github.com/x/y.json",
        "https://evil.example/release-1.18.0.json",
        "https://github.com.evil.example/x.json",
        "file:///etc/passwd",
        "https://user:pass@github.com/x.json",
    ):
        with pytest.raises(GitHubReleaseError):
            validate_asset_url(bad)


def test_rate_limit_is_reported_without_a_partial_result():
    class RateLimited:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 403, "Forbidden",
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1790000000"},
                io.BytesIO(b"{}"),
            )

    with pytest.raises(GitHubRateLimitError) as info:
        run_check(RateLimited())
    assert "rate limit" in str(info.value).lower()
    assert "no partial result" in str(info.value).lower()

    # A plain 503 is a different, non-rate-limit failure.
    class Broken:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 503, "Unavailable", {}, io.BytesIO(b"{}")
            )

    with pytest.raises(GitHubReleaseError) as plain:
        run_check(Broken())
    assert not isinstance(plain.value, GitHubRateLimitError)


def test_digest_validation_rejects_mismatched_and_malformed_checksums():
    data = b"manifest bytes"
    verify_digest(data, "sha256:" + sha256_hex(data))
    verify_digest(data, sha256_hex(data))  # bare hex is accepted
    with pytest.raises(GitHubReleaseError, match="does not match"):
        verify_digest(data, "sha256:" + "0" * 64)
    with pytest.raises(GitHubReleaseError, match="malformed"):
        verify_digest(data, "sha256:zz")
    with pytest.raises(GitHubReleaseError, match="malformed"):
        verify_digest(data, "md5:abc")
    verify_digest(data, "")  # no published digest means no check to perform


# -- the trust chain --------------------------------------------------------


def test_official_discovery_verifies_before_reporting_an_update():
    router = FakeRouter(default_releases(), manifest_bytes())
    outcome = run_check(router)
    assert outcome.update_available is True
    assert outcome.reason == "verified_update"
    assert outcome.check.latest_version == "1.18.0"
    assert outcome.check.signature_verified is True
    assert outcome.from_cache is False
    assert outcome.check.release_url == RELEASE_PAGE
    assert outcome.release is not None and outcome.release.tag_name == "v1.18.0"
    # One metadata request plus one manifest download; no package is fetched.
    assert len(router.requests) == 2
    assert all("api.github.com" in u or u == ASSET_URL for u in router.requests)
    assert not any(u.endswith(".deb") or u.endswith(".rpm") for u in router.requests)
    assert [p.architecture for p in outcome.packages] == ["amd64", "arm64"]
    assert outcome.checksums["whatsduo_1.18.0_amd64.deb"] == "sha256:" + "a" * 64


def test_unsigned_or_unverifiable_releases_are_rejected_not_trusted():
    # 1. Bad signature (digest made consistent so the signature is what fails).
    tampered = json.loads(manifest_bytes())
    tampered["signature"] = "AAAA"
    tampered_bytes = json.dumps(tampered).encode("utf-8")
    releases = [release_json("v1.18.0", assets=[manifest_asset(
        digest="sha256:" + sha256_hex(tampered_bytes))])]
    with pytest.raises(ManifestVerificationError, match="signature"):
        run_check(FakeRouter(releases, tampered_bytes))

    # 2. Untrusted signing key.
    other_key = Ed25519PrivateKey.generate()
    with pytest.raises(ManifestVerificationError, match="Untrusted"):
        run_check(
            FakeRouter(default_releases(), manifest_bytes()),
            trusted={"other": public_key_pem(other_key)},
        )

    # 3. Published checksum does not match the downloaded bytes.
    bad_digest = [release_json(
        "v1.18.0", assets=[manifest_asset(digest="sha256:" + "9" * 64)])]
    with pytest.raises(ManifestVerificationError, match="checksum"):
        run_check(FakeRouter(bad_digest, manifest_bytes()))

    # 4. A malformed payload is rejected.
    with pytest.raises(ManifestVerificationError):
        run_check(FakeRouter(default_releases(), b"not json at all"))

    # 5. A release that exists but publishes no signed manifest is not offered.
    no_manifest = [release_json("v1.18.0", assets=[{
        "name": "app.deb", "size": 1, "content_type": "x",
        "browser_download_url": f"https://github.com/{OFFICIAL_REPOSITORY}"
                                "/releases/download/v1.18.0/app.deb",
    }])]
    outcome = run_check(FakeRouter(no_manifest, manifest_bytes()))
    assert outcome.update_available is False
    assert outcome.reason == "no_signed_manifest"
    assert outcome.check is None


def test_no_newer_release_is_reported_as_up_to_date_not_as_an_error():
    outcome = run_check(FakeRouter([release_json("v1.17.0", assets=[manifest_asset()])],
                                   manifest_bytes()))
    assert outcome.update_available is False
    assert outcome.reason == "no_newer_release"
    assert outcome.check is None

    empty = run_check(FakeRouter([], manifest_bytes()))
    assert empty.update_available is False
    assert empty.reason == "no_newer_release"


def test_beta_channel_discovers_prereleases_and_stable_ignores_them():
    releases = [
        release_json("v1.18.0", assets=[manifest_asset()]),
        release_json("v1.19.0-beta.1", pre=True, assets=[manifest_asset()]),
    ]
    discovery = discover_release(channel="stable", current_version=__version__,
                                 opener=FakeRouter(releases, manifest_bytes()))
    assert discovery.candidate.tag_name == "v1.18.0"
    discovery_beta = discover_release(channel="beta", current_version=__version__,
                                      opener=FakeRouter(releases, manifest_bytes()))
    assert discovery_beta.candidate.tag_name == "v1.19.0-beta.1"
    assert discovery_beta.channel == CHANNEL_BETA


def test_discovery_result_is_explicitly_unverified_metadata():
    outcome = run_check(FakeRouter(default_releases(), manifest_bytes()))
    discovery = outcome.discovery
    assert isinstance(discovery, DiscoveryResult)
    body = discovery.to_dict()
    # Discovery output carries candidate metadata only — never a claim of
    # verification, and never notes or packages presented as trusted.
    assert "signature_verified" not in body
    assert body["found"] is True
    assert body["candidate_tag"] == "v1.18.0"
    assert body["manifest_asset"] == "release-1.18.0.json"


# -- cache ------------------------------------------------------------------


def test_cache_replays_without_network_and_is_never_freshly_verified(tmp_path):
    cache = tmp_path / "update-cache.json"
    first = run_check(FakeRouter(default_releases(), manifest_bytes()), cache_path=cache)
    assert first.from_cache is False
    assert cache.is_file()

    # A replay must not touch the network at all.
    replay_router = FakeRouter([], b"")
    second = run_check(replay_router, cache_path=cache)
    assert second.from_cache is True
    assert replay_router.requests == []
    assert second.update_available is True
    assert second.check.latest_version == "1.18.0"

    payload = second.to_dict()
    assert payload["metadata_freshness"] == "cached"
    assert payload["cached_at"] == first.checked_at
    assert "not checked again" in payload["verification_note"]
    # The replay still reports the original verification, not a new one.
    assert payload["check"]["signature_verified"] is True

    # The stored file records the original verification time, not "now".
    stored = load_update_cache(cache)
    assert stored is not None
    assert stored.verified_at == first.checked_at


def test_stale_cache_for_another_version_or_channel_is_refetched(tmp_path):
    cache = tmp_path / "update-cache.json"
    run_check(FakeRouter(default_releases(), manifest_bytes()), cache_path=cache)

    # Different installed version: the cached answer no longer applies.
    older_router = FakeRouter(default_releases(), manifest_bytes())
    older = run_check(older_router, cache_path=cache, current="1.0.0")
    assert older.from_cache is False
    assert len(older_router.requests) == 2

    # A different channel must not be served from the other channel's cache.
    # (Stable-only releases so the beta selection still finds a consistent
    # manifest for whatever tag it picks.)
    stable_only = [
        release_json("v1.17.0", assets=[manifest_asset()]),
        release_json("v1.18.0", assets=[manifest_asset()] + package_assets()),
    ]
    beta_router = FakeRouter(stable_only, manifest_bytes())
    beta = run_check(beta_router, cache_path=cache, channel="beta")
    assert beta.from_cache is False
    assert len(beta_router.requests) == 2


def test_cache_file_is_owner_only_and_rejects_foreign_formats(tmp_path):
    cache = tmp_path / "nested" / "update-cache.json"
    outcome = run_check(FakeRouter(default_releases(), manifest_bytes()), cache_path=cache)
    assert save_update_cache(cache, outcome.cached()) is True
    mode = cache.stat().st_mode & 0o777
    assert mode == 0o600, f"cache must be owner-only, got {oct(mode)}"

    # A foreign or corrupt cache is simply ignored, never trusted.
    cache.write_text(json.dumps({"format": "something-else"}), encoding="utf-8")
    assert load_update_cache(cache) is None
    cache.write_text("{not json", encoding="utf-8")
    assert load_update_cache(cache) is None
    cache.write_text(json.dumps({
        "format": "whatsduo-update-cache-v1",
        "verified_at": "",
        "result": {},
    }), encoding="utf-8")
    assert load_update_cache(cache) is None
    # A symlink is refused rather than followed.
    link = tmp_path / "link.json"
    link.symlink_to(cache)
    assert load_update_cache(link) is None

    # And a usable cache still round-trips.
    assert save_update_cache(cache, outcome.cached()) is True
    restored = load_update_cache(cache)
    assert restored is not None and restored.channel == CHANNEL_STABLE


def test_cached_outcome_stale_for_current_version_is_discarded():
    stale = CachedUpdate(
        result={
            "channel": "stable",
            "current_version": "1.17.0",
            "update_available": True,
            "reason": "verified_update",
            "check": {
                "current_version": "1.17.0",
                "latest_version": "1.18.0",
                "update_available": True,
                "notes": "n",
                "release_url": RELEASE_PAGE,
                "key_id": "test-release",
                "signature_verified": True,
            },
        },
        verified_at="2026-12-11T00:00:00+00:00",
        channel="stable",
    )
    # Claiming an update newer than what it actually names -> unusable.
    bogus = CachedUpdate(
        result={**stale.result, "current_version": "1.19.0"},
        verified_at=stale.verified_at,
        channel="stable",
    )
    assert UpdateOutcome.restore_from_cache(bogus) is None
    # A matching cache restores cleanly and stays marked as cached.
    restored = UpdateOutcome.restore_from_cache(stale)
    assert restored is not None
    assert restored.from_cache is True
    assert restored.update_available is True
    assert restored.check.latest_version == "1.18.0"


def test_saved_cache_shape_is_stable_and_bounded(tmp_path):
    outcome = run_check(FakeRouter(default_releases(), manifest_bytes()))
    body = outcome.payload()
    assert body["channel"] == CHANNEL_STABLE
    assert body["update_available"] is True
    assert body["reason"] == "verified_update"
    assert body["manifest_asset"] == "release-1.18.0.json"
    assert body["release"]["tag_name"] == "v1.18.0"
    assert body["release"]["notes"].startswith("Release notes")
    assert len(body["linux_packages"]) == 2
    # Freshness lives outside the cached payload so it can never be replayed
    # as if it were new.
    assert "from_cache" not in body
    assert "metadata_freshness" not in body
    fresh = outcome.to_dict()
    assert fresh["from_cache"] is False
    assert fresh["metadata_freshness"] == "fetched"
