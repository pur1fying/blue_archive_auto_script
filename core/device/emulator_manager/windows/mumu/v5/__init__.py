"""MuMu v5 runtime package.

v5 uses the nx install layout (``nx_main``) and resolves its ``nx_device`` device
and DLL paths dynamically from the Android version reported by Manager info.
"""

from . import paths
from .instance import V5Instance

INSTANCE_CLASS = V5Instance

__all__ = ["V5Instance"]
