"""Windows Nox (yeshen) package.

The legacy yeshen backend only provided an ADB address formula; it never had a
usable running-instance scan handler. This package therefore exposes the address
formula and an explicit empty ``scan_running`` placeholder without adding
lifecycle operations or fabricating process detection.
"""

from .ports import adb_address, get_adb_address
from .scanning import scan_running

__all__ = ["adb_address", "get_adb_address", "scan_running"]
