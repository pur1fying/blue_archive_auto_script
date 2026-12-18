from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.device import adb_path as adb_path_module
from core.device.adb_path import ensure_adb_path, get_macos_adb_candidates


class MacOsAdbPathTests(unittest.TestCase):
    def _make_executable(self, path: Path) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path.chmod(0o755)
        return str(path)

    def test_preserves_explicit_adbutils_adb_path(self) -> None:
        custom = "/custom/user/adb"
        with patch.object(adb_path_module.sys, "platform", "darwin"), patch.dict(
            os.environ, {"ADBUTILS_ADB_PATH": custom, "PATH": "/usr/bin:/bin"}, clear=True
        ), patch.object(adb_path_module, "get_macos_adb_candidates") as candidates_mock:
            result = ensure_adb_path()
            self.assertEqual(result, custom)
            self.assertEqual(os.environ.get("ADBUTILS_ADB_PATH"), custom)
            candidates_mock.assert_not_called()

    def test_uses_path_adb_without_mutating_env(self) -> None:
        fake_adb = "/opt/homebrew/bin/adb"
        with patch.object(adb_path_module.sys, "platform", "darwin"), patch.dict(
            os.environ, {"PATH": "/opt/homebrew/bin"}, clear=True
        ), patch.object(adb_path_module.shutil, "which", return_value=fake_adb), patch.object(
            adb_path_module, "_is_executable_file", return_value=True
        ), patch.object(adb_path_module, "get_macos_adb_candidates") as candidates_mock:
            result = ensure_adb_path()
            self.assertEqual(result, fake_adb)
            self.assertNotIn("ADBUTILS_ADB_PATH", os.environ)
            candidates_mock.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "POSIX extensionless PATH executable check")
    def test_uses_real_posix_path_adb_without_mutating_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_adb = self._make_executable(Path(tmp) / "adb")
            with patch.object(adb_path_module.sys, "platform", "darwin"), patch.dict(
                os.environ, {"PATH": tmp}, clear=True
            ), patch.object(adb_path_module, "get_macos_adb_candidates") as candidates_mock:
                result = ensure_adb_path()
                self.assertEqual(result, fake_adb)
                self.assertNotIn("ADBUTILS_ADB_PATH", os.environ)
                candidates_mock.assert_not_called()

    def test_noop_on_windows_and_linux(self) -> None:
        for platform_name in ("win32", "linux"):
            with self.subTest(platform=platform_name):
                with patch.object(adb_path_module.sys, "platform", platform_name), patch.dict(
                    os.environ, {"PATH": ""}, clear=True
                ), patch.object(adb_path_module, "get_macos_adb_candidates") as candidates_mock:
                    result = ensure_adb_path()
                    self.assertIsNone(result)
                    self.assertNotIn("ADBUTILS_ADB_PATH", os.environ)
                    candidates_mock.assert_not_called()

    def test_macos_fallback_probes_in_priority_order(self) -> None:
        missing = "/missing/adb"
        non_exec = "/non_exec/adb"
        sdk_adb = "/Users/tester/Library/Android/sdk/platform-tools/adb"
        mumu_adb = "/Applications/MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb"
        candidates = [missing, non_exec, sdk_adb, mumu_adb]

        with patch.object(adb_path_module.sys, "platform", "darwin"), patch.dict(
            os.environ, {"PATH": ""}, clear=True
        ), patch.object(adb_path_module.shutil, "which", return_value=None), patch.object(
            adb_path_module, "get_macos_adb_candidates", return_value=candidates
        ), patch.object(
            adb_path_module,
            "_is_executable_file",
            side_effect=lambda p: p in (sdk_adb, mumu_adb),
        ):
            result = ensure_adb_path()
            self.assertEqual(result, sdk_adb)
            self.assertEqual(os.environ.get("ADBUTILS_ADB_PATH"), sdk_adb)

    @unittest.skipIf(sys.platform == "win32", "POSIX execute permission bit check")
    def test_macos_fallback_skips_non_executable_and_directory_on_posix_fs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = str(root / "missing" / "adb")
            non_exec = root / "non_exec" / "adb"
            non_exec.parent.mkdir(parents=True)
            non_exec.write_text("not executable", encoding="utf-8")
            non_exec.chmod(stat.S_IRUSR | stat.S_IWUSR)
            dir_entry = root / "dir_adb"
            dir_entry.mkdir()
            sdk_adb = self._make_executable(root / "sdk" / "platform-tools" / "adb")
            mumu_adb = self._make_executable(root / "mumu" / "tools" / "adb")

            candidates = [missing, str(non_exec), str(dir_entry), sdk_adb, mumu_adb]
            with patch.object(adb_path_module.sys, "platform", "darwin"), patch.dict(
                os.environ, {"PATH": ""}, clear=True
            ), patch.object(adb_path_module, "get_macos_adb_candidates", return_value=candidates):
                result = ensure_adb_path()
                self.assertEqual(result, sdk_adb)
                self.assertEqual(os.environ.get("ADBUTILS_ADB_PATH"), sdk_adb)

    def test_macos_fallback_returns_none_when_no_candidate_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = [str(Path(tmp) / "no_adb_1"), str(Path(tmp) / "no_adb_2")]
            with patch.object(adb_path_module.sys, "platform", "darwin"), patch.dict(
                os.environ, {"PATH": ""}, clear=True
            ), patch.object(adb_path_module, "get_macos_adb_candidates", return_value=missing):
                result = ensure_adb_path()
                self.assertIsNone(result)
                self.assertNotIn("ADBUTILS_ADB_PATH", os.environ)

    def test_macos_candidates_include_homebrew_sdk_and_mumu_paths(self) -> None:
        candidates = get_macos_adb_candidates(
            home="/Users/tester",
            env={"ANDROID_HOME": "~/custom-sdk"},
        )
        self.assertEqual(candidates[0], "/opt/homebrew/bin/adb")
        self.assertEqual(candidates[1], "/usr/local/bin/adb")
        self.assertIn("/Users/tester/custom-sdk/platform-tools/adb", candidates)
        self.assertIn("/Users/tester/Library/Android/sdk/platform-tools/adb", candidates)
        self.assertIn(
            "/Applications/MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb",
            candidates,
        )
        self.assertIn("/Applications/MuMuPlayer.app/Contents/MacOS/tools/adb", candidates)
        self.assertLess(
            candidates.index("/opt/homebrew/bin/adb"),
            candidates.index("/Users/tester/Library/Android/sdk/platform-tools/adb"),
        )
        self.assertLess(
            candidates.index("/Users/tester/Library/Android/sdk/platform-tools/adb"),
            candidates.index(
                "/Applications/MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb"
            ),
        )

    def test_adbutils_adb_path_uses_discovered_macos_fallback(self) -> None:
        import adbutils

        fake_adb = "/opt/homebrew/bin/adb"
        with patch.object(adb_path_module.sys, "platform", "darwin"), patch.dict(
            os.environ, {"PATH": ""}, clear=True
        ), patch.object(adb_path_module.shutil, "which", return_value=None), patch.object(
            adb_path_module, "get_macos_adb_candidates", return_value=[fake_adb]
        ), patch.object(adb_path_module, "_is_executable_file", return_value=True):
            self.assertEqual(ensure_adb_path(), fake_adb)
            self.assertEqual(adbutils.adb_path(), fake_adb)

    def test_connection_list_devices_calls_ensure_adb_path(self) -> None:
        from core.device import connection as connection_module

        call_order = []

        def record_ensure() -> str:
            call_order.append("ensure")
            return "/opt/homebrew/bin/adb"

        def record_list():
            call_order.append("list")
            return []

        with patch.object(connection_module, "ensure_adb_path", side_effect=record_ensure), patch.object(
            connection_module.adb, "list", side_effect=record_list
        ):
            self.assertEqual(connection_module.Connection.list_devices(), [])
        self.assertEqual(call_order, ["ensure", "list"])

    def test_scrcpy_deploy_server_calls_ensure_adb_path_before_adb_path(self) -> None:
        import asyncio
        from service.remote import scrcpy as scrcpy_module

        device = MagicMock()
        device.serial = "127.0.0.1:16384"
        device.shell.return_value = ""
        client = scrcpy_module.ScrcpyClient(device)

        call_order = []

        def record_ensure() -> str:
            call_order.append("ensure")
            return "/opt/homebrew/bin/adb"

        def record_adb_path() -> str:
            call_order.append("adb_path")
            return "/opt/homebrew/bin/adb"

        with patch.object(scrcpy_module, "ensure_adb_path", side_effect=record_ensure), patch.object(
            scrcpy_module, "adb_path", side_effect=record_adb_path
        ), patch.object(scrcpy_module.Path, "exists", return_value=True), patch.object(
            scrcpy_module.subprocess, "Popen", return_value=MagicMock()
        ) as popen_mock, patch.object(
            client, "_ScrcpyClient__wait_server_ready", return_value=1234
        ), patch.object(
            scrcpy_module.asyncio, "sleep", return_value=None
        ):
            asyncio.run(client._ScrcpyClient__deploy_server())

        self.assertEqual(call_order, ["ensure", "adb_path"])
        popen_args = popen_mock.call_args[0][0]
        self.assertEqual(popen_args[0], "/opt/homebrew/bin/adb")


if __name__ == "__main__":
    unittest.main()
