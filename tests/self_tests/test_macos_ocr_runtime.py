from __future__ import annotations

import errno
import os
import stat
import sys
import tempfile
import unittest
from multiprocessing import shared_memory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from core.Baas_thread import Baas_thread
from core.exception import OcrInternalError
from core.ocr import ocr as ocr_module
from core.ocr.baas_ocr_client import Client as client_module


class MacOsOcrRuntimeTests(unittest.TestCase):
    def test_normalize_shared_memory_name_noop_on_windows_and_linux(self) -> None:
        raw_names = [
            "default_config",
            "x" * 64,
            "蔚蓝档案国际服主号配置",
            "my config with spaces",
        ]
        for platform_name in ("win32", "linux"):
            with patch.object(client_module.sys, "platform", platform_name):
                for raw in raw_names:
                    self.assertEqual(client_module.normalize_shared_memory_name(raw), raw)

    def test_normalize_shared_memory_name_darwin_preserves_short_safe_ascii(self) -> None:
        with patch.object(client_module.sys, "platform", "darwin"):
            self.assertEqual(
                client_module.normalize_shared_memory_name("default_config"),
                "default_config",
            )
            exact_30 = "a" * 30
            self.assertEqual(client_module.normalize_shared_memory_name(exact_30), exact_30)
            self.assertEqual(client_module.normalize_shared_memory_name("/short_name"), "short_name")

    def test_normalize_shared_memory_name_darwin_hashes_overlong_or_unsafe_names(self) -> None:
        cases = [
            "a" * 31,
            "blue_archive_global_account_number_001",
            "blue_archive_global_account_number_002",
            "蔚蓝档案国际服主号配置",
            "测试",
            "my config",
            "sub/dir",
            ".",
            "..",
            "",
        ]
        with patch.object(client_module.sys, "platform", "darwin"):
            normalized = {}
            for raw in cases:
                result = client_module.normalize_shared_memory_name(raw)
                normalized[raw] = result
                self.assertTrue(result.isascii(), f"expected ASCII for {raw!r}, got {result!r}")
                self.assertLessEqual(len(result.encode("utf-8")), 30)
                self.assertTrue(result.startswith("baas_"))
                # Deterministic and idempotent
                self.assertEqual(client_module.normalize_shared_memory_name(raw), result)
                self.assertEqual(client_module.normalize_shared_memory_name(result), result)

            # Distinct long names sharing the same 30-byte prefix must not collide.
            self.assertNotEqual(
                normalized["blue_archive_global_account_number_001"],
                normalized["blue_archive_global_account_number_002"],
            )

    @unittest.skipUnless(sys.platform == "darwin", "macOS PSHMNAMLEN kernel check")
    def test_real_macos_shared_memory_rejects_31_bytes_and_accepts_normalized_name(self) -> None:
        long_raw = f"baas_macos_long_profile_name_{os.getpid()}_overflow"
        self.assertGreater(len(long_raw.encode("utf-8")), 30)

        with self.assertRaises(OSError) as ctx:
            shared_memory.SharedMemory(name=long_raw, create=True, size=64)
        self.assertEqual(ctx.exception.errno, errno.ENAMETOOLONG)

        safe_name = client_module.normalize_shared_memory_name(long_raw)
        self.assertLessEqual(len(safe_name.encode("utf-8")), 30)

        created = shared_memory.SharedMemory(name=safe_name, create=True, size=64)
        try:
            opened = shared_memory.SharedMemory(name=safe_name, create=False)
            try:
                self.assertEqual(opened.name, safe_name)
                self.assertGreaterEqual(opened.size, 64)
            finally:
                opened.close()
        finally:
            created.close()
            created.unlink()

    def test_ensure_executable_mode_logic_cross_platform(self) -> None:
        exe = "/fake/bin/BAAS_ocr_server"

        with patch.object(client_module.sys, "platform", "win32"), patch.object(
            client_module.os, "stat"
        ) as stat_mock, patch.object(client_module.os, "chmod") as chmod_mock:
            client_module._ensure_executable(exe)
            stat_mock.assert_not_called()
            chmod_mock.assert_not_called()

        for platform_name in ("darwin", "linux"):
            with patch.object(client_module.sys, "platform", platform_name), patch.object(
                client_module.os, "stat", return_value=SimpleNamespace(st_mode=0o100644)
            ), patch.object(client_module.os, "chmod") as chmod_mock:
                client_module._ensure_executable(exe)
                chmod_mock.assert_called_once_with(exe, 0o100755)

        # Owner-only readable file should only gain owner execute bit.
        with patch.object(client_module.sys, "platform", "darwin"), patch.object(
            client_module.os, "stat", return_value=SimpleNamespace(st_mode=0o100600)
        ), patch.object(client_module.os, "chmod") as chmod_mock:
            client_module._ensure_executable(exe)
            chmod_mock.assert_called_once_with(exe, 0o100700)

        # Already-executable file should be a no-op (no unnecessary chmod).
        with patch.object(client_module.sys, "platform", "darwin"), patch.object(
            client_module.os, "stat", return_value=SimpleNamespace(st_mode=0o100755)
        ), patch.object(client_module.os, "chmod") as chmod_mock:
            client_module._ensure_executable(exe)
            chmod_mock.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "POSIX file mode bits check")
    def test_ensure_executable_sets_real_posix_file_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "BAAS_ocr_server")
            with open(exe, "wb") as fp:
                fp.write(b"dummy")

            for platform_name in ("darwin", "linux"):
                os.chmod(exe, 0o644)
                with patch.object(client_module.sys, "platform", platform_name):
                    client_module._ensure_executable(exe)
                mode = stat.S_IMODE(os.stat(exe).st_mode)
                self.assertEqual(mode, 0o755)

            os.chmod(exe, 0o600)
            with patch.object(client_module.sys, "platform", "darwin"):
                client_module._ensure_executable(exe)
            self.assertEqual(stat.S_IMODE(os.stat(exe).st_mode), 0o700)

    def test_start_server_chmod_runs_on_darwin_without_spawning_chmod_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "BAAS_ocr_server")
            with open(exe, "wb") as fp:
                fp.write(b"dummy")

            client = client_module.BaasOcrClient.__new__(client_module.BaasOcrClient)
            client.server_process = None
            client.server_folder_path = tmp
            client.exe_path = exe
            client.config = SimpleNamespace(base_url="http://127.0.0.1:12345")

            fake_proc = MagicMock()
            with patch.object(client_module.sys, "platform", "darwin"), patch.object(
                client_module.os, "stat", return_value=SimpleNamespace(st_mode=0o100644)
            ), patch.object(client_module.os, "chmod") as chmod_mock, patch.object(
                client_module.subprocess, "run"
            ) as run_mock, patch.object(
                client_module.subprocess, "Popen", return_value=fake_proc
            ) as popen_mock, patch.object(
                client, "_wait_for_server", return_value=None
            ):
                client.start_server()

            run_mock.assert_not_called()
            chmod_mock.assert_called_once_with(exe, 0o100755)
            popen_mock.assert_called_once()

    def test_client_shm_methods_use_normalized_name_consistently_on_darwin(self) -> None:
        long_name = "blue_archive_very_long_config_directory_name"
        client = client_module.BaasOcrClient.__new__(client_module.BaasOcrClient)
        client.config = SimpleNamespace(base_url="http://127.0.0.1:12345")
        ok_resp = SimpleNamespace(status_code=200, text="Success.")

        with patch.object(client_module.sys, "platform", "darwin"):
            expected = client_module.normalize_shared_memory_name(long_name)
            with patch.object(client_module.requests, "post", return_value=ok_resp) as post_mock, patch.object(
                client_module.SharedMemory, "get"
            ) as shm_get, patch.object(
                client_module.SharedMemory, "set_data"
            ) as shm_set, patch.object(
                client_module.SharedMemory, "release"
            ) as shm_release:
                client.create_shared_memory(long_name, 4096)
                post_mock.assert_called_with(
                    "http://127.0.0.1:12345/create_shared_memory",
                    json={"shared_memory_name": "/" + expected, "size": 4096},
                )
                shm_get.assert_called_once_with(expected)

                req_data = {"image": {"pass_method": 0}}
                img = np.zeros((4, 6, 3), dtype=np.uint8)
                client.get_request_data(req_data, 0, origin_image=img, shared_memory_name=long_name)
                shm_set.assert_called_once_with(expected, img.tobytes(), 4 * 6 * 3)
                self.assertEqual(req_data["image"]["shared_memory_name"], "/" + expected)

                client.release_shared_memory(long_name)
                shm_release.assert_called_once_with(expected)
                post_mock.assert_called_with(
                    "http://127.0.0.1:12345/release_shared_memory",
                    json={"name": "/" + expected},
                )

    def test_baas_ocr_create_shared_memory_checks_status_code(self) -> None:
        ocr = ocr_module.Baas_ocr.__new__(ocr_module.Baas_ocr)
        ocr.logger = MagicMock()
        ocr.client = MagicMock()
        baas = SimpleNamespace(logger=MagicMock(), shared_memory_name="baas_ok")

        ocr.client.create_shared_memory.return_value = SimpleNamespace(status_code=200, text="Success.")
        ocr.create_shared_memory(baas, 4096)
        baas.logger.error.assert_not_called()

        ocr.client.create_shared_memory.return_value = SimpleNamespace(
            status_code=400, text="Failed to create shared memory : /too_long"
        )
        with self.assertRaises(OcrInternalError) as ctx:
            ocr.create_shared_memory(baas, 4096)
        self.assertIn("Failed to create shared memory", str(ctx.exception))
        baas.logger.error.assert_called_once()

    def test_baas_thread_set_ocr_normalizes_shared_memory_name_on_darwin(self) -> None:
        long_dir = "/Users/tester/BAAS/config/蔚蓝档案国际服超长配置目录名/"
        baas = Baas_thread.__new__(Baas_thread)
        baas.is_android_runtime = False
        baas.config_set = SimpleNamespace(config_dir=long_dir)
        local_ocr = SimpleNamespace(client=SimpleNamespace(config=SimpleNamespace(server_is_remote=False)))

        with patch.object(client_module.sys, "platform", "darwin"):
            baas.set_ocr(local_ocr)
            self.assertEqual(baas.ocr_img_pass_method, 0)
            self.assertTrue(baas.shared_memory_name.isascii())
            self.assertLessEqual(len(baas.shared_memory_name.encode("utf-8")), 30)
            self.assertEqual(
                baas.shared_memory_name,
                client_module.normalize_shared_memory_name("蔚蓝档案国际服超长配置目录名"),
            )

        with patch.object(client_module.sys, "platform", "win32"):
            baas.set_ocr(local_ocr)
            self.assertEqual(baas.shared_memory_name, "蔚蓝档案国际服超长配置目录名")


if __name__ == "__main__":
    unittest.main()
