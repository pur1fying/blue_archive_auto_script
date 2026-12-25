"""Windows BlueStacks package covering international and China installs.

Both regions share one implementation parameterized by a region descriptor.
Registry layouts, ``BlueStacks.conf`` parsing, scan resolution, and lifecycle
helpers never run real emulators at import time.
"""

from .config import conf_path, find_instance_key, read_adb_port_by_instance_id
from .lifecycle import (
    get_launch_status,
    start,
    start_instance,
    stop,
    stop_instance,
)
from .ports import (
    get_adb_address,
    get_adb_address_by_instance_id,
    get_adb_port,
    get_adb_port_by_instance_id,
)
from .regions import CN_REGION, INTL_REGION, REGIONS, BlueStacksRegion, get_region
from .registry import read_conf_dir, read_install_dir, read_player_exe
from .scanning import (
    RunningBlueStacks,
    detect_region_for_exe,
    detect_region_for_pid,
    scan_running,
)

__all__ = [
    "BlueStacksRegion",
    "CN_REGION",
    "INTL_REGION",
    "REGIONS",
    "RunningBlueStacks",
    "conf_path",
    "detect_region_for_exe",
    "detect_region_for_pid",
    "find_instance_key",
    "get_adb_address",
    "get_adb_address_by_instance_id",
    "get_adb_port",
    "get_adb_port_by_instance_id",
    "get_launch_status",
    "get_region",
    "read_adb_port_by_instance_id",
    "read_conf_dir",
    "read_install_dir",
    "read_player_exe",
    "scan_running",
    "start",
    "start_instance",
    "stop",
    "stop_instance",
]
