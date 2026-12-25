import os
import re
import cv2
import sys
import json
import stat
import time
import shutil
import hashlib
import datetime
import requests
import subprocess

from core.exception import SharedMemoryError, OcrInternalError

_MACOS_SHM_NAME_MAX_BYTES = 30  # macOS PSHMNAMLEN is 31 bytes including leading '/'
_SAFE_SHM_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def normalize_shared_memory_name(name: str) -> str:
    """Return a POSIX-safe shared memory name within macOS PSHMNAMLEN on darwin."""
    if sys.platform != "darwin":
        return name
    candidate = name.lstrip("/")
    if (
        candidate
        and candidate not in (".", "..")
        and len(candidate.encode("utf-8")) <= _MACOS_SHM_NAME_MAX_BYTES
        and _SAFE_SHM_NAME_RE.match(candidate) is not None
    ):
        return candidate
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:24]
    return f"baas_{digest}"


def _ensure_executable(path: str) -> None:
    if sys.platform == "win32":
        return
    current_mode = os.stat(path).st_mode
    extra_exec = stat.S_IXUSR
    if current_mode & stat.S_IRGRP:
        extra_exec |= stat.S_IXGRP
    if current_mode & stat.S_IROTH:
        extra_exec |= stat.S_IXOTH
    if (current_mode & extra_exec) != extra_exec:
        os.chmod(path, current_mode | extra_exec)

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
    def __init__(self, server_folder_path=None):
        self.server_folder_path = server_folder_path or BaasOcrClient.server_folder_path
        self.config = None
        self.config_path = os.path.join(self.server_folder_path, "config", "global_setting.json")
        self.host = None
        self.port = None
        self.server_is_remote = False
        self.base_url = None
        self.__init_config()
        self.init_url()

    def __init_config(self):
        if not os.path.exists(self.config_path):
            default_config_file_path = os.path.join(self.server_folder_path, "resource", "global_setting.json")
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


class BaasOcrClient:
    config_cls = ServerConfig
    server_folder_path = os.path.join(os.path.dirname(__file__), "bin")
    executable_name = "BAAS_ocr_server"
    if sys.platform == "win32":
        executable_name += ".exe"

    def __init__(self):
        self._resolve_runtime_paths()
        if not os.path.exists(self.exe_path):
            raise FileNotFoundError("Didn't find ocr server executable.")
        self.config = self.config_cls(self.server_folder_path)
        self.server_process = None
        self.clear_log()

    def _resolve_runtime_paths(self):
        """Resolve the OCR runtime directory and executable path."""
        self.exe_path = os.path.join(self.server_folder_path, self.executable_name)

    # clear log since time_distance days ago
    def clear_log(self, time_distance=7):
        log_folder_path = os.path.join(self.server_folder_path, "output")
        if not os.path.exists(log_folder_path):
            return
        for name in os.listdir(log_folder_path):
            path = os.path.join(log_folder_path, name)
            if os.path.isdir(path):
                # name is yyyy-mm-dd_hh.mm.ss
                name = name.split("_")[0]
                year, month, day = map(int, name.split("-"))
                time_dis = (datetime.datetime.now() - datetime.datetime(year, month, day)).days
                if time_dis >= time_distance:
                    shutil.rmtree(path)

    def create_shared_memory(self, name, size):
        name = normalize_shared_memory_name(name)
        url = self.config.base_url + "/create_shared_memory"
        pass_name = "/" + name if sys.platform != "win32" else name
        data = {
            "shared_memory_name": pass_name,
            "size": size
        }
        ret = requests.post(url, json=data)
        if ret.status_code == 200:
            SharedMemory.get(name)
        return ret

    def release_shared_memory(self, name):
        name = normalize_shared_memory_name(name)
        url = self.config.base_url + "/release_shared_memory"
        pass_name = "/" + name if sys.platform != "win32" else name
        data = {
            "name": pass_name
        }
        SharedMemory.release(name)
        return requests.post(url, json=data)

    def enable_thread_pool(self, count=4):
        url = self.config.base_url + "/enable_thread_pool"
        data = {
            "thread_count": count
        }
        return requests.post(url, json=data)

    def disable_thread_pool(self):
        url = self.config.base_url + "/disable_thread_pool"
        return requests.post(url)

    def start_server(self):
        if self.server_process is not None:
            return
        # Ensure BAAS_ocr_server has execute permission on POSIX (Linux/macOS).
        _ensure_executable(self.exe_path)
        try:
            self.server_process = subprocess.Popen(
                self.exe_path,
                cwd=self.server_folder_path,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                text=True
            )
        except Exception:
            self.server_process = subprocess.Popen(
                [self.exe_path],
                cwd=self.server_folder_path,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                text=True
            )
        try:
            self._wait_for_server()
        except Exception:
            # A server that never becomes ready must not be left behind: an
            # orphaned BAAS_ocr_server keeps the executable locked and blocks
            # repository updates on Windows. _discard_server never raises, so
            # the original start failure propagates unchanged.
            self._discard_server()
            raise

    def _is_server_alive(self):
        """Return True while the managed server process has not exited."""
        return self.server_process is None or self.server_process.poll() is None

    def _wait_for_server(self, timeout=30.0, probe_timeout=(0.02, 0.2)):
        # The shipped OCR server has no GET / route and returns 404 once it
        # is listening. Model initialization and inference below validate OCR
        # itself; repeatedly probing this missing route cannot do that.
        deadline = time.monotonic() + timeout
        detail = "no HTTP response"
        while time.monotonic() < deadline:
            if not self._is_server_alive():
                raise RuntimeError("OCR server exited before becoming ready.")
            try:
                ret = requests.get(self.config.base_url, timeout=probe_timeout)
                try:
                    if ret.status_code in (200, 404):
                        return
                    detail = "HTTP " + str(ret.status_code)
                finally:
                    ret.close()
            except requests.exceptions.RequestException as exc:
                detail = str(exc)
            time.sleep(0.02)
        raise RuntimeError("Fail to start ocr server: " + detail)

    def stop_server(self, timeout=10):
        # Idempotent: a server that was never started, already stopped, or
        # died on its own must not raise on repeated calls. The process
        # reference is kept until the child is confirmed to have exited, so
        # a failed stop can be retried instead of losing the handle.
        process = self.server_process
        if process is None:
            return
        try:
            if process.poll() is not None:
                self.server_process = None
                return
            exit_sent = False
            try:
                if process.stdin is not None:
                    process.stdin.write("exit\n")
                    process.stdin.flush()
                    exit_sent = True
            except (OSError, ValueError):
                # The pipe broke or was already closed on a prior failed stop;
                # skip waiting the full graceful timeout and fall through to a
                # brief check followed by the force path below.
                pass
            wait_timeout = timeout if exit_sent else min(timeout, 0.5)
            try:
                return_code = process.wait(wait_timeout)
            except subprocess.TimeoutExpired:
                return_code = None
            if return_code is None:
                # The server ignored the exit command: terminate it so the
                # executable is released for repository updates.
                if self._force_stop(process):
                    self.server_process = None
                    return
                raise RuntimeError(
                    f"Fail to stop server: process {process.pid} "
                    "did not terminate."
                )
            self.server_process = None
            if return_code != 0:
                raise RuntimeError("Fail to stop server.")
        finally:
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except Exception:
                pass

    @staticmethod
    def _force_stop(process):
        """Terminate a server that ignored the exit command.

        Returns True when the process is no longer running.
        """
        try:
            process.terminate()
            process.wait(timeout=5)
            return True
        except Exception:
            pass
        try:
            process.kill()
            process.wait(timeout=5)
        except Exception:
            pass
        try:
            return process.poll() is not None
        except Exception:
            return False

    def _discard_server(self):
        """Release a server child that failed to start.

        Returns True when the child is confirmed to have exited. On failure
        the process reference is kept so the caller can retry or report it.
        This method never raises, so it cannot mask the start failure.
        """
        process = self.server_process
        if process is None:
            return True
        try:
            if process.stdin is not None:
                process.stdin.close()
        except Exception:
            pass
        try:
            process.wait(timeout=2)
            self.server_process = None
            return True
        except Exception:
            pass
        if self._force_stop(process):
            self.server_process = None
            return True
        return False

    def init_model(self, language: list[str], gpu_id=-1, num_thread=4, EnableCpuMemoryArena=False):
        url = self.config.base_url + "/init_model"
        data = {
            "language": language,
            "gpu_id": gpu_id,
            "num_thread": num_thread,
            "EnableCpuMemoryArena": EnableCpuMemoryArena
        }
        return requests.post(url, json=data)

    def release_model(self, language: list[str]):
        url = self.config.base_url + "/release_model"
        data = {
            "language": language
        }
        return requests.post(url, json=data)

    def release_all(self):
        url = self.config.base_url + "/release_all"
        return requests.get(url)

    def _post_image_request(
            self,
            endpoint: str,
            data: dict,
            pass_method: int,
            origin_image=None,
            local_path: str = "",
            shared_memory_name: str = ""
    ):
        """Send an OCR image request via shared memory, multipart upload, or local path."""
        url = self.config.base_url + endpoint
        self.get_request_data(data, pass_method, origin_image, local_path, shared_memory_name)
        if pass_method in [0, 2]:
            return requests.post(url, json=data)
        if pass_method == 1:
            image_bytes = self.get_image_bytes(origin_image)
            files = {
                "data": (None, json.dumps(data), "application/json"),
                "image": ("image.png", image_bytes, "image/png")
            }
            return requests.post(url, files=files)
        return None

    def ocr(self,
            language: str,
            origin_image=None,
            candidates: str = "",
            pass_method: int = 0,
            local_path: str = "",
            ret_options: int = 0b100,
            shared_memory_name: str = ""
            ):
        data = {
            "language": language,
            "candidates": candidates,
            "image": {
                "pass_method": pass_method,
            },
            "ret_options": ret_options
        }
        return self._post_image_request("/ocr", data, pass_method, origin_image, local_path, shared_memory_name)

    def get_text_boxes(
            self,
            language: str,
            origin_image=None,
            pass_method: int = 0,
            local_path: str = "",
            shared_memory_name: str = ""
    ):
        data = {
            "language": language,
            "image": {
                "pass_method": pass_method,
            },
        }
        return self._post_image_request(
            "/get_text_boxes", data, pass_method, origin_image, local_path, shared_memory_name
        )

    @staticmethod
    def get_request_data(
            data,
            pass_method,
            origin_image=None,
            local_path: str = "",
            shared_memory_name: str = ""
    ):
        if pass_method == 0:
            shared_memory_name = normalize_shared_memory_name(shared_memory_name)
            col = origin_image.shape[1]
            row = origin_image.shape[0]
            size = col * row * 3
            SharedMemory.set_data(shared_memory_name, origin_image.tobytes(), size)
            data["image"]["shared_memory_name"] = "/" + shared_memory_name if sys.platform != "win32" \
                else shared_memory_name
            data["image"]["resolution"] = [col, row]
        elif pass_method == 1:
            pass
        elif pass_method == 2:
            data["image"]["local_path"] = local_path
        else:
            raise OcrInternalError(f"Invalid pass_method {pass_method}")

    def ocr_for_single_line(self,
                            language: str,
                            origin_image=None,
                            candidates: str = "",
                            pass_method: int = 0,
                            local_path: str = "",
                            shared_memory_name: str = ""
                            ):
        data = {
            "language": language,
            "candidates": candidates,
            "image": {
                "pass_method": pass_method,
            },
        }
        return self._post_image_request(
            "/ocr_for_single_line", data, pass_method, origin_image, local_path, shared_memory_name
        )

    @staticmethod
    def get_image_bytes(image):
        _, encoded_image = cv2.imencode('.png', image)
        return encoded_image.tobytes()
