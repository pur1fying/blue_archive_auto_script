"""Compatibility re-export for the Android embedded OCR client."""

from __future__ import annotations

from core.ocr.baas_ocr_client.android_client import (
    ANDROID_LIBCXX_NAME,
    BaasOcrClient,
    ServerConfig,
    SharedMemory,
    _android_library_abi_dir,
    _android_ocr_branch,
    _is_android_runtime,
    _server_folder_path,
)

__all__ = [
    "ANDROID_LIBCXX_NAME",
    "BaasOcrClient",
    "ServerConfig",
    "SharedMemory",
    "_android_library_abi_dir",
    "_android_ocr_branch",
    "_is_android_runtime",
    "_server_folder_path",
]
