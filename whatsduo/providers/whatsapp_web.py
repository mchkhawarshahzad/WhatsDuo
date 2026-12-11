"""WhatsApp Web provider specification.

This is a *web-wrapper* provider. It deliberately declares no access to
message content, chat lists or the compose box: those require an official API
(which WhatsApp Web does not offer here) or DOM injection (explicitly out of
scope). See docs/ASSESSMENT.md §2.3.
"""

from __future__ import annotations

import sys

from ..core.capabilities import WHATSAPP_WEB

__all__ = ["WHATSAPP_WEB", "chrome_user_agent"]

_LINUX_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
_WINDOWS_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def chrome_user_agent() -> str:
    return _WINDOWS_UA if sys.platform == "win32" else _LINUX_UA
