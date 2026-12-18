import base64
import importlib.util
import io
import os
import socket
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import URLError

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "service/android/backend"


def load(name):
    spec = importlib.util.spec_from_file_location(name, MODULES / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NativeCaptureTest(unittest.TestCase):
    def test_legacy_task_start_uses_the_game_frame_instead_of_an_atx_probe(self):
        bootstrap = load("bootstrap")
        native = load("native_device")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "core/device").mkdir(parents=True)
            utils = root / "core/utils.py"
            utils.write_text(
                'def android_u2_serial():\n'
                '    return os.getenv("BAAS_ANDROID_U2_SERIAL", ANDROID_DEFAULT_U2_SERIAL).strip() or ANDROID_DEFAULT_U2_SERIAL\n'
            )
            resolution = root / "core/device/resolution.py"
            resolution.write_text(
                "def resolution(baas):\n"
                "    check_atx(baas)\n"
                "    baas.last_refresh_u2_time = time.time()\n"
            )
            bootstrap._patch_legacy_device_init(root)
            patched = resolution.read_text()
            bootstrap._patch_legacy_device_init(root)
            self.assertEqual(resolution.read_text(), patched)
            runtime = types.SimpleNamespace(is_android_runtime=lambda: True, env_enabled=lambda _: True)
            scope = {"utils": runtime, "is_android_runtime": runtime.is_android_runtime,
                     "env_enabled": runtime.env_enabled}
            frame = np.zeros((720, 1280, 3), dtype=np.uint8)
            baas = types.SimpleNamespace(logger=Mock(), get_screenshot_array=lambda: frame)
            with patch.dict(sys.modules, {"android_backend.native_device": native}), \
                    patch.object(native, "local_device_port", side_effect=["42001", "42002"]):
                exec(utils.read_text(), scope)
                exec(patched, scope)
                self.assertEqual(scope["android_u2_serial"](), "127.0.0.1:42001")
                self.assertEqual(scope["android_u2_serial"](), "127.0.0.1:42002")
                self.assertEqual(scope["resolution"](baas), (1280, 720))
                self.assertIs(baas.latest_img_array, frame)

    def test_native_selection_overrides_legacy_adb_and_is_idempotent(self):
        bootstrap = load("bootstrap")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "service/conf").mkdir(parents=True)
            manager = root / "service/conf/manager.py"
            manager.write_text(
                "import os, copy\nclass Manager:\n"
                "    @staticmethod\n    def normalize(data):\n"
                "        normalized = copy.deepcopy(data)\n"
                "        normalized['control_method'] = 'adb'\n"
                "        normalized['screenshot_method'] = 'adb'\n"
                "        return normalized\n", encoding="utf-8")
            injection = root / "service/injection.py"
            injection.write_text(
                "import os\ndef _scrcpy_virtual_display_enabled() -> bool:\n    return True\n",
                encoding="utf-8")
            bootstrap._patch_android_native_capture_runtime(root)
            first = manager.read_text()
            bootstrap._patch_android_native_capture_runtime(root)
            self.assertEqual(first, manager.read_text())
            # The first launch after an APK upgrade can retain the old V1 block.
            manager.write_text(first.replace(
                "            from android_backend.native_device import local_device_port\n"
                "            normalized['adbPort'] = local_device_port()",
                "            normalized['adbPort'] = '7912'"), encoding="utf-8")
            bootstrap._patch_android_native_capture_runtime(root)
            self.assertEqual(first, manager.read_text())
            namespace = {}
            exec(first, namespace)
            (root / "android-local-device-port").write_text("39201")
            with patch.dict(os.environ, {"BAAS_ANDROID_NATIVE_CAPTURE": "1",
                                         "BAAS_ANDROID_INTERNAL_FILES_DIR": directory}), \
                    patch.dict(sys.modules, {"android_backend.native_device": load("native_device")}):
                normalized = namespace["Manager"].normalize({"server": "JP", "custom": 7})
                self.assertEqual(normalized["screenshot_method"], "android_local")
                self.assertEqual(normalized["control_method"], "android_local")
                self.assertEqual(normalized["adbPort"], "39201")
                self.assertEqual(normalized["custom"], 7)
                exec(injection.read_text(), namespace)
                self.assertFalse(namespace["_scrcpy_virtual_display_enabled"]())
            self.assertIn("from android_backend.native_device import", (root / "service/android_local_device.py").read_text())

    def test_native_and_cached_compatibility_clients_follow_rebound_bridge(self):
        native = load("native_device")
        bootstrap = load("bootstrap")
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ), \
                patch.dict(sys.modules, {"android_backend.native_device": native}):
            root = Path(directory)
            bootstrap._configure_environment(directory, 8190)
            Path(os.environ["BAAS_ANDROID_LOCAL_TOKEN_FILE"]).write_text("test-token")
            port_file = root / "android-local-device-port"
            bootstrap._write_uiautomator2_stub(root)
            spec = importlib.util.spec_from_file_location("uiautomator2", root / "uiautomator2/__init__.py")
            stub = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = stub
            spec.loader.exec_module(stub)
            port_file.write_text("39201")
            device = stub.connect("127.0.0.1:7912")
            self.assertEqual(device.serial, "127.0.0.1:39201")
            with patch.object(native, "urlopen") as send:
                send.return_value.__enter__.return_value.read.return_value = b'{"result": true}'
                for port in ("39201", "43820"):
                    port_file.write_text(port)
                    self.assertTrue(native._rpc("deviceInfo", []))
                    request = send.call_args.args[0]
                    self.assertEqual(request.full_url, f"http://127.0.0.1:{port}/jsonrpc/0")
                    self.assertEqual(request.get_header("X-baas-token"), "test-token")
                    self.assertEqual(device._url("/jsonrpc/0"), request.full_url)
                send.reset_mock()
                for invalid in (None, "0", "65536", "7912/other"):
                    if invalid is None:
                        port_file.unlink()
                    else:
                        port_file.write_text(invalid)
                    with self.assertRaises(RuntimeError):
                        native._rpc("deviceInfo", [])
                    with self.assertRaises(RuntimeError):
                        device._url("/jsonrpc/0")
                send.assert_not_called()

    def test_capture_retries_transient_read_once_without_replaying_input(self):
        native = load("native_device")
        buffer = io.BytesIO()
        Image.new("RGB", (1, 1), (10, 20, 30)).save(buffer, format="PNG")
        frame = base64.b64encode(buffer.getvalue())
        conn = types.SimpleNamespace(serial="local")
        capture = native.AndroidLocalScreenshot(conn)
        for error in (socket.timeout(), URLError(ConnectionRefusedError())):
            with patch.object(native, "_rpc", side_effect=[error, frame]) as rpc:
                self.assertEqual(capture.screenshot().tolist(), [[[30, 20, 10]]])
                self.assertEqual(rpc.call_count, 2)
        with patch.object(native, "_rpc", side_effect=socket.timeout()) as rpc:
            with self.assertRaises(socket.timeout):
                capture.screenshot()
            self.assertEqual(rpc.call_count, 2)
            rpc.reset_mock()
            with self.assertRaises(socket.timeout):
                native.AndroidLocalControl(conn).click(10, 20)
            rpc.assert_called_once()
        with patch.object(native, "_rpc", side_effect=URLError("unauthorized")) as rpc:
            with self.assertRaises(URLError):
                capture.screenshot()
            rpc.assert_called_once()

    def test_control_uses_local_rpc_and_preserves_duration(self):
        native = load("native_device")
        conn = type("Connection", (), {"serial": "127.0.0.1:7912"})()
        control = native.AndroidLocalControl(conn)
        with patch.object(native, "_rpc", return_value=True) as rpc:
            self.assertTrue(control.click(10, 20))
            rpc.assert_called_with("click", [10, 20])
            control.swipe(10, 20, 30, 40, 0.5)
            rpc.assert_called_with("swipe", [10, 20, 30, 40, 100])
            control.long_click(10, 20, 0.8)
            rpc.assert_called_with("swipe", [10, 20, 10, 20, 160])


class GameResourceUpdateTest(unittest.TestCase):
    def test_bootstrap_hook_consumes_update_before_old_image_reactions(self):
        bootstrap = load("bootstrap")
        calls = []
        adapter = types.ModuleType("android_backend.game_update_dialog")
        adapter.handle_resource_update = Mock(side_effect=[True, False])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            picture = root / "core/picture.py"
            picture.parent.mkdir()
            picture.write_text(
                "import time\ndef co_detect(self):\n"
                "    fail_cnt = 0\n    feature_last_appear_time = 0\n"
                "    while self.flag_run:\n        current_time = time.time()\n"
                "        self.update_screenshot_array()\n"
                "        # loading check\n        self.old_close()\n        return 'generic'\n",
                encoding="utf-8")
            bootstrap._patch_android_game_resource_update(root)
            patched = picture.read_text(encoding="utf-8")
            bootstrap._patch_android_game_resource_update(root)
            self.assertEqual(patched, picture.read_text(encoding="utf-8"))
            with patch.dict(sys.modules, {"android_backend.game_update_dialog": adapter}):
                namespace = {}
                exec(patched, namespace)
            baas = types.SimpleNamespace(flag_run=True,
                update_screenshot_array=lambda: calls.append("frame"),
                old_close=lambda: calls.append("generic"))
            self.assertEqual(namespace["co_detect"](baas), "generic")
            self.assertEqual(calls, ["frame", "frame", "generic"])
            self.assertEqual(adapter.handle_resource_update.call_count, 2)


if __name__ == "__main__":
    unittest.main()
