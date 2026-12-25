"""Darwin adapter for BAASSHM1; uses the same slots/frames as Windows.

Only the platform primitives differ. The wire decoder, stream routing, byte
budgets, and backpressure remain those of the backend's shared-memory transport.
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import mmap
import os
import select
import threading
import time

from .base import ChannelClosed
from .shm_native import (
    SharedMemorySession as _WindowsSession,
    HEADER, MAGIC, VERSION, HEADER_BYTES, SLOT_COUNT, SLOT_BYTES,
    MAX_PAYLOAD_BYTES, MAPPING_BYTES, _U32,
)

_LIBC = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
# Darwin declares shm_open as variadic too. Declaring mode as a fixed argument
# passes it in the wrong location on Apple Silicon and creates mode-000 objects.
_LIBC.shm_open.argtypes = [ctypes.c_char_p, ctypes.c_int]
_LIBC.shm_open.restype = ctypes.c_int
_LIBC.shm_unlink.argtypes = [ctypes.c_char_p]
_LIBC.shm_unlink.restype = ctypes.c_int
# sem_open is variadic: two required arguments, followed by mode/value on create.
_LIBC.sem_open.argtypes = [ctypes.c_char_p, ctypes.c_int]
_LIBC.sem_open.restype = ctypes.c_void_p
for _name in ("sem_wait", "sem_trywait", "sem_post", "sem_close"):
    getattr(_LIBC, _name).argtypes = [ctypes.c_void_p]
    getattr(_LIBC, _name).restype = ctypes.c_int
_LIBC.sem_unlink.argtypes = [ctypes.c_char_p]
_LIBC.sem_unlink.restype = ctypes.c_int
_SUFFIXES = {"r2p_free": "_rf", "r2p_used": "_ru", "p2r_free": "_pf", "p2r_used": "_pu"}


def object_name(base: str) -> bytes:
    if not base or len(base) > 120 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in base):
        raise ValueError("Shared-memory name must be an ASCII identifier")
    # Keep the longest name below Darwin's 31-byte semaphore name limit.
    return ("/baas_" + hashlib.sha256(base.encode("ascii")).hexdigest()[:20]).encode("ascii")


def _error(operation: str) -> OSError:
    number = ctypes.get_errno()
    return OSError(number, f"Shared memory {operation}: {os.strerror(number)}")


class MacSharedMemorySession(_WindowsSession):
    def __init__(self, base: str, *, create: bool = False, owner_pid: int | None = None) -> None:
        self.base = base
        self._closed = False
        self._stop_signaled = False
        self._local_stopping = False
        self._view = None
        self._fd = None
        self._owner_queue = None
        self._owner_dead = False
        self._owner_lock = threading.Lock()
        self._stop_r = None
        self._stop_w = None
        self._stop_pipe_notified = False
        self._watcher_thread = None
        self._wake_events: list[threading.Semaphore] = []
        self._semaphores = {}
        self._owned_names = []
        self._owns_mapping_name = False
        self._name = object_name(base)
        self._indices = {(d, r): 0 for d in ("r2p", "p2r") for r in ("read", "write")}
        try:
            flags = os.O_RDWR | (os.O_CREAT | os.O_EXCL if create else 0)
            fd = _LIBC.shm_open(self._name, flags, ctypes.c_uint(0o600))
            if fd < 0:
                raise _error("shm_open")
            self._fd = fd
            os.set_inheritable(fd, False)
            self._owns_mapping_name = create
            if create:
                os.ftruncate(fd, MAPPING_BYTES)
            stat = os.fstat(fd)
            page_bytes = os.sysconf("SC_PAGE_SIZE")
            rounded_bytes = ((MAPPING_BYTES + page_bytes - 1) // page_bytes) * page_bytes
            # Darwin reports the shm object's page-rounded allocation size (16K
            # pages on Apple Silicon, commonly 4K on Intel), not ftruncate's size.
            if stat.st_uid != os.getuid() or not MAPPING_BYTES <= stat.st_size <= rounded_bytes:
                raise ValueError("Shared-memory mapping has invalid ownership or size")
            self._view = mmap.mmap(fd, MAPPING_BYTES, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ | mmap.PROT_WRITE)
            if create:
                self._write(0, HEADER.pack(MAGIC, VERSION, HEADER_BYTES, SLOT_COUNT, SLOT_BYTES,
                                          MAX_PAYLOAD_BYTES, owner_pid or os.getpid()))
            header = HEADER.unpack(self._read(0, HEADER.size))
            if header[:6] != (MAGIC, VERSION, HEADER_BYTES, SLOT_COUNT, SLOT_BYTES, MAX_PAYLOAD_BYTES):
                raise ValueError("Shared-memory header does not match protocol version 1")
            self.owner_pid = header[6]
            self._stop_r, self._stop_w = os.pipe()
            os.set_inheritable(self._stop_r, False)
            os.set_inheritable(self._stop_w, False)
            self._owner_queue = select.kqueue()
            self._owner_queue.control([
                select.kevent(self.owner_pid, filter=select.KQ_FILTER_PROC,
                              flags=select.KQ_EV_ADD | select.KQ_EV_ENABLE,
                              fflags=select.KQ_NOTE_EXIT),
                select.kevent(self._stop_r, filter=select.KQ_FILTER_READ,
                              flags=select.KQ_EV_ADD | select.KQ_EV_ENABLE),
            ], 0, 0)
            for key, suffix in _SUFFIXES.items():
                name = self._name + suffix.encode("ascii")
                initial = SLOT_COUNT if key.endswith("free") else 0
                handle = (_LIBC.sem_open(name, os.O_CREAT | os.O_EXCL,
                                        ctypes.c_uint(0o600), ctypes.c_uint(initial)) if create else
                          _LIBC.sem_open(name, 0))
                if handle is None or handle == ctypes.c_void_p(-1).value:
                    raise _error("sem_open")
                self._semaphores[key] = handle
                if create:
                    self._owned_names.append(name)
            if not create:
                # Every handle is now open on both sides. Names can go away even
                # while mappings/sem handles remain live, avoiding crash orphans.
                _LIBC.shm_unlink(self._name)
                for suffix in _SUFFIXES.values():
                    _LIBC.sem_unlink(self._name + suffix.encode("ascii"))
                # Tell the creator not to unlink the same names again on close:
                # a new generation may already have reused them by that time.
                self._write(40, _U32.pack(1))
            self._watcher_thread = threading.Thread(
                target=self._watch_owner_and_stop,
                name="baas-shm-macos-watcher",
                daemon=True,
            )
            self._watcher_thread.start()
        except BaseException:
            self.close()
            raise

    def _read(self, offset: int, length: int) -> bytes:
        return self._view[offset:offset + length]

    def _write(self, offset: int, payload: bytes) -> None:
        self._view[offset:offset + len(payload)] = payload

    def new_wake_event(self):
        event = threading.Semaphore(0)
        with self._owner_lock:
            self._wake_events.append(event)
            already_stopping = self._closed or self._stop_signaled or self._owner_dead
        if already_stopping:
            event.release()
        return event

    def wake(self, event) -> None:
        event.release()

    def wait_for_wake(self, event) -> None:
        self._acquire(event, 0xFFFFFFFF)

    def _wake_all_waiters(self, *, wake_peer: bool = False) -> None:
        with self._owner_lock:
            if self._closed:
                return
            events = list(self._wake_events)
            sem_keys = ["r2p_used"]
            if wake_peer or self._owns_mapping_name:
                sem_keys.append("p2r_used")
            handles = [self._semaphores[k] for k in sem_keys if k in self._semaphores]
        for event in events:
            event.release()
        for handle in handles:
            _LIBC.sem_post(handle)

    def _watch_owner_and_stop(self) -> None:
        queue = self._owner_queue
        if queue is None:
            return
        while True:
            try:
                # 250ms timeout preserves compatibility with older peers that set
                # the shared stop word without posting r2p_used, while cutting
                # idle wakeups from 1000+/s to 4/s.
                events = queue.control(None, 2, 0.25)
            except InterruptedError:
                continue
            except (OSError, ValueError):
                return
            if not events:
                view = self._view
                if self._closed or self._stop_signaled or self._local_stopping:
                    return
                if view is not None:
                    try:
                        if _U32.unpack(view[36:40])[0]:
                            self._wake_all_waiters()
                            return
                    except (ValueError, BufferError):
                        return
                continue
            for ev in events:
                if ev.filter == select.KQ_FILTER_PROC:
                    with self._owner_lock:
                        self._owner_dead = True
                    self._wake_all_waiters()
                    return
                if ev.filter == select.KQ_FILTER_READ:
                    if self._stop_signaled:
                        self._wake_all_waiters()
                    return

    def _check_live(self) -> None:
        if self._closed or self._stop_signaled or _U32.unpack(self._read(36, 4))[0]:
            raise ChannelClosed("Shared-memory session stopped")
        if self._owner_dead:
            raise ChannelClosed("Shared-memory owner process exited")

    def _acquire(self, semaphore, timeout: int) -> bool:
        self._check_live()
        if isinstance(semaphore, threading.Semaphore):
            if semaphore.acquire(blocking=False):
                self._check_live()
                return True
            if timeout == 0:
                return False
            if timeout == 0xFFFFFFFF:
                # Unblocked instantaneously by wake(), stop(), or owner-exit watcher.
                semaphore.acquire()
                self._check_live()
                return True
            deadline = time.monotonic() + timeout / 1000
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                if semaphore.acquire(timeout=min(remaining, 0.05)):
                    self._check_live()
                    return True
                self._check_live()

        result = _LIBC.sem_trywait(semaphore)
        if result == 0:
            self._check_live()
            return True
        if ctypes.get_errno() not in (errno.EAGAIN, errno.EINTR):
            raise _error("sem_trywait")
        if timeout == 0:
            return False

        if timeout == 0xFFFFFFFF:
            # Block in kernel with zero idle wakeups; stop() and the kqueue
            # owner-exit watcher post this semaphore after flagging shutdown.
            while True:
                self._check_live()
                res = _LIBC.sem_wait(semaphore)
                if res == 0:
                    self._check_live()
                    return True
                if ctypes.get_errno() == errno.EINTR:
                    continue
                raise _error("sem_wait")

        deadline = time.monotonic() + timeout / 1000
        delay = 0.001
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, 0.02)
            self._check_live()
            res = _LIBC.sem_trywait(semaphore)
            if res == 0:
                self._check_live()
                return True
            if ctypes.get_errno() not in (errno.EAGAIN, errno.EINTR):
                raise _error("sem_trywait")

    def _release(self, key: str) -> None:
        if _LIBC.sem_post(self._semaphores[key]) != 0:
            raise _error("sem_post")

    def stop(self) -> None:
        with self._owner_lock:
            if self._closed:
                return
            self._stop_signaled = True
            stop_w = self._stop_w if not self._stop_pipe_notified else None
            if stop_w is not None:
                self._stop_pipe_notified = True
            view = self._view
        if view is not None:
            try:
                view[36:40] = _U32.pack(1)
            except (ValueError, BufferError):
                pass
        if stop_w is not None:
            try:
                os.write(stop_w, b"\x01")
            except OSError:
                pass
        self._wake_all_waiters(wake_peer=True)

    def close(self) -> None:
        """Call only after stopping and joining all workers, like the Win32 peer."""
        if self._closed:
            return
        with self._owner_lock:
            self._local_stopping = True
            stop_w = self._stop_w if not self._stop_pipe_notified else None
            if stop_w is not None:
                self._stop_pipe_notified = True
        if stop_w is not None:
            try:
                os.write(stop_w, b"\x01")
            except OSError:
                pass
        watcher = self._watcher_thread
        self._watcher_thread = None
        if watcher is not None and watcher.is_alive() and watcher is not threading.current_thread():
            watcher.join(timeout=2.0)
        with self._owner_lock:
            self._closed = True
            stop_r, self._stop_r = self._stop_r, None
            stop_w, self._stop_w = self._stop_w, None
            queue, self._owner_queue = self._owner_queue, None
        for fd in (stop_r, stop_w):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if queue is not None:
            queue.close()
        if self._view is not None:
            if _U32.unpack(self._read(40, 4))[0]:
                self._owns_mapping_name = False
                self._owned_names.clear()
            self._view.close()
            self._view = None
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        for handle in self._semaphores.values():
            _LIBC.sem_close(handle)
        self._semaphores.clear()
        for name in self._owned_names:
            _LIBC.sem_unlink(name)
        if self._owns_mapping_name:
            _LIBC.shm_unlink(self._name)
