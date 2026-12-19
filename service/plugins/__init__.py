"""Versioned plugin host. Third-party Python is trusted code, never a sandbox."""

import sys

from .errors import PluginError
from service.android import plugins as android

# Older plugin hosts import service.plugins.android directly.
sys.modules[__name__ + ".android"] = android

__all__ = ["PluginError", "PluginManager"]


def __getattr__(name):
    if name == "PluginManager":
        from .manager import PluginManager
        return PluginManager
    raise AttributeError(name)
