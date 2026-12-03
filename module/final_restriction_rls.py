import re
import time
import numpy as np
from math import floor, ceil
from datetime import datetime, timedelta


from core import position
from core.image import compare_image, search_in_area, resize_ss_image, check_geometry_pixels, swipe_search_target_str
from core.color import rgb_in_range
from core.exception import FunctionCallTimeout
from core.geometry.parallelogram import Parallelogram
from core.picture import GAME_ONE_TIME_POP_UPS, MAIN_PAGE_BUS_BUTTON, co_detect
from module.main_story import set_acc_and_auto

FINAL_RESTRICTION_RLS_CLEAR_UNIT_ROW_COUNT = 4
FINAL_RESTRICTION_RLS_FRONT_STUDENT_CNT = 6
FINAL_RESTRICTION_RLS_BACK_STUDENT_CNT = 4
FINAL_RESTRICTION_RLS_MAX_CHARACTER_COUNT = FINAL_RESTRICTION_RLS_FRONT_STUDENT_CNT + FINAL_RESTRICTION_RLS_BACK_STUDENT_CNT
FINAL_RESTRICTION_RLS_MAX_STAGE = 124
FINAL_RESTRICTION_RLS_MAX_STAGE_LIST = [24, 49, 74, 99, 124]
FINAL_RESTRICTION_RLS_PIXEL_STAGE_NOT_SELECTED = [66, 126, 60, 146, 128, 188]
FINAL_RESTRICTION_RLS_PIXEL_STAGE_SELECTED = [184, 224, 178, 218, 204, 255]
FINAL_RESTRICTION_RLS_PIXEL_STAGE_CLEARED_NOT_SELECTED = [145, 183, 165, 208, 200, 245]
FINAL_RESTRICTION_RLS_OCR_LANGUAGE_BY_IDENTIFIER = {
    "CN": "zh-cn",
    "JP": "ja-jp",
    "Global_en-us": "en-us",
    "Global_zh-tw": "zh-tw",
    "Global_ko-kr": "ko-kr",
}
# Top-right battle pause button (white face + dark || bars) at y=48; appears
# only after the battle intro animation and speed-button white flash settle.
FINAL_RESTRICTION_RLS_BATTLE_PAUSE_POINTS = [[1216, 48], [1227, 48], [1237, 48], [1248, 48]]
FINAL_RESTRICTION_RLS_BATTLE_PAUSE_RGBS = [
    [210, 255, 210, 255, 220, 255],
    [25, 80, 50, 105, 80, 135],
    [25, 80, 50, 105, 80, 135],
    [210, 255, 210, 255, 220, 255],
]
STORY_SPOILER_WARNING_FEATURE = [
    [[100, 220], [1180, 220], [100, 477], [1180, 477], [420, 657], [600, 657], [680, 657], [860, 657]],
    [
        [180, 255, 0, 40, 0, 40],
        [180, 255, 0, 40, 0, 40],
        [180, 255, 0, 40, 0, 40],
        [180, 255, 0, 40, 0, 40],
        [190, 255, 210, 255, 220, 255],
        [190, 255, 210, 255, 220, 255],
        [80, 160, 190, 255, 230, 255],
        [80, 160, 190, 255, 230, 255],
    ],
]
FINAL_RESTRICTION_RLS_FAIL_CONFIRM_IMGS = (
    "normal_task_fail-confirm",
    "final_restriction_rls_fail-confirm",
)
FINAL_RESTRICTION_RLS_BATTLE_END_IMGS = [
    "normal_task_fail-confirm",
    "final_restriction_rls_fail-confirm",
    "normal_task_fight-confirm",
]
FINAL_RESTRICTION_RLS_OPEN_STATE_FALLBACK_TIMEOUT = 5
FINAL_RESTRICTION_RLS_NEXT_OPEN_CROSS_YEAR_THRESHOLD = timedelta(days=7)
FINAL_RESTRICTION_RLS_NEXT_OPEN_SAME_DAY_RETRY_DELAY = timedelta(hours=1)


def _has_state_close_asset(self):
    identifier = getattr(self, "identifier", None)
    if not identifier:
        return False
    area = position.image_x_y_range.get(identifier, {}).get("final_restriction_rls", {}).get("state-close")
    tpl = position.image_dic.get(identifier, {}).get("final_restriction_rls_state-close")
    return bool(area and len(area) == 4 and tpl is not None)


def implement(self):
    self.to_main_page()
    to_page_select_stage_menu(self)
    open_ = get_open_state(self) == "Open"
    if open_:
        _end = detect_battle_open_time(self)
        if _end is None:
            self.logger.error("Failed to detect Final Restriction Rls battle open time, abort")
            return False
        _next = _end + timedelta(minutes=1)
        curr_stage = get_highest_passed_stage(self)
        if curr_stage == FINAL_RESTRICTION_RLS_MAX_STAGE:
            self.logger.info("Already Passed Highest Stage, Quit")
        else:
            if not push_stage(self, curr_stage):
                self.logger.warning("Push stage aborted before completion; keep default retry schedule")
                return False
    else:
        if not _has_state_close_asset(self):
            self.logger.info(
                f"No state-close template for [ {getattr(self, 'identifier', None)} ]; "
                "skipping next-open-time OCR and keeping default scheduler interval."
            )
            return True
        _next = detect_battle_next_open_time(self)
        if _next is None:
            self.logger.error("Failed to detect Final Restriction Rls next open time, abort")
            return False

    now = datetime.now()
    self.next_time = max(0, ceil((_next - now).total_seconds()))
    return True


def _safe_replace_year(dt, year):
    try:
        return dt.replace(year=year)
    except ValueError:
        # Handle Feb 29 rolling into a non-leap year.
        return dt.replace(year=year, day=28)


def _parse_battle_next_open_time(text, server, now=None):
    if now is None:
        now = datetime.now()
    match = re.search(r'(\d{1,2})\s*[/-]\s*(\d{1,2})', text or "")
    if not match:
        return None
    month, day = int(match.group(1)), int(match.group(2))
    hour = 10 if server in ["JP", "Global"] else 11
    try:
        next_open = datetime(now.year, month, day, hour, 0)
    except ValueError:
        return None
    if next_open <= now:
        if now - next_open > FINAL_RESTRICTION_RLS_NEXT_OPEN_CROSS_YEAR_THRESHOLD:
            next_open = _safe_replace_year(next_open, now.year + 1)
        else:
            next_open = now + FINAL_RESTRICTION_RLS_NEXT_OPEN_SAME_DAY_RETRY_DELAY
    return next_open


def _parse_battle_open_time(text, now=None):
    if now is None:
        now = datetime.now()
    text = text or ""
    # Prefer exact 2-digit zero-padded MM/DD HH:MM or MM-DD HH:MM so dropped
    # spaces between date and time (e.g. "11/2714:00" or "11-1110:00") parse cleanly.
    matches = re.findall(r'(\d{2})\s*[/-]\s*(\d{2})\s*(\d{2})\s*:\s*(\d{2})', text)
    if len(matches) < 2:
        matches = re.findall(r'(\d{1,2})\s*[/-]\s*(\d{1,2})\s+(\d{1,2})\s*:\s*(\d{2})', text)
    if len(matches) < 2:
        return None
    try:
        start = datetime(now.year, int(matches[0][0]), int(matches[0][1]), int(matches[0][2]), int(matches[0][3]))
        end = datetime(now.year, int(matches[1][0]), int(matches[1][1]), int(matches[1][2]), int(matches[1][3]))
    except ValueError:
        return None

    if end < start:
        if now >= start:
            end = _safe_replace_year(end, now.year + 1)
        else:
            start = _safe_replace_year(start, now.year - 1)
    return start, end


def _extract_highest_passed_stage_prefix(text):
    text = (text or "").strip()
    text = re.split(r'[(\uff08]', text, maxsplit=1)[0].strip()
    text = re.sub(r'\d+\s*:\s*\d{2}.*', '', text).strip()
    return text


def _parse_highest_passed_stage(text):
    prefix = _extract_highest_passed_stage_prefix(text)
    match = re.search(r'\d+', prefix)
    if not match:
        return 0
    stage = int(match.group(0))
    if 1 <= stage <= FINAL_RESTRICTION_RLS_MAX_STAGE:
        return stage
    return 0


def detect_battle_next_open_time(self):
    self.logger.info("Detect Battle Next Open Time")
    ocr_region = (221, 653, 274, 680)
    last_text = ""
    for attempt in range(3):
        if attempt > 0:
            self.update_screenshot_array()
        text = self.ocr.get_region_res(
            self,
            ocr_region,
            "en-us",
            "Final Restriction Rls Battle Next Open Time",
            "0123456789/-"
        )
        last_text = text
        next_open = _parse_battle_next_open_time(text, self.server)
        if next_open is not None:
            self.logger.info(f"Next Open Time : {next_open}")
            set_final_restriction_rls_config_info(self, "next_open_time", next_open.timestamp())
            return next_open
    self.logger.warning(f"Failed to detect battle next open time from text [{last_text}]")
    return None


def detect_battle_open_time(self):
    self.logger.info("Detect Battle Open Time")
    ocr_region = (124, 653, 410, 680) if getattr(self, "identifier", None) == "Global_en-us" else (136, 653, 410, 680)
    last_text = ""
    for attempt in range(3):
        if attempt > 0:
            self.update_screenshot_array()
        text = self.ocr.get_region_res(
            self,
            ocr_region,
            "en-us",
            "Final Restriction Rls Battle Open Time",
            "0123456789/:~- "
        )
        last_text = text
        parsed = _parse_battle_open_time(text)
        if parsed is not None:
            start, end = parsed
            self.logger.info(f"Start : {start}")
            self.logger.info(f"End   : {end}")
            set_final_restriction_rls_config_info(self, "start_time", start.timestamp())
            set_final_restriction_rls_config_info(self, "end_time", end.timestamp())
            return end
    self.logger.warning(f"Failed to detect battle open time from text [{last_text}]")
    return None


def push_stage(self, start):
    """
        Push final restriction rls to the highest stage
    """
    index = get_next_max_stage_index(start)
    while index is not None:
        stage_index = FINAL_RESTRICTION_RLS_MAX_STAGE_LIST[index]
        self.logger.info(f"<<< Stage {stage_index} >>>")
        to_page_select_stage(self, True)
        if not select_stage(self, index):
            return False
        if not select_accurate_stage(self, stage_index, index):
            return False
        if complete_battle(self):
            set_final_restriction_rls_config_info(self, "passed_stage", stage_index)
            index = get_next_max_stage_index(stage_index)
            start = stage_index
            if index is None:
                self.logger.info("Passed Highest Stage, Quit")
                return True
        else:
            break

    l = start + 1
    r = FINAL_RESTRICTION_RLS_MAX_STAGE_LIST[index]
    while l + 1 <= r:
        mid = floor((l + r) / 2)
        self.logger.info(f"<<< Stage {mid} >>>")
        if not select_accurate_stage(self, mid, index):
            return False
        if complete_battle(self):
            set_final_restriction_rls_config_info(self, "passed_stage", mid)
            l = mid + 1
        else:
            r = mid
    return True

def set_final_restriction_rls_config_info(self, key, value):
    data = self.config.final_restriction_rls
    data[key] = value
    self.config_set.set("final_restriction_rls", data)

def complete_battle(self):
    """
        Returns:
            True if battle succeeded else False
    """
    self.logger.info("Start Battle")
    method = self.config.final_restriction_rls_employ_formation_method
    self.logger.info(f"Employ Formation Method : [ {method} ]")
    if method == "copy_clear_unit":
        ret = select_and_copy_clear_unit(self)
        if ret == 0:
            if not employ_team_from_preset(self, 1, 1):
                return False
        elif ret in [-1, 1]: # empty unit or failed to find a unit available
            return False
    elif method == "default":
        pass
    if enter_battle(self) == "final-restriction-rls-fighting-ready":
        set_acc_and_auto(self, img_ends=FINAL_RESTRICTION_RLS_BATTLE_END_IMGS)
    ret = wait_battle_result(self)
    log = "Battle " + ("SUCCEEDED" if ret else "FAILED")
    self.logger.info(log)

    self.logger.info("Return to page Select Accurate Stage.")
    to_page_select_accurate_stage(self)
    return ret


def enter_battle(self):
    base_pts, base_rgbs = self.rgb_feature["final-restriction-rls-fighting_feature"]
    self.rgb_feature["final-restriction-rls-fighting-ready"] = [
        list(base_pts) + FINAL_RESTRICTION_RLS_BATTLE_PAUSE_POINTS,
        list(base_rgbs) + FINAL_RESTRICTION_RLS_BATTLE_PAUSE_RGBS,
    ]
    img_possibles = {
        "final_restriction_rls_button-enter-stage": (1134, 650),
        "final_restriction_rls_formation-menu": (1175, 665),
        "main_page_skip-notice": (769, 503),
        'plot_menu': (1202, 37),
        'plot_skip-plot-button': (1208, 116),
        'plot_skip-plot-notice': (770, 519)
    }
    img_ends = list(FINAL_RESTRICTION_RLS_BATTLE_END_IMGS)
    rgb_end = "final-restriction-rls-fighting-ready"
    return co_detect(self, rgb_end, None, img_ends, img_possibles, tentative_click=True, tentative_x=640, tentative_y=360, max_fail_cnt=5)

def wait_battle_result(self):
    self.logger.info("Wait Battle Result")
    self.rgb_feature["final-restriction-rls-battle-pause"] = [
        FINAL_RESTRICTION_RLS_BATTLE_PAUSE_POINTS,
        FINAL_RESTRICTION_RLS_BATTLE_PAUSE_RGBS,
    ]
    rgb_possibles = {
        "final-restriction-rls-fighting_feature": (-1, -1),
        "final-restriction-rls-battle-pause": (-1, -1),
    }
    img_possibles = {
        "main_page_skip-notice": (769, 503)
    }
    img_ends = list(FINAL_RESTRICTION_RLS_BATTLE_END_IMGS)
    res = co_detect(
        self,
        None,
        rgb_possibles,
        img_ends,
        img_possibles,
        tentative_click=True,
        tentative_x=640,
        tentative_y=360,
        max_fail_cnt=15,
    )
    if res in FINAL_RESTRICTION_RLS_FAIL_CONFIRM_IMGS:
        return False
    return True

def select_and_copy_clear_unit(self):
    """
        Returns:
            0  : Successfully choose a team
            1  : Failed to choose a team with passed characters
            -1 : All team empty, skip this fight
    """
    self.logger.info("Select Clear Unit")
    _max_absent = self.config.final_restriction_rls_employ_formation_copy_clear_unit_max_unavailable_student_count
    _max_refresh = self.config.final_restriction_rls_employ_formation_copy_clear_unit_max_refresh_count
    self.logger.info(f"Max Absent Character : {_max_absent}")
    self.logger.info(f"Max Refresh Time     : {_max_refresh}")

    to_page_clear_unit(self)

    _refresh_cnt = 0
    _ret = 1
    while _refresh_cnt < _max_refresh:
        _t_start = time.time()
        state = get_clear_unit_state(self)
        _t_end = time.time()
        ret = log_clear_unit_info(self, state, _max_absent, _t_end - _t_start)
        if ret == -1:
            self.logger.info("Empty unit detected assume no one ever passed this stage, Skip")
            _ret =  -1
            break
        if ret is not None:
            copy_clear_unit(self, ret)
            _ret = 0
            break
        _refresh_cnt += 1
        self.logger.info(f"Refresh Clear Unit List : {_refresh_cnt}")
        self.click(248, 133, duration=1.0, wait_over=True)
        self.update_screenshot_array()

    if _ret == 1:
        self.logger.info("Failed to choose a clear unit with available characters, skip this stage")

    to_page_select_accurate_stage(self)
    return _ret

def copy_clear_unit(self, index):
    # Copy clear unit to preset col 1 row 1
    button_copy_y = [228, 333, 442, 547][index]
    img_possibles = {
        "final_restriction_rls_clear-unit-menu": (1064, button_copy_y),
        "final_restriction_rls_copy-clear-unit-student-unavailable-notice": (763, 498)
    }
    img_end = "final_restriction_rls_formation-overwrite-menu"
    co_detect(self, None, None, img_end, img_possibles, skip_first_screenshot=True)
    # Ensure preset tab 1 is active before overwriting slot 1.
    img_possibles = {
        "final_restriction_rls_formation-overwrite-menu": (178, 153)
    }
    co_detect(self, "preset_choose1", None, None, img_possibles, skip_first_screenshot=True)
    img_possibles = {
        "final_restriction_rls_formation-overwrite-menu": (1123, 359),
        "final_restriction_rls_formation-overwrite-notice": (763, 574),
        "final_restriction_rls_formation-overwrite-success-notice": (640, 503),
        "final_restriction_rls_clear-unit-menu": (1103, 135)
    }
    img_end = "final_restriction_rls_button-enter-stage"
    co_detect(self, None, None, img_end, img_possibles, skip_first_screenshot=True)

def employ_team_from_preset(self, col=1, row=1):
    img_possibles = {
        "final_restriction_rls_button-enter-stage" : (1143, 660)
    }
    img_ends = "final_restriction_rls_formation-menu"
    co_detect(self, img_reactions=img_possibles, img_ends=img_ends, skip_first_screenshot=True)

    img_possibles = {
        "final_restriction_rls_formation-menu": (1204, 486),
        "normal_task_formation-preset": (178 + (col - 1) * 156, 153)
    }
    rgb_ends = "preset_choose" + str(col)
    co_detect(self, img_reactions=img_possibles, rgb_ends=rgb_ends, skip_first_screenshot=True)

    offsets = {
        'CN': (-1103, 0, 16, 33),
        'Global_en-us': (-1048, -4, 20, 36),
        'Global_ko-kr': (-1105, -4, 20, 36),
        'Global_zh-tw': (-1105, -4, 20, 36),
        'JP': (-1103, 0, 16, 33)
    }

    presetButtonPos = swipe_search_target_str(
        self,
        "normal_task_formation-edit-preset-name",
        search_area=(1156, 201, 1229, 553),
        threshold=0.8,
        possible_strs=["1", "2", "3", "4", "5"],
        target_str_index=row - 1,
        swipe_params=(145, 578, 145, 273, 1.0, 0.5),
        ocr_language="en-us",
        ocr_region_offsets=offsets[self.identifier],
        ocr_str_replace_func=None,
        max_swipe_times=5,
        ocr_candidates="12345",
        ocr_filter_score=0.2
    )
    if not presetButtonPos:
        self.logger.warning(f"Failed to locate formation preset col={col}, row={row}")
        img_possibles = {
            "normal_task_formation-preset": (1235, 102)
        }
        co_detect(self, None, None, "final_restriction_rls_formation-menu", img_possibles, skip_first_screenshot=True)
        return False
    preset_y = presetButtonPos[1] + 144

    img_possibles = {
        "normal_task_formation-preset": (1151, preset_y),
        "normal_task_formation-set-confirm": (761, 574),
    }

    img_end = "final_restriction_rls_formation-menu"
    co_detect(self, None, None, img_end, img_possibles, skip_first_screenshot=True)
    return True

def log_clear_unit_info(self, state, _max_absent, _t):
    ret = None
    empty_row_count = 0
    ms = int(_t * 1000)
    self.logger.info(f"Clear Unit State | {ms}ms")
    self.logger.info("Row Front    Back      State")
    for i in range(FINAL_RESTRICTION_RLS_CLEAR_UNIT_ROW_COUNT):
        st = str(i+1) + " : "
        temp = ''.join(["EXO"[x] for x in state[i]])
        temp = temp[:FINAL_RESTRICTION_RLS_FRONT_STUDENT_CNT] + " | " + temp[FINAL_RESTRICTION_RLS_BACK_STUDENT_CNT*(-1):]
        st += temp
        if np.count_nonzero(state[i] == 0) == FINAL_RESTRICTION_RLS_MAX_CHARACTER_COUNT:  # all empty
            st += "  <-- Empty"
            empty_row_count += 1
        elif np.count_nonzero(state[i] == 1) <= _max_absent:
            st += "  <-- Valid"
            if ret is None:
                ret = i
        else:
            st += "  <-- Invalid"
        self.logger.info(st)
    if ret is None and empty_row_count == FINAL_RESTRICTION_RLS_CLEAR_UNIT_ROW_COUNT:
        return -1
    return ret

def to_page_clear_unit(self):
    img_possibles = {
        "final_restriction_rls_menu": (923, 670)
    }
    img_end = "final_restriction_rls_clear-unit-menu"
    co_detect(self, None, None, img_end, img_possibles, skip_first_screenshot=True)

def get_stage_index_boxes(self):
    ret = []
    colors = [
        FINAL_RESTRICTION_RLS_PIXEL_STAGE_NOT_SELECTED,
        FINAL_RESTRICTION_RLS_PIXEL_STAGE_SELECTED,
        FINAL_RESTRICTION_RLS_PIXEL_STAGE_CLEARED_NOT_SELECTED,
    ]
    start_x = 574
    end_x = 1223
    y = 480
    i = start_x
    cnt = 0
    max_pixel_cnt = 100
    last_valid_type = -1
    while i <= end_x:
        matched_type = -1
        if last_valid_type != -1:
            temp = colors[last_valid_type]
            if rgb_in_range(self, i, y, temp[0], temp[1], temp[2], temp[3], temp[4], temp[5]):
                matched_type = last_valid_type
        if matched_type == -1:
            for t, temp in enumerate(colors):
                if t == last_valid_type:
                    continue
                if rgb_in_range(self, i, y, temp[0], temp[1], temp[2], temp[3], temp[4], temp[5]):
                    matched_type = t
                    break
        if matched_type == -1:
            # do not match any color
            cnt = 0
            last_valid_type = -1
        elif matched_type == last_valid_type:
            # match last color
            cnt += 1
            if cnt == max_pixel_cnt:
                ret.append((i - max_pixel_cnt, last_valid_type))
        else:
            # match another color
            cnt = 1
            last_valid_type = matched_type
        i += 1
    return ret

def _flatten_stage_index_bg(crop_bgr, is_selected, is_cleared=False):
    """
    Preserve stage-index digit pixels (including anti-aliased edges) and flatten
    non-digit background pixels (diagonal background split, top-left slanted
    border wedge, glow effects, and Android Pointer Location red dot) to a
    uniform card fill color so an 80px crop safely fits 3-digit stages (100-124)
    without hallucinating trailing digits.

    Docs: https://baas.wiki/docs/zh/reference/recognition-methods/#水平扫描线游程定位与动态选关条
    """
    if crop_bgr is None or crop_bgr.size == 0:
        return crop_bgr
    out = crop_bgr.copy()
    b = crop_bgr[:, :, 0].astype(int)
    g = crop_bgr[:, :, 1].astype(int)
    r = crop_bgr[:, :, 2].astype(int)
    if is_selected:
        # Selected card: dark-purple digits (~94, 61, 110) on bright lavender (~204, 199, 244).
        # Exclude pure red Pointer Location dots (255, 0, 0) and bright cyan/white glow.
        is_red_dot = (r > 200) & (g < 80) & (b < 80)
        is_digit = (g < 185) & (r < 195) & (b < 225) & (~is_red_dot)
        out[~is_digit] = (244, 199, 204)  # BGR of RGB(204, 199, 244)
    elif is_cleared:
        # Cleared unselected card: dark navy digits (~33, 37, 60) on bright silver-blue (~169, 189, 225).
        # Exclude pure red Pointer Location dots and flatten background/glow and the top-left
        # slanted border wedge to uniform card fill.
        is_red_dot = (r > 200) & (g < 80) & (b < 80)
        is_digit = (r < 155) & (g < 175) & (b < 205) & (~is_red_dot)
        out[~is_digit] = (225, 189, 169)  # BGR of RGB(169, 189, 225)
        if out.shape[0] >= 16 and out.shape[1] >= 32:
            yy, xx = np.ogrid[:out.shape[0], :out.shape[1]]
            out[(yy + 2 * xx) < 9] = (225, 189, 169)
    else:
        # Unselected card: neutral light-grey digits (~157, 162, 177; B-R ~= 20)
        # over blue-purple background on both sides of the diagonal (R <= 111; B-R = 57..63).
        # Requiring both (B-R) < 52 and R > 112 removes both sides of the diagonal
        # split and the dark top-left border wedge while keeping anti-aliased edges.
        is_digit = ((b - r) < 52) & (r > 112)
        out[~is_digit] = (137, 94, 78)  # BGR of RGB(78, 94, 137)
    return out


def select_accurate_stage(self, target_stage_index, stage_region_index):
    """
        Detect stage numbers and find target_stage_index.
        Docs: https://baas.wiki/docs/zh/reference/recognition-methods/#水平扫描线游程定位与动态选关条
    """
    _min = (FINAL_RESTRICTION_RLS_MAX_STAGE_LIST[stage_region_index-1] + 1) if stage_region_index >= 1 else 1
    _max = FINAL_RESTRICTION_RLS_MAX_STAGE_LIST[stage_region_index]
    assert(_min <= target_stage_index <= _max)

    self.logger.info(f"Select Accurate Stage [ {target_stage_index} ], in Range [{_min}, {_max}]")

    _retry_cnt = 12
    target_box = None
    nudge_dir = 1
    # Search and Swipe loop
    for i in range(_retry_cnt):
        boxes = get_stage_index_boxes(self)
        if len(boxes) == 0:
            if compare_image(self, "final_restriction_rls_best-record"):
                self.logger.info("Best Record popup detected while selecting stage, dismissing.")
                to_page_select_accurate_stage(self)
                continue
            self.logger.info("Failed to detect any stage number box")
            self.update_screenshot_array()
            continue
        detected = []
        for box in boxes:
            # Keep a 56px wide crop (safely fits 2- and 3-digit stages 01-124 while avoiding
            # excessive empty right padding that causes single-line CTC repeats/drops), and
            # flatten non-digit background pixels by selection/cleared state before OCR.
            is_selected = box[1] == 1
            is_cleared = box[1] == 2
            number = self.ocr.recognize_int(
                self,
                (box[0], 476, min(1280, box[0] + 56), 504),
                "Final Restriction Rls Stage Index",
                preprocess_img=lambda img, sel=is_selected, clr=is_cleared: _flatten_stage_index_bg(img, sel, clr)
            )
            if _min <= number <= _max:
                detected.append((box, number))

        if len(detected) == 0:
            self.logger.warning("No valid stage indexes detected in current view, nudging strip")
            self.swipe(880, 438, 880 + 60 * nudge_dir, 438, 0.5, 0.3)
            nudge_dir *= -1
            self.update_screenshot_array()
            continue

        self.logger.info("Detected Stage Indexes : ")
        for box, index in detected:
            self.logger.info(f"Index [ {index} ], Type {box[1]}, X = {box[0]}")

        _d_min, _d_max = detected[0][1], detected[0][1]  # detect minimum and maximum
        for box, index in detected:
            if index == target_stage_index:
                self.logger.info(f"Find Target Index [ {index} ]")
                target_box = box
                break
            if index < _d_min:
                _d_min = index
            if index > _d_max:
                _d_max = index

        if target_box is not None:
            break
        self.logger.info("Didn't find target stage index")
        _s_x_st, _s_x_ed = 679, 1080  # swipe x start, x end
        _s_y = 438
        if _d_min > target_stage_index:
            pass
        elif _d_max < target_stage_index:
            _s_x_st, _s_x_ed = _s_x_ed, _s_x_st
        else:
            self.logger.info(
                f"Target Index [{target_stage_index}] should be in [{_d_min}, {_d_max}], "
                "nudging strip to re-read"
            )
            self.swipe(880, _s_y, 880 + 60 * nudge_dir, _s_y, 0.5, 0.3)
            nudge_dir *= -1
            self.update_screenshot_array()
            continue

        self.swipe(_s_x_st, _s_y, _s_x_ed, _s_y, 1.0, 0.5)
        self.update_screenshot_array()

    if target_box is None:
        self.logger.info(f"Failed to find target stage index [{target_stage_index}] after {_retry_cnt} retries, quit")
        return False

    # Click inside the lower-middle of the card and verify selection RGB at two
    # offset points above/right of the click and clear of the stage digits so
    # Android touch-indicator overlays (e.g. Pointer Location) never pollute the check.
    click_x, click_y = target_box[0] + 45, 486
    check_points = [[target_box[0] + 66, 472], [target_box[0] + 78, 472]]
    not_selected_rgb = (
        FINAL_RESTRICTION_RLS_PIXEL_STAGE_CLEARED_NOT_SELECTED
        if target_box[1] == 2
        else FINAL_RESTRICTION_RLS_PIXEL_STAGE_NOT_SELECTED
    )
    self.rgb_feature["final-restriction-rls-target-stage-not-selected"] = [
        check_points,
        [not_selected_rgb, not_selected_rgb]
    ]
    self.rgb_feature["final-restriction-rls-target-stage-selected"] = [
        check_points,
        [FINAL_RESTRICTION_RLS_PIXEL_STAGE_SELECTED, FINAL_RESTRICTION_RLS_PIXEL_STAGE_SELECTED]
    ]

    rgb_possibles = {
        "final-restriction-rls-target-stage-not-selected": (click_x, click_y)
    }
    rgb_end = "final-restriction-rls-target-stage-selected"
    co_detect(self, rgb_end, rgb_possibles, skip_first_screenshot=True)
    return True

def to_page_select_stage(self, click=True):
    img_possibles = {
        "final_restriction_rls_button-return-to-select-stage": (123, 123) if click else (-1, -1),
        "final_restriction_rls_state-open": (981, 578),
        "final_restriction_rls_best-record": (640, 537)
    }

    rgb_end = "final-restriction-rls-select-stage"
    co_detect(self, rgb_end, None, None,img_possibles, skip_first_screenshot=True)

def select_stage(self, index):
    def replace_100(text):
        cleaned = (text or "").replace(" ", "")
        if cleaned == "100" or cleaned.startswith("100-"):
            return "100-"
        return cleaned

    ret = swipe_search_target_str(
        self,
        name="final_restriction_rls_button-select-stage",
        search_area=(0, 493, 1237, 600),
        possible_strs=["01-24", "25-49", "50-74", "75-99", "100-"],
        target_str_index=index,
        swipe_params=(1035, 240, 525, 240, 1.0, 0.5),
        ocr_language="en-us",
        ocr_region_offsets=(-42, -151, 141, 39),
        ocr_candidates="0123456789-",
        ocr_str_replace_func=replace_100,
        max_swipe_times=5
    )
    if not ret:
        self.logger.warning(f"Failed to locate stage region index [{index}]")
        return False
    to_page_select_accurate_stage(self, ret[0] + 24)
    return True

def to_page_select_accurate_stage(self, x=None):
    img_end = "final_restriction_rls_button-enter-stage"
    rgb_possibles = {
        "final-restriction-rls-select-stage": (x, 527) if x is not None else (-1, -1)
    }
    img_possibles = {
        "final_restriction_rls_clear-unit-menu": (1104, 135),
        "normal_task_fail-confirm": (640, 654),
        "final_restriction_rls_fail-confirm": (772, 658),
        "normal_task_fight-confirm": (1168, 659),
        "final_restriction_rls_best-record": (640, 537),
    }
    co_detect(self, None, rgb_possibles, img_end, img_possibles, skip_first_screenshot=True)


def get_next_max_stage_index(integer):
    for i in range(len(FINAL_RESTRICTION_RLS_MAX_STAGE_LIST)):
        if integer < FINAL_RESTRICTION_RLS_MAX_STAGE_LIST[i]:
            return i
    return None

def to_page_select_stage_menu(self):
    bus_position = {
        "CN": (1118, 589),
        "Global": (1010, 589),
        "JP": (1010, 589),
    }
    img_possibles = {
        "main_page_bus": bus_position[self.server],
        "final_restriction_rls_reward-details": (1126, 109)
    }
    if isinstance(getattr(self, "rgb_feature", None), dict):
        self.rgb_feature.setdefault("story_spoiler_warning", STORY_SPOILER_WARNING_FEATURE)
    rgb_possibles = {
        "main_page": MAIN_PAGE_BUS_BUTTON[self.server],
        "story_spoiler_warning": (772, 658),
    }

    img_end = "final_restriction_rls_menu"

    img_possibles.update(GAME_ONE_TIME_POP_UPS[self.server])
    co_detect(self, None, rgb_possibles, img_end, img_possibles, skip_first_screenshot=True)


def get_open_state(self):
    if _has_state_close_asset(self):
        img_ends = [
            "final_restriction_rls_state-open",
            "final_restriction_rls_state-close"
        ]
        ret = co_detect(self, None, None, img_ends, None, skip_first_screenshot=True)
        state = "Open" if ret == img_ends[0] else "Close"
    else:
        try:
            co_detect(
                self,
                None,
                None,
                "final_restriction_rls_state-open",
                None,
                skip_first_screenshot=True,
                time_out=FINAL_RESTRICTION_RLS_OPEN_STATE_FALLBACK_TIMEOUT,
            )
            state = "Open"
        except FunctionCallTimeout:
            self.logger.warning(
                f"Final Restriction Rls state-open not detected within "
                f"{FINAL_RESTRICTION_RLS_OPEN_STATE_FALLBACK_TIMEOUT}s and no state-close template for "
                f"[ {getattr(self, 'identifier', None)} ]; treating as Close."
            )
            state = "Close"
    self.logger.info(f"Final Restriction Rls State [ {state} ]")
    set_final_restriction_rls_config_info(self, "open", state)
    return state

def to_page_reward_details(self):
    img_possibles = {
        "final_restriction_rls_menu": (500, 657)
    }
    img_end = "final_restriction_rls_reward-details"
    co_detect(self, None, None, img_end, img_possibles, skip_first_screenshot=True)

def get_highest_passed_stage(self):
    to_page_reward_details(self)
    region = {
        "CN": (535, 549, 725, 575),
        "Global_en-us": (555, 549, 805, 575),
        "Global_ko-kr": (524, 549, 725, 575),
        "Global_zh-tw": (538, 549, 725, 575),
        "JP": (535, 549, 745, 575),
    }[self.identifier]
    ocr_lang = getattr(self, "ocr_language", None)
    language = (
        ocr_lang
        if ocr_lang and ocr_lang != "None"
        else FINAL_RESTRICTION_RLS_OCR_LANGUAGE_BY_IDENTIFIER.get(self.identifier, "en-us")
    )
    ret = 0
    for attempt in range(3):
        if attempt > 0:
            self.update_screenshot_array()
        text = self.ocr.get_region_res(
            self,
            region,
            language,
            "Final Restriction Rls Highest Passed Stage",
            "",
            filter_score=0.2,
        )
        prefix = _extract_highest_passed_stage_prefix(text)
        ret = _parse_highest_passed_stage(text)
        if ret > 0 or not re.search(r'\d+', prefix):
            break
        self.logger.warning(
            f"Out-of-range Final Restriction Rls highest passed stage OCR [{text}], retrying ({attempt + 1}/3)"
        )
    self.logger.info(f"Passed Highest Stage : [ {ret} ]")
    set_final_restriction_rls_config_info(self, "passed_stage", ret)
    to_page_select_stage_menu(self)
    return ret


def get_clear_unit_state(self):
    """
        Returns:
            4 * 10 array recording the 4 clear formation character available state.
            Element :
                0 : empty
                1 : character unavailable
                2 : character available
    """
    ret = get_empty_position_in_clear_formation(self)
    start_x = 179
    start_y = 212
    dx = 81.5
    dy = 107

    img_resized = resize_ss_image(self, (0, 0, 1280, 720))

    # front
    for i in range(4):
        curr_y = start_y + i * dy
        for j in range(FINAL_RESTRICTION_RLS_FRONT_STUDENT_CNT):
            if ret[i][j] == 0: # empty
                continue
            curr_x = int(start_x + j * dx)
            ret[i][j] = region_student_is_available(img_resized, curr_x, curr_y)
    # back
    start_x = 673
    for i in range(4):
        curr_y = start_y + i * dy
        for j in range(FINAL_RESTRICTION_RLS_BACK_STUDENT_CNT):
            if ret[i][j+6] == 0: # empty
                continue
            curr_x = int(start_x + j * dx)
            ret[i][j+6] = region_student_is_available(img_resized, curr_x, curr_y)

    return ret

def get_empty_position_in_clear_formation(self):
    """
        Returns:
            4 * 10 array recording if the position in clear formation is empty.
            Element :
                0 : empty
                1 : not empty
    """
    ret = np.ones((4, 10), dtype=int)
    start_x = 179
    start_y = 212

    dx = 81.5
    dy = 107

    window_dx_1 = -5
    window_dy_1 = -5
    window_dx_2 = 70
    window_dy_2 = 40

    # front
    for i in range(FINAL_RESTRICTION_RLS_CLEAR_UNIT_ROW_COUNT):
        curr_y = start_y + i * dy
        for j in range(FINAL_RESTRICTION_RLS_FRONT_STUDENT_CNT):
            curr_x = int(start_x + j * dx)
            region = (
                curr_x + window_dx_1,
                curr_y + window_dy_1,
                curr_x + window_dx_2,
                curr_y + window_dy_2
            )
            if search_in_area(
                self,
                "final_restriction_rls_clear-unit-empty-student",
                region
            ):
                ret[i][j] = 0
    # back
    start_x = 673
    for i in range(FINAL_RESTRICTION_RLS_CLEAR_UNIT_ROW_COUNT):
        curr_y = start_y + i * dy
        for j in range(FINAL_RESTRICTION_RLS_BACK_STUDENT_CNT):
            curr_x = int(start_x + j * dx)
            region = (
                curr_x + window_dx_1,
                curr_y + window_dy_1,
                curr_x + window_dx_2,
                curr_y + window_dy_2
            )
            if search_in_area(
                self,
                "final_restriction_rls_clear-unit-empty-student",
                region
            ):
                ret[i][j + 6] = 0
    return ret


def region_student_is_available(img, x, y):
    # Inset all four sides inside the portrait interior to avoid outer glowing
    # borders, starter-skill number badges, level text, and bottom corner icons.
    # Docs: https://baas.wiki/docs/zh/reference/recognition-methods/#斜切几何区域像素颜色检测
    start_dx = 5
    start_dy = 41

    k1 = 0
    dx1 = 48
    k2 = -5.3
    dx2 = 8
    pixel_threshold = 140
    para = Parallelogram(x+start_dx, y+start_dy, k1, dx1, k2, dx2)
    if check_geometry_pixels(img, para, (0, pixel_threshold, 0, pixel_threshold, 0, pixel_threshold), 50):
        return 1 # unavailable
    return 2 # available
