"""Windows Xiaoyao (MEmu) package: port formula and running-instance scanning.

The legacy xiaoyao_nat backend had no lifecycle operations, so this package only
exposes ADB address calculation and MEmu.exe process scanning.
"""

from .ports import adb_address, get_adb_address
from .scanning import RunningXiaoyao, scan_running

__all__ = ["RunningXiaoyao", "adb_address", "get_adb_address", "scan_running"]
