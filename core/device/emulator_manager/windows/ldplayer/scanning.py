"""Running LDPlayer instance discovery from dnplayer.exe command lines.

LDPlayer 14 and LDPlayer 9 both run ``dnplayer.exe`` and reuse the same instance
indexes and ADB ports. A process is attributed to a version only when its
executable path is the selected installation's ``dnplayer.exe``; processes from
another installation or an unregistered directory are skipped. Instances are
never merged or deduplicated across versions by index alone.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence

from ..common import process as process_tools
from . import ports, registry

PROCESS_NAME = "dnplayer.exe"
_INDEX_PATTERN = re.compile(r"dnplayer\.exe\s+index=(\w+)", re.IGNORECASE)


@dataclass(frozen=True)
class RunningLDPlayer:
    """One running LDPlayer instance with its resolved index and ADB address."""

    pid: int
    index: int
    adb_address: str
    version: Optional[str] = None
    exe_path: Optional[str] = None

    @property
    def multi_instance_number(self) -> int:
        """Return the resolved instance index."""
        return self.index


def _command_line_text(cmdline: Any) -> Optional[str]:
    if isinstance(cmdline, str):
        return cmdline
    if isinstance(cmdline, (list, tuple)):
        return " ".join(str(part) for part in cmdline)
    return None


def parse_instance_index(cmdline: Any) -> Optional[int]:
    """Extract the leading digits of ``dnplayer.exe index=<token>``.

    Quotes are removed first so quoted executable paths still match. A missing
    or non-numeric index returns None; the port formula then defaults to 0.
    """
    text = _command_line_text(cmdline)
    if text is None:
        return None
    text = text.replace('"', "")
    match = _INDEX_PATTERN.search(text)
    if match is None:
        return None
    digits = re.match(r"\d+", match.group(1))
    if digits is None:
        return None
    try:
        return int(digits.group(0), 10)
    except ValueError:
        return None


def _path_key(path: Any) -> Optional[str]:
    """Normalize a path for case-insensitive comparison; None when unusable."""
    if not isinstance(path, str) or not path.strip():
        return None
    candidate = path.strip()
    try:
        return os.path.normcase(os.path.normpath(candidate))
    except Exception:
        return candidate


def _process_exe_path(pid: int) -> Optional[str]:
    """Resolve a candidate executable path from WMI detail, then argv[0]."""
    fallback = process_tools.get_exe_path_by_pid(pid)
    if isinstance(fallback, str) and fallback.strip():
        return fallback.strip()
    cmdline = process_tools.get_command_line_arguments_by_pid(pid)
    if isinstance(cmdline, (list, tuple)) and cmdline:
        first = cmdline[0]
        if (
            isinstance(first, str)
            and first.strip().lower().endswith(PROCESS_NAME)
        ):
            return first.strip()
    return None


def _matches_installation(
    exe_path: Optional[str], installation: registry.LDPlayerInstallation
) -> bool:
    """Return True only when the exe path belongs to the given installation."""
    exe_key = _path_key(exe_path)
    player_key = _path_key(installation.player_path)
    if exe_key is None or player_key is None:
        return False
    if exe_key == player_key:
        return True
    install_key = _path_key(installation.install_path)
    return install_key is not None and os.path.dirname(exe_key) == install_key


def scan_running(
    version: Any = None,
    *,
    snapshot: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[RunningLDPlayer]:
    """Discover running dnplayer.exe processes for the selected installation.

    The installation is resolved with :func:`registry.select_installation`.
    Only processes whose executable matches that installation's ``dnplayer.exe``
    are returned, so LDPlayer 14 and LDPlayer 9 instances never mix even when
    both run the same index. Processes from another version, an unregistered
    directory, or with an unreadable executable path are skipped. Missing
    ``index=`` tokens default to instance 0 (port 5555), per-process failures
    are skipped, and duplicate addresses keep the first process.

    ``snapshot`` is a shared process-name snapshot from
    ``process_tools.get_process_snapshot``; when omitted the cached snapshot is
    used. Executable paths and command lines are resolved only for name-matched
    candidate PIDs through the PowerShell-backed helpers.

    When ``version`` is omitted and both LDPlayer 14 and 9 are registered,
    ``LDPlayerVersionError`` is raised instead of scanning either one. When the
    requested version is not registered, or nothing is registered, the result is
    empty.
    """
    installation = registry.select_installation(version)
    if installation is None:
        return []
    results: List[RunningLDPlayer] = []
    try:
        entries = (
            snapshot
            if snapshot is not None
            else process_tools.get_process_snapshot()
        )
    except Exception:
        return results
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
            exe_path = _process_exe_path(pid)
            if not _matches_installation(exe_path, installation):
                continue
            cmdline = process_tools.get_command_line_arguments_by_pid(pid)
            if not cmdline:
                cmdline = process_tools.get_command_line_by_pid(pid)
            if not cmdline:
                continue
            parsed_index = parse_instance_index(cmdline)
            index = 0 if parsed_index is None else parsed_index
            address = ports.adb_address(index)
            if address in seen_addresses:
                continue
            seen_addresses.add(address)
            results.append(
                RunningLDPlayer(
                    pid=pid,
                    index=index,
                    adb_address=address,
                    version=installation.version,
                    exe_path=os.path.normpath(exe_path) if exe_path else None,
                )
            )
        except Exception:
            continue
    return results
