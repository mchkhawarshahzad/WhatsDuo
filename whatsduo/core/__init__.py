"""Pure-Python domain layer. Nothing in this package imports Qt."""

from .models import Account, AppConfig, AppSettings, ProxyConfig
from .config import ConfigStore, data_dir

__all__ = [
    "Account",
    "AppConfig",
    "AppSettings",
    "ProxyConfig",
    "ConfigStore",
    "data_dir",
]
