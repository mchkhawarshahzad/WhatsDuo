"""Per-account web feature permission policy.

v1.6.2 granted every camera/microphone/clipboard/geolocation request without
asking. Here the default is ``ask`` and decisions can be remembered per
account and per feature.
"""

from __future__ import annotations

from typing import Any

from .models import Account

DECISIONS = ("ask", "allow", "deny")

# Human-readable labels used by the consent dialog.
FEATURE_LABELS = {
    "Notifications": "Show desktop notifications",
    "MediaAudioCapture": "Use the microphone",
    "MediaVideoCapture": "Use the camera",
    "MediaAudioVideoCapture": "Use the camera and microphone",
    "DesktopVideoCapture": "Share the screen",
    "DesktopAudioVideoCapture": "Share screen and audio",
    "Geolocation": "Access your location",
    "ClipboardReadWrite": "Read and write the clipboard",
    "MouseLock": "Lock the mouse pointer",
    "LocalFontsAccess": "Access installed fonts",
}


def feature_name(feature: Any) -> str:
    """Normalise a Qt enum (or plain string) to a stable key."""
    name = getattr(feature, "name", None)
    if isinstance(name, str):
        return name
    return str(feature).rsplit(".", 1)[-1]


def label_for(feature: Any) -> str:
    key = feature_name(feature)
    return FEATURE_LABELS.get(key, key)


def decide(account: Account, feature: Any) -> str:
    decision = account.permission_for(feature_name(feature))
    return decision if decision in DECISIONS else "ask"


def remember(account: Account, feature: Any, decision: str, *, persistent: bool = True) -> None:
    if decision not in DECISIONS:
        raise ValueError(f"Invalid permission decision: {decision!r}")
    if persistent:
        account.set_permission(feature_name(feature), decision)
