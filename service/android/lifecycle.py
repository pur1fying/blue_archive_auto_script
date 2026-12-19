"""Android profile selection, task readiness and service restart."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from typing import Any, Dict, Optional

from core.utils import is_android_runtime


class AndroidLifecycle:
    def __init__(self):
        self.active_config_id: Optional[str] = None
        self._restart_scheduled = False

    @staticmethod
    async def ensure_ocr_ready(runtime):
        if not is_android_runtime():
            return
        for _ in range(600):
            if runtime.is_all_data_initialized:
                break
            await asyncio.sleep(0.1)
        if not runtime.is_all_data_initialized or runtime._main.ocr is None:
            raise RuntimeError("Android OCR initialization failed. Check the global OCR log before starting tasks.")
        for session in list(runtime._sessions.values()):
            session.baas.set_ocr(runtime._main.ocr)

    def set_active_config(self, config_id: str) -> Dict[str, Any]:
        self.active_config_id = config_id
        return {"status": "ok", "config_id": config_id}

    async def toggle_active_config(self, runtime, set_log=None) -> Dict[str, Any]:
        """Toggle the active Android config while preserving provider log wiring."""
        config_id = self.active_config_id
        if not config_id:
            config_ids = runtime._list_config_ids_sync()
            config_id = config_ids[0] if config_ids else None
        if not config_id:
            return {"status": "no-config"}
        running = bool(runtime.current_status().get(config_id, {}).get("running"))
        if running:
            result = await runtime.stop_scheduler(config_id)
            return {"status": "stopped", "config_id": config_id, "data": result}
        result = await runtime.start_scheduler(config_id, set_log=set_log)
        return {"status": "started", "config_id": config_id, "data": result}

    def with_restart(self, result: Dict[str, Any]) -> Dict[str, Any]:
        if not (is_android_runtime() and result.get("restart_required")):
            return result
        delay = max(0.5, float(os.getenv("BAAS_ANDROID_RESTART_DELAY_SECONDS", "2.0")))
        scheduled = self._schedule_restart(delay)
        return {
            **result,
            "backend_restart_scheduled": scheduled,
            "backend_restart_delay_seconds": delay,
        }

    def _schedule_restart(self, delay: float) -> bool:
        if self._restart_scheduled:
            return False
        self._restart_scheduled = True

        def restart_process() -> None:
            time.sleep(delay)
            try:
                from android_backend import bootstrap

                bootstrap.restart()
            except Exception:
                self._restart_scheduled = False
                raise

        threading.Thread(
            target=restart_process,
            name="baas-android-backend-restart",
            daemon=True,
        ).start()
        return True

    @staticmethod
    def restart_backend() -> Dict[str, Any]:
        if not is_android_runtime():
            return {"status": "skipped", "reason": "restart_backend is only handled inside Android runtime"}
        from android_backend import bootstrap

        return {"status": "ok", "restarted": bool(bootstrap.restart())}
