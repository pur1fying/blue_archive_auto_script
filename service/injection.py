from __future__ import annotations

import os
import queue
import sys
import threading
import traceback
import types
from datetime import datetime
from functools import wraps
from inspect import signature
from typing import Any


_APPLIED = False
_STARTUP_APPLIED = False
_INJECTION_LOCK = threading.RLock()


class RuntimeInitializationError(RuntimeError):
    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage


def _supports_parameter(callable_obj: Any, name: str) -> bool:
    try:
        return name in signature(callable_obj).parameters
    except (TypeError, ValueError):
        return False


def _ensure_logger_extensions(logger: Any, jsonify: bool = False) -> None:
    if not hasattr(logger, "log_collector"):
        logger.log_collector = queue.Queue()
    if not hasattr(logger, "jsonify"):
        logger.jsonify = False
    if jsonify:
        logger.jsonify = True


def _env_enabled(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _install_gui_stubs() -> None:
    if "gui.util.translator" not in sys.modules:
        translator = types.ModuleType("gui.util.translator")

        class _Translator:
            @staticmethod
            def tr(_domain, value):
                return value

            @staticmethod
            def undo(value):
                return value

        translator.baasTranslator = _Translator()
        sys.modules["gui.util.translator"] = translator

    if "gui.util.customized_ui" not in sys.modules:
        customized_ui = types.ModuleType("gui.util.customized_ui")

        class BoundComponent:
            def __init__(self, component, string_rule, config_set, attribute="setText"):
                self.component = component
                self.string_rule = string_rule
                self.config_set = config_set
                self.attribute = attribute

            def config_updated(self, _key):
                return None

        customized_ui.BoundComponent = BoundComponent
        sys.modules["gui.util.customized_ui"] = customized_ui


def _install_android_ocr_modules() -> None:
    if not _env_enabled("BAAS_ANDROID"):
        return
    from service import android_ocr_client

    sys.modules["core.ocr.baas_ocr_client.Client"] = android_ocr_client


def prepare_service_imports() -> None:
    _install_gui_stubs()
    _install_android_ocr_modules()


def _patch_logger() -> None:
    _install_gui_stubs()
    _install_android_ocr_modules()
    from core import utils

    logger_cls = utils.Logger
    if getattr(logger_cls, "_baas_service_injected", False):
        return

    original_init = logger_cls.__init__
    original_log = getattr(logger_cls, "log", None)
    original_out = getattr(logger_cls, "__out__", None)

    @wraps(original_init)
    def init(self, logger_signal, jsonify=False):
        if _supports_parameter(original_init, "jsonify"):
            original_init(self, logger_signal, jsonify=jsonify)
        else:
            original_init(self, logger_signal)
        _ensure_logger_extensions(self, jsonify=jsonify)

    logger_cls.__init__ = init
    if original_out is not None:
        @wraps(original_out)
        def out(self, message, level=1, raw_print=False):
            _ensure_logger_extensions(self)
            if getattr(self, "jsonify", False):
                self.log_collector.put({
                    "time": datetime.now(),
                    "level": level,
                    "message": str(message),
                })
                return
            return original_out(self, message, level=level, raw_print=raw_print)

        logger_cls.__out__ = out
    if original_log is not None:
        @wraps(original_log)
        def log(self, level, message):
            _ensure_logger_extensions(self)
            if getattr(self, "jsonify", False):
                self.log_collector.put({
                    "time": datetime.now(),
                    "level": level,
                    "message": message,
                })
                return
            return original_log(self, level, message)

        logger_cls.log = log
    logger_cls._baas_service_injected = True


def _patch_main() -> None:
    _install_gui_stubs()
    _install_android_ocr_modules()
    import main as main_module
    from core.utils import Logger

    main_cls = main_module.Main
    if getattr(main_cls, "_baas_service_injected", False):
        return

    def init(self, logger_signal=None, ocr_needed=None, **kwargs):
        self.ocr_needed = ocr_needed
        self.ocr = None
        self.logger = Logger(logger_signal, jsonify=kwargs.get("jsonify", False))
        self.project_dir = os.path.abspath(os.path.dirname(main_module.__file__))
        self.logger.info(self.project_dir)
        if not kwargs.get("lazy_data", False):
            self.init_all_data()
        self.threads = {}

    def init_all_data(self, need_ocr_update_check=True):
        try:
            self.init_ocr(need_ocr_update_check=need_ocr_update_check)
        except Exception as exc:
            self.logger.error("OCR initialization failed")
            self.logger.error(traceback.format_exc())
            if not _env_enabled("BAAS_ALLOW_MISSING_OCR"):
                raise RuntimeInitializationError("ocr", str(exc) or type(exc).__name__) from exc
            self.logger.warning("Ocr Init Incomplete. Continuing because missing OCR is allowed.")
        if self.init_static_config() is False:
            raise RuntimeInitializationError("config", "Static config initialization failed")
        self.logger.info("-- All Data Initialization Complete Script ready--")
        return True

    def init_ocr(self, need_ocr_update_check=True):
        from core.ocr import ocr

        if need_ocr_update_check:
            try:
                from core.ocr.baas_ocr_client.server_installer import check_git

                check_git(self.logger)
            except Exception:
                self.logger.error("OCR Update Failed.")
                self.logger.error(traceback.format_exc())
                self.logger.info("Try to Start OCR Server Without Update.")
        self.ocr = ocr.Baas_ocr(logger=self.logger, ocr_needed=self.ocr_needed)
        return True

    def init_static_config(self):
        from core.config.config_set import ConfigSet

        try:
            if ConfigSet.static_config is None:
                ConfigSet._init_static_config()
            return True
        except Exception:
            self.logger.error("Static Config initialization failed")
            self.logger.error(traceback.format_exc())
            return False

    main_cls.__init__ = init
    main_cls.init_all_data = init_all_data
    main_cls.init_ocr = init_ocr
    if not hasattr(main_cls, "init_static_config"):
        main_cls.init_static_config = init_static_config
    main_cls._baas_service_injected = True


def _patch_baas_thread() -> None:
    _install_gui_stubs()
    _install_android_ocr_modules()
    from core.Baas_thread import Baas_thread

    if getattr(Baas_thread, "_baas_service_injected", False):
        return

    original_init = Baas_thread.__init__
    original_set_ocr = Baas_thread.set_ocr
    original_start_emulator = Baas_thread.start_emulator
    original_android_language = Baas_thread._get_android_device_ocr_language
    original_check_atx = Baas_thread.check_atx
    original_wait_uiautomator_start = Baas_thread.wait_uiautomator_start

    @wraps(original_init)
    def init(self, config, logger_signal=None, button_signal=None, update_signal=None, exit_signal=None, **kwargs):
        original_init(self, config, logger_signal, button_signal, update_signal, exit_signal)
        _ensure_logger_extensions(self.logger, jsonify=kwargs.get("jsonify", False))

    @wraps(original_set_ocr)
    def set_ocr(self, ocr):
        self.ocr = ocr
        ocr_client = getattr(ocr, "client", None)
        ocr_config = getattr(ocr_client, "config", None)
        if _env_enabled("BAAS_ANDROID"):
            self.ocr_img_pass_method = 1
        elif ocr_config is not None and getattr(ocr_config, "server_is_remote", False):
            self.ocr_img_pass_method = 1
        elif ocr is None:
            self.ocr_img_pass_method = 1
        else:
            self.ocr_img_pass_method = 0
            self.shared_memory_name = os.path.basename(self.config_set.config_dir)

    @wraps(original_start_emulator)
    def start_emulator(self):
        if _env_enabled("BAAS_ANDROID"):
            self.logger.info("Android embedded mode detected; skip desktop emulator startup.")
            return
        return original_start_emulator(self)

    @wraps(original_android_language)
    def _get_android_device_ocr_language(self):
        if _env_enabled("BAAS_ANDROID") and self.server == "Global":
            self.ocr_language = os.getenv("BAAS_ANDROID_GLOBAL_OCR_LANGUAGE", "en-us")
            self.logger.warning(
                "Android embedded mode cannot pull DeviceOption through adb; use " + self.ocr_language
            )
            return
        return original_android_language(self)

    @wraps(original_check_atx)
    def check_atx(self):
        if not _env_enabled("BAAS_ANDROID"):
            return original_check_atx(self)
        import requests

        self.logger.info("--------------Check ATX install ----------------")
        try:
            version = requests.get("http://127.0.0.1:7912/version", timeout=3).text
        except requests.RequestException as exc:
            raise RuntimeError(
                "Android embedded mode requires local uiautomator2 agent on 127.0.0.1:7912"
            ) from exc
        self.logger.info("ATX agent version: [ " + version + " ].")
        self.wait_uiautomator_start()
        self.logger.info("Uiautomator2 service started.")

    @wraps(original_wait_uiautomator_start)
    def wait_uiautomator_start(self):
        if not _env_enabled("BAAS_ANDROID"):
            return original_wait_uiautomator_start(self)
        import time
        import cv2
        import numpy as np

        for _ in range(0, 10):
            try:
                self.u2.uiautomator.start()
                while not self.u2.uiautomator.running():
                    time.sleep(0.1)
                self.latest_img_array = self.normalize_screenshot(
                    cv2.cvtColor(np.array(self.u2.screenshot()), cv2.COLOR_RGB2BGR)
                )
                return
            except Exception as exc:  # noqa: BLE001 - retry uiautomator startup
                print(exc)
                time.sleep(0.3)
        raise RuntimeError("Android embedded uiautomator2 agent is not responding")

    Baas_thread.__init__ = init
    Baas_thread.set_ocr = set_ocr
    Baas_thread.start_emulator = start_emulator
    Baas_thread._get_android_device_ocr_language = _get_android_device_ocr_language
    Baas_thread.check_atx = check_atx
    Baas_thread.wait_uiautomator_start = wait_uiautomator_start
    Baas_thread._baas_service_injected = True


def _patch_device_modules() -> None:
    _install_gui_stubs()
    from service.android_local_device import ANDROID_LOCAL_METHOD, AndroidLocalControl, AndroidLocalScreenshot
    from core.device.connection import Connection
    from core.device.Control import Control
    from core.device.Screenshot import Screenshot
    from core.device.uiautomator2_client import U2Client
    from core.exception import RequestHumanTakeOver

    if not getattr(Connection, "_baas_service_injected", False):
        original_connection_init = Connection.__init__

        @staticmethod
        def _split_serial(serial):
            serial = Connection.revise_serial(serial)
            try:
                ip, port = serial.rsplit(":", 1)
            except ValueError:
                return serial, ""
            return ip, port

        def _resolve_configured_package(self):
            server = self.config.server
            if server == "auto":
                raise RequestHumanTakeOver("Android embedded mode requires an explicit game server.")
            if server == "官服" or server == "B服":
                self.server = "CN"
            elif server == "国际服" or server == "国际服青少年" or server == "韩国ONE":
                self.server = "Global"
            elif server == "日服":
                self.server = "JP"
            else:
                raise RequestHumanTakeOver("Unsupported Android game server: " + str(server))
            try:
                self.package = self.static_config.package_name[server]
                self.activity = self.static_config.activity_name[server]
            except KeyError as exc:
                raise RequestHumanTakeOver("Game package is not configured: " + str(server)) from exc
            self.logger.info("Package : " + self.package)
            self.logger.info("Server : " + self.server)

        @wraps(original_connection_init)
        def connection_init(self, Baas_instance, skip_package_detection=False):
            if _env_enabled("BAAS_ANDROID"):
                self.Baas_thread = Baas_instance
                self.logger = Baas_instance.get_logger()
                self.config_set = Baas_instance.get_config()
                self.config = self.config_set.config
                self.static_config = self.config_set.static_config
                self.skip_package_detection = skip_package_detection
                self.server = None
                self.activity = None
                self.package = None
                self.serial = os.getenv("BAAS_ANDROID_U2_SERIAL", "127.0.0.1:7912").strip() or "127.0.0.1:7912"
                self.adbIP, self.adbPort = Connection._split_serial(self.serial)
                self._is_android_device = True
                self.logger.info("Android embedded mode detected; use local uiautomator2 agent.")
                self.logger.info(f"Serial : {self.serial}")
                self._resolve_configured_package()
                return
            if skip_package_detection:
                self.Baas_thread = Baas_instance
                self.logger = Baas_instance.get_logger()
                self.config_set = Baas_instance.get_config()
                self.config = self.config_set.config
                self.static_config = self.config_set.static_config
                self.server = None
                original_detect_package = self.detect_package
                self.detect_package = lambda: None
                try:
                    self._init_android_device()
                finally:
                    self.detect_package = original_detect_package
                self._is_android_device = True
                return
            return original_connection_init(self, Baas_instance)

        original_get_current_package = Connection.get_current_package

        @wraps(original_get_current_package)
        def get_current_package(self):
            if _env_enabled("BAAS_ANDROID"):
                u2 = getattr(self.Baas_thread, "u2", None)
                if u2 is None:
                    return ""
                current = u2.app_current()
                if isinstance(current, dict):
                    return current.get("package", "")
                return getattr(current, "package", "") or ""
            return original_get_current_package(self)

        Connection._split_serial = _split_serial
        Connection._resolve_configured_package = _resolve_configured_package
        Connection.__init__ = connection_init
        Connection.get_current_package = get_current_package
        Connection._baas_service_injected = True

    if not getattr(Control, "_baas_service_injected", False):
        original_control_init = Control.init_control_instance

        @wraps(original_control_init)
        def init_control_instance(self):
            if _env_enabled("BAAS_ANDROID") and self.Baas_instance.is_android_device:
                self.method = ANDROID_LOCAL_METHOD
                self.config.control_method = ANDROID_LOCAL_METHOD
                self.logger.info("Control method : " + self.method)
                self.control_instance = AndroidLocalControl(self.connection)
                return
            return original_control_init(self)

        Control.init_control_instance = init_control_instance
        Control._baas_service_injected = True

    if not getattr(Screenshot, "_baas_service_injected", False):
        original_screenshot_init = Screenshot.init_screenshot_instance

        @wraps(original_screenshot_init)
        def init_screenshot_instance(self):
            if _env_enabled("BAAS_ANDROID") and self.Baas_instance.is_android_device:
                self.method = ANDROID_LOCAL_METHOD
                self.config.screenshot_method = ANDROID_LOCAL_METHOD
                self.logger.info("Screenshot method : " + self.method)
                self.screenshot_instance = AndroidLocalScreenshot(self.connection)
                return
            return original_screenshot_init(self)

        Screenshot.init_screenshot_instance = init_screenshot_instance
        Screenshot._baas_service_injected = True

    if not getattr(U2Client, "_baas_service_injected", False):
        original_u2_init = U2Client.__init__

        @wraps(original_u2_init)
        def u2_init(self, serial):
            if _env_enabled("BAAS_ANDROID") and not serial.startswith(("http://", "https://")):
                import uiautomator2 as u2

                self.serial = serial
                self.connection = u2.connect("http://" + serial)
                return
            return original_u2_init(self, serial)

        U2Client.__init__ = u2_init
        U2Client._baas_service_injected = True


def apply_startup_injections() -> None:
    """Prepare logging and Main without importing device/task/image engines."""
    global _STARTUP_APPLIED
    with _INJECTION_LOCK:
        if _STARTUP_APPLIED:
            return
        prepare_service_imports()
        _patch_logger()
        _patch_main()
        _STARTUP_APPLIED = True


def apply_service_injections() -> None:
    """Install runtime adapters and duration-aware Nemu gestures once."""
    global _APPLIED
    with _INJECTION_LOCK:
        if _APPLIED:
            return
        apply_startup_injections()
        _patch_device_modules()
        _patch_baas_thread()
        from service.gesture_compat import install_gesture_compat

        install_gesture_compat()
        _APPLIED = True
