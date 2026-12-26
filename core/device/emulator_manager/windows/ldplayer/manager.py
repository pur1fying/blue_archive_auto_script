"""LDPlayer command execution and legacy-compatible control operations.

Every installation-dependent entry point accepts an explicit ``version``
selector (``"14"`` or ``"9"``). When it is omitted, a single registered version
is selected automatically; if both LDPlayer 14 and 9 are registered,
``LDPlayerVersionError`` is raised instead of guessing. Launch/quit commands and
the ADB port formula stay identical to the legacy LDPlayer control API.
"""

from __future__ import annotations

import math
from typing import Any, Optional

from ..common import process as process_tools
from . import ports, registry, scanning

# Default per-command timeout in seconds for ldconsole launch/quit commands.
# Callers with a larger lifecycle budget can override it per call through the
# optional ``timeout`` argument of :func:`start` and :func:`stop`.
CONTROL_TIMEOUT = 30.0


def _resolve_control_timeout(timeout: Any) -> float:
    """Return the effective per-command timeout for one ldconsole call."""
    if timeout is None:
        return CONTROL_TIMEOUT
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("INVALID_INPUT")
    value = float(timeout)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError("INVALID_INPUT")
    return value


def get_path(version: Any = None) -> Optional[str]:
    """Return dnplayer.exe for the selected installation, else None.

    Raises ``LDPlayerVersionError`` when ``version`` is invalid, or when both
    LDPlayer 14 and 9 are registered and ``version`` is omitted.
    """
    return registry.get_path(version)


def get_manager_path(version: Any = None) -> Optional[str]:
    """Return ldconsole.exe for the selected installation, else None.

    Raises ``LDPlayerVersionError`` when ``version`` is invalid, or when both
    LDPlayer 14 and 9 are registered and ``version`` is omitted.
    """
    return registry.get_manager_path(version)


def start(
    multi_instance_number: Any = 0,
    version: Any = None,
    timeout: Any = None,
) -> Optional[str]:
    """Launch an instance of the selected LDPlayer installation.

    Runs ``<install>\\ldconsole.exe launch --index N`` and returns the instance
    ADB address only when the command exits with status 0. Returns None when no
    installation matches the selector or the launch command cannot be started or
    fails. ``timeout`` optionally overrides the per-command ``CONTROL_TIMEOUT``
    for this launch call. Raises ``LDPlayerVersionError`` when ``version`` is
    invalid, or when both LDPlayer 14 and 9 are registered and ``version`` is
    omitted, and ``ValueError`` when ``timeout`` is not a positive finite
    number. The cached process snapshot and per-PID details are invalidated
    after the control command so a following scan sees the new process state.
    """
    command_timeout = _resolve_control_timeout(timeout)
    index = ports.resolve_index(multi_instance_number)
    installation = registry.select_installation(version)
    if installation is None:
        return None
    result = process_tools.run_process(
        [installation.manager_path, "launch", "--index", str(index)],
        command_timeout,
    )
    process_tools.invalidate_process_snapshot()
    if result is None:
        return None
    try:
        if result.returncode != 0:
            return None
    except Exception:
        return None
    return ports.adb_address(index)


def stop(
    multi_instance_number: Any = 0,
    version: Any = None,
    timeout: Any = None,
) -> bool:
    """Ask the selected LDPlayer installation to quit one instance.

    Runs ``<install>\\ldconsole.exe quit --index N`` and returns True only when
    the command exits with status 0. Returns False when no installation matches
    the selector or the quit command cannot be started or fails. ``timeout``
    optionally overrides the per-command ``CONTROL_TIMEOUT`` for this quit call
    so a slow machine can finish a legitimate quit instead of being cut off at
    the default; returning True only means ldconsole accepted the request, not
    that the instance has already exited. Raises ``LDPlayerVersionError`` when
    ``version`` is invalid, or when both LDPlayer 14 and 9 are registered and
    ``version`` is omitted, and ``ValueError`` when ``timeout`` is not a
    positive finite number. The cached process snapshot and per-PID details are
    invalidated after the control command so a following scan sees the new
    process state.
    """
    command_timeout = _resolve_control_timeout(timeout)
    index = ports.resolve_index(multi_instance_number)
    installation = registry.select_installation(version)
    if installation is None:
        return False
    result = process_tools.run_process(
        [installation.manager_path, "quit", "--index", str(index)],
        command_timeout,
    )
    process_tools.invalidate_process_snapshot()
    if result is None:
        return False
    try:
        return result.returncode == 0
    except Exception:
        return False


def get_launch_status(multi_instance_number: Any = 0, version: Any = None) -> str:
    """Return ``start_finished`` when a matching instance of the selected install runs.

    The running-instance scan is filtered to the selected LDPlayer installation,
    so LDPlayer 14 and 9 processes are never matched merely because they share an
    index and ADB port. Returns ``not_launched`` when the installation is missing
    or no matching process is found. Raises ``LDPlayerVersionError`` when
    ``version`` is invalid, or when both versions are registered and ``version``
    is omitted.
    """
    target_address = ports.adb_address(multi_instance_number)
    installation = registry.select_installation(version)
    if installation is None:
        return "not_launched"
    try:
        running = scanning.scan_running(installation.version)
    except Exception:
        running = []
    for entry in running:
        if (
            entry.version == installation.version
            and entry.adb_address == target_address
        ):
            return "start_finished"
    return "not_launched"


def control_api_backend(
    multi_instance_number: Any = 0,
    operation: str = "start",
    version: Any = None,
    timeout: Any = None,
) -> Any:
    """Dispatch legacy LDPlayer operations to their version-aware equivalents.

    ``version`` is forwarded to the selected operation, and ``timeout`` is
    forwarded to ``start``/``stop`` when supplied. Return values follow the
    package semantics: ``start`` returns the ADB address or None, ``stop``
    returns a bool, ``get_path``/``get_manager_path`` return a path or None, and
    ``get_launch_status`` returns a status string. Raises
    ``LDPlayerVersionError`` when ``version`` is invalid, or when both LDPlayer
    14 and 9 are registered and ``version`` is omitted.
    """
    if operation == "start":
        return start(multi_instance_number, version, timeout)
    if operation == "stop":
        return stop(multi_instance_number, version, timeout)
    if operation == "get_path":
        return get_path(version)
    if operation == "get_manager_path":
        return get_manager_path(version)
    if operation == "get_launch_status":
        return get_launch_status(multi_instance_number, version)
    raise ValueError("NOT_SUPPORTED_OPERATION")


ldplayer_control_api_backend = control_api_backend
