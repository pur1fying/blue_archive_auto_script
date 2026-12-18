"""Verify the service side independently of the WebView and cache."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import importlib.util
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2] / "service/android/android_backend"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


archive = load("launch_log")
bootstrap = load("bootstrap")


@unittest.skipIf(os.name == "nt", "Android and Unix share flock")
class AndroidLaunchLogTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.files = Path(temp.name)
        self.logs = self.files / "logs/launches"
        self.logs.mkdir(parents=True)
        self.marker = self.files / "logs/.active-launch"
        self.path = self.new_launch(0)
        self.writer = archive.LaunchLog(self.files, bootstrap._startup_offset)

    def new_launch(self, second):
        path = self.logs / f"baas-20261215-1200{second:02d}-000-12345678.log"
        path.touch()
        self.marker.write_text(path.name)
        return path

    def test_cache_rotation_and_backend_restarts_do_not_reset_the_launch_clock(self):
        start = int(datetime(2026, 12, 15, 12, tzinfo=timezone.utc).timestamp())
        with patch.object(archive.time, "time_ns", return_value=(start + 65) * 10**9 + 8_000_000), \
                patch.object(archive.time, "monotonic_ns", return_value=100_000_000_000):
            for _ in range(2):
                writer = archive.LaunchLog(self.files, bootstrap._startup_offset)
                sink = bootstrap._StartupLogSink(self.files / "cache.log", max_bytes=32, archive=writer)
                try:
                    sink.write("下载")
                    sink.write("完成\nfirst\n")
                    sink.write("second\n  detail")
                finally:
                    sink.close()
            self.assertEqual(self.path.read_text(), (
                "+00:01:05.008 下载完成\n+00:01:05.008 first\n"
                "+00:01:05.008 second\n+00:01:05.008   detail\n"
            ) * 2)
            new = self.new_launch(5)
            writer.record("global", "INFO", "still running")
            self.assertEqual(new.read_text(), "+00:01:00.008 [global] [INFO] still running\n")

    def test_background_tasks_are_captured_once_and_invalid_paths_are_ignored(self):
        class Manager:
            def _normalize_record(self, record, scope):
                return {"scope": scope, "message": record, "level": "INFO"}

        root = logging.getLogger()
        previous = root.handlers[:]
        try:
            self.writer.attach(Manager)
            self.writer.attach(Manager)
            value = Manager()._normalize_record("执行", "config:test")
            self.assertEqual(value["message"], "执行")
            self.assertEqual(self.path.read_text().count("[config:test] [INFO] 执行"), 1)
            self.marker.write_text("../other.log")
            self.writer.record("global", "INFO", "ignored")
            self.assertNotIn("ignored", self.path.read_text())
            self.assertFalse((self.files / "logs/other.log").exists())
        finally:
            for handler in root.handlers[:]:
                if handler not in previous:
                    root.removeHandler(handler)

    def test_concurrent_writers_use_the_shared_lock(self):
        writers = [archive.LaunchLog(self.files, bootstrap._startup_offset) for _ in range(4)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(lambda n: writers[n % 4].record("test", "INFO", str(n)), range(200)))
        lines = self.path.read_text().splitlines()
        self.assertEqual(len(lines), 200)
        self.assertEqual({int(line.split()[-1]) for line in lines}, set(range(200)))

    def test_compaction_keeps_newest_lines_and_the_file_on_replace_failure(self):
        append = lambda data: archive._append(self.path, data, limit=14, headroom=0)
        append("丢掉\n留住\n".encode())
        append(b"new\n")
        self.assertEqual(self.path.read_text(), "留住\nnew\n")
        with patch.object(archive.os, "replace", side_effect=OSError("full disk")):
            with self.assertRaises(OSError):
                append(b"older record than limit\nend\n")
        self.assertEqual(self.path.read_text(), "留住\nnew\n")
        self.assertEqual(list(self.logs.iterdir()), [self.path])
        append(b"older record than limit\nend\n")
        self.assertEqual(self.path.read_bytes(), b"end\n")
        self.assertEqual(archive._newest("丢掉留住\n".encode(), 8), "留住\n".encode())

    def test_exact_limit_in_bytes(self):
        self.assertEqual(archive.MAX_BYTES, 100_000_000)
        with self.path.open("wb") as file:
            file.write(b"old\n")
            file.seek(archive.MAX_BYTES - 6)
            file.write(b"\nkeep\n")
        archive._append(self.path, b"tail\n")
        self.assertEqual(self.path.read_bytes(), b"keep\ntail\n")
