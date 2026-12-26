"""MuMuManager command execution and response interpretation for MuMu v6+."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional

from ...common import process as process_tools

_INFO_TIMEOUT = 10.0
_CONTROL_TIMEOUT = 30.0
_SETTING_TIMEOUT = 10.0
_ADB_MAX_INSTANCE_NUMBER = 1536
_ADB_BASE_PORT = 16384
_ADB_PORT_STRIDE = 32

_START_FINISHED = "start_finished"
_STARTING_ROM = "starting_rom"
_LAUNCH_FAILED = "launch_failed"
_NOT_LAUNCHED = "not_launched"
_STOPPED_PLAYER_STATES = frozenset(
    ("not_launched", "stopped", "shutdown", "shutting_down", "offline", "exited")
)


def _resolve_control_timeout(timeout: Any) -> float:
    """Return the effective per-command timeout for one manager control call.

    ``None`` keeps the module default. Callers with a larger lifecycle budget
    can pass a positive finite number of seconds; anything else raises
    ``ValueError`` instead of silently falling back to the default.
    """
    if timeout is None:
        return _CONTROL_TIMEOUT
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("INVALID_INPUT")
    value = float(timeout)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError("INVALID_INPUT")
    return value


def _parse_json_object(output: Any) -> Optional[Dict[str, Any]]:
    """Parse a JSON object from stdout, returning None for empty or invalid output."""
    if not isinstance(output, str):
        return None
    text = output.lstrip("\ufeff").strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _is_zero_code(value: Any) -> bool:
    """Return True only for numeric zero or a string that strips to ``0``."""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == 0
    if isinstance(value, str):
        return value.strip() == "0"
    return False


def _has_error_code(payload: Dict[str, Any]) -> bool:
    """Return True when a Manager response carries a non-zero errcode/error_code."""
    for key in ("errcode", "error_code"):
        if key in payload and payload[key] is not None and not _is_zero_code(payload[key]):
            return True
    return False


def _select_instance_payload(
    payload: Optional[Dict[str, Any]], instance_number: int
) -> Optional[Dict[str, Any]]:
    """Accept flat instance objects and maps keyed by instance index."""
    if payload is None:
        return None
    if _has_error_code(payload):
        return None
    if "index" in payload:
        return payload
    entry = payload.get(str(instance_number))
    if isinstance(entry, dict):
        if _has_error_code(entry):
            return None
        return entry
    return payload


def _action_succeeded(result: Optional[Any]) -> bool:
    """Validate a control/setting command that already exited with code zero.

    Plain text and empty output are accepted; only an explicit non-zero
    ``errcode``/``error_code`` in a JSON object marks a rejection.
    """
    if result is None:
        return False
    payload = _parse_json_object(getattr(result, "stdout", None))
    if payload is None:
        return True
    return not _has_error_code(payload)


def _bool_flag(value: Any) -> Optional[bool]:
    """Return a JSON boolean state flag, or None when the field is not a bool."""
    if isinstance(value, bool):
        return value
    return None


def _state_text(value: Any) -> Optional[str]:
    """Normalize a player_state-like value to a non-empty string, or None."""
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _has_launch_error(info: Dict[str, Any]) -> bool:
    """Return True when Manager info reports a failed launch attempt."""
    code = info.get("launch_err_code")
    if not isinstance(code, bool) and code is not None:
        if isinstance(code, (int, float)) and code != 0:
            return True
        if isinstance(code, str) and code.strip() not in ("", "0"):
            return True
    message = info.get("launch_err_msg")
    return isinstance(message, str) and bool(message.strip())


def _status_from_info(info: Optional[Dict[str, Any]]) -> str:
    """Derive the launch status from one Manager info snapshot.

    Legacy Manager builds report ``player_state`` and it is preserved when the
    snapshot has no state flags. MuMu 6.8.x Manager info dropped ``player_state``
    and reports ``is_android_started`` / ``is_process_started`` booleans instead,
    so those decide the status: ``start_finished`` when Android is started (or
    the process is up and ``player_state`` already says ``start_finished``
    without a launch error), ``starting_rom`` while the process is up but
    Android is not ready, ``launch_failed`` when a launch error accompanies a
    started process or a finished shell state, and ``not_launched`` when not
    running or unreadable. Explicit stopped flags win over a leftover
    ``player_state`` from a previous run.
    """
    if info is None:
        return _NOT_LAUNCHED
    state = _state_text(info.get("player_state"))
    android_started = _bool_flag(info.get("is_android_started"))
    process_started = _bool_flag(info.get("is_process_started"))
    launch_failed = _has_launch_error(info)
    if android_started is True:
        return _START_FINISHED
    if process_started is False:
        return _NOT_LAUNCHED
    if process_started is True:
        if launch_failed:
            return _LAUNCH_FAILED
        if state == _START_FINISHED:
            return _START_FINISHED
        if state is not None and state not in _STOPPED_PLAYER_STATES:
            return state
        return _STARTING_ROM
    if state is not None:
        if state == _START_FINISHED and launch_failed:
            return _LAUNCH_FAILED
        return state
    return _NOT_LAUNCHED


def _coerce_port(value: Any) -> Optional[int]:
    """Coerce an ADB port from an int or digit string within 1..65535."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        port = value
    elif isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            return None
        try:
            port = int(text, 10)
        except ValueError:
            return None
    else:
        return None
    if 1 <= port <= 65535:
        return port
    return None


def _run_manager(
    manager_path: str, arguments: List[str], timeout: float
) -> Optional[Any]:
    """Run one manager argv list; only a zero exit code yields a result."""
    if not manager_path:
        return None
    try:
        result = process_tools.run_process([manager_path, *arguments], timeout)
    except Exception:
        return None
    if result is None:
        return None
    try:
        returncode = result.returncode
    except Exception:
        return None
    if returncode != 0:
        return None
    return result


class V6Manager:
    """Owns MuMu v6+ manager commands, success rules, and the info cache."""

    def __init__(self, manager_path: str) -> None:
        self._manager_path = manager_path
        self._info_cache: Optional[Dict[str, Any]] = None

    def _run(self, arguments: List[str], timeout: float) -> Optional[Any]:
        return _run_manager(self._manager_path, arguments, timeout)

    def info(self, instance_number: int, refresh: bool = False) -> Optional[Dict[str, Any]]:
        """Return MuMuManager instance info, reusing the cache unless refreshed."""
        if not refresh and self._info_cache is not None:
            return dict(self._info_cache)
        result = self._run(["info", "-v", str(instance_number)], _INFO_TIMEOUT)
        payload = (
            _parse_json_object(getattr(result, "stdout", None))
            if result is not None
            else None
        )
        entry = _select_instance_payload(payload, instance_number)
        if entry is None:
            self._info_cache = None
            return None
        self._info_cache = entry
        return dict(entry)

    def adb_address(self, instance_number: int) -> Optional[str]:
        """Query the instance ADB address, falling back to the legacy port formula."""
        if instance_number > _ADB_MAX_INSTANCE_NUMBER:
            raise ValueError("INVALID_INPUT")
        result = self._run(["adb", "-v", str(instance_number)], _INFO_TIMEOUT)
        payload = (
            _parse_json_object(getattr(result, "stdout", None))
            if result is not None
            else None
        )
        entry = _select_instance_payload(payload, instance_number)
        if entry is not None:
            host = entry.get("adb_host")
            if not isinstance(host, str) or not host.strip():
                host = entry.get("adb_host_ip")
            port = _coerce_port(entry.get("adb_port"))
            if isinstance(host, str) and host.strip() and port is not None:
                return f"{host.strip()}:{port}"
        fallback_port = instance_number * _ADB_PORT_STRIDE + _ADB_BASE_PORT
        return f"127.0.0.1:{fallback_port}"

    def status(self, instance_number: int, refresh: bool = False) -> str:
        """Return the derived launch status from Manager info.

        A reported ``player_state`` is preserved for legacy Manager builds;
        when it is missing (MuMu 6.8.x), ``is_android_started`` /
        ``is_process_started`` drive the result. Explicit stopped flags win over
        a leftover ``player_state``, and a launch error yields ``launch_failed``.
        Pass ``refresh=True`` to bypass the info cache while polling.
        """
        return _status_from_info(self.info(instance_number, refresh))

    def android_version(self, instance_number: int) -> Optional[str]:
        """Return the instance Android version, or None when it is unavailable."""
        info = self.info(instance_number)
        if info is None:
            return None
        value = info.get("android_version")
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, str):
            text = value.strip()
        elif isinstance(value, (int, float)):
            text = str(value)
        else:
            return None
        return text or None

    def start(
        self, instance_number: int, timeout: Optional[float] = None
    ) -> Optional[str]:
        """Request launch and return the ADB address when the command succeeds.

        ``timeout`` optionally overrides the per-command control timeout for
        this launch call (positive finite seconds); an invalid value raises
        ``ValueError``. Success only means Manager accepted the launch; the
        guest still has to boot. The cached process snapshot and per-PID details
        are invalidated after the control command so a following scan sees the
        new process state.
        """
        command_timeout = _resolve_control_timeout(timeout)
        self._info_cache = None
        result = self._run(
            ["control", "-v", str(instance_number), "launch"], command_timeout
        )
        process_tools.invalidate_process_snapshot()
        if not _action_succeeded(result):
            return None
        return self.adb_address(instance_number)

    def stop(self, instance_number: int, timeout: Optional[float] = None) -> bool:
        """Request shutdown and report whether the command was accepted.

        ``timeout`` optionally overrides the per-command control timeout for
        this shutdown call (positive finite seconds); an invalid value raises
        ``ValueError``. True only means Manager accepted the request, not that
        the instance has exited; callers must confirm exit through Manager info
        and process scanning. The cached process snapshot and per-PID details
        are invalidated after the control command so a following scan sees the
        new process state.
        """
        command_timeout = _resolve_control_timeout(timeout)
        self._info_cache = None
        result = self._run(
            ["control", "-v", str(instance_number), "shutdown"], command_timeout
        )
        process_tools.invalidate_process_snapshot()
        return _action_succeeded(result)

    def set_keep_alive(self, instance_number: int, enabled: bool) -> bool:
        """Set the app_keptlive flag without touching the info cache."""
        value = "true" if enabled else "false"
        result = self._run(
            [
                "setting",
                "-v",
                str(instance_number),
                "-k",
                "app_keptlive",
                "-val",
                value,
            ],
            _SETTING_TIMEOUT,
        )
        return _action_succeeded(result)
