"""File-system layout and Android-version paths for MuMu v5 installations on Windows.

MuMu v5 uses the nx install layout (``nx_main``). Its device directory and
``external_renderer_ipc.dll`` paths depend on the Android version reported by
Manager info at runtime, so no Android version is hard-coded here. When info has
no usable ``android_version``, there is no dynamic candidate; the only remaining
v5 DLL fallback is the legacy ``nx_main\\sdk`` path, verified by the caller.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional

from ..registry import RegistryCandidate


@dataclass(frozen=True)
class Layout:
    """Resolved filesystem layout of one available MuMu v5 installation."""

    install_path: str
    home_dir: str
    manager_path: str
    anchor: str


def build_layout(candidate: RegistryCandidate) -> Optional[Layout]:
    """Derive the v5 layout from raw registry values; None when unusable."""
    if candidate.major_version != 5:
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


def _resolved_android_version(android_version: Optional[str]) -> Optional[str]:
    """Return a stripped, non-empty Android version string, or None."""
    if not isinstance(android_version, str):
        return None
    version = android_version.strip()
    return version or None


def device_dir(layout: Layout, android_version: Optional[str] = None) -> Optional[str]:
    """Return ``R\\nx_device\\<android_version>\\shell`` or None without a version.

    ``R`` is the absolute v5 install path. The Android version comes from Manager
    info; no default version is substituted when it is missing or invalid.
    """
    version = _resolved_android_version(android_version)
    if version is None:
        return None
    return os.path.join(
        os.path.abspath(layout.install_path),
        "nx_device",
        version,
        "shell",
    )


def nemu_client_candidate(
    layout: Layout, android_version: Optional[str] = None
) -> Optional[str]:
    """Return the dynamic v5 DLL candidate, or None without a usable version.

    The candidate is ``R\\nx_device\\<android_version>\\shell\\sdk\\
    external_renderer_ipc.dll``. Callers check whether it exists and fall back to
    :func:`nemu_client_fallback`; v5 performs no directory scanning.
    """
    version = _resolved_android_version(android_version)
    if version is None:
        return None
    return os.path.join(
        os.path.abspath(layout.install_path),
        "nx_device",
        version,
        "shell",
        "sdk",
        "external_renderer_ipc.dll",
    )


def nemu_client_fallback(layout: Layout) -> str:
    """Return the legacy ``nx_main\\sdk`` DLL path; callers verify existence."""
    return os.path.join(
        os.path.dirname(layout.manager_path), "sdk", "external_renderer_ipc.dll"
    )
