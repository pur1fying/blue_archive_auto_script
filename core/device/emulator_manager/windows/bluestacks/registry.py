"""Safe Windows registry access for BlueStacks region configuration."""

from __future__ import annotations

from typing import Any, Optional

from . import regions

try:
    import winreg
except ImportError:  # pragma: no cover - only reachable on non-Windows hosts
    winreg = None  # type: ignore[assignment]

REGISTRY_VALUE_USER_DEFINED_DIR = "UserDefinedDir"
REGISTRY_VALUE_INSTALL_DIR = "InstallDir"
PLAYER_EXECUTABLE_NAME = "HD-Player.exe"


def read_registry_value(region: Any, value_name: str) -> Optional[str]:
    """Read one string value from a BlueStacks region registry key, safely."""
    info = regions.get_region(region)
    module = winreg
    if module is None:
        return None
    hkey = getattr(module, "HKEY_LOCAL_MACHINE", None)
    open_key = getattr(module, "OpenKey", None)
    query_value = getattr(module, "QueryValueEx", None)
    close_key = getattr(module, "CloseKey", None)
    if open_key is None or query_value is None or close_key is None:
        return None
    key = None
    try:
        key_read = getattr(module, "KEY_READ", None)
        if key_read is not None:
            key = open_key(hkey, info.registry_key, 0, key_read)
        else:
            key = open_key(hkey, info.registry_key)
        value, _ = query_value(key, value_name)
    except Exception:
        return None
    finally:
        if key is not None:
            try:
                close_key(key)
            except Exception:
                pass
    if not isinstance(value, str):
        return None
    return value


def read_conf_dir(region: Any = "") -> Optional[str]:
    """Return UserDefinedDir with a trailing backslash, or None when missing."""
    value = read_registry_value(region, REGISTRY_VALUE_USER_DEFINED_DIR)
    if not value:
        return None
    if not value.endswith("\\"):
        value += "\\"
    return value


def read_install_dir(region: Any = "") -> Optional[str]:
    """Return the raw InstallDir registry value, or None when missing."""
    value = read_registry_value(region, REGISTRY_VALUE_INSTALL_DIR)
    if not value:
        return None
    return value


def read_player_exe(region: Any = "") -> Optional[str]:
    """Return ``InstallDir + 'HD-Player.exe'`` using the legacy concatenation rule."""
    install_dir = read_install_dir(region)
    if not install_dir:
        return None
    return install_dir + PLAYER_EXECUTABLE_NAME


def read_registry_key(region: Any = "") -> Optional[str]:
    """Compatibility name for reading UserDefinedDir with a trailing backslash."""
    return read_conf_dir(region)
