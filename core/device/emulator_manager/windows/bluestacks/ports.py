"""Direct ADB port and address queries for BlueStacks regions."""

from __future__ import annotations

from typing import Any, Optional

from . import config, regions
from .regions import BlueStacksRegion


def _display_name_or_default(display_name: Any, info: BlueStacksRegion) -> Any:
    if display_name is None or display_name == "":
        return info.default_display_name
    return display_name


def get_adb_port(display_name: Optional[str] = None, region: Any = "") -> Optional[str]:
    """Return the configured ADB port string for a display name in a region.

    ``None`` and ``""`` fall back to the region's default display name
    (``BlueStacks App Player`` for international, ``BlueStacks`` for China).
    """
    info = regions.get_region(region)
    name = _display_name_or_default(display_name, info)
    instance_key = config.find_instance_key(name, info)
    if not instance_key:
        return None
    return config.read_adb_port_by_instance_id(instance_key, info)


def get_adb_port_by_instance_id(
    instance_id: Optional[str], region: Any = ""
) -> Optional[str]:
    """Return the configured ADB port string for an instance key in a region."""
    info = regions.get_region(region)
    return config.read_adb_port_by_instance_id(instance_id, info)


def get_adb_address(display_name: Optional[str] = None, region: Any = "") -> Optional[str]:
    """Return ``127.0.0.1:<port>`` for a display name, or None when unknown."""
    port = get_adb_port(display_name, region)
    if isinstance(port, str) and port:
        return f"127.0.0.1:{port}"
    return None


def get_adb_address_by_instance_id(
    instance_id: Optional[str], region: Any = ""
) -> Optional[str]:
    """Return ``127.0.0.1:<port>`` for an instance key, or None when unknown."""
    port = get_adb_port_by_instance_id(instance_id, region)
    if isinstance(port, str) and port:
        return f"127.0.0.1:{port}"
    return None
