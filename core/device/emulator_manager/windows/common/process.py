"""Generic subprocess, WMI, and psutil helpers without emulator-specific semantics.

Process discovery is split into two explicit layers:

* :func:`get_process_snapshot` caches one cheap
  ``psutil.process_iter(["pid", "name"])`` enumeration shared by all provider
  scans.
* :func:`prefetch_process_details` resolves all processes matching a set of
  process names with one name-filtered PowerShell WMI query and fills the
  shared per-PID detail cache, while :func:`get_exe_path_by_pid`,
  :func:`get_command_line_arguments_by_pid`, and :func:`get_command_line_by_pid`
  read that cache and lazily query PowerShell for a single uncached PID,
  falling back to psutil only when PowerShell fails or returns nothing.
"""

from __future__ import annotations

import codecs
import json
import re
import subprocess
import threading
import time
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

import psutil

# Seconds a process-name snapshot is reused before the next enumeration. The
# snapshot only runs a cheap (pid, name) scan; short-lived caching keeps repeated
# provider scans in one interaction on a single enumeration while status polling
# still observes process changes quickly.
PROCESS_SNAPSHOT_TTL = 1.0

# Timeout in seconds for one PowerShell WMI detail query.
WMI_DETAIL_TIMEOUT = 10.0

# PowerShell 5.1 WMI query for one candidate PID. Only the requested PID is
# filtered in WMI (never a full Win32_Process table query), and the output is
# compact JSON so a single record and an array are both easy to parse.
_WMI_DETAIL_SCRIPT = (
    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
    "Get-WmiObject Win32_Process -Filter 'ProcessId = {pid}' | "
    "Select-Object ProcessId,Name,ExecutablePath,CommandLine | "
    "ConvertTo-Json -Compress"
)

# PowerShell 5.1 WMI query for one prefetched batch selected by process name.
# Only the fixed provider process-name constants appear in the WQL filter (with
# single quotes doubled defensively); no PIDs are used and the output is compact
# JSON so zero, one, or many records are equally easy to parse.
_WMI_NAME_SCRIPT = (
    '[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; '
    'Get-WmiObject Win32_Process -Filter "{name_filter}" | '
    "Select-Object ProcessId,Name,ExecutablePath,CommandLine | "
    "ConvertTo-Json -Compress"
)

_snapshot_lock = threading.Lock()
_detail_lock = threading.Lock()
_powershell_lock = threading.Lock()
_snapshot_entries: Optional[Tuple[Dict[str, Any], ...]] = None
_snapshot_collected_at: Optional[float] = None
_detail_cache: Dict[int, Optional[Dict[str, Any]]] = {}
_detail_generation = 0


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


def _copy_process_snapshot(
    entries: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Return fresh ``{"pid", "name"}`` dicts so callers cannot mutate the cache."""
    return [
        {"pid": entry["pid"], "name": entry["name"]}
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("pid"), int)
        and not isinstance(entry.get("pid"), bool)
        and isinstance(entry.get("name"), str)
    ]


def _enumerate_process_names() -> List[Dict[str, Any]]:
    """Enumerate running processes once, requesting only ``pid`` and ``name``."""
    entries: List[Dict[str, Any]] = []
    try:
        iterator = psutil.process_iter(["pid", "name"])
    except Exception:
        return entries
    try:
        for process in iterator:
            try:
                info = getattr(process, "info", None)
                if isinstance(info, dict):
                    pid = info.get("pid")
                    name = info.get("name")
                else:
                    pid = getattr(process, "pid", None)
                    if callable(pid):
                        pid = pid()
                    name = getattr(process, "name", None)
                    if callable(name):
                        name = name()
                if isinstance(pid, bool) or not isinstance(pid, int):
                    continue
                if not isinstance(name, str):
                    continue
                entries.append({"pid": pid, "name": name})
            except Exception:
                continue
    except Exception:
        return entries
    return entries


def get_process_snapshot(refresh: bool = False) -> List[Dict[str, Any]]:
    """Return cached running processes as ``{"pid": int, "name": str}`` entries.

    A refresh performs exactly one ``psutil.process_iter(["pid", "name"])``
    enumeration and never requests executable paths or command lines. The
    snapshot is shared by all provider scans for :data:`PROCESS_SNAPSHOT_TTL`
    seconds and is returned as fresh dict copies so callers cannot mutate the
    cache. Pass ``refresh=True`` to force a new enumeration; ``autosearch()``
    does this once per invocation and hands the same snapshot to every provider
    scan. All callers share one lock-protected cache, so concurrent scans cannot
    trigger duplicate enumerations. Entries without an integer pid or string
    name are skipped, and enumeration failures yield an empty list.
    """
    global _snapshot_entries, _snapshot_collected_at, _detail_generation
    with _snapshot_lock:
        now = time.monotonic()
        if (
            not refresh
            and _snapshot_entries is not None
            and _snapshot_collected_at is not None
            and now - _snapshot_collected_at < PROCESS_SNAPSHOT_TTL
        ):
            return _copy_process_snapshot(_snapshot_entries)
        _snapshot_entries = tuple(_enumerate_process_names())
        _snapshot_collected_at = time.monotonic()
        # Cached WMI details belong to the snapshot they were collected for;
        # drop them whenever a new snapshot replaces the previous one.
        with _detail_lock:
            _detail_cache.clear()
            _detail_generation += 1
        return _copy_process_snapshot(_snapshot_entries)


def invalidate_process_snapshot() -> None:
    """Drop the cached process-name snapshot and every cached per-PID WMI detail.

    Emulator control paths call this after issuing start/stop/launch/quit
    commands so the next ``scan_running()`` or ``get_launch_status()`` performs
    a fresh name scan instead of reusing pre-command state.
    """
    global _snapshot_entries, _snapshot_collected_at, _detail_generation
    with _snapshot_lock:
        _snapshot_entries = None
        _snapshot_collected_at = None
        with _detail_lock:
            _detail_cache.clear()
            _detail_generation += 1


def _coerce_pid(pid: Any) -> Optional[int]:
    """Return a positive integer PID, or None for non-numeric/invalid input."""
    if isinstance(pid, bool) or not isinstance(pid, int):
        return None
    if pid <= 0:
        return None
    return pid


def _decode_powershell_output(output: Any) -> str:
    """Decode PowerShell stdout, handling UTF-8/UTF-16 BOMs and bad bytes."""
    if isinstance(output, str):
        return output.lstrip("\ufeff")
    if output is None:
        return ""
    if not isinstance(output, (bytes, bytearray)):
        return str(output)
    raw = bytes(output)
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig", errors="replace")
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        return raw.decode("utf-16", errors="replace")
    # PowerShell hosts occasionally emit BOM-less UTF-16LE when redirected.
    if len(raw) >= 2 and raw[0] != 0 and raw[1] == 0:
        try:
            return raw.decode("utf-16-le")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("mbcs")
        except (LookupError, UnicodeDecodeError):
            return raw.decode("utf-8", errors="replace")


def _optional_text(value: Any) -> Optional[str]:
    """Return a non-blank string value, or None."""
    if isinstance(value, str) and value.strip():
        return value
    return None


def _normalize_pids(pids: Any) -> List[int]:
    """Return unique positive int PIDs from an iterable, skipping invalid values."""
    if isinstance(pids, (str, bytes)):
        return []
    try:
        iterator = iter(pids)
    except TypeError:
        return []
    normalized: List[int] = []
    seen: Set[int] = set()
    for raw_pid in iterator:
        pid_value = _coerce_pid(raw_pid)
        if pid_value is None or pid_value in seen:
            continue
        seen.add(pid_value)
        normalized.append(pid_value)
    return normalized


def _normalize_process_names(names: Any) -> List[str]:
    """Return unique lower-cased process names from an iterable, skipping blanks."""
    if isinstance(names, str):
        values: Tuple[Any, ...] = (names,)
    else:
        try:
            values = tuple(names)
        except TypeError:
            return []
    normalized: List[str] = []
    seen: Set[str] = set()
    for name in values:
        if not isinstance(name, str):
            continue
        lowered = name.strip().lower()
        if not lowered or lowered in seen:
            continue
        seen.add(lowered)
        normalized.append(lowered)
    return normalized


def _wmi_name_filter(names: Sequence[str]) -> str:
    """Return the WQL process-name filter with single quotes doubled defensively."""
    return " OR ".join(
        "Name = '{}'".format(name.replace("'", "''")) for name in names
    )


def _powershell_command(script: str) -> List[str]:
    """Return the PowerShell argv that runs one WMI script."""
    return [
        "powershell.exe",
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        script,
    ]


def _decode_wmi_payload(output: Any) -> Optional[List[Dict[str, Any]]]:
    """Decode PowerShell WMI stdout into record dicts, or None on failure.

    Blank output, invalid JSON, and unexpected top-level shapes return ``None``
    so callers can treat the query as failed. A valid empty array yields an
    empty list, meaning the query ran but matched no process.
    """
    text = _decode_powershell_output(output).strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except Exception:
        return None
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list):
        records = [record for record in payload if isinstance(record, dict)]
        if payload and not records:
            return None
        return records
    return None


def _coerce_wmi_pid(value: Any) -> Optional[int]:
    """Return a WMI ``ProcessId`` as int, or None for missing/invalid values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _detail_from_wmi_record(pid: int, record: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize one WMI record into the cached per-PID detail mapping."""
    return {
        "pid": pid,
        "name": _optional_text(record.get("Name")),
        "exe": _optional_text(record.get("ExecutablePath")),
        "cmdline": _optional_text(record.get("CommandLine")),
    }


def _detail_from_wmi_records(
    records: Sequence[Dict[str, Any]], pid: int
) -> Optional[Dict[str, Any]]:
    """Return the normalized detail for ``pid`` from parsed WMI records.

    A lone record without ``ProcessId`` is attributed to the requested PID to
    keep the historical single-PID parsing behavior.
    """
    for record in records:
        if _coerce_wmi_pid(record.get("ProcessId")) == pid:
            return _detail_from_wmi_record(pid, record)
    if len(records) == 1 and _coerce_wmi_pid(records[0].get("ProcessId")) is None:
        return _detail_from_wmi_record(pid, records[0])
    return None


def _index_wmi_records(
    records: Sequence[Dict[str, Any]],
) -> Dict[int, Dict[str, Any]]:
    """Index parsed WMI records by positive ``ProcessId``, keeping the first."""
    details: Dict[int, Dict[str, Any]] = {}
    for record in records:
        record_pid = _coerce_wmi_pid(record.get("ProcessId"))
        if record_pid is None or record_pid <= 0 or record_pid in details:
            continue
        details[record_pid] = _detail_from_wmi_record(record_pid, record)
    return details


def _run_wmi_script(script: str) -> Optional[List[Dict[str, Any]]]:
    """Run one PowerShell WMI script and return its decoded records or None.

    Returns ``None`` when the process cannot start, exits non-zero, times out,
    or emits output that is not valid JSON of the expected shape.
    """
    try:
        result = subprocess.run(
            _powershell_command(script),
            capture_output=True,
            timeout=WMI_DETAIL_TIMEOUT,
            shell=False,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    try:
        if getattr(result, "returncode", None) != 0:
            return None
        stdout = getattr(result, "stdout", None)
    except Exception:
        return None
    return _decode_wmi_payload(stdout)


def _query_wmi_detail(pid: int) -> Optional[Dict[str, Any]]:
    """Run one PID-filtered PowerShell WMI query and parse its detail record."""
    records = _run_wmi_script(_WMI_DETAIL_SCRIPT.format(pid=pid))
    if records is None:
        return None
    return _detail_from_wmi_records(records, pid)


def _get_pid_detail(pid: int) -> Optional[Dict[str, Any]]:
    """Return the cached WMI detail for a PID, querying PowerShell at most once."""
    with _detail_lock:
        if pid in _detail_cache:
            return _detail_cache[pid]
    with _powershell_lock:
        with _detail_lock:
            if pid in _detail_cache:
                return _detail_cache[pid]
            generation = _detail_generation
        detail = _query_wmi_detail(pid)
        with _detail_lock:
            # Do not cache a result that raced with an invalidate or refresh.
            if _detail_generation == generation:
                _detail_cache[pid] = detail
        return detail


def prefetch_process_details(
    process_names: Any, candidate_pids: Any = None
) -> None:
    """Prefetch cached WMI details for matching process names with one query.

    ``process_names`` is an iterable of process names (a single string is also
    accepted). Names are normalized to unique lower-cased non-empty strings and
    become the only values in the WQL ``Name = '...'`` filter; no PIDs appear
    in the filter. An empty name set returns without launching PowerShell.
    ``candidate_pids`` optionally lists the snapshot PIDs expected for those
    names: when every candidate is already present in the current per-PID
    detail cache the query is skipped, and candidate PIDs absent from a valid
    response are cached as ``None`` so provider helpers fall back to psutil
    without issuing extra per-PID PowerShell queries. Every returned WMI
    record is stored by ``ProcessId`` in the same cache/generation used by
    :func:`get_exe_path_by_pid`, :func:`get_command_line_arguments_by_pid`,
    and :func:`get_command_line_by_pid`, without overwriting PIDs that were
    already cached. The call never raises: query or parse failures leave the
    cache untouched so the existing per-PID helpers and psutil fallbacks
    behave as if no prefetch happened, and results that raced with a snapshot
    refresh or invalidation are discarded instead of polluting the new
    generation.
    """
    try:
        names = _normalize_process_names(process_names)
        if not names:
            return
        candidates = (
            _normalize_pids(candidate_pids) if candidate_pids is not None else []
        )
        with _powershell_lock:
            with _detail_lock:
                generation = _detail_generation
                if candidates and all(pid in _detail_cache for pid in candidates):
                    return
            records = _run_wmi_script(
                _WMI_NAME_SCRIPT.format(name_filter=_wmi_name_filter(names))
            )
            if records is None:
                return
            details = _index_wmi_records(records)
            with _detail_lock:
                # Never store details that raced with a refresh or invalidation.
                if _detail_generation != generation:
                    return
                for pid, detail in details.items():
                    _detail_cache.setdefault(pid, detail)
                for pid in candidates:
                    _detail_cache.setdefault(pid, None)
    except Exception:
        return


def _split_windows_command_line(command_line: str) -> List[str]:
    """Split a Windows command line into argv tokens (CommandLineToArgvW rules)."""
    arguments: List[str] = []
    current: List[str] = []
    in_quotes = False
    has_token = False
    index = 0
    length = len(command_line)
    while index < length:
        character = command_line[index]
        if character == "\\":
            backslashes = 0
            while index < length and command_line[index] == "\\":
                backslashes += 1
                index += 1
            if index < length and command_line[index] == '"':
                current.extend("\\" * (backslashes // 2))
                if backslashes % 2 == 1:
                    current.append('"')
                else:
                    in_quotes = not in_quotes
                has_token = True
                index += 1
            else:
                current.extend("\\" * backslashes)
                has_token = True
            continue
        if character == '"':
            in_quotes = not in_quotes
            has_token = True
            index += 1
            continue
        if character.isspace() and not in_quotes:
            if has_token:
                arguments.append("".join(current))
                current = []
                has_token = False
            index += 1
            continue
        current.append(character)
        has_token = True
        index += 1
    if has_token:
        arguments.append("".join(current))
    return arguments


def _psutil_exe_path(pid: int) -> Optional[str]:
    """Return the executable path reported by psutil, or None."""
    try:
        path = psutil.Process(pid).exe()
    except Exception:
        return None
    if isinstance(path, str) and path.strip():
        return path
    return None


def _psutil_command_line_arguments(pid: int) -> Optional[List[str]]:
    """Return the raw argv list reported by psutil, or None."""
    try:
        cmdline = psutil.Process(pid).cmdline()
    except Exception:
        return None
    if not isinstance(cmdline, (list, tuple)) or not cmdline:
        return None
    return [str(part) for part in cmdline]


def get_exe_path_by_pid(pid: int) -> Optional[str]:
    """Return the executable path for a pid, or None when it cannot be read.

    Candidate PIDs are resolved through one cached PID-filtered PowerShell WMI
    lookup. psutil is consulted only when PowerShell fails or reports no
    executable path. Invalid PIDs return None without launching PowerShell.
    """
    pid_value = _coerce_pid(pid)
    if pid_value is None:
        return None
    detail = _get_pid_detail(pid_value)
    if detail is not None:
        exe_path = detail.get("exe")
        if isinstance(exe_path, str) and exe_path.strip():
            return exe_path
    return _psutil_exe_path(pid_value)


def get_command_line_arguments_by_pid(pid: int) -> Optional[List[str]]:
    """Return the raw argv list for a pid, or None when it cannot be read.

    The PowerShell WMI command line is split with Windows argv rules; psutil is
    consulted only when PowerShell fails or reports no command line. Invalid
    PIDs return None without launching PowerShell.
    """
    pid_value = _coerce_pid(pid)
    if pid_value is None:
        return None
    detail = _get_pid_detail(pid_value)
    if detail is not None:
        command_line = detail.get("cmdline")
        if isinstance(command_line, str) and command_line.strip():
            arguments = _split_windows_command_line(command_line)
            if arguments:
                return arguments
    return _psutil_command_line_arguments(pid_value)


def get_command_line_by_pid(pid: int) -> Optional[str]:
    """Return the full command line for a pid, or None when unavailable.

    The raw PowerShell WMI command line is returned unchanged when available
    (preserving its original quoting); psutil is consulted only as a fallback.
    Invalid PIDs return None without launching PowerShell.
    """
    pid_value = _coerce_pid(pid)
    if pid_value is None:
        return None
    detail = _get_pid_detail(pid_value)
    if detail is not None:
        command_line = detail.get("cmdline")
        if isinstance(command_line, str) and command_line.strip():
            return command_line
    arguments = get_command_line_arguments_by_pid(pid_value)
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
