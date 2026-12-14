"""Android embedded OCR client extending the shared HTTP OCR client."""

from __future__ import annotations

import ctypes
import os
import shutil
import threading
from typing import Optional

from core.ocr.baas_ocr_client.Client import (
    BaasOcrClient as BaseBaasOcrClient,
    ServerConfig as BaseServerConfig,
    SharedMemory,
)
from core.ocr.baas_ocr_client.android_paths import (
    ANDROID_LIBCXX_NAME,
    ANDROID_SERVER_LIBRARY_NAME,
    ANDROID_VERSION_FILENAME,
    android_internal_runtime_root,
    android_library_abi_dir as _android_library_abi_dir,
    android_ocr_branch as _android_ocr_branch,
    android_server_library_path,
    is_android_runtime as _is_android_runtime,
    read_version_file,
)


def _server_folder_path() -> str:
    """Resolve the active Android OCR prebuild directory, falling back to legacy layouts."""
    base = os.path.dirname(os.path.abspath(__file__))
    android_branch = _android_ocr_branch()
    if android_branch:
        core_target = os.path.join(base, "bin-android", android_branch)
        if os.path.exists(core_target):
            return core_target
        # Fall back to legacy service/bin-android layouts prepared by older Android APKs.
        repo_root = os.path.abspath(os.path.join(base, "..", "..", ".."))
        legacy_target = os.path.join(repo_root, "service", "bin-android", android_branch)
        if os.path.exists(legacy_target):
            return legacy_target
        return core_target
    return os.path.join(base, "bin")


class ServerConfig(BaseServerConfig):
    """ServerConfig defaulting to the Android OCR client's active runtime directory."""

    def __init__(self, server_folder_path: Optional[str] = None):
        super().__init__(server_folder_path or BaasOcrClient.server_folder_path)


class BaasOcrClient(BaseBaasOcrClient):
    """OCR client that loads and runs libBAAS_ocr_server.so in-process on Android."""

    config_cls = ServerConfig
    server_folder_path = _server_folder_path()

    def _resolve_runtime_paths(self):
        self._android_server_lib = None
        self._android_server_thread = None
        self._android_dependency_libs = []
        if _is_android_runtime():
            self.server_folder_path = self._prepare_android_runtime_folder()
            BaasOcrClient.server_folder_path = self.server_folder_path
            self.executable_name = ANDROID_SERVER_LIBRARY_NAME
            self.exe_path = self._android_server_library_path(self.server_folder_path)
            return
        super()._resolve_runtime_paths()

    @staticmethod
    def _android_server_library_path(root: str) -> str:
        return android_server_library_path(root)

    def _prepare_android_runtime_folder(self) -> str:
        """Stage the OCR native library into app-private storage with patched libc++ soname."""
        source_root = _server_folder_path()
        target_root = android_internal_runtime_root()
        target_binary = self._android_server_library_path(target_root) if target_root else ""
        target_sha = read_version_file(os.path.join(target_root, ANDROID_VERSION_FILENAME)) if target_root else ""
        source_sha = read_version_file(os.path.join(source_root, ANDROID_VERSION_FILENAME))

        if target_sha and target_binary and os.path.exists(target_binary):
            if not source_sha or source_sha == target_sha:
                return target_root

        source_binary = self._android_server_library_path(source_root)
        if not os.path.exists(source_binary):
            raise FileNotFoundError("Didn't find Android ocr server library.")

        if not target_root:
            return source_root

        if os.path.exists(target_root):
            shutil.rmtree(target_root, ignore_errors=True)
        shutil.copytree(source_root, target_root)

        native_lib_dir = os.getenv("BAAS_ANDROID_NATIVE_LIBRARY_DIR", "").strip()
        native_libcxx = os.path.join(native_lib_dir, "libc++_shared.so") if native_lib_dir else ""
        abi_dir = _android_library_abi_dir()
        target_libcxx = os.path.join(target_root, "lib", abi_dir, "libc++_shared.so")
        target_baas_libcxx = os.path.join(target_root, "lib", abi_dir, ANDROID_LIBCXX_NAME)
        source_libcxx = native_libcxx if native_libcxx and os.path.exists(native_libcxx) else target_libcxx
        if source_libcxx and os.path.exists(source_libcxx):
            if os.path.abspath(source_libcxx) != os.path.abspath(target_baas_libcxx):
                shutil.copy2(source_libcxx, target_baas_libcxx)
            self._replace_library_name(target_baas_libcxx, "libc++_shared.so", ANDROID_LIBCXX_NAME)
            self._replace_library_name(
                self._android_server_library_path(target_root), "libc++_shared.so", ANDROID_LIBCXX_NAME
            )
        os.chmod(self._android_server_library_path(target_root), 0o755)
        return target_root

    @staticmethod
    def _replace_library_name(path: str, old_name: str, new_name: str) -> None:
        old = old_name.encode("utf-8")
        new = new_name.encode("utf-8")
        if len(old) != len(new):
            raise ValueError("Replacement library name must have the same byte length.")
        with open(path, "rb") as fp:
            data = fp.read()
        patched = data.replace(old, new)
        if patched != data:
            with open(path, "wb") as fp:
                fp.write(patched)

    def _is_server_alive(self):
        if _is_android_runtime():
            # start_server launches a native worker. Its Python launcher can
            # return before the first HTTP readiness probe succeeds.
            return self._android_server_lib is not None
        return super()._is_server_alive()

    def start_server(self):
        if self.server_process is not None:
            return
        if _is_android_runtime():
            self._start_android_server()
            return
        super().start_server()

    def _start_android_server(self):
        lib_dir = os.path.dirname(self.exe_path)
        dependency_paths = []
        baas_libcxx = os.path.join(lib_dir, ANDROID_LIBCXX_NAME)
        if os.path.exists(baas_libcxx):
            dependency_paths.append(baas_libcxx)
        elif os.path.exists(os.path.join(lib_dir, "libc++_shared.so")):
            dependency_paths.append(os.path.join(lib_dir, "libc++_shared.so"))
        dependency_paths.extend(os.path.join(lib_dir, name) for name in ["libonnxruntime.so", "libopencv_java4.so"])
        loaded = set()
        for path in dependency_paths:
            if path in loaded or not os.path.exists(path):
                continue
            self._android_dependency_libs.append(ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL))
            loaded.add(path)
        try:
            server_lib = ctypes.CDLL(self.exe_path, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            self._android_system_load(self.exe_path)
            server_lib = ctypes.CDLL(self.exe_path, mode=ctypes.RTLD_GLOBAL)
        server_lib.start_server.argtypes = [ctypes.c_char_p]
        server_lib.start_server.restype = None
        server_lib.stop_server.argtypes = []
        server_lib.stop_server.restype = None
        self._android_server_lib = server_lib
        server_root = os.fsencode(self.server_folder_path)
        self._android_server_thread = threading.Thread(
            target=lambda: server_lib.start_server(server_root),
            name="baas-ocr-android-server",
            daemon=True,
        )
        self._android_server_thread.start()
        self.server_process = self._android_server_thread
        try:
            self._wait_for_server(timeout=10.0, probe_timeout=(0.2, 1.0))
        except Exception:
            try:
                self.stop_server(timeout=2)
            except Exception:
                pass
            raise

    @staticmethod
    def _android_system_load(path: str) -> None:
        from java import jclass

        jclass("io.github.kiramei.baas_tauri.NativeLoader").load(path)

    def stop_server(self, timeout=10):
        if _is_android_runtime():
            if self._android_server_lib is not None:
                self._android_server_lib.stop_server()
            if self._android_server_thread is not None:
                self._android_server_thread.join(timeout=timeout)
                if self._android_server_thread.is_alive():
                    raise RuntimeError(
                        "Fail to stop Android OCR server: thread "
                        f"{self._android_server_thread.name} did not exit."
                    )
            self.server_process = None
            self._android_server_thread = None
            self._android_server_lib = None
            self._android_dependency_libs = []
            return
        super().stop_server(timeout=timeout)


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
