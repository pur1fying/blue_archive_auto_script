"""MuMuManager command execution and response interpretation for MuMu v5."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from ...common import process as process_tools

_INFO_TIMEOUT = 10.0
_CONTROL_TIMEOUT = 30.0
_SETTING_TIMEOUT = 10.0
_ADB_MAX_INSTANCE_NUMBER = 1536
_ADB_BASE_PORT = 16384
_ADB_PORT_STRIDE = 32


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


class V5Manager:
    """Owns MuMu v5 manager commands, success rules, and the info cache."""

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

    def status(self, instance_number: int) -> str:
        """Return the reported player_state, or 'not_launched' when unreadable."""
        info = self.info(instance_number)
        if info is None:
            return "not_launched"
        state = info.get("player_state")
        if isinstance(state, str):
            state = state.strip()
            return state or "not_launched"
        if isinstance(state, (int, float)) and not isinstance(state, bool):
            return str(state)
        return "not_launched"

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

    def start(self, instance_number: int) -> Optional[str]:
        """Request launch and return the ADB address when the command succeeds.

        The cached process snapshot and per-PID details are invalidated after
        the control command so a following scan sees the new process state.
        """
        self._info_cache = None
        result = self._run(
            ["control", "-v", str(instance_number), "launch"], _CONTROL_TIMEOUT
        )
        process_tools.invalidate_process_snapshot()
        if not _action_succeeded(result):
            return None
        return self.adb_address(instance_number)

    def stop(self, instance_number: int) -> bool:
        """Request shutdown and report whether the command was accepted.

        The cached process snapshot and per-PID details are invalidated after
        the control command so a following scan sees the new process state.
        """
        self._info_cache = None
        result = self._run(
            ["control", "-v", str(instance_number), "shutdown"], _CONTROL_TIMEOUT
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
