"""L1 stateless frame reader for Quick Formation (4+2), FRR (6+4), and Start Skills.

All functions in this module are pure readers over a single BGR frame (no clicks,
no device I/O, no OCR by default, zero ``gui.*`` imports, zero ``time.sleep``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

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

# Common modal coordinates (canonical 1280x720, identical across CN/JP/Global).
MODAL_CLOSE_XY = (1242, 87)
MODAL_CONFIRM_XY = (1170, 598)
SCROLLBAR_X = 1247

# Filter popup ("显示设置" / "顯示設定") coordinates (pixel-identical on CN & Global).
FILTER_TAB_XY = (145, 155)
FILTER_RESET_XY = (1110, 162)
FILTER_CANCEL_XY = (512, 592)
FILTER_CONFIRM_XY = (764, 592)

# Left-side student detail panel dual-form toggle button (1号/2号 / 1號/2號).
LEFT_PANEL_STYLE_BTN_XY = (526, 212)
LEFT_PANEL_STYLE_BTN_BBOX = (502, 182, 550, 248)
LEFT_PANEL_STYLE_DIGIT_BBOX = (504, 218, 548, 244)
LEFT_PANEL_ROLE_ICON_BBOX = (165, 260, 210, 296)

# Start Skill popup ("初始技能" / "起始技能") coordinates (pixel-identical on CN & Global).
START_SKILL_CARD_W = 126
START_SKILL_CARD_PITCH = 135
START_SKILL_CARD_Y1 = 162
START_SKILL_CARD_Y2 = 364
START_SKILL_VISIBLE_X1 = 210
START_SKILL_VISIBLE_X2 = 1062
START_SKILL_CANCEL_XY = (516, 588)
START_SKILL_CONFIRM_XY = (764, 588)
START_SKILL_CLOSE_XY = (1040, 91)
START_SKILL_SWIPE_LEFT_TO_RIGHT = (280, 260, 960, 260)
START_SKILL_SWIPE_RIGHT_TO_LEFT = (960, 260, 280, 260)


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


def get_toolbar_geometry(mode: FormationMode, server: str | None = "CN") -> ToolbarGeometry:
    """Return calibrated toolbar and scrollbar geometry for ``mode`` and ``server``."""
    is_cn = server_bucket(server) == "CN"
    if mode == "qf":
        y1, y2, cy = 143, 175, 159
        vp = (568, 200, 1244, 522)
        sb_up_y, sb_down_y = 208, 505
        ss_btn = (710, 598)
    elif mode == "frr":
        y1, y2, cy = 193, 225, 209
        vp = (568, 248, 1244, 522)
        sb_up_y, sb_down_y = 256, 505
        ss_btn = (1024, 598)
    else:
        raise ValueError(f"Unsupported formation mode: {mode!r}")

    if is_cn:
        # CN omits the inline search button, shifting filter/sort/compact slightly left.
        funnel_x1, funnel_x2 = 822, 856
        filter_x = 940
        sort_x1, sort_x2, sort_x = 1130, 1152, 1126
        cmp_x1, cmp_x2, cmp_x = 1198, 1230, 1214
    else:
        funnel_x1, funnel_x2 = 867, 901
        filter_x = 990
        sort_x1, sort_x2, sort_x = 1160, 1185, 1154
        cmp_x1, cmp_x2, cmp_x = 1210, 1242, 1226

    return ToolbarGeometry(
        mode=mode,
        is_cn=is_cn,
        bar_y1=y1,
        bar_y2=y2,
        bar_cy=cy,
        striker_xy=(630, cy),
        special_xy=(754, cy),
        funnel_x1=funnel_x1,
        funnel_x2=funnel_x2,
        filter_btn_xy=(filter_x, cy),
        sort_arrow_x1=sort_x1,
        sort_arrow_x2=sort_x2,
        sort_btn_xy=(sort_x, cy),
        compact_x1=cmp_x1,
        compact_x2=cmp_x2,
        compact_btn_xy=(cmp_x, cy),
        viewport_rect=vp,
        sb_up_xy=(SCROLLBAR_X, sb_up_y),
        sb_down_xy=(SCROLLBAR_X, sb_down_y),
        start_skill_btn_xy=ss_btn,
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


@dataclass
class BottomBarState:
    """Parsed bottom squad bar for QF (4+2) or FRR (6+4)."""

    mode: FormationMode
    strikers: list[FormationSlotState]
    specials: list[FormationSlotState]

    def ordered_non_empty(self) -> list[FormationSlotState]:
        """Return filled slots in canonical Start Skill order (STRIKER then SPECIAL)."""
        return [s for s in (*self.strikers, *self.specials) if s.status != "EMPTY"]


@dataclass
class StartSkillCardState:
    """One visible card inside the Start Skill popup."""

    slot_index: int  # Index into BottomBarState.ordered_non_empty()
    slot_id: str
    student_uid: str | None
    bbox: tuple[int, int, int, int]
    center: tuple[int, int]
    is_selected: bool
    yellow_px: int = 0


def _bbox_center(bbox: tuple[int, int, int, int]) -> tuple[int, int]:
    return (bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2


def read_toolbar_state(
    frame: np.ndarray,
    mode: FormationMode,
    server: str | None = "CN",
) -> ToolbarState:
    """Read active tab, dirty-filter funnel, sort direction, and compact toggle."""
    f = ensure_720p(frame)
    geom = get_toolbar_geometry(mode, server)
    y1, y2 = geom.bar_y1, geom.bar_y2

    # 1. Active tab (STRIKER red fill vs SPECIAL blue fill).
    str_roi = f[y1 + 4:y2 - 4, 580:680]
    spc_roi = f[y1 + 4:y2 - 4, 700:800]
    str_red = float(((str_roi[:, :, 2].astype(np.int16) - str_roi[:, :, 0].astype(np.int16)) > 100).mean())
    spc_blue = float(((spc_roi[:, :, 0].astype(np.int16) - spc_roi[:, :, 2].astype(np.int16)) > 100).mean())
    if str_red > 0.35 and str_red >= spc_blue:
        active_tab: Literal["STRIKER", "SPECIAL", "UNKNOWN"] = "STRIKER"
    elif spc_blue > 0.35:
        active_tab = "SPECIAL"
    else:
        active_tab = "UNKNOWN"

    # 2. Dirty filter funnel (vivid blue B-R > 80 when active vs neutral grey when clean).
    f_roi = f[y1 + 2:y2 - 2, geom.funnel_x1:geom.funnel_x2]
    b_minus_r = f_roi[:, :, 0].astype(np.int16) - f_roi[:, :, 2].astype(np.int16)
    funnel_blue_px = int((b_minus_r > 80).sum())
    filter_active = funnel_blue_px >= 120

    # 3. Sort arrow direction (bot - top dark pixels: ~+41 desc vs ~-41 asc).
    s_roi = cv2.cvtColor(f[y1:y2, geom.sort_arrow_x1:geom.sort_arrow_x2], cv2.COLOR_BGR2GRAY)
    s_bw = s_roi < 140
    sys_y, _ = np.where(s_bw)
    if len(sys_y):
        ym = (int(sys_y.min()) + int(sys_y.max())) / 2.0
        delta = int((sys_y > ym).sum()) - int((sys_y < ym).sum())
    else:
        delta = 0
    sort_descending = delta >= 0

    # 4. Compact toggle (|| = default -> ~0.122 mid ratio; 2x2 grid = compact -> ~0.000).
    c_roi = cv2.cvtColor(f[y1:y2, geom.compact_x1:geom.compact_x2], cv2.COLOR_BGR2GRAY)
    c_bw = c_roi < 140
    cys, _ = np.where(c_bw)
    if len(cys):
        cym = (int(cys.min()) + int(cys.max())) // 2
        mid_px = int(c_bw[max(0, cym - 1):cym + 2, :].sum())
        mid_ratio = mid_px / float(max(1, int(c_bw.sum())))
    else:
        mid_ratio = 0.0
    is_compact = mid_ratio < 0.06

    return ToolbarState(
        active_tab=active_tab,
        filter_active=filter_active,
        sort_descending=sort_descending,
        is_compact=is_compact,
        funnel_blue_px=funnel_blue_px,
        sort_arrow_delta=delta,
        compact_mid_ratio=round(mid_ratio, 4),
    )


def is_filter_popup_open(frame: np.ndarray) -> bool:
    """Return True when the filter/sort modal is open on top of the formation modal."""
    f = ensure_720p(frame)
    sidebar = f[300:500, 80:180]
    sb_frac = float(
        (
            (sidebar[:, :, 0] > 235)
            & ((sidebar[:, :, 0].astype(np.int16) - sidebar[:, :, 2].astype(np.int16)) > 20)
            & (sidebar[:, :, 2] > 180)
        ).mean()
    )
    confirm = f[575:615, 680:850]
    cf_frac = float(((confirm[:, :, 0].astype(np.int16) - confirm[:, :, 2].astype(np.int16)) > 80).mean())
    return sb_frac >= 0.60 and cf_frac >= 0.50


def is_start_skill_popup_open(frame: np.ndarray) -> bool:
    """Return True when the Start Skill selection modal is open."""
    f = ensure_720p(frame)
    bar = f[395:420, 250:1030]
    navy_frac = float(
        (
            ((bar[:, :, 0].astype(np.int16) - bar[:, :, 2].astype(np.int16)) > 30)
            & (bar[:, :, 2] < 80)
            & (bar[:, :, 1] < 115)
        ).mean()
    )
    return navy_frac >= 0.50


def has_left_panel_style_button(frame: np.ndarray) -> bool:
    """Return True if the left-side detail panel currently displays a dual-form toggle."""
    f = ensure_720p(frame)
    x1, y1, x2, y2 = LEFT_PANEL_STYLE_BTN_BBOX
    btn = f[y1:y2, x1:x2]
    amber_px = int(((btn[:, :, 2] > 200) & (btn[:, :, 1] > 150) & (btn[:, :, 0] < 80)).sum())
    return amber_px >= 250


def detect_left_panel_role_is_tank(frame: np.ndarray) -> bool | None:
    """Distinguish static left-panel Tank (solid shield) vs Dealer (hollow crosshair)."""
    f = ensure_720p(frame)
    x1, y1, x2, y2 = LEFT_PANEL_ROLE_ICON_BBOX
    roi = cv2.cvtColor(f[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    bw = roi < 110
    ys, xs = np.where(bw)
    if len(ys) < 30:
        return None
    cy, cx = int(ys.mean()), int(xs.mean())
    if cy < 1 or cx < 1 or cy + 1 >= roi.shape[0] or cx + 1 >= roi.shape[1]:
        return None
    center_gray = float(roi[cy - 1:cy + 2, cx - 1:cx + 2].mean())
    return center_gray < 160.0


def detect_left_panel_style_digit(frame: np.ndarray) -> int | None:
    """Fallback 0-based style index (0='1', 1='2') read from the static toggle button digit."""
    f = ensure_720p(frame)
    x1, y1, x2, y2 = LEFT_PANEL_STYLE_DIGIT_BBOX
    roi = cv2.cvtColor(f[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    bw = (roi < 140).astype(np.uint8)
    n_lbl, _, stats, _ = cv2.connectedComponentsWithStats(bw)
    comps = sorted(
        (int(stats[i, 0]), int(stats[i, 1]), int(stats[i, 2]), int(stats[i, 3]), int(stats[i, 4]))
        for i in range(1, n_lbl)
        if stats[i, 4] >= 15
    )
    if not comps:
        return None
    left, top, width, height, _ = comps[0]
    sub = bw[top:top + height, left:left + width]
    top_w = int(sub[:max(1, height // 3), :].sum(axis=1).max())
    if top_w <= 5:
        return 0
    if top_w >= 6:
        return 1
    return None


def detect_left_panel_style_index(
    frame: np.ndarray,
    student_uid: str,
    catalog: IconCatalog,
    *,
    bottom_slot_matched_uid: str | None = None,
) -> int | None:
    """Determine active 0-based dual-form ``style_id`` for ``student_uid``.

    Uses the strongest font- and animation-independent signal available:
    1. Distinct portrait (e.g. Shun vs Shunling Swimsuit): resolved directly from
       the student matcher prediction on the slot portrait.
    2. Distinct tactical role (e.g. Hoshino Armed Tanker vs DamageDealer): read
       from the static non-blinking left-panel role icon (solid shield vs hollow
       crosshair).
    3. Otherwise (future dual-form sharing both portrait and role): read the
       static digit (``1`` vs ``2``) inside the left-panel toggle button.
    """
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
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    sat_p90 = float(np.percentile(hsv[:, :, 1], 90))
    return gray_std < 18.0 and sat_p90 < 25.0


def _has_leader_badge(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    _, y1, x2, _ = bbox
    crop = frame_720[max(0, y1 - 4):y1 + 22, max(0, x2 - 22):min(1280, x2 + 2)]
    yel = int(((crop[:, :, 2] > 220) & (crop[:, :, 1] > 170) & (crop[:, :, 0] < 60)).sum())
    return yel >= 40


def _has_bottom_style_arrow(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    _, _, x2, y2 = bbox
    crop = frame_720[max(0, y2 - 26):y2, max(0, x2 - 30):x2]
    orange = int(((crop[:, :, 2] > 180) & (crop[:, :, 1] > 100) & (crop[:, :, 0] < 90)).sum())
    return orange >= 12


def _read_candidate_badges(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> tuple[bool, bool]:
    """Return ``(is_selected_current_squad, has_other_squad_grey_badge)``."""
    _, y1, x2, _ = bbox
    crop = frame_720[max(0, y1 - 4):min(720, y1 + 18), max(0, x2 - 16):min(1280, x2 + 6)]
    if crop.size == 0:
        return False, False
    green_px = int(
        (
            ((crop[:, :, 1].astype(np.int16) - crop[:, :, 2].astype(np.int16)) > 25)
            & ((crop[:, :, 1].astype(np.int16) - crop[:, :, 0].astype(np.int16)) > 40)
        ).sum()
    )
    if green_px >= 120:
        return True, False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    grey_fill = int(((gray >= 180) & (gray <= 212) & (hsv[:, :, 1] < 12)).sum())
    return False, grey_fill >= 160


def _is_empty_candidate_slot(frame_720: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    x1, y1, x2, y2 = bbox
    cy1, cy2 = max(0, y1 + 20), min(720, y2 - 16)
    cx1, cx2 = max(0, x1 + 16), min(1280, x2 - 16)
    if cy2 <= cy1 or cx2 <= cx1:
        return True
    crop = frame_720[cy1:cy2, cx1:cx2]
    return float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).std()) < 10.0


def _result_to_slot_state(
    slot_id: str,
    bbox: tuple[int, int, int, int],
    squad_type: Literal["Main", "Support"] | None,
    res: MatchResult,
    catalog: IconCatalog,
    *,
    is_selected: bool = False,
    is_dimmed: bool = False,
    is_leader: bool = False,
    has_other_squad_badge: bool = False,
    is_clipped: bool = False,
    has_style_badge: bool = False,
) -> FormationSlotState:
    uid = res.pred_uid
    canon = catalog.canonical_student_uid(uid) if uid else None
    aliases = catalog.dual_form_members(uid) if (uid and catalog.is_dual_form(uid)) else []
    status: Literal["MATCH", "UNKNOWN", "EMPTY", "DIMMED"] = "MATCH" if uid else "UNKNOWN"
    return FormationSlotState(
        slot_id=slot_id,
        bbox=bbox,
        center=_bbox_center(bbox),
        squad_type=squad_type,
        student_uid=uid,
        canonical_uid=canon,
        ambiguous_aliases=aliases,
        status=status,
        score1=float(res.score1),
        margin=float(res.margin),
        is_selected=is_selected,
        is_dimmed=is_dimmed,
        is_leader=is_leader,
        has_other_squad_badge=has_other_squad_badge,
        is_clipped=is_clipped,
        brightness_ratio=float(res.brightness_ratio),
        has_style_badge=has_style_badge,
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
    kind = "qf_bottom" if mode == "qf" else "frr_bottom"
    matcher = mb.get_student_matcher(kind, server)
    prof = matcher.profile

    def _read_group(entries: list[dict[str, Any]], squad_type: Literal["Main", "Support"], check_leader: bool) -> list[FormationSlotState]:
        pool = mb.get_squad_pool(matcher, squad_type)
        slots_out: list[FormationSlotState | None] = [None] * len(entries)
        pending: list[tuple[int, str, tuple[int, int, int, int]]] = []
        for i, entry in enumerate(entries):
            sid = str(entry["slot_id"])
            bbox = tuple(int(v) for v in entry["bbox"])
            if _is_empty_bottom_slot(f, bbox):
                slots_out[i] = FormationSlotState(
                    slot_id=sid,
                    bbox=bbox,
                    center=_bbox_center(bbox),
                    squad_type=squad_type,
                    student_uid=None,
                    canonical_uid=None,
                    status="EMPTY",
                )
            else:
                pending.append((i, sid, bbox))

        if pending:
            batch_res = matcher.match_slots_batch(f, [p[2] for p in pending], pool_indices=pool, pool_key=squad_type)
            for (i, sid, bbox), res in zip(pending, batch_res):
                slots_out[i] = _result_to_slot_state(
                    sid,
                    bbox,
                    squad_type,
                    res,
                    mb.catalog,
                    is_selected=True,
                    is_leader=_has_leader_badge(f, bbox) if check_leader else False,
                    has_style_badge=_has_bottom_style_arrow(f, bbox),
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
    is_multipage: bool = False,
    skip_dimmed: bool = True,
    bank: MatcherBank | None = None,
) -> tuple[list[FormationSlotState], dict[str, Any]]:
    """Locate and batch-recognize all visible candidate student cards in one frame."""
    f = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    prof_name = f"{mode}_{'compact' if is_compact else 'default'}"
    loc_prof = mb.get_profile(prof_name, server)
    matcher = mb.get_student_matcher("qf_cand", server)
    base_mask = mb.get_static_mask("qf_cand")
    pool = mb.get_squad_pool(matcher, squad_type)

    located: list[LocatedSlot]
    located, loc_info = locate_scrollable_slots(f, loc_prof, is_multipage=is_multipage)

    # First pass: filter empty / dimmed cards and collect FULL slots for one batched GEMM.
    meta_entries: list[tuple[LocatedSlot, bool, bool, bool]] = []
    full_indices: list[int] = []
    for sl in located:
        if sl.status == "SKIPPED_CLIPPED":
            continue
        if sl.status == "CLIPPED" and not include_clipped:
            continue
        if _is_empty_candidate_slot(f, sl.bbox):
            continue
        is_sel, has_other = _read_candidate_badges(f, sl.bbox)
        x1, y1, x2, y2 = sl.bbox
        crop = f[max(0, y1):min(720, y2), max(0, x1):min(1280, x2)]
        dimmed = is_dimmed_student_card(
            crop,
            local_clip=sl.local_clip if sl.status == "CLIPPED" else None,
        )
        idx = len(meta_entries)
        meta_entries.append((sl, is_sel, has_other, dimmed))
        if sl.status == "FULL" and not (skip_dimmed and dimmed):
            full_indices.append(idx)

    batch_map: dict[int, MatchResult] = {}
    if full_indices:
        full_res = matcher.match_slots_batch(
            f,
            [meta_entries[i][0].bbox for i in full_indices],
            pool_indices=pool,
            pool_key=squad_type,
        )
        for i, res in zip(full_indices, full_res):
            batch_map[i] = res

    out: list[FormationSlotState] = []
    for i, (sl, is_sel, has_other, dimmed) in enumerate(meta_entries):
        if skip_dimmed and dimmed:
            out.append(
                FormationSlotState(
                    slot_id=sl.slot_id,
                    bbox=sl.bbox,
                    center=_bbox_center(sl.bbox),
                    squad_type=squad_type,
                    student_uid=None,
                    canonical_uid=None,
                    status="DIMMED",
                    is_selected=is_sel,
                    is_dimmed=True,
                    has_other_squad_badge=has_other,
                    is_clipped=(sl.status == "CLIPPED"),
                )
            )
            continue
        res = batch_map.get(i)
        if res is None:
            eff_mask = make_effective_mask(base_mask, sl.local_clip)
            res = matcher.match_slot(f, sl.bbox, effective_mask_u8=eff_mask, pool_indices=pool, pool_key=squad_type)
        state = _result_to_slot_state(
            sl.slot_id,
            sl.bbox,
            squad_type,
            res,
            mb.catalog,
            is_selected=is_sel,
            is_dimmed=dimmed,
            has_other_squad_badge=has_other,
            is_clipped=(sl.status == "CLIPPED"),
        )
        if dimmed and state.status == "UNKNOWN":
            state.status = "DIMMED"
        out.append(state)
    return out, loc_info


def count_start_skill_slots(frame: np.ndarray) -> int:
    """Count total Start Skill slot boxes (3 on CN QF, 5 on Global/JP QF & FRR)."""
    f = ensure_720p(frame)
    bg = f[470, 720].astype(np.float32)
    count = 0
    for k in range(5):
        xc = 278 + k * 89
        patch = f[435:506, xc - 32:xc + 32].astype(np.float32)
        diff = np.abs(patch - bg).max(axis=2)
        if float((diff > 18.0).mean()) > 0.03:
            count += 1
    return count


def _start_skill_card_yellow_px(frame_720: np.ndarray, cx1: int, cx2: int) -> int:
    left_strip = frame_720[START_SKILL_CARD_Y1 + 4:START_SKILL_CARD_Y2 - 4, max(0, cx1 - 2):min(1280, cx1 + 4)]
    right_strip = frame_720[START_SKILL_CARD_Y1 + 4:START_SKILL_CARD_Y2 - 4, max(0, cx2 - 4):min(1280, cx2 + 2)]
    total = 0
    for strip in (left_strip, right_strip):
        total += int(((strip[:, :, 2] > 220) & (strip[:, :, 1] > 200) & (strip[:, :, 0] < 60)).sum())
    return total


def read_start_skill_cards(
    frame: np.ndarray,
    ordered_team: list[FormationSlotState],
    *,
    anchored_right: bool = False,
) -> list[StartSkillCardState]:
    """Read visible Start Skill cards aligned to the red (STRIKER) and blue (SPECIAL) bars.

    ``ordered_team`` must be ``BottomBarState.ordered_non_empty()`` (STRIKER slots
    left-to-right followed by SPECIAL slots left-to-right). For QF (<= 6 cards),
    ``anchored_right=False`` covers all cards in one frame. For FRR (> 6 cards),
    call once with ``anchored_right=False`` on the left page and once with
    ``anchored_right=True`` after swiping to the right end.
    """
    f = ensure_720p(frame)
    strikers = [(i, s) for i, s in enumerate(ordered_team) if s.squad_type == "Main"]
    specials = [(i, s) for i, s in enumerate(ordered_team) if s.squad_type == "Support"]

    bar = f[148:156, :]
    red_xs = np.where((bar[:, :, 2] > 180) & (bar[:, :, 0] < 80))[1]
    blue_xs = np.where((bar[:, :, 0] > 180) & (bar[:, :, 2] < 80))[1]

    cards: list[StartSkillCardState] = []

    def _append_if_visible(idx: int, slot: FormationSlotState, cx1: int) -> None:
        cx2 = cx1 + START_SKILL_CARD_W
        if cx1 < START_SKILL_VISIBLE_X1 - 4 or cx2 > START_SKILL_VISIBLE_X2 + 4:
            return
        bbox = (cx1, START_SKILL_CARD_Y1, cx2, START_SKILL_CARD_Y2)
        ypx = _start_skill_card_yellow_px(f, cx1, cx2)
        cards.append(
            StartSkillCardState(
                slot_index=idx,
                slot_id=slot.slot_id,
                student_uid=slot.student_uid,
                bbox=bbox,
                center=((cx1 + cx2) // 2, 260),
                is_selected=ypx >= 100,
                yellow_px=ypx,
            )
        )

    if not anchored_right:
        if len(red_xs) and strikers:
            rx1 = int(red_xs.min())
            for k, (idx, sl) in enumerate(strikers):
                _append_if_visible(idx, sl, rx1 + k * START_SKILL_CARD_PITCH)
        if len(blue_xs) and specials:
            bx1 = int(blue_xs.min())
            for k, (idx, sl) in enumerate(specials):
                _append_if_visible(idx, sl, bx1 + k * START_SKILL_CARD_PITCH)
    else:
        if len(red_xs) and strikers:
            rx2 = int(red_xs.max())
            n_s = len(strikers)
            for k, (idx, sl) in enumerate(strikers):
                offset_from_right = n_s - 1 - k
                _append_if_visible(idx, sl, rx2 - START_SKILL_CARD_W - offset_from_right * START_SKILL_CARD_PITCH)
        if len(blue_xs) and specials:
            bx2 = int(blue_xs.max())
            n_b = len(specials)
            for k, (idx, sl) in enumerate(specials):
                offset_from_right = n_b - 1 - k
                _append_if_visible(idx, sl, bx2 - START_SKILL_CARD_W - offset_from_right * START_SKILL_CARD_PITCH)

    cards.sort(key=lambda c: c.slot_index)
    return cards
