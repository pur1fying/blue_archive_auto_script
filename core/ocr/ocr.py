import json
import socket
import os.path

from core.exception import OcrInternalError
from core.ocr.baas_ocr_client import Client
from core.utils import is_android_runtime


class Baas_ocr:

    def __init__(self, logger, ocr_needed=None):
        self.logger = logger
        self.client = None
        self._init_client(ocr_needed)

    def close(self):
        """Stop the OCR server child process; safe to call repeatedly."""
        if self.client is not None:
            self.client.stop_server()

    def recognize_int(self, baas, region, log_info="", filter_score=0.2, preprocess_img=None) -> int:
        res = self.get_region_res(
            baas=baas,
            region=region,
            language="en-us",
            log_info=log_info,
            candidates="0123456789",
            filter_score=filter_score,
            preprocess_img=preprocess_img
        )
        result = 0
        for i in range(0, len(res)):
            if res[i].isdigit():
                result = result * 10 + int(res[i])
        return result

    def get_region_pure_english(self, baas, region, log_info="", filter_score=0.2):
        res = self.get_region_res(
            baas=baas,
            region=region,
            language="en-us",
            log_info=log_info,
            candidates="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
            filter_score=filter_score
        )
        return res

    def get_region_pure_chinese(self, baas, region, log_info="", filter_score=0.2):
        res = self.get_region_res(
            baas=baas,
            region=region,
            language="zh-cn",
            log_info=log_info,
            candidates="",
            filter_score=filter_score
        )
        temp = ""
        for i in range(0, len(res)):
            if self.is_chinese_char(res[i]):
                temp += res[i]
        return temp

    def get_region_res(self, baas, region, language='zh-cn', log_info="", candidates="", filter_score=0.2, preprocess_img=None):
        img = self.get_area_img(baas.latest_img_array, region, baas.ratio)
        if preprocess_img is not None:
            img = preprocess_img(img)
        res = self.ocr_for_single_line(
            language=language,
            log_info=log_info,
            origin_image=img,
            candidates=candidates,
            pass_method=baas.ocr_img_pass_method,
            local_path="",
            shared_memory_name=baas.shared_memory_name,
            _logger=baas.logger,
            filter_score=filter_score
        )
        return res

    def get_region_raw_res(self, img, region, language='CN', ratio=1.0, candidates=""):
        img = self.get_area_img(img, region, ratio)
        return self.ocr(language, img, candidates, 1)

    @staticmethod
    def is_chinese_char(char):
        return 0x4e00 <= ord(char) <= 0x9fff

    @staticmethod
    def get_area_img(img, area, ratio=1.0):
        img = img[int(area[1] * ratio):int(area[3] * ratio), int(area[0] * ratio):int(area[2] * ratio)]
        return img

    @staticmethod
    def is_port_free(port: int, host: str = "127.0.0.1") -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return True
            except OSError:
                return False

    def _log_residual_server(self):
        residual = self.client.server_process if self.client is not None else None
        if residual is None:
            return
        pid = getattr(residual, "pid", None)
        target = f"process {pid}" if pid is not None else repr(residual)
        self.logger.warning(f"OCR server {target} could not be released.")

    def _init_client(self, ocr_needed):
        ocr_needed = self.unique_language(ocr_needed)
        if is_android_runtime():
            from core.ocr.baas_ocr_client import android_client as ocr_client_module
        else:
            ocr_client_module = Client
        self.client = ocr_client_module.BaasOcrClient()
        self._detect_usable_port()
        try:
            self.client.start_server()
        except Exception:
            self._log_residual_server()
            raise
        try:
            self.enable_thread_pool(4)
            self.init_model(ocr_needed)
            self.test_models(ocr_needed)
        except Exception:
            # Initialization failed after the server started: release the
            # child process so a failed OCR start cannot leave an orphaned
            # BAAS_ocr_server holding the executable and the OCR port. The
            # original exception always propagates unchanged.
            try:
                self.client.stop_server()
            except Exception as cleanup_exc:
                self.logger.warning(
                    f"OCR server cleanup failed after initialization error: {cleanup_exc}"
                )
            self._log_residual_server()
            raise

    def _detect_usable_port(self):
        port = self.client.config.port
        if self.is_port_free(port):
            return
        self.logger.warning(f"Ocr Port {port} is occupied, try to find usable port.")
        base = 1145
        for i in range(1000):
            _p = base + i
            if self.is_port_free(_p):
                self.logger.info(f"Port: {_p}")
                self._set_port(_p)
                return

            _p = base - i
            if self.is_port_free(_p):
                self.logger.info(f"Port: {_p}")
                self._set_port(_p)
                return
        raise OcrInternalError("Cannot find a free port.")

    def _set_port(self, p):
        self.client.config.config["ocr"]["server"]["port"] = p
        self.client.config.save()
        self.client.config.init_url()

    def enable_thread_pool(self, count=4):
        self.logger.kv("OCR Thread Pool", count)
        response = self.client.enable_thread_pool(count=count)
        if response.status_code == 200:
            pass
        else:
            self.logger.error("Enable Thread Pool Error: " + response.text)
            raise OcrInternalError("Enable Thread Pool Error: " + response.text)

    def create_shared_memory(self, baas, size):
        baas.logger.kv("OCR Shared Memory", baas.shared_memory_name)
        response = self.client.create_shared_memory(baas.shared_memory_name, size)
        if response is None or getattr(response, "status_code", None) != 200:
            detail = getattr(response, "text", str(response))
            baas.logger.error("Create Shared Memory Error: " + detail)
            raise OcrInternalError("Create Shared Memory Error: " + detail)

    def release_shared_memory(self, name):
        self.logger.kv("OCR Release SHM", name)
        self.client.release_shared_memory(name)

    def init_baas_model(self, baas, gpu_id=-1, num_thread=4, EnableCpuMemoryArena=False):
        self.init_model(
            [baas.ocr_language],
            gpu_id=gpu_id,
            num_thread=num_thread,
            EnableCpuMemoryArena=EnableCpuMemoryArena,
            _logger=baas.logger,
        )

    def init_model(self, language: list[str], gpu_id=-1, num_thread=4, EnableCpuMemoryArena=False, _logger=None):
        logger = self.logger if _logger is None else _logger
        logger.section("Init OCR Model")
        logger.kv("OCR Model", ", ".join(language) if isinstance(language, list) else language)
        logger.kv("OCR GPU ID", gpu_id)
        logger.kv("OCR Threads", num_thread)
        logger.kv("OCR CPU Memory Arena", EnableCpuMemoryArena)
        response = self.client.init_model(language, gpu_id, num_thread, EnableCpuMemoryArena)
        if response.status_code == 200:
            ret_json = json.loads(response.text)
            logger.kv("OCR Load Time", f"{ret_json['time']}ms")
        else:
            logger.error("Init Model Error: " + response.text)
            raise OcrInternalError("Init Model Error: " + response.text)

    def test_models(self, language: list[str], _logger=None):
        logger = self.logger if _logger is None else _logger
        logger.section("Test OCR")
        for lang in language:
            path = os.path.join(
                self.client.server_folder_path,
                "resource",
                "ocr_models",
                "test_images",
                f"{lang}.png"
            )
            self.ocr_for_single_line(lang, f"test {lang}", None, "", 2, path, logger)

    def ocr_for_single_line(self,
                            language: str,
                            log_info="",
                            origin_image=None,
                            candidates: str = "",
                            pass_method: int = 1,
                            local_path: str = "",
                            shared_memory_name: str = "",
                            _logger=None,
                            filter_score=0.2
                            ):
        if _logger is None:
            logger = self.logger
        else:
            logger = _logger

        response = self.client.ocr_for_single_line(
            language,
            origin_image,
            candidates,
            pass_method,
            local_path,
            shared_memory_name
        )
        if response.status_code == 200:
            ret_json = json.loads(response.text)
            txt = ret_json['text']
            char_scores = ret_json['char_scores']
            txt = ''.join([char for i, char in enumerate(txt) if char_scores[i] > filter_score])
            logger.info(f"Ocr {log_info} : {txt} | Time : {ret_json['time']}ms")
            return txt
        else:
            logger.error("Ocr For Single Line Error: " + response.text)
            raise OcrInternalError("Ocr For Single Line Error: " + response.text)

    def ocr(self,
            language: str,
            origin_image=None,
            candidates: str = "",
            pass_method: int = 1,
            local_path: str = "",
            ret_options: int = 0b100,
            shared_memory_name: str = "",
            _logger=None
            ):
        if _logger is None:
            logger = self.logger
        else:
            logger = _logger
        response = self.client.ocr(
            language,
            origin_image,
            candidates,
            pass_method,
            local_path,
            ret_options,
            shared_memory_name
        )
        if response.status_code == 200:
            return json.loads(response.text)
        else:
            logger.error("Ocr Error: " + response.text)
            raise OcrInternalError("Ocr Error: " + response.text)

    @staticmethod
    def unique_language(ocr_needed):
        ret = []
        for lang in ocr_needed:
            if lang not in ret:
                ret.append(lang)
        return ret
