"""Runtime backend for one available MuMu v6+ instance on Windows.

Major versions greater than 6 use this latest-major runtime. Device paths require
the Android version reported by Manager info; there is no default version.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from ..registry import RegistryCandidate
from . import paths as paths_module
from .manager import V6Manager
from .paths import Layout


class V6Instance:
    """Available-state runtime instance for the MuMu v6+ layout."""

    def __init__(
        self,
        simulator_type: str,
        multi_instance_number: int,
        candidate: RegistryCandidate,
        layout: Layout,
    ) -> None:
        self._simulator_type = simulator_type
        self._multi_instance_number = multi_instance_number
        self._candidate = candidate
        self._layout = layout
        self._manager = V6Manager(layout.manager_path)

    @property
    def simulator_type(self) -> str:
        return self._simulator_type

    @property
    def family(self) -> str:
        return self._simulator_type

    @property
    def multi_instance_number(self) -> int:
        return self._multi_instance_number

    @property
    def system(self) -> str:
        return self._candidate.system

    @property
    def registry_key(self) -> Optional[str]:
        return self._candidate.registry_key

    @property
    def registry_fallback(self) -> bool:
        return self._candidate.registry_fallback

    @property
    def version(self) -> Optional[str]:
        return self._candidate.version

    @property
    def major_version(self) -> Optional[int]:
        return self._candidate.major_version

    @property
    def install_path(self) -> Optional[str]:
        return self._layout.install_path

    @property
    def install_dir(self) -> Optional[str]:
        return self._layout.install_path

    @property
    def home_dir(self) -> Optional[str]:
        return self._layout.home_dir

    @property
    def nx_main_path(self) -> Optional[str]:
        return self._layout.home_dir

    @property
    def manager_path(self) -> Optional[str]:
        return self._layout.manager_path

    @property
    def available(self) -> bool:
        return True

    @property
    def is_available(self) -> bool:
        return True

    def info(self, refresh: bool = False) -> Optional[Dict[str, Any]]:
        """Return MuMuManager instance info from the version-owned cache."""
        return self._manager.info(self._multi_instance_number, refresh)

    def adb_address(self) -> Optional[str]:
        """Return the instance ADB address."""
        return self._manager.adb_address(self._multi_instance_number)

    def status(self, refresh: bool = False) -> str:
        """Return the derived launch status; refresh bypasses the info cache."""
        return self._manager.status(self._multi_instance_number, refresh)

    def android_version(self) -> Optional[str]:
        """Return info's android_version, or None when unavailable."""
        return self._manager.android_version(self._multi_instance_number)

    def device_dir(self) -> Optional[str]:
        """Return the Android-version device directory; None when unknown."""
        android_version = self._manager.android_version(self._multi_instance_number)
        return paths_module.device_dir(self._layout, android_version)

    def nemu_client_path(self) -> Optional[str]:
        """Return external_renderer_ipc.dll using a deterministic candidate order.

        The info-reported Android version's DLL is tried first. When info is
        unavailable or that DLL is missing, immediate ``nx_device`` child
        directories are checked in ascending directory-name order (no recursive
        walk, no directories created). Finally the legacy nx_main DLL path is
        returned only when it exists; otherwise the result is None.
        """
        android_version = self._manager.android_version(self._multi_instance_number)
        return paths_module.resolve_nemu_client_path(self._layout, android_version)

    def start(self, timeout: Optional[float] = None) -> Optional[str]:
        """Request launch and return the ADB address when accepted.

        ``timeout`` optionally overrides the per-command control timeout.
        """
        return self._manager.start(self._multi_instance_number, timeout)

    def stop(self, timeout: Optional[float] = None) -> bool:
        """Request shutdown and report whether Manager accepted it (not exited)."""
        return self._manager.stop(self._multi_instance_number, timeout)

    def set_keep_alive(self, enabled: bool) -> bool:
        """Enable or disable the app_keptlive setting."""
        return self._manager.set_keep_alive(self._multi_instance_number, enabled)
