"""File-system layout rules for MuMu v4 installations on Windows."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional

from ..registry import RegistryCandidate


@dataclass(frozen=True)
class Layout:
    """Resolved filesystem layout of one available MuMu v4 installation."""

    install_path: str
    home_dir: str
    manager_path: str
    anchor: str


def build_layout(candidate: RegistryCandidate) -> Optional[Layout]:
    """Derive the v4 layout from raw registry values; None when unusable."""
    if candidate.major_version != 4:
        return None
    display_icon = candidate.display_icon
    if not display_icon:
        return None
    icon_dir = os.path.dirname(display_icon)
    if not icon_dir:
        return None
    install_path = os.path.abspath(icon_dir)
    home_dir = install_path
    manager_path = os.path.join(install_path, "MuMuManager.exe")
    return Layout(
        install_path=install_path,
        home_dir=home_dir,
        manager_path=manager_path,
        anchor=install_path,
    )


def scan_roots(layout: Layout) -> List[str]:
    """Return process-scan roots, including the legacy ``shell`` parent layout."""
    roots: List[str] = []
    if layout.install_path and layout.install_path not in roots:
        roots.append(layout.install_path)
    normalized = os.path.normpath(layout.install_path)
    if os.path.basename(normalized).lower() == "shell":
        parent = os.path.dirname(normalized)
        if parent and os.path.dirname(parent) != parent and parent not in roots:
            roots.append(parent)
    return roots


def device_dir(layout: Layout) -> str:
    """Return the v4 device directory, which is the install directory itself."""
    return layout.install_path


def nemu_client_candidate(layout: Layout) -> str:
    """Return the primary external_renderer_ipc.dll candidate path."""
    return os.path.join(
        os.path.abspath(layout.install_path), "sdk", "external_renderer_ipc.dll"
    )


def nemu_client_fallback(layout: Layout) -> str:
    """Return the legacy fallback external_renderer_ipc.dll path."""
    return os.path.join(
        os.path.dirname(layout.manager_path), "sdk", "external_renderer_ipc.dll"
    )
