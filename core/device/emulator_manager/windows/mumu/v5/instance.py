"""Runtime backend for one available MuMu v5 instance on Windows."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from ..registry import RegistryCandidate
from . import paths as paths_module
from .manager import V5Manager
from .paths import Layout


class V5Instance:
    """Available-state runtime instance for the MuMu v5 layout."""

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
        self._manager = V5Manager(layout.manager_path)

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

    def status(self) -> str:
        """Return the reported player_state or 'not_launched'."""
        return self._manager.status(self._multi_instance_number)

    def android_version(self) -> Optional[str]:
        """Return info's android_version when available (via the Manager cache)."""
        return self._manager.android_version(self._multi_instance_number)

    def device_dir(self) -> Optional[str]:
        """Return ``R\\nx_device\\<android_version>\\shell`` from Manager info.

        The Android version is resolved through the version-owned Manager info
        cache. When info fails or yields no usable android_version, None is
        returned; no default Android version is substituted.
        """
        try:
            android_version = self._manager.android_version(self._multi_instance_number)
        except Exception:
            android_version = None
        return paths_module.device_dir(self._layout, android_version)

    def nemu_client_path(self) -> Optional[str]:
        """Return external_renderer_ipc.dll using the dynamic v5 version path.

        The Android version comes from the version-owned Manager info cache. When
        available, the candidate ``R\\nx_device\\<android_version>\\shell\\sdk\\
        external_renderer_ipc.dll`` wins if it exists. If the version is missing
        or the candidate does not exist, the legacy ``nx_main\\sdk\\
        external_renderer_ipc.dll`` fallback is returned only when it exists;
        otherwise the result is None. No directory scanning is performed and all
        filesystem errors safely fall through to the fallback/None.
        """
        try:
            android_version = self._manager.android_version(self._multi_instance_number)
        except Exception:
            android_version = None
        try:
            candidate = paths_module.nemu_client_candidate(self._layout, android_version)
            if candidate is not None and os.path.exists(candidate):
                return candidate
        except Exception:
            pass
        try:
            fallback = paths_module.nemu_client_fallback(self._layout)
            if fallback is not None and os.path.exists(fallback):
                return fallback
        except Exception:
            pass
        return None

    def start(self) -> Optional[str]:
        """Request launch and return the ADB address when accepted."""
        return self._manager.start(self._multi_instance_number)

    def stop(self) -> bool:
        """Request shutdown and report whether it was accepted."""
        return self._manager.stop(self._multi_instance_number)

    def set_keep_alive(self, enabled: bool) -> bool:
        """Enable or disable the app_keptlive setting."""
        return self._manager.set_keep_alive(self._multi_instance_number, enabled)
