"""
总力战自动化（自动推到最高难度 + 复用 BAAS 原生 co_detect / 模板 / rgb_feature / swipe_search_target_str 体系）

分层结构：
  - Layer 2 状态识别与数据读取（只读）：_get_difficulties / get_season_state / get_tickets /
    detect_season_period / detect_rank_reward_window / has_unfinished_fight /
    _scan_unlocked_on_screen / is_formation_usable / is_sweep_available /
    is_reward_claimable / _is_battle_speed_button_flashing
  - Layer 3 页面导航（全由 picture.co_detect 驱动）：to_total_assault_menu / to_room_info /
    to_formation_edit / to_total_assault_info / to_reward_tab
  - Layer 4 原子业务动作：find_difficulty / detect_highest_unlocked_difficulty / enter_battle /
    wait_battle_result / give_up_current_fight / fight_difficulty / finish_existing_fight /
    sweep_difficulty / collect_accumulated_point_reward / collect_rank_reward
  - Layer 5 主流程编排与三段式跨赛季定时调度：implement

环境变量 BAAS_TA_PRACTICE_ONLY=1 时，本战以“模拟战”方式执行（不消耗挑战券、不自动爬梯/扫荡），用于零消耗联调。
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import math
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
# 未解锁灰色入场按钮（亮黄按钮叠加深灰锁定遮罩，CN/JP 实测约 R=99, G=100, B=64）
_LOCKED_BTN_RGB = (75, 130, 75, 130, 40, 95)

# 跨赛季三段式调度常量
_NEXT_SEASON_OPEN_HOUR = {
    "CN": 15,
    "JP": 15,
    "Global": 15,
}
_RANK_REWARD_SETTLE_BUFFER = timedelta(minutes=5)
_LAST_DAY_FALLBACK_OFFSET = timedelta(hours=20, minutes=5)
_CROSS_YEAR_THRESHOLD = timedelta(days=7)
_SAME_DAY_RETRY_DELTA = timedelta(hours=1)
_DEFAULT_TA_STATE = {
    "open": "",
    "start_time": -1,
    "end_time": -1,
    "rank_reward_claim_time": -1,
    "next_open_time": -1,
}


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


def get_tickets(self) -> tuple:
    """读取当前挑战券二元组 (cur, max_tickets)；3 次 OCR 采样取众数，允许补偿送票 cur > total（0 <= cur <= 30, 1 <= total <= 10），失败返回 (-1, -1)。"""
    if getattr(self, "ocr", None) is None:
        return (-1, -1)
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
                seen.append((cur, total))
    if seen:
        return Counter(seen).most_common(1)[0][0]
    self.logger.warning(f"Failed to recognize Total Assault tickets from OCR [{last_text}]")
    return (-1, -1)


def _ensure_aware_now(now=None) -> datetime:
    if now is None:
        return datetime.now().astimezone()
    if now.tzinfo is None:
        return now.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return now


def _get_server_timezone(server: str, local_tz=None):
    """返回区服界面显示时间对应的时区：CN -> UTC+8，JP -> UTC+9，Global -> 设备本地时区。"""
    if server == "CN":
        return timezone(timedelta(hours=8))
    if server == "JP":
        return timezone(timedelta(hours=9))
    return local_tz if local_tz is not None else datetime.now().astimezone().tzinfo


def _parse_month_day_time(text: str):
    m = re.search(r"(\d{1,2})\s*[/-]\s*(\d{1,2})\s+(\d{1,2})\s*:\s*(\d{2})", text or "")
    if not m:
        return None
    month, day, hour, minute = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    if not (1 <= month <= 12 and 1 <= day <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return (month, day, hour, minute)


def _parse_season_period(start_text: str, end_text: str, server: str, now=None):
    """解析菜单右上角起止时间 (start_text, end_text)，处理跨年并转为本地带时区 (start_dt, end_dt)。"""
    s_parts = _parse_month_day_time(start_text)
    e_parts = _parse_month_day_time(end_text)
    if s_parts is None or e_parts is None:
        return None

    now_aware = _ensure_aware_now(now)
    local_tz = now_aware.tzinfo
    server_tz = _get_server_timezone(server, local_tz)
    now_srv = now_aware.astimezone(server_tz)
    year = now_srv.year

    sm, sd, sh, smin = s_parts
    em, ed, eh, emin = e_parts

    def _safe_dt(y, m, d, hh, mm):
        try:
            return datetime(y, m, d, hh, mm, 0, tzinfo=server_tz)
        except ValueError:
            return None

    start_srv = _safe_dt(year, sm, sd, sh, smin)
    end_srv = _safe_dt(year, em, ed, eh, emin)
    if start_srv is None or end_srv is None:
        return None

    if end_srv < start_srv:
        if now_srv >= start_srv:
            end_srv = _safe_dt(year + 1, em, ed, eh, emin)
        else:
            start_srv = _safe_dt(year - 1, sm, sd, sh, smin)
        if start_srv is None or end_srv is None:
            return None

    if end_srv <= start_srv:
        return None

    return (start_srv.astimezone(local_tz), end_srv.astimezone(local_tz))


def detect_season_period(self):
    """在 total_assault_menu 上 OCR 菜单右上角起止时间（最多 3 次采样），返回 (start_dt, end_dt) 或 None。"""
    if getattr(self, "ocr", None) is None:
        return None
    server = _get_server(self)
    start_region = (1120, 82, 1265, 114)
    end_region = (1110, 110, 1265, 142)
    last_start, last_end = "", ""
    for attempt in range(3):
        if attempt > 0:
            time.sleep(0.4)
            self.update_screenshot_array()
        start_text = self.ocr.get_region_res(
            self,
            start_region,
            "en-us",
            "Total Assault Season Start",
            "0123456789/:~- ",
            filter_score=0.2,
        )
        end_text = self.ocr.get_region_res(
            self,
            end_region,
            "en-us",
            "Total Assault Season End",
            "0123456789/:~- ",
            filter_score=0.2,
        )
        last_start, last_end = start_text, end_text
        period = _parse_season_period(start_text, end_text, server)
        if period is not None:
            self.logger.info(
                f"Total Assault season period: {period[0].isoformat()} ~ {period[1].isoformat()} "
                f"(raw={start_text!r} / {end_text!r})"
            )
            return period
    self.logger.warning(
        f"Failed to recognize Total Assault season period from OCR [{last_start}] / [{last_end}]"
    )
    return None


def _parse_rank_reward_window(text: str, server: str, now=None):
    """解析排名奖励子页左下角领取窗口文本，返回 (claim_start_dt, (next_month, next_day) | None)。
    严格使用两位日期正则匹配右侧下赛季开启日，防止紧邻 CJK 汉字/韩文被误读成尾随数字；
    若右侧未公布日期则精确返回 next_md = None。
    """
    raw = text or ""
    m_start = re.search(r"(\d{1,2})\s*[/-]\s*(\d{1,2})\s+(\d{1,2})\s*:\s*(\d{2})", raw)
    if not m_start:
        return (None, None)

    cm, cd, ch, cmin = (
        int(m_start.group(1)),
        int(m_start.group(2)),
        int(m_start.group(3)),
        int(m_start.group(4)),
    )
    if not (1 <= cm <= 12 and 1 <= cd <= 31 and 0 <= ch <= 23 and 0 <= cmin <= 59):
        return (None, None)

    now_aware = _ensure_aware_now(now)
    local_tz = now_aware.tzinfo
    server_tz = _get_server_timezone(server, local_tz)
    now_srv = now_aware.astimezone(server_tz)

    candidates = []
    for y in (now_srv.year - 1, now_srv.year, now_srv.year + 1):
        try:
            candidates.append(datetime(y, cm, cd, ch, cmin, 0, tzinfo=server_tz))
        except ValueError:
            continue
    if not candidates:
        return (None, None)

    claim_srv = min(candidates, key=lambda dt: abs((dt - now_srv).total_seconds()))
    claim_start_dt = claim_srv.astimezone(local_tz)

    next_md = None
    tail = raw[m_start.end():]
    m_next = re.search(r"[~–—-]\s*(\d{2})\s*[/-]\s*(\d{2})", tail)
    if m_next:
        nm, nd = int(m_next.group(1)), int(m_next.group(2))
        if 1 <= nm <= 12 and 1 <= nd <= 31:
            try:
                datetime(2024, nm, nd)
                next_md = (nm, nd)
            except ValueError:
                next_md = None

    return (claim_start_dt, next_md)


def detect_rank_reward_window(self):
    """在排名奖励子页 OCR 领取窗口 (405, 578, 860, 616)（最多 3 次采样），返回 (claim_start_dt, next_md)。"""
    if getattr(self, "ocr", None) is None:
        return (None, None)
    server = _get_server(self)
    region = (405, 578, 860, 616)
    last_text = ""
    for attempt in range(3):
        if attempt > 0:
            time.sleep(0.4)
            self.update_screenshot_array()
        text = self.ocr.get_region_res(
            self,
            region,
            "en-us",
            "Total Assault Rank Reward Window",
            "0123456789/:~- ",
            filter_score=0.2,
        )
        last_text = text
        claim_start_dt, next_md = _parse_rank_reward_window(text, server)
        if claim_start_dt is not None:
            self.logger.info(
                f"Total Assault rank reward window: claim_start={claim_start_dt.isoformat()}, "
                f"next_md={next_md} (raw={text!r})"
            )
            return (claim_start_dt, next_md)
    self.logger.warning(f"Failed to recognize Total Assault rank reward window from OCR [{last_text}]")
    return (None, None)


def _is_last_season_day(end_dt, server: str, now=None) -> bool:
    """判定当前是否处于赛季最后一天：当且仅当区服时区下一次 04:00 日刷新 >= end_dt。"""
    if end_dt is None:
        return False
    now_aware = _ensure_aware_now(now)
    server_tz = _get_server_timezone(server, now_aware.tzinfo)
    now_srv = now_aware.astimezone(server_tz)
    end_srv = end_dt.astimezone(server_tz) if end_dt.tzinfo is not None else end_dt.replace(tzinfo=server_tz)
    next_reset = now_srv.replace(hour=4, minute=0, second=0, microsecond=0)
    if next_reset <= now_srv:
        next_reset += timedelta(days=1)
    return next_reset >= end_srv


def _resolve_next_season_open_dt(next_md, server: str, now=None):
    """将下赛季开启日 (month, day) 解析为本地带时区 datetime（区服 15:00 维护后）。
    - next_md 为 None 时返回 None（回退默认每日巡检 next_time = 0）。
    - 应用 7 天跨年阈值（now - dt > 7 days -> +1 年）与开服当日/延期维护 +1 小时短间隔重试。
    """
    if next_md is None:
        return None
    try:
        month, day = int(next_md[0]), int(next_md[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None

    now_aware = _ensure_aware_now(now)
    local_tz = now_aware.tzinfo
    server_tz = _get_server_timezone(server, local_tz)
    now_srv = now_aware.astimezone(server_tz)
    open_hour = _NEXT_SEASON_OPEN_HOUR.get(server, 15)

    def _make_dt(year):
        try:
            return datetime(year, month, day, open_hour, 0, 0, tzinfo=server_tz)
        except ValueError:
            return None

    cand = _make_dt(now_srv.year)
    if cand is None:
        cand = _make_dt(now_srv.year + 1)
        return cand.astimezone(local_tz) if cand is not None else None

    if cand <= now_srv:
        if (now_srv - cand) > _CROSS_YEAR_THRESHOLD:
            next_year_cand = _make_dt(now_srv.year + 1)
            return next_year_cand.astimezone(local_tz) if next_year_cand is not None else None
        return (now_aware + _SAME_DAY_RETRY_DELTA).astimezone(local_tz)

    prev_year_cand = _make_dt(now_srv.year - 1)
    if prev_year_cand is not None and timedelta(0) <= (now_srv - prev_year_cand) <= _CROSS_YEAR_THRESHOLD:
        return (now_aware + _SAME_DAY_RETRY_DELTA).astimezone(local_tz)

    return cand.astimezone(local_tz)


def _schedule_next_wakeup(self, target_dt, label: str, now=None) -> int:
    """将目标唤醒时刻转为秒数写入 self.next_time；target_dt 为 None 时保持 0 走默认每日调度。"""
    if target_dt is None:
        self.next_time = 0
        self.logger.info(f"Total Assault next wakeup [{label}]: default daily schedule (next_time=0)")
        return 0
    now_aware = _ensure_aware_now(now)
    target_aware = target_dt if target_dt.tzinfo is not None else target_dt.replace(tzinfo=now_aware.tzinfo)
    delta = max(60, math.ceil((target_aware - now_aware).total_seconds()))
    self.next_time = delta
    self.logger.info(
        f"Total Assault next wakeup [{label}]: {target_aware.astimezone(now_aware.tzinfo).isoformat()} "
        f"(next_time={delta}s)"
    )
    return delta


def _update_total_assault_state(self, **updates):
    """更新只读运行态字典 total_assault；存在 self.config_set 时同步持久化到 config.json。"""
    cfg = getattr(self, "config", None)
    raw = getattr(cfg, "total_assault", None) if cfg is not None else None
    data = dict(_DEFAULT_TA_STATE)
    if isinstance(raw, dict):
        data.update(raw)
    for k, v in updates.items():
        if k in _DEFAULT_TA_STATE:
            data[k] = v
    if cfg is not None:
        try:
            cfg.total_assault = data
        except Exception:
            pass
    cfg_set = getattr(self, "config_set", None)
    if cfg_set is not None and hasattr(cfg_set, "set"):
        try:
            cfg_set.set("total_assault", data)
        except Exception as e:
            self.logger.warning(f"Failed to persist total_assault state: {e}")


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


def _is_next_row_locked_on_screen(self, rows: list, best_idx: int, best_pos) -> bool:
    """检查当前屏幕 best_pos 正下方一档按钮是否完整落在列表可视边界内且呈灰锁暗态。"""
    if best_pos is None or best_idx < 0 or not rows:
        return False
    if getattr(self, "latest_img_array", None) is None:
        return False
    difficulties = _get_difficulties(self)
    if best_idx >= len(difficulties) - 1:
        return False
    # 仅当 best_idx 是当前屏幕最底部已解锁行时才检测下一行
    if best_idx != max(idx for idx, _ in rows):
        return False

    row_pitch = 134 if _get_server(self) in ("CN", "JP") else 110
    if len(rows) >= 2 and (rows[-1][0] - rows[-2][0] == 1):
        dy = int(rows[-1][1][1] - rows[-2][1][1])
        if 95 <= dy <= 150:
            row_pitch = dy

    cx, cy = int(best_pos[0]), int(best_pos[1])
    next_cy = cy + row_pitch

    # 严格边界校验：四个采样点必须全部落在列表可视区内部（绝不越过 y=595/585 底栏边界）
    search_area = _difficulty_search_area(self)
    y_min = search_area[1] + 5
    y_max = search_area[3] - 12
    x_min = search_area[0]
    x_max = min(1275, search_area[2] + 35)
    if next_cy - 22 < y_min or next_cy + 22 > y_max:
        return False
    if cx - 42 < x_min or cx + 42 > x_max:
        return False

    r0, r1, g0, g1, b0, b1 = _LOCKED_BTN_RGB
    probes = (
        (cx, next_cy - 22),
        (cx, next_cy + 22),
        (cx - 42, next_cy),
        (cx + 42, next_cy),
    )
    hits = sum(1 for px, py in probes if color.rgb_in_range(self, px, py, r0, r1, g0, g1, b0, b1))
    return hits >= 3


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
            if idx < maxx_idx:
                if idx > best_idx:
                    best_idx, best_pos = idx, center
                    progressed = True
                elif idx == best_idx:
                    # 滑动后同一最高已解锁行仍在屏内时，同步刷新其最新屏幕坐标
                    best_pos = center
        return rows, False, progressed

    rows, hit_max, _ = _update_from_screen()
    if hit_max:
        return best_idx, best_pos
    if best_idx >= 0 and _is_next_row_locked_on_screen(self, rows, best_idx, best_pos):
        self.logger.info(f"Next tier below index {best_idx} is visibly locked on screen; stop probing")
        return best_idx, best_pos

    # 若当前视野停在比 maxx_idx 更靠下的位置（或全未解锁），先向上滑回可见已解锁区域（最多 5 次覆盖从 LUNATIC 回到 NORMAL）
    if (not rows) or (min(r[0] for r in rows) > maxx_idx):
        for _ in range(5):
            self.swipe(950, 320, 950, 520, duration=0.8, post_sleep_time=0.8)
            self.update_screenshot_array()
            rows, hit_max, _ = _update_from_screen()
            if hit_max:
                return best_idx, best_pos
            if best_idx >= 0 and _is_next_row_locked_on_screen(self, rows, best_idx, best_pos):
                self.logger.info(f"Next tier below index {best_idx} is visibly locked on screen; stop probing")
                return best_idx, best_pos
            if rows and min(r[0] for r in rows) <= maxx_idx:
                break

    # 向下滑寻找更高的已解锁难度，一旦无新进展或下一档已可见灰锁立即停止（最多 5 次可覆盖至 LUNATIC）
    for _ in range(5):
        if best_idx >= maxx_idx:
            break
        prev_best = best_idx
        self.swipe(950, 520, 950, 320, duration=0.8, post_sleep_time=0.8)
        self.update_screenshot_array()
        rows, hit_max, progressed = _update_from_screen()
        if hit_max:
            return best_idx, best_pos
        if best_idx >= 0 and _is_next_row_locked_on_screen(self, rows, best_idx, best_pos):
            self.logger.info(f"Next tier below index {best_idx} is visibly locked on screen; stop probing")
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


def _claim_current_reward_tab(self, reward_kind: str, label: str) -> bool:
    """在已打开对应奖励子页的前提下检查并领取奖励（不关闭弹窗）；返回是否实际领取。"""
    if not is_reward_claimable(self):
        self.logger.info(f"{label}: not claimable, skip")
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

    self.logger.info(f"{label}: collected")
    return True


def _collect_single_reward(self, reward_kind: str, label: str) -> bool:
    """打开总力战信息弹窗并检查/领取单个奖励子页（'accumulated_point' 或 'rank'），完成后返回菜单。"""
    to_total_assault_menu(self, skip_first_screenshot=False)
    to_total_assault_info(self, skip_first_screenshot=True)
    to_reward_tab(self, reward_kind, skip_first_screenshot=True)
    claimed = _claim_current_reward_tab(self, reward_kind, label)
    to_total_assault_menu(self, skip_first_screenshot=True)
    return claimed


def _read_rank_reward_window_from_menu(self) -> tuple:
    """从总力战菜单打开排名奖励子页，只读 OCR 领取窗口后关闭回菜单，返回 (claim_start_dt, next_md)。"""
    to_total_assault_menu(self, skip_first_screenshot=False)
    to_total_assault_info(self, skip_first_screenshot=True)
    to_reward_tab(self, "rank", skip_first_screenshot=True)
    claim_start_dt, next_md = detect_rank_reward_window(self)
    to_total_assault_menu(self, skip_first_screenshot=True)
    return (claim_start_dt, next_md)


def collect_accumulated_point_reward(self) -> bool:
    """领取「累计排名积分奖励」（活跃赛季每天打完并且扫荡完后调用）。"""
    return _collect_single_reward(self, "accumulated_point", "Accumulated Point Reward")


def collect_rank_reward(self) -> bool:
    """领取「排名奖励」（总力战结束进入结算/休赛期时统一调用）。"""
    return _collect_single_reward(self, "rank", "Rank Reward")


# ========================================================================
# Layer 5: 主流程编排与三段式跨赛季定时调度层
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

_UNFINISHED_ACTION_ALIASES = {
    "pause": "pause",
    "暂停任务": "pause",
    "暂停": "pause",
    "skip": "pause",
    "cancel": "cancel",
    "取消当前战斗并继续": "cancel",
    "取消": "cancel",
    "give_up": "cancel",
}


def _get_mode(self) -> str:
    """读取并归一化总力战模式：'manual_only'（默认纯手动）/ 'auto'（全自动）/ 'manual_high'（高难手动）。"""
    raw = str(getattr(self.config, "totalForceFightMode", "manual_only") or "manual_only").strip()
    mode = _MODE_ALIASES.get(raw) or _MODE_ALIASES.get(raw.lower())
    if mode is None:
        self.logger.warning(f"Unknown Total Assault mode [{raw}], fallback to [manual_only]")
        return "manual_only"
    return mode


def _get_unfinished_action(self) -> str:
    """读取并归一化未完成残局处理策略：'pause'（默认暂停/跳过本次任务）或 'cancel'（放弃残局并继续）。"""
    raw = str(getattr(self.config, "totalForceFightUnfinishedAction", "pause") or "pause").strip()
    action = _UNFINISHED_ACTION_ALIASES.get(raw) or _UNFINISHED_ACTION_ALIASES.get(raw.lower())
    if action is None:
        self.logger.warning(f"Unknown totalForceFightUnfinishedAction [{raw}], fallback to [pause]")
        return "pause"
    return action


def _get_bool_config(self, key: str, default: bool = True) -> bool:
    val = getattr(self.config, key, default)
    return default if val is None else bool(val)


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
            tickets, _ = get_tickets(self)
        budget = _available_tickets(tickets, reserve)
        if budget <= 0:
            return did_sweep, tickets
        sweep_res = sweep_difficulty(self, level_idx, budget)
        if sweep_res != "ok":
            return did_sweep, tickets
        did_sweep = True
    latest_tickets, _ = get_tickets(self)
    return did_sweep, latest_tickets


def _finish_active_season(
    self,
    period,
    collect_accumulated_reward: bool,
    collect_season_reward: bool,
    now=None,
):
    """活跃赛季收尾：按开关领取累计排名积分奖励，并根据是否处于赛季最后一天设置 next_time。"""
    if collect_accumulated_reward:
        collect_accumulated_point_reward(self)
    else:
        self.logger.info("Total Assault accumulated point reward collection disabled; skipping")

    server = _get_server(self)
    now_aware = _ensure_aware_now(now)
    end_dt = period[1] if period is not None else None
    if end_dt is None or not _is_last_season_day(end_dt, server, now=now_aware):
        _schedule_next_wakeup(self, None, "active_regular_day", now=now_aware)
        return

    self.logger.info(
        f"Total Assault is on its last season day (end={end_dt.isoformat()}); "
        "reading rank reward window for post-season handoff"
    )
    claim_start_dt, next_md = _read_rank_reward_window_from_menu(self)
    state_updates = {}
    if claim_start_dt is not None:
        state_updates["rank_reward_claim_time"] = int(claim_start_dt.timestamp())

    if collect_season_reward:
        if claim_start_dt is not None:
            target_dt = claim_start_dt + _RANK_REWARD_SETTLE_BUFFER
            label = "active_last_day_to_rank_reward"
        else:
            target_dt = end_dt + _LAST_DAY_FALLBACK_OFFSET
            label = "active_last_day_to_rank_reward_fallback"
        if state_updates:
            _update_total_assault_state(self, **state_updates)
        _schedule_next_wakeup(self, target_dt, label, now=now_aware)
        return

    next_open_dt = _resolve_next_season_open_dt(next_md, server, now=now_aware)
    state_updates["next_open_time"] = int(next_open_dt.timestamp()) if next_open_dt is not None else -1
    _update_total_assault_state(self, **state_updates)
    _schedule_next_wakeup(
        self,
        next_open_dt,
        "active_last_day_to_next_season" if next_open_dt is not None else "active_last_day_next_unknown",
        now=now_aware,
    )


def _handle_off_season(self, collect_season_reward: bool, now=None) -> bool:
    """休赛期统一处理：单次打开排名奖励子页完成窗口 OCR、结算期等待保护、赛季奖励领取与下赛季唤醒计算。"""
    server = _get_server(self)
    now_aware = _ensure_aware_now(now)
    _update_total_assault_state(self, open="off_season")

    to_total_assault_info(self, skip_first_screenshot=True)
    to_reward_tab(self, "rank", skip_first_screenshot=True)
    claim_start_dt, next_md = detect_rank_reward_window(self)

    state_updates = {"open": "off_season"}
    if claim_start_dt is not None:
        state_updates["rank_reward_claim_time"] = int(claim_start_dt.timestamp())

    # 仍在结算期（03:59 ~ 23:59）：启用赛季排名奖励时绝不把灰态误判为已领，直接推迟至领取开始 + 5 分钟
    if collect_season_reward and claim_start_dt is not None and now_aware < claim_start_dt:
        self.logger.info(
            f"Total Assault rank reward is still settling until {claim_start_dt.isoformat()}; "
            "deferring claim without treating grey button as claimed"
        )
        to_total_assault_menu(self, skip_first_screenshot=True)
        _update_total_assault_state(self, **state_updates)
        _schedule_next_wakeup(
            self,
            claim_start_dt + _RANK_REWARD_SETTLE_BUFFER,
            "off_season_settling",
            now=now_aware,
        )
        return True

    if collect_season_reward:
        _claim_current_reward_tab(self, "rank", "Rank Reward")
    else:
        self.logger.info("Total Assault season rank reward collection disabled; skipping claim")

    to_total_assault_menu(self, skip_first_screenshot=True)

    next_open_dt = _resolve_next_season_open_dt(next_md, server, now=now_aware)
    state_updates["next_open_time"] = int(next_open_dt.timestamp()) if next_open_dt is not None else -1
    _update_total_assault_state(self, **state_updates)
    _schedule_next_wakeup(
        self,
        next_open_dt,
        "off_season_next_season" if next_open_dt is not None else "off_season_next_unknown",
        now=now_aware,
    )
    return True


def implement(self) -> bool:
    self.next_time = 0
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
    unfinished_action = _get_unfinished_action(self)
    collect_accumulated_reward = _get_bool_config(self, "totalForceFightCollectAccumulatedReward", True)
    collect_season_reward = _get_bool_config(self, "totalForceFightCollectSeasonReward", True)
    auto_fight = _get_bool_config(self, "totalForceFightAutoFight", True)
    enable_sweep = _get_bool_config(self, "totalForceFightEnableSweep", True)
    team_order = _get_team_order(self)

    self.logger.info(
        f"Total Assault start [{_get_server(self)}] mode={mode}, auto_diff={auto_name}, "
        f"manual_diff={manual_name}, reserve={reserve_cfg}, unfinished={unfinished_action}, "
        f"acc_reward={collect_accumulated_reward}, season_reward={collect_season_reward}, "
        f"team_order={team_order}, auto_fight={auto_fight}, sweep={enable_sweep}"
        + (", PRACTICE_ONLY" if PRACTICE_ONLY else "")
    )

    self.to_main_page()
    to_total_assault_menu(self, skip_first_screenshot=True)

    if get_season_state(self) == "off_season":
        self.logger.info("Total Assault has ended (off-season); handling rank reward and next season schedule")
        return _handle_off_season(self, collect_season_reward=collect_season_reward)

    period = detect_season_period(self)
    state_updates = {"open": "open"}
    if period is not None:
        state_updates["start_time"] = int(period[0].timestamp())
        state_updates["end_time"] = int(period[1].timestamp())
    _update_total_assault_state(self, **state_updates)

    if mode == "manual_only":
        self.logger.info("Total Assault mode is manual_only; skip battles/sweeps and finish active season")
        _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
        return True

    tickets, max_tickets = get_tickets(self)
    if tickets < 0:
        self.logger.warning("Aborting Total Assault without spending tickets due to OCR failure")
        return True
    self.logger.info(f"Total Assault tickets: {tickets}/{max_tickets}")

    effective_mode = mode
    if effective_mode == "manual_high" and manual_idx <= auto_idx:
        self.logger.info(
            f"manual_high target [{manual_name}] <= auto difficulty [{auto_name}]; running as full-auto clear"
        )
        effective_mode = "auto"

    if has_unfinished_fight(self):
        if unfinished_action == "pause":
            self.logger.warning(
                f"Unfinished Total Assault fight detected in {mode} mode (unfinished_action=pause); "
                "skipping this Total Assault run without entering or forfeiting the ongoing fight"
            )
            _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
            return True
        self.logger.info(
            f"Unfinished Total Assault fight detected in {mode} mode (unfinished_action=cancel); "
            "giving up current fight and continuing"
        )
        give_up_current_fight(self)
        tickets, max_tickets = get_tickets(self)
        if tickets < 0:
            self.logger.warning(
                "Aborting Total Assault after cancelling unfinished fight due to ticket OCR failure"
            )
            return True
        self.logger.info(f"Total Assault tickets after cancel: {tickets}/{max_tickets}")

    if tickets == 0:
        _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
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
            _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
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
                    _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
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
                    f"(cur={tickets}/{max_tickets}, reserve={reserve_cfg})"
                )
                _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
                self.logger.info("Total Assault task finished")
                return True
            pri, pos = auto_idx, None
    else:
        pri, pos = detect_highest_unlocked_difficulty(self, auto_idx)
        if pri < 0:
            self.logger.warning("No unlocked Total Assault difficulty found")
            _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
            return True

    max_sweepable = -1
    if auto_fight:
        res = fight_difficulty(self, pri, enter_pos=pos, practice=PRACTICE_ONLY, team_order=team_order)
        if res == "win":
            max_sweepable = pri
            # 自动向上逐档解锁，直到达到用户设定的自动通关难度 auto_idx
            while not PRACTICE_ONLY and pri < auto_idx and self.flag_run:
                tickets, max_tickets = get_tickets(self)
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
                tickets, max_tickets = get_tickets(self)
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

    _finish_active_season(self, period, collect_accumulated_reward, collect_season_reward)
    self.logger.info("Total Assault task finished")
    return True
