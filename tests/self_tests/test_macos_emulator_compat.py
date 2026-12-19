from __future__ import annotations

import io
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core import notification as notification_module
from core.device import emulator_lifecycle
from core.device.emulator_manager import (
    auto_scan_simulator,
    bluestacks_module,
    process_api,
    start_simulator,
    stop_simulator,
)


def _create_fake_app_bundle(root: Path, bundle_name: str, executable_name: str, with_plist: bool = True) -> tuple[Path, Path]:
    app_dir = root / f"{bundle_name}.app"
    macos_dir = app_dir / "Contents" / "MacOS"
    macos_dir.mkdir(parents=True, exist_ok=True)
    exe_path = macos_dir / executable_name
    exe_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    exe_path.chmod(0o755)
    if with_plist:
        plist_path = app_dir / "Contents" / "Info.plist"
        with open(plist_path, "wb") as fp:
            plistlib.dump({"CFBundleExecutable": executable_name}, fp)
    return app_dir, exe_path


class AutoScanSimulatorTests(unittest.TestCase):
    def test_auto_search_returns_empty_list_never_none_when_nothing_found(self) -> None:
        with patch.object(auto_scan_simulator, "auto_scan_simulators", return_value=([], [])), patch.object(
            auto_scan_simulator, "_list_adbutils_serials", return_value=[]
        ):
            result = auto_scan_simulator.auto_search_adb_address()
            self.assertIsInstance(result, list)
            self.assertEqual(result, [])

    def test_auto_search_falls_back_to_adbutils_online_devices(self) -> None:
        fake_devices = [
            SimpleNamespace(serial="127.0.0.1:16384", state="device"),
            SimpleNamespace(serial="127.0.0.1:16384", state="device"),
            SimpleNamespace(serial="127.0.0.1:5555", state="offline"),
            SimpleNamespace(serial="emulator-5554", state="device"),
            SimpleNamespace(serial="usb-unauth", state="unauthorized"),
        ]
        fake_adb = SimpleNamespace(list=MagicMock(return_value=fake_devices))
        with patch.object(auto_scan_simulator, "auto_scan_simulators", return_value=([], [])), patch.dict(
            sys.modules, {"adbutils": SimpleNamespace(adb=fake_adb)}
        ):
            result = auto_scan_simulator.auto_search_adb_address()
            self.assertEqual(result, ["127.0.0.1:16384", "emulator-5554"])

    def test_list_adbutils_serials_handles_missing_adb_gracefully(self) -> None:
        fake_adb = SimpleNamespace(list=MagicMock(side_effect=RuntimeError("No adb exe could be found")))
        with patch.dict(sys.modules, {"adbutils": SimpleNamespace(adb=fake_adb)}):
            self.assertEqual(auto_scan_simulator._list_adbutils_serials(), [])

    def test_auto_scan_simulators_tolerates_none_process_name(self) -> None:
        procs = [{"pid": 1, "name": None}, {"pid": 2, "name": "python3"}]
        with patch.object(auto_scan_simulator, "get_running_processes", return_value=procs):
            self.assertEqual(auto_scan_simulator.auto_scan_simulators(pid_detect=True), ([], []))


class EmulatorLifecycleTests(unittest.TestCase):
    def test_extract_executable_name_supports_windows_macos_and_posix(self) -> None:
        self.assertEqual(
            emulator_lifecycle.extract_executable_name(r"C:\Program Files\MuMu\MuMuPlayer.exe"),
            "MuMuPlayer.exe",
        )
        self.assertEqual(
            emulator_lifecycle.extract_executable_name(r'"C:\Program Files\MuMu\MuMuPlayer.exe" -v 0'),
            "MuMuPlayer.exe",
        )
        self.assertEqual(
            emulator_lifecycle.extract_executable_name(r"C:\Users\me\Desktop\MuMu.lnk"),
            "MuMu.lnk",
        )
        self.assertEqual(
            emulator_lifecycle.extract_executable_name("/Applications/NonExistentMuMu.app"),
            "NonExistentMuMu",
        )
        self.assertEqual(
            emulator_lifecycle.extract_executable_name("/Applications/NonExistentMuMu.app/"),
            "NonExistentMuMu",
        )
        self.assertEqual(
            emulator_lifecycle.extract_executable_name("/Applications/MuMuPlayer.app/Contents/MacOS/MuMuPlayer"),
            "MuMuPlayer",
        )
        self.assertEqual(
            emulator_lifecycle.extract_executable_name("/usr/local/bin/emulator --avd test"),
            "emulator",
        )
        self.assertEqual(emulator_lifecycle.extract_executable_name("   "), "")

        with tempfile.TemporaryDirectory() as tmp:
            app_dir, _ = _create_fake_app_bundle(Path(tmp), "My Custom App", "custom-bin", with_plist=True)
            self.assertEqual(emulator_lifecycle.extract_executable_name(str(app_dir)), "custom-bin")
            self.assertEqual(emulator_lifecycle.extract_executable_name(f'"{app_dir}"'), "custom-bin")

    def test_is_process_running_returns_false_for_empty_name(self) -> None:
        self.assertFalse(emulator_lifecycle.is_process_running(""))

    def test_shutdown_host_uses_osascript_on_darwin(self) -> None:
        baas = SimpleNamespace(logger=MagicMock())
        with patch.object(emulator_lifecycle.sys, "platform", "darwin"), patch.object(
            emulator_lifecycle.subprocess, "run"
        ) as run_mock, patch.object(emulator_lifecycle, "toast") as toast_mock:
            emulator_lifecycle.shutdown_host(baas)
        run_mock.assert_called_once_with(
            ["osascript", "-e", 'tell application "System Events" to shut down'],
            check=True,
        )
        toast_mock.assert_not_called()
        baas.logger.error.assert_not_called()

    def test_shutdown_host_uses_posix_shutdown_on_linux(self) -> None:
        baas = SimpleNamespace(logger=MagicMock())
        with patch.object(emulator_lifecycle.sys, "platform", "linux"), patch.object(
            emulator_lifecycle.subprocess, "run"
        ) as run_mock, patch.object(emulator_lifecycle, "toast") as toast_mock:
            emulator_lifecycle.shutdown_host(baas)
        run_mock.assert_called_once_with(["shutdown", "-h", "+1"], check=True)
        toast_mock.assert_not_called()

    def test_shutdown_host_preserves_windows_cancel_flow(self) -> None:
        baas = SimpleNamespace(logger=MagicMock())
        with patch.object(emulator_lifecycle.sys, "platform", "win32"), patch.object(
            emulator_lifecycle.subprocess, "run"
        ) as run_mock, patch.object(
            emulator_lifecycle, "toast", return_value={"arguments": "http:Cancel", "user_input": {}}
        ) as toast_mock:
            emulator_lifecycle.shutdown_host(baas)
        self.assertEqual(run_mock.call_count, 2)
        self.assertEqual(run_mock.call_args_list[0].args[0], ["shutdown", "-s", "-t", "60"])
        self.assertEqual(run_mock.call_args_list[1].args[0], ["shutdown", "-a"])
        toast_mock.assert_called_once()

    def test_shutdown_host_logs_error_when_command_fails(self) -> None:
        baas = SimpleNamespace(logger=MagicMock())
        with patch.object(emulator_lifecycle.sys, "platform", "darwin"), patch.object(
            emulator_lifecycle.subprocess,
            "run",
            side_effect=subprocess.CalledProcessError(1, ["osascript"]),
        ):
            emulator_lifecycle.shutdown_host(baas)
        baas.logger.error.assert_called_once()


class ProcessApiTests(unittest.TestCase):
    def test_start_launches_macos_app_bundle_with_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir, _ = _create_fake_app_bundle(Path(tmp), "MuMuPlayer", "MuMuPlayer")
            with patch.object(process_api.sys, "platform", "darwin"), patch.object(
                process_api.subprocess, "Popen"
            ) as popen_mock:
                process_api.start(str(app_dir) + "/")
            popen_mock.assert_called_once_with(["open", "-a", os.path.normpath(str(app_dir))])

    def test_start_uses_shell_false_and_no_empty_arg_on_posix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "dir with space" / "my emulator"
            exe.parent.mkdir(parents=True)
            exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            exe.chmod(0o755)
            with patch.object(process_api.sys, "platform", "darwin"), patch.object(
                process_api.subprocess, "Popen"
            ) as popen_mock:
                process_api.start(str(exe))
            popen_mock.assert_called_once_with([str(exe)], shell=False, cwd=str(exe.parent))

            with patch.object(process_api.sys, "platform", "win32"), patch.object(
                process_api.subprocess, "Popen"
            ) as popen_mock:
                process_api.start(str(exe))
            popen_mock.assert_called_once_with([str(exe)], shell=True, cwd=str(exe.parent))

    def test_is_running_and_terminate_work_on_macos_without_pythoncom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir, exe_path = _create_fake_app_bundle(Path(tmp), "MuMuPlayer", "MuMuPlayer")
            fake_proc_entry = SimpleNamespace(
                info={
                    "pid": 4242,
                    "name": "MuMuPlayer",
                    "exe": str(exe_path),
                    "cmdline": [str(exe_path)],
                }
            )
            fake_process = MagicMock()
            with patch.object(process_api.sys, "platform", "darwin"), patch.dict(
                sys.modules, {"pythoncom": None}
            ), patch.object(
                process_api.psutil, "process_iter", return_value=[fake_proc_entry]
            ), patch.object(
                process_api.psutil, "Process", return_value=fake_process
            ) as proc_cls:
                found = process_api.is_running(str(app_dir))
                self.assertIs(found, fake_process)
                proc_cls.assert_called_with(4242)

                self.assertTrue(process_api.terminate(str(app_dir)))
                fake_process.terminate.assert_called_once()

    def test_is_running_matches_direct_posix_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "emulator"
            exe.write_text("", encoding="utf-8")
            fake_proc_entry = SimpleNamespace(
                info={
                    "pid": 9001,
                    "name": "emulator",
                    "exe": str(exe),
                    "cmdline": [str(exe), "--headless"],
                }
            )
            fake_process = MagicMock()
            with patch.object(process_api.sys, "platform", "linux"), patch.dict(
                sys.modules, {"pythoncom": None}
            ), patch.object(
                process_api.psutil, "process_iter", return_value=[fake_proc_entry]
            ), patch.object(
                process_api.psutil, "Process", return_value=fake_process
            ):
                self.assertIs(process_api.is_running(str(exe)), fake_process)


class NotificationTests(unittest.TestCase):
    def test_toast_returns_none_safely_when_win11toast_unavailable(self) -> None:
        buf = io.StringIO()
        with patch.object(notification_module, "_toast", None), redirect_stdout(buf):
            result = notification_module.toast(title="BAAS", body="Done", button="Cancel", duration="long")
        self.assertIsNone(result)
        self.assertIn("BAAS: Done", buf.getvalue())

    def test_get_root_path_terminates_without_window_py(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_file = os.path.join(tmp, "core", "notification.py")
            with patch.object(notification_module, "__file__", fake_file), patch.object(
                notification_module.os.path, "isfile", return_value=False
            ):
                root = notification_module.get_root_path()
            self.assertEqual(root, os.path.abspath(tmp))

    def test_get_root_path_finds_repo_root_with_window_py(self) -> None:
        root = notification_module.get_root_path()
        self.assertTrue(os.path.isfile(os.path.join(root, "window.py")))


class WinregGuardTests(unittest.TestCase):
    def test_bluestacks_module_handles_missing_winreg(self) -> None:
        with patch.dict(sys.modules, {"winreg": None}):
            self.assertIsNone(bluestacks_module.read_registry_key(""))
            self.assertIsNone(bluestacks_module.read_registry_key("cn"))
            self.assertIsNone(bluestacks_module.find_display_name("BlueStacks", None))
            self.assertIsNone(bluestacks_module.get_bluestacks_nxt_adb_port_id("Pie64"))
            self.assertIsNone(bluestacks_module.return_bluestacks_type(12345))

    def test_start_and_stop_simulator_handle_missing_winreg_without_spawning(self) -> None:
        with patch.dict(sys.modules, {"winreg": None}), patch.object(
            start_simulator.subprocess, "Popen"
        ) as popen_mock, patch.object(
            stop_simulator, "get_pid_by_cmdline"
        ) as pid_mock:
            self.assertIsNone(start_simulator.start_simulator_classic("bluestacks_nxt"))
            self.assertEqual(
                start_simulator.start_simulator_classic("bluestacks_nxt_cn", return_status=True),
                ["not_launched", None],
            )
            stop_simulator.stop_simulator_classic("bluestacks_nxt")
            stop_simulator.stop_simulator_classic("bluestacks_nxt_cn")

        popen_mock.assert_not_called()
        pid_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
