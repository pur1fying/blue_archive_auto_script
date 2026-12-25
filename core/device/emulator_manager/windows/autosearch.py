"""Top-level Windows autosearch across the provider packages.

Each provider package owns its running-instance discovery and ADB address
calculation; this module only aggregates and deduplicates the results. Nox is
excluded because its package has no usable running-instance scan. An empty list
is returned when no running instance is found.
"""

from __future__ import annotations

from typing import Callable, Iterable, List

from . import bluestacks, ldplayer, mumu, wsa, xiaoyao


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


def _collect(scan: Callable[[], Iterable[object]]) -> List[str]:
    """Run one provider scan and return its entry addresses, isolating failures."""
    try:
        entries = scan()
    except Exception:
        return []
    addresses: List[str] = []
    for entry in entries:
        _add(addresses, _entry_address(entry))
    return addresses


def autosearch() -> List[str]:
    """Return deduplicated ADB addresses of running supported emulator instances.

    Provider scans are isolated so one failing package never hides the others.
    MuMu covers both families and BlueStacks covers international and China
    installs. LDPlayer is scanned once per supported version so a version
    ambiguity (``LDPlayerVersionError``) or scan failure only skips that
    version. WSA contributes only what its running-instance scan reports; Nox
    is never scanned.
    """
    addresses: List[str] = []

    addresses.extend(_collect(mumu.scan_running))
    addresses.extend(_collect(bluestacks.scan_running))

    for version in ldplayer.SUPPORTED_VERSIONS:
        try:
            entries = ldplayer.scan_running(version)
        except ldplayer.LDPlayerVersionError:
            continue
        except Exception:
            continue
        for entry in entries:
            _add(addresses, _entry_address(entry))

    addresses.extend(_collect(xiaoyao.scan_running))
    addresses.extend(_collect(wsa.scan_running))

    return list(dict.fromkeys(addresses))
