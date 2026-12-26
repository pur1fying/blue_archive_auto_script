"""Windows MuMu emulator package with version-isolated runtime implementations.

The public ``MuMuInstance`` facade probes the registry once at construction and
dispatches on the parsed major version to the isolated ``v4``, ``v5``, or ``v6``
package. Major versions greater than 6 use the latest-major ``v6`` implementation.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any as _Any
from typing import Dict as _Dict
from typing import List as _List
from typing import Optional as _Optional
from typing import Tuple as _Tuple

from ..common.validation import coerce_instance_number
from . import registry, scanning, v4, v5, v6

_ADB_MAX_INSTANCE_NUMBER = 1536
_MAJOR_MODULES = {4: v4, 5: v5}


def _supports_keyword(method: _Any, name: str) -> bool:
    """Return True when a bound backend method accepts the named keyword.

    Only the v6+ backend adds optional ``timeout``/``refresh`` arguments; the
    v4/v5 backends stay on their legacy signatures, so optional arguments are
    forwarded only when the selected backend declares them.
    """
    try:
        return name in inspect.signature(method).parameters
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class _Resolved:
    """One usable installation resolved from a raw registry candidate."""

    candidate: registry.RegistryCandidate
    module: _Any
    layout: _Any


def _version_module(major_version: _Optional[int]) -> _Optional[_Any]:
    """Pick the isolated version package for a parsed major version."""
    if major_version is None:
        return None
    if major_version in _MAJOR_MODULES:
        return _MAJOR_MODULES[major_version]
    if major_version >= 6:
        return v6
    return None


def _resolve_candidate(candidate: registry.RegistryCandidate) -> _Optional[_Resolved]:
    module = _version_module(candidate.major_version)
    if module is None:
        return None
    try:
        layout = module.paths.build_layout(candidate)
    except Exception:
        layout = None
    if layout is None:
        return None
    return _Resolved(candidate=candidate, module=module, layout=layout)


def _first_resolved(probe: registry.ProbeResult) -> _Optional[_Resolved]:
    for candidate in probe.candidates:
        try:
            resolved = _resolve_candidate(candidate)
        except Exception:
            resolved = None
        if resolved is not None:
            return resolved
    return None


def _probe_and_resolve(simulator_type: str) -> _Tuple[str, _Optional[_Resolved]]:
    """Probe one family once and resolve its first usable supported candidate."""
    try:
        probe = registry.probe_family(simulator_type)
    except Exception:
        return registry.current_system(), None
    system = getattr(probe, "system", None)
    if not isinstance(system, str):
        system = registry.current_system()
    try:
        resolved = _first_resolved(probe)
    except Exception:
        resolved = None
    return system, resolved


class MuMuInstance:
    """One MuMu emulator instance on Windows.

    Construction only probes the registry once; it never runs ``MuMuManager.exe``
    or enumerates processes. Unsupported, unparseable, or missing installations
    still construct an object in the unavailable state whose methods fail safely.
    """

    def __init__(self, simulator_type: str = "mumu", multi_instance_number: _Any = 0) -> None:
        family = registry.validate_family(simulator_type)
        instance_number = coerce_instance_number(multi_instance_number)
        system, resolved = _probe_and_resolve(family)
        self._initialize(family, instance_number, system, resolved)

    @classmethod
    def _from_resolved(
        cls,
        simulator_type: str,
        multi_instance_number: int,
        system: str,
        resolved: _Resolved,
    ) -> "MuMuInstance":
        """Build a runtime instance from an already-probed resolution."""
        instance = cls.__new__(cls)
        instance._initialize(simulator_type, multi_instance_number, system, resolved)
        return instance

    def _initialize(
        self,
        simulator_type: str,
        multi_instance_number: int,
        system: str,
        resolved: _Optional[_Resolved],
    ) -> None:
        self._simulator_type = simulator_type
        self._multi_instance_number = multi_instance_number
        self._system = system
        self._backend: _Optional[_Any] = None
        if resolved is not None:
            try:
                self._backend = resolved.module.INSTANCE_CLASS(
                    simulator_type,
                    multi_instance_number,
                    resolved.candidate,
                    resolved.layout,
                )
            except Exception:
                self._backend = None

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
        return self._system

    @property
    def registry_key(self) -> _Optional[str]:
        return self._backend.registry_key if self._backend is not None else None

    @property
    def registry_fallback(self) -> bool:
        return self._backend.registry_fallback if self._backend is not None else False

    @property
    def version(self) -> _Optional[str]:
        return self._backend.version if self._backend is not None else None

    @property
    def major_version(self) -> _Optional[int]:
        return self._backend.major_version if self._backend is not None else None

    @property
    def install_path(self) -> _Optional[str]:
        return self._backend.install_path if self._backend is not None else None

    @property
    def install_dir(self) -> _Optional[str]:
        return self._backend.install_path if self._backend is not None else None

    @property
    def home_dir(self) -> _Optional[str]:
        return self._backend.home_dir if self._backend is not None else None

    @property
    def nx_main_path(self) -> _Optional[str]:
        return self._backend.nx_main_path if self._backend is not None else None

    @property
    def manager_path(self) -> _Optional[str]:
        return self._backend.manager_path if self._backend is not None else None

    @property
    def available(self) -> bool:
        return self._backend is not None

    @property
    def is_available(self) -> bool:
        return self._backend is not None

    @staticmethod
    def find_home(simulator_type: str = "mumu") -> _Optional[str]:
        """Return the get_path anchor without constructing a runtime instance.

        The anchor is the v4 install path and the v5/v6 ``nx_main`` directory.
        The registry is probed on every call; no result is cached.
        """
        family = registry.validate_family(simulator_type)
        _system, resolved = _probe_and_resolve(family)
        if resolved is None:
            return None
        anchor = getattr(resolved.layout, "anchor", None)
        return anchor if isinstance(anchor, str) and anchor else None

    def info(self, refresh: bool = False) -> _Optional[_Dict[str, _Any]]:
        """Return cached or refreshed MuMuManager instance info."""
        backend = self._backend
        if backend is None:
            return None
        try:
            return backend.info(refresh)
        except Exception:
            return None

    def adb_address(self) -> _Optional[str]:
        """Return the ADB address; reject instance numbers above 1536 first."""
        if self._multi_instance_number > _ADB_MAX_INSTANCE_NUMBER:
            raise ValueError("INVALID_INPUT")
        backend = self._backend
        if backend is None:
            return None
        try:
            return backend.adb_address()
        except Exception:
            return None

    def status(self, refresh: bool = False) -> str:
        """Return the derived launch status, or 'not_launched' when unreadable.

        The v6+ backend derives the status from ``is_android_started`` /
        ``is_process_started`` when Manager info has no ``player_state`` field;
        v4/v5 keep the legacy player_state behaviour. ``refresh=True`` bypasses
        the info cache when the selected backend supports it.
        """
        backend = self._backend
        if backend is None:
            return "not_launched"
        try:
            if refresh and _supports_keyword(backend.status, "refresh"):
                return backend.status(refresh=True)
            return backend.status()
        except Exception:
            return "not_launched"

    def android_version(self) -> _Optional[str]:
        """Return the instance Android version, or None when unavailable."""
        backend = self._backend
        if backend is None:
            return None
        try:
            return backend.android_version()
        except Exception:
            return None

    def device_dir(self) -> _Optional[str]:
        """Return the device directory appropriate for this version."""
        backend = self._backend
        if backend is None:
            return None
        try:
            return backend.device_dir()
        except Exception:
            return None

    def nemu_client_path(self) -> _Optional[str]:
        """Return the external_renderer_ipc.dll path appropriate for this version."""
        backend = self._backend
        if backend is None:
            return None
        try:
            return backend.nemu_client_path()
        except Exception:
            return None

    def start(self, timeout: _Optional[float] = None) -> _Optional[str]:
        """Request launch; return the ADB address only when accepted.

        ``timeout`` optionally overrides the per-command control timeout in
        seconds when the selected backend supports it (v6+). An invalid timeout
        raises ``ValueError`` when forwarded.

        When the launch command is accepted for an instance number above 1536,
        ``ValueError("INVALID_INPUT")`` propagates from the ADB address step as
        in the legacy contract. Other launch failures still return None.
        """
        backend = self._backend
        if backend is None:
            return None
        try:
            if timeout is not None and _supports_keyword(backend.start, "timeout"):
                return backend.start(timeout=timeout)
            return backend.start()
        except ValueError:
            raise
        except Exception:
            return None

    def stop(self, timeout: _Optional[float] = None) -> bool:
        """Request shutdown and report whether Manager accepted the command.

        True only means the shutdown request was accepted, not that the
        instance exited. ``timeout`` optionally overrides the per-command
        control timeout in seconds when the selected backend supports it (v6+).
        """
        backend = self._backend
        if backend is None:
            return False
        try:
            if timeout is not None and _supports_keyword(backend.stop, "timeout"):
                return backend.stop(timeout=timeout)
            return backend.stop()
        except Exception:
            return False

    def set_keep_alive(self, enabled: bool) -> bool:
        """Enable or disable the app_keptlive setting."""
        backend = self._backend
        if backend is None:
            return False
        try:
            return backend.set_keep_alive(enabled)
        except Exception:
            return False

    @classmethod
    def scan_running(
        cls,
        simulator_type: _Optional[str] = None,
        *,
        snapshot: _Optional[_Any] = None,
    ) -> _List["MuMuInstance"]:
        """Discover running MuMu instances without probing again per process.

        Each family is probed once. Process executable paths resolve the family
        against that family's version-owned scan roots, with a single-available-
        family fallback. Duplicate (family, instance_number) pairs keep the first
        process. Scanning never runs Manager commands and never raises.
        ``snapshot`` is a shared process-name snapshot from
        ``common.process.get_process_snapshot``; when omitted the cached snapshot
        is used. Executable paths and command lines are resolved only for
        name-matched candidate PIDs through the PowerShell-backed helpers.
        """
        requested_family = (
            None if simulator_type is None else registry.validate_family(simulator_type)
        )
        current_system = registry.current_system()
        if current_system != "Windows":
            return []
        try:
            family_systems: _Dict[str, str] = {}
            resolved_by_family: _Dict[str, _Resolved] = {}
            roots_by_family: _Dict[str, _List[str]] = {}
            for family in registry.FAMILIES:
                try:
                    probe = registry.probe_family(family)
                except Exception:
                    family_systems[family] = current_system
                    continue
                probe_system = getattr(probe, "system", current_system)
                family_systems[family] = (
                    probe_system if isinstance(probe_system, str) else current_system
                )
                try:
                    resolved = _first_resolved(probe)
                except Exception:
                    resolved = None
                if resolved is None:
                    continue
                try:
                    roots = resolved.module.paths.scan_roots(resolved.layout)
                except Exception:
                    roots = []
                if not isinstance(roots, (list, tuple)):
                    roots = []
                roots_by_family[family] = [
                    root for root in roots if isinstance(root, str) and root
                ]
                resolved_by_family[family] = resolved
            try:
                collected = list(
                    scanning.collect_mumu_processes(snapshot=snapshot)
                )
            except Exception:
                collected = []
            instances: _List["MuMuInstance"] = []
            seen = set()
            for record in collected:
                try:
                    instance_number = scanning.parse_instance_index(record.cmdline)
                    if instance_number is None:
                        continue
                    family = scanning.resolve_family(record.exe_path, roots_by_family)
                    if family is None:
                        continue
                    if requested_family is not None and family != requested_family:
                        continue
                    resolved = resolved_by_family.get(family)
                    if resolved is None:
                        continue
                    key = (family, instance_number)
                    if key in seen:
                        continue
                    seen.add(key)
                    instance = cls._from_resolved(
                        family,
                        instance_number,
                        family_systems.get(family, current_system),
                        resolved,
                    )
                    instances.append(instance)
                except Exception:
                    continue
            return instances
        except Exception:
            return []


def scan_running(
    simulator_type: _Optional[str] = None,
    *,
    snapshot: _Optional[_Any] = None,
) -> _List[MuMuInstance]:
    """Discover running MuMu instances; equivalent to ``MuMuInstance.scan_running``."""
    return MuMuInstance.scan_running(simulator_type, snapshot=snapshot)


def find_home(simulator_type: str = "mumu") -> _Optional[str]:
    """Return the get_path anchor for a family; equivalent to ``MuMuInstance.find_home``."""
    return MuMuInstance.find_home(simulator_type)


__all__ = ["MuMuInstance", "find_home", "scan_running"]
