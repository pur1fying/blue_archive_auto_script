"""Safe LDPlayer installation lookup from Windows registry.

Real LDPlayer 14 and LDPlayer 9 installs register under HKCU or HKLM in
``SOFTWARE\\leidian\\LDPlayer14`` / ``SOFTWARE\\leidian\\LDPlayer9`` (registry
key names are case-insensitive) with an ``InstallDir`` string value. Only that
value describes the installation: no icon value or executable-path fallback is
ever consulted, and no other version key is invented.

LDPlayer 14 and LDPlayer 9 allocate the same instance indexes and ADB ports, so
entry points that must pick one installation raise :class:`LDPlayerVersionError`
when both versions are registered and no explicit ``version`` is supplied. For
the same version, a per-user (HKCU) registration wins over a machine-wide
(HKLM) one.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

try:
    import winreg
except ImportError:  # pragma: no cover - only reachable on non-Windows hosts
    winreg = None  # type: ignore[assignment]

REGISTRY_ROOT = r"SOFTWARE\leidian"
REGISTRY_VALUE = "InstallDir"
MANAGER_EXECUTABLE = "ldconsole.exe"
PLAYER_EXECUTABLE = "dnplayer.exe"

# Supported LDPlayer versions, newest first. LDPlayer 14 and 9 are the only
# supported families; do not add guessed registry keys for other versions.
SUPPORTED_VERSIONS: Tuple[str, ...] = ("14", "9")

# Candidate registry locations in selection priority order. HKCU is listed
# before HKLM for each version so a per-user install wins over a machine-wide
# one. Lowercase key spellings are tried as a fallback because the lookup may
# run against registry adapters that are not case-insensitive.
_INSTALL_LOCATIONS: Tuple[Tuple[str, str, str], ...] = (
    ("HKEY_CURRENT_USER", r"SOFTWARE\leidian\LDPlayer14", "14"),
    ("HKEY_LOCAL_MACHINE", r"SOFTWARE\leidian\LDPlayer14", "14"),
    ("HKEY_CURRENT_USER", r"SOFTWARE\leidian\LDPlayer9", "9"),
    ("HKEY_LOCAL_MACHINE", r"SOFTWARE\leidian\LDPlayer9", "9"),
)


class LDPlayerVersionError(ValueError):
    """Raised when an LDPlayer version cannot be selected unambiguously.

    ``detected_versions`` lists the registered versions (newest first) when the
    error comes from a multi-version registration, and is empty when the caller
    passed an unsupported version selector.
    """

    def __init__(self, message: str, detected_versions: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.detected_versions: Tuple[str, ...] = tuple(detected_versions)


@dataclass(frozen=True)
class LDPlayerInstallation:
    """One LDPlayer installation resolved from an InstallDir registry value."""

    version: str
    install_path: str
    manager_path: str
    player_path: str
    registry_root: str
    registry_key: str
    registry_value: str = REGISTRY_VALUE


def normalize_version(version: Any) -> Optional[str]:
    """Validate a version selector and return its canonical string form.

    ``None`` means the caller did not select a version and is returned as None.
    ``"14"``, ``"9"`` (or the integers 14 / 9) are accepted; every other value
    raises :class:`LDPlayerVersionError`.
    """
    if version is None:
        return None
    if isinstance(version, bool):
        candidate = str(version)
    elif isinstance(version, int):
        candidate = str(version)
    elif isinstance(version, str):
        candidate = version.strip()
    else:
        raise LDPlayerVersionError(
            f"Unsupported LDPlayer version {version!r}: expected '14' or '9'."
        )
    if candidate not in SUPPORTED_VERSIONS:
        raise LDPlayerVersionError(
            f"Unsupported LDPlayer version {version!r}: supported versions are "
            + " and ".join(repr(item) for item in SUPPORTED_VERSIONS)
            + "."
        )
    return candidate


def _key_candidates(key_path: str) -> Tuple[str, ...]:
    lowered = key_path.lower()
    if lowered == key_path:
        return (key_path,)
    return (key_path, lowered)


def _read_registry_string(
    root_name: str, key_path: str, value_name: str
) -> Optional[str]:
    """Read one string value from a registry key; return None on any failure."""
    module = winreg
    if module is None:
        return None
    hkey = getattr(module, root_name, None)
    open_key = getattr(module, "OpenKey", None)
    query_value = getattr(module, "QueryValueEx", None)
    close_key = getattr(module, "CloseKey", None)
    if hkey is None or open_key is None or query_value is None or close_key is None:
        return None
    key = None
    try:
        key_read = getattr(module, "KEY_READ", None)
        if key_read is not None:
            key = open_key(hkey, key_path, 0, key_read)
        else:
            key = open_key(hkey, key_path)
        value, _ = query_value(key, value_name)
    except Exception:
        return None
    finally:
        if key is not None:
            try:
                close_key(key)
            except Exception:
                pass
    if not isinstance(value, str) or not value.strip():
        return None
    return value


def _read_install_dir(
    root_name: str, key_path: str
) -> Tuple[Optional[str], Optional[str]]:
    """Return ``(raw InstallDir, matched key path)`` or ``(None, None)``."""
    for candidate in _key_candidates(key_path):
        value = _read_registry_string(root_name, candidate, REGISTRY_VALUE)
        if isinstance(value, str) and value.strip():
            return value, candidate
    return None, None


def _normalize_install_path(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str):
        return None
    install_path = value.strip().strip('"').strip()
    if not install_path:
        return None
    try:
        return os.path.normpath(install_path)
    except Exception:
        return install_path


def detect_installations() -> List[LDPlayerInstallation]:
    """Return every registered LDPlayer 14/9 installation, newest version first.

    Each version is resolved at most once: HKCU wins over HKLM and only a
    non-empty ``InstallDir`` string counts. The list therefore contains at most
    one entry per supported version, and it never includes guessed paths. An
    empty list means no usable LDPlayer installation is registered.
    """
    installations: List[LDPlayerInstallation] = []
    seen_versions = set()
    for root_name, key_path, version in _INSTALL_LOCATIONS:
        if version in seen_versions:
            continue
        value, matched_key = _read_install_dir(root_name, key_path)
        install_path = _normalize_install_path(value)
        if not install_path or matched_key is None:
            continue
        seen_versions.add(version)
        installations.append(
            LDPlayerInstallation(
                version=version,
                install_path=install_path,
                manager_path=os.path.join(install_path, MANAGER_EXECUTABLE),
                player_path=os.path.join(install_path, PLAYER_EXECUTABLE),
                registry_root=root_name,
                registry_key=matched_key,
                registry_value=REGISTRY_VALUE,
            )
        )
    return installations


def select_installation(version: Any = None) -> Optional[LDPlayerInstallation]:
    """Return the installation selected by ``version``.

    When ``version`` is omitted, the only registered installation is returned;
    an empty registry yields None. If both LDPlayer 14 and LDPlayer 9 are
    registered and ``version`` is omitted, :class:`LDPlayerVersionError` is
    raised instead of silently picking one; the message lists the detected
    versions and paths and the caller must pass ``version='14'`` or
    ``version='9'``. When ``version`` is supplied, only that version's
    installation is considered and None is returned when it is not registered.
    """
    requested = normalize_version(version)
    installations = detect_installations()
    if requested is not None:
        for installation in installations:
            if installation.version == requested:
                return installation
        return None
    if not installations:
        return None
    if len(installations) == 1:
        return installations[0]
    detected = tuple(item.version for item in installations)
    details = ", ".join(
        f"{item.version} ({item.install_path})" for item in installations
    )
    choices = " or ".join(f"version={item.version!r}" for item in installations)
    raise LDPlayerVersionError(
        f"Multiple LDPlayer versions detected: {details}. "
        f"Pass {choices} explicitly to select one.",
        detected_versions=detected,
    )


def find_installation(version: Any = None) -> Optional[LDPlayerInstallation]:
    """Return the selected LDPlayer installation, or None when none matches.

    Raises :class:`LDPlayerVersionError` when ``version`` is invalid, or when
    both LDPlayer 14 and 9 are registered and ``version`` is omitted.
    """
    return select_installation(version)


def find_install_path(version: Any = None) -> Optional[str]:
    """Return the selected LDPlayer installation directory, or None.

    Raises :class:`LDPlayerVersionError` when ``version`` is invalid, or when
    both LDPlayer 14 and 9 are registered and ``version`` is omitted.
    """
    installation = select_installation(version)
    return installation.install_path if installation is not None else None


def get_manager_path(version: Any = None) -> Optional[str]:
    """Return ``<install_path>\\ldconsole.exe`` or None when unconfigured.

    Raises :class:`LDPlayerVersionError` when ``version`` is invalid, or when
    both LDPlayer 14 and 9 are registered and ``version`` is omitted.
    """
    installation = select_installation(version)
    return installation.manager_path if installation is not None else None


def get_path(version: Any = None) -> Optional[str]:
    """Return ``<install_path>\\dnplayer.exe`` when that file exists, else None.

    Raises :class:`LDPlayerVersionError` when ``version`` is invalid, or when
    both LDPlayer 14 and 9 are registered and ``version`` is omitted.
    """
    installation = select_installation(version)
    if installation is None:
        return None
    try:
        return (
            installation.player_path
            if os.path.exists(installation.player_path)
            else None
        )
    except Exception:
        return None
