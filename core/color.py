from __future__ import annotations

import time
import typing
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from core.Baas_thread import Baas_thread


def wait_loading(self: Baas_thread) -> None:
    startTime = time.time()
    # Home artwork can match the sparse loading colors. A confirmed page
    # must take precedence so navigation can inspect its own end conditions.
    while (self.flag_run and not match_rgb_feature(self, "main_page") and
           match_rgb_feature(self, "loadingNotWhite") and match_rgb_feature(self, "loadingWhite")):
        self.update_screenshot_array()
        if not self.flag_run or match_rgb_feature(self, "main_page"):
            break
        loadingTime = round(time.time() - startTime, 3)
        self.logger.info("Detected loading, loading time: " + str(loadingTime))
        time.sleep(self.screenshot_interval)
    return


def _get_rgb_at_index(self, row: int, col: int):
    img = self.latest_img_array
    if img is None or img.ndim < 3:
        return None
    h, w = img.shape[:2]
    if not (0 <= row < h and 0 <= col < w):
        return None
    return img[row, col]


def _pixel_in_rgb_range(pixel, r_min, r_max, g_min, g_max, b_min, b_max):
    return (r_min <= pixel[2] <= r_max and
            g_min <= pixel[1] <= g_max and
            b_min <= pixel[0] <= b_max)


def rgb_in_range(self, x: int, y: int, r_min: int, r_max: int, g_min: int, g_max: int, b_min: int, b_max: int,
                 check_nearby=False, nearby_range=1):
    row = int(y * self.ratio)
    col = int(x * self.ratio)
    pixel = _get_rgb_at_index(self, row, col)
    if pixel is None:
        return False
    if _pixel_in_rgb_range(pixel, r_min, r_max, g_min, g_max, b_min, b_max):
        return True
    if check_nearby:
        for i in range(nearby_range * -1, nearby_range + 1):
            for j in range(nearby_range * -1, nearby_range + 1):
                pixel = _get_rgb_at_index(self, row + i, col + j)
                if pixel is not None and _pixel_in_rgb_range(pixel, r_min, r_max, g_min, g_max, b_min, b_max):
                    return True
    return False


def match_rgb_feature(self, featureName):
    """
    Check if all RGB values in the specified feature are within the defined range.

    Args:
        self: The BAAS thread.
        featureName (str): The name of the feature to match.

    Returns:
        bool: True if all RGB values in the feature are within the range, False otherwise.
    """
    if featureName not in self.rgb_feature:
        return False
    for i in range(0, len(self.rgb_feature[featureName][0])):
        if not rgb_in_range(self,
                            self.rgb_feature[featureName][0][i][0],
                            self.rgb_feature[featureName][0][i][1],
                            self.rgb_feature[featureName][1][i][0],
                            self.rgb_feature[featureName][1][i][1],
                            self.rgb_feature[featureName][1][i][2],
                            self.rgb_feature[featureName][1][i][3],
                            self.rgb_feature[featureName][1][i][4],
                            self.rgb_feature[featureName][1][i][5]):
            return False
    return True


def match_any_rgb_feature(self: Baas_thread, featureList: list[typing.Union[tuple, str]]) -> bool:
    for rgb_feature in featureList:
        if match_rgb_feature(self, rgb_feature):
            return True
    return False


def match_any_rgb_in_feature(self, featureName):
    """
    Check if any RGB values in the specified feature are within the defined range.

    Args:
        self: The BAAS thread.
        featureName (str): The name of the feature to match.

    Returns:
        bool: True if at least a group of RGB values in the feature are within the range, False otherwise.
    """
    if featureName in self.rgb_feature:
        for i in range(0, len(self.rgb_feature[featureName][0])):
            if rgb_in_range(self,
                            self.rgb_feature[featureName][0][i][0],
                            self.rgb_feature[featureName][0][i][1],
                            self.rgb_feature[featureName][1][i][0],
                            self.rgb_feature[featureName][1][i][1],
                            self.rgb_feature[featureName][1][i][2],
                            self.rgb_feature[featureName][1][i][3],
                            self.rgb_feature[featureName][1][i][4],
                            self.rgb_feature[featureName][1][i][5]):
                return True
    return False


def match_each_rgb_in_feature(self, featureName: str) -> list[bool]:
    """Vectorized per-point RGB range check for all coordinates in featureName."""
    rgb_feature = getattr(self, "rgb_feature", None)
    if not rgb_feature or featureName not in rgb_feature:
        return []
    coords, ranges = rgb_feature[featureName]
    n = len(coords)
    if n == 0:
        return []
    img = getattr(self, "latest_img_array", None)
    if img is None or img.ndim < 3 or img.shape[0] == 0 or img.shape[1] == 0:
        return [False] * n
    pts = np.trunc(np.asarray(coords, dtype=np.float64) * self.ratio).astype(np.intp)
    bounds = np.asarray(ranges)
    cols, rows = pts[:, 0], pts[:, 1]
    h, w = img.shape[:2]
    in_bounds = (rows >= 0) & (rows < h) & (cols >= 0) & (cols < w)
    pixels = img[np.clip(rows, 0, h - 1), np.clip(cols, 0, w - 1)]
    matched = (
        in_bounds
        & (bounds[:, 0] <= pixels[:, 2]) & (pixels[:, 2] <= bounds[:, 1])
        & (bounds[:, 2] <= pixels[:, 1]) & (pixels[:, 1] <= bounds[:, 3])
        & (bounds[:, 4] <= pixels[:, 0]) & (pixels[:, 0] <= bounds[:, 5])
    )
    return matched.tolist()


def get_task_stars_state(self, is_mainline: bool = False) -> tuple[int, int, int]:
    """Check each of the 3 star sub-objectives ordered from top to bottom.

    Returns:
        A 3-tuple (star_1, star_2, star_3) where 1 means achieved, 0 means
        unachieved, and -1 means unknown.
    """
    sss_hits = match_each_rgb_in_feature(self, "mainLineTaskSSS" if is_mainline else "sideTaskSSS")
    nopass_hits = match_each_rgb_in_feature(self, "mainLineTaskNoPass" if is_mainline else "sideTaskNoPass")
    if len(sss_hits) != 3 or len(nopass_hits) != 3:
        return (-1, -1, -1)
    return (
        1 if sss_hits[0] else (0 if nopass_hits[0] else -1),
        1 if sss_hits[1] else (0 if nopass_hits[1] else -1),
        1 if sss_hits[2] else (0 if nopass_hits[2] else -1),
    )


def check_sweep_availability(self, is_mainline=False):
    if is_mainline:
        if match_rgb_feature(self, "mainLineTaskNoPass"):
            return "no-pass"
        if match_rgb_feature(self, "mainLineTaskSSS"):
            return "sss"
        if match_any_rgb_in_feature(self, "mainLineTaskSSS"):
            return "pass"
    if not is_mainline:
        if match_rgb_feature(self, "sideTaskNoPass"):
            return "no-pass"
        if match_rgb_feature(self, "sideTaskSSS"):
            return "sss"
        if match_any_rgb_in_feature(self, "sideTaskSSS"):
            return "pass"
    return "unknown"


def getRegionMeanRGB(image, x1, y1, x2, y2):
    return image[y1:y2, x1:x2].mean(axis=0).mean(axis=0)


def compareTotalRGBDiff(rgb1, rgb2, threshold):
    return calcTotalRGBDiff(rgb1, rgb2) < threshold


def compareEachRGBDiff(rgb1, rgb2, threshold):
    if type(threshold) is int:
        threshold = [threshold, threshold, threshold]
    return abs(rgb1[0] - rgb2[0]) < threshold[0] and abs(rgb1[1] - rgb2[1]) < threshold[1] and abs(rgb1[2] - rgb2[2]) < \
        threshold[2]


def calcTotalRGBDiff(rgb1, rgb2):
    return abs(rgb1[0] - rgb2[0]) + abs(rgb1[1] - rgb2[1]) + abs(rgb1[2] - rgb2[2])


def calcTotalRGBMeanABSDiff(img1, img2) -> float:
    """Compute mean per-channel absolute pixel difference safely without uint8 underflow."""
    if img1 is None or img2 is None or img1.shape != img2.shape or img1.size == 0:
        return 999.0
    return float(np.abs(img1.astype(np.float32) - img2.astype(np.float32)).mean())


def create_rgb_feature(self, name, pos_list, rgb_list):
    self.rgb_feature[name] = [pos_list, rgb_list]


def remove_rgb_feature(self, name):
    if name in self.rgb_feature:
        del self.rgb_feature[name]


def _slice_area(img: np.ndarray, area: tuple[int, int, int, int]) -> np.ndarray:
    x1, y1, x2, y2 = area
    return img[y1:y2, x1:x2]


def region_mean_bgr(img: np.ndarray, area: tuple[int, int, int, int]) -> tuple[float, float, float]:
    """Return mean ``(B, G, R)`` intensity over ``area=(x1, y1, x2, y2)``."""
    patch = _slice_area(img, area)
    if patch.size == 0:
        return (0.0, 0.0, 0.0)
    mb, mg, mr = patch.mean(axis=(0, 1))
    return (float(mb), float(mg), float(mr))


def region_gray_stats(img: np.ndarray, area: tuple[int, int, int, int]) -> tuple[float, float]:
    """Return ``(mean, std)`` grayscale intensity over ``area=(x1, y1, x2, y2)``."""
    patch = _slice_area(img, area)
    if patch.size == 0:
        return (0.0, 0.0)
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.ndim == 3 else patch
    return (float(gray.mean()), float(gray.std()))


def region_rgb_ratio(
    img: np.ndarray,
    area: tuple[int, int, int, int],
    rgb_range: tuple[int, int, int, int, int, int],
) -> float:
    """Return fraction ``[0..1]`` of pixels in ``area`` inside ``(r_min, r_max, g_min, g_max, b_min, b_max)``."""
    patch = _slice_area(img, area)
    if patch.size == 0:
        return 0.0
    r_min, r_max, g_min, g_max, b_min, b_max = rgb_range
    mask = (
        (patch[:, :, 2] >= r_min) & (patch[:, :, 2] <= r_max)
        & (patch[:, :, 1] >= g_min) & (patch[:, :, 1] <= g_max)
        & (patch[:, :, 0] >= b_min) & (patch[:, :, 0] <= b_max)
    )
    return float(mask.mean())


def region_hsv_ratio(
    img: np.ndarray,
    area: tuple[int, int, int, int],
    hsv_range: tuple[int, int, int, int, int, int],
) -> float:
    """Return fraction ``[0..1]`` of pixels in ``area`` inside ``(h_min, h_max, s_min, s_max, v_min, v_max)``."""
    patch = _slice_area(img, area)
    if patch.size == 0:
        return 0.0
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    h_min, h_max, s_min, s_max, v_min, v_max = hsv_range
    mask = (
        (hsv[:, :, 0] >= h_min) & (hsv[:, :, 0] <= h_max)
        & (hsv[:, :, 1] >= s_min) & (hsv[:, :, 1] <= s_max)
        & (hsv[:, :, 2] >= v_min) & (hsv[:, :, 2] <= v_max)
    )
    return float(mask.mean())
