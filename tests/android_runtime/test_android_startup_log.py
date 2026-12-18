"""Startup diagnostics survive rotation across stdout, stderr, and threads."""
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


BOOTSTRAP = (Path(__file__).resolve().parents[2] /
             "service/android/android_backend/bootstrap.py")


def load():
    spec = importlib.util.spec_from_file_location("startup_log_bootstrap", BOOTSTRAP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StartupLogTest(unittest.TestCase):
    def test_install_and_service_logs_share_only_the_bootstrap_clock(self):
        module = load()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "android-startup.log"
            sink = module._StartupLogSink(path, started_ns=0)
            try:
                original = io.StringIO()
                stream = module._StartupOutput(original, sink)
                native = "[+  6.2s] [probe] source selected\n"
                service = "2026-12-14 21:02:39  [INFO]  installed in 6s\n"
                with patch.object(module.time, "monotonic_ns", return_value=62_315_000_000):
                    stream.write(native + service + "  at 2026-12-14 21:02:39\n")
                self.assertEqual(path.read_text(), "+00:01:02.315 [probe] source selected\n"
                                 "+00:01:02.315 [INFO]  installed in 6s\n"
                                 "+00:01:02.315   at 2026-12-14 21:02:39\n")
                self.assertTrue(original.getvalue().startswith(native + service))
            finally:
                sink.close()

    def test_elapsed_seconds_align_with_millisecond_precision(self):
        offset = load()._startup_offset
        self.assertEqual([offset(x) for x in (83, 1000, 1240, 62315, 120000)],
                         ["+00:00:00.083", "+00:00:01.000", "+00:00:01.240", "+00:01:02.315", "+00:02:00.000"])

    def test_monotonic_prefix_is_shared_across_partial_and_multiline_writes(self):
        module = load()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "android-startup.log"
            sink = module._StartupLogSink(path, started_ns=1_000_000)
            try:
                with patch.object(module.time, "monotonic_ns", side_effect=[1_000_000, 12_000_000, 100_002_000_000]):
                    sink.write("loading ")
                    sink.write("config\nnext\n")
                    sink.write("trace\n  cause\n")
                self.assertEqual(path.read_text(), "+00:00:00.000 loading config\n+00:00:00.011 next\n"
                                 "+00:01:40.001 trace\n+00:01:40.001   cause\n")
            finally:
                sink.close()

    def test_bootstrap_reports_the_installation_failure_after_log_rotation(self):
        module = load()
        with tempfile.TemporaryDirectory() as directory:
            files = Path(directory) / "files"
            files.mkdir()

            def fail_installation(*_args):
                sys.stdout.write("x" * (4 * 1_048_576 + 1))
                sys.stdout.write("download finished\n")
                raise ConnectionError("original installation failure")

            with patch.object(sys, "stdout", io.StringIO()), \
                    patch.object(sys, "stderr", io.StringIO()), \
                    patch.object(module, "_configure_environment"), \
                    patch.object(module, "_ensure_backend_files", side_effect=fail_installation), \
                    patch.object(module, "_run_bootstrap_server"), \
                    patch.object(sys, "path", sys.path[:]):
                try:
                    result = module._start_once(files, files / "baas", 8190)
                    sys.stderr.flush()
                    self.assertEqual(result["error"], "original installation failure")
                    log = (files.parent / "cache/android-startup.log").read_text()
                    self.assertIn("ConnectionError: original installation failure", log)
                finally:
                    sys.stdout.sink.close()

    def test_stderr_retains_the_original_failure_after_stdout_rotates(self):
        module = load()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "android-startup.log"
            sink = module._StartupLogSink(path, max_bytes=16)
            stdout_original, stderr_original = io.StringIO(), io.StringIO()
            stdout = module._StartupOutput(stdout_original, sink)
            stderr = module._StartupOutput(stderr_original, sink)
            try:
                stdout.write("download progress\n")
                stdout.write("download complete\n")
                self.assertEqual(stderr.write("original failure\n"), 17)
                stdout.flush()
                stderr.flush()
                self.assertRegex(path.read_text(), r"^\+\d{2}:\d{2}:\d{2}\.\d{3} original failure\n$")
                self.assertRegex(path.with_name(path.name + ".1").read_text(), r"^\+\d{2}:\d{2}:\d{2}\.\d{3} download complete\n$")
                self.assertEqual(stdout_original.getvalue(), "download progress\ndownload complete\n")
                self.assertEqual(stderr_original.getvalue(), "original failure\n")
            finally:
                sink.close()

    def test_both_streams_count_utf8_bytes_and_share_the_current_file(self):
        module = load()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "android-startup.log"
            sink = module._StartupLogSink(path, max_bytes=24)
            clock = patch.object(module.time, "monotonic_ns", return_value=sink.started_ns)
            clock.start()
            self.addCleanup(clock.stop)
            stdout = module._StartupOutput(io.StringIO(), sink)
            stderr = module._StartupOutput(io.StringIO(), sink)
            try:
                stdout.write("下载")
                stderr.write("完成")
                stdout.write("next\n")
                stderr.write("error\n")
                stderr.flush()
                self.assertRegex(path.with_name(path.name + ".1").read_text(), r"^\+\d{2}:\d{2}:\d{2}\.\d{3} 下载完成$")
                self.assertRegex(path.read_text(), r"^\+\d{2}:\d{2}:\d{2}\.\d{3} next\n\+\d{2}:\d{2}:\d{2}\.\d{3} error\n$")
            finally:
                sink.close()

    def test_concurrent_streams_never_write_to_a_closed_rotated_file(self):
        module = load()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "android-startup.log"
            sink = module._StartupLogSink(path, max_bytes=64)
            errors = []
            barrier = threading.Barrier(2)

            def write_output(name):
                output = module._StartupOutput(io.StringIO(), sink)
                try:
                    barrier.wait(timeout=2)
                    for index in range(100):
                        output.write("%s %s\n" % (name, index))
                        output.flush()
                except Exception as error:
                    errors.append(error)

            workers = [threading.Thread(target=write_output, args=(name,))
                       for name in ("stdout", "stderr")]
            try:
                for worker in workers:
                    worker.start()
                for worker in workers:
                    worker.join(timeout=5)
                self.assertFalse(any(worker.is_alive() for worker in workers))
                self.assertEqual(errors, [])
                output = module._StartupOutput(io.StringIO(), sink)
                output.write("final failure\n")
                output.flush()
                self.assertIn("final failure\n", path.read_text())
            finally:
                sink.close()

    def test_failed_rotation_does_not_truncate_existing_diagnostics(self):
        module = load()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "android-startup.log"
            sink = module._StartupLogSink(path, max_bytes=8)
            output = module._StartupOutput(io.StringIO(), sink)
            try:
                output.write("first error\n")
                with patch.object(module.os, "replace", side_effect=OSError("busy")):
                    output.write("second error\n")
                output.flush()
                self.assertRegex(path.read_text(), r"^\+\d{2}:\d{2}:\d{2}\.\d{3} first error\n\+\d{2}:\d{2}:\d{2}\.\d{3} second error\n$")
            finally:
                sink.close()


if __name__ == "__main__":
    unittest.main()
