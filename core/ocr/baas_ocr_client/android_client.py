from __future__ import annotations

import ctypes
import datetime
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from typing import Optional

import cv2
import requests

from core.exception import OcrInternalError, SharedMemoryError
from core.utils import env_enabled

try:
    from core.ipc_manager import SharedMemory
except Exception:  # noqa: BLE001 - Android service uses multipart OCR payloads.
    class SharedMemory:
        @staticmethod
        def get(_name):
            return None

        @staticmethod
        def release(_name):
            return None

        @staticmethod
        def set_data(*_args, **_kwargs):
            raise SharedMemoryError("shared memory is not available in Android service runtime")


class ServerConfig:
    def __init__(self):
        self.config = None
        self.config_path = os.path.join(BaasOcrClient.server_folder_path, "config", "global_setting.json")
        self.host = None
        self.port = None
        self.server_is_remote = False
        self.base_url = None
        self.__init_config()
        self.init_url()

    def __init_config(self):
        if not os.path.exists(self.config_path):
            default_config_file_path = os.path.join(
                BaasOcrClient.server_folder_path, "resource", "global_setting.json"
            )
            if not os.path.exists(default_config_file_path):
                raise FileNotFoundError("Didn't find default config file.")
            os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
            shutil.copy(default_config_file_path, self.config_path)
        with open(self.config_path, "r", encoding="utf-8") as f:
            self.config = json.load(f)

    def init_url(self):
        self.host = self.config["ocr"]["server"]["host"]
        self.port = self.config["ocr"]["server"]["port"]
        self.base_url = f"http://{self.host}:{self.port}"
        if self.host != "localhost" and self.host != "127.0.0.1":
            self.server_is_remote = True

    def save(self):
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=4)


def _android_ocr_branch() -> Optional[str]:
    if not env_enabled("BAAS_ANDROID"):
        return None
    arch = platform.machine().lower()
    if arch in {"aarch64", "arm64"}:
        return "android-arm64-v8a"
    if arch in {"x86_64", "amd64"}:
        return "android-x86_64"
    return None


def _is_android_runtime() -> bool:
    return env_enabled("BAAS_ANDROID")


def _android_library_abi_dir() -> str:
    android_branch = _android_ocr_branch()
    if android_branch == "android-arm64-v8a":
        return "arm64-v8a"
    if android_branch == "android-x86_64":
        return "x86_64"
    raise RuntimeError("Unsupported Android OCR architecture.")


ANDROID_LIBCXX_NAME = "libc++_baasxx.so"


def _server_folder_path() -> str:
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


class BaasOcrClient:
    server_folder_path = _server_folder_path()
    executable_name = "BAAS_ocr_server"
    if sys.platform == "win32":
        executable_name += ".exe"

    def __init__(self):
        self._android_server_lib = None
        self._android_server_thread = None
        if _is_android_runtime():
            self.server_folder_path = self._prepare_android_runtime_folder()
            BaasOcrClient.server_folder_path = self.server_folder_path
            self.executable_name = "libBAAS_ocr_server.so"
            self.exe_path = self._android_server_library_path(self.server_folder_path)
        else:
            self.exe_path = os.path.join(self.server_folder_path, self.executable_name)
        if not os.path.exists(self.exe_path):
            raise FileNotFoundError("Didn't find ocr server executable.")
        self.config = ServerConfig()
        self.server_process = None
        self._android_dependency_libs = []
        self.clear_log()

    @staticmethod
    def _android_server_library_path(root: str) -> str:
        return os.path.join(root, "lib", _android_library_abi_dir(), "libBAAS_ocr_server.so")

    def _prepare_android_runtime_folder(self) -> str:
        source_root = _server_folder_path()
        internal_root = os.getenv("BAAS_ANDROID_INTERNAL_FILES_DIR", "").strip()
        target_root = (
            os.path.join(internal_root, "ocr-runtime", _android_ocr_branch() or "android")
            if internal_root
            else ""
        )
        target_binary = self._android_server_library_path(target_root) if target_root else ""
        target_version = os.path.join(target_root, ".baas-ocr-prebuild-sha") if target_root else ""
        try:
            with open(target_version, "r", encoding="utf-8") as fp:
                target_sha = fp.read().strip()
        except OSError:
            target_sha = ""
        if target_sha and target_binary and os.path.exists(target_binary):
            source_version = os.path.join(source_root, ".baas-ocr-prebuild-sha")
            try:
                with open(source_version, "r", encoding="utf-8") as fp:
                    source_sha = fp.read().strip()
            except OSError:
                source_sha = ""
            if not source_sha or source_sha == target_sha:
                return target_root

        source_binary = self._android_server_library_path(source_root)
        if not os.path.exists(source_binary):
            raise FileNotFoundError("Didn't find Android ocr server library.")

        if not internal_root:
            return source_root

        source_version = os.path.join(source_root, ".baas-ocr-prebuild-sha")
        try:
            with open(source_version, "r", encoding="utf-8") as fp:
                source_sha = fp.read().strip()
        except OSError:
            source_sha = ""

        if source_sha and source_sha == target_sha and os.path.exists(target_binary):
            return target_root
        if not source_sha and target_sha and os.path.exists(target_binary):
            return target_root

        if os.path.exists(target_root):
            shutil.rmtree(target_root, ignore_errors=True)
        shutil.copytree(source_root, target_root)
        native_lib_dir = os.getenv("BAAS_ANDROID_NATIVE_LIBRARY_DIR", "").strip()
        native_libcxx = os.path.join(native_lib_dir, "libc++_shared.so") if native_lib_dir else ""
        target_libcxx = os.path.join(target_root, "lib", _android_library_abi_dir(), "libc++_shared.so")
        target_baas_libcxx = os.path.join(target_root, "lib", _android_library_abi_dir(), ANDROID_LIBCXX_NAME)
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

    def clear_log(self, time_distance=7):
        """Remove OCR log folders older than `time_distance` days."""
        log_folder_path = os.path.join(self.server_folder_path, "output")
        if not os.path.exists(log_folder_path):
            return
        for name in os.listdir(log_folder_path):
            path = os.path.join(log_folder_path, name)
            if os.path.isdir(path):
                name = name.split("_")[0]
                year, month, day = map(int, name.split("-"))
                time_dis = (datetime.datetime.now() - datetime.datetime(year, month, day)).days
                if time_dis >= time_distance:
                    shutil.rmtree(path)

    def create_shared_memory(self, name, size):
        url = self.config.base_url + "/create_shared_memory"
        pass_name = "/" + name if sys.platform != "win32" else name
        data = {
            "shared_memory_name": pass_name,
            "size": size,
        }
        ret = requests.post(url, json=data)
        if ret.status_code == 200:
            SharedMemory.get(name)
        return ret

    def release_shared_memory(self, name):
        url = self.config.base_url + "/release_shared_memory"
        pass_name = "/" + name if sys.platform != "win32" else name
        data = {
            "name": pass_name,
        }
        SharedMemory.release(name)
        return requests.post(url, json=data)

    def enable_thread_pool(self, count=4):
        url = self.config.base_url + "/enable_thread_pool"
        data = {
            "thread_count": count,
        }
        return requests.post(url, json=data)

    def disable_thread_pool(self):
        url = self.config.base_url + "/disable_thread_pool"
        return requests.post(url)

    def start_server(self):
        if self.server_process is not None:
            return
        if _is_android_runtime():
            self._start_android_server()
            return
        if sys.platform == "linux":
            subprocess.run(["chmod", "+x", self.exe_path])
        try:
            self.server_process = subprocess.Popen(
                self.exe_path,
                cwd=self.server_folder_path,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                text=True,
            )
        except Exception:
            self.server_process = subprocess.Popen(
                [self.exe_path],
                cwd=self.server_folder_path,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                text=True,
            )
        for attempt in range(0, 30):
            try:
                ret = requests.get(self.config.base_url)
                if ret.status_code == 200:
                    break
            except requests.exceptions.ConnectionError as exc:
                if attempt == 29:
                    raise RuntimeError("Fail to start ocr server. " + str(exc))
                time.sleep(0.1)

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
            if path in loaded:
                continue
            if os.path.exists(path):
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
        for attempt in range(0, 100):
            try:
                ret = requests.get(self.config.base_url, timeout=1)
                if ret.status_code == 200:
                    break
            except requests.exceptions.RequestException as exc:
                if attempt == 99:
                    raise RuntimeError("Fail to start ocr server. " + str(exc))
                time.sleep(0.1)

    @staticmethod
    def _android_system_load(path: str) -> None:
        from java import jclass

        jclass("io.github.kiramei.baas_tauri.NativeLoader").load(path)

    def stop_server(self):
        if _is_android_runtime():
            if self._android_server_lib is not None:
                self._android_server_lib.stop_server()
            if self._android_server_thread is not None:
                self._android_server_thread.join(timeout=10)
            self.server_process = None
            self._android_server_thread = None
            self._android_server_lib = None
            self._android_dependency_libs = []
            return
        self.server_process.stdin.write("exit\n")
        self.server_process.stdin.flush()
        return_code = self.server_process.wait(10)
        if return_code != 0:
            raise RuntimeError("Fail to stop server.")
        self.server_process.stdin.close()
        self.server_process = None

    def init_model(self, language: list[str], gpu_id=-1, num_thread=4, EnableCpuMemoryArena=False):
        url = self.config.base_url + "/init_model"
        data = {
            "language": language,
            "gpu_id": gpu_id,
            "num_thread": num_thread,
            "EnableCpuMemoryArena": EnableCpuMemoryArena,
        }
        return requests.post(url, json=data)

    def release_model(self, language: list[str]):
        url = self.config.base_url + "/release_model"
        data = {
            "language": language,
        }
        return requests.post(url, json=data)

    def release_all(self):
        url = self.config.base_url + "/release_all"
        return requests.get(url)

    def ocr(
        self,
        language: str,
        origin_image=None,
        candidates: str = "",
        pass_method: int = 0,
        local_path: str = "",
        ret_options: int = 0b100,
        shared_memory_name: str = "",
    ):
        url = self.config.base_url + "/ocr"
        data = {
            "language": language,
            "candidates": candidates,
            "image": {
                "pass_method": pass_method,
            },
            "ret_options": ret_options,
        }
        self.get_request_data(data, pass_method, origin_image, local_path, shared_memory_name)
        if pass_method in [0, 2]:
            return requests.post(url, json=data)
        if pass_method == 1:
            image_bytes = self.get_image_bytes(origin_image)
            files = {
                "data": (None, json.dumps(data), "application/json"),
                "image": ("image.png", image_bytes, "image/png"),
            }
            return requests.post(url, files=files)
        return None

    def get_text_boxes(
        self,
        language: str,
        origin_image=None,
        pass_method: int = 0,
        local_path: str = "",
        shared_memory_name: str = "",
    ):
        url = self.config.base_url + "/get_text_boxes"
        data = {
            "language": language,
            "image": {
                "pass_method": pass_method,
            },
        }
        self.get_request_data(data, pass_method, origin_image, local_path, shared_memory_name)
        if pass_method in [0, 2]:
            return requests.post(url, json=data)
        if pass_method == 1:
            image_bytes = self.get_image_bytes(origin_image)
            files = {
                "data": (None, json.dumps(data), "application/json"),
                "image": ("image.png", image_bytes, "image/png"),
            }
            return requests.post(url, files=files)
        return None

    @staticmethod
    def get_request_data(
        data,
        pass_method,
        origin_image=None,
        local_path: str = "",
        shared_memory_name: str = "",
    ):
        if pass_method == 0:
            col = origin_image.shape[1]
            row = origin_image.shape[0]
            size = col * row * 3
            SharedMemory.set_data(shared_memory_name, origin_image.tobytes(), size)
            data["image"]["shared_memory_name"] = (
                "/" + shared_memory_name if sys.platform != "win32" else shared_memory_name
            )
            data["image"]["resolution"] = [col, row]
        elif pass_method == 1:
            pass
        elif pass_method == 2:
            data["image"]["local_path"] = local_path
        else:
            raise OcrInternalError(f"Invalid pass_method {pass_method}")

    def ocr_for_single_line(
        self,
        language: str,
        origin_image=None,
        candidates: str = "",
        pass_method: int = 0,
        local_path: str = "",
        shared_memory_name: str = "",
    ):
        url = self.config.base_url + "/ocr_for_single_line"
        data = {
            "language": language,
            "candidates": candidates,
            "image": {
                "pass_method": pass_method,
            },
        }
        self.get_request_data(data, pass_method, origin_image, local_path, shared_memory_name)
        if pass_method in [0, 2]:
            return requests.post(url, json=data)
        if pass_method == 1:
            image_bytes = self.get_image_bytes(origin_image)
            files = {
                "data": (None, json.dumps(data), "application/json"),
                "image": ("image.png", image_bytes, "image/png"),
            }
            return requests.post(url, files=files)
        return None

    @staticmethod
    def get_image_bytes(image):
        _, encoded_image = cv2.imencode(".png", image)
        return encoded_image.tobytes()

    def get_text_box(self):
        pass
