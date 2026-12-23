from statistics import median

import cv2
import numpy as np
from core import color, position
from core.device import resolution
from core.utils import merge_nearby_coordinates


def screenshot_cut(self, area):
    # template is from 1280 * 720 screenshot, if real screenshot is 2560 * 1440, then ratio is 2.0
    # cut the same area from real screenshot
    return self.latest_img_array[
           int(area[1] * self.ratio):int(area[3] * self.ratio),
           int(area[0] * self.ratio):int(area[2] * self.ratio), :]


def img_cut(img, area):
    # cut image from area, don't consider ratio
    return img[area[1]:area[3], area[0]:area[2]]


def canonical_frame(baas_or_img):
    """Return a canonical 1280x720 BGR frame from a ``Baas_thread`` (cached) or ndarray."""
    if hasattr(baas_or_img, "get_canonical_frame"):
        return baas_or_img.get_canonical_frame()
    if hasattr(baas_or_img, "latest_img_array"):
        return resolution.to_canonical_720p(baas_or_img.latest_img_array)
    return resolution.to_canonical_720p(baas_or_img)


def region_diff(img_a, img_b, area):
    """Return mean per-channel abs pixel difference of ``area=(x1, y1, x2, y2)`` between two 720p frames."""
    return color.calcTotalRGBMeanABSDiff(img_cut(img_a, area), img_cut(img_b, area))


def compare_image(self, name, threshold=0.8, rgb_diff=20):
    if name not in position.image_dic[self.identifier]:  # template image not found
        return False
    area = position.get_area(self.identifier, name)
    template_img = position.image_dic[self.identifier][name]
    if hasattr(self, "get_canonical_frame"):
        ss_img = img_cut(self.get_canonical_frame(), area)
    else:
        ss_img = screenshot_cut(self, area)
    if type(rgb_diff) is int:
        if not compare_image_rgb(template_img, ss_img, rgb_diff=rgb_diff):
            return False
    if ss_img.shape[:2] != template_img.shape[:2]:
        ss_img = cv2.resize(ss_img, (template_img.shape[1], template_img.shape[0]), interpolation=cv2.INTER_AREA)
    # ss_img and template_img have the same size, similarity is a float
    similarity = cv2.matchTemplate(ss_img, template_img, cv2.TM_CCOEFF_NORMED)[0][0]
    return similarity > threshold


def getImageByName(self, name):
    return position.image_dic[self.identifier][name]

def search_in_area(self, name, area=(0, 0, 1280, 720), threshold=0.8, rgb_diff=20, ret_max_val=False):
    # search image "name" in area, return upper left point of template image if found, else return False
    if name not in position.image_dic[self.identifier]:
        if ret_max_val:
            return False, 0
        return False
    template_img = position.image_dic[self.identifier][name]
    ss_img = resize_ss_image(self, area)

    similarity = cv2.matchTemplate(ss_img, template_img, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(similarity)
    if max_val < threshold:
        if ret_max_val:  # check rgb_diff when need ret max_val
            pass
        else:
            return False

    if type(rgb_diff) == int:
        matched_area = img_cut(ss_img, (max_loc[0], max_loc[1], max_loc[0] + template_img.shape[1], max_loc[1] + template_img.shape[0]))
        if not compare_image_rgb(template_img, matched_area, rgb_diff=rgb_diff):
            if ret_max_val:
                return False, 0  # rgb diff not match, assume not found
            return False

    if max_val < threshold and ret_max_val:
        return False, max_val

    upper_left = (max_loc[0] + area[0], max_loc[1] + area[1])
    if ret_max_val:
        return upper_left, max_val
    return upper_left


def search_in_area_multiscale(
    self,
    name,
    area=(0, 0, 1280, 720),
    scales=(1.0,),
    threshold=0.8,
    rgb_diff=20,
    ret_max_val=False
):
    """Search template across multiple scales in reference 1280x720 coordinates."""
    if name not in position.image_dic[self.identifier]:
        if ret_max_val:
            return False, 0
        return False
    template_img = position.image_dic[self.identifier][name]
    ss_img = resize_ss_image(self, area)
    if ss_img.size == 0:
        if ret_max_val:
            return False, 0
        return False

    best_val = 0.0
    tpl_h, tpl_w = template_img.shape[:2]
    ss_h, ss_w = ss_img.shape[:2]
    for scale in scales:
        if scale <= 0:
            continue
        if scale == 1.0:
            scaled_tpl = template_img
        else:
            w = max(1, int(round(tpl_w * scale)))
            h = max(1, int(round(tpl_h * scale)))
            # Older Android stubs accept OpenCV flag 1 for bilinear resize but omit its name.
            interp = cv2.INTER_AREA if scale < 1.0 else getattr(cv2, "INTER_LINEAR", 1)
            scaled_tpl = cv2.resize(template_img, (w, h), interpolation=interp)
        if scaled_tpl.shape[0] > ss_h or scaled_tpl.shape[1] > ss_w:
            continue

        similarity = cv2.matchTemplate(ss_img, scaled_tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(similarity)
        if max_val < threshold:
            if max_val > best_val:
                best_val = float(max_val)
            continue

        if type(rgb_diff) == int:
            matched_area = img_cut(
                ss_img,
                (max_loc[0], max_loc[1], max_loc[0] + scaled_tpl.shape[1], max_loc[1] + scaled_tpl.shape[0])
            )
            if not compare_image_rgb(scaled_tpl, matched_area, rgb_diff=rgb_diff):
                continue

        upper_left = (max_loc[0] + area[0], max_loc[1] + area[1])
        if ret_max_val:
            return upper_left, float(max_val)
        return upper_left

    if ret_max_val:
        return False, best_val
    return False


def click_to_disappear(self, img_possible, x, y):
    msg = 'find : ' + img_possible
    while self.flag_run and compare_image(self, img_possible):
        self.logger.info(msg)
        self.click(x, y, wait_over=True)
        self.latest_img_array = self.get_screenshot_array()
    return True


def search_image_in_area(self, image, area=(0, 0, 1280, 720), threshold=0.8, rgb_diff=20):
    # search image from screenshot in area, return upper left point of template image if found, else return False
    # image may not from 1280x720
    template_img = image
    ss_img = screenshot_cut(self, area)
    similarity = cv2.matchTemplate(ss_img, template_img, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(similarity)
    if max_val < threshold:
        return False

    if type(rgb_diff) == int:
        matched_area = img_cut(ss_img, (max_loc[0], max_loc[1], max_loc[0] + template_img.shape[1], max_loc[1] + template_img.shape[0]))
        if not compare_image_rgb(template_img, matched_area, rgb_diff=rgb_diff):
            return False
    upper_left = (int(max_loc[0] / self.ratio) + area[0], int(max_loc[1] / self.ratio) + area[1])
    return upper_left


def compare_image_rgb(img1, img2, rgb_diff=20):
    # check if img average rgb are similar
    img1_average_rgb = np.mean(img1, axis=(0, 1))
    img2_average_rgb = np.mean(img2, axis=(0, 1))
    if compare_rgb(img1_average_rgb, img2_average_rgb, rgb_diff):
        return True
    return False


def compare_rgb(rgb1, rgb2, rgb_diff):
    # check if two rgb are similar
    if (
            abs(rgb1[0] - rgb2[0]) > rgb_diff or
            abs(rgb1[1] - rgb2[1]) > rgb_diff or
            abs(rgb1[2] - rgb2[2]) > rgb_diff
    ):
        return False
    return True


def click_until_image_disappear(self, x, y, region, threshold=0.8, rgb_diff=20, click_first=True):
    image = screenshot_cut(self, region)
    if click_first:
        self.click(x, y, wait_over=True)
        self.update_screenshot_array()
    while self.flag_run and search_image_in_area(self, image, region, threshold, rgb_diff):
        self.click(x, y, wait_over=True)
        self.update_screenshot_array()


def click_until_template_disappear(self, name, x, y, threshold=0.8, rgb_diff=20, click_first=True):
    if click_first:
        self.click(x, y, wait_over=True)
        self.update_screenshot_array()
    while self.flag_run and compare_image(self, name, threshold, rgb_diff):
        self.click(x, y, wait_over=True)
        self.update_screenshot_array()


def get_image_all_appear_position(
    self,
    image_template_name,
    search_area=(0, 0, 1280, 720),
    threshold=0.8,
    rgb_diff=20,
    deduplication_pixels = (5, 5)
):
    """
        Get template image all appear position in search_area
    """
    if image_template_name not in position.image_dic[self.identifier]:
        return []
    template_img = position.image_dic[self.identifier][image_template_name]  # template image
    ss_img = resize_ss_image(self, search_area)  # screenshot image
    similarity = cv2.matchTemplate(ss_img, template_img, cv2.TM_CCOEFF_NORMED)
    loc = np.where(similarity >= threshold)
    res = list(zip(*loc[::-1]))
    res = merge_nearby_coordinates(res, deduplication_pixels[0], deduplication_pixels[1])
    ret = []
    for pos in res:
        x_coords = [coord[0] for coord in pos]
        y_coords = [coord[1] for coord in pos]
        p = (int(median(x_coords)), int(median(y_coords)))
        if type(rgb_diff) is int:
            matched_area = img_cut(ss_img, (p[0], p[1], p[0] + template_img.shape[1], p[1] + template_img.shape[0]))
            if not compare_image_rgb(template_img, matched_area, rgb_diff):
                continue
        ret.append((p[0] + search_area[0], p[1] + search_area[1]))
    return ret

def resize_ss_image(self, area, interpolation=cv2.INTER_AREA):
    # resize screenshot to template image size(720 * 1280) according to ratio
    if interpolation == cv2.INTER_AREA and hasattr(self, "get_canonical_frame"):
        return img_cut(self.get_canonical_frame(), area)
    ss_img = screenshot_cut(self, area)
    if self.ratio == 1.0:
        return ss_img
    tar_size = (int(ss_img.shape[1] / self.ratio), int(ss_img.shape[0] / self.ratio))
    return cv2.resize(ss_img, tar_size, interpolation=interpolation)


def swipe_search_target_str(
        self,
        name,
        search_area=(0, 0, 1280, 720),
        threshold=0.8,
        possible_strs=None,
        target_str_index=0,
        swipe_params=(0, 0, 0, 0, 0.0, 0.0),
        ocr_language='en-us',
        ocr_region_offsets=(0, 0, 0, 0),
        ocr_str_replace_func=None,
        max_swipe_times=3,
        ocr_candidates="",
        ocr_filter_score=0.2,
        first_retry_dir=0,
        deduplication_pixels=(5, 5),
        rgb_diff=20
):
    temp = len(swipe_params)
    if temp < 4:
        raise ValueError("swipe_params must have at least 4 elements.")
    if temp == 4:
        swipe_params = (
            swipe_params[0], swipe_params[1],
            swipe_params[2], swipe_params[3],
            0.5, 0.0
        )
    elif temp == 5:
        swipe_params = (
            swipe_params[0], swipe_params[1],
            swipe_params[2], swipe_params[3],
            swipe_params[4],
            0.0
        )
    reversed_swipe_params = (
        swipe_params[2], swipe_params[3],
        swipe_params[0], swipe_params[1],
        swipe_params[4],
        swipe_params[5]
    )
    retry_swipe_dir = first_retry_dir
    if possible_strs is None:
        raise ValueError("possible_strs can't be None.")
    target_str = possible_strs[target_str_index]
    self.logger.info(f"Swipe Searching for \"{target_str}\".")
    self.logger.info("Possible strings : ")
    for i in range(len(possible_strs)):
        self.logger.info(possible_strs[i])
    for time in range(max_swipe_times):
        if time != 0:  # skip first screenshot
            self.update_screenshot_array()
        all_positions = get_image_all_appear_position(self, name, search_area, threshold, rgb_diff, deduplication_pixels)
        if len(all_positions) == 0:
            self.logger.warning("Didn't find target image, try swipe.")
            if retry_swipe_dir == 0:
                self.swipe(*swipe_params)
            else:
                self.swipe(*reversed_swipe_params)
            retry_swipe_dir ^= 1
            continue
        max_idx = -1  # impossible value
        min_idx = len(possible_strs)
        all_strs = []
        for p in all_positions:
            ocr_region = (
                max(0, p[0] + ocr_region_offsets[0]),
                max(0, p[1] + ocr_region_offsets[1]),
                min(1280, p[0] + ocr_region_offsets[0] + ocr_region_offsets[2]),
                min(720, p[1] + ocr_region_offsets[1] + ocr_region_offsets[3])
            )
            if ocr_region[2] <= ocr_region[0] or ocr_region[3] <= ocr_region[1]:
                continue
            # img = screenshot_cut(self, ocr_region)
            # cv2.imshow("img", img)
            # cv2.waitKey(0)
            ocr_str = self.ocr.get_region_res(
                baas=self,
                region=ocr_region,
                language=ocr_language,
                candidates=ocr_candidates,
                filter_score=ocr_filter_score
            )
            # check twice, before replace and after replace
            all_strs.append(ocr_str)
            if ocr_str == target_str:
                self.logger.info(f"Found \"{target_str}\" at {p}.")
                return p
            if ocr_str in possible_strs:
                idx = possible_strs.index(ocr_str)
                max_idx = max(max_idx, idx)
                min_idx = min(min_idx, idx)
                continue
            if ocr_str_replace_func is None:
                continue
            ocr_str = ocr_str_replace_func(ocr_str)
            if ocr_str == target_str:
                self.logger.info(f"Found \"{target_str}\" (replaced) at {p}.")
                return p
            if ocr_str in possible_strs:
                idx = possible_strs.index(ocr_str)
                max_idx = max(max_idx, idx)
                min_idx = min(min_idx, idx)
        self.logger.info(f"All detected strings: {all_strs}.")
        if max_idx != -1:
            if target_str_index > max_idx:
                self.logger.info(f"Target idx {target_str_index} > max idx {max_idx}.")
                self.swipe(*swipe_params)
                continue
        if min_idx != len(possible_strs):
            if target_str_index < min_idx:
                self.logger.info(f"Target idx {target_str_index} < min idx {min_idx}.")
                self.logger.info("Swipe Backward.")
                self.swipe(*reversed_swipe_params)
                continue
        self.logger.warning("Didn't find target string, try swipe.")
        if retry_swipe_dir == 0:
            self.swipe(*swipe_params)
        else:
            self.swipe(*reversed_swipe_params)
        retry_swipe_dir ^= 1

def check_geometry_pixels(img, geometry, color_range, threshold=50):
    """
    Check if the pixels in the geometry are within the RGB color range.

    Args:
        img: OpenCV BGR image array.
        geometry: Geometry object providing ``pixels() -> (y_min, x_min_list, x_max_list)``.
        color_range: 6-tuple ``(r_min, r_max, g_min, g_max, b_min, b_max)``.
        threshold: Maximum allowed count of out-of-range pixels before returning False.

    Returns:
        True if fewer than threshold pixels are outside the color range, False otherwise.
    """
    y_min, x_min_list, x_max_list = geometry.pixels()

    cnt = 0
    img_h, img_w = img.shape[:2]
    r_min, r_max, g_min, g_max, b_min, b_max = color_range

    for i in range(len(x_min_list)):
        y = y_min + i
        if y < 0 or y >= img_h:
            continue
        x0 = max(0, int(x_min_list[i]))
        x1 = min(img_w, int(x_max_list[i]) + 1)
        if x0 >= x1:
            continue
        row = img[y, x0:x1]
        # OpenCV images are BGR: channel 2 = R, channel 1 = G, channel 0 = B.
        valid = (
            (row[:, 2] >= r_min) & (row[:, 2] <= r_max) &
            (row[:, 1] >= g_min) & (row[:, 1] <= g_max) &
            (row[:, 0] >= b_min) & (row[:, 0] <= b_max)
        )
        cnt += np.count_nonzero(~valid)
        if cnt >= threshold:
            return False

    return True


def swipe_and_check_changed(
    self,
    fx: int,
    fy: int,
    tx: int,
    ty: int,
    area: tuple[int, int, int, int] = (0, 0, 1280, 720),
    duration: float = 0.4,
    post_sleep_time: float = 0.8,
    diff_threshold: float = 2.0,
) -> bool:
    """Swipe a scrollable region and return True if the region moved, or False if it hit the boundary."""
    before = screenshot_cut(self, area).copy()
    self.swipe(fx, fy, tx, ty, duration=duration, post_sleep_time=post_sleep_time)
    self.update_screenshot_array()
    after = screenshot_cut(self, area)
    return color.calcTotalRGBMeanABSDiff(before, after) >= diff_threshold


def wait_region_settle(
    self,
    area: tuple[int, int, int, int] = (0, 0, 1280, 720),
    predicate=None,
    max_checks: int = 10,
    stable_checks: int = 2,
    diff_threshold: float = 1.0,
) -> bool:
    """Wait via throttled screenshot updates until predicate() becomes truthy or a region settles.

    Returns True as soon as predicate() succeeds, or False once the region stays unchanged
    for `stable_checks` consecutive frames (or `max_checks` updates are exhausted).
    """
    if predicate is not None and predicate():
        return True
    prev = screenshot_cut(self, area).copy()
    stable = 0
    for _ in range(max_checks):
        if not self.flag_run:
            return False
        self.update_screenshot_array()
        if predicate is not None and predicate():
            return True
        curr = screenshot_cut(self, area)
        if color.calcTotalRGBMeanABSDiff(prev, curr) < diff_threshold:
            stable += 1
            if stable >= stable_checks:
                return False
        else:
            stable = 0
        prev = curr.copy()
    return False


def click_and_wait_change(
    self,
    x: int,
    y: int,
    area: tuple[int, int, int, int] = (0, 0, 1280, 720),
    duration: float = 0.0,
    max_checks: int = 12,
    retry_every: int = 4,
    diff_threshold: float = 5.0,
) -> bool:
    """Click a control (retrying if input is dropped during fade-in) until the target region changes."""
    before = screenshot_cut(self, area).copy()
    for idx in range(max_checks):
        if not self.flag_run:
            return False
        if idx == 0 or (retry_every > 0 and idx % retry_every == 0):
            self.click(x, y, count=1, duration=duration)
        self.update_screenshot_array()
        after = screenshot_cut(self, area)
        if color.calcTotalRGBMeanABSDiff(before, after) >= diff_threshold:
            return True
    return False
