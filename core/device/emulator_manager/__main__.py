"""Real-machine diagnostics for the Windows emulator provider packages.

Run from the repository root on Windows::

    python -m core.device.emulator_manager

A report is written to ``./direct_run.log`` by default. By default the run is
read-only: it probes installations and running instances and queries state
through the emulator tools. Pass ``--lifecycle`` with a provider name to also
exercise stop/start on one real instance. The LDPlayer and MuMu lifecycles wait
for the guest boot-completion signal before quitting and retry bounded by the
shared ``--timeout`` budget.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import platform
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _jsonable(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(str(item) for item in value)
    return value


def _format(value: Any) -> str:
    try:
        return json.dumps(
            _jsonable(value), ensure_ascii=False, indent=2, sort_keys=True, default=str
        )
    except Exception:
        return repr(value)


class _Report:
    """Write one run report to stdout and to a UTF-8 log file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._stream = path.open("w", encoding="utf-8", newline="\n")
        self.counts: Dict[str, int] = {
            "OK": 0,
            "WARN": 0,
            "SKIP": 0,
            "FAIL": 0,
        }

    def close(self) -> None:
        self._stream.close()

    def _emit(self, level: str, title: str, detail: Any = None) -> None:
        timestamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        text = f"[{timestamp}] {level:<4} {title}"
        if detail is not None and detail != "":
            text += "\n" + "\n".join("    " + line for line in str(detail).splitlines())
        self._stream.write(text + "\n")
        self._stream.flush()
        print(text)

    def record(self, level: str, title: str, detail: Any = None) -> None:
        if level in self.counts:
            self.counts[level] += 1
        self._emit(level, title, detail)

    def section(self, title: str) -> None:
        self._emit("INFO", f"===== {title} =====")

    def subsection(self, title: str) -> None:
        self._emit("INFO", f"--- {title} ---")

    def ok(self, title: str, detail: Any = None) -> None:
        self.record("OK", title, detail)

    def warn(self, title: str, detail: Any = None) -> None:
        self.record("WARN", title, detail)

    def skip(self, title: str, detail: Any = None) -> None:
        self.record("SKIP", title, detail)

    def fail(self, title: str, detail: Any = None) -> None:
        self.record("FAIL", title, detail)

    def info(self, title: str, detail: Any = None) -> None:
        self.record("INFO", title, detail)


def _call(report: _Report, title: str, func: Callable[[], Any], none_level: str = "SKIP") -> Any:
    """Call one provider operation and log its value or exception."""
    try:
        value = func()
    except Exception:
        report.fail(title, traceback.format_exc())
        return None
    if value is None:
        report.record(none_level or "SKIP", title, "returned None")
    else:
        report.ok(title, _format(value))
    return value


def _check_path(report: _Report, title: str, path: Any, missing_level: str = "WARN") -> bool:
    if not isinstance(path, str) or not path:
        report.record(missing_level, title, f"path is {path!r}")
        return False
    try:
        exists = os.path.exists(path)
    except Exception:
        report.fail(title, traceback.format_exc())
        return False
    if exists:
        report.ok(title, f"{path} (exists=True)")
    else:
        report.record(missing_level, title, f"{path} (exists=False)")
    return exists


def _probe_mumu_instance(report: _Report, label: str, instance: Any) -> None:
    properties: Dict[str, Any] = {}
    for name in (
        "simulator_type",
        "version",
        "major_version",
        "install_path",
        "home_dir",
        "manager_path",
    ):
        try:
            properties[name] = getattr(instance, name)
        except Exception:
            report.fail(f"{label}.{name}", traceback.format_exc())
    report.info(f"{label} properties", _format(properties))
    _check_path(report, f"{label}.manager_path", properties.get("manager_path"), "FAIL")
    _call(report, f"{label}.info(refresh=True)", lambda: instance.info(refresh=True), "WARN")
    _call(report, f"{label}.status()", lambda: instance.status(), "WARN")
    _call(report, f"{label}.android_version()", lambda: instance.android_version(), "WARN")
    _call(report, f"{label}.adb_address()", lambda: instance.adb_address(), "WARN")
    device_dir = _call(report, f"{label}.device_dir()", lambda: instance.device_dir(), "WARN")
    if isinstance(device_dir, str) and device_dir:
        _check_path(report, f"{label}.device_dir exists", device_dir, "WARN")
    dll_path = _call(report, f"{label}.nemu_client_path()", lambda: instance.nemu_client_path(), "WARN")
    if isinstance(dll_path, str) and dll_path:
        _check_path(report, f"{label}.nemu_client_path exists", dll_path, "WARN")


def _check_mumu(report: _Report) -> None:
    report.section("MuMu package (core.device.emulator_manager.windows.mumu)")
    try:
        from .windows import mumu
    except Exception:
        report.fail("import windows.mumu", traceback.format_exc())
        return

    for family in ("mumu", "mumu_global"):
        report.subsection(f"family={family}")
        try:
            instance = mumu.MuMuInstance(family)
        except Exception:
            report.fail(f"{family}: construct MuMuInstance", traceback.format_exc())
            continue
        if not getattr(instance, "available", False):
            report.skip(f"{family}: installation", "MuMuInstance.available is False")
        else:
            report.ok(f"{family}: installation", "MuMuInstance.available is True")
            _probe_mumu_instance(report, f"{family}[default instance 0]", instance)
        _call(
            report,
            f"{family}.find_home",
            lambda f=family: mumu.MuMuInstance.find_home(f),
            "WARN",
        )

    try:
        running = mumu.MuMuInstance.scan_running()
    except Exception:
        report.fail("MuMuInstance.scan_running()", traceback.format_exc())
        running = []
    if running:
        report.ok("MuMuInstance.scan_running()", f"{len(running)} instance(s) found")
    else:
        report.skip("MuMuInstance.scan_running()", "no running MuMu instances found")
    for index, instance in enumerate(running):
        family = getattr(instance, "simulator_type", "?")
        number = getattr(instance, "multi_instance_number", "?")
        _probe_mumu_instance(report, f"running[{index}] {family}#{number}", instance)


def _check_bluestacks(report: _Report) -> None:
    report.section("BlueStacks package (core.device.emulator_manager.windows.bluestacks)")
    try:
        from .windows import bluestacks
    except Exception:
        report.fail("import windows.bluestacks", traceback.format_exc())
        return

    for region, label in (("", "intl"), ("cn", "cn")):
        prefix = f"bluestacks:{label}"
        _call(
            report,
            f"{prefix}.read_install_dir",
            lambda r=region: bluestacks.read_install_dir(r),
            "SKIP",
        )
        _call(
            report,
            f"{prefix}.read_conf_dir",
            lambda r=region: bluestacks.read_conf_dir(r),
            "SKIP",
        )
        _call(
            report,
            f"{prefix}.read_player_exe",
            lambda r=region: bluestacks.read_player_exe(r),
            "SKIP",
        )
        _call(
            report,
            f"{prefix}.get_adb_address(default)",
            lambda r=region: bluestacks.get_adb_address(None, r),
            "SKIP",
        )
        _call(
            report,
            f"{prefix}.scan_running()",
            bluestacks.scan_running,
            "WARN",
        )


def _call_ldplayer_auto(
    report: _Report,
    title: str,
    func: Callable[[], Any],
    detected_versions: List[str],
    none_level: str = "SKIP",
) -> Any:
    """Call a versionless LDPlayer entry point and log its outcome.

    When both LDPlayer 14 and 9 are registered, the entry point must raise
    ``LDPlayerVersionError`` instead of guessing. That expected ambiguity is
    recorded as WARN (with the exception message) rather than FAIL. Any other
    exception is recorded as FAIL.
    """
    from .windows.ldplayer import LDPlayerVersionError

    try:
        value = func()
    except LDPlayerVersionError as exc:
        if len(detected_versions) > 1:
            report.warn(title, f"version selection required (expected): {exc}")
        else:
            report.fail(title, f"{type(exc).__name__}: {exc}")
        return None
    except Exception:
        report.fail(title, traceback.format_exc())
        return None
    if value is None:
        report.record(none_level or "SKIP", title, "returned None")
    else:
        report.ok(title, _format(value))
    return value


def _check_ldplayer(report: _Report) -> None:
    report.section("LDPlayer package (core.device.emulator_manager.windows.ldplayer)")
    try:
        from .windows import ldplayer
    except Exception:
        report.fail("import windows.ldplayer", traceback.format_exc())
        return

    try:
        installations = list(ldplayer.detect_installations())
    except Exception:
        report.fail("ldplayer.detect_installations()", traceback.format_exc())
        installations = []
    if installations:
        report.ok("ldplayer.detect_installations()", _format(installations))
    else:
        report.skip(
            "ldplayer.detect_installations()", "no LDPlayer installation detected"
        )
    detected_versions = [
        str(getattr(item, "version", ""))
        for item in installations
        if getattr(item, "version", None)
    ]
    report.info(
        "ldplayer detected versions",
        _format(detected_versions)
        if detected_versions
        else "[] (no LDPlayer 14/9 InstallDir value found)",
    )

    # Versionless diagnostics: auto-selection is valid only for one registration;
    # a multi-version registration must surface the ambiguity error explicitly.
    _call_ldplayer_auto(
        report,
        "ldplayer.find_installation() [auto]",
        ldplayer.find_installation,
        detected_versions,
    )
    _call_ldplayer_auto(
        report,
        "ldplayer.get_manager_path() [auto]",
        ldplayer.get_manager_path,
        detected_versions,
    )
    _call_ldplayer_auto(
        report,
        "ldplayer.get_path() [auto]",
        ldplayer.get_path,
        detected_versions,
    )
    _call(report, "ldplayer.adb_address(0)", lambda: ldplayer.adb_address(0), "WARN")
    _call_ldplayer_auto(
        report,
        "ldplayer.scan_running() [auto]",
        ldplayer.scan_running,
        detected_versions,
        "WARN",
    )
    _call_ldplayer_auto(
        report,
        "ldplayer.get_launch_status(0) [auto]",
        lambda: ldplayer.get_launch_status(0),
        detected_versions,
        "WARN",
    )

    for version in ldplayer.SUPPORTED_VERSIONS:
        report.subsection(f"version={version}")
        try:
            installation = ldplayer.select_installation(version)
        except Exception:
            report.fail(
                f"ldplayer[{version}].select_installation()", traceback.format_exc()
            )
            continue
        if installation is None:
            report.skip(
                f"ldplayer[{version}]: installation",
                "no InstallDir registry value for this version",
            )
            continue
        report.info(f"ldplayer[{version}]: installation", _format(installation))
        manager_path = _call(
            report,
            f"ldplayer[{version}].get_manager_path()",
            lambda v=version: ldplayer.get_manager_path(v),
            "FAIL",
        )
        _check_path(
            report,
            f"ldplayer[{version}].manager_path exists",
            manager_path if manager_path else installation.manager_path,
            "FAIL",
        )
        _call(
            report,
            f"ldplayer[{version}].get_path()",
            lambda v=version: ldplayer.get_path(v),
            "SKIP",
        )
        _check_path(
            report,
            f"ldplayer[{version}].player_path exists",
            installation.player_path,
            "WARN",
        )
        running = _call(
            report,
            f"ldplayer[{version}].scan_running()",
            lambda v=version: ldplayer.scan_running(v),
            "WARN",
        )
        if isinstance(running, list):
            if running:
                report.ok(
                    f"ldplayer[{version}].running instances", _format(running)
                )
            else:
                report.skip(
                    f"ldplayer[{version}].running instances",
                    "no running instance matched this installation",
                )
        _call(
            report,
            f"ldplayer[{version}].get_launch_status(0)",
            lambda v=version: ldplayer.get_launch_status(0, v),
            "WARN",
        )


def _check_nox(report: _Report) -> None:
    report.section("Nox package (core.device.emulator_manager.windows.nox)")
    try:
        from .windows import nox
    except Exception:
        report.fail("import windows.nox", traceback.format_exc())
        return
    _call(report, "nox.adb_address(None)", lambda: nox.adb_address(None), "WARN")
    _call(report, "nox.adb_address(1)", lambda: nox.adb_address(1), "WARN")
    _call(report, "nox.scan_running()", nox.scan_running, "WARN")


def _check_xiaoyao(report: _Report) -> None:
    report.section("Xiaoyao package (core.device.emulator_manager.windows.xiaoyao)")
    try:
        from .windows import xiaoyao
    except Exception:
        report.fail("import windows.xiaoyao", traceback.format_exc())
        return
    _call(report, "xiaoyao.adb_address(None)", lambda: xiaoyao.adb_address(None), "WARN")
    running = _call(report, "xiaoyao.scan_running()", xiaoyao.scan_running, "WARN")
    if isinstance(running, list):
        for index, item in enumerate(running):
            number = getattr(item, "index", None)
            _call(
                report,
                f"xiaoyao.scan[{index}] address",
                lambda i=number: xiaoyao.adb_address(i),
                "WARN",
            )


def _check_wsa(report: _Report) -> None:
    report.section("WSA package (core.device.emulator_manager.windows.wsa)")
    try:
        from .windows import wsa
    except Exception:
        report.fail("import windows.wsa", traceback.format_exc())
        return
    result = _call(
        report,
        "wsa.detect_installation(include_powershell=False)",
        lambda: wsa.detect_installation(include_powershell=False),
        "WARN",
    )
    if result is not None:
        report.info("wsa.is_installed()", getattr(result, "installed", None))
    _call(report, "wsa.adb_address(None)", lambda: wsa.adb_address(None), "WARN")
    _call(report, "wsa.scan_running()", wsa.scan_running, "WARN")


def _autosearch_probe(
    report: _Report, title: str, expected: Optional[str] = None
) -> List[str]:
    """Run the top-level autosearch port scan once and log its addresses.

    The result is normalized to a list of strings (``None`` becomes ``[]``).
    Without an expected address the result is always printed, including the
    empty case. With an expected address the probe reports OK when it is in
    the result and FAIL when it is missing. Exceptions are recorded as FAIL.
    """
    try:
        from . import autosearch
    except Exception:
        report.fail(f"{title}: import", traceback.format_exc())
        return []
    started = time.monotonic()
    try:
        raw = autosearch()
        if raw is None:
            result: List[str] = []
        elif isinstance(raw, (list, tuple)):
            result = [str(item) for item in raw]
        else:
            result = [str(raw)]
    except Exception:
        elapsed = time.monotonic() - started
        report.fail(
            title,
            f"autosearch() raised after {elapsed:.2f}s\n" + traceback.format_exc(),
        )
        return []
    elapsed = time.monotonic() - started
    if not expected:
        if result:
            detail = f"result={result!r} elapsed={elapsed:.2f}s"
        else:
            detail = (
                "result=[] (no running emulator ADB address found) "
                f"elapsed={elapsed:.2f}s"
            )
        report.info(title, detail)
        return result
    found = expected in result
    detail = (
        f"expected={expected!r} found={found} "
        f"result={result!r} elapsed={elapsed:.2f}s"
    )
    if found:
        report.ok(title, detail)
    else:
        report.fail(title, detail)
    return result


def _expected_adb_address(
    report: _Report, title: str, func: Callable[[], Any]
) -> Optional[str]:
    """Resolve an expected ADB address; warn and return None when unavailable.

    The autosearch probe still prints its result in that case, but no
    assertion is made because the expected address is unknown.
    """
    try:
        value = func()
    except Exception:
        report.warn(
            title,
            "expected ADB address unavailable\n" + traceback.format_exc(),
        )
        return None
    if isinstance(value, str):
        value = value.strip()
    if not isinstance(value, str) or not value:
        report.warn(title, f"expected ADB address unavailable: {value!r}")
        return None
    return value


def _check_autosearch(report: _Report) -> None:
    report.section("Top-level autosearch (read-only)")
    _autosearch_probe(report, "autosearch()")


def _wait_until(predicate: Callable[[], bool], timeout: float, interval: float = 1.0) -> bool:
    """Poll a state predicate until it is true or the timeout expires."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            if predicate():
                return True
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(interval, max(0.0, deadline - time.monotonic())))


def _lifecycle_invoke(
    report: _Report,
    title: str,
    func: Callable[[], Any],
    require_value: bool,
) -> Tuple[bool, Any]:
    """Run one lifecycle operation and log its result without hiding exceptions."""
    try:
        value = func()
    except Exception:
        report.fail(title, traceback.format_exc())
        return False, None
    if require_value and not value:
        report.fail(title, f"returned {value!r}")
        return False, value
    report.ok(title, _format(value))
    return True, value


# MuMu lifecycle timing. All waits share the --timeout budget.
# Reference low-performance device (Celeron N4020 + eMMC) boots in ~90s, the
# same baseline as LDPlayer, so the default --timeout of 120s keeps ~30s for
# shutdown and exit confirmation. The startup-settle fallback (only used when
# Manager info carries no usable state fields) matches that 90s boot baseline.
# MuMu 6.8 Manager info was reported to go offline once and then briefly replay
# a stale pre-shutdown snapshot, so exit confirmation requires the offline
# state to hold for a short window instead of trusting a single probe.
_MUMU_POLL_INTERVAL = 0.5
_MUMU_READY_POLL_INTERVAL = 2.0
_MUMU_EXIT_POLL_INTERVAL = 0.5
_MUMU_EXIT_SETTLE_SECONDS = 2.0
_MUMU_STARTUP_SETTLE_SECONDS = 90.0
_MUMU_STOP_RETRY_WINDOW = 1.0
_MUMU_STOP_EXIT_WINDOW = 10.0
_MUMU_START_COMMAND_TIMEOUT = 30.0
_MUMU_STOP_COMMAND_TIMEOUT_FLOOR = 30.0
# Fixed control timeout of the v4/v5 backends, which do not accept per-call
# timeout overrides yet; the lifecycle logs the timeout it can actually apply.
_MUMU_LEGACY_CONTROL_TIMEOUT = 30.0
_MUMU_START_FINISHED = "start_finished"
_MUMU_STOPPED_PLAYER_STATES = frozenset(
    ("not_launched", "stopped", "shutdown", "shutting_down", "offline", "exited")
)


def _mumu_bool(value: Any) -> Optional[bool]:
    """Return a JSON boolean state flag, or None when the field is not a bool."""
    if isinstance(value, bool):
        return value
    return None


def _mumu_text(value: Any) -> Optional[str]:
    """Normalize a player_state-like value to a non-empty string, or None."""
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _mumu_has_launch_error(info: Dict[str, Any]) -> bool:
    """Return True when Manager info reports a failed launch attempt."""
    code = info.get("launch_err_code")
    if not isinstance(code, bool) and code is not None:
        if isinstance(code, (int, float)) and code != 0:
            return True
        if isinstance(code, str) and code.strip() not in ("", "0"):
            return True
    message = info.get("launch_err_msg")
    return isinstance(message, str) and bool(message.strip())


def _mumu_state_detail(info: Dict[str, Any]) -> str:
    """Summarize the Manager info fields used for MuMu state decisions."""
    return (
        f"is_android_started={info.get('is_android_started')!r} "
        f"is_process_started={info.get('is_process_started')!r} "
        f"player_state={info.get('player_state')!r} "
        f"launch_err_code={info.get('launch_err_code')!r} "
        f"launch_err_msg={info.get('launch_err_msg')!r} "
        f"info_source={info.get('info_source')!r} "
        f"error_code={info.get('error_code')!r}"
    )


def _mumu_info_reports_running(info: Any) -> Optional[bool]:
    """Interpret one Manager info snapshot for the running state.

    Returns True when the snapshot reports the process or Android started,
    False when it reports a usable stopped state, and None when no state field
    is usable. Explicit stopped flags win over a leftover ``player_state``.
    """
    if not isinstance(info, dict):
        return None
    android_started = _mumu_bool(info.get("is_android_started"))
    process_started = _mumu_bool(info.get("is_process_started"))
    player_state = _mumu_text(info.get("player_state"))
    if android_started is True or process_started is True:
        return True
    if process_started is False:
        return False
    if player_state is not None:
        return player_state not in _MUMU_STOPPED_PLAYER_STATES
    if android_started is False:
        return False
    return None


def _mumu_boot_state(instance: Any) -> Tuple[str, str]:
    """Probe Android boot readiness from a refreshed MuMu Manager info snapshot.

    Returns ``(state, detail)`` where ``state`` is one of:

    - ``"ready"``: info reports Android started, or the shell reached
      ``player_state == "start_finished"`` without a launch error.
    - ``"booting"``: a usable snapshot reports the instance up but Android not
      ready yet.
    - ``"stopped"``: a usable snapshot reports the instance process stopped.
    - ``"failed"``: a started process reports a launch error.
    - ``"unknown"``: info is unavailable or carries no usable state fields.
    """
    try:
        info = instance.info(refresh=True)
    except Exception:
        return "unknown", "info(refresh=True) raised: " + traceback.format_exc(
            limit=1
        ).strip()
    if not isinstance(info, dict):
        return "unknown", f"info(refresh=True) returned {type(info).__name__}"
    android_started = _mumu_bool(info.get("is_android_started"))
    process_started = _mumu_bool(info.get("is_process_started"))
    player_state = _mumu_text(info.get("player_state"))
    launch_failed = _mumu_has_launch_error(info)
    detail = _mumu_state_detail(info)
    if android_started is True:
        return "ready", detail
    if process_started is False:
        return "stopped", detail
    if process_started is True:
        if launch_failed:
            return "failed", detail
        if player_state == _MUMU_START_FINISHED:
            return "ready", detail
        return "booting", detail
    # process_started is unknown (legacy or partial snapshot): use player_state.
    if player_state == _MUMU_START_FINISHED:
        if launch_failed:
            return "failed", detail
        return "ready", detail
    if player_state is not None:
        if player_state in _MUMU_STOPPED_PLAYER_STATES:
            return "stopped", detail
        return "booting", detail
    return "unknown", detail


def _mumu_scan_running(family: str, number: int) -> bool:
    from .windows import mumu

    for instance in mumu.MuMuInstance.scan_running(family):
        if instance.simulator_type == family and instance.multi_instance_number == number:
            return True
    return False


def _mumu_running_probe(
    instance: Any, family: str, number: int
) -> Tuple[bool, str]:
    """Check whether the instance is running via process scan and refreshed info.

    A positive from either probe counts as running so a scan miss cannot confirm
    exit prematurely; both probes stay bounded by their own command timeouts.
    """
    scan_started = time.monotonic()
    try:
        scanned = _mumu_scan_running(family, number)
        scan_error = None
    except Exception:
        scanned = False
        scan_error = traceback.format_exc(limit=1).strip()
    scan_elapsed = time.monotonic() - scan_started
    info_started = time.monotonic()
    try:
        info = instance.info(refresh=True)
    except Exception:
        info = None
    info_elapsed = time.monotonic() - info_started
    info_running = _mumu_info_reports_running(info)
    parts = [
        f"scan_running={scanned} scan_elapsed={scan_elapsed:.2f}s",
        f"info_running={info_running} info_elapsed={info_elapsed:.2f}s",
    ]
    if scan_error is not None:
        parts.append(f"scan_error={scan_error}")
    if isinstance(info, dict):
        parts.append(_mumu_state_detail(info))
    else:
        parts.append("info=None")
    return bool(scanned) or info_running is True, " ".join(parts)


def _mumu_control_timeout_supported(instance: Any) -> bool:
    """Return True when the backend accepts a per-call control timeout override.

    MuMu 6.x backends accept ``start(timeout=...)`` / ``stop(timeout=...)``; the
    v4/v5 backends keep their fixed 30s control timeout for now.
    """
    major = getattr(instance, "major_version", None)
    return isinstance(major, int) and not isinstance(major, bool) and major >= 6


def _mumu_start_and_wait_running(
    report: _Report,
    label: str,
    instance: Any,
    family: str,
    number: int,
    deadline: float,
    budget: float,
) -> bool:
    """Start once, fail fast when launch fails, then poll for the process."""
    remaining = max(0.0, deadline - time.monotonic())
    if remaining <= 0:
        report.fail(
            f"{label}: start()",
            f"lifecycle budget {budget:.1f}s exhausted before start()",
        )
        return False
    timeout_supported = _mumu_control_timeout_supported(instance)
    command_timeout = min(
        remaining,
        _MUMU_START_COMMAND_TIMEOUT
        if timeout_supported
        else _MUMU_LEGACY_CONTROL_TIMEOUT,
    )
    started = time.monotonic()
    try:
        value = instance.start(timeout=command_timeout)
    except Exception:
        report.fail(
            f"{label}: start()",
            f"raised after {time.monotonic() - started:.2f}s\n"
            + traceback.format_exc(),
        )
        return False
    elapsed = time.monotonic() - started
    if not value:
        report.fail(
            f"{label}: start()",
            f"returned {value!r} after {elapsed:.2f}s "
            f"(command_timeout={command_timeout:.2f}s "
            f"timeout_override={timeout_supported})",
        )
        return False
    report.ok(
        f"{label}: start()",
        f"value={value!r} elapsed={elapsed:.2f}s "
        f"command_timeout={command_timeout:.2f}s "
        f"timeout_override={timeout_supported}",
    )
    wait_started = time.monotonic()
    remaining = max(0.0, deadline - wait_started)
    running = _wait_until(
        lambda: _mumu_scan_running(family, number),
        remaining,
        _MUMU_POLL_INTERVAL,
    )
    wait_elapsed = time.monotonic() - wait_started
    if not running:
        try:
            state, detail = _mumu_boot_state(instance)
        except Exception:
            state, detail = "unknown", traceback.format_exc(limit=1).strip()
        report.fail(
            f"{label}: running state",
            f"instance not running after {wait_elapsed:.2f}s of polling; "
            f"{budget:.1f}s lifecycle budget exhausted; "
            f"last boot state={state} {detail}",
        )
        return False
    report.ok(
        f"{label}: running",
        f"instance running detected after {wait_elapsed:.2f}s",
    )
    return True


def _mumu_wait_ready(
    report: _Report,
    label: str,
    instance: Any,
    family: str,
    number: int,
    deadline: float,
    budget: float,
    settle_seconds: float,
) -> bool:
    """Wait until the started instance reports Android boot ready before quitting.

    The primary signal is a refreshed Manager info snapshot reporting
    ``is_android_started`` (or ``player_state == "start_finished"`` without a
    launch error). When info is unavailable or has no usable state fields, the
    configurable startup settle (continuous observed running state) is the
    explicit fallback and is called out in the report.
    """
    started = time.monotonic()
    probes = 0
    probe_usable = False
    while True:
        try:
            scanned = _mumu_scan_running(family, number)
            scan_error = None
        except Exception:
            scanned = False
            scan_error = traceback.format_exc(limit=1).strip()
        probes += 1
        probe_started = time.monotonic()
        try:
            state, detail = _mumu_boot_state(instance)
        except Exception:
            state = "unknown"
            detail = "probe raised " + traceback.format_exc(limit=1).strip()
        probe_elapsed = time.monotonic() - probe_started
        running_for = time.monotonic() - started
        observed_running = bool(scanned) or state in ("ready", "booting")
        detail_line = (
            f"state={state} scan_running={scanned} "
            f"probe_elapsed={probe_elapsed:.2f}s running_for={running_for:.2f}s "
            f"detail={detail}"
        )
        if scan_error is not None:
            detail_line += f" scan_error={scan_error}"
        report.info(f"{label}: boot probe {probes}", detail_line)
        if state == "ready":
            report.ok(
                f"{label}: ready",
                f"Android boot ready after {running_for:.2f}s of running "
                f"({probes} probe(s), state=ready): {detail}",
            )
            return True
        if state == "failed":
            report.fail(
                f"{label}: ready state",
                f"launch error reported after {running_for:.2f}s of running: {detail}",
            )
            return False
        if not observed_running:
            report.fail(
                f"{label}: ready state",
                f"instance exited before boot readiness after {running_for:.2f}s "
                f"(state={state})",
            )
            return False
        if state in ("booting", "stopped"):
            probe_usable = True
        elif not probe_usable and running_for >= settle_seconds:
            report.warn(
                f"{label}: ready fallback",
                f"boot state probe unavailable ({detail}); startup settle "
                f"{settle_seconds:.2f}s of observed running reached at "
                f"{running_for:.2f}s",
            )
            report.ok(
                f"{label}: ready",
                f"startup settle fallback after {running_for:.2f}s of running "
                f"({probes} probe(s))",
            )
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            report.fail(
                f"{label}: ready state",
                f"Android boot readiness not confirmed within the {budget:.1f}s "
                f"lifecycle budget after {running_for:.2f}s of running "
                f"(last state={state})",
            )
            return False
        time.sleep(min(_MUMU_READY_POLL_INTERVAL, max(0.0, remaining)))


def _mumu_stop_until_exited(
    report: _Report,
    label: str,
    instance: Any,
    family: str,
    number: int,
    deadline: float,
    budget: float,
) -> bool:
    """Retry MuMuManager shutdown and confirm the instance exits in budget.

    ``stop()`` returning True only means Manager accepted the request. Exit is
    confirmed only when both the process scan and refreshed Manager info report
    the instance as not running for a short stable window, so a stale
    pre-shutdown info snapshot cannot end the wait early.
    """
    started = time.monotonic()
    attempts = 0
    timeout_supported = _mumu_control_timeout_supported(instance)
    offline_since: Optional[float] = None
    retry_after: Optional[float] = None
    while True:
        try:
            running, probe_detail = _mumu_running_probe(instance, family, number)
        except Exception:
            report.fail(f"{label}: stop state probe", traceback.format_exc())
            return False
        now = time.monotonic()
        if not running:
            if offline_since is None:
                offline_since = now
                report.info(
                    f"{label}: exit probe",
                    f"not running; waiting {_MUMU_EXIT_SETTLE_SECONDS:.2f}s of "
                    f"stable offline state: {probe_detail}",
                )
            elif now - offline_since >= _MUMU_EXIT_SETTLE_SECONDS:
                report.ok(
                    f"{label}: stopped",
                    f"instance exited after {now - started:.2f}s "
                    f"({attempts} shutdown attempt(s), offline stable "
                    f"{now - offline_since:.2f}s)",
                )
                return True
        else:
            if offline_since is not None:
                report.warn(
                    f"{label}: exit state bounce",
                    f"instance reported not running then running again; "
                    f"restarting offline settle: {probe_detail}",
                )
                offline_since = None
            remaining = deadline - now
            if remaining <= 0:
                report.fail(
                    f"{label}: stopped state",
                    f"instance still running after {now - started:.2f}s of stop "
                    f"attempts ({attempts} shutdown attempt(s)); "
                    f"{budget:.1f}s lifecycle budget exhausted; last probe: "
                    f"{probe_detail}",
                )
                return False
            if retry_after is None or now >= retry_after:
                attempts += 1
                cap = (
                    max(_MUMU_STOP_COMMAND_TIMEOUT_FLOOR, budget * 0.5)
                    if timeout_supported
                    else _MUMU_LEGACY_CONTROL_TIMEOUT
                )
                command_timeout = min(remaining, cap)
                attempt_started = time.monotonic()
                try:
                    accepted = instance.stop(timeout=command_timeout)
                except Exception:
                    report.fail(
                        f"{label}: stop() attempt {attempts}",
                        f"raised after {time.monotonic() - attempt_started:.2f}s\n"
                        + traceback.format_exc(),
                    )
                    return False
                attempt_elapsed = time.monotonic() - attempt_started
                report.record(
                    "INFO" if accepted else "WARN",
                    f"{label}: stop() attempt {attempts}",
                    f"accepted={accepted} elapsed={attempt_elapsed:.2f}s "
                    f"command_timeout={command_timeout:.2f}s "
                    f"timeout_override={timeout_supported}",
                )
                retry_after = time.monotonic() + (
                    _MUMU_STOP_EXIT_WINDOW
                    if accepted
                    else _MUMU_STOP_RETRY_WINDOW
                )
        now = time.monotonic()
        remaining = deadline - now
        if running:
            if remaining <= 0:
                continue
            sleep_for = min(_MUMU_EXIT_POLL_INTERVAL, remaining)
            if retry_after is not None and retry_after > now:
                sleep_for = min(sleep_for, retry_after - now)
            if sleep_for > 0:
                time.sleep(sleep_for)
        elif offline_since is not None:
            settle_left = _MUMU_EXIT_SETTLE_SECONDS - (now - offline_since)
            if settle_left > 0:
                time.sleep(min(_MUMU_EXIT_POLL_INTERVAL, settle_left))


def _mumu_final_state(
    report: _Report,
    label: str,
    instance: Any,
    family: str,
    number: int,
    expected_running: bool,
) -> bool:
    """Record the final running state and fail when it differs from expectation."""
    started = time.monotonic()
    try:
        running, detail = _mumu_running_probe(instance, family, number)
    except Exception:
        report.fail(f"{label}: final state", traceback.format_exc())
        return False
    text = (
        f"running={running} expected={expected_running} "
        f"probe_elapsed={time.monotonic() - started:.2f}s {detail}"
    )
    if running != expected_running:
        report.fail(f"{label}: final state", text)
        return False
    report.info(f"{label}: final state", text)
    return True


def _lifecycle_mumu(
    report: _Report,
    family: str,
    number: int,
    timeout: float,
    startup_settle: float = _MUMU_STARTUP_SETTLE_SECONDS,
) -> None:
    from .windows import mumu

    label = f"mumu lifecycle {family}#{number}"
    try:
        instance = mumu.MuMuInstance(family, number)
    except Exception:
        report.fail(f"{label}: construct", traceback.format_exc())
        return
    if not instance.available:
        report.skip(f"{label}: installation", "MuMuInstance.available is False")
        return
    try:
        budget = float(timeout)
    except (TypeError, ValueError):
        budget = 0.0
    if not budget > 0:
        report.fail(
            f"{label}: timeout",
            f"invalid --timeout {timeout!r}; expected a positive number of seconds",
        )
        return
    try:
        settle_seconds = max(0.0, float(startup_settle))
    except (TypeError, ValueError):
        settle_seconds = _MUMU_STARTUP_SETTLE_SECONDS
    if settle_seconds != settle_seconds:
        settle_seconds = _MUMU_STARTUP_SETTLE_SECONDS
    deadline = time.monotonic() + budget
    report.info(
        f"{label}: lifecycle plan",
        f"budget={budget:.1f}s startup_settle_fallback={settle_seconds:.1f}s "
        f"exit_settle={_MUMU_EXIT_SETTLE_SECONDS:.1f}s "
        f"major_version={getattr(instance, 'major_version', None)!r}",
    )

    manager_ok, manager = _lifecycle_invoke(
        report,
        f"{label}: manager_path",
        lambda: instance.manager_path,
        require_value=True,
    )
    if not manager_ok:
        report.skip(
            f"{label}: lifecycle", "manager path unavailable; aborting lifecycle phase"
        )
        return
    if not _check_path(report, f"{label}: manager_path exists", manager, "FAIL"):
        report.skip(
            f"{label}: lifecycle",
            "manager path does not exist; aborting lifecycle phase",
        )
        return

    probe_started = time.monotonic()
    try:
        before, before_detail = _mumu_running_probe(instance, family, number)
    except Exception:
        report.fail(f"{label}: initial running state", traceback.format_exc())
        return
    report.info(
        f"{label}: initial running",
        f"{before} (probe_elapsed={time.monotonic() - probe_started:.2f}s; "
        f"{before_detail})",
    )

    if before:
        if not _mumu_stop_until_exited(
            report, label, instance, family, number, deadline, budget
        ):
            return
        if not _mumu_start_and_wait_running(
            report, label, instance, family, number, deadline, budget
        ):
            return
        if not _mumu_wait_ready(
            report,
            label,
            instance,
            family,
            number,
            deadline,
            budget,
            settle_seconds,
        ):
            return
        expected = _expected_adb_address(
            report, f"{label}: expected ADB address", instance.adb_address
        )
        _autosearch_probe(report, f"{label}: autosearch()", expected)
        _mumu_final_state(report, label, instance, family, number, True)
        return

    if not _mumu_start_and_wait_running(
        report, label, instance, family, number, deadline, budget
    ):
        return
    if not _mumu_wait_ready(
        report,
        label,
        instance,
        family,
        number,
        deadline,
        budget,
        settle_seconds,
    ):
        return
    expected = _expected_adb_address(
        report, f"{label}: expected ADB address", instance.adb_address
    )
    _autosearch_probe(report, f"{label}: autosearch()", expected)
    if not _mumu_stop_until_exited(
        report, label, instance, family, number, deadline, budget
    ):
        return
    _mumu_final_state(report, label, instance, family, number, False)


def _lifecycle_bluestacks(
    report: _Report, region: str, display_name: Optional[str], timeout: float
) -> None:
    from .windows import bluestacks

    label = f"bluestacks lifecycle region={region or 'intl'} display_name={display_name!r}"
    before = _call(
        report,
        f"{label}: get_launch_status before",
        lambda: bluestacks.get_launch_status(display_name, region),
        "WARN",
    )
    running_before = before == "start_finished"
    report.info(f"{label}: initial running", running_before)

    if running_before:
        stopped, _ = _lifecycle_invoke(
            report,
            f"{label}: stop_instance()",
            lambda: bluestacks.stop_instance(display_name, region),
            require_value=True,
        )
        if not stopped:
            report.skip(f"{label}: restart", "stop_instance() was not accepted")
            return
        if not _wait_until(
            lambda: bluestacks.get_launch_status(display_name, region) != "start_finished",
            timeout,
        ):
            report.fail(f"{label}: stopped state", f"instance still running after {timeout}s")
            return
        report.ok(f"{label}: stopped", f"instance not running after {timeout}s")
        started, _ = _lifecycle_invoke(
            report,
            f"{label}: start_instance()",
            lambda: bluestacks.start_instance(display_name, region),
            require_value=True,
        )
        if not started:
            report.skip(f"{label}: running state check", "start_instance() failed")
            return
        if not _wait_until(
            lambda: bluestacks.get_launch_status(display_name, region) == "start_finished",
            timeout,
        ):
            report.fail(f"{label}: running state", f"instance not running after {timeout}s")
            return
        report.ok(f"{label}: restarted", f"instance running after {timeout}s")
        expected = _expected_adb_address(
            report,
            f"{label}: expected ADB address",
            lambda: bluestacks.get_adb_address(display_name, region),
        )
        _autosearch_probe(report, f"{label}: autosearch()", expected)
    else:
        started, _ = _lifecycle_invoke(
            report,
            f"{label}: start_instance()",
            lambda: bluestacks.start_instance(display_name, region),
            require_value=True,
        )
        if not started:
            report.skip(f"{label}: running state check", "start_instance() failed")
            return
        if not _wait_until(
            lambda: bluestacks.get_launch_status(display_name, region) == "start_finished",
            timeout,
        ):
            report.fail(f"{label}: running state", f"instance not running after {timeout}s")
            return
        report.ok(f"{label}: running", f"instance running after {timeout}s")
        expected = _expected_adb_address(
            report,
            f"{label}: expected ADB address",
            lambda: bluestacks.get_adb_address(display_name, region),
        )
        _autosearch_probe(report, f"{label}: autosearch()", expected)
        stopped, _ = _lifecycle_invoke(
            report,
            f"{label}: stop_instance()",
            lambda: bluestacks.stop_instance(display_name, region),
            require_value=True,
        )
        if not stopped:
            report.skip(f"{label}: stopped state check", "stop_instance() was not accepted")
            return
        if not _wait_until(
            lambda: bluestacks.get_launch_status(display_name, region) != "start_finished",
            timeout,
        ):
            report.fail(f"{label}: stopped state", f"instance still running after {timeout}s")
            return
        report.ok(f"{label}: stopped", f"instance not running after {timeout}s")


def _ldplayer_is_running(index: int, version: str) -> bool:
    from .windows import ldplayer

    return any(
        entry.index == index and entry.version == version
        for entry in ldplayer.scan_running(version)
    )


# LDPlayer lifecycle timing. All waits share the --timeout budget.
# Reference low-performance device (Celeron N4020 + eMMC) boots in ~90s, so the
# default --timeout of 120s keeps ~30s margin for quit/exit confirmation. The
# probe-unavailable fallback settle matches that 90s boot baseline.
_LDP_POLL_INTERVAL = 0.5
_LDP_READY_POLL_INTERVAL = 2.0
_LDP_READY_PROBE_TIMEOUT = 10.0
_LDP_STARTUP_SETTLE_SECONDS = 90.0
_LDP_STOP_RETRY_WINDOW = 1.0
_LDP_STOP_EXIT_WINDOW = 10.0
_LDP_START_COMMAND_TIMEOUT = 30.0
_LDP_STOP_COMMAND_TIMEOUT_FLOOR = 30.0


def _ldplayer_boot_completed(
    installation: Any, index: int, timeout: float
) -> Tuple[Optional[bool], str]:
    """Probe sys.boot_completed through ldconsole's adb bridge.

    Returns True when the guest reports boot completion ("1"), False when the
    probe ran but the guest is not ready yet, and None when the probe could not
    produce a usable answer (timeout, unsupported command, or unknown output).
    """
    from .windows.common import process as process_tools

    manager_path = getattr(installation, "manager_path", None)
    if not isinstance(manager_path, str) or not manager_path or timeout <= 0:
        return None, "no manager path or probe time"
    try:
        result = process_tools.run_process(
            [
                manager_path,
                "adb",
                "--index",
                str(index),
                "--command",
                "shell getprop sys.boot_completed",
            ],
            timeout,
        )
    except Exception:
        result = None
    if result is None:
        return None, "ldconsole adb timed out or could not start"
    stdout = str(getattr(result, "stdout", "") or "").strip()
    stderr = str(getattr(result, "stderr", "") or "").strip()
    returncode = getattr(result, "returncode", None)
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    detail = f"rc={returncode} stdout={stdout[:80]!r} stderr={stderr[:80]!r}"
    if returncode != 0:
        return None, detail
    if "1" in lines:
        return True, detail
    if not lines or "0" in lines:
        return False, detail
    return None, detail


def _ldplayer_wait_ready(
    report: _Report,
    label: str,
    installation: Any,
    index: int,
    version: str,
    deadline: float,
    budget: float,
    settle_seconds: float,
) -> bool:
    """Wait until the started instance is really ready before the first quit.

    The primary signal is sys.boot_completed == 1. When no probe gives a usable
    answer, the configurable startup settle (continuous observed running state)
    is the explicit fallback and is called out in the report.
    """
    started = time.monotonic()
    probes = 0
    probe_usable = False
    while True:
        try:
            running = _ldplayer_is_running(index, version)
        except Exception:
            report.fail(f"{label}: ready state probe", traceback.format_exc())
            return False
        running_for = time.monotonic() - started
        if not running:
            report.fail(
                f"{label}: ready state",
                f"instance exited before boot readiness after {running_for:.2f}s",
            )
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            report.fail(
                f"{label}: ready state",
                f"boot readiness not confirmed within the {budget:.1f}s lifecycle "
                f"budget after {running_for:.2f}s of running",
            )
            return False
        probes += 1
        probe_started = time.monotonic()
        try:
            status, detail = _ldplayer_boot_completed(
                installation, index, min(remaining, _LDP_READY_PROBE_TIMEOUT)
            )
        except Exception:
            status = None
            detail = "probe raised " + traceback.format_exc(limit=1).strip()
        probe_elapsed = time.monotonic() - probe_started
        running_for = time.monotonic() - started
        report.info(
            f"{label}: ready probe {probes}",
            f"boot_completed={status} probe_elapsed={probe_elapsed:.2f}s "
            f"running_for={running_for:.2f}s detail={detail}",
        )
        if status is True:
            report.ok(
                f"{label}: ready",
                f"boot completed after {running_for:.2f}s of running "
                f"({probes} probe(s), sys.boot_completed)",
            )
            return True
        if status is False:
            probe_usable = True
        elif not probe_usable and running_for >= settle_seconds:
            report.warn(
                f"{label}: ready fallback",
                f"boot-completion probe unavailable ({detail}); startup settle "
                f"{settle_seconds:.2f}s of observed running reached at "
                f"{running_for:.2f}s",
            )
            report.ok(
                f"{label}: ready",
                f"startup settle fallback after {running_for:.2f}s of running "
                f"({probes} probe(s))",
            )
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            continue
        time.sleep(min(_LDP_READY_POLL_INTERVAL, remaining))


def _ldplayer_start_and_wait_running(
    report: _Report,
    label: str,
    index: int,
    version: str,
    deadline: float,
    budget: float,
) -> bool:
    """Start once, fail fast when launch fails, then poll for the process."""
    from .windows import ldplayer

    remaining = max(0.0, deadline - time.monotonic())
    if remaining <= 0:
        report.fail(
            f"{label}: start()",
            f"lifecycle budget {budget:.1f}s exhausted before start()",
        )
        return False
    command_timeout = min(remaining, _LDP_START_COMMAND_TIMEOUT)
    started = time.monotonic()
    try:
        value = ldplayer.start(index, version, timeout=command_timeout)
    except Exception:
        report.fail(
            f"{label}: start()",
            f"raised after {time.monotonic() - started:.2f}s\n"
            + traceback.format_exc(),
        )
        return False
    elapsed = time.monotonic() - started
    if not value:
        report.fail(
            f"{label}: start()",
            f"returned {value!r} after {elapsed:.2f}s "
            f"(command_timeout={command_timeout:.2f}s)",
        )
        return False
    report.ok(
        f"{label}: start()",
        f"value={value!r} elapsed={elapsed:.2f}s "
        f"command_timeout={command_timeout:.2f}s",
    )
    wait_started = time.monotonic()
    remaining = max(0.0, deadline - wait_started)
    running = _wait_until(
        lambda: _ldplayer_is_running(index, version),
        remaining,
        _LDP_POLL_INTERVAL,
    )
    wait_elapsed = time.monotonic() - wait_started
    if not running:
        report.fail(
            f"{label}: running state",
            f"instance not running after {wait_elapsed:.2f}s of polling; "
            f"{budget:.1f}s lifecycle budget exhausted",
        )
        return False
    report.ok(
        f"{label}: running",
        f"instance running detected after {wait_elapsed:.2f}s",
    )
    return True


def _ldplayer_stop_until_exited(
    report: _Report,
    label: str,
    index: int,
    version: str,
    deadline: float,
    budget: float,
) -> bool:
    """Retry ldconsole quit and confirm the process exits within the budget."""
    from .windows import ldplayer

    started = time.monotonic()
    attempts = 0
    while True:
        try:
            running = _ldplayer_is_running(index, version)
        except Exception:
            report.fail(f"{label}: stop state probe", traceback.format_exc())
            return False
        if not running:
            report.ok(
                f"{label}: stopped",
                f"instance exited after {time.monotonic() - started:.2f}s "
                f"({attempts} quit attempt(s))",
            )
            return True
        remaining = max(0.0, deadline - time.monotonic())
        if remaining <= 0:
            report.fail(
                f"{label}: stopped state",
                f"instance still running after {time.monotonic() - started:.2f}s "
                f"of stop attempts ({attempts} quit attempt(s)); "
                f"{budget:.1f}s lifecycle budget exhausted",
            )
            return False
        attempts += 1
        command_timeout = min(
            remaining,
            max(_LDP_STOP_COMMAND_TIMEOUT_FLOOR, budget * 0.5),
        )
        attempt_started = time.monotonic()
        try:
            accepted = ldplayer.stop(index, version, timeout=command_timeout)
        except Exception:
            report.fail(
                f"{label}: stop() attempt {attempts}",
                f"raised after {time.monotonic() - attempt_started:.2f}s\n"
                + traceback.format_exc(),
            )
            return False
        attempt_elapsed = time.monotonic() - attempt_started
        report.record(
            "INFO" if accepted else "WARN",
            f"{label}: stop() attempt {attempts}",
            f"accepted={accepted} elapsed={attempt_elapsed:.2f}s "
            f"command_timeout={command_timeout:.2f}s",
        )
        window = min(
            _LDP_STOP_EXIT_WINDOW if accepted else _LDP_STOP_RETRY_WINDOW,
            max(0.0, deadline - time.monotonic()),
        )
        if window <= 0:
            continue
        wait_started = time.monotonic()
        if _wait_until(
            lambda: not _ldplayer_is_running(index, version),
            window,
            _LDP_POLL_INTERVAL,
        ):
            report.ok(
                f"{label}: stopped",
                f"instance exited after {time.monotonic() - started:.2f}s "
                f"({attempts} quit attempt(s), "
                f"exit poll={time.monotonic() - wait_started:.2f}s)",
            )
            return True
        report.info(
            f"{label}: exit wait after stop() attempt {attempts}",
            f"instance still running after {time.monotonic() - wait_started:.2f}s "
            f"of exit polling; will retry quit",
        )


def _ldplayer_final_state(
    report: _Report,
    label: str,
    index: int,
    version: str,
    expected_running: bool,
) -> bool:
    """Record the final running state and fail when it differs from expectation."""
    started = time.monotonic()
    try:
        running = _ldplayer_is_running(index, version)
    except Exception:
        report.fail(f"{label}: final state", traceback.format_exc())
        return False
    detail = (
        f"running={running} expected={expected_running} "
        f"probe_elapsed={time.monotonic() - started:.2f}s"
    )
    if running != expected_running:
        report.fail(f"{label}: final state", detail)
        return False
    report.info(f"{label}: final state", detail)
    return True


def _lifecycle_ldplayer(
    report: _Report,
    index: int,
    timeout: float,
    version: Optional[str] = None,
    startup_settle: float = _LDP_STARTUP_SETTLE_SECONDS,
) -> None:
    from .windows import ldplayer

    label = f"ldplayer lifecycle#{index}"
    try:
        installations = list(ldplayer.detect_installations())
    except Exception:
        report.fail(f"{label}: detect_installations()", traceback.format_exc())
        return
    detected_versions = [item.version for item in installations]
    report.info(f"{label}: detected versions", _format(detected_versions))
    if version is not None:
        installation = next(
            (item for item in installations if item.version == version), None
        )
        if installation is None:
            report.skip(
                f"{label}: installation",
                f"LDPlayer {version} is not registered "
                f"(detected: {', '.join(detected_versions) or 'none'})",
            )
            return
    elif not installations:
        report.skip(f"{label}: installation", "no LDPlayer installation detected")
        return
    elif len(installations) > 1:
        choices = " or ".join(
            f"--ldplayer-version {item.version}" for item in installations
        )
        report.fail(
            f"{label}: version selection",
            f"multiple LDPlayer versions detected ({', '.join(detected_versions)}); "
            f"pass {choices} to select one; skipping lifecycle",
        )
        return
    else:
        installation = installations[0]
        version = installation.version
    label = f"ldplayer lifecycle#{index} version={version}"
    report.info(f"{label}: installation", _format(installation))

    try:
        budget = float(timeout)
    except (TypeError, ValueError):
        budget = 0.0
    if not budget > 0:
        report.fail(
            f"{label}: timeout",
            f"invalid --timeout {timeout!r}; expected a positive number of seconds",
        )
        return
    try:
        settle_seconds = max(0.0, float(startup_settle))
    except (TypeError, ValueError):
        settle_seconds = _LDP_STARTUP_SETTLE_SECONDS
    if settle_seconds != settle_seconds:
        settle_seconds = _LDP_STARTUP_SETTLE_SECONDS
    deadline = time.monotonic() + budget
    report.info(
        f"{label}: lifecycle plan",
        f"budget={budget:.1f}s startup_settle_fallback={settle_seconds:.1f}s",
    )

    manager_ok, manager = _lifecycle_invoke(
        report,
        f"{label}: get_manager_path()",
        lambda: ldplayer.get_manager_path(version),
        require_value=True,
    )
    if not manager_ok:
        report.skip(
            f"{label}: lifecycle", "manager path unavailable; aborting lifecycle phase"
        )
        return
    if not _check_path(report, f"{label}: manager_path exists", manager, "FAIL"):
        report.skip(
            f"{label}: lifecycle",
            "manager path does not exist; aborting lifecycle phase",
        )
        return

    probe_started = time.monotonic()
    try:
        before = _ldplayer_is_running(index, version)
    except Exception:
        report.fail(f"{label}: initial running state", traceback.format_exc())
        return
    report.info(
        f"{label}: initial running",
        f"{before} (probe_elapsed={time.monotonic() - probe_started:.2f}s)",
    )

    if before:
        if not _ldplayer_stop_until_exited(
            report, label, index, version, deadline, budget
        ):
            return
        if not _ldplayer_start_and_wait_running(
            report, label, index, version, deadline, budget
        ):
            return
        if not _ldplayer_wait_ready(
            report,
            label,
            installation,
            index,
            version,
            deadline,
            budget,
            settle_seconds,
        ):
            return
        expected = _expected_adb_address(
            report,
            f"{label}: expected ADB address",
            lambda: ldplayer.adb_address(index),
        )
        _autosearch_probe(report, f"{label}: autosearch()", expected)
        _ldplayer_final_state(report, label, index, version, True)
        return

    if not _ldplayer_start_and_wait_running(
        report, label, index, version, deadline, budget
    ):
        return
    if not _ldplayer_wait_ready(
        report,
        label,
        installation,
        index,
        version,
        deadline,
        budget,
        settle_seconds,
    ):
        return
    expected = _expected_adb_address(
        report,
        f"{label}: expected ADB address",
        lambda: ldplayer.adb_address(index),
    )
    _autosearch_probe(report, f"{label}: autosearch()", expected)
    if not _ldplayer_stop_until_exited(report, label, index, version, deadline, budget):
        return
    _ldplayer_final_state(report, label, index, version, False)


def _run_lifecycle(
    report: _Report,
    target: str,
    instance: Optional[str],
    timeout: float,
    ldplayer_version: Optional[str] = None,
    ldplayer_startup_settle: float = _LDP_STARTUP_SETTLE_SECONDS,
    mumu_startup_settle: float = _MUMU_STARTUP_SETTLE_SECONDS,
) -> None:
    report.section(f"Lifecycle test: {target} instance={instance!r}")
    try:
        if target in ("mumu", "mumu_global"):
            number = int(instance) if instance is not None else 0
            _lifecycle_mumu(report, target, number, timeout, mumu_startup_settle)
        elif target in ("bluestacks", "bluestacks_nxt_cn"):
            region = "cn" if target == "bluestacks_nxt_cn" else ""
            display_name = None if instance is None else str(instance)
            _lifecycle_bluestacks(report, region, display_name, timeout)
        elif target == "ldplayer":
            index = int(instance) if instance is not None else 0
            _lifecycle_ldplayer(
                report,
                index,
                timeout,
                ldplayer_version,
                ldplayer_startup_settle,
            )
    except Exception:
        report.fail("lifecycle test", traceback.format_exc())


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.device.emulator_manager",
        description="Run read-only real-machine diagnostics for the Windows emulator packages.",
    )
    parser.add_argument(
        "--log",
        default="direct_run.log",
        help="Report path; default: ./direct_run.log",
    )
    parser.add_argument(
        "--lifecycle",
        action="append",
        choices=(
            "mumu",
            "mumu_global",
            "bluestacks",
            "bluestacks_nxt_cn",
            "ldplayer",
        ),
        default=None,
        help=(
            "After read-only checks, exercise stop/start for this provider target. "
            "May be passed more than once to test several targets in one run."
        ),
    )
    parser.add_argument(
        "--instance",
        default=None,
        help="Lifecycle target: integer index for MuMu/LDPlayer, display name for BlueStacks.",
    )
    parser.add_argument(
        "--ldplayer-version",
        choices=("14", "9"),
        default=None,
        help=(
            "LDPlayer version for --lifecycle ldplayer (14 or 9). Required when both "
            "versions are registered; without it a multi-version registration is "
            "reported as an error and the LDPlayer lifecycle phase is skipped."
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help=(
            "Seconds budget for lifecycle waits; the LDPlayer and MuMu lifecycles "
            "use it as the total budget for start/ready/stop/restart retries "
            "(default: 120; N4020+eMMC baseline ~90s)."
        ),
    )
    parser.add_argument(
        "--ldplayer-startup-settle",
        type=float,
        default=_LDP_STARTUP_SETTLE_SECONDS,
        help=(
            "Fallback seconds an LDPlayer instance must be observed continuously "
            "running when sys.boot_completed cannot be probed; used as stop "
            f"readiness before the first quit (default: {_LDP_STARTUP_SETTLE_SECONDS:g})."
        ),
    )
    parser.add_argument(
        "--mumu-startup-settle",
        type=float,
        default=_MUMU_STARTUP_SETTLE_SECONDS,
        help=(
            "Fallback seconds a MuMu instance must be observed continuously "
            "running when Manager info has no usable boot-state fields "
            "(is_android_started/is_process_started/player_state); used as stop "
            f"readiness before the first shutdown (default: {_MUMU_STARTUP_SETTLE_SECONDS:g})."
        ),
    )
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    log_path = Path(args.log).expanduser()
    report = _Report(log_path)
    try:
        report.section("Emulator manager direct run")
        report.info("timestamp", datetime.now().astimezone().isoformat())
        report.info("platform", platform.platform())
        report.info("python", sys.version)
        report.info("cwd", os.getcwd())
        report.info("log", str(log_path.resolve()))
        report.info(
            "mode",
            (
                "lifecycle test enabled: " + ", ".join(args.lifecycle)
                if args.lifecycle
                else "read-only (no start/stop operations)"
            ),
        )

        if platform.system() != "Windows":
            report.skip("Windows emulator packages", f"unsupported platform: {platform.system()}")
        else:
            _check_mumu(report)
            _check_bluestacks(report)
            _check_ldplayer(report)
            _check_nox(report)
            _check_xiaoyao(report)
            _check_wsa(report)
            _check_autosearch(report)
            if args.lifecycle:
                for target in args.lifecycle:
                    _run_lifecycle(
                        report,
                        target,
                        args.instance,
                        args.timeout,
                        args.ldplayer_version,
                        args.ldplayer_startup_settle,
                        args.mumu_startup_settle,
                    )

        report.section("SUMMARY")
        report.info("counts", _format(report.counts))
    finally:
        report.close()
    return 1 if report.counts.get("FAIL", 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
