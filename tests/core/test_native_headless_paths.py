import json
import math
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core.Baas_thread import Baas_thread
from core.config import default_config
from core.config.config_set import ConfigSet
from core.device.Control import Control
from core.device.Screenshot import Screenshot
from core.device.android_local import ANDROID_LOCAL_METHOD, AndroidLocalControl, AndroidLocalScreenshot
from core.device.connection import Connection
from core.device.control.nemu import NemuControl
from core.device.uiautomator2_client import U2Client
from core.exception import RuntimeInitializationError
from core.ocr import ocr as ocr_module
from core.utils import Logger
from main import Main


class NativeHeadlessPathTests(unittest.TestCase):
    def test_config_set_works_without_gui_translator_and_respects_loaded_legacy_gui(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg_dir = Path(directory)
            (cfg_dir / "config.json").write_text(default_config.DEFAULT_CONFIG, encoding="utf-8")

            saved = sys.modules.pop("gui.util.translator", None)
            try:
                config_set = ConfigSet(str(cfg_dir))
                self.assertNotIn("gui.util.translator", sys.modules)
                config_set.set("name", "HeadlessProfile")
                self.assertEqual(config_set.get("name"), "HeadlessProfile")

                fake_mod = types.ModuleType("gui.util.translator")

                class _FakeTranslator:
                    @staticmethod
                    def tr(_domain, value):
                        return f"tr:{value}"

                    @staticmethod
                    def undo(value):
                        return value.removeprefix("tr:") if isinstance(value, str) else value

                fake_mod.baasTranslator = _FakeTranslator()
                sys.modules["gui.util.translator"] = fake_mod
                self.assertEqual(config_set.get("name"), "tr:HeadlessProfile")
                config_set.set("name", "tr:LegacyProfile")
                self.assertEqual(config_set.config.name, "LegacyProfile")
            finally:
                sys.modules.pop("gui.util.translator", None)
                if saved is not None:
                    sys.modules["gui.util.translator"] = saved

    def test_logger_jsonify_enqueues_structured_records(self):
        logger = Logger(None, jsonify=True)
        logger.info("hello headless")
        record = logger.log_collector.get_nowait()
        self.assertEqual(record["level"], 1)
        self.assertEqual(record["message"], "hello headless")
        self.assertIn("time", record)

    def test_main_lazy_data_and_structured_ocr_error(self):
        instance = Main(ocr_needed=["en-us"], jsonify=True, lazy_data=True)
        self.assertIsNone(instance.ocr)
        self.assertTrue(instance.logger.jsonify)

        with mock.patch.dict(os.environ, BAAS_ALLOW_MISSING_OCR="0"):
            with mock.patch("core.ocr.ocr.Baas_ocr", side_effect=RuntimeError("bad onnx")):
                with self.assertRaises(RuntimeInitializationError) as ctx:
                    instance.init_all_data(need_ocr_update_check=False)
        self.assertEqual(ctx.exception.stage, "ocr")
        self.assertIn("bad onnx", str(ctx.exception))

    def test_baas_thread_set_ocr_handles_missing_and_android_and_local(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg_dir = Path(directory)
            (cfg_dir / "config.json").write_text(default_config.DEFAULT_CONFIG, encoding="utf-8")
            config_set = ConfigSet(str(cfg_dir))
            thread = Baas_thread(config_set, jsonify=True)
            self.assertTrue(thread.logger.jsonify)

            with mock.patch.dict(os.environ, BAAS_ANDROID="0"):
                thread.set_ocr(None)
                self.assertEqual(thread.ocr_img_pass_method, 1)

                local_ocr = SimpleNamespace(client=SimpleNamespace(config=SimpleNamespace(server_is_remote=False)))
                thread.set_ocr(local_ocr)
                self.assertEqual(thread.ocr_img_pass_method, 0)
                self.assertEqual(thread.shared_memory_name, cfg_dir.name)

            with mock.patch.dict(os.environ, BAAS_ANDROID="1"):
                thread.set_ocr(local_ocr)
                self.assertEqual(thread.ocr_img_pass_method, 1)

    def test_android_embedded_connection_control_screenshot_and_u2(self):
        logger = Logger(None, jsonify=True)
        fake_static = SimpleNamespace(
            package_name={"官服": "com.RoamingStar.BlueArchive"},
            activity_name={"官服": ".MainActivity"},
        )
        fake_config = SimpleNamespace(
            server="官服",
            control_method="nemu",
            screenshot_method="nemu",
            screenshot_interval="0.3",
        )
        fake_config_set = SimpleNamespace(config=fake_config, static_config=fake_static)
        fake_u2 = SimpleNamespace(app_current=lambda: {"package": "com.RoamingStar.BlueArchive"})
        fake_baas = SimpleNamespace(
            get_logger=lambda: logger,
            get_config=lambda: fake_config_set,
            u2=fake_u2,
            is_android_device=True,
        )

        with mock.patch.dict(os.environ, BAAS_ANDROID="1", BAAS_ANDROID_U2_SERIAL="127.0.0.1:7912"):
            conn = Connection(fake_baas)
            self.assertEqual(conn.server, "CN")
            self.assertEqual(conn.package, "com.RoamingStar.BlueArchive")
            self.assertEqual(conn.get_current_package(), "com.RoamingStar.BlueArchive")

            fake_baas.connection = conn
            with mock.patch.object(U2Client, "get_instance", return_value=SimpleNamespace()):
                control = Control(fake_baas)
                screenshot = Screenshot(fake_baas)
            self.assertEqual(control.method, ANDROID_LOCAL_METHOD)
            self.assertIsInstance(control.control_instance, AndroidLocalControl)
            self.assertEqual(screenshot.method, ANDROID_LOCAL_METHOD)
            self.assertIsInstance(screenshot.screenshot_instance, AndroidLocalScreenshot)

            with mock.patch("core.device.uiautomator2_client.u2.connect", return_value="u2-http") as connect_mock:
                u2_client = U2Client("127.0.0.1:7912")
            connect_mock.assert_called_once_with("http://127.0.0.1:7912")
            self.assertEqual(u2_client.connection, "u2-http")

    def test_nemu_control_swipe_honors_explicit_duration_natively(self):
        nemu = NemuControl.__new__(NemuControl)
        events = []

        class _FakeNemuClient:
            def down(self, x, y):
                events.append(("down", x, y))

            def up(self):
                events.append(("up",))

        nemu.nemu_client = _FakeNemuClient()

        with mock.patch("core.device.control.nemu.insert_swipe", return_value=[(10, 10), (20, 20)]), \
                mock.patch("core.device.control.nemu.time.sleep") as sleep_mock:
            nemu.swipe(10, 10, 30, 30, None)
        self.assertEqual(events, [("down", 10, 10), ("down", 20, 20), ("up",)])
        self.assertTrue(sleep_mock.called)

        events.clear()
        with mock.patch("core.device.control.nemu.insert_swipe", return_value=[(10, 10), (20, 20)]), \
                mock.patch("core.device.control.nemu.time.sleep"):
            nemu.swipe(10, 10, 30, 30, 0.05)
        self.assertEqual(events[0], ("down", 10, 10))
        self.assertEqual(events[-2], ("down", 30, 30))
        self.assertEqual(events[-1], ("up",))

        with self.assertRaises(ValueError):
            nemu.swipe(10, 10, 30, 30, -0.1)
        with self.assertRaises(ValueError):
            nemu.swipe(10, 10, 30, 30, math.nan)

    def test_ocr_selects_android_client_natively_when_enabled(self):
        fake_client = SimpleNamespace(
            config=SimpleNamespace(port=12345),
            start_server=mock.Mock(),
        )
        instance = ocr_module.Baas_ocr.__new__(ocr_module.Baas_ocr)
        instance.logger = Logger(None, jsonify=True)
        instance.unique_language = lambda langs: list(langs or [])
        instance._detect_usable_port = mock.Mock()
        instance.enable_thread_pool = mock.Mock()
        instance.init_model = mock.Mock()
        instance.test_models = mock.Mock()

        with mock.patch.dict(os.environ, BAAS_ANDROID="1"), \
                mock.patch("core.ocr.baas_ocr_client.android_client.BaasOcrClient", return_value=fake_client) as cls:
            instance._init_client(["en-us"])
        cls.assert_called_once()
        self.assertIs(instance.client, fake_client)


if __name__ == "__main__":
    unittest.main()
