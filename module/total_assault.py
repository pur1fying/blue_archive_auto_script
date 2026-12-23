"""Total Assault automation using BAAS native co_detect, templates, rgb_feature, and OCR.

Set BAAS_TA_PRACTICE_ONLY=1 to run battles in practice mode (zero tickets spent, no climbing/sweeping).
"""
from collections import Counter
from datetime import timedelta
import json
import os
import re

from core import color, image, picture, position
from core.season_schedule import (
    ensure_aware_now,
    is_last_season_day,
    log_kv,
    log_section,
    parse_mdhm,
    parse_season_period,
    resolve_next_season_open_dt,
    retry_ocr_parse,
    retry_samples,
    safe_dt,
    schedule_next_wakeup,
    server_tz,
    update_config_state,
)
from module.main_story import set_acc_and_auto

PRACTICE_ONLY = os.environ.get("BAAS_TA_PRACTICE_ONLY") == "1"

# Bright yellow active button and dark-olive locked-card enter button RGB bounds (1280x720 lossless).
_YELLOW_BTN_RGB = (235, 255, 215, 255, 40, 115)
_LOCKED_BTN_RGB = (75, 130, 75, 130, 40, 95)

_NEXT_SEASON_OPEN_HOUR = 15
_RANK_REWARD_SETTLE_BUFFER = timedelta(minutes=5)
_LAST_DAY_FALLBACK_OFFSET = timedelta(hours=20, minutes=5)
_DEFAULT_TA_STATE = {
    "open": "",
    "start_time": -1,
    "end_time": -1,
    "rank_reward_claim_time": -1,
    "next_open_time": -1,
}
_ASCII_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_WIN_ENDS = ("total_assault_battle-win-confirm", "normal_task_fight-confirm")
_LOSE_ENDS = ("total_assault_battle-lost-confirm", "normal_task_fail-confirm")
_BATTLE_END_IMGS = list(_WIN_ENDS + _LOSE_ENDS)

# Base 1280x720 UI coordinates with per-server overrides.
_BASE_UI = {
    "ticket_region": (938, 108, 1010, 138),
    "search_area": (1000, 120, 1215, 600),
    "row_pitch": 134,
    "ongoing_btn": (1157, 219),
    "enter_room": (1013, 523),
    "practice_room": (808, 524),
    "give_up_btn": (821, 522),
    "tab_x": 75,
    "tab_y": (188, 267, 346, 425),
    "sortie_pos": (1180, 658),
    "battle_lost_confirm": (640, 658),
}
_SERVER_UI = {
    "CN": {
        **_BASE_UI,
        "enter_offset": (31, 16),
        "ocr_offset": (-454, -38, 115, 27),
        "ta_card": (893, 415),
        "room_close": (1123, 168),
        "tab_x": 82,
        "tab_y": (185, 265, 357, 442),
        "sortie_pos": (1159, 654),
        "sweep_plus": (1069, 297),
        "sweep_start": (941, 411),
        "unusable_ocr": ("zh-cn", "无法作战", set("无法作战"), 2),
    },
    "JP": {
        **_BASE_UI,
        "enter_offset": (30, 16),
        "ocr_offset": (-456, -41, 130, 29),
        "ta_card": (879, 441),
        "room_close": (1151, 137),
        # (1075, 544) hits both new-room Enter and JP's 3-button ongoing-room Re-enter; (778, 544) hits Give Up.
        "enter_room": (1075, 544),
        "practice_room": (790, 544),
        "give_up_btn": (778, 544),
        "sweep_plus": (1042, 281),
        "sweep_start": (940, 376),
        "unusable_ocr": ("ja-jp", "参加不可", set("参加不可"), 2),
    },
    "Global": {
        **_BASE_UI,
        "enter_offset": (32, 16),
        "ocr_offset": (-458, -38, 118, 30),
        "ta_card": (910, 405),
        "room_close": (1151, 136),
        # (1075, 545) hits both 2-button Enter and 3-button ongoing Re-Enter; (778, 544) hits Forfeit.
        "enter_room": (1075, 545),
        "practice_room": (790, 544),
        "give_up_btn": (778, 544),
        "sweep_plus": (1043, 289),
        "sweep_start": (938, 384),
        # 2-button wipe defeat screen matches left blue Restart and clicks right yellow Confirm.
        "battle_lost_confirm": (772, 659),
        "unusable_ocr": None,
    },
}
# Per-locale offsets from each tight live enter-button crop (row 1: EN 1118,208; TW 1126,204; KO 1131,207)
# to the yellow button center and the shared difficulty OCR box x=668..786, y=166..196 (stops before boss art edge ~790).
_LOCALE_UI = {
    "Global_en-us": {"enter_offset": (41, 13), "ocr_offset": (-450, -42, 118, 30)},
    "Global_zh-tw": {"enter_offset": (32, 16), "ocr_offset": (-458, -38, 118, 30)},
    "Global_ko-kr": {"enter_offset": (28, 16), "ocr_offset": (-463, -41, 118, 30)},
}


# --- Core & read-only helpers ---

def _get_server(self) -> str:
    for val in (getattr(self, "server", None), getattr(getattr(self, "config_set", None), "server_mode", None)):
        if val in _SERVER_UI:
            return val
    return "CN"


def _get_ui(self) -> dict:
    base = _SERVER_UI[_get_server(self)]
    override = _LOCALE_UI.get(getattr(self, "identifier", None))
    return {**base, **override} if override else base


def _has_template(self, name: str) -> bool:
    return position.has_template(getattr(self, "identifier", None), name)


def _fmt_mdhm(dt) -> str:
    return dt.strftime("%m/%d %H:%M")


def _get_difficulties(self) -> list:
    """Return the uppercase difficulty list for the current server from static_config."""
    static_cfg = getattr(self, "static_config", None) or getattr(getattr(self, "config_set", None), "static_config", None)
    if static_cfg is None:
        try:
            from core.config.config_set import ConfigSet
            static_cfg = ConfigSet.static_config
        except Exception:
            static_cfg = None
    table = getattr(static_cfg, "total_assault_difficulties", None)
    if not isinstance(table, dict):
        from core.config.default_config import STATIC_DEFAULT_CONFIG
        table = json.loads(STATIC_DEFAULT_CONFIG)["total_assault_difficulties"]
    return [str(d).upper() for d in (table.get(_get_server(self)) or next(iter(table.values()), []))]


def _normalize_difficulty(text: str) -> str:
    return re.sub(r"[^A-Z]", "", (text or "").upper())


def _is_yellow_button(self, x: int, y: int) -> bool:
    r0, r1, g0, g1, b0, b1 = _YELLOW_BTN_RGB
    return any(
        color.rgb_in_range(self, int(px), int(py), r0, r1, g0, g1, b0, b1)
        for px, py in ((x, y - 20), (x, y + 20), (x - 35, y), (x + 35, y))
    )


def get_season_state(self) -> str:
    return "off_season" if image.compare_image(self, "total_assault_off-season") else "open"


def get_tickets(self, abort_hint: bool = False) -> tuple:
    """Read (current, max) tickets via up to 3-sample OCR mode (stops early once 2 samples agree)."""
    if getattr(self, "ocr", None) is None:
        return (-1, -1)
    region = _SERVER_UI[_get_server(self)]["ticket_region"]
    counts, last_text = Counter(), ""
    for _ in retry_samples(self):
        last_text = self.ocr.get_region_res(self, region, "en-us", "Total Assault Tickets", "0123456789/", filter_score=0.2)
        m = re.search(r"([0-9]{1,2})\s*/\s*([0-9]{1,2})", last_text or "")
        if m:
            cur, total = int(m.group(1)), int(m.group(2))
            if 0 <= cur <= 30 and 1 <= total <= 10:
                val = (cur, total)
                counts[val] += 1
                if counts[val] >= 2:
                    return val
    if counts:
        return counts.most_common(1)[0][0]
    suffix = " -> abort safely" if abort_hint else ""
    log_kv(self, "Tickets", f"OCR failed (raw={last_text!r}){suffix}", level="warning")
    return (-1, -1)


# --- Time parsing & cross-season scheduling ---

def _parse_rank_reward_window(text: str, server: str, now=None):
    """Parse rank-reward window text into (claim_start_dt, (next_month, next_day) | None).

    Strict 2-digit matching after the separator prevents trailing CJK glyphs misread as digits.
    """
    raw = text or ""
    hit = parse_mdhm(raw)
    if not hit:
        return (None, None)
    now_aware = ensure_aware_now(now)
    local_tz = now_aware.tzinfo
    srv_tz = server_tz(server, local_tz)
    now_srv = now_aware.astimezone(srv_tz)

    cands = [dt for y in (now_srv.year - 1, now_srv.year, now_srv.year + 1) for dt in (safe_dt(y, *hit[0], tz=srv_tz),) if dt]
    if not cands:
        return (None, None)
    claim_start_dt = min(cands, key=lambda dt: abs((dt - now_srv).total_seconds())).astimezone(local_tz)

    next_md = None
    m_next = re.search(r"[~–—-]\s*(\d{2})\s*[/-]\s*(\d{2})", raw[hit[1]:])
    if m_next:
        nm, nd = int(m_next.group(1)), int(m_next.group(2))
        if safe_dt(2024, nm, nd):
            next_md = (nm, nd)
    return (claim_start_dt, next_md)


def detect_season_period(self):
    """OCR season start/end timestamps from total_assault_menu (up to 3 attempts)."""
    if getattr(self, "ocr", None) is None:
        return None
    server = _get_server(self)

    def _read():
        s = self.ocr.get_region_res(self, (1120, 82, 1265, 114), "en-us", "Total Assault Season Start", "0123456789/:~- ", filter_score=0.2)
        e = self.ocr.get_region_res(self, (1110, 110, 1265, 142), "en-us", "Total Assault Season End", "0123456789/:~- ", filter_score=0.2)
        return (s, e)

    period, last_raw = retry_ocr_parse(self, _read, lambda raw: parse_season_period(raw[0], raw[1], server))
    if period is None and last_raw is not None:
        log_kv(self, "Season", f"OPEN (period OCR failed: raw={last_raw[0]!r} / {last_raw[1]!r})", level="warning")
    return period


def detect_rank_reward_window(self):
    """OCR the Rank Reward claim window (up to 3 attempts)."""
    if getattr(self, "ocr", None) is None:
        return (None, None)
    server = _get_server(self)

    def _read():
        return self.ocr.get_region_res(
            self, (405, 578, 860, 616), "en-us", "Total Assault Rank Reward Window", "0123456789/:~–- ", filter_score=0.2
        )

    def _parse(raw):
        claim_start_dt, next_md = _parse_rank_reward_window(raw, server)
        return (claim_start_dt, next_md) if claim_start_dt is not None else None

    parsed, last_text = retry_ocr_parse(self, _read, _parse)
    if parsed is not None:
        claim_start_dt, next_md = parsed
        next_label = f"{next_md[0]:02d}/{next_md[1]:02d}" if next_md else "unannounced"
        log_kv(self, "Rank Reward Window", f"claim >= {_fmt_mdhm(claim_start_dt)} | next season {next_label}")
        return (claim_start_dt, next_md)
    log_kv(self, "Rank Reward Window", f"OCR failed (raw={last_text!r})", level="warning")
    return (None, None)


def _update_total_assault_state(self, **updates):
    return update_config_state(self, "total_assault", _DEFAULT_TA_STATE, **updates)


def _schedule_next_season(self, next_md, state_updates: dict, now_aware):
    next_open_dt = resolve_next_season_open_dt(next_md, _get_server(self), _NEXT_SEASON_OPEN_HOUR, now=now_aware)
    state_updates["next_open_time"] = int(next_open_dt.timestamp()) if next_open_dt is not None else -1
    _update_total_assault_state(self, **state_updates)
    label = "next_season" if next_open_dt is not None else "next_unknown"
    schedule_next_wakeup(self, next_open_dt, label, now=now_aware)


# --- Screen inspection (read-only) ---

def has_unfinished_fight(self) -> bool:
    """Detect the blue Re-enter button on the top menu row."""
    return (
        color.rgb_in_range(self, 1105, 206, 131, 151, 218, 238, 245, 255) and
        color.rgb_in_range(self, 1109, 252, 131, 151, 218, 238, 245, 255)
    )


def _find_enter_buttons(self, search_area) -> list:
    positions = image.get_image_all_appear_position(
        self, "total_assault_enter-button", search_area=search_area, threshold=0.8, rgb_diff=20
    )
    return sorted(positions, key=lambda p: p[1])


def _scan_unlocked_on_screen(self) -> list:
    """Scan all visible unlocked yellow difficulty rows, returning [(diff_idx, (btn_cx, btn_cy)), ...]."""
    difficulties = _get_difficulties(self)
    ui = _get_ui(self)
    cx_off, cy_off = ui["enter_offset"]
    dx, dy, w, h = ui["ocr_offset"]
    rows, seen = [], set()
    for px, py in _find_enter_buttons(self, ui["search_area"]):
        x0, y0 = max(0, px + dx), max(0, py + dy)
        region = (x0, y0, min(1280, x0 + w), min(720, y0 + h))
        if region[2] <= region[0] or region[3] <= region[1]:
            continue
        raw = self.ocr.get_region_res(self, region, "en-us", "Total Assault Difficulty", _ASCII_LETTERS, filter_score=0.2)
        norm = _normalize_difficulty(raw)
        if norm in difficulties:
            idx = difficulties.index(norm)
            if idx not in seen:
                seen.add(idx)
                rows.append((idx, (px + cx_off, py + cy_off)))
    return rows


def _is_next_row_locked_on_screen(self, rows: list, best_idx: int, best_pos) -> bool:
    """Return True if the row directly below best_pos is fully inside the list viewport and lock-shaded."""
    if best_pos is None or best_idx < 0 or not rows or getattr(self, "latest_img_array", None) is None:
        return False
    if best_idx >= len(_get_difficulties(self)) - 1 or best_idx != max(idx for idx, _ in rows):
        return False

    ui = _SERVER_UI[_get_server(self)]
    row_pitch = ui["row_pitch"]
    if len(rows) >= 2 and (rows[-1][0] - rows[-2][0] == 1):
        dy = int(rows[-1][1][1] - rows[-2][1][1])
        if 95 <= dy <= 150:
            row_pitch = dy

    cx, next_cy = int(best_pos[0]), int(best_pos[1]) + row_pitch
    sa = ui["search_area"]
    # Require all 4 margin probes to remain strictly inside the list viewport above the reward bar.
    if next_cy - 22 < sa[1] + 5 or next_cy + 22 > sa[3] - 12 or cx - 42 < sa[0] or cx + 42 > min(1275, sa[2] + 35):
        return False

    r0, r1, g0, g1, b0, b1 = _LOCKED_BTN_RGB
    probes = ((cx, next_cy - 22), (cx, next_cy + 22), (cx - 42, next_cy), (cx + 42, next_cy))
    return sum(color.rgb_in_range(self, px, py, r0, r1, g0, g1, b0, b1) for px, py in probes) >= 3


def _has_unusable_banner(self) -> bool:
    """Detect the red unusable-student ribbon on any striker slot or solid bottom bar on either special slot."""
    for cx in (305, 528, 752, 976):
        # Striker overlay is a sharp 29px translucent red band at y=437..465; comparing against strips above
        # and below avoids false positives from red student outfits crossing those edges.
        patch = image.resize_ss_image(self, (cx - 72, 428, cx + 72, 474)).astype("int16")
        if patch.shape[0] < 44 or patch.shape[1] == 0:
            continue
        above, band, below = patch[0:7], patch[9:37], patch[39:46]
        a_rb = (above[:, :, 2] - above[:, :, 0]).mean(axis=0)
        b_rb = (band[:, :, 2] - band[:, :, 0]).mean(axis=0)
        l_rb = (below[:, :, 2] - below[:, :, 0]).mean(axis=0)
        a_rg = (above[:, :, 2] - above[:, :, 1]).mean(axis=0)
        b_rg = (band[:, :, 2] - band[:, :, 1]).mean(axis=0)
        l_rg = (below[:, :, 2] - below[:, :, 1]).mean(axis=0)
        jump = (b_rb > 15) & ((b_rb - a_rb) > 20) & ((b_rb - l_rb) > 20) & ((b_rg - a_rg) > 12) & ((b_rg - l_rg) > 12)
        if float(jump.mean()) >= 0.30:
            return True
    for x0, x1 in ((280, 385), (630, 735)):
        sub = image.resize_ss_image(self, (x0, 672, x1, 708))
        mask = (sub[:, :, 2] > 180) & (sub[:, :, 1] < 110) & (sub[:, :, 0] < 90)
        if mask.shape[1] > 0 and int(mask.sum()) >= 400 and float(mask.any(axis=0).mean()) >= 0.60:
            return True
    return False


def is_formation_usable(self) -> bool:
    """Return True when the current squad is non-empty and contains no already-used (unusable) students."""
    ui = _SERVER_UI[_get_server(self)]
    if not _is_yellow_button(self, *ui["sortie_pos"]):
        return False
    # Deployed strikers render opaque type badges along y=495..505; empty squads show pale background.
    if int((image.resize_ss_image(self, (160, 495, 1050, 505)).min(axis=2) < 120).sum()) < 200:
        return False
    unusable_ocr = ui["unusable_ocr"]
    if unusable_ocr is None:
        return not _has_unusable_banner(self)
    if getattr(self, "ocr", None) is not None:
        lang, candidates, target_chars, min_hits = unusable_ocr
        for region in ((200, 425, 1087, 472), (265, 675, 385, 708), (620, 675, 740, 708)):
            txt = self.ocr.get_region_res(self, region, lang, "Formation Usable", candidates, filter_score=0.2)
            if sum(1 for ch in (txt or "").lower() if ch in target_chars) >= min_hits:
                return False
    return True


def is_sweep_available(self) -> bool:
    """Return True when the room sweep panel is unshaded and its start button is active."""
    if not (color.rgb_in_range(self, 770, 420, 175, 255, 175, 255, 175, 255) and
            color.rgb_in_range(self, 1090, 420, 175, 255, 175, 255, 175, 255)):
        return False
    return not color.rgb_in_range(self, 860, _SERVER_UI[_get_server(self)]["sweep_start"][1], 180, 235, 180, 235, 180, 235)


def is_reward_claimable(self) -> bool:
    if _has_template(self, "total_assault_receive-reward-grey") and image.compare_image(self, "total_assault_receive-reward-grey"):
        return False
    return _is_yellow_button(self, 1056, 577)


# --- Navigation (picture.co_detect) ---

def to_total_assault_menu(self, skip_first_screenshot=False):
    server = _get_server(self)
    ui = _SERVER_UI[server]
    rgb_reactions = {
        "main_page": picture.MAIN_PAGE_BUS_BUTTON[server],
        "reward_acquired": (640, 100),
        **{f"formation_edit{i}": (62, 38) for i in (1, 2, 3, 4)},
    }
    # Order post-battle overlays before battle-win-confirm / fight-confirm so underlying headers never steal clicks.
    img_reactions = {
        "main_page_bus": ui["ta_card"],
        "total_assault_inadequate-ticket": (886, 162),
        "total_assault_room-info": ui["room_close"],
        "total_assault_edit-force": (62, 38),
        "total_assault_total-assault-info": (1165, 107),
        "total_assault_reach-season-highest-record": (640, 518),
        "total_assault_total-assault-result": (640, 565),
        "total_assault_win-reward-confirm": (765, 659),
        "normal_task_prize-confirm": (765, 659),
        "normal_task_sweep-complete": (643, 585),
        "normal_task_skip-sweep-complete": (643, 506),
        "total_assault_battle-win-confirm": (1168, 659),
        "normal_task_fight-confirm": (1168, 659),
        "total_assault_battle-lost-confirm": ui["battle_lost_confirm"],
        "normal_task_fail-confirm": (640, 658),
        **picture.GAME_ONE_TIME_POP_UPS[server],
    }
    picture.co_detect(self, None, rgb_reactions, "total_assault_menu", img_reactions, skip_first_screenshot)


def to_room_info(self, enter_pos, skip_first_screenshot=False):
    picture.co_detect(
        self, None, None, "total_assault_room-info",
        {"total_assault_menu": enter_pos},
        skip_first_screenshot,
    )


def to_formation_edit(self, formation: int, practice=False, skip_first_screenshot=False) -> str:
    ui = _SERVER_UI[_get_server(self)]
    formation = formation if formation in (1, 2, 3, 4) else 1
    tab_pos = (ui["tab_x"], ui["tab_y"][formation - 1])
    res = picture.co_detect(
        self,
        rgb_ends=f"formation_edit{formation}",
        rgb_reactions={f"formation_edit{i}": tab_pos for i in (1, 2, 3, 4) if i != formation},
        img_ends="total_assault_inadequate-ticket",
        img_reactions={"total_assault_room-info": ui["practice_room"] if practice else ui["enter_room"]},
        skip_first_screenshot=skip_first_screenshot,
    )
    return "no_ticket" if res == "total_assault_inadequate-ticket" else "ok"


def to_total_assault_info(self, skip_first_screenshot=False):
    rgb_end = None if _has_template(self, "total_assault_total-assault-info") else "total_assault_rank_info"
    picture.co_detect(
        self, rgb_ends=rgb_end, img_ends="total_assault_total-assault-info",
        img_reactions={"total_assault_menu": (1189, 657)}, skip_first_screenshot=skip_first_screenshot,
    )


def to_reward_tab(self, reward_kind: str, skip_first_screenshot=False):
    if reward_kind == "accumulated_point":
        tpl_end, rgb_end, tab_pos = "total_assault_accumulated-point-reward-chosen", "total_assault_accumulated_point_reward", (239, 306)
        other_tpls, other_rgb = ("total_assault_accumulated-point-reward-not-chosen", "total_assault_rank-reward-chosen"), "total_assault_rank_reward"
    else:
        tpl_end, rgb_end, tab_pos = "total_assault_rank-reward-chosen", "total_assault_rank_reward", (239, 238)
        other_tpls, other_rgb = ("total_assault_rank-reward-not-chosen", "total_assault_accumulated-point-reward-chosen"), "total_assault_accumulated_point_reward"

    if _has_template(self, tpl_end):
        img_reactions = {
            "total_assault_rank-info-chosen": (922, 170),
            "total_assault_reward-info-not-chosen": (922, 170),
            other_tpls[0]: tab_pos,
            other_tpls[1]: tab_pos,
            "normal_task_prize-confirm": (765, 659),
        }
        picture.co_detect(self, None, {"reward_acquired": (640, 100)}, tpl_end, img_reactions, skip_first_screenshot)
    else:
        rgb_reactions = {"total_assault_rank_info": (922, 170), other_rgb: tab_pos, "reward_acquired": (640, 100)}
        picture.co_detect(self, rgb_end, rgb_reactions, None, {"normal_task_prize-confirm": (765, 659)}, skip_first_screenshot)


# --- Atomic actions ---

def _dismiss_menu_popups(self) -> bool:
    """Dismiss delayed post-battle overlays that can appear shortly after returning to menu."""
    if getattr(self, "latest_img_array", None) is None:
        return False
    if any(
        image.compare_image(self, n)
        for n in ("total_assault_reach-season-highest-record", "total_assault_total-assault-result")
    ):
        to_total_assault_menu(self, skip_first_screenshot=True)
        return True
    return False


def _swipe_list(self, fy: int, ty: int, duration: float = 0.8) -> bool:
    """Swipe the difficulty list vertically; returns False when the list hits its scroll boundary."""
    if getattr(self, "latest_img_array", None) is None:
        self.swipe(950, fy, 950, ty, duration=duration, post_sleep_time=0.8)
        self.update_screenshot_array()
        return True
    return image.swipe_and_check_changed(
        self, 950, fy, 950, ty, area=(650, 130, 1220, 595), duration=duration, post_sleep_time=0.8
    )


def find_difficulty(self, difficulty_key: str, max_swipe=6):
    """Locate an unlocked difficulty enter-button center (bx, by) via swipe_search_target_str, or None."""
    difficulties = _get_difficulties(self)
    key = _normalize_difficulty(str(difficulty_key))
    if key not in difficulties:
        log_kv(self, "Difficulty", f"Unknown difficulty [{key}]", level="warning")
        return None
    ui = _get_ui(self)
    search_area, (cx_off, cy_off) = ui["search_area"], ui["enter_offset"]

    # Unlocked rows sit at the top; dismiss delayed post-battle popups or recover upward when none are visible.
    for _ in range(3):
        if not getattr(self, "flag_run", True):
            return None
        if _find_enter_buttons(self, search_area):
            break
        if _dismiss_menu_popups(self):
            continue
        if not _swipe_list(self, 260, 560, duration=0.6):
            break

    pos = image.swipe_search_target_str(
        self=self,
        name="total_assault_enter-button",
        search_area=search_area,
        threshold=0.8,
        possible_strs=difficulties,
        target_str_index=difficulties.index(key),
        swipe_params=(950, 520, 950, 320, 0.8, 0.8),
        ocr_language="en-us",
        ocr_region_offsets=ui["ocr_offset"],
        ocr_str_replace_func=_normalize_difficulty,
        max_swipe_times=max_swipe,
        ocr_candidates=_ASCII_LETTERS,
        ocr_filter_score=0.2,
        first_retry_dir=1,
        rgb_diff=20,
    )
    return (pos[0] + cx_off, pos[1] + cy_off) if pos else None


def detect_highest_unlocked_difficulty(self, maxx_idx: int):
    """Probe the highest unlocked tier <= maxx_idx, returning (best_idx, button_center_or_None)."""
    difficulties = _get_difficulties(self)
    best_idx, best_pos, stop_reason = -1, None, "list end"

    def _probe_screen():
        nonlocal best_idx, best_pos, stop_reason
        rows, progressed = _scan_unlocked_on_screen(self), False
        for idx, center in rows:
            if idx == maxx_idx:
                best_idx, best_pos, stop_reason = idx, center, "probe cap"
                return rows, True, True
            if idx < maxx_idx:
                if idx > best_idx:
                    best_idx, best_pos, progressed = idx, center, True
                elif idx == best_idx:
                    # Refresh best_pos whenever best_idx remains visible after scrolling.
                    best_pos = center
        if best_idx >= 0 and _is_next_row_locked_on_screen(self, rows, best_idx, best_pos):
            stop_reason = f"{difficulties[best_idx + 1]} locked"
            return rows, True, progressed
        return rows, False, progressed

    def _done():
        if best_idx < 0:
            log_kv(self, "Unlocked", "None found", level="warning")
        else:
            log_kv(self, "Unlocked", f"{difficulties[best_idx]} ({stop_reason})")
        return best_idx, best_pos

    rows, done, _ = _probe_screen()
    if done:
        return _done()

    if not rows and _dismiss_menu_popups(self):
        rows, done, _ = _probe_screen()
        if done:
            return _done()

    # Recover upward (up to 5 swipes to cover LUNATIC -> NORMAL) when below maxx_idx or in all-locked rows.
    if (not rows) or (min(r[0] for r in rows) > maxx_idx):
        for _ in range(5):
            if not getattr(self, "flag_run", True):
                return _done()
            if not _swipe_list(self, 320, 520):
                break
            rows, done, _ = _probe_screen()
            if done:
                return _done()
            if rows and min(r[0] for r in rows) <= maxx_idx:
                break

    # Probe downward (up to 5 swipes to reach LUNATIC) until maxx_idx, locked next row, boundary, or no progress.
    for _ in range(5):
        if best_idx >= maxx_idx or not getattr(self, "flag_run", True):
            break
        prev_best = best_idx
        if not _swipe_list(self, 520, 320):
            break
        rows, done, progressed = _probe_screen()
        if done:
            return _done()
        if not progressed and best_idx == prev_best:
            if not any(idx == best_idx for idx, _ in rows):
                best_pos = None
            break

    return _done()


def _run_single_battle(self) -> str:
    """Sortie from formation edit, enable 3x speed + AUTO, and wait for 'win' or 'lose'."""
    sortie_pos = _SERVER_UI[_get_server(self)]["sortie_pos"]
    entered = picture.co_detect(
        self,
        rgb_ends="fighting_feature",
        rgb_reactions={f"formation_edit{i}": sortie_pos for i in (1, 2, 3, 4)},
        img_ends=_BATTLE_END_IMGS,
        img_reactions={
            "total_assault_use-ticket-notice-insurance": (767, 498),
            "total_assault_use-ticket-notice": (767, 498),
            "total_assault_enter-fight-without-further-editing-notice": (767, 498),
            "main_page_skip-notice": (769, 503),
            "plot_skip-plot-notice": (770, 519),
            "plot_skip-plot-button": (1208, 116),
            "plot_menu": (1202, 37),
            "total_assault_edit-force": sortie_pos,
        },
        skip_first_screenshot=True,
        tentative_click=True,
        tentative_x=640,
        tentative_y=360,
        max_fail_cnt=5,
    )
    if entered in _WIN_ENDS:
        return "win"
    if entered in _LOSE_ENDS:
        return "lose"

    if entered == "fighting_feature":
        # set_acc_and_auto rejects pure-white battle-intro flashes and catches early end screens.
        early = set_acc_and_auto(self, img_ends=_BATTLE_END_IMGS)
        if early in _WIN_ENDS:
            return "win"
        if early in _LOSE_ENDS:
            return "lose"

    res = picture.co_detect(
        self,
        rgb_reactions={"fighting_feature": (-1, -1)},
        img_ends=_BATTLE_END_IMGS,
        img_reactions={"main_page_skip-notice": (769, 503)},
        skip_first_screenshot=True,
        tentative_click=True,
        tentative_x=640,
        tentative_y=360,
        max_fail_cnt=5,
    )
    return "win" if res in _WIN_ENDS else "lose"


def give_up_current_fight(self, log: bool = True):
    """Forfeit the active unfinished fight on the top row and return to total_assault_menu."""
    if log:
        log_kv(self, "Ongoing Fight", "Forfeiting current attempt")
    ui = _SERVER_UI[_get_server(self)]
    to_room_info(self, ui["ongoing_btn"], skip_first_screenshot=True)
    picture.co_detect(
        self, None, None, "total_assault_menu",
        {
            "total_assault_give-up-notice": (766, 501),
            "total_assault_give-up-practice-notice": (766, 501),
            "total_assault_room-info": ui["give_up_btn"],
        },
        skip_first_screenshot=True,
    )


def fight_difficulty(self, level_idx: int, enter_pos=None, practice=False, ticket_label: str = None) -> str:
    """Challenge level_idx with up to 4 squads in relay; returns win/lose/no_ticket/unusable/not_found."""
    difficulties = _get_difficulties(self)
    if not (0 <= level_idx < len(difficulties)):
        return "not_found"
    diff_name = difficulties[level_idx]
    key = f"[Battle] {diff_name}"

    ongoing_btn = _SERVER_UI[_get_server(self)]["ongoing_btn"]
    attempted = False
    in_formation = False
    for step, team_id in enumerate((1, 2, 3, 4)):
        if not getattr(self, "flag_run", True):
            break
        if not in_formation:
            if attempted:
                btn_pos = ongoing_btn
            else:
                btn_pos = enter_pos if (step == 0 and enter_pos is not None) else find_difficulty(self, diff_name)
                if btn_pos is None:
                    log_kv(self, key, "Not unlocked or not found", level="warning")
                    return "not_found"
            to_room_info(self, btn_pos, skip_first_screenshot=(step == 0 and enter_pos is not None))

        # First practice attempt clicks Practice; subsequent relay attempts re-enter via the right-hand button.
        # When already on formation_edit (after skipping an unusable squad), switch squad tabs in-place.
        if to_formation_edit(self, team_id, practice=(practice and not attempted), skip_first_screenshot=True) == "no_ticket":
            log_kv(self, key, "Inadequate ticket", level="warning")
            to_total_assault_menu(self, skip_first_screenshot=True)
            return "no_ticket"

        if not is_formation_usable(self):
            log_kv(self, key, f"Squad {team_id} -> SKIP (unusable)")
            in_formation = True
            continue

        in_formation = False
        extra = f" (tickets {ticket_label})" if (not attempted and ticket_label) else ""
        p_tag = " [PRACTICE]" if practice else ""
        log_kv(self, key, f"Squad {team_id} enter{extra}{p_tag}")
        attempted = True
        result = _run_single_battle(self)
        to_total_assault_menu(self, skip_first_screenshot=True)
        if result == "win":
            log_kv(self, key, f"Squad {team_id} -> WIN")
            return "win"
        log_kv(self, key, f"Squad {team_id} -> FAIL")

    if in_formation:
        to_total_assault_menu(self, skip_first_screenshot=True)
    if attempted:
        return "lose"
    log_kv(self, key, "No usable squad (1..4 skipped)", level="warning")
    return "unusable"


def sweep_difficulty(self, level_idx: int, tickets: int, log_ok: bool = True) -> str:
    """Sweep a cleared difficulty for the requested ticket count; returns ok/unavailable/no_ticket/not_found."""
    if int(tickets) <= 0:
        return "ok"
    difficulties = _get_difficulties(self)
    if not (0 <= level_idx < len(difficulties)):
        return "not_found"
    diff_name = difficulties[level_idx]
    key = f"[Sweep]  {diff_name}"

    btn_pos = find_difficulty(self, diff_name)
    if btn_pos is None:
        return "not_found"
    to_room_info(self, btn_pos, skip_first_screenshot=False)

    if not is_sweep_available(self):
        log_kv(self, key, "Unavailable", level="warning")
        to_total_assault_menu(self, skip_first_screenshot=True)
        return "unavailable"

    ui = _SERVER_UI[_get_server(self)]
    clicks = min(max(0, int(tickets) - 1), 29)
    if clicks > 0:
        self.click(*ui["sweep_plus"], count=clicks, duration=0.2, wait_over=True)

    res = picture.co_detect(
        self,
        img_ends=["total_assault_inadequate-ticket", "normal_task_start-sweep-notice"],
        img_reactions={"total_assault_room-info": ui["sweep_start"]},
        skip_first_screenshot=True,
    )
    if res == "total_assault_inadequate-ticket":
        log_kv(self, key, "Inadequate ticket", level="warning")
        to_total_assault_menu(self, skip_first_screenshot=True)
        return "no_ticket"

    picture.co_detect(
        self,
        img_ends=["normal_task_sweep-complete", "normal_task_skip-sweep-complete"],
        img_reactions={"normal_task_start-sweep-notice": (765, 501)},
        skip_first_screenshot=True,
    )
    to_total_assault_menu(self, skip_first_screenshot=True)
    if log_ok:
        log_kv(self, key, f"x{tickets} -> OK")
    return "ok"


def _claim_current_reward_tab(self, reward_kind: str, key_label: str) -> bool:
    if not is_reward_claimable(self):
        log_kv(self, key_label, "Not claimable, skip")
        return False
    self.click(1056, 577, duration=0.8, wait_over=True)
    if _has_template(self, "total_assault_receive-reward-grey"):
        picture.co_detect(
            self, rgb_reactions={"reward_acquired": (640, 100)},
            img_ends="total_assault_receive-reward-grey",
            img_reactions={"normal_task_prize-confirm": (765, 659)},
            skip_first_screenshot=False,
        )
    else:
        to_reward_tab(self, reward_kind, skip_first_screenshot=False)
    log_kv(self, key_label, "Claimed")
    return True


def collect_accumulated_point_reward(self) -> bool:
    to_total_assault_menu(self, skip_first_screenshot=False)
    to_total_assault_info(self, skip_first_screenshot=True)
    to_reward_tab(self, "accumulated_point", skip_first_screenshot=True)
    claimed = _claim_current_reward_tab(self, "accumulated_point", "Accumulated Reward")
    to_total_assault_menu(self, skip_first_screenshot=True)
    return claimed


def _read_rank_reward_window_from_menu(self) -> tuple:
    to_total_assault_menu(self, skip_first_screenshot=False)
    to_total_assault_info(self, skip_first_screenshot=True)
    to_reward_tab(self, "rank", skip_first_screenshot=True)
    window = detect_rank_reward_window(self)
    to_total_assault_menu(self, skip_first_screenshot=True)
    return window


# --- Task orchestration & 3-stage cross-season scheduling ---

def _load_options(self, difficulties: list) -> dict:
    cfg = self.config

    def _enum(key, valid, default):
        raw = str(getattr(cfg, key, default) or default).strip().lower()
        if raw in valid:
            return raw
        log_kv(self, "Config Warning", f"Unknown {key} [{raw}] -> fallback [{default}]", level="warning")
        return default

    def _flag(key, default=True):
        val = getattr(cfg, key, default)
        return default if val is None else bool(val)

    def _diff(key, fallback_idx):
        name = _normalize_difficulty(str(getattr(cfg, key, "") or ""))
        if name in difficulties:
            return difficulties.index(name), name
        idx = min(max(0, fallback_idx), len(difficulties) - 1) if difficulties else 0
        fb = difficulties[idx] if difficulties else "NORMAL"
        log_kv(self, "Config Warning", f"Unknown {key} [{name}] -> fallback [{fb}]", level="warning")
        return idx, fb

    try:
        reserve = int(getattr(cfg, "totalForceFightReserveTickets", 3))
        reserve = -1 if reserve < 0 else reserve
    except (TypeError, ValueError):
        log_kv(self, "Config Warning", "Invalid totalForceFightReserveTickets -> fallback [3]", level="warning")
        reserve = 3

    auto_idx, auto_name = _diff("totalForceFightDifficulty", 0)
    manual_idx, manual_name = _diff("totalForceFightManualDifficulty", min(5, max(0, len(difficulties) - 1)))
    return {
        "mode": _enum("totalForceFightMode", ("manual_only", "auto", "manual_high"), "manual_only"),
        "unfinished": _enum("totalForceFightUnfinishedAction", ("pause", "cancel"), "pause"),
        "auto_idx": auto_idx, "auto_name": auto_name,
        "manual_idx": manual_idx, "manual_name": manual_name,
        "reserve": reserve,
        "acc_reward": _flag("totalForceFightCollectAccumulatedReward", True),
        "season_reward": _flag("totalForceFightCollectSeasonReward", True),
    }


def _log_config_summary(self, opt: dict) -> None:
    server = _get_server(self)
    identifier = getattr(self, "identifier", None)
    server_label = f"{server} ({identifier})" if identifier and identifier != server else server
    practice_tag = " [PRACTICE_ONLY]" if PRACTICE_ONLY else ""

    log_section(self, "Total Assault")
    log_kv(self, "Server", server_label)
    if opt["mode"] == "manual_only":
        log_kv(self, "Mode", f"manual_only{practice_tag}")
    else:
        log_kv(self, "Mode", f"{opt['mode']} (unfinished={opt['unfinished']}){practice_tag}")
        if opt["mode"] == "manual_high":
            log_kv(self, "Target", f"auto={opt['auto_name']} | manual={opt['manual_name']} | reserve={opt['reserve']}")
        else:
            log_kv(self, "Target", opt["auto_name"])
    acc_s = "on" if opt["acc_reward"] else "off"
    sea_s = "on" if opt["season_reward"] else "off"
    log_kv(self, "Rewards", f"accumulated={acc_s} | season={sea_s}")


def _avail_tickets(cur: int, reserve: int) -> int:
    return 0 if (cur <= 0 or reserve < 0) else max(0, int(cur) - int(reserve))


def _sweep_remaining(self, level_idx: int, reserve: int, initial_tickets: int = None, max_tickets: int = None) -> tuple:
    difficulties = _get_difficulties(self)
    diff_name = difficulties[level_idx] if 0 <= level_idx < len(difficulties) else str(level_idx)
    did_sweep, tickets = False, initial_tickets
    for _ in range(3):
        if tickets is None:
            tickets, max_tickets = get_tickets(self)
        budget = _avail_tickets(tickets, reserve)
        if budget <= 0 or sweep_difficulty(self, level_idx, budget, log_ok=False) != "ok":
            return did_sweep, tickets
        did_sweep = True
        tickets, max_tickets = get_tickets(self)
        t_str = f" (tickets {tickets}/{max_tickets})" if tickets >= 0 and max_tickets else ""
        log_kv(self, f"[Sweep]  {diff_name}", f"x{budget} -> OK{t_str}")
        if _avail_tickets(tickets, reserve) <= 0:
            return did_sweep, tickets
    return did_sweep, tickets


def _finish_active_season(self, period, collect_acc_reward: bool, collect_season_reward: bool, now=None):
    now_aware = ensure_aware_now(now)
    end_dt = period[1] if period is not None else None
    is_last_day = end_dt is not None and is_last_season_day(end_dt, _get_server(self), now=now_aware)

    claim_start_dt, next_md = None, None
    if collect_acc_reward and is_last_day:
        # Visit the Info modal once on the last day: claim accumulated rewards, then switch directly to rank tab.
        to_total_assault_menu(self, skip_first_screenshot=False)
        to_total_assault_info(self, skip_first_screenshot=True)
        to_reward_tab(self, "accumulated_point", skip_first_screenshot=True)
        _claim_current_reward_tab(self, "accumulated_point", "Accumulated Reward")
        to_reward_tab(self, "rank", skip_first_screenshot=True)
        claim_start_dt, next_md = detect_rank_reward_window(self)
        to_total_assault_menu(self, skip_first_screenshot=True)
    else:
        if collect_acc_reward:
            collect_accumulated_point_reward(self)
        else:
            log_kv(self, "Accumulated Reward", "Disabled, skip")
        if is_last_day:
            claim_start_dt, next_md = _read_rank_reward_window_from_menu(self)

    if not is_last_day:
        schedule_next_wakeup(self, None, "active_regular_day", now=now_aware)
        return

    updates = {"rank_reward_claim_time": int(claim_start_dt.timestamp())} if claim_start_dt else {}
    if collect_season_reward:
        if updates:
            _update_total_assault_state(self, **updates)
        target = (claim_start_dt + _RANK_REWARD_SETTLE_BUFFER) if claim_start_dt else (end_dt + _LAST_DAY_FALLBACK_OFFSET)
        label = "rank_reward" if claim_start_dt else "rank_reward_fallback"
        schedule_next_wakeup(self, target, label, now=now_aware)
        return
    _schedule_next_season(self, next_md, updates, now_aware)


def _handle_off_season(self, collect_season_reward: bool, now=None) -> bool:
    now_aware = ensure_aware_now(now)
    log_kv(self, "Season", "OFF-SEASON")
    _update_total_assault_state(self, open="off_season")
    to_total_assault_info(self, skip_first_screenshot=True)
    to_reward_tab(self, "rank", skip_first_screenshot=True)
    claim_start_dt, next_md = detect_rank_reward_window(self)

    updates = {"open": "off_season"}
    if claim_start_dt is not None:
        updates["rank_reward_claim_time"] = int(claim_start_dt.timestamp())

    # During post-close tallying (now < claim_start), defer instead of treating the grey Claim button as claimed.
    if collect_season_reward and claim_start_dt is not None and now_aware < claim_start_dt:
        log_kv(self, "Rank Reward", f"Settling -> defer until {_fmt_mdhm(claim_start_dt)}")
        to_total_assault_menu(self, skip_first_screenshot=True)
        _update_total_assault_state(self, **updates)
        schedule_next_wakeup(self, claim_start_dt + _RANK_REWARD_SETTLE_BUFFER, "settling", now=now_aware)
        log_section(self, "Total Assault Finished")
        return True

    if collect_season_reward:
        _claim_current_reward_tab(self, "rank", "Rank Reward")
    else:
        log_kv(self, "Rank Reward", "Disabled, skip")
    to_total_assault_menu(self, skip_first_screenshot=True)
    _schedule_next_season(self, next_md, updates, now_aware)
    log_section(self, "Total Assault Finished")
    return True


def _run_battle_progression(
    self,
    start_idx: int,
    start_pos,
    auto_idx: int,
    fight_reserve: int,
    tickets: int,
    max_tickets: int = 0,
) -> tuple:
    """Fight start_idx, then climb toward auto_idx on win or downgrade toward NORMAL on defeat; returns (max_cleared, tickets)."""
    difficulties = _get_difficulties(self)

    def _t_label(cur, cap):
        return f"{cur}/{cap}" if (cur >= 0 and cap) else None

    res = fight_difficulty(self, start_idx, enter_pos=start_pos, practice=PRACTICE_ONLY, ticket_label=_t_label(tickets, max_tickets))
    if res == "win":
        max_cleared, pri = start_idx, start_idx
        while not PRACTICE_ONLY and pri < auto_idx and self.flag_run:
            tickets, max_tickets = get_tickets(self)
            if _avail_tickets(tickets, fight_reserve) <= 0:
                break
            pri += 1
            res = fight_difficulty(self, pri, enter_pos=None, practice=False, ticket_label=_t_label(tickets, max_tickets))
            if res == "win":
                max_cleared = pri
            else:
                if res == "lose":
                    log_kv(
                        self,
                        f"[Battle] {difficulties[pri]}",
                        f"LOSE -> forfeit, stop climbing (cleared={difficulties[max_cleared]})",
                        level="warning",
                    )
                    give_up_current_fight(self, log=False)
                break
        return max_cleared, tickets

    if res == "lose":
        if PRACTICE_ONLY:
            log_kv(self, f"[Battle] {difficulties[start_idx]}", "LOSE -> forfeit [PRACTICE]", level="warning")
            give_up_current_fight(self, log=False)
            return -1, tickets
        if start_idx == 0:
            log_kv(self, f"[Battle] {difficulties[0]}", "LOSE -> forfeit (failed even NORMAL)", level="warning")
            give_up_current_fight(self, log=False)
            return -1, tickets
        log_kv(self, f"[Battle] {difficulties[start_idx]}", "LOSE -> forfeit, downgrade", level="warning")
        give_up_current_fight(self, log=False)
        pri = start_idx
        while pri > 0 and self.flag_run:
            tickets, max_tickets = get_tickets(self)
            if _avail_tickets(tickets, fight_reserve) <= 0:
                break
            pri -= 1
            res = fight_difficulty(self, pri, enter_pos=None, practice=False, ticket_label=_t_label(tickets, max_tickets))
            if res == "win":
                return pri, tickets
            if res == "lose":
                msg = "LOSE -> forfeit (failed even NORMAL)" if pri == 0 else "LOSE -> forfeit, downgrade"
                log_kv(self, f"[Battle] {difficulties[pri]}", msg, level="warning")
                give_up_current_fight(self, log=False)
            else:
                break
    return -1, tickets


def implement(self) -> bool:
    self.next_time = 0
    difficulties = _get_difficulties(self)
    opt = _load_options(self, difficulties)
    _log_config_summary(self, opt)

    self.to_main_page()
    to_total_assault_menu(self, skip_first_screenshot=True)

    if get_season_state(self) == "off_season":
        return _handle_off_season(self, collect_season_reward=opt["season_reward"])

    period = detect_season_period(self)
    updates = {"open": "open"}
    if period is not None:
        updates.update(start_time=int(period[0].timestamp()), end_time=int(period[1].timestamp()))
        last_tag = " [LAST DAY]" if is_last_season_day(period[1], _get_server(self)) else ""
        log_kv(self, "Season", f"OPEN ({_fmt_mdhm(period[0])} ~ {_fmt_mdhm(period[1])}){last_tag}")
    _update_total_assault_state(self, **updates)

    def _finish():
        _finish_active_season(self, period, opt["acc_reward"], opt["season_reward"])
        log_section(self, "Total Assault Finished")
        return True

    if opt["mode"] == "manual_only":
        log_kv(self, "Plan", "Manual only -> skip battle/sweep")
        return _finish()

    tickets, max_tickets = get_tickets(self, abort_hint=True)
    if tickets < 0:
        log_section(self, "Total Assault Finished")
        return True
    log_kv(self, "Tickets", f"{tickets}/{max_tickets}")

    if has_unfinished_fight(self):
        if opt["unfinished"] == "pause":
            log_kv(self, "Unfinished Fight", "Detected (action=pause) -> skip battle/sweep", level="warning")
            return _finish()
        log_kv(self, "Unfinished Fight", "Detected (action=cancel) -> forfeiting", level="warning")
        give_up_current_fight(self, log=False)
        tickets, max_tickets = get_tickets(self, abort_hint=True)
        if tickets < 0:
            log_section(self, "Total Assault Finished")
            return True
        log_kv(self, "Tickets", f"{tickets}/{max_tickets} (after forfeit)")

    if tickets == 0:
        log_kv(self, "Plan", "No tickets left -> skip battle/sweep")
        return _finish()

    auto_idx, manual_idx, reserve_cfg = opt["auto_idx"], opt["manual_idx"], opt["reserve"]
    effective_mode = "auto" if (opt["mode"] == "manual_high" and manual_idx <= auto_idx) else opt["mode"]
    pri, pos, fight_reserve, sweep_reserve = -1, None, 0, 0

    if effective_mode == "manual_high":
        highest_idx, highest_pos = detect_highest_unlocked_difficulty(self, min(manual_idx + 1, len(difficulties) - 1))
        if highest_idx < 0:
            return _finish()

        if manual_idx < len(difficulties) - 1 and highest_idx > manual_idx:
            # Target manual tier cleared this season: lift reserve and sweep it first if unlocked today.
            log_kv(self, "Plan", f"Manual {opt['manual_name']} cleared -> lift reserve, sweep {opt['manual_name']}")
            if not PRACTICE_ONLY and tickets > 0:
                swept_manual, tickets = _sweep_remaining(self, manual_idx, 0, initial_tickets=tickets, max_tickets=max_tickets)
                if swept_manual and tickets <= 0:
                    return _finish()
            pri, pos = auto_idx, None
        elif highest_idx <= auto_idx:
            # Opening climb: push to auto_idx without reserving; reserve applies to sweeping afterward.
            log_kv(self, "Plan", f"Opening push {difficulties[highest_idx]} -> {opt['auto_name']} (sweep reserve={reserve_cfg})")
            pri, pos, sweep_reserve = highest_idx, highest_pos, reserve_cfg
        else:
            # Waiting for manual clear: strictly preserve reserve_cfg tickets.
            fight_reserve = sweep_reserve = reserve_cfg
            if _avail_tickets(tickets, fight_reserve) <= 0:
                log_kv(self, "Plan", f"Wait manual {opt['manual_name']} -> reserve {tickets}/{max_tickets}, skip battle")
                return _finish()
            log_kv(self, "Plan", f"Wait manual {opt['manual_name']} -> clear overflow on {opt['auto_name']} (reserve={reserve_cfg})")
            pri, pos = auto_idx, None
    else:
        pri, pos = detect_highest_unlocked_difficulty(self, auto_idx)
        if pri < 0:
            return _finish()
        if pri < auto_idx:
            log_kv(self, "Plan", f"Climb {difficulties[pri]} -> {opt['auto_name']}, sweep remaining")
        else:
            log_kv(self, "Plan", f"Fight {difficulties[pri]}, sweep remaining")

    max_sweepable, tickets = _run_battle_progression(self, pri, pos, auto_idx, fight_reserve, tickets, max_tickets)
    if not PRACTICE_ONLY and max_sweepable >= 0 and _avail_tickets(tickets, sweep_reserve) > 0:
        _sweep_remaining(self, max_sweepable, sweep_reserve, max_tickets=max_tickets)
    return _finish()
