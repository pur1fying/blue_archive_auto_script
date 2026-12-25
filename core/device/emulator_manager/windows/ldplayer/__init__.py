"""Windows LDPlayer package: version-aware registry lookup, scanning, and control.

LDPlayer 14 and LDPlayer 9 share instance indexes and ADB ports. Installation
lookup reads only the registry ``InstallDir`` value; no icon or executable-path
fallback is used. Every installation-dependent entry point accepts an explicit
``version`` selector (``"14"`` or ``"9"``); omitting it is allowed only when a
single version is registered, otherwise ``LDPlayerVersionError`` is raised. No
import performs I/O or runs any emulator command. ``start`` and ``stop`` accept
an optional per-command ``timeout`` (default ``CONTROL_TIMEOUT`` seconds);
``stop`` returning True only means the quit request was accepted, so callers
that need the instance gone must confirm it exited.
"""

from .manager import (
    CONTROL_TIMEOUT,
    control_api_backend,
    get_launch_status,
    get_manager_path,
    get_path,
    ldplayer_control_api_backend,
    start,
    stop,
)
from .ports import adb_address, get_adb_address
from .registry import (
    SUPPORTED_VERSIONS,
    LDPlayerInstallation,
    LDPlayerVersionError,
    detect_installations,
    find_install_path,
    find_installation,
    normalize_version,
    select_installation,
)
from .scanning import RunningLDPlayer, scan_running

__all__ = [
    "CONTROL_TIMEOUT",
    "LDPlayerInstallation",
    "LDPlayerVersionError",
    "RunningLDPlayer",
    "SUPPORTED_VERSIONS",
    "adb_address",
    "control_api_backend",
    "detect_installations",
    "find_install_path",
    "find_installation",
    "get_adb_address",
    "get_launch_status",
    "get_manager_path",
    "get_path",
    "ldplayer_control_api_backend",
    "normalize_version",
    "scan_running",
    "select_installation",
    "start",
    "stop",
]
