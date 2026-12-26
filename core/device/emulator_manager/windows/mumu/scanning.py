"""Process collection and command-line parsing helpers for MuMu scanning.

This module only performs mechanical process inspection. It never reads the
registry, imports a version package, or runs manager commands.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence

from ..common import process as process_tools

PROCESS_NAMES = frozenset(("mumuplayer.exe", "mumunxdevice.exe"))


@dataclass(frozen=True)
class ProcessRecord:
    """One running MuMu process with its executable path and raw command line."""

    pid: int
    exe_path: str
    cmdline: Any


def normalize_path(path: str) -> str:
    """Return a case-normalized absolute path for containment comparisons."""
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def path_is_within(child: str, parent: str) -> bool:
    """Return True when ``child`` is equal to or below ``parent``."""
    child_normalized = normalize_path(child)
    parent_normalized = normalize_path(parent)
    try:
        return os.path.commonpath([child_normalized, parent_normalized]) == parent_normalized
    except ValueError:
        return False


def parse_instance_index(cmdline: Any) -> Optional[int]:
    """Read ``-v N`` / ``--vmindex N`` from a command line.

    ``cmdline`` may be a raw string or an argv list. A missing option means
    instance ``0``. An option without a value or with a non-digit value returns
    ``None`` so the caller can skip the process.
    """
    if cmdline is None:
        return None
    if isinstance(cmdline, str):
        text = cmdline.strip()
        if not text:
            return None
        match = re.search(r"(?:^|\s)(?:-v|--vmindex)(?:\s+|=)(\S+)", text)
        if match is not None:
            token = match.group(1).strip().strip('"')
            return int(token) if token.isdigit() else None
        if re.search(r"(?:^|\s)(?:-v|--vmindex)\s*$", text):
            return None
        return 0
    if isinstance(cmdline, (list, tuple)):
        arguments = [str(part) for part in cmdline]
        if not arguments:
            return None
        if len(arguments) == 1 and any(character.isspace() for character in arguments[0]):
            return parse_instance_index(arguments[0])
        for position, argument in enumerate(arguments):
            token = argument.strip()
            if token in ("-v", "--vmindex"):
                if position + 1 >= len(arguments):
                    return None
                value = arguments[position + 1].strip().strip('"')
                return int(value) if value.isdigit() else None
            for prefix in ("-v=", "--vmindex="):
                if token.startswith(prefix):
                    value = token[len(prefix):].strip().strip('"')
                    return int(value) if value.isdigit() else None
        return 0
    return None


def collect_mumu_processes(
    snapshot: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[ProcessRecord]:
    """Collect running MuMu processes, isolating every per-process failure.

    ``snapshot`` is a shared process-name snapshot from
    ``process_tools.get_process_snapshot``; when omitted the cached snapshot is
    used. Executable paths and command lines are resolved only for name-matched
    candidate PIDs through the PowerShell-backed helpers.
    """
    records: List[ProcessRecord] = []
    try:
        entries = (
            snapshot
            if snapshot is not None
            else process_tools.get_process_snapshot()
        )
    except Exception:
        return records
    for entry in entries:
        try:
            if not isinstance(entry, dict):
                continue
            pid = entry.get("pid")
            name = entry.get("name")
            if isinstance(pid, bool) or not isinstance(pid, int):
                continue
            if not isinstance(name, str) or name.lower() not in PROCESS_NAMES:
                continue
            exe_path = process_tools.get_exe_path_by_pid(pid)
            cmdline = process_tools.get_command_line_arguments_by_pid(pid)
            if not isinstance(exe_path, str) or not exe_path.strip():
                continue
            if not cmdline:
                continue
            records.append(ProcessRecord(pid=pid, exe_path=exe_path, cmdline=cmdline))
        except Exception:
            continue
    return records


def resolve_family(
    exe_path: str, roots_by_family: Mapping[str, Sequence[str]]
) -> Optional[str]:
    """Resolve a MuMu family from an executable path and per-family scan roots.

    The longest matching root wins; ties are broken by family name for a stable
    result. When no root matches and exactly one family is available, that family
    is used as the fallback; otherwise the process is skipped.
    """
    if not isinstance(exe_path, str) or not exe_path.strip():
        return None
    matches = []
    for family in roots_by_family:
        roots = roots_by_family[family] or ()
        for root in roots:
            if not isinstance(root, str) or not root:
                continue
            if path_is_within(exe_path, root):
                matches.append((len(normalize_path(root)), family))
                break
    if matches:
        matches.sort(key=lambda item: (-item[0], item[1]))
        return matches[0][1]
    if len(roots_by_family) == 1:
        return next(iter(roots_by_family))
    return None
