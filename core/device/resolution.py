"""Device resolution checks, screenshot orientation normalization, and ATX bootstrap."""

import math
import time

import cv2
import numpy as np
import requests

from core import utils
from core.device.uiautomator2_client import BAAS_U2_Initer, U2Client, __atx_agent_version__


CANONICAL_SIZE = (1280, 720)


def to_canonical_720p(img):
    """Return ``img`` normalized to canonical 1280x720 BGR (zero-copy when already 720p)."""
    if img is None or img.ndim < 2:
        return img
    height, width = img.shape[:2]
    if (width, height) == CANONICAL_SIZE:
        return img
    interp = cv2.INTER_AREA if (width > CANONICAL_SIZE[0] or height > CANONICAL_SIZE[1]) else cv2.INTER_CUBIC
    return cv2.resize(img, CANONICAL_SIZE, interpolation=interp)


def normalize_screenshot(baas, img):
    """Rotate portrait Android frames to landscape and sync cached resolution."""
    if img is None or img.ndim < 2:
        return img
    height, width = img.shape[:2]
    if baas.is_android_device and height > width:
        baas.logger.warning(
            f"Portrait screenshot detected ({width}x{height}), rotating to landscape."
        )
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        height, width = img.shape[:2]
    if baas.is_android_device:
        _sync_screenshot_resolution(baas, width, height)
    return img


def _sync_screenshot_resolution(baas, width: int, height: int) -> None:
    """Update cached resolution and scale ratio when screenshot dimensions drift."""
    if not getattr(baas, 'resolution', None):
        return
    if width < height or (width, height) == baas.resolution:
        return
    baas.logger.warning(
        f"Screenshot size {width}x{height} differs from resolution "
        f"{baas.resolution[0]}x{baas.resolution[1]}, syncing from screenshot."
    )
    baas.resolution = (width, height)
    baas.ratio = width / 1280
    baas.logger.info(f"Screen Size Ratio synced: {baas.ratio}")


def wait_uiautomator_start(baas) -> None:
    """Start UIAutomator2 and capture an initial normalized BGR frame."""
    is_android = utils.is_android_runtime()
    for _ in range(10):
        try:
            baas.u2.uiautomator.start()
            while not baas.u2.uiautomator.running():
                time.sleep(0.1)
            baas.latest_img_array = baas.normalize_screenshot(
                cv2.cvtColor(np.array(baas.u2.screenshot()), cv2.COLOR_RGB2BGR)
            )
            return
        except Exception as exc:  # noqa: BLE001 - retry uiautomator startup
            print(exc)
            if is_android:
                time.sleep(0.3)
            else:
                baas.u2.uiautomator.start()
    if is_android:
        raise RuntimeError("Android embedded uiautomator2 agent is not responding")


def check_atx(baas) -> None:
    """Verify the ATX agent is reachable (installing it on desktop ADB if needed)."""
    baas.logger.section("Check ATX Agent")
    if utils.is_android_runtime():
        serial = utils.android_u2_serial()
        base_url = serial if serial.startswith(("http://", "https://")) else f"http://{serial}"
        try:
            version = requests.get(f"{base_url.rstrip('/')}/version", timeout=3).text
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Android embedded mode requires local uiautomator2 agent on {serial}"
            ) from exc
        baas.logger.kv("ATX Version", version.strip())
    else:
        device = baas.u2._wait_for_device()
        if not device:
            raise RuntimeError("USB device %s is offline " + baas.serial)
        baas.logger.kv("ATX Device", f"{baas.serial} (online)")

        version_url = baas.u2.path2url("/version")
        try:
            version = requests.get(version_url, timeout=3).text
            if version != __atx_agent_version__:
                raise EnvironmentError("atx-agent need upgrade")
            baas.logger.kv("ATX Version", version.strip())
        except (requests.RequestException, EnvironmentError):
            BAAS_U2_Initer(baas.u2._adb_device, baas.logger).install()
    baas.wait_uiautomator_start()
    baas.logger.kv("UIAutomator2", "started")


def _query_uiautomator2_resolution(baas):
    """Fetch landscape (width, height) from the ATX agent /info endpoint."""
    for _ in range(3):
        try:
            info = baas.u2.http.get('/info').json()
            w, h = info['display']['width'], info['display']['height']
            if w < h:
                w, h = h, w
            return w, h
        except Exception as exc:
            print(exc)
            time.sleep(1)


def _get_android_device_resolution(baas):
    """Initialize the device client and get the landscape game resolution."""
    baas.u2_client = U2Client.get_instance(baas.serial)
    baas.u2 = baas.u2_client.get_connection()
    if utils.is_android_native_capture():
        # The APK supplies a compatibility client for package queries. Only the
        # authenticated game capture is authoritative for the virtual display.
        baas.logger.section("Check Android Virtual Display")
        frame = baas.get_screenshot_array()
        if frame is None or not frame.size:
            raise RuntimeError("Android virtual display returned an empty frame")
        baas.latest_img_array = frame
        height, width = frame.shape[:2]
        return width, height

    check_atx(baas)
    baas.last_refresh_u2_time = time.time()
    return _query_uiautomator2_resolution(baas)


def _accept_resolution(x, y, std_x=16, std_y=9, threshold=0.05) -> bool:
    """Return True when aspect ratio ``x/y`` is within ``threshold`` of ``std_x/std_y``."""
    return abs(x / y - std_x / std_y) <= threshold


def check_screen_ratio(baas, width: int, height: int) -> None:
    """Validate that screen dimensions are 16:9 or within accepted tolerance."""
    gcd = math.gcd(width, height)
    if (width // gcd, height // gcd) == (16, 9):
        return
    baas.logger.warning(
        f"Screen Ratio: {width}:{height} is not a precise 16:9 screen, "
        "we recommend you to use a precise 16:9 screen."
    )
    if _accept_resolution(width, height, 16, 9, 0.05):
        baas.logger.info("Screen Ratio close to 16:9. Accept it.")
        return
    baas.logger.error(
        f"Invalid Screen Ratio: {width}:{height}, please adjust your screen resolution to 16:9."
    )
    raise Exception("Invalid Screen Ratio")


def check_resolution(baas) -> None:
    """Detect device/window resolution, validate aspect ratio, and size OCR shared memory."""
    if baas.is_android_device:
        baas.resolution = _get_android_device_resolution(baas)
    else:
        app_window = baas.connection.app_process_window
        if app_window.is_fullscreen_or_maximized():
            baas.resolution = app_window.get_resolution(activate=False)
            baas.logger.warning("Window is fullscreen or maximized, skip auto resize to 1280x720.")
        else:
            baas.resolution = app_window.get_resolution()
        if baas.resolution != (1280, 720):
            if app_window.is_fullscreen_or_maximized():
                baas.logger.warning(
                    "Screen Size is not 1280x720, but auto resize only works in windowed mode."
                )
            else:
                baas.logger.warning(
                    "Window client area is not 1280x720, resizing it to 1280x720."
                )
                success, final_resolution = app_window.resize_client_area(1280, 720)
                baas.resolution = app_window.get_resolution()
                if success:
                    baas.logger.info("Window client area resized to 1280x720.")
                else:
                    baas.logger.warning(
                        f"Failed to resize window client area to 1280x720, final size: {final_resolution}."
                    )

    baas.logger.kv("Screen Size", f"{baas.resolution[0]}x{baas.resolution[1]}")
    check_screen_ratio(baas, baas.resolution[0], baas.resolution[1])
    if baas.resolution[0] != 1280:
        baas.logger.warning("Screen Size is not 1280x720, we recommend you to use 1280x720.")
    if baas.ocr_img_pass_method == 0:
        baas.ocr.create_shared_memory(baas, baas.resolution[0] * baas.resolution[1] * 3)
    baas.ratio = baas.resolution[0] / 1280
    baas.logger.kv("Screen Ratio", baas.ratio)


def _wait_resolution_change_finish(baas, last_res, static_cnt=10, interval=0.3):
    """Poll PC window resolution until it stabilizes for ``static_cnt`` reads."""
    baas.logger.info("Wait Resolution Change Finish")
    cnt = 0
    latest_res = last_res
    while True:
        if cnt >= static_cnt:
            baas.logger.info(
                f"Resolution change finished, current resolution: {latest_res[0]}x{latest_res[1]}"
            )
            return latest_res
        current = baas.connection.app_process_window.get_resolution()
        if current[0] == latest_res[0] and current[1] == latest_res[1]:
            cnt += 1
        else:
            cnt = 0
            latest_res = current
        time.sleep(interval)


def handle_resolution_dynamic_change(baas) -> None:
    """React to runtime PC window resize events and grow OCR shared memory if needed."""
    new_res = baas.connection.app_process_window.get_resolution()
    if baas.resolution[0] == new_res[0] and baas.resolution[1] == new_res[1]:
        return
    baas.logger.warning(
        "Screen Resolution change detected, we don't recommend you to change screen resolution while running the script."
    )

    new_res = _wait_resolution_change_finish(baas, new_res, 10, 0.3)
    if baas.resolution[0] == new_res[0] and baas.resolution[1] == new_res[1]:
        baas.logger.info("Resolution unchanged.")
        return

    check_screen_ratio(baas, new_res[0], new_res[1])
    new_ratio = new_res[0] / 1280
    baas.logger.info(
        f"Screen Resolution changed {baas.resolution[0]}x{baas.resolution[1]} --> {new_res[0]}x{new_res[1]}"
    )
    baas.logger.info(f"Screen Size Ratio changed {baas.ratio} --> {new_ratio}")

    baas.resolution = new_res
    baas.ratio = new_ratio

    if baas.ocr_img_pass_method == 0:
        from core.ipc_manager import SharedMemory
        shm = SharedMemory.get(baas.shared_memory_name)
        if shm.size < new_res[0] * new_res[1] * 3:
            baas.logger.warning(
                f"Current shared memory size {shm.size} maybe not enough, recreate shared memory."
            )
            baas.ocr.release_shared_memory(baas.shared_memory_name)
            baas.ocr.create_shared_memory(baas, new_res[0] * new_res[1] * 3)
