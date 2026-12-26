"""Launch, stop, and launch-status helpers for BlueStacks regions."""

from __future__ import annotations

import subprocess
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..common import process as process_tools
from . import config, ports, regions, registry, scanning
from .regions import BlueStacksRegion


def _display_name_or_default(multi_instance: Any, info: BlueStacksRegion) -> Any:
    if multi_instance is None or multi_instance == "":
        return info.default_display_name
    return multi_instance


def _spawn_detached(arguments: List[str]) -> bool:
    """Start a detached player process with an argv list and no shell."""
    try:
        kwargs: Dict[str, Any] = {
            "shell": False,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if detached or new_group:
            kwargs["creationflags"] = detached | new_group
        subprocess.Popen(arguments, **kwargs)
        return True
    except Exception:
        return False


def start_instance(multi_instance: Any = None, region: Any = "") -> Optional[str]:
    """Launch HD-Player for a display name (or region default).

    Returns the configured ADB address after the process is spawned, or None
    when the registry layout, instance key, or process spawn is unavailable.
    The cached process snapshot and per-PID details are invalidated after the
    launch attempt so a following scan sees the new process state.
    """
    info = regions.get_region(region)
    display_name = _display_name_or_default(multi_instance, info)
    try:
        exe_path = registry.read_player_exe(info)
    except Exception:
        exe_path = None
    if not exe_path:
        return None
    try:
        instance_key = config.find_instance_key(display_name, info)
    except Exception:
        instance_key = None
    if not instance_key:
        return None
    spawned = _spawn_detached([exe_path, "--instance", instance_key])
    process_tools.invalidate_process_snapshot()
    if not spawned:
        return None
    try:
        return ports.get_adb_address_by_instance_id(instance_key, info)
    except Exception:
        return None


def get_launch_status(multi_instance: Any = None, region: Any = "") -> str:
    """Return ``start_finished`` when a scanned instance matches the address."""
    info = regions.get_region(region)
    display_name = _display_name_or_default(multi_instance, info)
    try:
        expected = ports.get_adb_address(display_name, info)
    except Exception:
        expected = None
    if not expected:
        return "not_launched"
    try:
        running = scanning.scan_running()
    except Exception:
        running = []
    for entry in running:
        if entry.config_id == info.config_id and entry.adb_address == expected:
            return "start_finished"
    return "not_launched"


def stop_instance(
    multi_instance: Any = None,
    region: Any = "",
    *,
    snapshot: Optional[Sequence[Mapping[str, Any]]] = None,
) -> bool:
    """Terminate HD-Player processes matching both the region exe and instance key.

    Only processes whose normalized executable equals the region's HD-Player.exe
    and whose argv carries the exact ``--instance <key>`` token are terminated.
    Returns True when at least one matching process was signalled. ``snapshot``
    is a shared process-name snapshot; when omitted the cached snapshot is used.
    Executable paths and command lines are resolved only for name-matched
    candidate PIDs through the PowerShell-backed helpers. The cached snapshot
    and per-PID details are invalidated after the stop attempt.
    """
    info = regions.get_region(region)
    display_name = _display_name_or_default(multi_instance, info)
    try:
        exe_path = registry.read_player_exe(info)
    except Exception:
        exe_path = None
    if not exe_path:
        return False
    try:
        instance_key = config.find_instance_key(display_name, info)
    except Exception:
        instance_key = None
    if not instance_key:
        return False
    try:
        entries = (
            snapshot
            if snapshot is not None
            else process_tools.get_process_snapshot()
        )
    except Exception:
        return False
    terminated = False
    for entry in entries:
        try:
            if not isinstance(entry, dict):
                continue
            pid = entry.get("pid")
            name = entry.get("name")
            if isinstance(pid, bool) or not isinstance(pid, int):
                continue
            if not isinstance(name, str) or name.lower() != scanning.PROCESS_NAME:
                continue
            process_exe = process_tools.get_exe_path_by_pid(pid)
            cmdline = process_tools.get_command_line_arguments_by_pid(pid)
            if not cmdline:
                cmdline = process_tools.get_command_line_by_pid(pid)
            if not scanning.paths_match(process_exe, exe_path):
                continue
            if not scanning.cmdline_has_instance(cmdline, instance_key):
                continue
            if process_tools.terminate_pid(pid):
                terminated = True
        except Exception:
            continue
    process_tools.invalidate_process_snapshot()
    return terminated


start = start_instance
stop = stop_instance
