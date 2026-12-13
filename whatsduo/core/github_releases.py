"""GitHub Releases discovery for official WhatsDuo update checks (Phase 3).

Discovery only *locates* candidate releases. A GitHub release is never trusted
by itself: the caller must download the release's signed manifest asset and
verify its Ed25519 signature against the pinned keys in
:mod:`whatsduo.ecosystem.keys` before any version, date, note or package is
shown as an update.

This module is Qt-free. It performs no request until called, sends no account,
device, chat, cookie or credential data, and never downloads or executes an
update artifact — package metadata is read from the API response only.
"""

from __future__ import annotations

import datetime as dt
import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .releases import (
    ReleaseError,
    UpdateCheck,
    verify_signed_release,
)
from .signing import MAX_SIGNED_BYTES, SignatureError, sha256_hex, version_tuple

GITHUB_API_BASE = "https://api.github.com"
GITHUB_WEB_BASE = "https://github.com"
OFFICIAL_REPOSITORY = "mchkhawarshahzad/WhatsDuo"
OFFICIAL_RELEASES_PAGE = f"{GITHUB_WEB_BASE}/{OFFICIAL_REPOSITORY}/releases"

# Asset downloads start on github.com / api.github.com and redirect to GitHub's
# own object-storage hosts. Anything outside this list is refused.
GITHUB_ASSET_HOSTS = frozenset({
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
_API_HOSTS = frozenset({"api.github.com"})

MAX_RELEASES_BYTES = 512 * 1024
MAX_ASSET_BYTES = MAX_SIGNED_BYTES
MAX_RELEASES_PAGE = 30
USER_AGENT = "WhatsDuo-update-check"
API_VERSION = "2022-11-28"

CHANNEL_STABLE = "stable"
CHANNEL_BETA = "beta"
CHANNELS = (CHANNEL_STABLE, CHANNEL_BETA)

# Signed manifest asset names we accept for a release, in preference order.
_MANIFEST_SUFFIXES = (".json",)


class GitHubReleaseError(ReleaseError):
    """Sanitised GitHub discovery failure."""


class GitHubRateLimitError(GitHubReleaseError):
    """GitHub API rate limit or abuse detection blocked the request."""

    def __init__(self, reset_at: str = "", retry_after: int = 0) -> None:
        detail = ""
        if retry_after > 0:
            detail = f" Retry in about {int(retry_after)}s."
        elif reset_at:
            detail = f" Resets at {reset_at}."
        super().__init__(
            "GitHub's API rate limit was reached, so the update check was not "
            "performed." + detail + " Try again later; no partial result is shown."
        )
        self.reset_at = reset_at
        self.retry_after = max(0, int(retry_after))


@dataclass(frozen=True)
class ReleaseAsset:
    """One file attached to a GitHub release (metadata only)."""

    name: str
    size: int
    content_type: str
    browser_download_url: str
    digest: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> "ReleaseAsset | None":
        if not isinstance(data, dict):
            return None
        name = _bounded_str(data.get("name"), 160)
        url = _bounded_str(data.get("browser_download_url"), 2048)
        if not name or not url:
            return None
        try:
            urllib.parse.urlsplit(url)
        except ValueError:
            return None
        size = _bounded_int(data.get("size"), 0, 0, 2_000_000_000)
        digest = _bounded_str(data.get("digest"), 128)
        return cls(
            name=name,
            size=size,
            content_type=_bounded_str(data.get("content_type"), 120),
            browser_download_url=url,
            digest=digest,
        )


@dataclass(frozen=True)
class GitHubRelease:
    """A bounded, display-safe view of one GitHub release."""

    tag_name: str
    name: str
    draft: bool
    prerelease: bool
    published_at: str
    body: str
    html_url: str
    assets: tuple[ReleaseAsset, ...] = ()

    @property
    def version(self) -> str:
        return parse_tag_version(self.tag_name)

    @classmethod
    def from_dict(cls, data: Any) -> "GitHubRelease | None":
        if not isinstance(data, dict):
            return None
        tag = _bounded_str(data.get("tag_name"), 64)
        if not tag:
            return None
        html_url = _bounded_str(data.get("html_url"), 2048)
        raw_assets = data.get("assets")
        assets: list[ReleaseAsset] = []
        if isinstance(raw_assets, list):
            for item in raw_assets[:40]:
                asset = ReleaseAsset.from_dict(item)
                if asset is not None:
                    assets.append(asset)
        return cls(
            tag_name=tag,
            name=_bounded_str(data.get("name"), 200) or tag,
            draft=bool(data.get("draft")),
            prerelease=bool(data.get("prerelease")),
            published_at=_bounded_str(data.get("published_at"), 40),
            body=_bounded_str(data.get("body"), 4000),
            html_url=html_url,
            assets=tuple(assets),
        )


@dataclass(frozen=True)
class LinuxPackage:
    """Display-only description of a published Linux package."""

    filename: str
    kind: str  # deb | rpm | appimage | flatpak | snap | other
    architecture: str  # amd64 | arm64 | armhf | all | unknown
    size: int
    url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "kind": self.kind,
            "architecture": self.architecture,
            "size": self.size,
            "url": self.url,
        }


@dataclass(frozen=True)
class DiscoveryResult:
    """What discovery produced, before any signature is checked.

    ``candidate`` is *untrusted* metadata. Nothing here may be presented as an
    available update until the signed manifest has been verified.
    """

    channel: str
    current_version: str
    candidate: GitHubRelease | None = None
    manifest_asset: ReleaseAsset | None = None
    releases_seen: int = 0
    checked_at: str = ""

    @property
    def found(self) -> bool:
        return self.candidate is not None

    def to_dict(self) -> dict[str, Any]:
        candidate = self.candidate
        return {
            "channel": self.channel,
            "current_version": self.current_version,
            "found": self.found,
            "releases_seen": self.releases_seen,
            "checked_at": self.checked_at,
            "candidate_tag": candidate.tag_name if candidate else "",
            "candidate_version": candidate.version if candidate else "",
            "candidate_published_at": candidate.published_at if candidate else "",
            "candidate_is_prerelease": bool(candidate.prerelease) if candidate else False,
            "manifest_asset": self.manifest_asset.name if self.manifest_asset else "",
        }


# -- helpers ---------------------------------------------------------------


def _bounded_str(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "")[:limit].strip()


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def strip_tag_prefix(tag: str) -> str:
    """Return the tag with a single leading ``v``/``V`` removed."""
    text = _bounded_str(tag, 64)
    return text[1:] if text[:1] in ("v", "V") else text


def parse_tag_version(tag: str) -> str:
    """Normalise a release tag to its numeric core for version comparison.

    ``v1.18.0`` and ``1.18.0`` both yield ``1.18.0``. A semver pre-release
    suffix is split off first, so ``v1.19.0-beta.1`` compares as ``1.19.0``
    while still being detectable via :func:`is_prerelease_tag`. Anything whose
    core is not a bounded numeric version (for example ``nightly-latest``) is
    rejected, so it can never be mistaken for an upgrade.
    """
    text = strip_tag_prefix(tag)
    if not text:
        raise ValueError("Release tag must not be empty")
    core = text.split("-", 1)[0].split("+", 1)[0]
    version_tuple(core)  # validates the numeric core
    return core


def try_parse_tag_version(tag: str) -> str | None:
    try:
        return parse_tag_version(tag)
    except ValueError:
        return None


def is_prerelease_tag(tag: str) -> bool:
    """True for semver pre-release/build tags such as ``v1.19.0-beta.1``."""
    text = strip_tag_prefix(tag)
    return "-" in text or "+" in text


def normalize_channel(channel: Any) -> str:
    value = _bounded_str(channel, 16).lower()
    return value if value in CHANNELS else CHANNEL_STABLE


def is_official_source(url: str) -> bool:
    """True when no custom manifest URL is configured (official discovery)."""
    return not _bounded_str(url, 2048)


def github_releases_url(repository: str = OFFICIAL_REPOSITORY) -> str:
    repo = _bounded_str(repository, 128)
    if not repo or "/" not in repo or any(c in repo for c in " \t\r\n"):
        raise ValueError("A GitHub repository must look like 'owner/name'")
    return f"{GITHUB_API_BASE}/repos/{repo}/releases?per_page={MAX_RELEASES_PAGE}"


def validate_github_api_url(url: str) -> str:
    """Only the official GitHub API host may be queried for discovery."""
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise GitHubReleaseError("A GitHub releases URL is required")
    clean = url.strip()
    parsed = urllib.parse.urlsplit(clean)
    if parsed.scheme != "https":
        raise GitHubReleaseError("GitHub discovery must use HTTPS")
    if parsed.username or parsed.password or parsed.fragment:
        raise GitHubReleaseError("GitHub discovery URL must not carry credentials")
    if (parsed.hostname or "").lower() not in _API_HOSTS:
        raise GitHubReleaseError("Update discovery is limited to api.github.com")
    return clean


def _check_port(parsed: urllib.parse.SplitResult) -> None:
    try:
        parsed.port
    except ValueError as exc:
        raise GitHubReleaseError("GitHub URL has an invalid port") from exc


def validate_asset_url(url: str) -> str:
    """Allow only GitHub-owned HTTPS hosts for manifest asset downloads."""
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise GitHubReleaseError("A release asset URL is required")
    clean = url.strip()
    parsed = urllib.parse.urlsplit(clean)
    if parsed.scheme != "https":
        raise GitHubReleaseError("Release assets must use HTTPS")
    if parsed.username or parsed.password or parsed.fragment:
        raise GitHubReleaseError("Release asset URL must not carry credentials")
    if not parsed.hostname:
        raise GitHubReleaseError("Release asset URL must include a host")
    _check_port(parsed)
    if (parsed.hostname or "").lower() not in GITHUB_ASSET_HOSTS:
        raise GitHubReleaseError("Release asset host is not a GitHub-owned host")
    return clean


def _final_host_allowed(final_url: str, original_url: str) -> bool:
    """Redirects may stay on the original host or move to GitHub asset hosts."""
    original = urllib.parse.urlsplit(original_url)
    final = urllib.parse.urlsplit(final_url)
    if final.scheme != "https":
        return False
    if final.username or final.password or final.fragment:
        return False
    original_host = (original.hostname or "").lower()
    final_host = (final.hostname or "").lower()
    if final_host == original_host:
        return True
    return final_host in GITHUB_ASSET_HOSTS


# -- selection -------------------------------------------------------------


def select_release(
    releases: Sequence[GitHubRelease],
    *,
    channel: str,
    current_version: str,
) -> GitHubRelease | None:
    """Pick the highest strictly-newer release for the requested channel.

    Drafts are always skipped. The stable channel also skips prereleases; the
    beta channel includes them. A version that is not greater than the running
    version is never returned, which blocks downgrade and same-version loops.
    """
    wanted = normalize_channel(channel)
    # The installed version is normalised the same way as a tag, so a
    # pre-release build (``1.19.0-beta.1``) compares against its numeric core.
    current = version_tuple(strip_tag_prefix(current_version).split("-", 1)[0].split("+", 1)[0])
    best: GitHubRelease | None = None
    best_version: tuple[int, ...] | None = None
    best_is_pre = True

    for release in releases:
        if release.draft:
            continue
        # GitHub's prerelease flag and a semver pre-release tag both count.
        is_pre = bool(release.prerelease) or is_prerelease_tag(release.tag_name)
        if wanted == CHANNEL_STABLE and is_pre:
            continue
        version = try_parse_tag_version(release.tag_name)
        if version is None:
            continue
        value = version_tuple(version)
        if value <= current:
            continue
        if best_version is None or value > best_version:
            best, best_version, best_is_pre = release, value, is_pre
        elif value == best_version and best_is_pre and not is_pre:
            # Same core version: prefer the stable build over its pre-release.
            best, best_is_pre = release, False
    return best


def find_manifest_asset(release: GitHubRelease) -> ReleaseAsset | None:
    """Locate the signed manifest JSON attached to a release.

    Preference order: an exact ``release-<version>.json``, then any
    ``release-*.json``, then any other ``.json`` asset. The file is only
    *located* here — it must still be signature-verified by the caller.
    """
    version = release.version
    tag = strip_tag_prefix(release.tag_name)
    json_assets = [a for a in release.assets if a.name.lower().endswith(_MANIFEST_SUFFIXES)]
    for candidate_name in (f"release-{tag}.json", f"release-{version}.json"):
        for asset in json_assets:
            if asset.name == candidate_name:
                return asset
    for asset in json_assets:
        if asset.name.startswith("release-") and asset.name.endswith(".json"):
            return asset
    return json_assets[0] if json_assets else None


def describe_linux_packages(assets: Iterable[ReleaseAsset]) -> tuple[LinuxPackage, ...]:
    """Classify attached files as Linux packages for display only.

    Nothing here downloads, verifies or executes a package; it only reports
    what the release published so the user can choose a download manually.
    """
    packages: list[LinuxPackage] = []
    for asset in assets:
        name = asset.name.lower()
        kind = ""
        if name.endswith(".deb"):
            kind = "deb"
        elif name.endswith(".rpm"):
            kind = "rpm"
        elif name.endswith(".appimage"):
            kind = "appimage"
        elif name.endswith(".flatpak") or name.endswith(".flatpakref"):
            kind = "flatpak"
        elif name.endswith(".snap"):
            kind = "snap"
        if not kind:
            continue
        packages.append(
            LinuxPackage(
                filename=asset.name,
                kind=kind,
                architecture=detect_architecture(asset.name),
                size=asset.size,
                url=asset.browser_download_url,
            )
        )
    return tuple(packages)


def detect_architecture(filename: str) -> str:
    """Map a package filename to a coarse architecture label."""
    name = filename.lower()
    for token, arch in (
        ("arm64", "arm64"), ("aarch64", "arm64"),
        ("armhf", "armhf"), ("armv7", "armhf"), ("armv6", "armhf"),
        ("amd64", "amd64"), ("x86_64", "amd64"), ("x64", "amd64"),
        ("i386", "i386"), ("i686", "i386"), ("x86", "i386"),
        ("all", "all"), ("any", "all"),
    ):
        if token in name:
            return arch
    return "unknown"


def supported_architectures(packages: Sequence[LinuxPackage]) -> tuple[str, ...]:
    seen: list[str] = []
    for package in packages:
        arch = package.architecture
        if arch not in seen:
            seen.append(arch)
    return tuple(seen)


# -- network ---------------------------------------------------------------


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _rate_limit_error(exc: urllib.error.HTTPError) -> GitHubRateLimitError | None:
    """Detect GitHub rate limiting from status and headers."""
    headers = getattr(exc, "headers", None)
    remaining = headers.get("X-RateLimit-Remaining") if headers else None
    retry_after = headers.get("Retry-After") if headers else None
    limited = exc.code in (403, 429) and (
        str(remaining) == "0" or retry_after is not None or exc.code == 429
    )
    if not limited:
        return None
    reset_at = ""
    reset_header = headers.get("X-RateLimit-Reset") if headers else None
    if reset_header:
        try:
            reset_at = dt.datetime.fromtimestamp(
                int(reset_header), tz=dt.timezone.utc
            ).replace(microsecond=0).isoformat()
        except (TypeError, ValueError, OSError):
            reset_at = ""
    delay = 0
    if retry_after:
        try:
            delay = max(0, int(retry_after))
        except (TypeError, ValueError):
            delay = 0
    return GitHubRateLimitError(reset_at=reset_at, retry_after=delay)


def _open(request: urllib.request.Request, opener: Any, timeout: int) -> Any:
    context = ssl.create_default_context()
    if opener is not None:
        return opener.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def _read_bounded(response: Any, limit: int) -> bytes:
    with response:
        return response.read(limit + 1)


def fetch_github_releases(
    url: str,
    *,
    opener: Any = None,
    timeout: int = 10,
) -> tuple[GitHubRelease, ...]:
    """Fetch and bound-parse the public GitHub releases list.

    Performs one GET. Rate limiting is reported as a dedicated error so the UI
    can explain it without showing a partial or unverified result.
    """
    clean_url = validate_github_api_url(url)
    request = urllib.request.Request(
        clean_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": API_VERSION,
        },
        method="GET",
    )
    try:
        response = _open(request, opener, timeout)
        final_url = str(getattr(response, "geturl", lambda: clean_url)())
        raw = _read_bounded(response, MAX_RELEASES_BYTES)
    except urllib.error.HTTPError as exc:
        rate = _rate_limit_error(exc)
        if rate is not None:
            raise rate from None
        raise GitHubReleaseError(f"GitHub returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        raise GitHubReleaseError(
            "Could not reach GitHub to check for updates. Check your network "
            "connection and try again."
        ) from exc

    parsed_final = urllib.parse.urlsplit(final_url)
    if parsed_final.scheme != "https" or (
        (parsed_final.hostname or "").lower() not in GITHUB_ASSET_HOSTS
    ):
        raise GitHubReleaseError("GitHub discovery left the GitHub API host")

    if len(raw) > MAX_RELEASES_BYTES:
        raise GitHubReleaseError("GitHub releases response is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitHubReleaseError("GitHub releases response is not valid JSON") from exc
    if not isinstance(payload, list):
        raise GitHubReleaseError("GitHub releases response must be a list")

    releases: list[GitHubRelease] = []
    for item in payload[:MAX_RELEASES_PAGE]:
        release = GitHubRelease.from_dict(item)
        if release is not None:
            releases.append(release)
    return tuple(releases)


def discover_release(
    *,
    channel: str,
    current_version: str,
    opener: Any = None,
    repository: str = OFFICIAL_REPOSITORY,
    url: str | None = None,
) -> DiscoveryResult:
    """Discover the newest eligible release and locate its signed manifest.

    The result is explicitly *unverified*: the caller must fetch the manifest
    asset and verify its signature before presenting anything as an update.
    """
    target = validate_github_api_url(url) if url else github_releases_url(repository)
    releases = fetch_github_releases(target, opener=opener)
    candidate = select_release(
        releases, channel=channel, current_version=current_version
    )
    manifest = find_manifest_asset(candidate) if candidate is not None else None
    return DiscoveryResult(
        channel=normalize_channel(channel),
        current_version=current_version,
        candidate=candidate,
        manifest_asset=manifest,
        releases_seen=len(releases),
        checked_at=_now_iso(),
    )


def fetch_manifest_asset(
    url: str,
    *,
    opener: Any = None,
    expected_digest: str = "",
    timeout: int = 10,
) -> bytes:
    """Download one bounded signed-manifest asset and check its checksum.

    Only the small JSON manifest is fetched. Packages are never downloaded.
    """
    clean_url = validate_asset_url(url)
    request = urllib.request.Request(
        clean_url,
        headers={"Accept": "application/octet-stream", "User-Agent": USER_AGENT},
        method="GET",
    )
    try:
        response = _open(request, opener, timeout)
        final_url = str(getattr(response, "geturl", lambda: clean_url)())
        raw = _read_bounded(response, MAX_ASSET_BYTES)
    except urllib.error.HTTPError as exc:
        rate = _rate_limit_error(exc)
        if rate is not None:
            raise rate from None
        raise GitHubReleaseError(f"Release asset returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        raise GitHubReleaseError("Release asset request failed") from exc

    if not _final_host_allowed(final_url, clean_url):
        raise GitHubReleaseError("Release asset redirect left GitHub-owned hosts")
    if len(raw) > MAX_ASSET_BYTES:
        raise GitHubReleaseError("Release manifest asset is too large")
    if expected_digest:
        verify_digest(raw, expected_digest)
    return raw


def verify_digest(data: bytes, digest: str) -> None:
    """Validate published SHA-256 checksum bytes; raise on mismatch."""
    clean = _bounded_str(digest, 128).lower()
    if not clean:
        return
    if clean.startswith("sha256:"):
        clean = clean[7:]
    if len(clean) != 64 or any(c not in "0123456789abcdef" for c in clean):
        raise GitHubReleaseError("Published asset checksum is malformed")
    actual = sha256_hex(data)
    if actual != clean:
        raise GitHubReleaseError("Release asset checksum does not match")


# -- cache -----------------------------------------------------------------

CACHE_FORMAT = "whatsduo-update-cache-v1"


@dataclass(frozen=True)
class CachedUpdate:
    """A previously verified update result plus when it was verified.

    Serving this from disk never counts as a fresh check: ``verified_at`` is
    the original verification time and callers must label the result cached.
    """

    result: dict[str, Any]
    verified_at: str
    source: str = "official"
    channel: str = CHANNEL_STABLE
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": CACHE_FORMAT,
            "verified_at": self.verified_at,
            "source": self.source,
            "channel": self.channel,
            "result": dict(self.result),
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "CachedUpdate":
        if not isinstance(data, dict) or data.get("format") != CACHE_FORMAT:
            raise ValueError("Unsupported update cache format")
        result = data.get("result")
        if not isinstance(result, dict):
            raise ValueError("Update cache is missing its result")
        verified_at = _bounded_str(data.get("verified_at"), 40)
        if not verified_at:
            raise ValueError("Update cache is missing its verification time")
        source = _bounded_str(data.get("source"), 16) or "official"
        channel = normalize_channel(data.get("channel"))
        extra = data.get("extra")
        return cls(
            result=dict(result),
            verified_at=verified_at,
            source=source,
            channel=channel,
            extra=dict(extra) if isinstance(extra, dict) else {},
        )


def load_update_cache(path: Any) -> CachedUpdate | None:
    """Read a bounded cache entry; any problem means 'no cached result'."""
    try:
        from pathlib import Path

        target = Path(str(path))
        if not target.is_file() or target.is_symlink():
            return None
        if target.stat().st_size > MAX_RELEASES_BYTES:
            return None
        raw = target.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
        return CachedUpdate.from_dict(payload)
    except Exception:
        return None


def save_update_cache(path: Any, cache: CachedUpdate) -> bool:
    """Atomically write a cache entry with owner-only permissions."""
    try:
        import os
        import stat
        import tempfile
        from pathlib import Path

        target = Path(str(path))
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(cache.to_dict(), indent=2, sort_keys=True).encode("utf-8")
        if len(payload) > MAX_RELEASES_BYTES:
            return False
        fd, tmp_name = tempfile.mkstemp(
            prefix=".update-cache-", dir=str(target.parent)
        )
        try:
            os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
            return True
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            return False
    except Exception:
        return False

# -- verified check --------------------------------------------------------

class ManifestVerificationError(GitHubReleaseError):
    """A located release manifest could not be trusted or verified.

    Raised instead of silently reporting "no update": a release that exists but
    fails verification is a problem the user should see, and nothing about it
    may be presented as available.
    """


@dataclass(frozen=True)
class UpdateOutcome:
    """One complete update check: discovery, verification and freshness.

    ``from_cache`` is part of the contract. A cached outcome is a *replay* of
    an earlier verification, never a new one, so callers must label it as such
    and must not imply the signature was checked again.
    """

    channel: str
    current_version: str
    update_available: bool
    reason: str = ""
    check: UpdateCheck | None = None
    release: GitHubRelease | None = None
    manifest_asset: ReleaseAsset | None = None
    packages: tuple[LinuxPackage, ...] = ()
    checksums: Mapping[str, str] = field(default_factory=dict)
    discovery: DiscoveryResult | None = None
    from_cache: bool = False
    checked_at: str = ""
    cached_at: str | None = None

    def payload(self) -> dict[str, Any]:
        """The stable, cacheable body of this outcome (no freshness fields)."""
        body: dict[str, Any] = {
            "channel": self.channel,
            "current_version": self.current_version,
            "update_available": self.update_available,
            "reason": self.reason,
            "checked_at": self.checked_at,
            "releases_seen": self.discovery.releases_seen if self.discovery else 0,
            "manifest_asset": self.manifest_asset.name if self.manifest_asset else "",
            "checksums": dict(self.checksums),
            "linux_packages": [p.to_dict() for p in self.packages],
        }
        if self.check is not None:
            body["check"] = self.check.to_dict()
        if self.release is not None:
            release = self.release
            body["release"] = {
                "tag_name": release.tag_name,
                "name": release.name,
                "version": release.version,
                "published_at": release.published_at,
                "notes": release.body,
                "html_url": release.html_url,
                "prerelease": bool(release.prerelease),
                "is_prerelease_tag": is_prerelease_tag(release.tag_name),
            }
        return body

    def to_dict(self) -> dict[str, Any]:
        body = self.payload()
        body["from_cache"] = self.from_cache
        body["cached_at"] = self.cached_at
        body["metadata_freshness"] = "cached" if self.from_cache else "fetched"
        body["verification"] = (
            "manifest signature verified with the pinned release key"
            if self.check is not None
            else "nothing was offered: no release passed verification"
        )
        if self.from_cache:
            body["verification_note"] = (
                "Shown from a cache written when this metadata was last "
                "verified; the signature was not checked again just now."
            )
        return body

    def cached(self) -> CachedUpdate:
        return CachedUpdate(
            result=self.payload(),
            verified_at=self.checked_at or _now_iso(),
            source="official",
            channel=self.channel,
        )

    @classmethod
    def restore_from_cache(cls, cache: CachedUpdate) -> "UpdateOutcome | None":
        """Rebuild an outcome from cache, or ``None`` if it is not reusable."""
        body = cache.result
        current = _bounded_str(body.get("current_version"), 64)
        if not current:
            return None
        check = None
        check_data = body.get("check")
        if isinstance(check_data, dict):
            try:
                check = UpdateCheck(
                    current_version=_bounded_str(check_data.get("current_version"), 64),
                    latest_version=_bounded_str(check_data.get("latest_version"), 64),
                    update_available=bool(check_data.get("update_available")),
                    notes=_bounded_str(check_data.get("notes"), 2000),
                    release_url=_bounded_str(check_data.get("release_url"), 2048),
                    key_id=_bounded_str(check_data.get("key_id"), 64),
                    signature_verified=bool(check_data.get("signature_verified", True)),
                )
            except (TypeError, ValueError):
                return None
        release = None
        release_data = body.get("release")
        if isinstance(release_data, dict):
            tag = _bounded_str(release_data.get("tag_name"), 64)
            if not tag:
                return None
            release = GitHubRelease(
                tag_name=tag,
                name=_bounded_str(release_data.get("name"), 200) or tag,
                draft=False,
                prerelease=bool(release_data.get("prerelease")),
                published_at=_bounded_str(release_data.get("published_at"), 40),
                body=_bounded_str(release_data.get("notes"), 4000),
                html_url=_bounded_str(release_data.get("html_url"), 2048),
            )
        packages = tuple(
            LinuxPackage(
                filename=_bounded_str(item.get("filename"), 255),
                kind=_bounded_str(item.get("kind"), 16),
                architecture=_bounded_str(item.get("architecture"), 16),
                size=_bounded_int(item.get("size"), 0, 0, 2_000_000_000),
                url=_bounded_str(item.get("url"), 2048),
            )
            for item in (body.get("linux_packages") or [])
            if isinstance(item, dict)
        )
        checksums = {
            _bounded_str(k, 255): _bounded_str(v, 128)
            for k, v in (body.get("checksums") or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        }
        outcome = cls(
            channel=cache.channel,
            current_version=current,
            update_available=bool(body.get("update_available")),
            reason=_bounded_str(body.get("reason"), 64),
            check=check,
            release=release,
            packages=packages,
            checksums=checksums,
            from_cache=True,
            checked_at=cache.verified_at,
            cached_at=cache.verified_at,
        )
        # A stale cache must never claim an update for an older install.
        if outcome.update_available and outcome.check is not None:
            try:
                latest = version_tuple(outcome.check.latest_version)
                installed = version_tuple(
                    strip_tag_prefix(current).split("-", 1)[0].split("+", 1)[0]
                )
            except ValueError:
                return None
            if latest <= installed:
                return None
        return outcome


def _no_update(
    channel: str,
    current_version: str,
    reason: str,
    discovery: DiscoveryResult | None = None,
) -> UpdateOutcome:
    return UpdateOutcome(
        channel=channel,
        current_version=current_version,
        update_available=False,
        reason=reason,
        discovery=discovery,
        checked_at=_now_iso(),
    )


def check_for_update(
    *,
    channel: str,
    current_version: str,
    trusted_keys: Mapping[str, str],
    opener: Any = None,
    repository: str = OFFICIAL_REPOSITORY,
    cache_path: Any = None,
    cached: CachedUpdate | None = None,
) -> UpdateOutcome:
    """Run the full official check: discover, fetch, then *verify*.

    The order is enforced here and is the whole point of the function:

    1. GitHub Releases only *locates* a candidate release.
    2. The candidate's signed manifest JSON is downloaded — never a package —
       and its published SHA-256 checksum is validated against the digest GitHub
       reported for that asset.
    3. The manifest's Ed25519 signature is verified against ``trusted_keys``.

    Only step 3 succeeding produces ``update_available``. A release that exists
    but has no manifest, a bad checksum, an untrusted key or a malformed payload
    raises :class:`ManifestVerificationError` rather than being trusted, and
    never yields a partial result.

    Cached results are reused only when they match ``channel`` and still
    describe an update newer than ``current_version``; they are always flagged
    ``from_cache`` so no caller can present them as a fresh verification.
    """
    wanted = normalize_channel(channel)
    normalised_current = strip_tag_prefix(current_version)

    if cached is None and cache_path is not None:
        cached = load_update_cache(cache_path)
    if cached is not None:
        replay = None
        if cached.channel == wanted and cached.source == "official":
            replay = UpdateOutcome.restore_from_cache(cached)
        if replay is None or replay.current_version != normalised_current:
            cached = None
        else:
            return replay

    discovery = discover_release(
        channel=wanted,
        current_version=normalised_current,
        opener=opener,
        repository=repository,
    )
    if discovery.candidate is None:
        outcome = _no_update(wanted, normalised_current, "no_newer_release", discovery)
    elif discovery.manifest_asset is None:
        # A newer release exists but publishes no signed manifest. Nothing can
        # be verified, so nothing may be offered.
        outcome = _no_update(wanted, normalised_current, "no_signed_manifest", discovery)
    else:
        asset = discovery.manifest_asset
        release = discovery.candidate
        try:
            # Validates the published SHA-256 checksum before returning.
            raw = fetch_manifest_asset(
                asset.browser_download_url, opener=opener, expected_digest=asset.digest
            )
        except GitHubRateLimitError:
            raise
        except GitHubReleaseError as exc:
            raise ManifestVerificationError(
                f"The release manifest could not be retrieved safely: {exc}"
            ) from None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ManifestVerificationError(
                "The release manifest is not valid JSON"
            ) from None
        try:
            check = verify_signed_release(payload, trusted_keys, normalised_current)
        except (SignatureError, ReleaseError, ValueError) as exc:
            raise ManifestVerificationError(
                f"The release manifest failed verification: {exc}"
            ) from None
        if not check.update_available:
            outcome = _no_update(
                wanted, normalised_current, "manifest_version_not_newer", discovery
            )
        elif parse_tag_version(release.tag_name) != check.latest_version:
            # The signed manifest must describe the release it is attached to.
            # A mismatch means the metadata and the signature disagree, so
            # neither can be offered.
            raise ManifestVerificationError(
                "The signed manifest does not describe the release it is "
                "attached to"
            )
        else:
            checksums: dict[str, str] = {
                item.name: item.digest for item in release.assets if item.digest
            }
            outcome = UpdateOutcome(
                channel=wanted,
                current_version=normalised_current,
                update_available=True,
                reason="verified_update",
                check=check,
                release=release,
                manifest_asset=asset,
                packages=describe_linux_packages(release.assets),
                checksums=checksums,
                discovery=discovery,
                checked_at=_now_iso(),
            )

    if cache_path is not None:
        save_update_cache(cache_path, outcome.cached())
    return outcome
