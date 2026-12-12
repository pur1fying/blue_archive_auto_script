import sys
import time

from core.device.android_local import resolve_android_local_adapters
from core.device.screenshot.scrcpy import ScrcpyScreenshot
from core.device.screenshot.nemu import NemuScreenshot
from core.device.screenshot.adb import AdbScreenshot
from core.device.screenshot.uiautomator2 import U2Screenshot
from core.utils import is_android_runtime


class Screenshot:
    def __init__(self, Baas_instance):
        self.screenshot_interval = None
        self.screenshot_instance = None
        self.method = None

        self.Baas_instance = Baas_instance
        self.connection = Baas_instance.connection
        self.config_set = Baas_instance.get_config()
        self.config = self.config_set.config
        self.logger = Baas_instance.get_logger()
        self.last_screenshot_time = time.time()
        self.init_screenshot_instance()
        self.set_screenshot_interval(float(self.config.screenshot_interval))

    def init_screenshot_instance(self):
        screenshot_cls = None

        if self.Baas_instance.is_android_device:
            if is_android_runtime():
                self.method, _, screenshot_cls = resolve_android_local_adapters()
                self.config.screenshot_method = self.method
            else:
                self.method = self.config.screenshot_method
                screenshot_cls = {
                    "nemu": NemuScreenshot,
                    "adb": AdbScreenshot,
                    "uiautomator2": U2Screenshot,
                    "scrcpy": ScrcpyScreenshot,
                }.get(self.method)
        else:
            self.method = self.config.screenshot_method
            if sys.platform == "win32":
                if self.method == "pyautogui":
                    from core.device.screenshot.pyautogui import PyautoguiScreenshot
                    screenshot_cls = PyautoguiScreenshot
                elif self.method == "mss":
                    from core.device.screenshot.mss import MssScreenshot
                    screenshot_cls = MssScreenshot

        self.logger.kv("Screenshot Method", self.method)
        if screenshot_cls is None:
            self.logger.error(f"Unsupported screenshot method: {self.method}, please check your config and select a valid screenshot method.")
            raise ValueError("Invalid Screenshot Method")
        self.screenshot_instance = screenshot_cls(self.connection)

    def screenshot(self):
        self.ensure_interval()
        image = self.screenshot_instance.screenshot()
        if not self.Baas_instance.is_android_device:
            self.Baas_instance.handle_resolution_dynamic_change()
        self.last_screenshot_time = time.time()
        return image

    def set_screenshot_interval(self, interval):
        if interval < 0.3:
            self.logger.warning("screenshot_interval must be greater than 0.3")
            interval = 0.3
        self.logger.kv("Screenshot Interval", f"{interval}s")
        self.screenshot_interval = interval
        return interval

    def ensure_interval(self):
        diff = time.time() - self.last_screenshot_time
        if diff < self.screenshot_interval:
            time.sleep(self.screenshot_interval - diff)
