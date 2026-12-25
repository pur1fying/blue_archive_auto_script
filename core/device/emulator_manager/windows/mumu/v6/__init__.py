"""MuMu v6 runtime package.

v6 uses the nx install layout and reads the Android version from Manager info.
It also serves every major version greater than 6 as the latest-major
implementation available in this package.
"""

from . import paths
from .instance import V6Instance

INSTANCE_CLASS = V6Instance

__all__ = ["V6Instance"]
