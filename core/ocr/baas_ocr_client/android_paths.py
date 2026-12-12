"""Shared Android OCR ABI, library, and runtime path helpers."""

from __future__ import annotations

import os
import platform
from typing import Optional

from core.utils import env_enabled

ANDROID_LIBCXX_NAME = "libc++_baasxx.so"
ANDROID_SERVER_LIBRARY_NAME = "libBAAS_ocr_server.so"
ANDROID_VERSION_FILENAME = ".baas-ocr-prebuild-sha"

_ARCH_TO_BRANCH = {
    "aarch64": "android-arm64-v8a",
    "arm64": "android-arm64-v8a",
    "x86_64": "android-x86_64",
    "amd64": "android-x86_64",
}

_BRANCH_TO_ABI = {
    "android-arm64-v8a": "arm64-v8a",
    "android-x86_64": "x86_64",
}


def is_android_runtime() -> bool:
    """Return True when running inside the embedded Android runtime."""
    return env_enabled("BAAS_ANDROID")


def _android_machine() -> str:
    """Resolve the embedded Python process ABI, falling back to platform.machine()."""
    try:
        from android_backend.process_abi import machine

        return str(machine()).lower()
    except ImportError:
        return platform.machine().lower()


def android_ocr_branch(strict: bool = False) -> Optional[str]:
    """Return the Android OCR prebuild branch name, or None outside Android."""
    if not is_android_runtime():
        return None
    arch = _android_machine()
    branch = _ARCH_TO_BRANCH.get(arch)
    if branch is not None:
        return branch
    if strict:
        raise RuntimeError(f"Unsupported Android machine architecture: {arch}")
    return None


def android_library_abi_dir(branch: Optional[str] = None) -> str:
    """Map an Android OCR prebuild branch to its Android ABI directory name."""
    resolved_branch = android_ocr_branch() if branch is None else branch
    abi = _BRANCH_TO_ABI.get(resolved_branch or "")
    if abi is None:
        raise RuntimeError(f"Unsupported Android OCR branch: {resolved_branch}")
    return abi


def android_server_library_path(root: str, branch: Optional[str] = None) -> str:
    """Return the full path to libBAAS_ocr_server.so under a prebuild or runtime root."""
    return os.path.join(root, "lib", android_library_abi_dir(branch), ANDROID_SERVER_LIBRARY_NAME)


def android_internal_runtime_root(branch: Optional[str] = None) -> str:
    """Return the app-private internal OCR runtime directory when configured."""
    internal_root = os.getenv("BAAS_ANDROID_INTERNAL_FILES_DIR", "").strip()
    if not internal_root:
        return ""
    resolved_branch = branch if branch is not None else (android_ocr_branch() or "android")
    return os.path.join(internal_root, "ocr-runtime", resolved_branch)


def read_version_file(path: str) -> str:
    """Read a stripped prebuild version marker file, returning '' when missing."""
    if not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8") as fp:
            return fp.read().strip()
    except OSError:
        return ""
