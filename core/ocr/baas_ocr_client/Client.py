import os
import cv2
import sys
import json
import time
import shutil
import datetime
import requests
import subprocess

from core.ipc_manager import SharedMemory
from core.exception import SharedMemoryError, OcrInternalError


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
            default_config_file_path = os.path.join(BaasOcrClient.server_folder_path, "resource", "global_setting.json")
            if not os.path.exists(default_config_file_path):
                raise FileNotFoundError("Didn't find default config file.")
            os.mkdir(os.path.dirname(self.config_path))
            shutil.copy(default_config_file_path, self.config_path)
        with open(self.config_path, "r") as f:
            self.config = json.load(f)

    def init_url(self):
        self.host = self.config["ocr"]["server"]["host"]
        self.port = self.config["ocr"]["server"]["port"]
        self.base_url = f"http://{self.host}:{self.port}"
        # check is remote
        if self.host != "localhost" and self.host != "127.0.0.1":
            self.server_is_remote = True

    def save(self):
        with open(self.config_path, "w") as f:
            json.dump(self.config, f, indent=4)

class BaasOcrClient:
    server_folder_path = os.path.join(os.path.dirname(__file__), "bin")
    executable_name = "BAAS_ocr_server"
    if sys.platform == "win32":
        executable_name += ".exe"

    def __init__(self):
        self.exe_path = os.path.join(self.server_folder_path, self.executable_name)
        if not os.path.exists(self.exe_path):
            raise FileNotFoundError("Didn't find ocr server executable.")
        self.config = ServerConfig()
        self.server_process = None
        self.clear_log()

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
        # chmod +x BAAS_ocr_server
        if sys.platform == "linux":
            subprocess.run(["chmod", "+x", self.exe_path])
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

    def _wait_for_server(self, timeout=30.0):
        # The shipped OCR server has no GET / route and returns 404 once it
        # is listening. Model initialization and inference below validate OCR
        # itself; repeatedly probing this missing route cannot do that.
        deadline = time.monotonic() + timeout
        detail = "no HTTP response"
        while time.monotonic() < deadline:
            if self.server_process.poll() is not None:
                raise RuntimeError("OCR server exited before becoming ready.")
            try:
                ret = requests.get(self.config.base_url, timeout=(0.02, 0.2))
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
            try:
                if process.stdin is not None:
                    process.stdin.write("exit\n")
                    process.stdin.flush()
            except (OSError, ValueError):
                # The pipe broke while writing; the bounded wait and the
                # force path below still apply.
                pass
            try:
                return_code = process.wait(timeout)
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
        return process.poll() is not None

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
        except subprocess.TimeoutExpired:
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

    def ocr(self,
            language: str,
            origin_image=None,
            candidates: str = "",
            pass_method: int = 0,
            local_path: str = "",
            ret_options: int = 0b100,
            shared_memory_name: str = ""
            ):
        url = self.config.base_url + "/ocr"
        data = {
            "language": language,
            "candidates": candidates,
            "image": {
                "pass_method": pass_method,
            },
            "ret_options": ret_options
        }
        self.get_request_data(data, pass_method, origin_image, local_path, shared_memory_name)
        if pass_method in [0, 2]:
            return requests.post(url, json=data)
        elif pass_method == 1:
            image_bytes = self.get_image_bytes(origin_image)
            files = {
                "data": (None, json.dumps(data), "application/json"),
                "image": ("image.png", image_bytes, "image/png")
            }
            return requests.post(url, files=files)

    def get_text_boxes(
            self,
            language: str,
            origin_image=None,
            pass_method: int = 0,
            local_path: str = "",
            shared_memory_name: str = ""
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
        elif pass_method == 1:
            image_bytes = self.get_image_bytes(origin_image)
            files = {
                "data": (None, json.dumps(data), "application/json"),
                "image": ("image.png", image_bytes, "image/png")
            }
            return requests.post(url, files=files)

    @staticmethod
    def get_request_data(
            data,
            pass_method,
            origin_image=None,
            local_path: str = "",
            shared_memory_name: str = ""
    ):
        if pass_method == 0:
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
        elif pass_method == 1:
            image_bytes = self.get_image_bytes(origin_image)
            files = {
                "data": (None, json.dumps(data), "application/json"),
                "image": ("image.png", image_bytes, "image/png")
            }
            return requests.post(url, files=files)

    @staticmethod
    def get_image_bytes(image):
        _, encoded_image = cv2.imencode('.png', image)
        return encoded_image.tobytes()

    def get_text_box(self):
        pass


if __name__ == "__main__":
    client = BaasOcrClient()
    client.start_server()
    # time.sleep(500)

    client.init_model(["zh-cn"])
    time.sleep(5)
