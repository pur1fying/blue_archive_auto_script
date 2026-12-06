"""Check stress diagnostics without loading the emulator SDK."""
import asyncio
import threading
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.stress.nemu_capture import Metrics
from tests.support.nemu_trace import LiveNemuTrace


class CaptureDiagnosticsTests(unittest.TestCase):
    def test_records_native_completion_after_async_timeout(self):
        metrics = Metrics()
        entered = threading.Event()
        release = threading.Event()
        threads = []

        def nemu_capture_display(*args):
            entered.set()
            release.wait(2)
            return 0

        def original(func, *args, **kwargs):
            thread = threading.Thread(target=func, args=args)
            threads.append(thread)
            thread.start()
            self.assertTrue(entered.wait(1))
            raise asyncio.TimeoutError()

        try:
            with self.assertRaises(asyncio.TimeoutError):
                metrics.trace(original, .15)(nemu_capture_display, 1, 0, 10)
            self.assertEqual(metrics.snapshot(1)["active_native_calls"], 1)
        finally:
            release.set()
            for thread in threads:
                thread.join(2)
        result = metrics.snapshot(1)
        self.assertEqual(result["active_native_calls"], 0)
        self.assertEqual(result["native_calls_completed_after_timeout"], 1)
        self.assertEqual(sum(result["ipc_errors"].values()), 1)
        self.assertEqual(result["error_examples"][0]["stage"], "nemu_capture_display:pixels")

    def test_resolution_timeout_override_and_return_value(self):
        metrics = Metrics()
        observed = []

        def nemu_capture_display(*args):
            return 0

        def original(func, *args, **kwargs):
            observed.append(kwargs["timeout"])
            return func(*args)

        result = metrics.trace(original, .5)(nemu_capture_display, 1, 0, 0)
        snapshot = metrics.snapshot(1)
        self.assertEqual(result, 0)
        self.assertEqual(observed, [.5])
        self.assertEqual(snapshot["ipc_errors"], {})
        self.assertEqual(snapshot["native_latency"]["nemu_capture_display:resolution"]["count"], 1)

    def test_live_trace_preserves_retry_timeouts_and_capture_errors(self):
        import numpy as np
        from core.device.nemu_client import NemuClient, NemuIpcError
        from core.device.screenshot.nemu import NemuScreenshot
        calls = []
        fail_capture = True

        def nemu_capture_display(_connection, _display, length, width, height, pixels):
            if length == 0:
                width.contents.value = height.contents.value = 8
            elif fail_capture:
                raise asyncio.TimeoutError()
            else:
                pixels.contents[:] = bytes([127]) * length
            return 0

        def original_ipc(func, *args, timeout):
            calls.append(("resolution" if args[2] == 0 else "pixels", timeout))
            return func(*args)

        client = NemuClient.__new__(NemuClient)
        client.connect_id = 1
        client.display_id = 0
        client.lib = SimpleNamespace(nemu_capture_display=nemu_capture_display)
        client.ev_run_sync = original_ipc
        client.reconnect = lambda: calls.append(("reconnect", None))
        provider = NemuScreenshot.__new__(NemuScreenshot)
        provider.nemu_client = client
        provider.logger = SimpleNamespace(warning=lambda message: None)
        original_capture = provider.screenshot
        baas = SimpleNamespace(screenshot=SimpleNamespace(screenshot_instance=provider),
                               control=SimpleNamespace(control_instance=SimpleNamespace(nemu_client=client)))
        case = {"case_id": "test-case", "task_id": "group"}
        with tempfile.TemporaryDirectory() as directory:
            recorder = SimpleNamespace(directory=Path(directory), lock=threading.RLock(),
                                       capture=lambda *args, **kwargs: None)
            trace = LiveNemuTrace(baas, recorder, case).install()
            try:
                with self.assertRaises(NemuIpcError):
                    provider.screenshot()

                fail_capture = False
                frame = provider.screenshot()
                np.testing.assert_array_equal(frame, np.full((8, 8, 3), 127, dtype=np.uint8))
                self.assertIs(frame, trace.last_good)
                self.assertTrue(trace.shared_control_client)
                self.assertEqual(trace.metrics.empty, 0)
                self.assertEqual(trace.metrics.frames, 1)
                self.assertEqual(
                    [error["stage"] for error in trace.metrics.error_examples],
                    ["nemu_capture_display:pixels"] * 3,
                )
                self.assertEqual(calls, [
                    ("resolution", 0.5), ("pixels", 0.5), ("reconnect", None),
                    ("resolution", 1.0), ("pixels", 1.0), ("reconnect", None),
                    ("resolution", 2.0), ("pixels", 2.0),
                    ("resolution", 0.5), ("pixels", 0.5),
                ])
            finally:
                trace.close()
            self.assertEqual(provider.screenshot, original_capture)
            self.assertIs(client.ev_run_sync, original_ipc)


if __name__ == "__main__":
    unittest.main()
