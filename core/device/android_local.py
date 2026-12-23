from __future__ import annotations

ANDROID_LOCAL_METHOD = "android_local"


def _get_u2_client(serial):
    """Lazily import U2Client so service startup avoids loading vision/device deps."""
    from core.device.uiautomator2_client import U2Client

    return U2Client.get_instance(serial)


def _with_uiautomator_retry(u2_client, operation):
    """Run an Android-local UIAutomator operation with one reconnect attempt."""
    try:
        return operation()
    except Exception:
        connection = u2_client.get_connection()
        uiautomator = getattr(connection, "uiautomator", None)
        if uiautomator is not None:
            uiautomator.start()
        return operation()


class AndroidLocalControl:
    """Android-embedded control adapter backed by the local device agent."""

    def __init__(self, conn):
        self.serial = conn.serial
        self.u2 = _get_u2_client(self.serial)

    def click(self, x, y):
        """Tap the Android screen and retry once if UIAutomator detached."""
        return _with_uiautomator_retry(self.u2, lambda: self.u2.click(x, y))

    def swipe(self, x1, y1, x2, y2, duration):
        """Swipe the Android screen and retry once if UIAutomator detached."""
        return _with_uiautomator_retry(self.u2, lambda: self.u2.swipe(x1, y1, x2, y2, duration))

    def long_click(self, x, y, duration):
        """Press one Android screen point for the requested duration."""
        return _with_uiautomator_retry(self.u2, lambda: self.u2.swipe(x, y, x, y, duration))

    def scroll(self, x, y, clicks):
        """Convert wheel-style scroll clicks into Android swipe gestures."""
        direction = -1 if clicks > 0 else 1
        distance = 240 * abs(clicks)
        self.swipe(x, y, x, y + direction * distance, 0.2)


class AndroidLocalScreenshot:
    """Android-embedded screenshot adapter backed by the local device agent."""

    def __init__(self, conn):
        self.serial = conn.serial
        self.u2 = _get_u2_client(self.serial)

    def screenshot(self):
        """Capture the Android screen and retry once if UIAutomator detached."""
        return _with_uiautomator_retry(self.u2, lambda: self.u2.screenshot())


def resolve_android_local_adapters():
    """Return APK-provided native Android adapters when present, else UIAutomator fallbacks."""
    try:
        from android_backend.native_device import (
            ANDROID_LOCAL_METHOD as native_method,
            AndroidLocalControl as native_control,
            AndroidLocalScreenshot as native_screenshot,
        )

        return native_method, native_control, native_screenshot
    except ImportError:
        return ANDROID_LOCAL_METHOD, AndroidLocalControl, AndroidLocalScreenshot
