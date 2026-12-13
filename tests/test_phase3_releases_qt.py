"""Headless Qt tests for the Phase 3 update dialog wired to GitHub Releases.

The dialog must default to the official GitHub source (no manual manifest URL),
must verify before showing anything, and must label cached results as cached.
"""

from __future__ import annotations

import io
import json
import pathlib
import urllib.error

import pytest

try:
    pytest.importorskip("PyQt6.QtWidgets")
except ImportError as exc:  # missing system Qt libraries, not just the wheel
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from whatsduo import __version__
from whatsduo.core.models import AppSettings
from whatsduo.core.releases import sign_release_manifest
from whatsduo.core.signing import public_key_pem, sha256_hex
from whatsduo.ecosystem.keys import TRUSTED_RELEASE_KEYS
from whatsduo.ui.update_dialog import DISCLOSURE, SOURCE_CUSTOM, SOURCE_OFFICIAL, UpdateDialog

KEY = Ed25519PrivateKey.generate()
TRUSTED = {"test-release": public_key_pem(KEY)}
ASSET_URL = (
    "https://github.com/mchkhawarshahzad/WhatsDuo/releases/download/"
    "v1.18.0/release-1.18.0.json"
)
RELEASE_PAGE = "https://github.com/mchkhawarshahzad/WhatsDuo/releases/tag/v1.18.0"
OFFICIAL_LABEL = "Official source — GitHub Releases"


def manifest_bytes(version: str = "1.18.0", key_id: str = "test-release") -> bytes:
    return json.dumps(
        sign_release_manifest(
            {
                "version": version,
                "date": "2026-12-11",
                "notes": "A verified test release.",
                "url": RELEASE_PAGE,
                "key_id": key_id,
            },
            KEY,
        )
    ).encode("utf-8")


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
    """Routes by host: the releases API and the manifest asset.

    ``manifest`` is either one payload for every asset URL, or a mapping of
    asset URL -> payload when a release carries a different manifest.
    """

    def __init__(self, releases, manifest, final_url: str = ""):
        self.releases = releases
        self.manifest = manifest
        self.final_url = final_url
        self.requests: list[str] = []

    def open(self, request, timeout=None):
        url = request.full_url
        self.requests.append(url)
        if "api.github.com" in url:
            return FakeResponse(json.dumps(self.releases).encode("utf-8"), url)
        if isinstance(self.manifest, dict):
            data = self.manifest.get(url, b"")
        else:
            data = self.manifest
        return FakeResponse(data, self.final_url or url)


class SingleResponseOpener:
    """Serves one payload for any request (custom-manifest path)."""

    def __init__(self, payload: dict, final_url: str = "http://127.0.0.1/current.json"):
        self.payload = payload
        self.final_url = final_url
        self.requests: list[str] = []

    def open(self, request, timeout=None):
        self.requests.append(request.full_url)
        return FakeResponse(json.dumps(self.payload).encode("utf-8"), self.final_url)


def release_json(tag: str, *, pre: bool = False, assets=()):
    return {
        "tag_name": tag,
        "name": tag,
        "draft": False,
        "prerelease": pre,
        "published_at": "2026-12-11T00:00:00Z",
        "body": "Release notes for " + tag,
        "html_url": f"https://github.com/mchkhawarshahzad/WhatsDuo/releases/tag/{tag}",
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
                "https://github.com/mchkhawarshahzad/WhatsDuo/releases/download/"
                "v1.18.0/whatsduo_1.18.0_amd64.deb"
            ),
            "digest": "sha256:" + "a" * 64,
        },
        {
            "name": "whatsduo_1.18.0_arm64.rpm",
            "size": 2_000,
            "content_type": "application/x-rpm",
            "browser_download_url": (
                "https://github.com/mchkhawarshahzad/WhatsDuo/releases/download/"
                "v1.18.0/whatsduo_1.18.0_arm64.rpm"
            ),
            "digest": "sha256:" + "b" * 64,
        },
    ]


def default_releases() -> list[dict]:
    return [
        release_json("v1.17.0", assets=[manifest_asset()]),
        release_json("v1.18.0", assets=[manifest_asset()] + package_assets()),
    ]


@pytest.fixture
def no_warning(monkeypatch):
    warnings: list[tuple] = []
    monkeypatch.setattr(
        "whatsduo.ui.update_dialog.QMessageBox.warning",
        lambda *args, **kwargs: warnings.append(args),
    )
    return warnings


def make_dialog(settings=None, opener=None, *, on_change=None, cache_path=None):
    return UpdateDialog(
        settings if settings is not None else AppSettings(),
        TRUSTED,
        on_change=on_change,
        opener=opener,
        cache_path=cache_path,
    )


def result(dialog) -> dict:
    return json.loads(dialog.result_view.toPlainText())


# -- official source is the default ----------------------------------------


def test_official_github_source_is_the_default_and_needs_no_url(qapp, no_warning):
    settings = AppSettings()
    assert settings.update_manifest_url == ""  # nothing for the user to fill in
    router = FakeRouter(default_releases(), manifest_bytes())
    changes: list[bool] = []
    dialog = make_dialog(settings, router, on_change=lambda: changes.append(True))

    # The source line states the official repository up front.
    assert OFFICIAL_LABEL in dialog.source_label.text()
    assert dialog.url.text() == ""

    dialog.check()
    assert changes == []  # nothing changed, so no spurious save

    payload = result(dialog)
    assert payload["source"] == SOURCE_OFFICIAL
    assert payload["update_available"] is True
    assert payload["check"]["signature_verified"] is True
    assert payload["current_version"] == __version__
    assert payload["check"]["latest_version"] == "1.18.0"
    # The official source never asks the user for a URL.
    assert settings.update_manifest_url == ""
    assert dialog.verified_url == RELEASE_PAGE
    assert dialog.open_button.isEnabled() is True
    # Only the metadata endpoint and the manifest asset are fetched.
    assert len(router.requests) == 2
    assert all("api.github.com" in u or u == ASSET_URL for u in router.requests)
    dialog.close()


def test_result_reports_version_date_notes_architecture_packages_and_checksums(
    qapp, no_warning
):
    router = FakeRouter(default_releases(), manifest_bytes())
    dialog = make_dialog(opener=router)
    dialog.check()
    payload = result(dialog)

    assert payload["check"]["current_version"] == __version__
    assert payload["check"]["latest_version"] == "1.18.0"
    assert payload["release"]["published_at"] == "2026-12-11T00:00:00Z"
    assert payload["release"]["notes"] == "Release notes for v1.18.0"
    assert payload["running_architecture"] in {"amd64", "arm64", "armhf", "i386", "unknown"}
    assert [p["architecture"] for p in payload["linux_packages"]] == ["amd64", "arm64"]
    assert payload["checksums"]["whatsduo_1.18.0_amd64.deb"] == "sha256:" + "a" * 64
    assert payload["metadata_freshness"] == "fetched"
    assert payload["verification"].startswith("manifest signature verified")
    assert "nothing is downloaded or installed automatically" in DISCLOSURE
    dialog.close()


def test_cached_result_is_labelled_cached_and_never_as_fresh(qapp, no_warning, tmp_path):
    cache = pathlib.Path(tmp_path) / "update-cache.json"
    first = make_dialog(opener=FakeRouter(default_releases(), manifest_bytes()),
                        cache_path=cache)
    first.check()
    assert result(first)["metadata_freshness"] == "fetched"
    first.close()

    # Second dialog replays from cache with no network at all.
    dead_router = FakeRouter([], b"")
    second = make_dialog(opener=dead_router, cache_path=cache)
    second.check()
    payload = result(second)
    assert dead_router.requests == []
    assert payload["metadata_freshness"] == "cached"
    assert payload["from_cache"] is True
    assert "not checked again" in payload["verification_note"]
    assert payload["check"]["signature_verified"] is True
    second.close()


def test_rate_limit_is_explained_and_no_partial_result_is_shown(qapp, no_warning):
    class RateLimited:
        def open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 403, "Forbidden",
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1790000000"},
                io.BytesIO(b"{}"),
            )

    dialog = make_dialog(opener=RateLimited())
    dialog.check()
    text = dialog.result_view.toPlainText()
    assert "rate limit" in text.lower()
    assert "no partial result" in text.lower()
    assert dialog.open_button.isEnabled() is False
    assert dialog.verified_url is None
    assert no_warning
    dialog.close()


def test_network_failure_is_reported_without_crashing(qapp, no_warning):
    class Broken:
        def open(self, request, timeout=None):
            raise urllib.error.URLError("connection refused")

    dialog = make_dialog(opener=Broken())
    dialog.check()
    text = dialog.result_view.toPlainText()
    assert "Could not reach GitHub" in text
    assert "network" in text.lower()
    assert dialog.open_button.isEnabled() is False
    assert no_warning
    dialog.close()


# -- verification is mandatory ---------------------------------------------


def test_bad_signature_warns_and_refuses_to_offer_the_release(qapp, no_warning):
    bad = json.loads(manifest_bytes())
    bad["signature"] = "AAAA"
    router = FakeRouter(
        [release_json("v1.18.0", assets=[manifest_asset(
            digest="sha256:" + sha256_hex(json.dumps(bad).encode("utf-8")))])],
        json.dumps(bad).encode("utf-8"),
    )
    dialog = make_dialog(opener=router)
    dialog.check()
    assert no_warning
    assert dialog.open_button.isEnabled() is False
    assert dialog.verified_url is None
    text = dialog.result_view.toPlainText()
    assert "failed verification" in text
    assert '"signature_verified": true' not in text
    dialog.close()


def test_untrusted_key_is_rejected(qapp, no_warning):
    other = Ed25519PrivateKey.generate()
    dialog = UpdateDialog(
        AppSettings(),
        {"other": public_key_pem(other)},
        opener=FakeRouter(default_releases(), manifest_bytes()),
    )
    dialog.check()
    assert no_warning
    assert dialog.open_button.isEnabled() is False
    assert "Untrusted" in dialog.result_view.toPlainText()
    dialog.close()


def test_release_without_a_signed_manifest_is_not_offered(qapp, no_warning):
    releases = [release_json("v1.18.0", assets=[{
        "name": "app.deb", "size": 1, "content_type": "x",
        "browser_download_url": (
            "https://github.com/mchkhawarshahzad/WhatsDuo/releases/download/"
            "v1.18.0/app.deb"
        ),
    }])]
    dialog = make_dialog(opener=FakeRouter(releases, manifest_bytes()))
    dialog.check()
    payload = result(dialog)
    assert payload["update_available"] is False
    assert payload["reason"] == "no_signed_manifest"
    assert dialog.open_button.isEnabled() is False
    assert not no_warning  # not an error, just nothing verified to offer
    dialog.close()


def test_up_to_date_is_a_result_not_an_error(qapp, no_warning):
    releases = [release_json("v1.17.0", assets=[manifest_asset()])]
    dialog = make_dialog(opener=FakeRouter(releases, manifest_bytes()))
    dialog.check()
    payload = result(dialog)
    assert payload["update_available"] is False
    assert payload["reason"] == "no_newer_release"
    assert dialog.open_button.isEnabled() is False
    assert not no_warning
    dialog.close()


# -- channels ---------------------------------------------------------------


def test_beta_channel_persists_and_discovers_prereleases(qapp, no_warning):
    settings = AppSettings()
    # Each release carries a manifest that describes *that* release: the tag
    # and the signed manifest must agree or the result is rejected.
    beta_manifest = manifest_bytes(version="1.19.0")
    beta_asset = {
        "name": "release-1.19.0-beta.1.json",
        "size": len(beta_manifest),
        "content_type": "application/json",
        "browser_download_url": (
            "https://github.com/mchkhawarshahzad/WhatsDuo/releases/download/"
            "v1.19.0-beta.1/release-1.19.0-beta.1.json"
        ),
        "digest": "sha256:" + sha256_hex(beta_manifest),
    }
    releases = [
        release_json("v1.18.0", assets=[manifest_asset()]),
        release_json("v1.19.0-beta.1", pre=True, assets=[beta_asset]),
    ]
    router = FakeRouter(releases, {beta_asset["browser_download_url"]: beta_manifest})

    dialog = make_dialog(settings, router)
    assert dialog.channel() == "stable"
    assert dialog.channel_combo.currentText() == "Stable"

    dialog.channel_combo.setCurrentIndex(1)  # Stable + Beta
    assert dialog.channel() == "beta"
    assert settings.update_channel == "beta"

    dialog.check()
    payload = result(dialog)
    assert payload["channel"] == "beta"
    assert payload["check"]["latest_version"] == "1.19.0"
    dialog.close()

    # The choice survives a reload of settings.
    reloaded = AppSettings.from_dict(settings.to_dict())
    assert reloaded.update_channel == "beta"
    dialog2 = make_dialog(reloaded, FakeRouter(releases, {beta_asset["browser_download_url"]: beta_manifest}))
    assert dialog2.channel() == "beta"
    assert dialog2.channel_combo.currentText() == "Stable + Beta"
    dialog2.close()


def test_stable_channel_ignores_prereleases(qapp, no_warning):
    releases = [
        release_json("v1.18.0", assets=[manifest_asset()]),
        release_json("v1.19.0-beta.1", pre=True, assets=[manifest_asset()]),
    ]
    dialog = make_dialog(opener=FakeRouter(releases, manifest_bytes()))
    dialog.check()
    assert result(dialog)["check"]["latest_version"] == "1.18.0"
    dialog.close()


# -- custom source (advanced option) ---------------------------------------


def test_custom_manifest_url_keeps_the_same_verification_path(qapp, no_warning):
    settings = AppSettings()
    payload = json.loads(manifest_bytes())
    opener = SingleResponseOpener(payload)
    changes: list[bool] = []
    dialog = make_dialog(settings, opener, on_change=lambda: changes.append(True))

    dialog.url.setText("http://127.0.0.1/current.json")
    assert "Advanced custom trusted manifest source" in dialog.source_label.text()
    dialog.check()

    assert changes == [True]
    assert settings.update_manifest_url == "http://127.0.0.1/current.json"
    body = result(dialog)
    assert body["source"] == SOURCE_CUSTOM
    assert body["check"]["signature_verified"] is True
    assert dialog.verified_url.startswith("https://")
    assert dialog.open_button.isEnabled() is True
    assert len(opener.requests) == 1
    dialog.close()


def test_custom_source_is_still_verified_and_can_be_rejected(qapp, no_warning):
    bad = json.loads(manifest_bytes())
    bad["signature"] = "AAAA"
    dialog = make_dialog(opener=SingleResponseOpener(bad))
    dialog.url.setText("http://127.0.0.1/current.json")
    dialog.check()
    assert no_warning
    assert dialog.open_button.isEnabled() is False
    assert dialog.verified_url is None
    dialog.close()


def test_clearing_the_custom_url_returns_to_the_official_source(qapp, no_warning):
    settings = AppSettings()
    settings.update_manifest_url = "http://127.0.0.1/current.json"
    router = FakeRouter(default_releases(), manifest_bytes())
    dialog = make_dialog(settings, router)
    assert "Advanced custom trusted manifest source" in dialog.source_label.text()

    dialog.url.setText("")
    assert OFFICIAL_LABEL in dialog.source_label.text()
    dialog.check()
    assert settings.update_manifest_url == ""
    assert result(dialog)["source"] == SOURCE_OFFICIAL
    dialog.close()


# -- safety -----------------------------------------------------------------


def test_dialog_never_downloads_a_package_or_executes_anything(qapp, no_warning, monkeypatch):
    executed: list[str] = []
    monkeypatch.setattr(
        "webbrowser.open", lambda *a, **k: executed.append(str(a))
    )
    router = FakeRouter(default_releases(), manifest_bytes())
    dialog = make_dialog(opener=router)
    dialog.check()

    # Exactly two requests: metadata + the signed JSON manifest.
    assert len(router.requests) == 2
    for url in router.requests:
        assert not url.endswith((".deb", ".rpm", ".appimage", ".snap", ".sh", ".run"))
        assert ".exe" not in url
    assert executed == []
    dialog.close()


def test_dialog_does_not_shadow_qdialog_result(qapp, no_warning):
    dialog = make_dialog()
    assert callable(dialog.result)
    assert dialog.result_view.toPlainText() == ""
    dialog.close()
