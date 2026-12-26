"""Top-level Windows autosearch across the provider packages.

Each provider package owns its running-instance discovery and ADB address
calculation; this module only aggregates and deduplicates the results. Nox is
excluded because its package has no usable running-instance scan. An empty list
is returned when no running instance is found.

The aggregate obtains one refreshed process-name snapshot per invocation and
prefilters the providers from it: a process-based provider scan is invoked only
when the snapshot actually contains one of that provider's process names.
Providers without a matching process skip their scan, and with it any registry
or installation probing it would otherwise perform. The same snapshot is
passed to every invoked process-based scan, so the whole call performs a single
``psutil.process_iter(["pid", "name"])`` enumeration even when the snapshot TTL
would elapse mid-call. The provider process names actually present in the
snapshot drive one name-filtered PowerShell WMI query before provider scans
run; every returned record is stored in the shared per-PID detail cache, so
the scans read executable paths and command lines from that cache instead of
launching per-PID PowerShell lookups. WSA is not process-based and contributes
only its fixed-endpoint liveness probe; it always runs.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping as MappingABC
from typing import Any, Callable, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from . import bluestacks, ldplayer, mumu, wsa, xiaoyao
from .bluestacks import scanning as bluestacks_scanning
from .common import process as process_tools
from .ldplayer import scanning as ldplayer_scanning
from .mumu import scanning as mumu_scanning
from .xiaoyao import scanning as xiaoyao_scanning


def _add(addresses: List[str], address: object) -> None:
    if isinstance(address, str) and address:
        addresses.append(address)


def _entry_address(entry: object) -> object:
    """Return an entry's ADB address, supporting both attributes and methods."""
    address = getattr(entry, "adb_address", None)
    if callable(address):
        try:
            return address()
        except Exception:
            return None
    return address


def _accepts_snapshot(scan: Callable[..., Iterable[object]]) -> bool:
    """Return True when ``scan`` declares an optional ``snapshot`` parameter."""
    try:
        return "snapshot" in inspect.signature(scan).parameters
    except (TypeError, ValueError):
        return False


def _present_process_names(snapshot: object) -> Set[str]:
    """Return the lower-cased process names present in a snapshot.

    Only ``{"name": str}`` entries contribute. Malformed snapshots and entries
    with missing, non-string, or empty names are ignored so the prefilter can
    only suppress provider scans and never raise.
    """
    present: Set[str] = set()
    if not isinstance(snapshot, (list, tuple)):
        return present
    for entry in snapshot:
        if not isinstance(entry, MappingABC):
            continue
        name = entry.get("name")
        if isinstance(name, str) and name:
            present.add(name.lower())
    return present


def _has_process(present: Set[str], *names: object) -> bool:
    """Return True when any provider process name is present (case-insensitive)."""
    return any(isinstance(name, str) and name.lower() in present for name in names)


def _provider_process_names() -> Set[str]:
    """Return the lower-cased process names of all process-based providers."""
    names: Set[str] = set()
    for group in (
        mumu_scanning.PROCESS_NAMES,
        (bluestacks_scanning.PROCESS_NAME,),
        (ldplayer_scanning.PROCESS_NAME,),
        (xiaoyao_scanning.PROCESS_NAME,),
    ):
        try:
            values = tuple(group)
        except TypeError:
            continue
        for name in values:
            if isinstance(name, str) and name:
                names.add(name.lower())
    return names


def _matched_processes(
    snapshot: object, process_names: Set[str]
) -> Tuple[List[int], List[str]]:
    """Return candidate PIDs and matched provider names from a snapshot.

    Only entries with a positive non-bool integer PID whose lower-cased name
    matches a process-based provider name contribute. PIDs and names collapse
    duplicates while keeping first-seen order, and malformed snapshots or
    entries are ignored so this helper never raises. Nox and WSA have no
    process-based provider entry here, so their processes never become
    candidates. The returned names are the lower-cased provider process names
    actually present, suitable for a name-filtered WMI query.
    """
    pids: List[int] = []
    names: List[str] = []
    if not process_names or not isinstance(snapshot, (list, tuple)):
        return pids, names
    seen_pids: Set[int] = set()
    seen_names: Set[str] = set()
    for entry in snapshot:
        if not isinstance(entry, MappingABC):
            continue
        pid = entry.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            continue
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            continue
        lowered = name.lower()
        if lowered not in process_names:
            continue
        if pid not in seen_pids:
            seen_pids.add(pid)
            pids.append(pid)
        if lowered not in seen_names:
            seen_names.add(lowered)
            names.append(lowered)
    return pids, names


def _run_scan(
    scan: Callable[..., Iterable[object]],
    *args: Any,
    snapshot: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Iterable[object]:
    """Call a provider scan with a shared snapshot when it supports one."""
    if snapshot is not None and _accepts_snapshot(scan):
        return scan(*args, snapshot=snapshot)
    return scan(*args)


def _collect(
    scan: Callable[..., Iterable[object]],
    snapshot: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[str]:
    """Run one provider scan and return its entry addresses, isolating failures."""
    try:
        entries = _run_scan(scan, snapshot=snapshot)
    except Exception:
        return []
    addresses: List[str] = []
    for entry in entries:
        _add(addresses, _entry_address(entry))
    return addresses


def autosearch() -> List[str]:
    """Return deduplicated ADB addresses of running supported emulator instances.

    The refreshed process-name snapshot is inspected first, and each
    process-based provider is scanned only when its own process-name constant
    appears in that snapshot: MuMu (``mumu.scanning.PROCESS_NAMES``), BlueStacks
    (``bluestacks.scanning.PROCESS_NAME``), LDPlayer
    (``ldplayer.scanning.PROCESS_NAME``), and Xiaoyao
    (``xiaoyao.scanning.PROCESS_NAME``). Provider scans are isolated so one
    failing package never hides the others. MuMu covers both families and
    BlueStacks covers international and China installs. LDPlayer is scanned
    once per supported version so a version ambiguity
    (``LDPlayerVersionError``) or scan failure only skips that version. WSA is
    not process-based: its install-gated liveness scan always runs. Nox is
    never scanned.

    One refreshed process-name snapshot is obtained at the start of the call and
    shared with every invoked process-based provider scan, guaranteeing one name
    enumeration per ``autosearch()`` invocation even when the snapshot TTL
    elapses mid-call. After the prefilter, the provider process names actually
    present in the snapshot are passed to ``prefetch_process_details`` once
    together with the matching snapshot PIDs. That helper runs exactly one
    PowerShell WMI query filtered only by those process names (no PIDs) and
    fills the shared per-PID detail cache from the returned records; the
    provider scans then resolve executable paths and command lines from that
    cache with no additional PowerShell invocations. A prefetch failure is
    isolated and the providers keep their existing per-PID lazy lookup and
    psutil fallback. When the refresh fails, returns ``None``, or yields no
    matching process name, no PowerShell prefetch runs, no process-based
    provider is called, and WSA still runs. Direct provider ``scan_running()``
    calls reuse the cached snapshot and their helpers lazily query PowerShell
    per uncached PID as before.
    """
    try:
        snapshot = process_tools.get_process_snapshot(refresh=True)
    except Exception:
        snapshot = None
    present = _present_process_names(snapshot)
    candidate_pids, matched_names = _matched_processes(
        snapshot, _provider_process_names()
    )
    if matched_names:
        try:
            process_tools.prefetch_process_details(matched_names, candidate_pids)
        except Exception:
            pass
    addresses: List[str] = []

    if _has_process(present, *mumu_scanning.PROCESS_NAMES):
        addresses.extend(_collect(mumu.scan_running, snapshot=snapshot))
    if _has_process(present, bluestacks_scanning.PROCESS_NAME):
        addresses.extend(_collect(bluestacks.scan_running, snapshot=snapshot))

    if _has_process(present, ldplayer_scanning.PROCESS_NAME):
        for version in ldplayer.SUPPORTED_VERSIONS:
            try:
                entries = _run_scan(ldplayer.scan_running, version, snapshot=snapshot)
            except ldplayer.LDPlayerVersionError:
                continue
            except Exception:
                continue
            for entry in entries:
                _add(addresses, _entry_address(entry))

    if _has_process(present, xiaoyao_scanning.PROCESS_NAME):
        addresses.extend(_collect(xiaoyao.scan_running, snapshot=snapshot))
    addresses.extend(_collect(wsa.scan_running))

    return list(dict.fromkeys(addresses))
