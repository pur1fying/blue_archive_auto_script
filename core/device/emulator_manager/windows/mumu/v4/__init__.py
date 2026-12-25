"""MuMu v4 runtime package.

v4 uses the legacy install layout where ``MuMuManager.exe`` sits next to the
displayed executable and control operations rely on the Manager control protocol.
"""

from . import paths
from .instance import V4Instance

INSTANCE_CLASS = V4Instance

__all__ = ["V4Instance"]
