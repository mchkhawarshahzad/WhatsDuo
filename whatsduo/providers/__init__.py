"""Messenger provider implementations.

Each provider is a :class:`~whatsduo.core.capabilities.ProviderSpec` that
declares its own capabilities. The UI must never assume equivalence.
"""

from ..core.capabilities import (
    MATRIX, WHATSAPP_BUSINESS, all_providers, get_provider, register_provider,
    web_providers,
)
from .ai import AI_PROVIDER_IDS, AI_PROVIDER_LABELS, build_ai_assistant
from .matrix import (
    MatrixAPIError, MatrixConnection, normalise_homeserver, verify_connection,
)
from .whatsapp_business import (
    BusinessAPIError,
    BusinessConnection,
    verify_business_connection,
)
from .whatsapp_web import WHATSAPP_WEB, chrome_user_agent

__all__ = [
    "WHATSAPP_WEB", "MATRIX", "WHATSAPP_BUSINESS", "all_providers",
    "get_provider", "register_provider", "web_providers", "chrome_user_agent",
    "AI_PROVIDER_IDS", "AI_PROVIDER_LABELS", "build_ai_assistant",
    "MatrixAPIError", "MatrixConnection", "normalise_homeserver",
    "verify_connection", "BusinessAPIError", "BusinessConnection",
    "verify_business_connection",
]
