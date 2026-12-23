"""Settings applied when a profile is used on the embedded device."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

from core.device.android_local import ANDROID_LOCAL_METHOD
from core.utils import android_u2_serial, is_android_native_capture, is_android_runtime


def normalize_config(data: Any) -> Any:
    if not is_android_runtime() or not isinstance(data, dict):
        return data
    normalized = copy.deepcopy(data)
    method = ANDROID_LOCAL_METHOD
    if is_android_native_capture():
        normalized["adbIP"] = "127.0.0.1"
        normalized["adbPort"] = android_u2_serial().rsplit(":", 1)[-1]
    else:
        paths = (
            os.getenv("BAAS_SCRCPY_DISPLAY_ID_FILE", "").strip(),
            "config/scrcpy_display_id.txt",
            "/storage/emulated/0/Android/data/io.github.kiramei.baas_tauri/config/scrcpy_display_id.txt",
        )
        if any(path and Path(path).exists() for path in paths):
            normalized.update(adbIP="127.0.0.1", adbPort="5555")
            method = "adb"
    normalized["control_method"] = method
    normalized["screenshot_method"] = method
    return normalized


def is_reserved_profile(name: str) -> bool:
    return name == "default_config" and is_android_runtime()
