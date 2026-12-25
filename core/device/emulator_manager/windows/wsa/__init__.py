"""Windows Subsystem for Android (WSA) package: ADB address, liveness, detection.

WSA is deprecated. Runtime support here has no lifecycle operations and no
process scanning: installation detection is read-only registry probing plus
AppxManifest.xml identity validation, and liveness probing is gated on it. A
definitively ``not_installed`` result skips the TCP probe; an ``installed`` or
``unknown`` result (or a detection error) falls through to a read-only TCP
connect to the fixed loopback ADB endpoint that reports a running instance.
"""

from .detection import (
    SOURCE_APP_PATHS,
    SOURCE_APPX_REPOSITORY,
    SOURCE_POWERSHELL_GET_APPXPACKAGE,
    SOURCE_SERVICE_IMAGE_PATH,
    STATUS_INSTALLED,
    STATUS_NOT_INSTALLED,
    STATUS_UNKNOWN,
    WSA_PACKAGE_NAME,
    WsaInstallation,
    detect_installation,
    is_installed,
)
from .ports import adb_address, get_adb_address
from .scanning import PROBE_TIMEOUT, RunningWSA, scan_running

__all__ = [
    "PROBE_TIMEOUT",
    "RunningWSA",
    "SOURCE_APP_PATHS",
    "SOURCE_APPX_REPOSITORY",
    "SOURCE_POWERSHELL_GET_APPXPACKAGE",
    "SOURCE_SERVICE_IMAGE_PATH",
    "STATUS_INSTALLED",
    "STATUS_NOT_INSTALLED",
    "STATUS_UNKNOWN",
    "WSA_PACKAGE_NAME",
    "WsaInstallation",
    "adb_address",
    "detect_installation",
    "get_adb_address",
    "is_installed",
    "scan_running",
]
