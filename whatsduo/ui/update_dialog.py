"""Dialog for checking and opening signed WhatsDuo updates.

Phase 3 wires this dialog to GitHub Releases. With no custom manifest URL the
official repository ``mchkhawarshahzad/WhatsDuo`` is discovered directly, so a
normal user never enters a manifest URL at all. The URL field remains as an
*advanced* option for a custom trusted manifest source, and that path keeps the
identical signature-verification code, so the advanced option cannot weaken the
official source's trust model.

Trust model (unchanged, non-negotiable): discovery only *locates* a signed
manifest asset; the manifest is downloaded (never a package), its published
checksum is validated and its Ed25519 signature is verified against the pinned
keys before anything is reported as an update. GitHub metadata alone is never
trusted, nothing is ever downloaded or installed automatically, and the user
still approves any installation explicitly.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.github_releases import (
    CHANNEL_STABLE,
    GITHUB_API_BASE,
    OFFICIAL_REPOSITORY,
    UpdateOutcome,
    check_for_update,
    detect_architecture,
    github_releases_url,
    normalize_channel,
)
from ..core.releases import (
    ReleaseError,
    fetch_signed_release,
    validate_manifest_url,
    verify_signed_release,
)
from ..core.signing import SignatureError

DISCLOSURE = (
    "WhatsDuo checks signed release metadata only. To be clear: nothing is "
    "downloaded or installed automatically, and installing a release always "
    "requires your explicit approval. WhatsDuo never reads or changes your "
    "messages."
)

SOURCE_OFFICIAL = "github_releases"
SOURCE_CUSTOM = "custom_manifest"

ERROR_TITLE = "Update check failed"


def current_architecture() -> str:
    """Coarse label for the machine this dialog is running on."""
    import platform

    machine = platform.machine() or ""
    arch = detect_architecture(machine)
    return arch if arch != "unknown" else (machine or "unknown")


def _error_text(exc: BaseException) -> str:
    """Human-readable, sanitised error text for the result pane."""
    if isinstance(exc, ReleaseError):
        return str(exc)
    if isinstance(exc, SignatureError):
        return f"The release manifest failed verification: {exc}"
    if isinstance(exc, urllib.error.HTTPError):
        return f"Network error: the update server returned HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return "Network error: the update server could not be reached. Check your connection."
    if isinstance(exc, OSError):
        return "Network error: the update check could not be completed."
    if isinstance(exc, ValueError):
        return str(exc)
    return str(exc)


class UpdateDialog(QDialog):
    """Check for updates and show only signature-verified results.

    ``update_manifest_url`` empty (the default) selects the official GitHub
    Releases source. A non-empty URL selects a custom trusted manifest source,
    which is verified with the same pinned keys.
    """

    def __init__(
        self,
        settings,
        trusted_keys,
        on_change=None,
        opener=None,
        parent=None,
        *,
        cache_path=None,
        current_version=None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.trusted_keys = dict(trusted_keys or {})
        self.on_change = on_change
        self._opener = opener if opener is not None else urllib.request.build_opener()
        self._cache_path = Path(cache_path) if cache_path else None
        self._current_version = str(current_version or __version__)
        self.verified_url = None
        self.release_page_url = None
        self.last_result = None

        self.setWindowTitle("Update Status")
        self.setMinimumSize(660, 520)
        self.setModal(True)
        root = QVBoxLayout(self)

        info = QLabel(
            "Check whether a newer signed WhatsDuo release exists. Discovery "
            "uses GitHub Releases; every result below was verified against the "
            "pinned release signing key before it was shown."
        )
        info.setWordWrap(True)
        root.addWidget(info)
        root.addWidget(QLabel(DISCLOSURE))

        form = QFormLayout()
        self.channel_combo = QComboBox()
        self.channel_combo.addItem("Stable", "stable")
        self.channel_combo.addItem("Stable + Beta", "beta")
        self.channel_combo.setToolTip(
            "Stable follows published stable releases. Stable + Beta also "
            "includes pre-release builds from the official repository."
        )
        wanted = normalize_channel(getattr(self.settings, "update_channel", CHANNEL_STABLE))
        self.channel_combo.setCurrentIndex(1 if wanted == "beta" else 0)
        form.addRow(QLabel("Release channel:"), self.channel_combo)

        self.url = QLineEdit()
        self.url.setText(str(self.settings.update_manifest_url or ""))
        self.url.setPlaceholderText(
            "Leave empty to use the official GitHub source "
            "(advanced: a custom trusted manifest URL)"
        )
        self.url.setToolTip(
            "Official source by default: leave this empty. Enter a URL only to "
            "check a custom signed manifest; it is verified with the same "
            "pinned key and must be HTTPS."
        )
        form.addRow(QLabel("Custom manifest URL:"), self.url)

        form_host = QWidget()
        form_host.setLayout(form)
        root.addWidget(form_host)

        self.source_label = QLabel("")
        self.source_label.setWordWrap(True)
        self.source_label.setStyleSheet("color: rgba(255, 255, 255, 170);")
        root.addWidget(self.source_label)
        self.url.textChanged.connect(self._refresh_source_label)
        self.channel_combo.currentIndexChanged.connect(self._on_channel_changed)
        self._refresh_source_label()

        self.check_button = QPushButton("Check now")
        self.check_button.clicked.connect(self.check)
        self.check_button.setDefault(True)
        self.open_button = QPushButton("Open release page")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self._open_release)
        buttons = QWidget()
        layout = QHBoxLayout(buttons)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.check_button)
        layout.addWidget(self.open_button)
        layout.addStretch(1)
        root.addWidget(buttons)

        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        root.addWidget(self.result_view, 1)

        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        root.addWidget(close)

    # ------------------------------------------------------------------ UI --
    def _refresh_source_label(self) -> None:
        url = self.url.text().strip()
        if url:
            self.source_label.setText(
                f"Advanced custom trusted manifest source — {url}\n"
                "Verified with the same pinned key as the official source."
            )
        else:
            self.source_label.setText(
                f"Official source — GitHub Releases · {OFFICIAL_REPOSITORY}\n"
                f"Metadata endpoint: {GITHUB_API_BASE}"
            )

    def _on_channel_changed(self) -> None:
        if str(getattr(self.settings, "update_channel", "")) != self.channel():
            self.settings.update_channel = self.channel()

    def channel(self) -> str:
        return normalize_channel(self.channel_combo.currentData() or CHANNEL_STABLE)

    # ------------------------------------------------------------- actions --
    def check(self) -> None:
        """Run one update check; show only results that passed verification."""
        url = self.url.text().strip()
        channel = self.channel()
        source = SOURCE_CUSTOM if url else SOURCE_OFFICIAL
        try:
            if url:
                outcome = self._check_custom(url, channel)
            else:
                outcome = self._check_official(channel)
        except (
            ReleaseError,
            SignatureError,
            ValueError,
            urllib.error.URLError,
            urllib.error.HTTPError,
            OSError,
        ) as exc:
            self._show_error(exc)
            return
        self._persist(url, channel)
        self._render(outcome, source=source)

    def _check_custom(self, url: str, channel: str) -> UpdateOutcome:
        """Verify a custom manifest URL with the same pinned keys."""
        release_url = validate_manifest_url(url)
        payload = fetch_signed_release(url, opener=self._opener)
        check = verify_signed_release(payload, self.trusted_keys, self._current_version)
        return UpdateOutcome(
            channel=channel,
            current_version=self._current_version,
            update_available=check.update_available,
            reason="verified_update" if check.update_available else "up_to_date",
            check=check,
            from_cache=False,
            checked_at=_now(),
        )

    def _check_official(self, channel: str) -> UpdateOutcome:
        """Discover the official GitHub release and verify its manifest."""
        return check_for_update(
            channel=channel,
            current_version=self._current_version,
            trusted_keys=self.trusted_keys,
            opener=self._opener,
            cache_path=self._cache_path,
        )

    def _persist(self, url: str, channel: str) -> None:
        """Save the source and channel once, then notify the owner once."""
        changed = False
        if str(self.settings.update_manifest_url or "") != url:
            self.settings.update_manifest_url = url
            changed = True
        if str(getattr(self.settings, "update_channel", "")) != channel:
            self.settings.update_channel = channel
            changed = True
        if changed and self.on_change is not None:
            self.on_change()

    # ------------------------------------------------------------- output --
    def _open_release(self) -> None:
        import webbrowser

        target = self.release_page_url or self.verified_url
        if target:
            webbrowser.open(str(target))

    def _show_error(self, exc: BaseException) -> None:
        text = _error_text(exc)
        self.open_button.setEnabled(False)
        self.verified_url = None
        self.release_page_url = None
        self.last_result = None
        self.result_view.setPlainText(text)
        QMessageBox.warning(self, ERROR_TITLE, text)

    def _render(self, outcome: UpdateOutcome, *, source: str) -> None:
        payload = outcome.to_dict()
        payload["source"] = source
        payload["current_version"] = self._current_version
        payload["running_architecture"] = current_architecture()
        if source == SOURCE_OFFICIAL:
            payload["repository"] = OFFICIAL_REPOSITORY
            payload["metadata_endpoint"] = github_releases_url()
        payload["disclaimer"] = (
            "Nothing is downloaded or installed automatically. Review the "
            "release and install any update yourself."
        )

        release = outcome.release
        if release is not None:
            payload["release_page"] = release.html_url or None
            payload["release_date"] = release.published_at
            payload["release_notes"] = release.body
        elif outcome.check is not None:
            payload["release_page"] = outcome.check.release_url or None
        else:
            payload["release_page"] = None

        check = outcome.check
        page = payload.get("release_page")
        if check is not None and page:
            self.verified_url = page
            self.release_page_url = page
            self.open_button.setEnabled(True)
        else:
            self.verified_url = None
            self.release_page_url = None
            self.open_button.setEnabled(False)

        self.last_result = payload
        self.result_view.setPlainText(json.dumps(payload, indent=2, sort_keys=True))


def _now() -> str:
    import datetime as dt

    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


__all__ = ["DISCLOSURE", "SOURCE_CUSTOM", "SOURCE_OFFICIAL", "UpdateDialog"]
