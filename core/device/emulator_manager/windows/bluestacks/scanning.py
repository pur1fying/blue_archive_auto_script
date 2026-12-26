"""Running BlueStacks instance discovery across international and China regions."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from ..common import process as process_tools
from . import config, regions, registry

PROCESS_NAME = "hd-player.exe"
_INSTANCE_PATTERN = re.compile(r"--instance(?:\s+|=)(\w+)")


@dataclass(frozen=True)
class RunningBlueStacks:
    """One running BlueStacks instance resolved from its executable and argv."""

    pid: int
    config_id: str
    instance_id: str
    adb_address: str

    @property
    def region(self) -> str:
        """Return the region code ("" international, "cn" China)."""
        return "cn" if self.config_id == regions.CN_REGION.config_id else ""


def _normalize_path(path: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def paths_match(first: Any, second: Any) -> bool:
    """Compare two executable paths case-insensitively after normalization."""
    if not isinstance(first, str) or not isinstance(second, str):
        return False
    if not first.strip() or not second.strip():
        return False
    try:
        return _normalize_path(first) == _normalize_path(second)
    except Exception:
        return False


def _region_player_exes() -> List[Tuple[regions.BlueStacksRegion, str]]:
    pairs: List[Tuple[regions.BlueStacksRegion, str]] = []
    for info in regions.REGIONS:
        try:
            exe_path = registry.read_player_exe(info)
        except Exception:
            exe_path = None
        if isinstance(exe_path, str) and exe_path.strip():
            pairs.append((info, exe_path))
    return pairs


def detect_region_for_exe(exe_path: Any) -> Optional[str]:
    """Return the config id whose HD-Player.exe matches; China is checked first."""
    if not isinstance(exe_path, str) or not exe_path.strip():
        return None
    for info in (regions.CN_REGION, regions.INTL_REGION):
        try:
            expected = registry.read_player_exe(info)
        except Exception:
            expected = None
        if expected and paths_match(exe_path, expected):
            return info.config_id
    return None


def detect_region_for_pid(pid: Any) -> Optional[str]:
    """Resolve a pid's region from its executable path; None when unknown."""
    if isinstance(pid, bool):
        return None
    try:
        pid_value = int(pid)
    except (TypeError, ValueError):
        return None
    try:
        exe_path = process_tools.get_exe_path_by_pid(pid_value)
    except Exception:
        exe_path = None
    return detect_region_for_exe(exe_path)


def parse_instance_id(cmdline: Any) -> Optional[str]:
    """Extract the BlueStacks ``--instance <key>`` token from a command line."""
    if isinstance(cmdline, (list, tuple)):
        arguments = [str(part) for part in cmdline]
        if not arguments:
            return None
        if len(arguments) == 1 and any(character.isspace() for character in arguments[0]):
            return parse_instance_id(arguments[0])
        for position, argument in enumerate(arguments):
            token = argument.strip()
            if token == "--instance":
                if position + 1 >= len(arguments):
                    return None
                value = arguments[position + 1].strip().strip('"')
                return value if re.fullmatch(r"\w+", value) else None
            if token.startswith("--instance="):
                value = token[len("--instance="):].strip().strip('"')
                return value if re.fullmatch(r"\w+", value) else None
        return None
    if isinstance(cmdline, str):
        text = cmdline.replace('"', "")
        match = _INSTANCE_PATTERN.search(text)
        return match.group(1) if match else None
    return None


def cmdline_has_instance(cmdline: Any, instance_id: str) -> bool:
    """Return True when a command line carries the exact ``--instance`` key."""
    if not isinstance(instance_id, str) or not instance_id:
        return False
    if isinstance(cmdline, (list, tuple)):
        arguments = [str(part).strip().strip('"') for part in cmdline]
        if len(arguments) == 1 and any(character.isspace() for character in arguments[0]):
            return cmdline_has_instance(arguments[0], instance_id)
        for position, token in enumerate(arguments):
            if token == "--instance" and position + 1 < len(arguments):
                if arguments[position + 1] == instance_id:
                    return True
            if token == f"--instance={instance_id}":
                return True
        return False
    if isinstance(cmdline, str):
        text = cmdline.replace('"', "")
        return any(
            match.group(1) == instance_id for match in _INSTANCE_PATTERN.finditer(text)
        )
    return False


def scan_running(
    *, snapshot: Optional[Sequence[Mapping[str, Any]]] = None
) -> List[RunningBlueStacks]:
    """Discover running BlueStacks instances with a resolvable region and port.

    The region is resolved only from the process executable against both regions'
    registry install directories. Unmatched or ambiguous executables, entries
    without a ``--instance`` token, and entries whose port is absent are skipped;
    no default region is assumed. Duplicate addresses keep the first process.
    ``snapshot`` is a shared process-name snapshot from
    ``process_tools.get_process_snapshot``; when omitted the cached snapshot is
    used. Executable paths and command lines are resolved only for name-matched
    candidate PIDs through the PowerShell-backed helpers.
    """
    results: List[RunningBlueStacks] = []
    try:
        entries = (
            snapshot
            if snapshot is not None
            else process_tools.get_process_snapshot()
        )
    except Exception:
        return results
    region_exes = _region_player_exes()
    seen_addresses = set()
    for entry in entries:
        try:
            if not isinstance(entry, dict):
                continue
            pid = entry.get("pid")
            name = entry.get("name")
            if isinstance(pid, bool) or not isinstance(pid, int):
                continue
            if not isinstance(name, str) or name.lower() != PROCESS_NAME:
                continue
            exe_path = process_tools.get_exe_path_by_pid(pid)
            cmdline = process_tools.get_command_line_arguments_by_pid(pid)
            if not cmdline:
                cmdline = process_tools.get_command_line_by_pid(pid)
            if not isinstance(exe_path, str) or not exe_path.strip():
                continue
            if not cmdline:
                continue
            matched = [info for info, expected in region_exes if paths_match(exe_path, expected)]
            if len(matched) != 1:
                continue
            info = matched[0]
            instance_id = parse_instance_id(cmdline)
            if not instance_id:
                continue
            port = config.read_adb_port_by_instance_id(instance_id, info)
            if not isinstance(port, str) or not port:
                continue
            address = f"127.0.0.1:{port}"
            if address in seen_addresses:
                continue
            seen_addresses.add(address)
            results.append(
                RunningBlueStacks(
                    pid=pid,
                    config_id=info.config_id,
                    instance_id=instance_id,
                    adb_address=address,
                )
            )
        except Exception:
            continue
    return results
