"""BlueStacks.conf parsing for display-name lookup and ADB ports."""

from __future__ import annotations

import os
import re
from typing import Any, Optional

from . import registry

CONF_FILE_NAME = "BlueStacks.conf"
_PORT_PATTERN = re.compile(r'\"(.+?)\"')


def conf_path(region: Any = "") -> Optional[str]:
    """Return the absolute BlueStacks.conf path for a region, or None."""
    conf_dir = registry.read_conf_dir(region)
    if not conf_dir:
        return None
    return os.path.abspath(os.path.join(conf_dir, CONF_FILE_NAME))


def find_instance_key(display_name: Optional[str], region: Any = "") -> Optional[str]:
    """Find the instance key (for example Nougat64) matching a display name.

    A ``None`` display name raises ``ValueError("MULTI_INSTANCE_IS_NONE")`` as in
    the legacy helper. Missing or unreadable configuration returns None.
    """
    if display_name is None:
        raise ValueError("MULTI_INSTANCE_IS_NONE")
    if not isinstance(display_name, str):
        return None
    conf_file = conf_path(region)
    if not conf_file:
        return None
    pattern = re.compile(
        r'^bst\.instance\.(.+?)\.display_name="{}"'.format(re.escape(display_name))
    )
    try:
        if not os.path.exists(conf_file):
            return None
        with open(conf_file, "r", encoding="utf-8", errors="replace") as file:
            for line in file:
                match = pattern.match(line)
                if match:
                    return match.group(1)
    except Exception:
        return None
    return None


def read_adb_port_by_instance_id(
    instance_id: Optional[str], region: Any = ""
) -> Optional[str]:
    """Return the quoted ADB port for an instance key, or None when absent.

    Missing or unreadable configuration is treated as absent instead of raising.
    """
    if not isinstance(instance_id, str) or not instance_id:
        return None
    conf_file = conf_path(region)
    if not conf_file:
        return None
    marker = f"bst.instance.{instance_id}.status.adb_port"
    try:
        with open(conf_file, "r", encoding="utf-8", errors="replace") as file:
            for line in file:
                if marker in line:
                    match = _PORT_PATTERN.search(line)
                    if match:
                        return match.group(1)
    except Exception:
        return None
    return None
