from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from core.ocr import ocr as ocr_module
from core.ocr.baas_ocr_client import Client as client_module
from service.context import ServiceContext
from service.runtime import ServiceRuntime

_FAKE_OCR_SERVER = r"""
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

port = int(sys.argv[1])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(404)
        self.end_headers()


server = HTTPServer(("127.0.0.1", port), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
for line in sys.stdin:
    if line.strip() == "exit":
        break
sys.exit(0)
"""


class ServiceOcrShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_shutdown_stops_tasks_closes_ocr_then_stops_logs_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            context = ServiceContext(Path(tmp))
            events = []
            ocr_mock = MagicMock()
            ocr_mock.close.side_effect = lambda: events.append("close_ocr")
            context.runtime._main = SimpleNamespace(ocr=ocr_mock)

            async def fake_stop_all():
                events.append("stop_all_tasks")
                return {"status": "stopped", "results": []}

            async def fake_stop_logs():
                events.append("stop_logs")

            with patch.object(context.runtime, "stop_all_tasks", side_effect=fake_stop_all), patch.object(
                context.log_manager, "stop", side_effect=fake_stop_logs
            ):
                await context.shutdown()
                await context.shutdown()

            self.assertEqual(events, ["stop_all_tasks", "close_ocr", "stop_logs", "stop_all_tasks", "stop_logs"])
            ocr_mock.close.assert_called_once()
            self.assertIsNone(context.runtime._main.ocr)

    async def test_shutdown_logs_ocr_close_failure_still_stops_logs_and_keeps_handle_for_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            context = ServiceContext(Path(tmp))
            ocr_mock = MagicMock()
            ocr_mock.close.side_effect = [RuntimeError("stuck process"), None]
            context.runtime._main = SimpleNamespace(ocr=ocr_mock)

            stop_logs = AsyncMock()
            with patch.object(context.runtime, "stop_all_tasks", new_callable=AsyncMock), patch.object(
                context.log_manager, "stop", stop_logs
            ), self.assertLogs("service.context", level="ERROR") as logs:
                await context.shutdown()

            self.assertTrue(any("Failed to close OCR server during shutdown" in msg for msg in logs.output))
            stop_logs.assert_awaited_once()
            # Failed close keeps the OCR reference so a retry can still reap it.
            self.assertIs(context.runtime._main.ocr, ocr_mock)

            await context.runtime.close_ocr()
            self.assertEqual(ocr_mock.close.call_count, 2)
            self.assertIsNone(context.runtime._main.ocr)

    async def test_shutdown_waits_for_inflight_init_all_data_and_reaps_ocr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            context = ServiceContext(Path(tmp))
            init_entered = threading.Event()
            allow_init_finish = threading.Event()
            late_ocr = MagicMock()

            class FakeMain:
                def __init__(self) -> None:
                    self.ocr = None

                def init_all_data(self, need_ocr_update_check=True) -> bool:
                    init_entered.set()
                    self.assert_unblocked = allow_init_finish.wait(timeout=5)
                    self.ocr = late_ocr
                    return True

            context.runtime._main = FakeMain()
            with patch.object(context.runtime, "_ensure_config"), patch.object(
                context.runtime, "stop_all_tasks", new_callable=AsyncMock
            ), patch.object(context.log_manager, "stop", new_callable=AsyncMock):
                init_thread = threading.Thread(
                    target=context.runtime.init_all_data,
                    kwargs={"need_ocr_update_check": False},
                    daemon=True,
                )
                context._init_thread = init_thread
                init_thread.start()
                self.assertTrue(init_entered.wait(timeout=5))

                # Shutdown starts while init_all_data has not assigned main.ocr yet;
                # it must wait for the initializer rather than returning early.
                shutdown_task = asyncio.create_task(context.shutdown())
                await asyncio.sleep(0.05)
                self.assertFalse(shutdown_task.done())
                late_ocr.close.assert_not_called()

                allow_init_finish.set()
                await asyncio.wait_for(shutdown_task, timeout=5)

            self.assertFalse(init_thread.is_alive())
            late_ocr.close.assert_called_once()
            self.assertIsNone(context.runtime._main.ocr)

    async def test_shutdown_skips_init_all_data_when_already_closing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ServiceRuntime(Path(tmp), asyncio.get_running_loop())
            fake_main = MagicMock()
            fake_main.ocr = None
            runtime._main = fake_main

            await runtime.close_ocr()
            with patch.object(runtime, "_ensure_config") as ensure_cfg:
                runtime.init_all_data(need_ocr_update_check=False)

            ensure_cfg.assert_not_called()
            fake_main.init_all_data.assert_not_called()

    async def test_shutdown_terminates_real_ocr_child_process(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = os.path.join(tmp, "bin")
            os.makedirs(os.path.join(bin_dir, "config"))
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]

            with open(os.path.join(bin_dir, "config", "global_setting.json"), "w", encoding="utf-8") as fp:
                json.dump({"ocr": {"server": {"host": "127.0.0.1", "port": port}}}, fp)

            exe_name = client_module.BaasOcrClient.executable_name
            with open(os.path.join(bin_dir, exe_name), "wb") as fp:
                fp.write(b"dummy")

            fake_script = os.path.join(tmp, "fake_ocr_server.py")
            with open(fake_script, "w", encoding="utf-8") as fp:
                fp.write(_FAKE_OCR_SERVER)

            real_popen = subprocess.Popen
            spawned = []

            def fake_popen(cmd, *args, **kwargs):
                first = str(cmd[0] if isinstance(cmd, (list, tuple)) else cmd)
                if not first.endswith(exe_name):
                    return real_popen(cmd, *args, **kwargs)
                proc = real_popen([sys.executable, "-u", fake_script, str(port)], **kwargs)
                spawned.append(proc)
                return proc

            try:
                with patch.object(client_module.BaasOcrClient, "server_folder_path", bin_dir), patch.object(
                    client_module.subprocess, "Popen", side_effect=fake_popen
                ):
                    client = client_module.BaasOcrClient()
                    client.start_server()

                ocr_instance = ocr_module.Baas_ocr.__new__(ocr_module.Baas_ocr)
                ocr_instance.logger = MagicMock()
                ocr_instance.client = client

                context = ServiceContext(Path(tmp))
                context.runtime._main = SimpleNamespace(ocr=ocr_instance)

                self.assertEqual(len(spawned), 1)
                child = spawned[0]
                self.assertIsNone(child.poll())

                with patch.object(context.runtime, "stop_all_tasks", new_callable=AsyncMock), patch.object(
                    context.log_manager, "stop", new_callable=AsyncMock
                ):
                    await context.shutdown()

                self.assertIsNotNone(child.poll())
                self.assertIsNone(client.server_process)
                self.assertIsNone(context.runtime._main.ocr)
            finally:
                for proc in spawned:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)
                    for stream in (proc.stdin, proc.stdout, proc.stderr):
                        if stream is not None:
                            try:
                                stream.close()
                            except Exception:
                                pass


if __name__ == "__main__":
    unittest.main()
