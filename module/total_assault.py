"""
总力战自动化（自动推到最高难度 + 复用 BAAS 原生 co_detect / 模板 / rgb_feature / swipe_search_target_str 体系）

分层结构：
  - Layer 2 状态识别与数据读取（只读）：_get_difficulties / get_season_state / get_tickets /
    has_unfinished_fight / _scan_unlocked_on_screen / is_formation_usable / is_sweep_available /
    is_reward_claimable / _is_battle_speed_button_flashing
  - Layer 3 页面导航（全由 picture.co_detect 驱动）：to_total_assault_menu / to_room_info /
    to_formation_edit / to_total_assault_info / to_reward_tab
  - Layer 4 原子业务动作：find_difficulty / detect_highest_unlocked_difficulty / enter_battle /
    wait_battle_result / give_up_current_fight / fight_difficulty / finish_existing_fight /
    sweep_difficulty / collect_accumulated_point_reward / collect_rank_reward
  - Layer 5 主流程编排：implement

环境变量 BAAS_TA_PRACTICE_ONLY=1 时，本战以“模拟战”方式执行（不消耗挑战券、不自动爬梯/扫荡），用于零消耗联调。
"""
import json
import os
import re
import time

import cv2
import numpy as np

from core import color, image, picture, position
from module.main_story import set_acc, set_auto

PRACTICE_ONLY = os.environ.get("BAAS_TA_PRACTICE_ONLY") == "1"

# 黄色可点按钮（入场 / 出击 / 领取）RGB 范围
_YELLOW_BTN_RGB = (235, 255, 215, 255, 40, 115)


# ========================================================================
# Layer 2: 状态识别与数据读取（纯只读，无点击副作用）
# ========================================================================
def _get_server(self) -> str:
    server = getattr(self, "server", None)
    if server in ("CN", "Global", "JP"):
        return server
    cfg_set = getattr(self, "config_set", None)
    mode = getattr(cfg_set, "server_mode", None)
    if mode in ("CN", "Global", "JP"):
        return mode
    return "CN"


def _get_difficulties(self) -> list:
    """每次使用时从 static_config 读取当前服务器的总力战难度列表。"""
    server = _get_server(self)
    static_cfg = getattr(self, "static_config", None)
    if static_cfg is None:
        cfg_set = getattr(self, "config_set", None)
        static_cfg = getattr(cfg_set, "static_config", None)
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
    difficulties = table.get(server) or next(iter(table.values()), [])
    return [str(d).upper() for d in difficulties]


def _normalize_difficulty(text: str) -> str:
    return re.sub(r"[^A-Z]", "", (text or "").upper())


def _is_yellow_button(self, x: int, y: int) -> bool:
    r0, r1, g0, g1, b0, b1 = _YELLOW_BTN_RGB
    probes = [(x, y - 20), (x, y + 20), (x - 35, y), (x + 35, y)]
    return any(color.rgb_in_range(self, int(px), int(py), r0, r1, g0, g1, b0, b1) for px, py in probes)


def get_season_state(self) -> str:
    """判定总力战菜单当前状态：'off_season'（休赛期和平状态）或 'open'（活跃赛季）。"""
    if image.compare_image(self, "total_assault_off-season"):
        return "off_season"
    return "open"


def get_tickets(self) -> int:
    """读取当前挑战券数量；3 次单行 OCR 采样，允许补偿送票 cur > total（0 <= cur <= 30, 1 <= total <= 10），失败返回 -1。"""
    ticket_regions = {
        "CN": (915, 105, 1010, 140),
        "Global": (895, 105, 1030, 145),
        "JP": (915, 105, 1010, 140),
    }
    region = ticket_regions[_get_server(self)]
    seen = []
    last_text = ""
    for attempt in range(3):
        if attempt > 0:
            time.sleep(0.4)
            self.update_screenshot_array()
        text = self.ocr.get_region_res(
            self,
            region,
            "en-us",
            "Total Assault Tickets",
            "0123456789/",
            filter_score=0.2,
        )
        last_text = text
        m = re.search(r"([0-9]{1,2})\s*/\s*([0-9]{1,2})", text or "")
        if m:
            cur, total = int(m.group(1)), int(m.group(2))
            if 0 <= cur <= 30 and 1 <= total <= 10:
                seen.append(cur)
    if seen:
        return max(set(seen), key=seen.count)
    self.logger.warning(f"Failed to recognize Total Assault tickets from OCR [{last_text}]")
    return -1


def has_unfinished_fight(self) -> bool:
    """判断菜单顶行是否存在蓝色“继续入场”按钮（未打完的残局）。"""
    if (color.rgb_in_range(self, 1105, 206, 131, 151, 218, 238, 245, 255) and
            color.rgb_in_range(self, 1109, 252, 131, 151, 218, 238, 245, 255)):
        return True
    if (color.rgb_in_range(self, 1132, 160, 115, 160, 205, 245, 235, 255) and
            color.rgb_in_range(self, 1132, 196, 115, 160, 205, 245, 235, 255)):
        return True
    return False


def _difficulty_search_area(self) -> tuple:
    # 下沿限制在底栏“奖励信息”上方，避免点到半截裁切按钮或误触底栏
    return (1000, 120, 1215, 600) if _get_server(self) in ("CN", "JP") else (1000, 120, 1215, 585)


def _find_enter_button_positions(self, search_area) -> list:
    """返回 search_area 内所有黄色已解锁入场按钮的模板左上角 [(x, y), ...]（按 y 升序）。"""
    ident = getattr(self, "identifier", None)
    if ident and "total_assault_enter-button" in position.image_dic.get(ident, {}):
        positions = image.get_image_all_appear_position(
            self,
            "total_assault_enter-button",
            search_area=search_area,
            threshold=0.8,
            rgb_diff=20,
        )
        positions.sort(key=lambda p: p[1])
        return positions

    # 兜底（如尚未采集 enter-button 模板的服务器）：按黄色按钮连通域定位等效左上角
    roi = image.resize_ss_image(self, search_area)
    r0, r1, g0, g1, b0, b1 = _YELLOW_BTN_RGB
    mask = (
        (roi[:, :, 2] >= r0) & (roi[:, :, 2] <= r1) &
        (roi[:, :, 1] >= g0) & (roi[:, :, 1] <= g1) &
        (roi[:, :, 0] >= b0) & (roi[:, :, 0] <= b1)
    ).astype(np.uint8)
    num, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    positions = []
    for i in range(1, num):
        _, _, w, h, area = stats[i]
        if w >= 60 and h >= 30 and area >= 1500:
            cx = int(round(centroids[i][0] + search_area[0]))
            cy = int(round(centroids[i][1] + search_area[1]))
            positions.append((cx - 47, cy - 25))
    positions.sort(key=lambda p: p[1])
    return positions


def _enter_btn_spec(self):
    """返回当前服务器 enter-button 模板中心偏移 (cx_off, cy_off) 与难度名 OCR 偏移 (dx, dy, w, h)。"""
    server = _get_server(self)
    if server == "CN":
        return (31, 16), (-454, -38, 115, 27)
    if server == "JP":
        return (30, 16), (-456, -41, 130, 29)
    return (47, 25), (-360, -28, 180, 40)


def _ongoing_menu_btn(self) -> tuple:
    return (1157, 219) if _get_server(self) in ("CN", "JP") else (1132, 180)


def _scan_unlocked_on_screen(self) -> list:
    """扫描当前视野内所有已解锁（黄色按钮）难度行，返回 [(diff_idx, (btn_cx, btn_cy)), ...]。"""
    difficulties = _get_difficulties(self)
    search_area = _difficulty_search_area(self)
    positions = _find_enter_button_positions(self, search_area)
    (cx_off, cy_off), (dx, dy, w, h) = _enter_btn_spec(self)
    rows = []
    seen = set()
    for p in positions:
        x0 = max(0, p[0] + dx)
        y0 = max(0, p[1] + dy)
        ocr_region = (x0, y0, min(1280, x0 + w), min(720, y0 + h))
        if ocr_region[2] <= ocr_region[0] or ocr_region[3] <= ocr_region[1]:
            continue
        raw = self.ocr.get_region_res(
            self,
            ocr_region,
            "en-us",
            "Total Assault Difficulty",
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
            filter_score=0.2,
        )
        norm = _normalize_difficulty(raw)
        if norm in difficulties:
            idx = difficulties.index(norm)
            if idx not in seen:
                seen.add(idx)
                rows.append((idx, (p[0] + cx_off, p[1] + cy_off)))
    return rows


def is_formation_usable(self) -> bool:
    """编队页判定当前编队是否可出战：非空队（至少 1 名突击学员）且无已出战『无法作战』学员。"""
    server = _get_server(self)
    sortie_pos = (1159, 654) if server == "CN" else (1180, 658)
    if not _is_yellow_button(self, sortie_pos[0], sortie_pos[1]):
        return False

    # 1. 空编队检测：已上阵突击学员在 y=495..505 必有不透明红/黄/蓝/紫攻防属性徽章，空队全为浅色背景
    badge_strip = image.resize_ss_image(self, (160, 495, 1050, 505))
    if int((badge_strip.min(axis=2) < 120).sum()) < 200:
        return False

    # 2. 车轮战已出战检测：角色脚下与底部支援卡会出现半透明『无法作战 / UNUSABLE / 参加不可』红条
    if getattr(self, "ocr", None) is not None:
        ocr_cfg = {
            "CN": ("zh-cn", "无法作战", {"无", "法", "作", "战"}, 2),
            "Global": ("en-us", "UNUSABLEunusable", set("unusable"), 4),
            "JP": ("ja-jp", "参加不可", {"参", "加", "不", "可"}, 2),
        }[server]
        lang, candidates, target_chars, min_hits = ocr_cfg
        for region in ((200, 425, 1087, 472), (265, 675, 385, 708), (620, 675, 740, 708)):
            txt = self.ocr.get_region_res(self, region, lang, "Formation Usable", candidates, filter_score=0.2)
            hits = sum(1 for ch in (txt or "").lower() if ch in target_chars)
            if hits >= min_hits:
                return False
    return True


def is_sweep_available(self) -> bool:
    """房间详情页判定扫荡是否已解锁：未解锁时右侧扫荡区被深灰半透明遮罩覆盖。"""
    # 检查右侧扫荡区空白背景处（避开文字与按钮）是否明亮未被暗遮罩盖住
    bright_bg = (
        color.rgb_in_range(self, 770, 420, 175, 255, 175, 255, 175, 255) and
        color.rgb_in_range(self, 1090, 420, 175, 255, 175, 255, 175, 255)
    )
    if not bright_bg:
        return False
    # 同时确认开始扫荡按钮不为纯灰禁用态
    btn_y = {"CN": 411, "JP": 376, "Global": 384}[_get_server(self)]
    if color.rgb_in_range(self, 860, btn_y, 180, 235, 180, 235, 180, 235):
        return False
    return True


def is_reward_claimable(self) -> bool:
    """奖励子页判定右下角领取按钮是否可领取：优先匹配灰色不可领模板，兜底检测黄色可点状态。"""
    ident = getattr(self, "identifier", None)
    loaded = position.image_dic.get(ident, {}) if ident else {}
    if "total_assault_receive-reward-grey" in loaded:
        if image.compare_image(self, "total_assault_receive-reward-grey"):
            return False
    if "total_assault_receive-reward-bright" in loaded:
        return image.compare_image(self, "total_assault_receive-reward-bright")
    return _is_yellow_button(self, 1056, 577)


def _is_battle_speed_button_flashing(self) -> bool:
    """开局演出期间倍速按钮中心 (1215, 625) 会闪纯白，防止 set_acc() 把 3x 误判为 1x。"""
    return color.rgb_in_range(self, 1215, 625, 245, 255, 245, 255, 245, 255)


# ========================================================================
# Layer 3: 页面导航层（全部由 picture.co_detect 驱动，坐标就地内联）
# ========================================================================
def to_total_assault_menu(self, skip_first_screenshot=False):
    """从主页/业务区/房间/编队/奖励弹窗/各层结算弹窗统一回到 total_assault_menu。"""
    server = _get_server(self)
    bus_pos = (1195, 576)
    ta_card_pos = {
        "CN": (893, 415),
        "Global": (910, 405),
        "JP": (879, 441),
    }[server]
    room_close_pos = {
        "CN": (1123, 168),
        "Global": (1139, 136),
        "JP": (1151, 137),
    }[server]

    rgb_possibles = {
        "main_page": bus_pos,
        "reward_acquired": (640, 100),
        "formation_edit1": (62, 38),
        "formation_edit2": (62, 38),
        "formation_edit3": (62, 38),
        "formation_edit4": (62, 38),
    }
    # 结算弹窗按流程倒序排在 battle-win-confirm / fight-confirm 之前，防止底层标题残留误触发
    img_possibles = {
        "main_page_bus": ta_card_pos,
        "total_assault_strategy-info": (1068, 89),
        "total_assault_room-info": room_close_pos,
        "total_assault_edit-force": (62, 38),
        "total_assault_total-assault-info": (1165, 107),
        "total_assault_inadequate-ticket": (886, 162),
        "total_assault_reach-season-highest-record": (640, 518),
        "total_assault_total-assault-result": (640, 565),
        "total_assault_win-reward-confirm": (765, 659),
        "normal_task_prize-confirm": (765, 659),
        "normal_task_sweep-complete": (643, 585),
        "normal_task_skip-sweep-complete": (643, 506),
        "total_assault_battle-win-confirm": (1168, 659),
        "normal_task_fight-confirm": (1168, 659),
        "total_assault_battle-lost-confirm": (640, 658),
        "normal_task_fail-confirm": (640, 658),
    }
    img_possibles.update(picture.GAME_ONE_TIME_POP_UPS[server])
    picture.co_detect(self, None, rgb_possibles, "total_assault_menu", img_possibles, skip_first_screenshot)


def to_room_info(self, enter_pos, skip_first_screenshot=False):
    """点击指定难度入场按钮 enter_pos，从总力战菜单进入房间详情弹窗（自动关闭首次攻略弹窗）。"""
    img_possibles = {
        "total_assault_menu": enter_pos,
        "total_assault_strategy-info": (1068, 89),
    }
    picture.co_detect(self, None, None, "total_assault_room-info", img_possibles, skip_first_screenshot)


def to_formation_edit(self, formation: int, practice=False, skip_first_screenshot=False) -> str:
    """从房间详情进入编队页并切至目标编队 1~4；返回 'ok' 或 'no_ticket'。"""
    server = _get_server(self)
    tab_x = 82 if server == "CN" else 75
    tab_y = {
        "CN": {1: 185, 2: 265, 3: 357, 4: 442},
        "Global": {1: 188, 2: 267, 3: 346, 4: 425},
        "JP": {1: 188, 2: 267, 3: 346, 4: 425},
    }[server]
    formation = formation if formation in tab_y else 1
    if server == "JP":
        # (1075, 544) 同时命中新房间的右侧「入場」与三按钮残局房间的最右侧「再入場」
        enter_btn = (790, 544) if practice else (1075, 544)
    else:
        enter_btn = (808, 524) if practice else (1013, 523)

    rgb_end = f"formation_edit{formation}"
    rgb_possibles = {
        f"formation_edit{i}": (tab_x, tab_y[formation])
        for i in (1, 2, 3, 4)
        if i != formation
    }
    img_possibles = {"total_assault_room-info": enter_btn}
    res = picture.co_detect(
        self,
        rgb_ends=rgb_end,
        rgb_reactions=rgb_possibles,
        img_ends="total_assault_inadequate-ticket",
        img_reactions=img_possibles,
        skip_first_screenshot=skip_first_screenshot,
    )
    return "no_ticket" if res == "total_assault_inadequate-ticket" else "ok"


def to_total_assault_info(self, skip_first_screenshot=False):
    """从总力战菜单打开奖励信息弹窗。"""
    ident = getattr(self, "identifier", None)
    loaded = position.image_dic.get(ident, {}) if ident else {}
    has_tpl = "total_assault_total-assault-info" in loaded
    img_possibles = {"total_assault_menu": (1189, 657)}
    picture.co_detect(
        self,
        rgb_ends=None if has_tpl else "total_assault_rank_info",
        img_ends="total_assault_total-assault-info",
        img_reactions=img_possibles,
        skip_first_screenshot=skip_first_screenshot,
    )


def to_reward_tab(self, reward_kind: str, skip_first_screenshot=False):
    """在总力战信息弹窗内切至指定奖励子页（'accumulated_point' 累计排名积分奖励 / 'rank' 排名奖励）。"""
    ident = getattr(self, "identifier", None)
    loaded = position.image_dic.get(ident, {}) if ident else {}

    if reward_kind == "accumulated_point":
        tpl_end = "total_assault_accumulated-point-reward-chosen"
        rgb_end = "total_assault_accumulated_point_reward"
        img_reactions = {
            "total_assault_rank-info-chosen": (922, 170),
            "total_assault_reward-info-not-chosen": (922, 170),
            "total_assault_accumulated-point-reward-not-chosen": (239, 306),
            "total_assault_rank-reward-chosen": (239, 306),
            "normal_task_prize-confirm": (765, 659),
        }
        rgb_reactions = {
            "total_assault_rank_info": (922, 170),
            "total_assault_rank_reward": (239, 306),
            "reward_acquired": (640, 100),
        }
    else:
        tpl_end = "total_assault_rank-reward-chosen"
        rgb_end = "total_assault_rank_reward"
        img_reactions = {
            "total_assault_rank-info-chosen": (922, 170),
            "total_assault_reward-info-not-chosen": (922, 170),
            "total_assault_rank-reward-not-chosen": (239, 238),
            "total_assault_accumulated-point-reward-chosen": (239, 238),
            "normal_task_prize-confirm": (765, 659),
        }
        rgb_reactions = {
            "total_assault_rank_info": (922, 170),
            "total_assault_accumulated_point_reward": (239, 238),
            "reward_acquired": (640, 100),
        }

    # 已采集奖励页模板的服务器（如 CN）纯走模板判定；未采集服务器走 rgb_feature 兜底
    if tpl_end in loaded:
        picture.co_detect(
            self,
            rgb_ends=None,
            rgb_reactions={"reward_acquired": (640, 100)},
            img_ends=tpl_end,
            img_reactions=img_reactions,
            skip_first_screenshot=skip_first_screenshot,
        )
    else:
        picture.co_detect(
            self,
            rgb_ends=rgb_end,
            rgb_reactions=rgb_reactions,
            img_ends=None,
            img_reactions={"normal_task_prize-confirm": (765, 659)},
            skip_first_screenshot=skip_first_screenshot,
        )


# ========================================================================
# Layer 4: 原子业务动作层
# ========================================================================
def find_difficulty(self, difficulty_key: str, max_swipe=6):
    """直接复用 core.image.swipe_search_target_str() 查找目标已解锁难度，返回按钮中心 (bx, by) 或 None。"""
    difficulties = _get_difficulties(self)
    difficulty_key = str(difficulty_key).upper()
    if difficulty_key not in difficulties:
        self.logger.warning(f"Unknown Total Assault difficulty: {difficulty_key}")
        return None
    target_idx = difficulties.index(difficulty_key)
    search_area = _difficulty_search_area(self)

    ident = getattr(self, "identifier", None)
    (cx_off, cy_off), ocr_offsets = _enter_btn_spec(self)
    if ident and "total_assault_enter-button" in position.image_dic.get(ident, {}):
        # 已解锁按钮始终位于列表上方；若当前视野全为下方未解锁灰态，先上滑回到已解锁区再交给 swipe_search_target_str
        for _ in range(3):
            if _find_enter_button_positions(self, search_area):
                break
            self.swipe(950, 260, 950, 560, duration=0.6, post_sleep_time=0.8)
            self.update_screenshot_array()
        pos = image.swipe_search_target_str(
            self=self,
            name="total_assault_enter-button",
            search_area=search_area,
            threshold=0.8,
            possible_strs=difficulties,
            target_str_index=target_idx,
            swipe_params=(950, 520, 950, 320, 0.8, 0.8),
            ocr_language="en-us",
            ocr_region_offsets=ocr_offsets,
            ocr_str_replace_func=_normalize_difficulty,
            max_swipe_times=max_swipe,
            ocr_candidates="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
            ocr_filter_score=0.2,
            first_retry_dir=1,
            rgb_diff=20,
        )
        if not pos:
            return None
        return (pos[0] + cx_off, pos[1] + cy_off)

    # 模板未就绪时的兜底搜索（与 swipe_search_target_str 同逻辑）
    for attempt in range(max_swipe):
        if attempt > 0:
            self.update_screenshot_array()
        rows = _scan_unlocked_on_screen(self)
        for idx, center in rows:
            if idx == target_idx:
                return center
        if rows and target_idx < min(r[0] for r in rows):
            self.swipe(950, 310, 950, 580, duration=0.3, post_sleep_time=1.0)
        else:
            self.swipe(950, 580, 950, 310, duration=0.3, post_sleep_time=1.0)
    return None


def detect_highest_unlocked_difficulty(self, maxx_idx: int):
    """探测 <= maxx_idx 的当前最高已解锁难度，返回 (best_idx, button_center_or_None)。"""
    self.logger.info(f"Detect highest unlocked Total Assault difficulty <= index {maxx_idx}")
    best_idx = -1
    best_pos = None

    def _update_from_screen():
        nonlocal best_idx, best_pos
        rows = _scan_unlocked_on_screen(self)
        progressed = False
        for idx, center in rows:
            if idx == maxx_idx:
                best_idx, best_pos = idx, center
                return rows, True, True
            if idx < maxx_idx and idx > best_idx:
                best_idx, best_pos = idx, center
                progressed = True
        return rows, False, progressed

    rows, hit_max, _ = _update_from_screen()
    if hit_max:
        return best_idx, best_pos

    # 若当前视野停在比 maxx_idx 更靠下的位置（或全未解锁），先向上滑回可见已解锁区域
    if (not rows) or (min(r[0] for r in rows) > maxx_idx):
        for _ in range(3):
            self.swipe(950, 320, 950, 520, duration=0.8, post_sleep_time=0.8)
            self.update_screenshot_array()
            rows, hit_max, _ = _update_from_screen()
            if hit_max:
                return best_idx, best_pos
            if rows and min(r[0] for r in rows) <= maxx_idx:
                break

    # 向下滑寻找更高的已解锁难度，一旦无新进展（进入未解锁区）立即停止（最多 5 次可覆盖至 LUNATIC）
    for _ in range(5):
        if best_idx >= maxx_idx:
            break
        prev_best = best_idx
        self.swipe(950, 520, 950, 320, duration=0.8, post_sleep_time=0.8)
        self.update_screenshot_array()
        rows, hit_max, progressed = _update_from_screen()
        if hit_max:
            return best_idx, best_pos
        if not progressed and best_idx == prev_best:
            # 滑过头离开 best_idx 所在屏时，把 best_pos 置空交由 find_difficulty 精准定位
            if not any(idx == best_idx for idx, _ in rows):
                best_pos = None
            break

    return best_idx, best_pos


def enter_battle(self) -> str:
    """从编队页点击出击进入战斗，统一处理用券确认、跳过提示与剧情。"""
    sortie_pos = (1159, 654) if _get_server(self) == "CN" else (1180, 658)
    rgb_possibles = {f"formation_edit{i}": sortie_pos for i in (1, 2, 3, 4)}
    img_possibles = {
        "total_assault_edit-force": sortie_pos,
        "total_assault_use-ticket-notice": (767, 498),
        "total_assault_enter-fight-without-further-editing-notice": (767, 498),
        "main_page_skip-notice": (769, 503),
        "plot_menu": (1202, 37),
        "plot_skip-plot-button": (1208, 116),
        "plot_skip-plot-notice": (770, 519),
    }
    img_ends = [
        "total_assault_battle-win-confirm",
        "normal_task_fight-confirm",
        "total_assault_battle-lost-confirm",
        "normal_task_fail-confirm",
    ]
    return picture.co_detect(
        self,
        rgb_ends="fighting_feature",
        rgb_reactions=rgb_possibles,
        img_ends=img_ends,
        img_reactions=img_possibles,
        skip_first_screenshot=True,
        tentative_click=True,
        tentative_x=640,
        tentative_y=360,
        max_fail_cnt=5,
    )


def wait_battle_result(self, entered_state: str) -> str:
    """开启 3 倍速与 AUTO（复用 main_story.set_acc/set_auto），并等待胜负结算模板。"""
    win_ends = ("total_assault_battle-win-confirm", "normal_task_fight-confirm")
    lose_ends = ("total_assault_battle-lost-confirm", "normal_task_fail-confirm")

    if entered_state in win_ends:
        return "win"
    if entered_state in lose_ends:
        return "lose"

    if entered_state == "fighting_feature":
        for _ in range(4):
            self.update_screenshot_array()
            if not _is_battle_speed_button_flashing(self):
                break
            time.sleep(0.5)
        if not _is_battle_speed_button_flashing(self):
            set_acc(self)
        set_auto(self)

    rgb_possibles = {"fighting_feature": (-1, -1)}
    img_possibles = {"main_page_skip-notice": (769, 503)}
    res = picture.co_detect(
        self,
        rgb_reactions=rgb_possibles,
        img_ends=list(win_ends + lose_ends),
        img_reactions=img_possibles,
        skip_first_screenshot=True,
        tentative_click=True,
        tentative_x=640,
        tentative_y=360,
        max_fail_cnt=5,
    )
    return "win" if res in win_ends else "lose"


def give_up_current_fight(self):
    """放弃顶部正在进行中的残局战斗并返回总力战菜单。"""
    self.logger.info("Give up current Total Assault fight")
    ongoing_btn = _ongoing_menu_btn(self)
    # 日服残局房间底部为三按钮（ギブアップ / 初期化 / 再入場），左侧放弃按钮中心在 (778, 544)
    give_up_btn = (778, 544) if _get_server(self) == "JP" else (821, 522)
    to_room_info(self, ongoing_btn, skip_first_screenshot=True)
    img_possibles = {
        "total_assault_room-info": give_up_btn,
        "total_assault_give-up-notice": (766, 501),
        "total_assault_give-up-practice-notice": (766, 501),
    }
    picture.co_detect(self, None, None, "total_assault_menu", img_possibles, skip_first_screenshot=True)


def _get_team_order(self) -> list:
    try:
        preferred = int(getattr(self.config, "totalForceFightFormation", "1"))
    except (TypeError, ValueError):
        preferred = 1
    if preferred not in (1, 2, 3, 4):
        preferred = 1
    return [preferred] + [i for i in (1, 2, 3, 4) if i != preferred]


def fight_difficulty(self, level_idx: int, enter_pos=None, practice=False, team_order=None) -> str:
    """攻打指定难度 level_idx（支持 1~4 队依次接力），返回 'win' / 'lose' / 'no_ticket' / 'not_found'。"""
    difficulties = _get_difficulties(self)
    if not (0 <= level_idx < len(difficulties)):
        return "not_found"
    diff_name = difficulties[level_idx]
    self.logger.info(f"Start Total Assault fight: {diff_name}" + (" (practice)" if practice else ""))

    teams = list(team_order) if team_order else _get_team_order(self)

    ongoing_btn = _ongoing_menu_btn(self)
    attempted = False
    for step, team_id in enumerate(teams):
        if attempted:
            btn_pos = ongoing_btn
        else:
            btn_pos = enter_pos if (step == 0 and enter_pos is not None) else find_difficulty(self, diff_name)
            if btn_pos is None:
                self.logger.warning(f"Difficulty {diff_name} not unlocked or not found")
                return "not_found"

        self.logger.info(f"Select formation {team_id} for {diff_name}")
        to_room_info(self, btn_pos, skip_first_screenshot=(step == 0 and enter_pos is not None))
        # 首队模拟战点左侧「模拟战」(808,524)；战败续打（attempted=True）时房间右侧统一显示「再次入场」(1013,523)
        if to_formation_edit(self, team_id, practice=(practice and not attempted), skip_first_screenshot=True) == "no_ticket":
            self.logger.warning("Inadequate Total Assault ticket")
            to_total_assault_menu(self, skip_first_screenshot=True)
            return "no_ticket"

        if not is_formation_usable(self):
            self.logger.info(f"Formation {team_id} unusable, skip")
            to_total_assault_menu(self, skip_first_screenshot=True)
            continue

        attempted = True
        entered = enter_battle(self)
        result = wait_battle_result(self, entered)
        to_total_assault_menu(self, skip_first_screenshot=True)
        if result == "win":
            self.logger.info(f"Total Assault {diff_name} SUCCEEDED (formation {team_id})")
            return "win"
        self.logger.info(f"Total Assault {diff_name} formation {team_id} FAILED")

    return "lose" if attempted else "not_found"


def finish_existing_fight(self, team_order=None) -> str:
    """续打进菜单时已存在的未完成残局：有可用队则补刀，全部不可用或仍未赢则放弃残局。"""
    self.logger.info("Continue existing unfinished Total Assault fight")
    teams = list(team_order) if team_order else _get_team_order(self)
    ongoing_btn = _ongoing_menu_btn(self)

    for team_id in teams:
        to_room_info(self, ongoing_btn, skip_first_screenshot=False)
        if to_formation_edit(self, team_id, practice=False, skip_first_screenshot=True) == "no_ticket":
            to_total_assault_menu(self, skip_first_screenshot=True)
            return "give_up"
        if not is_formation_usable(self):
            self.logger.info(f"Existing fight: formation {team_id} unusable")
            to_total_assault_menu(self, skip_first_screenshot=True)
            continue
        entered = enter_battle(self)
        result = wait_battle_result(self, entered)
        to_total_assault_menu(self, skip_first_screenshot=True)
        if result == "win":
            self.logger.info("Existing Total Assault fight SUCCEEDED")
            return "win"

    give_up_current_fight(self)
    return "give_up"


def sweep_difficulty(self, level_idx: int, tickets: int) -> str:
    """对已打通难度 level_idx 执行一轮快速战斗/扫荡，返回 'ok' / 'unavailable' / 'no_ticket' / 'not_found'。"""
    if int(tickets) <= 0:
        return "ok"
    difficulties = _get_difficulties(self)
    if not (0 <= level_idx < len(difficulties)):
        return "not_found"
    diff_name = difficulties[level_idx]
    self.logger.info(f"Sweep Total Assault {diff_name} x{tickets}")

    btn_pos = find_difficulty(self, diff_name)
    if btn_pos is None:
        return "not_found"
    to_room_info(self, btn_pos, skip_first_screenshot=False)

    if not is_sweep_available(self):
        self.logger.warning(f"Sweep unavailable for {diff_name}")
        to_total_assault_menu(self, skip_first_screenshot=True)
        return "unavailable"

    server = _get_server(self)
    plus_pos = {"CN": (1069, 297), "JP": (1042, 281), "Global": (1015, 290)}[server]
    start_sweep_pos = {"CN": (941, 411), "JP": (940, 376), "Global": (938, 384)}[server]

    clicks = min(max(0, int(tickets) - 1), 29)
    if clicks > 0:
        self.click(plus_pos[0], plus_pos[1], count=clicks, duration=0.2, wait_over=True)

    res = picture.co_detect(
        self,
        img_ends=["total_assault_inadequate-ticket", "normal_task_start-sweep-notice"],
        img_reactions={"total_assault_room-info": start_sweep_pos},
        skip_first_screenshot=True,
    )
    if res == "total_assault_inadequate-ticket":
        to_total_assault_menu(self, skip_first_screenshot=True)
        return "no_ticket"

    picture.co_detect(
        self,
        img_ends=["normal_task_sweep-complete", "normal_task_skip-sweep-complete"],
        img_reactions={"normal_task_start-sweep-notice": (765, 501)},
        skip_first_screenshot=True,
    )
    # 统一由 to_total_assault_menu 清掉扫荡完成 / 奖励 / 可能弹出的总力战结果与最高纪录 / 房间详情
    to_total_assault_menu(self, skip_first_screenshot=True)
    return "ok"


def _collect_single_reward(self, reward_kind: str, label: str) -> bool:
    """打开总力战信息弹窗并检查/领取单个奖励子页（'accumulated_point' 或 'rank'），完成后返回菜单。"""
    to_total_assault_menu(self, skip_first_screenshot=False)
    to_total_assault_info(self, skip_first_screenshot=True)
    to_reward_tab(self, reward_kind, skip_first_screenshot=True)

    if not is_reward_claimable(self):
        self.logger.info(f"{label}: not claimable, skip")
        to_total_assault_menu(self, skip_first_screenshot=True)
        return False

    self.logger.info(f"{label}: claimable, claiming")
    self.click(1056, 577, duration=0.8, wait_over=True)
    ident = getattr(self, "identifier", None)
    loaded = position.image_dic.get(ident, {}) if ident else {}
    if "total_assault_receive-reward-grey" in loaded:
        picture.co_detect(
            self,
            rgb_reactions={"reward_acquired": (640, 100)},
            img_ends="total_assault_receive-reward-grey",
            img_reactions={"normal_task_prize-confirm": (765, 659)},
            skip_first_screenshot=False,
        )
    else:
        to_reward_tab(self, reward_kind, skip_first_screenshot=False)

    to_total_assault_menu(self, skip_first_screenshot=True)
    self.logger.info(f"{label}: collected")
    return True


def collect_accumulated_point_reward(self) -> bool:
    """领取「累计排名积分奖励」（活跃赛季每天打完并且扫荡完后调用）。"""
    return _collect_single_reward(self, "accumulated_point", "Accumulated Point Reward")


def collect_rank_reward(self) -> bool:
    """领取「排名奖励」（总力战结束进入结算/休赛期时统一调用）。"""
    return _collect_single_reward(self, "rank", "Rank Reward")


# ========================================================================
# Layer 5: 主流程编排层
# ========================================================================
_MODE_ALIASES = {
    "auto": "auto",
    "全自动": "auto",
    "lazy": "auto",
    "懒人": "auto",
    "manual_high": "manual_high",
    "高难手动": "manual_high",
    "manual_only": "manual_only",
    "纯手动": "manual_only",
    "manual": "manual_only",
}


def _get_mode(self) -> str:
    """读取并归一化总力战模式：'manual_only'（默认纯手动）/ 'auto'（全自动）/ 'manual_high'（高难手动）。"""
    raw = str(getattr(self.config, "totalForceFightMode", "manual_only") or "manual_only").strip()
    mode = _MODE_ALIASES.get(raw) or _MODE_ALIASES.get(raw.lower())
    if mode is None:
        self.logger.warning(f"Unknown Total Assault mode [{raw}], fallback to [manual_only]")
        return "manual_only"
    return mode


def _get_reserve_tickets(self) -> int:
    """读取高难手动模式的留票数：-1 表示全部保留（含送票），>=0 表示至少保留 n 张。"""
    raw = getattr(self.config, "totalForceFightReserveTickets", 1)
    try:
        val = int(raw)
    except (TypeError, ValueError):
        self.logger.warning(f"Invalid totalForceFightReserveTickets [{raw}], fallback to 1")
        return 1
    return -1 if val < 0 else val


def _available_tickets(cur_tickets: int, reserve: int) -> int:
    """根据当前票数与留票策略计算本次可用票数；reserve < 0 表示全留（返回 0）。"""
    if cur_tickets <= 0 or reserve < 0:
        return 0
    return max(0, int(cur_tickets) - int(reserve))


def _resolve_difficulty_index(self, difficulties: list, raw_name, fallback_idx: int = 0) -> tuple:
    name = str(raw_name or "").upper()
    if name in difficulties:
        return difficulties.index(name), name
    idx = min(max(0, fallback_idx), len(difficulties) - 1) if difficulties else 0
    fb = difficulties[idx] if difficulties else "NORMAL"
    self.logger.warning(f"Unknown Total Assault difficulty [{name}], fallback to [{fb}]")
    return idx, fb


def _sweep_remaining(self, level_idx: int, reserve: int, initial_tickets: int = None) -> tuple:
    """按留票预算扫荡指定难度，返回 (did_sweep, latest_tickets)。"""
    did_sweep = False
    tickets = initial_tickets
    for step in range(3):
        if step > 0 or tickets is None:
            tickets = get_tickets(self)
        budget = _available_tickets(tickets, reserve)
        if budget <= 0:
            return did_sweep, tickets
        sweep_res = sweep_difficulty(self, level_idx, budget)
        if sweep_res != "ok":
            return did_sweep, tickets
        did_sweep = True
    return did_sweep, get_tickets(self)


def implement(self) -> bool:
    difficulties = _get_difficulties(self)
    mode = _get_mode(self)
    auto_idx, auto_name = _resolve_difficulty_index(
        self, difficulties, getattr(self.config, "totalForceFightDifficulty", "NORMAL"), 0
    )
    manual_idx, manual_name = _resolve_difficulty_index(
        self,
        difficulties,
        getattr(self.config, "totalForceFightManualDifficulty", "INSANE"),
        min(5, max(0, len(difficulties) - 1)),
    )
    reserve_cfg = _get_reserve_tickets(self)
    auto_fight = bool(getattr(self.config, "totalForceFightAutoFight", True))
    enable_sweep = bool(getattr(self.config, "totalForceFightEnableSweep", True))
    team_order = _get_team_order(self)

    self.logger.info(
        f"Total Assault start [{_get_server(self)}] mode={mode}, auto_diff={auto_name}, "
        f"manual_diff={manual_name}, reserve={reserve_cfg}, team_order={team_order}, "
        f"auto_fight={auto_fight}, sweep={enable_sweep}"
        + (", PRACTICE_ONLY" if PRACTICE_ONLY else "")
    )

    self.to_main_page()
    to_total_assault_menu(self, skip_first_screenshot=True)

    if get_season_state(self) == "off_season":
        self.logger.info("Total Assault has ended (off-season); collect rank reward and exit")
        collect_rank_reward(self)
        return True

    if mode == "manual_only":
        self.logger.info("Total Assault mode is manual_only; skip battles/sweeps and collect accumulated point reward")
        collect_accumulated_point_reward(self)
        return True

    tickets = get_tickets(self)
    self.logger.info(f"Total Assault tickets: {tickets}")
    if tickets < 0:
        self.logger.warning("Aborting Total Assault without spending tickets due to OCR failure")
        return True
    if tickets == 0:
        collect_accumulated_point_reward(self)
        return True

    effective_mode = mode
    if effective_mode == "manual_high" and manual_idx <= auto_idx:
        self.logger.info(
            f"manual_high target [{manual_name}] <= auto difficulty [{auto_name}]; running as full-auto clear"
        )
        effective_mode = "auto"

    if has_unfinished_fight(self):
        if effective_mode == "manual_high":
            self.logger.warning(
                "Unfinished Total Assault fight detected in manual_high mode; "
                "skip battle to avoid disturbing manual progress"
            )
            collect_accumulated_point_reward(self)
            return True
        finish_existing_fight(self, team_order=team_order)
        tickets = get_tickets(self)
        if tickets <= 0:
            collect_accumulated_point_reward(self)
            return True

    pri = -1
    pos = None
    fight_reserve = 0
    sweep_reserve = 0

    if effective_mode == "manual_high":
        probe_idx = min(manual_idx + 1, len(difficulties) - 1)
        highest_idx, highest_pos = detect_highest_unlocked_difficulty(self, probe_idx)
        if highest_idx < 0:
            self.logger.warning("No unlocked Total Assault difficulty found")
            collect_accumulated_point_reward(self)
            return True

        manual_cleared = (manual_idx < len(difficulties) - 1) and (highest_idx > manual_idx)
        if manual_cleared:
            self.logger.info(
                f"Manual target [{manual_name}] already cleared this season "
                f"(unlocked [{difficulties[highest_idx]}]); clearing all tickets"
            )
            fight_reserve = 0
            sweep_reserve = 0
            # 若玩家当天刚手打通高难且还有余票、当日高难扫荡已亮，优先直接扫荡高难
            if enable_sweep and not PRACTICE_ONLY and tickets > 0:
                swept_manual, tickets = _sweep_remaining(self, manual_idx, 0, initial_tickets=tickets)
                if swept_manual and tickets <= 0:
                    collect_accumulated_point_reward(self)
                    self.logger.info("Total Assault task finished")
                    return True
            pri, pos = auto_idx, None
        elif highest_idx <= auto_idx:
            # 开荒期：尚未打通自动通关难度，先不留票把低难度推通至 auto_idx；打通后的扫荡再遵守留票数
            self.logger.info(
                f"Opening push toward [{auto_name}] (highest unlocked [{difficulties[highest_idx]}]); "
                f"reserve={reserve_cfg} will apply after clear"
            )
            pri, pos = highest_idx, highest_pos
            fight_reserve = 0
            sweep_reserve = reserve_cfg
        else:
            # 高难门已开且目标高难未通关：严格按留票数保留票券给用户手打
            fight_reserve = reserve_cfg
            sweep_reserve = reserve_cfg
            if _available_tickets(tickets, fight_reserve) <= 0:
                self.logger.info(
                    f"Manual target [{manual_name}] not cleared yet; reserving tickets "
                    f"(cur={tickets}, reserve={reserve_cfg})"
                )
                collect_accumulated_point_reward(self)
                self.logger.info("Total Assault task finished")
                return True
            pri, pos = auto_idx, None
    else:
        pri, pos = detect_highest_unlocked_difficulty(self, auto_idx)
        if pri < 0:
            self.logger.warning("No unlocked Total Assault difficulty found")
            collect_accumulated_point_reward(self)
            return True

    max_sweepable = -1
    if auto_fight:
        res = fight_difficulty(self, pri, enter_pos=pos, practice=PRACTICE_ONLY, team_order=team_order)
        if res == "win":
            max_sweepable = pri
            # 自动向上逐档解锁，直到达到用户设定的自动通关难度 auto_idx
            while not PRACTICE_ONLY and pri < auto_idx and self.flag_run:
                tickets = get_tickets(self)
                if _available_tickets(tickets, fight_reserve) <= 0:
                    break
                pri += 1
                res = fight_difficulty(self, pri, enter_pos=None, practice=False, team_order=team_order)
                if res == "win":
                    max_sweepable = pri
                else:
                    if res == "lose":
                        give_up_current_fight(self)
                    break
        elif res == "lose" and not PRACTICE_ONLY:
            # 起始难度未通过：放弃残局并逐档降级，直到打通某一档或触达留票下限
            give_up_current_fight(self)
            while pri > 0 and self.flag_run:
                tickets = get_tickets(self)
                if _available_tickets(tickets, fight_reserve) <= 0:
                    break
                pri -= 1
                res = fight_difficulty(self, pri, enter_pos=None, practice=False, team_order=team_order)
                if res == "win":
                    max_sweepable = pri
                    break
                if res == "lose":
                    give_up_current_fight(self)
                else:
                    break
            if res == "lose" and pri == 0:
                self.logger.warning("Failed to clear even NORMAL difficulty")
        elif res == "lose" and PRACTICE_ONLY:
            give_up_current_fight(self)
    else:
        # 仅扫荡模式：尝试扫荡 <= auto_idx 的最高已解锁难度
        max_sweepable = pri

    if enable_sweep and not PRACTICE_ONLY and max_sweepable >= 0 and _available_tickets(tickets, sweep_reserve) > 0:
        _sweep_remaining(self, max_sweepable, sweep_reserve)

    collect_accumulated_point_reward(self)
    self.logger.info("Total Assault task finished")
    return True
