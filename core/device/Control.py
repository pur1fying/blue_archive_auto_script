import sys

from core.device.android_local import resolve_android_local_adapters
from core.device.control.nemu import NemuControl
from core.device.control.adb import AdbControl
from core.device.control.uiautomator2 import U2Control
from core.device.control.scrcpy import ScrcpyControl
from core.utils import is_android_runtime


class Control:
    def __init__(self, Baas_instance):
        self.control_instance = None
        self.method = None

        self.Baas_instance = Baas_instance
        self.connection = Baas_instance.connection
        self.config_set = Baas_instance.get_config()
        self.config = self.config_set.config
        self.logger = Baas_instance.get_logger()
        self.init_control_instance()

    def init_control_instance(self):
        control_cls = None

        if self.Baas_instance.is_android_device:
            if is_android_runtime():
                self.method, control_cls, _ = resolve_android_local_adapters()
                self.config.control_method = self.method
            else:
                self.method = self.config.control_method
                control_cls = {
                    "nemu": NemuControl,
                    "adb": AdbControl,
                    "uiautomator2": U2Control,
                    "scrcpy": ScrcpyControl,
                }.get(self.method)
        else:
            self.method = self.config.control_method
            if sys.platform == "win32" and self.method == "pyautogui":
                from core.device.control.pyautogui import PyautoguiControl
                control_cls = PyautoguiControl

        self.logger.kv("Control Method", self.method)
        if control_cls is None:
            self.logger.error(f"Unsupported control method: {self.method}, please check your config and select a valid control method.")
            raise ValueError("Invalid Control Method")
        self.control_instance = control_cls(self.connection)

    def click(self, x, y):
        self.control_instance.click(x, y)

    def swipe(self, x1, y1, x2, y2, duration):
        self.control_instance.swipe(x1, y1, x2, y2, duration)

    def long_click(self, x, y, duration):
        self.control_instance.long_click(x, y, duration)

    def scroll(self, x, y, clicks):
        self.control_instance.scroll(x, y, clicks)
