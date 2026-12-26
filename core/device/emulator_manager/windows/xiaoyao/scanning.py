"""Running Xiaoyao (MEmu) instance discovery from MEmu.exe command lines."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from ..common import process as process_tools
from . import ports

PROCESS_NAME = "memu.exe"
_NUMBERED_PATTERN = re.compile(r".*MEmu\.exe\s+MEmu_(\w+).*", re.IGNORECASE)
_PLAIN_PATTERN = re.compile(r".*MEmu\.exe\s*", re.IGNORECASE)


@dataclass(frozen=True)
class RunningXiaoyao:
    """One running Xiaoyao instance with its optional index and ADB address."""

    pid: int
    index: Optional[int]
    adb_address: str


def _command_line_text(cmdline: Any) -> Optional[str]:
    if isinstance(cmdline, str):
        return cmdline
    if isinstance(cmdline, (list, tuple)):
        return " ".join(str(part) for part in cmdline)
    return None


def parse_instance_token(cmdline: Any) -> Tuple[bool, Optional[str]]:
    """Parse the legacy ``MEmu.exe MEmu_<token>`` pattern after quote removal.

    Returns ``(matched, token)``. The numbered pattern wins; a plain MEmu.exe
    match means the command line has no instance argument (token None). A command
    line without any MEmu.exe marker returns ``(False, None)``.
    """
    text = _command_line_text(cmdline)
    if text is None:
        return False, None
    text = text.replace('"', "")
    if not text.strip():
        return False, None
    match = _NUMBERED_PATTERN.match(text)
    if match is not None:
        return True, match.group(1)
    if _PLAIN_PATTERN.match(text) is not None:
        return True, None
    return False, None


def scan_running(
    *, snapshot: Optional[Sequence[Mapping[str, Any]]] = None
) -> List[RunningXiaoyao]:
    """Discover running MEmu.exe processes and resolve their ADB addresses.

    ``MEmu_<n>`` selects instance n; command lines without an instance argument
    use the default port 21503. Invalid or out-of-range numbered tokens skip the
    process, per-process failures are isolated, duplicate addresses keep the
    first process, and no matches return an empty list. ``snapshot`` is a shared
    process-name snapshot from ``process_tools.get_process_snapshot``; when
    omitted the cached snapshot is used. Command lines are resolved only for
    name-matched candidate PIDs through the PowerShell-backed helpers.
    """
    results: List[RunningXiaoyao] = []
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
            cmdline = process_tools.get_command_line_arguments_by_pid(pid)
            if not cmdline:
                cmdline = process_tools.get_command_line_by_pid(pid)
            if not cmdline:
                continue
            matched, token = parse_instance_token(cmdline)
            index: Optional[int] = None
            if matched and token is not None:
                if not token.isdigit():
                    continue
                try:
                    index = int(token, 10)
                except ValueError:
                    continue
            try:
                address = ports.adb_address(index)
            except ValueError:
                continue
            if address in seen_addresses:
                continue
            seen_addresses.add(address)
            results.append(
                RunningXiaoyao(pid=pid, index=index, adb_address=address)
            )
        except Exception:
            continue
    return results
