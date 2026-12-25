"""File-system layout rules for MuMu v6 and later major versions on Windows.

Major versions greater than 6 are dispatched to this package as the latest-major
implementation. Device paths use the Android version reported by Manager info
instead of a hard-coded default.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional

from ..registry import RegistryCandidate


@dataclass(frozen=True)
class Layout:
    """Resolved filesystem layout of one available MuMu v6+ installation."""

    install_path: str
    home_dir: str
    manager_path: str
    anchor: str


def build_layout(candidate: RegistryCandidate) -> Optional[Layout]:
    """Derive the v6+ layout from raw registry values; None when unusable."""
    major_version = candidate.major_version
    if major_version is None or major_version < 6:
        return None
    install_location = candidate.install_location
    if install_location:
        install_path = os.path.abspath(install_location)
        home_dir = os.path.join(install_path, "nx_main")
        manager_path = os.path.join(
            os.path.abspath(install_path), "nx_main", "MuMuManager.exe"
        )
    elif candidate.display_icon:
        home_dir = os.path.dirname(candidate.display_icon)
        install_path = os.path.dirname(home_dir)
        manager_path = os.path.join(
            os.path.abspath(install_path), "nx_main", "MuMuManager.exe"
        )
    else:
        return None
    if not install_path or not home_dir or not manager_path:
        return None
    return Layout(
        install_path=install_path,
        home_dir=home_dir,
        manager_path=manager_path,
        anchor=home_dir,
    )


def scan_roots(layout: Layout) -> List[str]:
    """Return install_path and nx_main scan roots without duplicates."""
    roots: List[str] = []
    for path in (layout.install_path, layout.home_dir):
        if path and path not in roots:
            roots.append(path)
    return roots


def device_dir(layout: Layout, android_version: Optional[str]) -> Optional[str]:
    """Return the Android-version-specific device directory, or None."""
    if not android_version:
        return None
    return os.path.join(
        os.path.abspath(layout.install_path),
        "nx_device",
        android_version,
        "shell",
    )


def nemu_client_candidate(layout: Layout, android_version: Optional[str]) -> Optional[str]:
    """Return the version-specific DLL path from info, or None without a version."""
    if not android_version:
        return None
    return _version_dll_path(layout, android_version)


def _version_dll_path(layout: Layout, version_name: str) -> str:
    return os.path.join(
        os.path.abspath(layout.install_path),
        "nx_device",
        version_name,
        "shell",
        "sdk",
        "external_renderer_ipc.dll",
    )


def nemu_client_directory_candidates(
    layout: Layout, android_version: Optional[str]
) -> List[str]:
    """Return DLL candidates from immediate ``nx_device`` subdirectories.

    Only direct child directories of ``<R>\\nx_device`` are inspected; there is no
    recursive walk and no directory is created. When info supplied an Android
    version, that version's directory is skipped here because it is always tried
    first by the caller. Remaining directory names are ordered by ``sorted()``
    (ascending Python string order, case-sensitive) so the result never depends
    on filesystem enumeration order. Listing or entry errors yield fewer
    candidates instead of raising.
    """
    device_root = os.path.join(os.path.abspath(layout.install_path), "nx_device")
    names: List[str] = []
    try:
        with os.scandir(device_root) as entries:
            for entry in entries:
                try:
                    if entry.is_dir():
                        names.append(entry.name)
                except Exception:
                    continue
    except Exception:
        names = []
    candidates: List[str] = []
    for name in sorted(names):
        if android_version and name == android_version:
            continue
        candidates.append(_version_dll_path(layout, name))
    return candidates


def nemu_client_fallback(layout: Layout) -> str:
    """Return the legacy fallback external_renderer_ipc.dll path."""
    return os.path.join(
        os.path.dirname(layout.manager_path), "sdk", "external_renderer_ipc.dll"
    )


def resolve_nemu_client_path(
    layout: Layout, android_version: Optional[str]
) -> Optional[str]:
    """Resolve external_renderer_ipc.dll for a v6+ installation.

    Strategy, in order:
    1. The computed path for info's ``android_version`` when that version is known
       and the DLL exists there.
    2. The DLL under each other immediate child directory of ``<R>\\nx_device``,
       in ascending directory-name order; the first existing DLL wins.
    3. The legacy ``<R>\\nx_main\\sdk\\external_renderer_ipc.dll`` path, verified
       to exist.
    4. None when no candidate exists. All filesystem failures are swallowed so
       they safely fall through to the next candidate.
    """
    try:
        primary = nemu_client_candidate(layout, android_version)
        if primary:
            try:
                if os.path.exists(primary):
                    return primary
            except Exception:
                pass
        try:
            candidates = nemu_client_directory_candidates(layout, android_version)
        except Exception:
            candidates = []
        for candidate in candidates:
            try:
                if os.path.exists(candidate):
                    return candidate
            except Exception:
                continue
        fallback = nemu_client_fallback(layout)
        try:
            if os.path.exists(fallback):
                return fallback
        except Exception:
            return None
        return None
    except Exception:
        return None
