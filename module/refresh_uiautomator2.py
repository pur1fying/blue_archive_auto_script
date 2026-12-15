import time

from core.utils import is_android_native_capture


def implement(self):
    if not self.is_android_device or is_android_native_capture():
        return True
    self.logger.info("KILL CURRENT UIAUTOMATOR2")
    self.u2.app_stop("com.github.uiautomator")
    self.u2.uiautomator.start()
    self.wait_uiautomator_start()
    self.click(5, 5, wait_over=True)
    self.last_refresh_u2_time = time.time()
    return True
