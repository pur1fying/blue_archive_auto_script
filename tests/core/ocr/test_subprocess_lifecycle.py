"""Regression tests for the OCR server subprocess lifecycle.

A failed OCR start must not leave BAAS_ocr_server behind: an orphaned server
holds the executable locked (Windows repository updates then fail with local
removal errors) and keeps the OCR port occupied. These tests drive the real
Client/Baas_ocr code with a fake server process that mimics the shipped
server's stdin protocol and HTTP readiness behavior.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
from unittest import mock

_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.exception import OcrInternalError
from core.ocr import ocr as ocr_module
from core.ocr.baas_ocr_client import Client as client_module
from core.ocr.baas_ocr_client import android_client as android_client_module

FAKE_SERVER = r"""
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

mode = sys.argv[1]
port = int(sys.argv[2])

if mode == "exits_early":
    sys.exit(3)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/":
            # The shipped server has no GET / route; readiness accepts 404.
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        if length:
            self.rfile.read(length)
        if mode == "init_fail" and self.path == "/init_model":
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"Protobuf parsing failed")
            return
        if self.path in ("/ocr", "/ocr_for_single_line"):
            # test_models() runs one recognition per language during init.
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"text": "", "char_scores": [], "time": 1}')
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"time": 1}')


if mode == "no_listen":
    # Accept stdin but never bind: the readiness wait must time out.
    threading.Event().wait()

server = HTTPServer(("127.0.0.1", port), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
print("READY", port, flush=True)
while True:
    line = sys.stdin.readline()
    if not line:
        break
    if line.strip() == "exit":
        if mode == "ignore_exit":
            continue
        break
sys.exit(0)
"""


class _FastClock:
    """Monotonic clock that expires any deadline after one iteration."""

    def __init__(self):
        self.calls = 0

    def monotonic(self):
        self.calls += 1
        return 0.0 if self.calls == 1 else 1000.0

    def sleep(self, _seconds):
        pass


class _Logger:
    def __init__(self):
        self.warnings = []

    def info(self, message, *args, **kwargs):
        pass

    def error(self, message, *args, **kwargs):
        pass

    def warning(self, message, *args, **kwargs):
        self.warnings.append(str(message))

    def section(self, title, *args, **kwargs):
        pass

    def kv(self, key, value, *args, **kwargs):
        pass


class OcrSubprocessLifecycleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._cleanup_tmp_dir)
        self._bin = os.path.join(self._tmp.name, "bin")
        os.makedirs(os.path.join(self._bin, "config"))
        self._port = self._free_port()
        config = {
            "ocr": {"server": {"host": "127.0.0.1", "port": self._port}},
            "log": {"flush_interval": 1000},
        }
        with open(
            os.path.join(self._bin, "config", "global_setting.json"),
            "w",
            encoding="utf-8",
        ) as handle:
            json.dump(config, handle)
        # The executable existence check only needs a file; the spawn itself
        # is redirected to the fake server below. The name must follow the
        # platform-specific executable_name (BAAS_ocr_server.exe on Windows,
        # BAAS_ocr_server on Linux/macOS).
        with open(
            os.path.join(self._bin, client_module.BaasOcrClient.executable_name),
            "wb",
        ) as handle:
            handle.write(b"MZ")
        self._fake = os.path.join(self._tmp.name, "fake_server.py")
        with open(self._fake, "w", encoding="utf-8") as handle:
            handle.write(FAKE_SERVER)
        self._spawned = []
        self.addCleanup(self._kill_spawned)

    @staticmethod
    def _free_port():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def _kill_spawned(self):
        for process in self._spawned:
            if process.poll() is None:
                try:
                    process.kill()
                    process.wait(timeout=5)
                except Exception:
                    pass

    def _cleanup_tmp_dir(self):
        # Windows can hold directory handles briefly after a child process
        # exits (or while security software scans the area). Retry instead
        # of failing an otherwise passing test; a leftover temp directory
        # is harmless.
        for attempt in range(5):
            try:
                self._tmp.cleanup()
                return
            except PermissionError:
                time.sleep(0.5 * (attempt + 1))
        warnings.warn(
            f"temporary directory {self._tmp.name} could not be removed",
            RuntimeWarning,
            stacklevel=1,
        )

    def _install_fake_spawn(self, mode):
        real_popen = subprocess.Popen
        exe_name = client_module.BaasOcrClient.executable_name

        def fake_popen(exe, *args, **kwargs):
            command = exe if isinstance(exe, (list, tuple)) else [exe]
            first = str(command[0]) if command else ""
            if not first.endswith(exe_name):
                # Only intercept the OCR server spawn; helper commands such
                # as the Linux chmod run must reach the real Popen.
                return real_popen(exe, *args, **kwargs)
            process = real_popen(
                [sys.executable, "-u", self._fake, mode, str(self._port)],
                **kwargs,
            )
            self._spawned.append(process)
            return process

        patcher = mock.patch.object(client_module.subprocess, "Popen", fake_popen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _patch_server_folder(self):
        patcher = mock.patch.object(
            client_module.BaasOcrClient, "server_folder_path", self._bin
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _new_baas_ocr(self):
        """A Baas_ocr instance whose client is constructed but not started."""
        self._patch_server_folder()
        instance = ocr_module.Baas_ocr.__new__(ocr_module.Baas_ocr)
        instance.logger = _Logger()
        instance.client = client_module.BaasOcrClient()
        return instance

    def _make_ocr(self, mode):
        self._install_fake_spawn(mode)
        self._patch_server_folder()
        return ocr_module.Baas_ocr(logger=_Logger(), ocr_needed=["en-us"])

    def test_init_failure_reaps_server_child(self):
        # Model initialization fails after the server started (the Issue #161
        # "Protobuf parsing failed" shape). The child must not survive.
        instance = self._new_baas_ocr()
        self._install_fake_spawn("init_fail")
        with self.assertRaises(OcrInternalError) as ctx:
            instance._init_client(["en-us"])
        self.assertIn("Init Model Error", str(ctx.exception))
        self.assertEqual(len(self._spawned), 1)
        process = self._spawned[0]
        self.assertIsNotNone(process.wait(timeout=10))
        self.assertIsNone(instance.client.server_process)

    def test_start_timeout_reaps_server_child(self):
        instance = self._new_baas_ocr()
        self._install_fake_spawn("no_listen")
        with mock.patch.object(client_module, "time", _FastClock()):
            with self.assertRaises(RuntimeError):
                instance.client.start_server()
        self.assertEqual(len(self._spawned), 1)
        process = self._spawned[0]
        self.assertIsNotNone(process.wait(timeout=10))
        self.assertIsNone(instance.client.server_process)

    def test_start_failure_preserves_original_exception(self):
        instance = self._new_baas_ocr()
        self._install_fake_spawn("exits_early")
        with self.assertRaises(RuntimeError) as ctx:
            instance.client.start_server()
        self.assertIn("exited before becoming ready", str(ctx.exception))
        self.assertIsNone(instance.client.server_process)
        self.assertIsNotNone(self._spawned[0].wait(timeout=5))

    def test_stop_server_is_idempotent(self):
        instance = self._make_ocr("ok")
        instance.client.stop_server()
        instance.client.stop_server()
        instance.client.stop_server()
        self.assertIsNotNone(self._spawned[0].wait(timeout=10))
        self.assertIsNone(instance.client.server_process)

    def test_stop_server_without_start_is_noop(self):
        instance = self._new_baas_ocr()
        instance.client.stop_server()
        self.assertEqual(self._spawned, [])

    def test_stop_server_forces_unresponsive_server(self):
        instance = self._make_ocr("ignore_exit")
        started = time.time()
        instance.client.stop_server(timeout=1)
        # Bounded: the graceful wait plus the force path, not the old
        # unbounded TimeoutExpired with a surviving child.
        self.assertLess(time.time() - started, 10)
        self.assertIsNotNone(self._spawned[0].wait(timeout=10))
        self.assertIsNone(instance.client.server_process)

    def test_stop_server_when_server_already_dead(self):
        instance = self._make_ocr("ok")
        self._spawned[0].kill()
        self._spawned[0].wait(timeout=5)
        instance.client.stop_server()
        self.assertIsNone(instance.client.server_process)

    def test_baas_ocr_close_stops_server(self):
        instance = self._make_ocr("ok")
        instance.close()
        instance.close()
        self.assertIsNotNone(self._spawned[0].wait(timeout=10))
        self.assertIsNone(instance.client.server_process)

    def test_stop_server_keeps_reference_when_force_fails(self):
        # A server that cannot be terminated must keep the process handle so
        # the caller can retry; the error names the pid.
        instance = self._make_ocr("ignore_exit")
        process = self._spawned[0]
        with mock.patch.object(
            client_module.BaasOcrClient, "_force_stop", return_value=False
        ):
            with self.assertRaises(RuntimeError) as ctx:
                instance.client.stop_server(timeout=1)
        self.assertIn(str(process.pid), str(ctx.exception))
        self.assertIs(instance.client.server_process, process)
        # A later stop can still reap the process once the patch is lifted.
        instance.client.stop_server(timeout=1)
        self.assertIsNotNone(process.wait(timeout=10))
        self.assertIsNone(instance.client.server_process)

    def test_discard_server_keeps_reference_when_unkillable(self):
        instance = self._new_baas_ocr()
        fake_process = mock.MagicMock()
        fake_process.poll.return_value = None
        fake_process.wait.side_effect = subprocess.TimeoutExpired(
            cmd="fake", timeout=2
        )
        instance.client.server_process = fake_process
        with mock.patch.object(
            client_module.BaasOcrClient, "_force_stop", return_value=False
        ):
            self.assertFalse(instance.client._discard_server())
        self.assertIs(instance.client.server_process, fake_process)

    def test_init_failure_original_exception_survives_cleanup_error(self):
        # Cleanup errors must never replace the original OCR exception.
        instance = self._new_baas_ocr()
        self._install_fake_spawn("init_fail")
        with mock.patch.object(
            client_module.BaasOcrClient,
            "stop_server",
            side_effect=RuntimeError("cleanup exploded"),
        ):
            with self.assertRaises(OcrInternalError) as ctx:
                instance._init_client(["en-us"])
        self.assertIn("Init Model Error", str(ctx.exception))

    def test_init_failure_residual_thread_handle_preserves_original_exception(self):
        # Android runtime stores a threading.Thread (no .pid attribute) in
        # server_process; logging a residual handle must never raise
        # AttributeError and mask the original OCR initialization error.
        instance = self._new_baas_ocr()
        self._install_fake_spawn("init_fail")
        fake_thread = threading.Thread(name="baas-ocr-android-server")

        def fail_cleanup(client_self, timeout=10):
            client_self.server_process = fake_thread
            raise RuntimeError("thread did not exit")

        with mock.patch.object(
            client_module.BaasOcrClient, "stop_server", fail_cleanup
        ):
            with self.assertRaises(OcrInternalError) as ctx:
                instance._init_client(["en-us"])
        self.assertIn("Init Model Error", str(ctx.exception))
        self.assertTrue(
            any("could not be released" in msg for msg in instance.logger.warnings)
        )

    def test_android_keeps_probing_after_launcher_returns(self):
        client = android_client_module.BaasOcrClient.__new__(android_client_module.BaasOcrClient)
        client._android_server_thread = mock.Mock()
        client._android_server_thread.is_alive.return_value = False
        client._android_server_lib = object()
        client.config = mock.Mock(base_url="http://localhost")
        with mock.patch.object(android_client_module, "_is_android_runtime", return_value=True), \
                mock.patch.object(client_module.requests, "get", return_value=mock.Mock(status_code=404)) as probe:
            client._wait_for_server()
            probe.assert_called_once()
            client._android_server_lib = None
            self.assertFalse(client._is_server_alive())

    def test_android_client_stop_server_accepts_timeout(self):
        # Subclass stop_server must accept and forward timeout for API parity.
        client = android_client_module.BaasOcrClient.__new__(
            android_client_module.BaasOcrClient
        )
        client.server_process = None
        client._android_server_lib = None
        client._android_server_thread = None
        client._android_dependency_libs = []
        with mock.patch.object(
            android_client_module, "_is_android_runtime", return_value=False
        ), mock.patch.object(
            client_module.BaasOcrClient, "stop_server"
        ) as base_stop:
            client.stop_server(timeout=3)
        base_stop.assert_called_once_with(timeout=3)


if __name__ == "__main__":
    unittest.main()
