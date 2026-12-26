"""Generic subprocess and psutil helpers without emulator-specific semantics."""

from __future__ import annotations

import re
import subprocess
from typing import Any, Dict, Iterator, List, Optional, Sequence

import psutil

def run_process(
    arguments: Sequence[str], timeout: float
) -> Optional[subprocess.CompletedProcess]:
    """Run one argv list and return the raw subprocess result.

    The call never uses a shell, captures UTF-8 text output with replacement for
    undecodable bytes, and applies the provided timeout. A non-zero exit code is
    returned unchanged; ``None`` is returned only when the process could not be
    started or completed (OSError, SubprocessError, ValueError, or invalid argv).
    """
    if isinstance(arguments, (str, bytes)) or not isinstance(arguments, (list, tuple)):
        return None
    command = list(arguments)
    if not command or not all(isinstance(part, str) for part in command):
        return None
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def get_exe_path_by_pid(pid: int) -> Optional[str]:
    """Return the executable path for a pid, or None when it cannot be read."""
    try:
        path = psutil.Process(pid).exe()
    except Exception:
        return None
    if isinstance(path, str) and path.strip():
        return path
    return None


def get_command_line_arguments_by_pid(pid: int) -> Optional[List[str]]:
    """Return the raw argv list for a pid, or None when it cannot be read."""
    try:
        cmdline = psutil.Process(pid).cmdline()
    except Exception:
        return None
    if not isinstance(cmdline, (list, tuple)) or not cmdline:
        return None
    return [str(part) for part in cmdline]


def get_command_line_by_pid(pid: int) -> Optional[str]:
    """Return the space-joined command line for a pid, or None when unavailable."""
    arguments = get_command_line_arguments_by_pid(pid)
    if arguments is None:
        return None
    return " ".join(arguments)


def iter_processes(
    attributes: Sequence[str] = ("pid", "name", "exe", "cmdline"),
) -> Iterator[Dict[str, Any]]:
    """Yield process attribute mappings while isolating all process errors.

    Each mapping contains exactly the requested attributes, with missing values
    represented by ``None``. Process enumeration failures end the iteration
    quietly; per-process failures skip that process.
    """
    requested = list(attributes)
    try:
        iterator = psutil.process_iter(requested)
    except Exception:
        return
    try:
        for process in iterator:
            try:
                info = getattr(process, "info", None)
                if isinstance(info, dict):
                    yield {attribute: info.get(attribute) for attribute in requested}
                    continue
                record: Dict[str, Any] = {}
                for attribute in requested:
                    value = getattr(process, attribute, None)
                    if callable(value):
                        value = value()
                    record[attribute] = value
                yield record
            except Exception:
                continue
    except Exception:
        return


def normalize_command_line(value: str) -> str:
    """Normalize a command line like the legacy ``get_pid_by_cmdline`` helper."""
    return re.sub(r" +", " ", value.replace('"', "").replace("\\\\", "\\")).strip()


def _command_line_text(cmdline: Any) -> Optional[str]:
    if isinstance(cmdline, str):
        return cmdline
    if isinstance(cmdline, (list, tuple)):
        return " ".join(str(part) for part in cmdline)
    return None


def find_pids_by_cmdline(target_cmdline: str) -> List[int]:
    """Find pids whose normalized command line contains the normalized target."""
    if not isinstance(target_cmdline, str):
        return []
    normalized_target = normalize_command_line(target_cmdline)
    if not normalized_target:
        return []
    matched: List[int] = []
    try:
        iterator = psutil.process_iter(["pid", "cmdline"])
    except Exception:
        return matched
    try:
        for process in iterator:
            try:
                info = getattr(process, "info", None)
                if not isinstance(info, dict):
                    continue
                pid = info.get("pid")
                if isinstance(pid, bool) or not isinstance(pid, int):
                    continue
                text = _command_line_text(info.get("cmdline"))
                if text is None:
                    continue
                if normalized_target in normalize_command_line(text):
                    matched.append(pid)
            except Exception:
                continue
    except Exception:
        return matched
    return matched


def terminate_pid(pid: int) -> bool:
    """Terminate one pid and wait briefly for it; report whether it was signalled."""
    if isinstance(pid, bool) or not isinstance(pid, int):
        return False
    try:
        process = psutil.Process(pid)
        process.terminate()
    except Exception:
        return False
    wait = getattr(process, "wait", None)
    if callable(wait):
        try:
            wait(timeout=3)
        except psutil.TimeoutExpired:
            return False
        except Exception:
            pass
    return True
