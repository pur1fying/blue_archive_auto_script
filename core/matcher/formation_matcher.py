"""Stateless L1 frame reader for Quick Formation (4+2), FRR (6+4), and Start Skills.

Pure readers over a single BGR frame (no clicks, no device I/O, no OCR by default,
zero ``gui.*`` imports, zero ``time.sleep``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Sequence

import cv2
import numpy as np

from core.matcher.catalog import IconCatalog, MatcherBank, get_matcher_bank, server_bucket
from core.matcher.engine import MatchResult, is_dimmed_student_card
from core.matcher.mask_standards import ensure_720p
from core.matcher.scroll_locator import (
    LocatedSlot,
    locate_scrollable_slots,
    make_effective_mask,
)

FormationMode = Literal["qf", "frr"]
SourceTab = Literal["MY_STUDENTS", "ASSISTANT", "NONE", "UNCERTAIN"]

# Common modal coordinates (canonical 1280x720, identical across CN/JP/Global).
MODAL_CLOSE_XY = (1242, 87)
MODAL_CONFIRM_XY = (1170, 598)
NOTICE_CONFIRM_XY = (760, 505)
# Track spans x=1244..1251; center x=1248 with [-5, +4] jitter relies on L2 retries.
SCROLLBAR_X = 1248
SCROLLBAR_TRACK_X1 = 1245
SCROLLBAR_TRACK_X2 = 1251
SCROLLBAR_TRACK_TOP_QF_Y = 200
SCROLLBAR_TRACK_TOP_FRR_Y = 243
SCROLLBAR_TRACK_BOTTOM_Y = 513
SCROLLBAR_MAX_CLICK_Y = 513
SCROLLBAR_RIPPLE_MAX_GAP_PX = 12

# Inner portrait viewport bounds (exclusive bottom y=514 excludes modal border chrome).
VIEWPORT_X1 = 568
VIEWPORT_X2 = 1244
VIEWPORT_Y1_QF = 200
VIEWPORT_Y1_FRR = 243
VIEWPORT_Y2 = 514

# Top My Students / Assistant switcher bar (FRR and Raid/JFD QF).
TOP_SOURCE_BAR_Y1 = 138
TOP_SOURCE_BAR_Y2 = 178
MY_STUDENTS_TAB_XY = (740, 158)
ASSISTANT_TAB_XY = (1080, 158)

# Filter popup coordinates (pixel-identical on CN & Global).
FILTER_TAB_XY = (145, 155)
FILTER_RESET_XY = (1110, 162)
FILTER_CANCEL_XY = (512, 592)
FILTER_CONFIRM_XY = (764, 592)

# Left-side student detail panel chrome, portrait, and dual-form toggle button.
LEFT_PANEL_HEADER_BBOX = (40, 132, 540, 160)
LEFT_PANEL_PORTRAIT_BBOX = (43, 203, 139, 285)
LEFT_PANEL_STYLE_BTN_XY = (526, 212)
LEFT_PANEL_STYLE_BTN_BBOX = (502, 182, 550, 248)
LEFT_PANEL_STYLE_DIGIT_BBOX = (504, 218, 548, 244)
LEFT_PANEL_ROLE_ICON_BBOX = (165, 260, 210, 296)

# Start Skill popup coordinates (pixel-identical on CN & Global).
START_SKILL_CARD_W = 126
START_SKILL_CARD_PITCH = 135
START_SKILL_CARD_Y1 = 162
START_SKILL_CARD_Y2 = 364
START_SKILL_VISIBLE_X1 = 210
START_SKILL_VISIBLE_X2 = 1062
START_SKILL_TRAY_X0 = 278
START_SKILL_TRAY_PITCH = 89
START_SKILL_TRAY_HALF_W = 41
START_SKILL_TRAY_Y1 = 432
START_SKILL_TRAY_Y2 = 509
START_SKILL_CANCEL_XY = (516, 588)
START_SKILL_CONFIRM_XY = (764, 588)
START_SKILL_CLOSE_XY = (1040, 91)
START_SKILL_SWIPE_LEFT_TO_RIGHT = (280, 260, 960, 260)
START_SKILL_SWIPE_RIGHT_TO_LEFT = (960, 260, 280, 260)

# Default-view assistant locator confidence gates.
DEFAULT_ASSIST_MIN_ANCHOR_CORR = 0.35
DEFAULT_ASSIST_MIN_PEAK_SHARPNESS = 0.06
DEFAULT_ASSIST_WEAK_CORR = 0.45
DEFAULT_ASSIST_WEAK_SHARPNESS = 0.12

# Exact 5-server BAAS formation_edit1..4 squad tab sample rows (x=121 and x=9).
_FORMATION_EDIT_TAB_YS = (201, 285, 357, 432)


@dataclass(frozen=True)
class ToolbarGeometry:
    """Server- and mode-specific toolbar geometry on 1280x720."""

    mode: FormationMode
    is_cn: bool
    bar_y1: int
    bar_y2: int
    bar_cy: int
    striker_xy: tuple[int, int]
    special_xy: tuple[int, int]
    funnel_x1: int
    funnel_x2: int
    filter_btn_xy: tuple[int, int]
    sort_arrow_x1: int
    sort_arrow_x2: int
    sort_btn_xy: tuple[int, int]
    compact_x1: int
    compact_x2: int
    compact_btn_xy: tuple[int, int]
    viewport_rect: tuple[int, int, int, int]
    sb_up_xy: tuple[int, int]
    sb_down_xy: tuple[int, int]
    start_skill_btn_xy: tuple[int, int]
    has_assistant_bar: bool = False
    grid_mode: FormationMode = "qf"


@dataclass(frozen=True)
class ScrollbarState:
    """Right-side Unity ScrollRect vertical scrollbar thumb geometry."""

    has_scrollbar: bool
    track_y1: int
    track_y2: int
    thumb_y1: int | None
    thumb_y2: int | None
    at_top: bool
    at_bottom: bool
    progress: float
    uncertain: bool = False


def get_toolbar_geometry(
    mode: FormationMode,
    server: str | None = "CN",
    *,
    has_assistant_bar: bool | None = None,
) -> ToolbarGeometry:
    """Return calibrated toolbar and scrollbar geometry for ``mode`` and ``server``."""
    if mode not in ("qf", "frr"):
        raise ValueError(f"Unsupported formation mode: {mode!r}")

    is_cn = server_bucket(server) == "CN"
    assist = (mode == "frr") if has_assistant_bar is None else bool(has_assistant_bar)
    grid_mode: FormationMode = "frr" if assist else "qf"
    if assist:
        y1, y2, cy, vp_y1, sb_up_y = 193, 225, 209, VIEWPORT_Y1_FRR, 251
    else:
        y1, y2, cy, vp_y1, sb_up_y = 143, 175, 159, VIEWPORT_Y1_QF, 208
    ss_btn = (710, 598) if mode == "qf" else (1024, 598)

    # CN omits the inline search button, shifting filter/sort/compact slightly left.
    if is_cn:
        fx1, fx2, filter_x, sx1, sx2, sort_x, cx1, cx2, cmp_x = 822, 856, 940, 1130, 1152, 1126, 1198, 1230, 1214
    else:
        fx1, fx2, filter_x, sx1, sx2, sort_x, cx1, cx2, cmp_x = 867, 901, 990, 1160, 1185, 1154, 1210, 1242, 1226

    return ToolbarGeometry(
        mode=mode, is_cn=is_cn, bar_y1=y1, bar_y2=y2, bar_cy=cy,
        striker_xy=(630, cy), special_xy=(754, cy),
        funnel_x1=fx1, funnel_x2=fx2, filter_btn_xy=(filter_x, cy),
        sort_arrow_x1=sx1, sort_arrow_x2=sx2, sort_btn_xy=(sort_x, cy),
        compact_x1=cx1, compact_x2=cx2, compact_btn_xy=(cmp_x, cy),
        viewport_rect=(VIEWPORT_X1, vp_y1, VIEWPORT_X2, VIEWPORT_Y2),
        sb_up_xy=(SCROLLBAR_X, sb_up_y), sb_down_xy=(SCROLLBAR_X, 505),
        start_skill_btn_xy=ss_btn, has_assistant_bar=assist, grid_mode=grid_mode,
    )


@dataclass
class ToolbarState:
    """Read-only snapshot of formation modal top controls."""

    active_tab: Literal["STRIKER", "SPECIAL", "UNKNOWN"]
    filter_active: bool
    sort_descending: bool
    is_compact: bool
    funnel_blue_px: int = 0
    sort_arrow_delta: int = 0
    compact_mid_ratio: float = 0.0
    source_tab: SourceTab = "NONE"
    has_assistant_bar: bool = False


@dataclass
class FormationSlotState:
    """Pure-image recognition and UI-badge state for one candidate or bottom slot."""

    slot_id: str
    bbox: tuple[int, int, int, int]
    center: tuple[int, int]
    squad_type: Literal["Main", "Support"] | None
    student_uid: str | None
    canonical_uid: str | None
    ambiguous_aliases: list[str] = field(default_factory=list)
    status: Literal["MATCH", "UNKNOWN", "EMPTY", "DIMMED"] = "UNKNOWN"
    score1: float = 0.0
    margin: float = 0.0
    is_selected: bool = False
    is_dimmed: bool = False
    is_leader: bool = False
    has_other_squad_badge: bool = False
    is_clipped: bool = False
    brightness_ratio: float = 1.0
    has_style_badge: bool = False
    level: int | None = None  # Populated only when caller opts into level OCR.
    is_assistant: bool = False
    visible_bbox: tuple[int, int, int, int] | None = None
    click_center: tuple[int, int] | None = None
    badge_visible: bool = True
    dimmed_uncertain: bool = False
    has_duplicate_banner: bool = False
    locator_confident: bool = True
    occupied: bool = False
    mask_coverage: float = 1.0
    col_index: int | None = None
    is_preset_or_guest: bool = False


@dataclass
class BottomBarState:
    """Parsed bottom squad bar for QF (4+2) or FRR (6+4)."""

    mode: FormationMode
    strikers: list[FormationSlotState]
    specials: list[FormationSlotState]

    def ordered_non_empty(self) -> list[FormationSlotState]:
        """Return filled slots in canonical Start Skill order (STRIKER then SPECIAL)."""
        return [s for s in (*self.strikers, *self.specials) if s.occupied or s.status != "EMPTY"]


@dataclass
class StartSkillCardState:
    """One visible card inside the Start Skill popup."""

    slot_index: int
    slot_id: str
    student_uid: str | None
    bbox: tuple[int, int, int, int]
    center: tuple[int, int]
    is_selected: bool
    yellow_px: int = 0
    blue_px: int = 0
    selection_tier: Literal["NONE", "PRIMARY", "RESERVE"] = "NONE"


@dataclass
class StartSkillTrayState:
    """Ordered bottom Selected Skill Cards tray state (1..capacity)."""

    capacity: int | None
    slot_ids: list[str | None]
    student_uids: list[str | None]
    confident: bool
    scores: list[float]


def _bbox_center(bbox: tuple[int, int, int, int]) -> tuple[int, int]:
    return (bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2


def _sky_button_ratio(roi: np.ndarray) -> float:
    b = roi[:, :, 0].astype(np.int16)
    r = roi[:, :, 2].astype(np.int16)
    return float(((b > 180) & ((b - r) > 60)).mean())


def _squad_tab_ratios(frame_720: np.ndarray, bar_y1: int, bar_y2: int) -> tuple[float, float]:
    str_roi = frame_720[bar_y1 + 4:bar_y2 - 4, 580:680]
    spc_roi = frame_720[bar_y1 + 4:bar_y2 - 4, 700:800]
    str_red = float(((str_roi[:, :, 2].astype(np.int16) - str_roi[:, :, 0].astype(np.int16)) > 100).mean())
    spc_blue = float(((spc_roi[:, :, 0].astype(np.int16) - spc_roi[:, :, 2].astype(np.int16)) > 100).mean())
    return str_red, spc_blue


def _has_active_squad_tab_pill(frame_720: np.ndarray, bar_y1: int, bar_y2: int) -> bool:
    str_red, spc_blue = _squad_tab_ratios(frame_720, bar_y1, bar_y2)
    return str_red > 0.35 or spc_blue > 0.35


def read_top_source_tab(frame: np.ndarray) -> SourceTab:
    """Detect active tab or uncertain transition state in the top source switcher bar."""
    f = ensure_720p(frame)

    def _tab_ratios(roi: np.ndarray) -> tuple[float, float]:
        b, g, r = (roi[:, :, i].astype(np.int16) for i in range(3))
        white = float(((b > 200) & (g > 200) & (r > 195) & (np.abs(b - r) < 28)).mean())
        sky = float(((b > 200) & ((b - r) > 40) & (r > 120)).mean())
        return white, sky

    lw, ls = _tab_ratios(f[145:175, 620:880])
    rw, rs = _tab_ratios(f[145:175, 950:1220])
    if lw > 0.45 and rs > 0.45:
        return "MY_STUDENTS"
    if ls > 0.45 and rw > 0.45:
        return "ASSISTANT"
    if (ls > 0.20 and rs > 0.20) or (lw > 0.25 and rs > 0.20) or (ls > 0.20 and rw > 0.25):
        return "UNCERTAIN"
    return "NONE"


def detect_has_assistant_bar(frame: np.ndarray, mode: FormationMode) -> bool:
    """Return True when the modal includes the top My Students / Assistant switcher bar."""
    return mode == "frr" or read_top_source_tab(frame) in ("MY_STUDENTS", "ASSISTANT")


def is_transition_or_blank_frame(frame: np.ndarray) -> bool:
    """Return True when ``frame`` is blank, near-black, near-uniform, or heavily dimmed."""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or min(frame.shape[:2]) <= 0 or frame.shape[2] < 3:
        return True
    gray = cv2.cvtColor(ensure_720p(frame), cv2.COLOR_BGR2GRAY)
    mean_v = float(gray.mean())
    return mean_v < 22.0 or float(gray.std()) < 10.0 or (mean_v < 65.0 and float(np.percentile(gray, 95)) < 110.0)


def is_formation_screen(
    frame: np.ndarray,
    mode: FormationMode | str | None = None,
    server: str | None = None,
) -> bool:
    """Return True when ``frame`` shows an active unobstructed QF or FRR formation modal.

    Strictly separates QF (blue SPECIAL bar, ``R-B <= -80``) from FRR (red STRIKER bar,
    ``R-B >= +60``) while rejecting blank/transition frames and overlaying popups.
    """
    del server
    if is_transition_or_blank_frame(frame):
        return False
    f = ensure_720p(frame)
    if is_start_skill_popup_open(f) or is_filter_popup_open(f):
        return False
    if float(cv2.cvtColor(f[66:106, 1140:1215], cv2.COLOR_BGR2GRAY).mean()) < 200.0:
        return False
    x_dark_frac = float((cv2.cvtColor(f[72:102, 1226:1258], cv2.COLOR_BGR2GRAY) < 120).mean())
    if not (0.04 <= x_dark_frac <= 0.45):
        return False
    if _sky_button_ratio(f[572:624, 1095:1245]) < 0.45:
        return False

    strip = f[551:554, 450:510]
    rb_diff = float(strip[:, :, 2].astype(np.float32).mean() - strip[:, :, 0].astype(np.float32).mean())
    is_frr_bar, is_qf_bar = rb_diff >= 60.0, rb_diff <= -80.0
    if not (is_frr_bar or is_qf_bar):
        return False
    if mode == "frr":
        return is_frr_bar and _has_active_squad_tab_pill(f, 193, 225)
    if mode == "qf":
        return is_qf_bar and (_has_active_squad_tab_pill(f, 143, 175) or _has_active_squad_tab_pill(f, 193, 225))
    if is_frr_bar:
        return _has_active_squad_tab_pill(f, 193, 225)
    return _has_active_squad_tab_pill(f, 143, 175) or _has_active_squad_tab_pill(f, 193, 225)


def _matches_formation_edit_tabs(frame_720: np.ndarray) -> bool:
    """Return True when ``frame_720`` matches BAAS ``formation_edit1..4`` RGB features."""
    def _is_navy(p: np.ndarray) -> bool:
        b, g, r = int(p[0]), int(p[1]), int(p[2])
        return 34 <= r <= 54 and 59 <= g <= 79 and 89 <= b <= 109

    def _is_white(p: np.ndarray) -> bool:
        return all(235 <= int(c) <= 255 for c in p[:3])

    for active_idx in range(len(_FORMATION_EDIT_TAB_YS)):
        if all(
            (_is_navy if row_idx == active_idx else _is_white)(frame_720[y, 121])
            and (_is_navy if row_idx == active_idx else _is_white)(frame_720[y, 9])
            for row_idx, y in enumerate(_FORMATION_EDIT_TAB_YS)
        ):
            return True
    return False


def _modal_header_neutral_ratio(frame_720: np.ndarray) -> float:
    hdr = frame_720[75:110, 200:1080]
    min_ch = hdr.min(axis=2).astype(np.int16)
    max_ch = hdr.max(axis=2).astype(np.int16)
    return float(((min_ch > 150) & ((max_ch - min_ch) < 30)).mean())


def has_modal_header_chrome(frame: np.ndarray) -> bool:
    """Return True when ``frame`` shows a neutral modal/presets header band (even at 80% brightness)."""
    return (not is_transition_or_blank_frame(frame)) and _modal_header_neutral_ratio(ensure_720p(frame)) > 0.45


def is_outer_formation_screen(
    frame: np.ndarray,
    mode: FormationMode | str | None = None,
    server: str | None = None,
) -> bool:
    """Return True when ``frame`` positively shows an unobstructed outer squad/formation menu."""
    if is_transition_or_blank_frame(frame):
        return False
    f = ensure_720p(frame)
    if is_start_skill_popup_open(f) or is_filter_popup_open(f) or is_formation_screen(f, None, server):
        return False

    modal_hdr_ratio = _modal_header_neutral_ratio(f)
    if modal_hdr_ratio > 0.45 or _sky_button_ratio(f[565:630, 1100:1240]) > 0.15:
        return False

    yel = f[620:685, 1100:1240]
    yellow_ratio = float(((yel[:, :, 2] > 210) & (yel[:, :, 1] > 190) & (yel[:, :, 0] < 100)).mean())
    yellow_outer_ok = (
        yellow_ratio >= 0.55
        and modal_hdr_ratio < 0.25
        and _sky_button_ratio(f[620:685, 680:920]) < 0.30
    )
    return yellow_outer_ok if mode == "frr" else (_matches_formation_edit_tabs(f) or yellow_outer_ok)


def _bridge_1d_gaps(mask: np.ndarray, max_gap: int) -> np.ndarray:
    """Bridge short False gaps (e.g. click-ripple highlights) inside a 1D boolean mask."""
    out = mask.copy()
    n, i = len(out), 0
    while i < n:
        if not out[i]:
            i += 1
            continue
        j = i + 1
        while j < n and out[j]:
            j += 1
        k = j
        while k < n and not out[k] and (k - j) <= max_gap:
            k += 1
        if k < n and out[k]:
            out[j:k] = True
        i = k
    return out


def read_scrollbar_state(
    frame: np.ndarray,
    mode: FormationMode,
    server: str | None = "CN",
    *,
    has_assistant_bar: bool | None = None,
) -> ScrollbarState:
    """Read vertical scrollbar thumb position, boundary flags, and certainty."""
    del server
    f = ensure_720p(frame)
    assist = detect_has_assistant_bar(f, mode) if has_assistant_bar is None else bool(has_assistant_bar)
    track_y1 = SCROLLBAR_TRACK_TOP_FRR_Y if assist else SCROLLBAR_TRACK_TOP_QF_Y
    track_y2 = SCROLLBAR_TRACK_BOTTOM_Y
    track_h = max(1, track_y2 - track_y1 + 1)

    strip = cv2.cvtColor(f[track_y1:track_y2 + 1, SCROLLBAR_TRACK_X1:SCROLLBAR_TRACK_X2], cv2.COLOR_BGR2GRAY).mean(axis=1)
    bg = float(np.percentile(strip, 85))
    if bg < 165.0:
        return ScrollbarState(False, track_y1, track_y2, None, None, False, False, 0.0, uncertain=True)

    dark = _bridge_1d_gaps(strip < (bg - 25.0), SCROLLBAR_RIPPLE_MAX_GAP_PX)
    padded = np.concatenate(([False], dark, [False]))
    starts = np.where(~padded[:-1] & padded[1:])[0]
    ends = np.where(padded[:-1] & ~padded[1:])[0]
    runs = list(zip(starts.tolist(), ends.tolist()))
    if not runs:
        return ScrollbarState(False, track_y1, track_y2, None, None, True, True, 0.0, uncertain=False)

    best_start, best_end = max(runs, key=lambda r: r[1] - r[0])
    thumb_y1, thumb_y2 = track_y1 + best_start, track_y1 + best_end - 1
    run_len = best_end - best_start
    sig_runs = [r for r in runs if (r[1] - r[0]) >= 6]
    if len(sig_runs) > 1 or run_len < 6 or run_len > 0.85 * track_h:
        return ScrollbarState(True, track_y1, track_y2, thumb_y1, thumb_y2, False, False, 0.0, uncertain=True)

    travel = max(1, track_h - max(1, thumb_y2 - thumb_y1 + 1))
    return ScrollbarState(
        has_scrollbar=True, track_y1=track_y1, track_y2=track_y2,
        thumb_y1=thumb_y1, thumb_y2=thumb_y2,
        at_top=thumb_y1 <= track_y1 + 3,
        at_bottom=thumb_y2 >= SCROLLBAR_TRACK_BOTTOM_Y - 2,
        progress=float(np.clip((thumb_y1 - track_y1) / travel, 0.0, 1.0)),
        uncertain=False,
    )


def read_toolbar_state(
    frame: np.ndarray,
    mode: FormationMode,
    server: str | None = "CN",
    *,
    has_assistant_bar: bool | None = None,
) -> ToolbarState:
    """Read active tab, dirty-filter funnel, sort direction, and compact toggle."""
    f = ensure_720p(frame)
    source_tab = read_top_source_tab(f)
    assist = (source_tab in ("MY_STUDENTS", "ASSISTANT") or mode == "frr") if has_assistant_bar is None else bool(has_assistant_bar)
    geom = get_toolbar_geometry(mode, server, has_assistant_bar=assist)
    y1, y2 = geom.bar_y1, geom.bar_y2

    str_red, spc_blue = _squad_tab_ratios(f, y1, y2)
    if str_red > 0.35 and str_red >= spc_blue:
        active_tab: Literal["STRIKER", "SPECIAL", "UNKNOWN"] = "STRIKER"
    elif spc_blue > 0.35:
        active_tab = "SPECIAL"
    else:
        active_tab = "UNKNOWN"

    f_roi = f[y1 + 2:y2 - 2, geom.funnel_x1:geom.funnel_x2]
    funnel_blue_px = int(((f_roi[:, :, 0].astype(np.int16) - f_roi[:, :, 2].astype(np.int16)) > 80).sum())

    sys_y, _ = np.where(cv2.cvtColor(f[y1:y2, geom.sort_arrow_x1:geom.sort_arrow_x2], cv2.COLOR_BGR2GRAY) < 140)
    if len(sys_y):
        ym = (int(sys_y.min()) + int(sys_y.max())) / 2.0
        delta = int((sys_y > ym).sum()) - int((sys_y < ym).sum())
    else:
        delta = 0

    c_bw = cv2.cvtColor(f[y1:y2, geom.compact_x1:geom.compact_x2], cv2.COLOR_BGR2GRAY) < 140
    cys, _ = np.where(c_bw)
    if len(cys):
        cym = (int(cys.min()) + int(cys.max())) // 2
        mid_ratio = int(c_bw[max(0, cym - 1):cym + 2, :].sum()) / float(max(1, int(c_bw.sum())))
    else:
        mid_ratio = 0.0

    return ToolbarState(
        active_tab=active_tab, filter_active=funnel_blue_px >= 120,
        sort_descending=delta >= 0, is_compact=mid_ratio < 0.06,
        funnel_blue_px=funnel_blue_px, sort_arrow_delta=delta,
        compact_mid_ratio=round(mid_ratio, 4),
        source_tab=source_tab, has_assistant_bar=assist,
    )


def is_filter_popup_open(frame: np.ndarray) -> bool:
    """Return True when the filter/sort modal is open on top of the formation modal."""
    f = ensure_720p(frame)
    sidebar = f[300:500, 80:180]
    sb_frac = float(((sidebar[:, :, 0] > 235) & ((sidebar[:, :, 0].astype(np.int16) - sidebar[:, :, 2].astype(np.int16)) > 20) & (sidebar[:, :, 2] > 180)).mean())
    confirm = f[575:615, 680:850]
    cf_frac = float(((confirm[:, :, 0].astype(np.int16) - confirm[:, :, 2].astype(np.int16)) > 80).mean())
    return sb_frac >= 0.60 and cf_frac >= 0.50


def is_start_skill_popup_open(frame: np.ndarray) -> bool:
    """Return True when the Start Skill selection modal is open."""
    f = ensure_720p(frame)

    def _navy_frac(roi: np.ndarray) -> float:
        return float((((roi[:, :, 0].astype(np.int16) - roi[:, :, 2].astype(np.int16)) > 30) & (roi[:, :, 2] < 80) & (roi[:, :, 1] < 115)).mean())

    return _navy_frac(f[395:420, 250:1030]) >= 0.70 and _navy_frac(f[395:420, 250:550]) >= 0.80


def is_confirm_notice_popup_open(frame: np.ndarray) -> bool:
    """Return True when the centered 2-button Notice confirmation dialog is open
    (e.g. confirming reassignment of students already placed in another squad)."""
    f = ensure_720p(frame)
    rb = f[475:535, 660:875]
    rb_cyan = float(
        (
            (rb[:, :, 0] > 200)
            & (rb[:, :, 1] > 170)
            & (rb[:, :, 2] < 145)
            & ((rb[:, :, 0].astype(np.int16) - rb[:, :, 2].astype(np.int16)) > 70)
        ).mean()
    )
    if rb_cyan < 0.65:
        return False
    lb = f[475:535, 405:620]
    lb_light = float(
        (
            (lb[:, :, 0] > 200)
            & (lb[:, :, 1] > 200)
            & (lb[:, :, 2] > 200)
            & (np.abs(lb[:, :, 0].astype(np.int16) - lb[:, :, 2].astype(np.int16)) < 40)
        ).mean()
    )
    if lb_light < 0.60:
        return False
    hdr = f[155:210, 410:870]
    hdr_w = float(((hdr[:, :, 0] > 210) & (hdr[:, :, 1] > 210) & (hdr[:, :, 2] > 210)).mean())
    if hdr_w < 0.60:
        return False
    bg_l = float(cv2.cvtColor(f[200:500, 100:260], cv2.COLOR_BGR2GRAY).mean())
    bg_r = float(cv2.cvtColor(f[200:500, 1020:1180], cv2.COLOR_BGR2GRAY).mean())
    return max(bg_l, bg_r) <= 160.0


def has_left_panel_style_button(frame: np.ndarray) -> bool:
    """Return True if the left-side detail panel currently displays a dual-form toggle."""
    x1, y1, x2, y2 = LEFT_PANEL_STYLE_BTN_BBOX
    btn = ensure_720p(frame)[y1:y2, x1:x2]
    return int(((btn[:, :, 2] > 200) & (btn[:, :, 1] > 150) & (btn[:, :, 0] < 80)).sum()) >= 250


def detect_left_panel_role_is_tank(frame: np.ndarray) -> bool | None:
    """Distinguish static left-panel Tank (solid shield) vs Dealer (hollow crosshair)."""
    x1, y1, x2, y2 = LEFT_PANEL_ROLE_ICON_BBOX
    roi = cv2.cvtColor(ensure_720p(frame)[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    ys, xs = np.where(roi < 110)
    if len(ys) < 30:
        return None
    cy, cx = int(ys.mean()), int(xs.mean())
    if cy < 1 or cx < 1 or cy + 1 >= roi.shape[0] or cx + 1 >= roi.shape[1]:
        return None
    return float(roi[cy - 1:cy + 2, cx - 1:cx + 2].mean()) < 160.0


def detect_left_panel_style_digit(frame: np.ndarray) -> int | None:
    """Fallback 0-based style index (0='1', 1='2') read from the static toggle button digit."""
    x1, y1, x2, y2 = LEFT_PANEL_STYLE_DIGIT_BBOX
    bw = (cv2.cvtColor(ensure_720p(frame)[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY) < 140).astype(np.uint8)
    n_lbl, _, stats, _ = cv2.connectedComponentsWithStats(bw)
    comps = sorted((int(stats[i, 0]), int(stats[i, 1]), int(stats[i, 2]), int(stats[i, 3])) for i in range(1, n_lbl) if stats[i, 4] >= 15)
    if not comps:
        return None
    left, top, width, height = comps[0]
    top_w = int(bw[top:top + max(1, height // 3), left:left + width].sum(axis=1).max())
    return 0 if top_w <= 5 else 1


def detect_left_panel_style_index(
    frame: np.ndarray,
    student_uid: str,
    catalog: IconCatalog,
    *,
    bottom_slot_matched_uid: str | None = None,
) -> int | None:
    """Determine active 0-based dual-form ``style_id`` for ``student_uid``."""
    if not catalog.is_dual_form(student_uid):
        return None
    if catalog.dual_form_has_distinct_portraits(student_uid) and bottom_slot_matched_uid:
        if catalog.dual_form_base_key(bottom_slot_matched_uid) == catalog.dual_form_base_key(student_uid):
            return catalog.student_style_index(bottom_slot_matched_uid)
    if not has_left_panel_style_button(frame):
        return None
    if catalog.dual_form_has_distinct_roles(student_uid):
        is_tank = detect_left_panel_role_is_tank(frame)
        if is_tank is not None:
            want_role = "Tanker" if is_tank else "DamageDealer"
            for member in catalog.dual_form_members(student_uid):
                if catalog.student_by_uid.get(member, {}).get("tactic_role") == want_role:
                    return catalog.student_style_index(member)
    return detect_left_panel_style_digit(frame)


def _is_empty_bottom_slot(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    x1, y1, x2, y2 = bbox
    crop = frame_720[y1 + 12:y2 - 12, x1 + 12:x2 - 12]
    if crop.size == 0:
        return True
    gray_std = float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).std())
    sat_p90 = float(np.percentile(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[:, :, 1], 90))
    return gray_std < 18.0 and sat_p90 < 25.0


def _has_leader_badge(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    _, y1, x2, _ = bbox
    crop = frame_720[max(0, y1 - 4):min(720, y1 + 22), max(0, x2 - 22):min(1280, x2 + 2)]
    return int(((crop[:, :, 2] > 220) & (crop[:, :, 1] > 170) & (crop[:, :, 0] < 60)).sum()) >= 40


def _is_left_detail_panel_open(frame_720: np.ndarray) -> bool:
    hx1, hy1, hx2, hy2 = LEFT_PANEL_HEADER_BBOX
    hdr = frame_720[hy1:hy2, hx1:hx2]
    if hdr.size == 0:
        return False
    b, g, r = (hdr[:, :, i].astype(np.int16) for i in range(3))
    return float((((b - r) > 30) & (r < 90) & (g < 120)).mean()) >= 0.50


def match_left_panel_portrait(
    frame: np.ndarray,
    target_uid: str,
    *,
    bank: MatcherBank | None = None,
    allow_same_family: bool = False,
) -> bool:
    """Return True when the open left detail panel avatar positively matches ``target_uid``.

    When ``allow_same_family=False``, distinct-portrait dual forms require an exact canonical
    UID match, while identical-portrait dual forms accept their shared base key.
    """
    if is_transition_or_blank_frame(frame):
        return False
    f = ensure_720p(frame)
    if not _is_left_detail_panel_open(f):
        return False
    mb = bank or get_matcher_bank()
    res = mb.get_student_matcher("qf_cand", "JP_Global").match_slot(f, LEFT_PANEL_PORTRAIT_BBOX)
    if res.pred_uid is None or res.status != "MATCH":
        return False
    if mb.catalog.canonical_student_uid(res.pred_uid) == mb.catalog.canonical_student_uid(target_uid):
        return True
    if allow_same_family or not mb.catalog.dual_form_has_distinct_portraits(target_uid):
        return mb.catalog.dual_form_base_key(res.pred_uid) == mb.catalog.dual_form_base_key(target_uid)
    return False


def _has_assistant_badge(
    frame_720: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    require_formation_screen: bool = False,
) -> bool:
    """Detect the top-right sky-blue square ``[A]`` assistant badge with 2x2 closing."""
    if require_formation_screen and not is_formation_screen(frame_720):
        return False
    _, y1, x2, _ = bbox
    cy1, cy2 = max(0, y1 - 4), min(720, y1 + 22)
    cx1, cx2 = max(0, x2 - 22), min(1280, x2 + 2)
    crop = frame_720[cy1:cy2, cx1:cx2]
    if crop.size == 0:
        return False
    b, g, r = (crop[:, :, i].astype(np.int16) for i in range(3))
    sky = ((b > 190) & (g > 150) & (r < 130) & ((b - r) > 80)).astype(np.uint8)
    if int(sky.sum()) < 120:
        return False
    # Confirm sky hue stops to the left so sky backgrounds cannot trigger false positives.
    if cx1 >= 8:
        lb, lg, lr = (frame_720[cy1:cy2, cx1 - 8:cx1, i].astype(np.int16) for i in range(3))
        if float(((lb > 190) & (lg > 150) & (lr < 130) & ((lb - lr) > 80)).mean()) > 0.75:
            return False
    closed = cv2.morphologyEx(sky, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    n_lbl, _, stats, centroids = cv2.connectedComponentsWithStats(closed)
    ch, cw = closed.shape[:2]
    for i in range(1, n_lbl):
        bw, bh, area = (int(stats[i, k]) for k in (cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT, cv2.CC_STAT_AREA))
        if area < 120 or bw < 10 or bh < 10 or bw > cw or bh > ch:
            continue
        aspect = bw / float(max(1, bh))
        fill = area / float(max(1, bw * bh))
        cx_c, cy_c = centroids[i]
        if 0.60 <= aspect <= 1.55 and fill >= 0.30 and cx_c >= cw * 0.25 and cy_c <= ch * 0.75:
            return True
    return False


def _make_assistant_default_profile(loc_prof: dict[str, Any]) -> dict[str, Any]:
    """Build an in-memory default-view locator profile for Assistant cards (+24px strip)."""
    prof = dict(loc_prof)
    target_pitch = 176
    prof.update(row_pitch=target_pitch, row_pitch_exact=float(target_pitch), row_y_ref=[256, 256 + target_pitch])
    prof["viewport_rect"] = [VIEWPORT_X1, VIEWPORT_Y1_FRR, VIEWPORT_X2, VIEWPORT_Y2]
    anc = np.asarray(loc_prof["row_anchor"], dtype=np.float32)
    extra = target_pitch - anc.shape[0]
    if extra > 0:
        if anc.shape[0] >= 111:
            anc = np.concatenate([anc[:110], np.repeat(anc[100:101], extra, axis=0), anc[110:]], axis=0)
        else:
            anc = np.concatenate([anc, np.tile(np.array([[74.0, 2.0, 48.0]], dtype=np.float32), (extra, 1))], axis=0)
    prof["row_anchor"] = anc[:target_pitch].tolist()
    return prof


def _has_bottom_style_arrow(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    _, _, x2, y2 = bbox
    crop = frame_720[max(0, y2 - 26):y2, max(0, x2 - 30):x2]
    return int(((crop[:, :, 2] > 180) & (crop[:, :, 1] > 100) & (crop[:, :, 0] < 90)).sum()) >= 12


def _read_candidate_badges(
    frame_720: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    viewport_top_y: int = 0,
) -> tuple[bool, bool, bool]:
    """Return ``(is_selected, has_other_squad_badge, badge_visible)`` within viewport."""
    _, y1, x2, _ = bbox
    by1, by2 = y1 - 4, y1 + 18
    bx1, bx2 = max(0, x2 - 16), min(1280, x2 + 6)
    if y1 < viewport_top_y or (min(720, by2) - max(viewport_top_y, by1)) < 16 or bx2 <= bx1:
        return False, False, False
    crop = frame_720[max(viewport_top_y, by1):min(720, by2), bx1:bx2]
    if crop.size == 0:
        return False, False, False
    b, g, r = (crop[:, :, i].astype(np.int16) for i in range(3))
    if int((((g - r) > 25) & ((g - b) > 40)).sum()) >= 120:
        return True, False, True
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    sat = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[:, :, 1]
    return False, int(((gray >= 180) & (gray <= 212) & (sat < 12)).sum()) >= 160, True


def _has_preset_or_guest_badge(
    frame_720: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    viewport_top_y: int = 0,
) -> bool:
    """Detect the maroon top-left ribbon badge on preset/guest FRR student cards."""
    x1, y1, _, _ = bbox
    cy1, cy2 = max(viewport_top_y, y1 - 6), min(720, y1 + 22)
    cx1, cx2 = max(0, x1 - 6), min(1280, x1 + 18)
    if y1 < viewport_top_y or (cy2 - cy1) < 16 or (cx2 - cx1) < 16:
        return False
    b, g, r = (frame_720[cy1:cy2, cx1:cx2, i].astype(np.int16) for i in range(3))
    maroon = (r >= 95) & (r <= 185) & (g >= 10) & (g <= 65) & (b >= 10) & (b <= 65) & ((r - g) >= 55) & ((r - b) >= 55)
    return int(maroon.sum()) >= 180


def _has_duplicate_assistant_banner(
    frame_720: np.ndarray,
    bbox: tuple[int, int, int, int],
    visible_bbox: tuple[int, int, int, int],
) -> bool:
    """Detect the dark navy horizontal duplicate-assistant banner across a card."""
    x1, y1, x2, y2 = bbox
    vx1, vy1, vx2, vy2 = visible_bbox
    ry1, ry2 = max(vy1, y1 + 22), min(vy2, y2 - 4)
    rx1, rx2 = max(vx1, x1 + 4), min(vx2, x2 - 4)
    if ry2 - ry1 < 18 or rx2 - rx1 < 40:
        return False
    b, g, r = (frame_720[ry1:ry2, rx1:rx2, i].astype(np.int16) for i in range(3))
    return int((((b - r > 18) & (r < 95) & (g < 115)).mean(axis=1) >= 0.85).sum()) >= 10


def _is_empty_candidate_slot(
    frame_720: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    visible_bbox: tuple[int, int, int, int] | None = None,
) -> bool:
    """Check whether the visible interior portrait area inside the viewport is empty."""
    x1, y1, x2, y2 = bbox
    vx1, vy1, vx2, vy2 = visible_bbox if visible_bbox is not None else bbox
    cy1, cy2 = max(0, y1 + 12, vy1 + 2), min(720, y2 - 12, vy2 - 2)
    cx1, cx2 = max(0, x1 + 12, vx1 + 2), min(1280, x2 - 12, vx2 - 2)
    if (cy2 - cy1) < 6 or (cx2 - cx1) < 12:
        return True
    return float(cv2.cvtColor(frame_720[cy1:cy2, cx1:cx2], cv2.COLOR_BGR2GRAY).std()) < 10.0


def _dimmed_area_sufficient(bbox: tuple[int, int, int, int], local_clip: tuple[int, int, int, int]) -> bool:
    h = bbox[3] - bbox[1]
    if h < 16:
        return False
    y_top, y_bot = int(round(h * 22 / 82)), int(round(h * 64 / 82))
    _, ly1, _, ly2 = local_clip
    if ly1 > 0:
        y_top = max(y_top, int(ly1) + 4)
    if ly2 < h:
        y_bot = min(y_bot, int(ly2) - 10)
    return (y_bot - y_top) >= 16


def _result_to_slot_state(
    slot_id: str,
    bbox: tuple[int, int, int, int],
    squad_type: Literal["Main", "Support"] | None,
    res: MatchResult,
    catalog: IconCatalog,
    **flags: Any,
) -> FormationSlotState:
    uid = res.pred_uid
    mask_cov = round(float(flags.pop("mask_coverage", 1.0)), 4)
    return FormationSlotState(
        slot_id=slot_id,
        bbox=bbox,
        center=_bbox_center(bbox),
        squad_type=squad_type,
        student_uid=uid,
        canonical_uid=catalog.canonical_student_uid(uid) if uid else None,
        ambiguous_aliases=catalog.dual_form_members(uid) if (uid and catalog.is_dual_form(uid)) else [],
        status="MATCH" if uid else "UNKNOWN",
        score1=float(res.score1),
        margin=float(res.margin),
        brightness_ratio=float(res.brightness_ratio),
        mask_coverage=mask_cov,
        **flags,
    )


def read_bottom_bar(
    frame: np.ndarray,
    mode: FormationMode,
    server: str | None = "CN",
    *,
    bank: MatcherBank | None = None,
) -> BottomBarState:
    """Read and recognize all bottom squad slots (4+2 for QF, 6+4 for FRR) in batches."""
    f = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    matcher = mb.get_student_matcher("qf_bottom" if mode == "qf" else "frr_bottom", server)
    prof = matcher.profile
    on_formation = is_formation_screen(f, mode=mode, server=server)

    def _read_group(entries: list[dict[str, Any]], squad_type: Literal["Main", "Support"], check_leader: bool) -> list[FormationSlotState]:
        pool = mb.get_squad_pool(matcher, squad_type)
        slots_out: list[FormationSlotState | None] = [None] * len(entries)
        pending: list[tuple[int, str, tuple[int, int, int, int]]] = []
        for i, entry in enumerate(entries):
            sid, bbox = str(entry["slot_id"]), tuple(int(v) for v in entry["bbox"])
            if _is_empty_bottom_slot(f, bbox):
                center = _bbox_center(bbox)
                slots_out[i] = FormationSlotState(
                    slot_id=sid, bbox=bbox, center=center, squad_type=squad_type,
                    student_uid=None, canonical_uid=None, status="EMPTY",
                    visible_bbox=bbox, click_center=center, occupied=False,
                )
            else:
                pending.append((i, sid, bbox))

        if pending:
            batch_res = matcher.match_slots_batch(f, [p[2] for p in pending], pool_indices=pool, pool_key=squad_type)
            for (i, sid, bbox), res in zip(pending, batch_res):
                slots_out[i] = _result_to_slot_state(
                    sid, bbox, squad_type, res, mb.catalog,
                    is_selected=True,
                    is_leader=_has_leader_badge(f, bbox) if check_leader else False,
                    has_style_badge=_has_bottom_style_arrow(f, bbox),
                    is_assistant=_has_assistant_badge(f, bbox) if on_formation else False,
                    visible_bbox=bbox, click_center=_bbox_center(bbox), occupied=True,
                )
        return [s for s in slots_out if s is not None]

    return BottomBarState(
        mode=mode,
        strikers=_read_group(prof["striker_slots"], "Main", True),
        specials=_read_group(prof["special_slots"], "Support", False),
    )


def read_candidate_grid(
    frame: np.ndarray,
    mode: FormationMode,
    server: str | None = "CN",
    *,
    is_compact: bool = True,
    squad_type: Literal["Main", "Support"] | None = None,
    include_clipped: bool = False,
    skip_clipped_rows: bool = False,
    is_multipage: bool = False,
    skip_dimmed: bool = True,
    has_assistant_bar: bool | None = None,
    bank: MatcherBank | None = None,
) -> tuple[list[FormationSlotState], dict[str, Any]]:
    """Locate and batch-recognize visible candidate student cards in one frame."""
    f = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    source_tab = read_top_source_tab(f)
    assist = (source_tab in ("MY_STUDENTS", "ASSISTANT") or mode == "frr") if has_assistant_bar is None else bool(has_assistant_bar)
    grid_mode: FormationMode = "frr" if assist else "qf"
    loc_prof = mb.get_profile(f"{grid_mode}_{'compact' if is_compact else 'default'}", server)
    if (not is_compact) and source_tab == "ASSISTANT":
        loc_prof = _make_assistant_default_profile(loc_prof)
    matcher = mb.get_student_matcher("qf_cand", server)
    base_mask = mb.get_static_mask("qf_cand")
    base_mask_px = max(1, int((base_mask > 127).sum()))
    pool = mb.get_squad_pool(matcher, squad_type)

    located: list[LocatedSlot]
    located, loc_info = locate_scrollable_slots(f, loc_prof, is_multipage=is_multipage)

    loc_corr = float(loc_info.get("anchor_corr", 1.0))
    loc_sharp = float(loc_info.get("peak_sharpness", 1.0))
    locator_confident = not (
        (not is_compact) and source_tab == "ASSISTANT"
        and (
            loc_corr < DEFAULT_ASSIST_MIN_ANCHOR_CORR
            or loc_sharp < DEFAULT_ASSIST_MIN_PEAK_SHARPNESS
            or (loc_corr < DEFAULT_ASSIST_WEAK_CORR and loc_sharp < DEFAULT_ASSIST_WEAK_SHARPNESS)
        )
    )
    loc_info["locator_confident"] = bool(locator_confident)

    inner_x1, inner_x2 = VIEWPORT_X1, min(1280, VIEWPORT_X2 + int(loc_info.get("x_shift", 0)))
    inner_y1, inner_y2 = (VIEWPORT_Y1_FRR if assist else VIEWPORT_Y1_QF), VIEWPORT_Y2
    allow_clipped = include_clipped and (not skip_clipped_rows)

    entries: list[dict[str, Any]] = []
    full_indices: list[int] = []
    for sl in located:
        if sl.status == "SKIPPED_CLIPPED":
            continue
        bx1, by1, bx2, by2 = sl.bbox
        vx1, vy1 = max(bx1, inner_x1), max(by1, inner_y1)
        vx2, vy2 = min(bx2, inner_x2), min(by2, inner_y2)
        if vx2 <= vx1 or vy2 <= vy1:
            continue
        vis_bbox = (vx1, vy1, vx2, vy2)
        local_clip = (vx1 - bx1, vy1 - by1, vx2 - bx1, vy2 - by1)
        is_clipped = (sl.status == "CLIPPED") or (vis_bbox != sl.bbox)
        if (is_clipped and not allow_clipped) or _is_empty_candidate_slot(f, sl.bbox, visible_bbox=vis_bbox):
            continue

        eff_mask: np.ndarray | None = None
        mask_cov = 1.0
        if is_clipped:
            eff_mask = make_effective_mask(base_mask, local_clip)
            eff_px = int((eff_mask > 127).sum())
            if eff_px < 40:
                continue
            mask_cov = eff_px / float(base_mask_px)

        is_sel, has_other, badge_vis = _read_candidate_badges(f, sl.bbox, viewport_top_y=inner_y1)
        is_preset_guest = _has_preset_or_guest_badge(f, sl.bbox, viewport_top_y=inner_y1)
        has_dup = _has_duplicate_assistant_banner(f, sl.bbox, vis_bbox)
        if has_dup:
            dimmed, dim_uncertain = True, False
        elif is_clipped and not _dimmed_area_sufficient(sl.bbox, local_clip):
            dimmed, dim_uncertain = False, True
        else:
            crop = f[max(0, by1):min(720, by2), max(0, bx1):min(1280, bx2)]
            dimmed, dim_uncertain = is_dimmed_student_card(crop, local_clip=local_clip if is_clipped else None), False

        idx = len(entries)
        entries.append({
            "sl": sl, "vis_bbox": vis_bbox, "eff_mask": eff_mask, "is_clipped": is_clipped,
            "flags": {
                "is_selected": is_sel, "has_other_squad_badge": has_other, "is_clipped": is_clipped,
                "visible_bbox": vis_bbox, "click_center": _bbox_center(vis_bbox),
                "badge_visible": badge_vis, "has_duplicate_banner": has_dup,
                "occupied": True, "mask_coverage": round(mask_cov, 4),
                "col_index": sl.col_idx, "is_preset_or_guest": is_preset_guest,
            },
            "dimmed": dimmed, "dim_uncertain": dim_uncertain,
        })
        if locator_confident and (not is_clipped) and not (skip_dimmed and dimmed):
            full_indices.append(idx)

    batch_map: dict[int, MatchResult] = {}
    if full_indices:
        full_res = matcher.match_slots_batch(
            f, [entries[i]["sl"].bbox for i in full_indices], pool_indices=pool, pool_key=squad_type,
        )
        batch_map = dict(zip(full_indices, full_res))

    out: list[FormationSlotState] = []
    for i, item in enumerate(entries):
        sl: LocatedSlot = item["sl"]
        flags: dict[str, Any] = item["flags"]
        has_dup, dimmed, dim_uncertain = flags["has_duplicate_banner"], item["dimmed"], item["dim_uncertain"]
        if (not locator_confident) or (skip_dimmed and dimmed):
            out.append(
                FormationSlotState(
                    slot_id=sl.slot_id, bbox=sl.bbox, center=_bbox_center(sl.bbox), squad_type=squad_type,
                    student_uid=None, canonical_uid=None,
                    status=("DIMMED" if has_dup else "UNKNOWN") if not locator_confident else "DIMMED",
                    is_dimmed=(dimmed or has_dup) if not locator_confident else True,
                    dimmed_uncertain=dim_uncertain if not locator_confident else False,
                    locator_confident=locator_confident, **flags,
                )
            )
            continue
        res = batch_map.get(i)
        if res is None:
            res = matcher.match_slot(f, sl.bbox, effective_mask_u8=item["eff_mask"], pool_indices=pool, pool_key=squad_type)
        state = _result_to_slot_state(
            sl.slot_id, sl.bbox, squad_type, res, mb.catalog,
            is_dimmed=dimmed, dimmed_uncertain=dim_uncertain, locator_confident=True, **flags,
        )
        if dimmed and state.status == "UNKNOWN":
            state.status = "DIMMED"
        out.append(state)
    return out, loc_info


def _start_skill_tray_bbox(tray_index: int) -> tuple[int, int, int, int]:
    xc = START_SKILL_TRAY_X0 + tray_index * START_SKILL_TRAY_PITCH
    return xc - START_SKILL_TRAY_HALF_W, START_SKILL_TRAY_Y1, xc + START_SKILL_TRAY_HALF_W, START_SKILL_TRAY_Y2


def count_start_skill_slots(frame: np.ndarray) -> int | None:
    """Count Start Skill tray slot outlines, accepting only contiguous 3 or 5 slots."""
    f = ensure_720p(frame)
    if not is_start_skill_popup_open(f):
        return None
    bg = np.median(f[455:485, 710:760].astype(np.float32).reshape(-1, 3), axis=0)
    present = [
        float((np.abs(f[435:506, xc - 32:xc + 32].astype(np.float32) - bg).max(axis=2) > 14.0).mean()) > 0.03
        for xc in (START_SKILL_TRAY_X0 + k * START_SKILL_TRAY_PITCH for k in range(5))
    ]
    if present == [True, True, True, False, False]:
        return 3
    return 5 if all(present) else None


def _is_start_skill_tray_slot_empty(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    x1, y1, x2, y2 = bbox
    core = frame_720[y1 + 13:y2 - 13, x1 + 13:x2 - 13]
    if core.size == 0:
        return True
    sat_p90 = float(np.percentile(cv2.cvtColor(core, cv2.COLOR_BGR2HSV)[:, :, 1], 90))
    chroma_p95 = float(np.percentile(np.abs(core[:, :, 0].astype(np.int16) - core[:, :, 2].astype(np.int16)), 95))
    return sat_p90 < 12.0 and chroma_p95 < 16.0


def _start_skill_border_strips(frame_720: np.ndarray, cx1: int, cx2: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    y1, y2 = START_SKILL_CARD_Y1 + 26, START_SKILL_CARD_Y2 - 10
    return (
        frame_720[y1:y2, max(0, cx1 - 2):min(1280, cx1 + 4)],
        frame_720[y1:y2, max(0, cx2 - 4):min(1280, cx2 + 2)],
        frame_720[max(0, START_SKILL_CARD_Y2 - 4):min(720, START_SKILL_CARD_Y2 + 2), max(0, cx1 + 8):min(1280, cx2 - 8)],
    )


def _start_skill_card_yellow_px(frame_720: np.ndarray, cx1: int, cx2: int) -> int:
    return sum(
        int(((s[:, :, 2] > 220) & (s[:, :, 1] > 195) & (s[:, :, 0] < 75)).sum())
        for s in _start_skill_border_strips(frame_720, cx1, cx2)
    )


def _start_skill_card_blue_px(frame_720: np.ndarray, cx1: int, cx2: int) -> int:
    total = 0
    for s in _start_skill_border_strips(frame_720, cx1, cx2):
        b, g, r = (s[:, :, i].astype(np.int16) for i in range(3))
        total += int(((b > 200) & (g > 155) & (r < 120) & ((b - r) > 100)).sum())
    return total


def _is_start_skill_slot_empty(slot: FormationSlotState) -> bool:
    return slot.status == "EMPTY" or ((not slot.occupied) and (slot.student_uid is None))


def _is_empty_start_skill_card(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    cx1, cy1, cx2, _ = bbox
    px1, py1, px2, py2 = max(0, cx1 + 10), max(0, cy1 + 15), min(1280, cx2 - 10), min(720, cy1 + 112)
    if px2 <= px1 or py2 <= py1:
        return False
    upper = frame_720[py1:py2, px1:px2]
    gray_std = float(cv2.cvtColor(upper, cv2.COLOR_BGR2GRAY).std())
    sat_p90 = float(np.percentile(cv2.cvtColor(upper, cv2.COLOR_BGR2HSV)[:, :, 1], 90))
    chroma_p95 = float(np.percentile(np.abs(upper[:, :, 0].astype(np.int16) - upper[:, :, 2].astype(np.int16)), 95))
    return gray_std < 28.0 and sat_p90 < 20.0 and chroma_p95 < 24.0


def _find_start_skill_bar_xs(frame_720: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    bar = frame_720[148:156, :]
    return (
        np.where((bar[:, :, 2] > 180) & (bar[:, :, 0] < 80))[1],
        np.where((bar[:, :, 0] > 180) & (bar[:, :, 2] < 80))[1],
    )


def _start_skill_visible_slot_bboxes(
    frame_720: np.ndarray,
    ordered_team: Sequence[FormationSlotState],
    *,
    anchored_right: bool = False,
) -> list[tuple[int, FormationSlotState, tuple[int, int, int, int]]]:
    """Map visible physical Start Skill card columns to ``(slot_index, slot, bbox)``."""
    red_xs, blue_xs = _find_start_skill_bar_xs(frame_720)
    mapped: list[tuple[int, FormationSlotState, tuple[int, int, int, int]]] = []
    for want_type, bar_xs in (("Main", red_xs), ("Support", blue_xs)):
        group = [(i, s) for i, s in enumerate(ordered_team) if s.squad_type == want_type]
        if not len(bar_xs) or not group:
            continue
        for k, (idx, sl) in enumerate(group):
            cx1 = (
                int(bar_xs.max()) - START_SKILL_CARD_W - (len(group) - 1 - k) * START_SKILL_CARD_PITCH
                if anchored_right
                else int(bar_xs.min()) + k * START_SKILL_CARD_PITCH
            )
            cx2 = cx1 + START_SKILL_CARD_W
            if cx1 >= START_SKILL_VISIBLE_X1 - 4 and cx2 <= START_SKILL_VISIBLE_X2 + 4:
                mapped.append((idx, sl, (cx1, START_SKILL_CARD_Y1, cx2, START_SKILL_CARD_Y2)))
    mapped.sort(key=lambda item: item[0])
    return mapped


def read_start_skill_cards(
    frame: np.ndarray,
    ordered_team: Sequence[FormationSlotState],
    *,
    anchored_right: bool = False,
) -> list[StartSkillCardState]:
    """Read visible occupied Start Skill cards aligned to physical STRIKER/SPECIAL slots."""
    f = ensure_720p(frame)
    cards: list[StartSkillCardState] = []
    for idx, slot, bbox in _start_skill_visible_slot_bboxes(f, ordered_team, anchored_right=anchored_right):
        if _is_start_skill_slot_empty(slot):
            continue
        cx1, _, cx2, _ = bbox
        ypx, bpx = _start_skill_card_yellow_px(f, cx1, cx2), _start_skill_card_blue_px(f, cx1, cx2)
        is_primary = ypx >= 35  # Yellow pulsing borders can fade down to ~40px.
        is_reserve = (not is_primary) and (bpx >= 80)
        tier: Literal["NONE", "PRIMARY", "RESERVE"] = "PRIMARY" if is_primary else ("RESERVE" if is_reserve else "NONE")
        cards.append(
            StartSkillCardState(
                slot_index=idx, slot_id=slot.slot_id, student_uid=slot.student_uid,
                bbox=bbox, center=((cx1 + cx2) // 2, 260),
                is_selected=(is_primary or is_reserve), yellow_px=ypx, blue_px=bpx, selection_tier=tier,
            )
        )
    return cards


def extract_start_skill_upper_crops(
    frame: np.ndarray,
    ordered_team: Sequence[FormationSlotState],
    *,
    anchored_right: bool = False,
) -> dict[str, np.ndarray]:
    """Extract clean portrait crops keyed by ``slot_id`` from visible occupied Start Skill cards."""
    f = ensure_720p(frame)
    crops: dict[str, np.ndarray] = {}
    for c in read_start_skill_cards(f, ordered_team, anchored_right=anchored_right):
        cx1, cy1, cx2, _ = c.bbox
        px1, py1, px2, py2 = max(0, cx1 + 10), max(0, cy1 + 15), min(1280, cx2 - 10), min(720, cy1 + 112)
        if px2 > px1 and py2 > py1:
            crops[c.slot_id] = f[py1:py2, px1:px2].copy()
    return crops


def extract_bottom_bar_crops(
    frame: np.ndarray,
    ordered_team: Sequence[FormationSlotState],
) -> dict[str, np.ndarray]:
    """Extract clean interior BGR portrait crops keyed by ``slot_id`` from the bottom bar."""
    f = ensure_720p(frame)
    crops: dict[str, np.ndarray] = {}
    for slot in ordered_team:
        if _is_start_skill_slot_empty(slot):
            continue
        x1, y1, x2, y2 = slot.bbox
        px1, py1, px2, py2 = max(0, x1 + 10), max(0, y1 + 14), min(1280, x2 - 10), min(720, y2 - 14)
        if px2 > px1 and py2 > py1:
            crops[slot.slot_id] = f[py1:py2, px1:px2].copy()
    return crops


def _multi_scale_max_corr(
    src: np.ndarray,
    dst: np.ndarray,
    scales: Sequence[float],
    crop_fracs: tuple[float, float, float, float],
    min_dim: int,
    interp: int,
) -> float:
    sh, sw = src.shape[:2]
    dh, dw = dst.shape[:2]
    fy1, fy2, fx1, fx2 = crop_fracs
    best = -1.0
    for scale in scales:
        rw, rh = max(min_dim, int(round(sw * scale))), max(min_dim, int(round(sh * scale)))
        resized = cv2.resize(src, (rw, rh), interpolation=interp)
        tpl = resized[int(round(rh * fy1)):int(round(rh * fy2)), int(round(rw * fx1)):int(round(rw * fx2))]
        if tpl.shape[0] < 8 or tpl.shape[1] < 8 or tpl.shape[0] > dh or tpl.shape[1] > dw:
            continue
        best = max(best, float(cv2.matchTemplate(dst, tpl, cv2.TM_CCOEFF_NORMED).max()))
    return best


def verify_start_skill_horizontal_page(
    frame: np.ndarray,
    ordered_team: Sequence[FormationSlotState],
    *,
    expected_right: bool,
    bottom_crops: Mapping[str, np.ndarray] | None = None,
    min_score: float = 0.60,
) -> bool:
    """Verify the visible 6-card Start Skill window matches ``ordered_team`` (incl. EMPTY slots)."""
    if is_transition_or_blank_frame(frame):
        return False
    f = ensure_720p(frame)
    team = list(ordered_team)
    if not team or not is_start_skill_popup_open(f):
        return False

    offset = max(0, len(team) - 6) if expected_right else 0
    expected_window = team[offset:offset + 6]
    bbox_by_id = {slot.slot_id: bbox for _, slot, bbox in _start_skill_visible_slot_bboxes(f, team, anchored_right=expected_right)}
    cards = read_start_skill_cards(f, team, anchored_right=expected_right)
    card_ids = {c.slot_id for c in cards}

    occupied_window: list[FormationSlotState] = []
    for slot in expected_window:
        if _is_start_skill_slot_empty(slot):
            slot_bbox = bbox_by_id.get(slot.slot_id)
            if slot_bbox is None or not _is_empty_start_skill_card(f, slot_bbox):
                return False
        elif slot.slot_id not in card_ids:
            return False
        else:
            occupied_window.append(slot)

    if bottom_crops:
        upper_crops = extract_start_skill_upper_crops(f, team, anchored_right=expected_right)
        uid_by_id = {s.slot_id: (s.canonical_uid or s.student_uid) for s in team}
        empty_ids = {s.slot_id for s in team if _is_start_skill_slot_empty(s)}
        for slot in occupied_window:
            bc, uc = bottom_crops.get(slot.slot_id), upper_crops.get(slot.slot_id)
            if bc is None or bc.size == 0 or uc is None or uc.size == 0:
                return False
            diag = _multi_scale_max_corr(bc, uc, (0.95, 1.05, 1.15, 1.25, 1.35), (0.14, 0.86, 0.14, 0.80), 20, cv2.INTER_LINEAR)
            if diag < min_score:
                return False
            my_uid = uid_by_id.get(slot.slot_id)
            best_other = max(
                (
                    _multi_scale_max_corr(obc, uc, (0.95, 1.05, 1.15, 1.25, 1.35), (0.14, 0.86, 0.14, 0.80), 20, cv2.INTER_LINEAR)
                    for oid, obc in bottom_crops.items()
                    if oid != slot.slot_id and oid not in empty_ids and obc is not None and obc.size > 0
                    and not (my_uid is not None and uid_by_id.get(oid) == my_uid)
                ),
                default=-1.0,
            )
            if best_other > -1.0 and diag < best_other - 0.02:
                return False
        return True

    if len(team) <= 6:
        return len(cards) == len(occupied_window)
    red_xs, blue_xs = _find_start_skill_bar_xs(f)
    if not expected_right:
        return (
            len(red_xs) > 0
            and int(red_xs.min()) >= START_SKILL_VISIBLE_X1 + 4
            and (len(blue_xs) == 0 or int(blue_xs.max()) >= START_SKILL_VISIBLE_X2 - 8)
        )
    return (
        len(blue_xs) > 0
        and int(blue_xs.max()) <= START_SKILL_VISIBLE_X2 - 4
        and (len(red_xs) == 0 or int(red_xs.min()) <= START_SKILL_VISIBLE_X1 + 8)
    )


def is_start_skill_tray_matching(tray: StartSkillTrayState, want_slot_ids: Sequence[str]) -> bool:
    """Return True iff ``tray`` confidently matches ``want_slot_ids`` with empty trailing slots."""
    want = list(want_slot_ids)
    return (
        tray.confident
        and tray.capacity in (3, 5)
        and len(want) <= tray.capacity
        and len(tray.slot_ids) == tray.capacity
        and list(tray.slot_ids[:len(want)]) == want
        and all(s is None for s in tray.slot_ids[len(want):tray.capacity])
    )


def read_start_skill_tray(
    frame: np.ndarray,
    ordered_team: Sequence[FormationSlotState],
    *,
    anchored_right: bool = False,
    upper_crops: Mapping[str, np.ndarray] | None = None,
    min_score: float = 0.48,
    min_margin: float = 0.10,
) -> StartSkillTrayState:
    """Read the ordered bottom Selected Skill Cards tray via 1-to-1 multi-scale matching."""
    f = ensure_720p(frame)
    capacity = count_start_skill_slots(f)
    if capacity not in (3, 5):
        return StartSkillTrayState(None, [], [], False, [])

    crops = dict(upper_crops) if upper_crops is not None else extract_start_skill_upper_crops(f, ordered_team, anchored_right=anchored_right)
    probes = [
        (s.slot_id, s.student_uid, crops[s.slot_id])
        for s in ordered_team
        if not _is_start_skill_slot_empty(s) and crops.get(s.slot_id) is not None and crops[s.slot_id].size > 0
    ]

    slot_ids: list[str | None] = [None] * capacity
    student_uids: list[str | None] = [None] * capacity
    scores: list[float] = [0.0] * capacity
    non_empty: list[int] = []
    score_rows: dict[int, list[float]] = {}

    for k in range(capacity):
        bbox = _start_skill_tray_bbox(k)
        if _is_start_skill_tray_slot_empty(f, bbox):
            scores[k] = 1.0
            continue
        non_empty.append(k)
        if probes:
            x1, y1, x2, y2 = bbox
            t_img = f[y1:y2, x1:x2]
            score_rows[k] = [
                _multi_scale_max_corr(uc, t_img, (0.72, 0.78, 0.84, 0.90), (0.18, 0.80, 0.18, 0.74), 24, cv2.INTER_AREA)
                for _, _, uc in probes
            ]

    if not non_empty:
        return StartSkillTrayState(capacity, slot_ids, student_uids, True, scores)
    if not probes or len(non_empty) > len(probes):
        return StartSkillTrayState(capacity, slot_ids, student_uids, False, scores)

    candidates = []
    for k in non_empty:
        row_s = score_rows[k]
        order = np.argsort(-np.asarray(row_s, dtype=np.float32))
        s1 = float(row_s[int(order[0])])
        s2 = float(row_s[int(order[1])]) if len(order) > 1 else -1.0
        candidates.append((s1, s1 - s2, k, int(order[0])))
    candidates.sort(key=lambda item: (-item[0], -item[1]))

    used_tpl: set[int] = set()
    assigned_k: set[int] = set()
    all_confident = True
    for s1, margin, k, ti in candidates:
        scores[k] = round(s1, 4)
        if k in assigned_k or ti in used_tpl or s1 < min_score or margin < min_margin:
            all_confident = False
            continue
        slot_ids[k], student_uids[k], _ = probes[ti]
        used_tpl.add(ti)
        assigned_k.add(k)

    saw_empty = False
    for sid in slot_ids:
        if sid is None:
            saw_empty = True
        elif saw_empty:
            all_confident = False
            break

    return StartSkillTrayState(
        capacity=capacity, slot_ids=slot_ids, student_uids=student_uids,
        confident=all_confident and len(assigned_k) == len(non_empty), scores=scores,
    )
