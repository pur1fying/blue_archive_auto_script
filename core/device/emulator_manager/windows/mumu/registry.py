"""Raw Windows registry probing for MuMu installations.

Only family key order, raw value reads, and raw DisplayVersion parsing live here.
Layout derivation belongs to each version package under ``mumu.v4``, ``mumu.v5``,
and ``mumu.v6``. This module must not import any version package.
"""

from __future__ import annotations

import platform
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

try:
    import winreg
except ImportError:  # pragma: no cover - only reachable on non-Windows hosts
    winreg = None  # type: ignore[assignment]

FAMILIES: Tuple[str, ...] = ("mumu", "mumu_global")
UNINSTALL_ROOT = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
REGISTRY_KEYS: Dict[str, Tuple[str, str]] = {
    "mumu": (
        UNINSTALL_ROOT + r"\MuMuPlayer-12.0",
        UNINSTALL_ROOT + r"\MuMuPlayer",
    ),
    "mumu_global": (
        UNINSTALL_ROOT + r"\MuMuPlayerGlobal-12.0",
        UNINSTALL_ROOT + r"\MuMuPlayerGlobal",
    ),
}
_REGISTRY_VALUE_NAMES = ("DisplayVersion", "InstallLocation", "DisplayIcon")


@dataclass(frozen=True)
class RegistryCandidate:
    """Raw values read from one readable MuMu uninstall registry key."""

    system: str
    simulator_type: str
    registry_key: str
    registry_fallback: bool
    version: Optional[str]
    major_version: Optional[int]
    install_location: Optional[str]
    display_icon: Optional[str]


@dataclass(frozen=True)
class ProbeResult:
    """Result of reading every registry key of one MuMu family once."""

    system: str
    simulator_type: str
    candidates: Tuple[RegistryCandidate, ...]


def current_system() -> str:
    """Return the current platform name through a patchable module seam."""
    return platform.system()


def validate_family(simulator_type: Any) -> str:
    """Validate a MuMu family name and return it unchanged."""
    if not isinstance(simulator_type, str) or simulator_type not in FAMILIES:
        raise ValueError("Unsupported MuMu simulator_type: expected 'mumu' or 'mumu_global'")
    return simulator_type


def clean_registry_path(value: Any) -> Optional[str]:
    """Strip whitespace and wrapping quotes from a registry path value."""
    if not isinstance(value, str):
        return None
    text = value.strip().strip('"').strip()
    return text or None


def display_icon_path(value: Any) -> Optional[str]:
    """Extract a usable executable path from a raw DisplayIcon registry value."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.startswith('"'):
        end = text.find('"', 1)
        if end != -1:
            text = text[1:end]
        else:
            text = text.strip('"')
    else:
        head, separator, tail = text.rpartition(",")
        if separator and tail.strip().lstrip("-").isdigit():
            text = head
    text = text.strip().strip('"').strip()
    return text or None


def parse_display_version(raw_value: Any) -> Optional[Tuple[str, int]]:
    """Parse DisplayVersion with the legacy rules and return (text, major).

    Booleans are rejected, strings are stripped, ints and floats are converted to
    text, and everything else is rejected. The major version is the leading digit
    group before the first dot; values without a dot are unparseable.
    """
    if isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, str):
        version = raw_value.strip()
    elif isinstance(raw_value, (int, float)):
        version = str(raw_value)
    else:
        return None
    if not version:
        return None
    match = re.match(r"^(\d+)\.", version)
    if match is None:
        return None
    return version, int(match.group(1))


def read_registry_values(
    key_path: str, winreg_module: Any = None
) -> Optional[Dict[str, Any]]:
    """Read the uninstall values of one registry key and always close the handle."""
    module = winreg if winreg_module is None else winreg_module
    if module is None:
        return None
    hkey = getattr(module, "HKEY_LOCAL_MACHINE", None)
    open_key = getattr(module, "OpenKey", None)
    query_value = getattr(module, "QueryValueEx", None)
    close_key = getattr(module, "CloseKey", None)
    if open_key is None or query_value is None or close_key is None:
        return None
    key = None
    try:
        key_read = getattr(module, "KEY_READ", None)
        if key_read is not None:
            key = open_key(hkey, key_path, 0, key_read)
        else:
            key = open_key(hkey, key_path)
        values: Dict[str, Any] = {}
        for value_name in _REGISTRY_VALUE_NAMES:
            try:
                value, _ = query_value(key, value_name)
            except Exception:
                continue
            values[value_name] = value
        return values
    except Exception:
        return None
    finally:
        if key is not None:
            try:
                close_key(key)
            except Exception:
                pass


def probe_family(simulator_type: Any) -> ProbeResult:
    """Read every readable registry key for one family in fallback order.

    No runtime instance is created here and no version layout is evaluated. A
    missing or unreadable key simply produces no candidate so the coordinator can
    continue with the next key.
    """
    family = validate_family(simulator_type)
    system = current_system()
    if system != "Windows" or winreg is None:
        return ProbeResult(system=system, simulator_type=family, candidates=())
    candidates = []
    for position, key_path in enumerate(REGISTRY_KEYS[family]):
        try:
            values = read_registry_values(key_path)
        except Exception:
            values = None
        if not isinstance(values, dict):
            continue
        parsed = parse_display_version(values.get("DisplayVersion"))
        if parsed is None:
            version = None
            major_version = None
        else:
            version, major_version = parsed
        candidates.append(
            RegistryCandidate(
                system=system,
                simulator_type=family,
                registry_key=key_path,
                registry_fallback=position > 0,
                version=version,
                major_version=major_version,
                install_location=clean_registry_path(values.get("InstallLocation")),
                display_icon=display_icon_path(values.get("DisplayIcon")),
            )
        )
    return ProbeResult(
        system=system, simulator_type=family, candidates=tuple(candidates)
    )
