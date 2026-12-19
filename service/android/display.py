"""Display resize ownership for legacy Android sessions."""

from __future__ import annotations

import os
import threading
from typing import Any, Optional

from core.utils import android_u2_serial, is_android_native_capture, is_android_runtime


class DisplayResizeGuard:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_count = 0
        self._restore_command = "wm size reset"

    @staticmethod
    def _target_size() -> Optional[str]:
        return os.getenv("BAAS_ANDROID_WM_SIZE", "").strip() or None

    @staticmethod
    def _serial() -> str:
        return android_u2_serial()

    @staticmethod
    def _shell(command: str) -> Any:
        import uiautomator2 as u2

        serial = DisplayResizeGuard._serial()
        target = serial if serial.startswith(("http://", "https://")) else f"http://{serial}"
        return u2.connect(target).shell(command)

    def activate(self, logger=None) -> None:
        if not is_android_runtime() or is_android_native_capture():
            return
        target_size = self._target_size()
        if target_size is None:
            return
        with self._lock:
            self._active_count += 1
            if self._active_count != 1:
                return
        try:
            current = self._shell("wm size")
            if logger is not None:
                logger.info(f"Android display size before BAAS run: {current}")
                logger.info(f"Set Android display size to {target_size}.")
            self._shell(f"wm size {target_size}")
        except Exception as exc:
            with self._lock:
                self._active_count = max(0, self._active_count - 1)
            if logger is not None:
                logger.warning("Failed to set Android display size; continue without resizing.")
                logger.warning(exc)

    def release(self, logger=None) -> None:
        if not is_android_runtime() or is_android_native_capture():
            return
        with self._lock:
            if self._active_count <= 0:
                return
            self._active_count -= 1
            if self._active_count != 0:
                return
        try:
            if logger is not None:
                logger.info("Reset Android display size after BAAS run.")
            self._shell("wm size reset")
        except Exception as exc:
            if logger is not None:
                logger.error("Failed to reset Android display size.")
                logger.error(exc)

    def force_restore(self, logger=None) -> None:
        if not is_android_runtime() or is_android_native_capture():
            return
        with self._lock:
            self._active_count = 0
        try:
            if logger is not None:
                logger.info("Force reset Android display size after BAAS run.")
            self._shell(self._restore_command)
        except Exception as exc:
            if logger is not None:
                logger.error("Failed to force reset Android display size.")
                logger.error(exc)
