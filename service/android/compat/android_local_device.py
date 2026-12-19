from __future__ import annotations

from core.device.android_local import resolve_android_local_adapters

ANDROID_LOCAL_METHOD, AndroidLocalControl, AndroidLocalScreenshot = resolve_android_local_adapters()

__all__ = [
    "ANDROID_LOCAL_METHOD",
    "AndroidLocalControl",
    "AndroidLocalScreenshot",
]
