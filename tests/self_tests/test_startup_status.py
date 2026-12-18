import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, suppress
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from service.channels import ProviderChannelHandler
from service.runtime import ServiceRuntime
from service.transport import InMemoryChannelEndpoint
from service.utils.logging import LogManager


class StartupStatusTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_failure_and_late_provider_snapshot_match(self):
        with tempfile.TemporaryDirectory() as directory:
            loop = asyncio.get_running_loop()
            runtime = ServiceRuntime(Path(directory), loop)
            await runtime.ensure_ready()
            logs = LogManager(loop)
            statuses = await runtime.subscribe_status()
            detail = "Load ch_PP-OCRv4_det_infer.onnx failed: Protobuf parsing failed."
            with ExitStack() as stack:
                stack.enter_context(patch.object(runtime, "_ensure_config"))
                stack.enter_context(patch.dict(os.environ, BAAS_ALLOW_MISSING_OCR="0"))
                stack.enter_context(patch("core.ocr.ocr.Baas_ocr", side_effect=RuntimeError(detail)))
                records = stack.enter_context(self.assertLogs("service.runtime", level="ERROR"))
                await asyncio.to_thread(runtime.init_all_data, False)
            live = await asyncio.wait_for(statuses.get(), 1)
            self.assertFalse(live["is_all_data_initialized"])
            self.assertEqual(
                live["runtime_initialization"],
                {
                    "status": "failed",
                    "stage": "ocr",
                    "message": detail,
                    "log_path": str(Path(directory, "config", "logs", "baas-service.jsonl").resolve()),
                },
            )
            self.assertIn("Traceback", records.output[0])
            runtime.unsubscribe_status(statuses)

            endpoint = InMemoryChannelEndpoint()
            provider = ProviderChannelHandler(SimpleNamespace(runtime=runtime, log_manager=logs))
            handler = asyncio.create_task(provider.handle(endpoint))
            try:
                for _ in range(3):  # Log history, profile status, runtime initialization.
                    _, frame = await asyncio.wait_for(endpoint.outgoing.get(), 1)
                    message = json.loads(frame)
                    if message.get("status") == live:
                        break
                else:
                    self.fail("Late provider did not receive the failed startup snapshot")
            finally:
                handler.cancel()
                with suppress(asyncio.CancelledError):
                    await handler

    async def test_retry_recovers_to_ready_and_allow_missing_ocr(self):
        with tempfile.TemporaryDirectory() as directory:
            loop = asyncio.get_running_loop()
            runtime = ServiceRuntime(Path(directory), loop)
            await runtime.ensure_ready()
            statuses = await runtime.subscribe_status()
            with ExitStack() as stack:
                stack.enter_context(patch.object(runtime, "_ensure_config"))
                stack.enter_context(patch.dict(os.environ, BAAS_ALLOW_MISSING_OCR="0"))
                stack.enter_context(patch("core.ocr.ocr.Baas_ocr", side_effect=RuntimeError("corrupt model")))
                with self.assertLogs("service.runtime", level="ERROR"):
                    await asyncio.to_thread(runtime.init_all_data, False)
            failed = await asyncio.wait_for(statuses.get(), 1)
            self.assertEqual(failed["runtime_initialization"]["status"], "failed")
            self.assertFalse(runtime.is_all_data_initialized)

            with ExitStack() as stack:
                stack.enter_context(patch.object(runtime, "_ensure_config"))
                stack.enter_context(patch.dict(os.environ, BAAS_ALLOW_MISSING_OCR="1"))
                stack.enter_context(patch("core.ocr.ocr.Baas_ocr", side_effect=RuntimeError("missing ocr")))
                await asyncio.to_thread(runtime.init_all_data, False)
            ready = await asyncio.wait_for(statuses.get(), 1)
            self.assertTrue(ready["is_all_data_initialized"])
            self.assertEqual(ready["runtime_initialization"], {"status": "ready", "stage": "runtime"})
            self.assertTrue(runtime.is_all_data_initialized)
            runtime.unsubscribe_status(statuses)

    async def test_provider_falls_back_when_runtime_lacks_initialization_status(self):
        loop = asyncio.get_running_loop()
        logs = LogManager(loop)
        status_queue = asyncio.Queue()

        class _LegacyRuntime:
            is_all_data_initialized = True

            async def subscribe_status(self):
                return status_queue

            def unsubscribe_status(self, _queue):
                pass

            def current_status(self):
                return {}

        endpoint = InMemoryChannelEndpoint()
        provider = ProviderChannelHandler(SimpleNamespace(runtime=_LegacyRuntime(), log_manager=logs))
        handler = asyncio.create_task(provider.handle(endpoint))
        try:
            frames = []
            for _ in range(3):
                _, raw = await asyncio.wait_for(endpoint.outgoing.get(), 1)
                frames.append(json.loads(raw))
            self.assertIn({"type": "status", "status": {"is_all_data_initialized": True}}, frames)
        finally:
            handler.cancel()
            with suppress(asyncio.CancelledError):
                await handler

    def test_service_startup_imports_defer_uiautomator_and_vision_modules(self):
        """Importing service startup modules must not eagerly pull vision/UIAutomator stacks."""
        repo_root = Path(__file__).resolve().parents[2]
        probe = (
            "import json, sys; "
            "import service.app, service.context, service.android_modes, core.device.android_local; "
            "forbidden = ("
            "'core.device.uiautomator2_client', 'cv2', 'numpy', 'uiautomator2', 'adbutils', 'PIL', 'lxml'"
            "); "
            "loaded = [name for name in forbidden if name in sys.modules]; "
            "print(json.dumps({'method': service.android_modes.ANDROID_LOCAL_METHOD, 'loaded': loaded}))"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["method"], "android_local")
        self.assertEqual(payload["loaded"], [])

    def test_android_local_adapters_resolve_u2_client_lazily(self):
        """Instantiating fallback Android local adapters still binds U2Client.get_instance."""
        from core.device.android_local import AndroidLocalControl, AndroidLocalScreenshot

        calls = []

        class _FakeU2Client:
            @staticmethod
            def get_instance(serial):
                calls.append(serial)
                return SimpleNamespace(
                    click=lambda x, y: ("click", x, y),
                    screenshot=lambda: "frame",
                )

        fake_module = ModuleType("core.device.uiautomator2_client")
        fake_module.U2Client = _FakeU2Client
        conn = SimpleNamespace(serial="127.0.0.1:7912")
        with patch.dict(sys.modules, {"core.device.uiautomator2_client": fake_module}):
            control = AndroidLocalControl(conn)
            screenshot = AndroidLocalScreenshot(conn)

        self.assertEqual(calls, ["127.0.0.1:7912", "127.0.0.1:7912"])
        self.assertEqual(control.click(10, 20), ("click", 10, 20))
        self.assertEqual(screenshot.screenshot(), "frame")
