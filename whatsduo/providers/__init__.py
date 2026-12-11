"""Messenger provider implementations.

Each provider is a :class:`~whatsduo.core.capabilities.ProviderSpec` that
declares its own capabilities. The UI must never assume equivalence.
"""

from ..core.capabilities import all_providers, get_provider, register_provider
from .whatsapp_web import WHATSAPP_WEB, chrome_user_agent

__all__ = ["WHATSAPP_WEB", "all_providers", "get_provider", "register_provider", "chrome_user_agent"]
