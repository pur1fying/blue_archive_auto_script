import subprocess
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from core.device.scrcpy_client import ScrcpyClient, ScrcpyError


class ScrcpyConditionWaitTests(unittest.TestCase):
    def test_screenshot_wakes_immediately_on_frame_condition_without_sleep(self):
        client = object.__new__(ScrcpyClient)
        client._scrcpy_control_socket_lock = threading.Lock()
        cond = threading.Condition()
        fake_conn = SimpleNamespace(
            _frame_cond=cond,
            last_frame_time=0.0,
            last_frame=None,
            is_alive=lambda: True,
        )
        client.connection = fake_conn

        def deliver_frame():
            time.sleep(0.02)
            with cond:
                fake_conn.last_frame = np.zeros((4, 4, 3), dtype=np.uint8)
                fake_conn.last_frame_time = time.time() + 1.0
                cond.notify_all()

        t = threading.Thread(target=deliver_frame)
        t.start()
        with mock.patch("core.device.scrcpy_client.time.sleep", side_effect=AssertionError("busy sleep should not run")):
            img = client.screenshot()
        t.join()
        self.assertEqual(img.shape, (4, 4, 3))

    def test_screenshot_raises_when_stream_dies_during_wait(self):
        client = object.__new__(ScrcpyClient)
        client._scrcpy_control_socket_lock = threading.Lock()
        cond = threading.Condition()
        alive = {"value": True}
        fake_conn = SimpleNamespace(
            _frame_cond=cond,
            last_frame_time=0.0,
            last_frame=None,
            is_alive=lambda: alive["value"],
        )
        client.connection = fake_conn

        def kill_stream():
            time.sleep(0.02)
            with cond:
                alive["value"] = False
                cond.notify_all()

        t = threading.Thread(target=kill_stream)
        t.start()
        with self.assertRaises(ScrcpyError):
            client.screenshot()
        t.join()


@unittest.skipUnless(sys.platform == "darwin", "Darwin kqueue + POSIX semaphore tests")
class MacOSShmZeroWakeupTests(unittest.TestCase):
    def test_round_trip_and_stop_unblocks_blocked_waiters(self):
        import uuid
        from service.transport.base import ChannelClosed
        from service.transport.shm_macos import MacSharedMemorySession

        base = f"baas-test-shm-{uuid.uuid4().hex[:12]}"
        creator = MacSharedMemorySession(base, create=True)
        peer = MacSharedMemorySession(base, create=False)
        try:
            # Round-trip message wakes blocked reader promptly
            received = {}

            def reader():
                received["msg"] = peer.read_chunk("r2p", block=True)

            rt = threading.Thread(target=reader)
            rt.start()
            time.sleep(0.03)
            creator.write_chunk("r2p", b"hello-macos")
            rt.join(timeout=2.0)
            self.assertFalse(rt.is_alive())
            self.assertEqual(received["msg"], b"hello-macos")

            # stop() unblocks BOTH blocked POSIX sem_wait reader and wake_event writer
            wake_event = peer.new_wake_event()
            errors = []

            def wait_sem():
                try:
                    peer.read_chunk("r2p", block=True)
                except ChannelClosed as exc:
                    errors.append(("sem", exc))

            def wait_wake():
                try:
                    peer.wait_for_wake(wake_event)
                except ChannelClosed as exc:
                    errors.append(("wake", exc))

            t1 = threading.Thread(target=wait_sem)
            t2 = threading.Thread(target=wait_wake)
            t1.start()
            t2.start()
            time.sleep(0.03)
            t0 = time.monotonic()
            peer.stop()
            t1.join(timeout=1.0)
            t2.join(timeout=1.0)
            elapsed = time.monotonic() - t0
            self.assertFalse(t1.is_alive())
            self.assertFalse(t2.is_alive())
            self.assertLess(elapsed, 0.5)
            self.assertEqual({tag for tag, _ in errors}, {"sem", "wake"})
        finally:
            peer.close()
            creator.close()

    def test_owner_process_sigkill_unblocks_reader_via_kqueue(self):
        import uuid
        from service.transport.base import ChannelClosed
        from service.transport.shm_macos import MacSharedMemorySession

        base = f"baas-test-kill-{uuid.uuid4().hex[:12]}"
        dummy_owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        creator = MacSharedMemorySession(base, create=True, owner_pid=dummy_owner.pid)
        peer = MacSharedMemorySession(base, create=False)
        try:
            caught = []

            def blocked_reader():
                try:
                    peer.read_chunk("r2p", block=True)
                except ChannelClosed as exc:
                    caught.append(exc)

            t = threading.Thread(target=blocked_reader)
            t.start()
            time.sleep(0.05)
            t0 = time.monotonic()
            dummy_owner.kill()
            dummy_owner.wait(timeout=2.0)
            t.join(timeout=1.0)
            elapsed = time.monotonic() - t0
            self.assertFalse(t.is_alive())
            self.assertLess(elapsed, 0.5)
            self.assertEqual(len(caught), 1)
            self.assertIn("exited", str(caught[0]))
        finally:
            if dummy_owner.poll() is None:
                dummy_owner.kill()
                dummy_owner.wait(timeout=2.0)
            peer.close()
            creator.close()

    def test_legacy_peer_stop_word_without_sem_post_still_unblocks_reader(self):
        import struct
        import uuid
        from service.transport.base import ChannelClosed
        from service.transport.shm_macos import MacSharedMemorySession

        base = f"baas-test-legacy-{uuid.uuid4().hex[:12]}"
        creator = MacSharedMemorySession(base, create=True)
        peer = MacSharedMemorySession(base, create=False)
        try:
            caught = []

            def blocked_reader():
                try:
                    peer.read_chunk("r2p", block=True)
                except ChannelClosed as exc:
                    caught.append(exc)

            t = threading.Thread(target=blocked_reader)
            t.start()
            time.sleep(0.03)
            t0 = time.monotonic()
            # Simulate an older Rust peer that only sets header stop word without posting r2p_used.
            creator._view[36:40] = struct.pack("<I", 1)
            t.join(timeout=1.5)
            elapsed = time.monotonic() - t0
            self.assertFalse(t.is_alive())
            self.assertLess(elapsed, 0.8)
            self.assertEqual(len(caught), 1)
            self.assertIn("stopped", str(caught[0]))
        finally:
            peer.close()
            creator.close()


if __name__ == "__main__":
    unittest.main()
