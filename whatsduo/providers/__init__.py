"""Messenger provider implementations.

Each provider is a :class:`~whatsduo.core.capabilities.ProviderSpec` that
declares its own capabilities. The UI must never assume equivalence.
"""

from ..core.capabilities import (
    MATRIX, all_providers, get_provider, register_provider, web_providers,
)
from .ai import AI_PROVIDER_IDS, AI_PROVIDER_LABELS, build_ai_assistant
from .matrix import (
    MatrixAPIError, MatrixConnection, normalise_homeserver, verify_connection,
)
from .whatsapp_web import WHATSAPP_WEB, chrome_user_agent

__all__ = [
    "WHATSAPP_WEB", "MATRIX", "all_providers", "get_provider", "register_provider",
    "web_providers", "chrome_user_agent", "AI_PROVIDER_IDS", "AI_PROVIDER_LABELS",
    "build_ai_assistant", "MatrixAPIError", "MatrixConnection",
    "normalise_homeserver", "verify_connection",
]
