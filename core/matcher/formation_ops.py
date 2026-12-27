"""L2 atomic interaction primitives for Quick Formation, FRR, and Start Skills.

Zero ``time.sleep()`` calls: waits reuse stock ``Baas_thread`` throttled screenshots
and ``click(..., duration=...)``. Scrolling uses fixed-step clicks on the right-side
scrollbar track instead of swipe drags (zero inertia, ~1-row overlap).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from core.matcher.catalog import MatcherBank, get_matcher_bank
from core.matcher.formation_matcher import (
    ASSISTANT_TAB_XY, FILTER_CONFIRM_XY, FILTER_RESET_XY, FILTER_TAB_XY, LEFT_PANEL_STYLE_BTN_XY,
    MODAL_CLOSE_XY, MODAL_CONFIRM_XY, MY_STUDENTS_TAB_XY, NOTICE_CONFIRM_XY, SCROLLBAR_MAX_CLICK_Y,
    START_SKILL_CANCEL_XY, START_SKILL_CARD_Y1, START_SKILL_CARD_Y2, START_SKILL_CONFIRM_XY,
    START_SKILL_SWIPE_LEFT_TO_RIGHT, START_SKILL_SWIPE_RIGHT_TO_LEFT, START_SKILL_VISIBLE_X1,
    START_SKILL_VISIBLE_X2, BottomBarState, FormationMode, FormationSlotState, ScrollbarState,
    StartSkillTrayState, ToolbarState, detect_has_assistant_bar, detect_left_panel_style_index,
    extract_bottom_bar_crops, extract_start_skill_upper_crops, get_toolbar_geometry,
    has_left_panel_style_button, has_modal_header_chrome, is_confirm_notice_popup_open,
    is_filter_popup_open, is_formation_screen, is_outer_formation_screen,
    is_start_skill_popup_open,
    is_start_skill_tray_matching, is_transition_or_blank_frame, read_bottom_bar,
    read_candidate_grid, read_scrollbar_state, read_start_skill_cards, read_start_skill_tray,
    read_toolbar_state, read_top_source_tab, verify_start_skill_horizontal_page,
)
from core.matcher.mask_standards import ensure_720p

# Center of the painted scrollbar track (x=1244..1251); Baas_thread.click [-5, +4]
# jitter spans x=1243..1252, so scroll pagination relies on bounded retries.
_SCROLLBAR_CLICK_X = 1248
_SCROLLBAR_JITTER_RETRIES = 2
_TRANSITION_SETTLE_FRAMES = 3
_NOTICE_EXIT_SETTLE_FRAMES = 16

SCAN_STOP_TARGET_FOUND = "TARGET_FOUND"
SCAN_STOP_CONFIRMED_EOF = "CONFIRMED_EOF"
SCAN_STOP_STALLED = "STALLED"
SCAN_STOP_PAGE_BUDGET_EXHAUSTED = "PAGE_BUDGET_EXHAUSTED"
SCAN_STOP_UNCERTAIN_THUMB = "UNCERTAIN_THUMB"


class FormationError(RuntimeError):
    """Structured fail-closed error raised when formation assembly cannot complete."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.details = dict(details or {})
        super().__init__(f"[{code}] {message}")


@dataclass
class PageScanSummary:
    """Termination metadata populated by ``iter_candidate_pages``."""

    pages_scanned: int = 0
    stop_reason: str = SCAN_STOP_TARGET_FOUND
    confirmed_eof: bool = False
    last_frame: np.ndarray | None = None
    last_scrollbar: ScrollbarState | None = None


def _validate_frame(frame: Any) -> np.ndarray:
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or min(frame.shape[:2]) <= 0 or frame.shape[2] < 3:
        raise FormationError("SCREENSHOT_FAILED", "Failed to acquire a valid 3-channel screenshot frame.")
    return ensure_720p(frame)


def _set_cached_frame(baas: Any, value: Any) -> None:
    try:
        baas.latest_img_array = value
    except (AttributeError, TypeError):
        pass


def _current_frame(baas: Any, refresh: bool = False) -> np.ndarray:
    """Acquire a 1280x720 frame via stock ``Baas_thread`` or test fakes.

    Prefers ``get_screenshot_array()`` because stock ``update_screenshot_array()``
    returns ``None`` and silently preserves a stale cache on capture failure.
    """
    if not refresh and getattr(baas, "latest_img_array", None) is not None:
        return _validate_frame(baas.latest_img_array)
    get_arr = getattr(baas, "get_screenshot_array", None)
    if callable(get_arr):
        raw = get_arr()
        if raw is None:
            raise FormationError("SCREENSHOT_FAILED", "get_screenshot_array() returned None.")
        norm = _validate_frame(raw)
        _set_cached_frame(baas, raw)
        return norm
    has_cached = hasattr(baas, "latest_img_array")
    prev_cached = getattr(baas, "latest_img_array", None)
    if has_cached:
        _set_cached_frame(baas, None)
    try:
        res = baas.update_screenshot_array()
        raw = getattr(baas, "latest_img_array", None) if res is None else res
        if raw is None:
            raise FormationError("SCREENSHOT_FAILED", "update_screenshot_array() did not produce a fresh frame.")
        norm = _validate_frame(raw)
    except Exception:
        if has_cached:
            _set_cached_frame(baas, prev_cached)
        raise
    if has_cached and res is not None and getattr(baas, "latest_img_array", None) is None:
        _set_cached_frame(baas, raw)
    return norm


def _tap(baas: Any, xy: tuple[int, int], wait_frames: int = 2) -> np.ndarray:
    """Click a 1280x720 coordinate and advance throttled screenshots."""
    return _burst_tap(baas, (xy,), duration=0.05, settle_duration=0.05, wait_frames=wait_frames)


def _burst_tap(
    baas: Any,
    coords: list[tuple[int, int]] | tuple[tuple[int, int], ...],
    *,
    duration: float = 0.10,
    settle_duration: float = 0.18,
    wait_frames: int = 1,
) -> np.ndarray:
    """Click static 1280x720 coordinates in sequence and capture one frame at the end."""
    if not coords:
        return _current_frame(baas)
    last_idx = len(coords) - 1
    for i, xy in enumerate(coords):
        baas.click(int(xy[0]), int(xy[1]), wait_over=True, duration=settle_duration if i == last_idx else duration)
    frame: np.ndarray | None = None
    for _ in range(max(1, wait_frames)):
        frame = _current_frame(baas, refresh=True)
    assert frame is not None
    return frame


def _resolve_server(baas: Any, server: str | None = None) -> str:
    return server or getattr(baas, "server", None) or getattr(baas, "identifier", None) or "CN"


def _settle_transition_frame(baas: Any, frame: np.ndarray, *, max_settle: int = _TRANSITION_SETTLE_FRAMES) -> np.ndarray:
    """Resample fresh frames while a transition/blank frame is shown without re-clicking."""
    cur = frame
    for _ in range(max_settle):
        if not is_transition_or_blank_frame(cur):
            break
        cur = _current_frame(baas, refresh=True)
    return cur


def _normalized_viewport_diff(prev_frame: np.ndarray, cur_frame: np.ndarray, vp: tuple[int, int, int, int]) -> float:
    """Mean-and-contrast-normalized diff robust to uniform dimming and brightness shifts."""
    x1, y1, x2, y2 = vp
    a, b = prev_frame[y1:y2, x1:x2].astype(np.float32), cur_frame[y1:y2, x1:x2].astype(np.float32)
    if a.size == 0 or b.size == 0 or a.shape != b.shape:
        return 0.0
    std_a, std_b = float(a.std()), float(b.std())
    if std_a < 1.0 or std_b < 1.0:
        return 0.0
    return float(np.abs((a - float(a.mean())) / std_a - (b - float(b.mean())) / std_b).mean() * 0.5 * (std_a + std_b))


def _is_sb_at_bottom(sb: ScrollbarState) -> bool:
    if sb.uncertain:
        return False
    return (not sb.has_scrollbar) or sb.at_bottom or (sb.thumb_y2 is not None and sb.thumb_y2 >= sb.track_y2 - 2)


def _compute_sb_down_click_y(sb: ScrollbarState, fallback_y: int) -> int:
    bottom = min(sb.track_y2, SCROLLBAR_MAX_CLICK_Y)
    if sb.thumb_y2 is None:
        return min(bottom, max(sb.track_y1 + 5, fallback_y))
    low, high = sb.thumb_y2 + 6, bottom - 5
    if low <= high:
        return (low + high) // 2
    return max(sb.thumb_y2 + 1, min(bottom, (sb.thumb_y2 + 1 + bottom) // 2)) if sb.thumb_y2 < bottom else bottom


def _compute_sb_up_click_y(sb: ScrollbarState, fallback_y: int) -> int:
    top = sb.track_y1
    if sb.thumb_y1 is None:
        return max(top, min(sb.track_y2 - 5, fallback_y))
    low, high = top + 6, sb.thumb_y1 - 6
    if low <= high:
        return (low + high) // 2
    return max(top, min(sb.thumb_y1 - 1, (top + sb.thumb_y1 - 1) // 2)) if sb.thumb_y1 > top else top


def _scrollbar_moved(
    prev_frame: np.ndarray,
    cur_frame: np.ndarray,
    prev_sb: ScrollbarState,
    cur_sb: ScrollbarState,
    viewport_rect: tuple[int, int, int, int],
    *,
    direction: Literal["down", "up"],
    min_diff: float,
) -> bool:
    """Verify directional scrollbar movement via thumb position and normalized viewport diff."""
    diff = _normalized_viewport_diff(prev_frame, cur_frame, viewport_rect)
    if prev_sb.thumb_y1 is None or cur_sb.thumb_y1 is None or prev_sb.uncertain or cur_sb.uncertain:
        return diff >= min_diff
    both_y2 = prev_sb.thumb_y2 is not None and cur_sb.thumb_y2 is not None
    if direction == "down":
        expected = cur_sb.thumb_y1 >= prev_sb.thumb_y1 + 2 or (both_y2 and cur_sb.thumb_y2 >= prev_sb.thumb_y2 + 2)
        opposite = cur_sb.thumb_y1 <= prev_sb.thumb_y1 - 2
        near_end = prev_sb.thumb_y2 is not None and prev_sb.thumb_y2 >= prev_sb.track_y2 - 4
    else:
        expected = cur_sb.thumb_y1 <= prev_sb.thumb_y1 - 2 or (both_y2 and cur_sb.thumb_y2 <= prev_sb.thumb_y2 - 2)
        opposite = cur_sb.thumb_y1 >= prev_sb.thumb_y1 + 2
        near_end = prev_sb.thumb_y1 <= prev_sb.track_y1 + 4
    return expected or (near_end and diff >= min_diff and not opposite)


def _read_sb_settled(
    baas: Any, frame: np.ndarray, mode: FormationMode, srv: str, assist: bool,
) -> tuple[np.ndarray, ScrollbarState]:
    sb = read_scrollbar_state(frame, mode, srv, has_assistant_bar=assist)
    if sb.uncertain:
        frame = _current_frame(baas, refresh=True)
        sb = read_scrollbar_state(frame, mode, srv, has_assistant_bar=assist)
    return frame, sb


def _step_scrollbar(
    baas: Any, mode: FormationMode, srv: str, prev: np.ndarray, sb: ScrollbarState, geom: Any,
    *, assist: bool, direction: Literal["down", "up"], min_diff: float,
) -> tuple[np.ndarray, bool]:
    cur, cur_sb = prev, sb
    for _ in range(1 + _SCROLLBAR_JITTER_RETRIES):
        click_y = (
            _compute_sb_down_click_y(cur_sb, geom.sb_down_xy[1])
            if direction == "down"
            else _compute_sb_up_click_y(cur_sb, geom.sb_up_xy[1])
        )
        cur = _tap(baas, (_SCROLLBAR_CLICK_X, click_y), wait_frames=1)
        for is_retry in (False, True):
            cur_sb = read_scrollbar_state(cur, mode, srv, has_assistant_bar=assist)
            if _scrollbar_moved(prev, cur, sb, cur_sb, geom.viewport_rect, direction=direction, min_diff=min_diff):
                return cur, True
            if not is_retry:
                cur = _current_frame(baas, refresh=True)
        at_end = _is_sb_at_bottom(cur_sb) if direction == "down" else cur_sb.at_top
        if cur_sb.uncertain or (not cur_sb.has_scrollbar) or at_end:
            return cur, False
    return cur, False


def _read_stable_source_tab(baas: Any, frame: np.ndarray) -> tuple[np.ndarray, str]:
    cur = read_top_source_tab(frame)
    for _ in range(2):
        if cur != "UNCERTAIN":
            break
        frame = _current_frame(baas, refresh=True)
        cur = read_top_source_tab(frame)
    return frame, cur


def ensure_source_tab(
    baas: Any, mode: FormationMode, source_tab: Literal["MY_STUDENTS", "ASSISTANT"],
    *, server: str | None = None, max_retries: int = 3,
) -> np.ndarray:
    """Ensure the top ``My Students`` / ``Assistant`` switcher matches ``source_tab``."""
    del mode, server
    frame, cur = _read_stable_source_tab(baas, _current_frame(baas))
    if cur == "UNCERTAIN":
        raise FormationError("SOURCE_TAB_UNCERTAIN", f"Top source tab remained UNCERTAIN switching to {source_tab}.")
    if cur == "NONE":
        raise FormationError("ASSISTANT_UNAVAILABLE", "Current modal has no My Students / Assistant top bar.")
    if cur == source_tab:
        return frame
    target_xy = MY_STUDENTS_TAB_XY if source_tab == "MY_STUDENTS" else ASSISTANT_TAB_XY
    for _ in range(max_retries):
        frame = _tap(baas, target_xy, wait_frames=1)
        for is_retry in (False, True):
            cur = read_top_source_tab(frame)
            if cur == source_tab:
                return frame
            if cur == "NONE":
                raise FormationError("ASSISTANT_UNAVAILABLE", "Current modal has no My Students / Assistant top bar.")
            if not is_retry:
                frame = _current_frame(baas, refresh=True)
    raise FormationError("SOURCE_TAB_SWITCH_FAILED", f"Could not switch to {source_tab} source tab (saw {cur}).")


def ensure_tab(
    baas: Any, mode: FormationMode, tab: Literal["STRIKER", "SPECIAL"],
    *, server: str | None = None, max_retries: int = 3,
) -> np.ndarray:
    """Ensure the requested ``STRIKER`` or ``SPECIAL`` tab is active."""
    srv = _resolve_server(baas, server)
    frame = _current_frame(baas)
    assist = detect_has_assistant_bar(frame, mode)
    geom = get_toolbar_geometry(mode, srv, has_assistant_bar=assist)
    target_xy = geom.striker_xy if tab == "STRIKER" else geom.special_xy
    for _ in range(max_retries):
        if read_toolbar_state(frame, mode, srv, has_assistant_bar=assist).active_tab == tab:
            return frame
        frame = _tap(baas, target_xy, wait_frames=1)
        if read_toolbar_state(frame, mode, srv, has_assistant_bar=assist).active_tab != tab:
            frame = _current_frame(baas, refresh=True)
    st = read_toolbar_state(frame, mode, srv, has_assistant_bar=assist)
    if st.active_tab != tab:
        raise FormationError("TAB_SWITCH_FAILED", f"Could not switch to {tab} tab (saw {st.active_tab}).")
    return frame


def reset_tab_scroll_to_top(
    baas: Any, mode: FormationMode, tab: Literal["STRIKER", "SPECIAL"],
    *, server: str | None = None, force_repin: bool = True,
) -> np.ndarray:
    """Snap scroll to Page 1 row 0 and re-pin selected students by toggling tabs."""
    srv = _resolve_server(baas, server)
    if not force_repin:
        frame = ensure_tab(baas, mode, tab, server=srv)
        sb = read_scrollbar_state(frame, mode, srv, has_assistant_bar=detect_has_assistant_bar(frame, mode))
        if (not sb.uncertain) and ((not sb.has_scrollbar) or sb.at_top):
            return frame
    ensure_tab(baas, mode, "SPECIAL" if tab == "STRIKER" else "STRIKER", server=srv)
    return ensure_tab(baas, mode, tab, server=srv)


def reset_dirty_filter(
    baas: Any, mode: FormationMode, *, server: str | None = None, max_retries: int = 3,
) -> np.ndarray:
    """Open the filter modal and press Reset All -> Confirm whenever the funnel is active."""
    srv = _resolve_server(baas, server)
    frame = _current_frame(baas)
    assist = detect_has_assistant_bar(frame, mode)
    geom = get_toolbar_geometry(mode, srv, has_assistant_bar=assist)
    if not is_filter_popup_open(frame) and not read_toolbar_state(frame, mode, srv, has_assistant_bar=assist).filter_active:
        return frame
    for _ in range(max(1, max_retries)):
        if not is_filter_popup_open(frame):
            frame = _settle_transition_frame(baas, _tap(baas, geom.filter_btn_xy, wait_frames=2))
        if not is_filter_popup_open(frame):
            continue
        frame = _tap(baas, FILTER_TAB_XY, wait_frames=1)
        frame = _tap(baas, FILTER_RESET_XY, wait_frames=1)
        frame = _settle_transition_frame(baas, _tap(baas, FILTER_CONFIRM_XY, wait_frames=2))
        blank = is_transition_or_blank_frame(frame)
        popup_open = is_filter_popup_open(frame)
        on_form = is_formation_screen(frame, mode, srv)
        filter_on = read_toolbar_state(frame, mode, srv, has_assistant_bar=assist).filter_active
        if not blank and not popup_open and on_form and not filter_on:
            return frame
        if blank or (not popup_open and not on_form):
            raise FormationError("FILTER_RESET_FAILED", "Unexpected or blank frame after confirming filter reset.")
    raise FormationError("FILTER_RESET_FAILED", "Could not verify filter popup closed with inactive funnel after reset.")


def ensure_clean_compact_desc(
    baas: Any, mode: FormationMode, *, server: str | None = None, read_only: bool = False,
) -> tuple[np.ndarray, ToolbarState]:
    """Ensure compact view (6x3), descending sort, and no active filter."""
    srv = _resolve_server(baas, server)
    frame = _current_frame(baas)
    assist = detect_has_assistant_bar(frame, mode)
    geom = get_toolbar_geometry(mode, srv, has_assistant_bar=assist)
    st = read_toolbar_state(frame, mode, srv, has_assistant_bar=assist)
    if read_only:
        return frame, st
    if st.filter_active:
        frame = reset_dirty_filter(baas, mode, server=srv)
        st = read_toolbar_state(frame, mode, srv, has_assistant_bar=assist)
    for attr, xy, code, msg in (
        ("is_compact", geom.compact_btn_xy, "COMPACT_TOGGLE_FAILED", "Could not switch candidate grid to compact view."),
        ("sort_descending", geom.sort_btn_xy, "SORT_DESC_FAILED", "Could not switch sort direction to descending."),
    ):
        for _ in range(3):
            if getattr(st, attr):
                break
            frame = _tap(baas, xy, wait_frames=2)
            st = read_toolbar_state(frame, mode, srv, has_assistant_bar=assist)
        if not getattr(st, attr):
            raise FormationError(code, msg)
    return frame, st


def page_scrollbar_down(
    baas: Any, mode: FormationMode, prev_frame: np.ndarray,
    *, server: str | None = None, min_diff: float = 2.0, has_assistant_bar: bool | None = None,
) -> tuple[np.ndarray, bool]:
    """Advance the candidate list by one thumb-aware, jitter-safe scrollbar click."""
    srv = _resolve_server(baas, server)
    prev = ensure_720p(prev_frame)
    assist = detect_has_assistant_bar(prev, mode) if has_assistant_bar is None else bool(has_assistant_bar)
    prev, sb = _read_sb_settled(baas, prev, mode, srv, assist)
    if sb.uncertain or (not sb.has_scrollbar) or sb.at_bottom:
        return prev, False
    geom = get_toolbar_geometry(mode, srv, has_assistant_bar=assist)
    return _step_scrollbar(baas, mode, srv, prev, sb, geom, assist=assist, direction="down", min_diff=min_diff)


def scroll_to_top_via_scrollbar(
    baas: Any, mode: FormationMode,
    *, server: str | None = None, max_clicks: int = 25, min_diff: float = 2.0, has_assistant_bar: bool | None = None,
) -> np.ndarray:
    """Click the upper scrollbar track until reaching the top (click-based, jitter-safe)."""
    srv = _resolve_server(baas, server)
    frame = _current_frame(baas)
    assist = detect_has_assistant_bar(frame, mode) if has_assistant_bar is None else bool(has_assistant_bar)
    geom = get_toolbar_geometry(mode, srv, has_assistant_bar=assist)
    for _ in range(max_clicks):
        frame, sb = _read_sb_settled(baas, frame, mode, srv, assist)
        if sb.uncertain or (not sb.has_scrollbar) or sb.at_top:
            return frame
        frame, moved = _step_scrollbar(baas, mode, srv, frame, sb, geom, assist=assist, direction="up", min_diff=min_diff)
        if not moved:
            return frame
    return frame


def classify_scan_eof(
    saw_scrollbar: bool, sb: ScrollbarState, *, modal_valid: bool = True,
) -> tuple[str | None, bool]:
    """Classify terminal scan state; ``stop_reason=None`` means pagination may continue."""
    if not modal_valid:
        return SCAN_STOP_STALLED, False
    if sb.uncertain or (saw_scrollbar and not sb.has_scrollbar):
        return SCAN_STOP_UNCERTAIN_THUMB, False
    if (not sb.has_scrollbar) or sb.at_bottom:
        return SCAN_STOP_CONFIRMED_EOF, True
    return None, False


def iter_candidate_pages(
    baas: Any, mode: FormationMode, tab: Literal["STRIKER", "SPECIAL"],
    *, server: str | None = None, max_pages: int = 30, include_clipped: bool = True,
    source_tab: Literal["MY_STUDENTS", "ASSISTANT", "NONE"] | None = None,
    skip_dimmed: bool = False, has_assistant_bar: bool | None = None,
    bank: MatcherBank | None = None, summary: PageScanSummary | None = None,
) -> Iterator[tuple[int, np.ndarray, ScrollbarState, list[FormationSlotState]]]:
    """Yield candidate grid pages sequentially via jitter-safe scrollbar clicks.

    Populates ``summary`` on every yielded page and exit; caller ``break`` preserves
    ``TARGET_FOUND``. Never clicks the scrollbar after ``max_pages``.
    """
    def _set_stop(reason: str, eof: bool, frame_: np.ndarray | None = None, sb_: ScrollbarState | None = None) -> None:
        if summary is None:
            return
        summary.stop_reason, summary.confirmed_eof = reason, eof
        if frame_ is not None:
            summary.last_frame = frame_
        if sb_ is not None:
            summary.last_scrollbar = sb_

    if summary is not None:
        summary.pages_scanned, summary.stop_reason, summary.confirmed_eof = 0, SCAN_STOP_TARGET_FOUND, False
        summary.last_frame = summary.last_scrollbar = None
    if max_pages <= 0:
        _set_stop(SCAN_STOP_PAGE_BUDGET_EXHAUSTED, False)
        return

    srv = _resolve_server(baas, server)
    mb = bank or get_matcher_bank()
    squad_type: Literal["Main", "Support"] = "Main" if tab == "STRIKER" else "Support"
    if source_tab in ("MY_STUDENTS", "ASSISTANT"):
        ensure_source_tab(baas, mode, source_tab, server=srv)
    elif source_tab == "NONE":
        _, cur_src = _read_stable_source_tab(baas, _current_frame(baas))
        if cur_src == "UNCERTAIN":
            raise FormationError("SOURCE_TAB_UNCERTAIN", "Top source tab remained UNCERTAIN for source_tab='NONE'.")
        if cur_src != "NONE":
            raise FormationError("SOURCE_TAB_MISMATCH", f"Expected no source tab bar ('NONE'), saw {cur_src}.")

    frame = ensure_tab(baas, mode, tab, server=srv)
    assist = detect_has_assistant_bar(frame, mode) if has_assistant_bar is None else bool(has_assistant_bar)
    expected_compact: bool | None = None
    saw_scrollbar = False

    def _validate_chrome(cur_frame: np.ndarray) -> tuple[bool, ToolbarState | None]:
        if not is_formation_screen(cur_frame, mode, srv):
            return False, None
        st_ = read_toolbar_state(cur_frame, mode, srv, has_assistant_bar=assist)
        ok = st_.active_tab == tab and (expected_compact is None or not expected_compact or st_.is_compact)
        return (ok and read_top_source_tab(cur_frame) == source_tab if source_tab is not None else ok), st_

    def _refresh_chrome() -> tuple[np.ndarray, ToolbarState] | None:
        fresh = _current_frame(baas, refresh=True)
        ok, fresh_st = _validate_chrome(fresh)
        if not ok or fresh_st is None:
            _set_stop(SCAN_STOP_STALLED, False, frame_=fresh)
            return None
        return fresh, fresh_st

    for page_idx in range(max_pages):
        if not getattr(baas, "flag_run", True):
            _set_stop(SCAN_STOP_STALLED, False)
            break
        ok, st = _validate_chrome(frame)
        if not ok or st is None:
            refreshed = _refresh_chrome()
            if refreshed is None:
                break
            frame, st = refreshed
        if expected_compact is None:
            expected_compact = st.is_compact

        sb = read_scrollbar_state(frame, mode, srv, has_assistant_bar=assist)
        if sb.uncertain or (saw_scrollbar and not sb.has_scrollbar):
            refreshed = _refresh_chrome()
            if refreshed is None:
                break
            frame, st = refreshed
            sb = read_scrollbar_state(frame, mode, srv, has_assistant_bar=assist)
        if sb.has_scrollbar and not sb.uncertain:
            saw_scrollbar = True
        elif saw_scrollbar and not sb.has_scrollbar:
            # A previously visible scrollbar disappeared mid-scan; never treat as EOF.
            _set_stop(SCAN_STOP_UNCERTAIN_THUMB, False, frame_=frame, sb_=sb)
            break

        slots, _ = read_candidate_grid(
            frame, mode, srv, is_compact=st.is_compact, squad_type=squad_type,
            include_clipped=include_clipped, is_multipage=(page_idx > 0),
            skip_dimmed=skip_dimmed, skip_clipped_rows=False, has_assistant_bar=assist, bank=mb,
        )
        if summary is not None:
            summary.pages_scanned = page_idx + 1
            _set_stop(SCAN_STOP_TARGET_FOUND, False, frame_=frame, sb_=sb)
        yield page_idx, frame, sb, slots

        reason, eof = classify_scan_eof(saw_scrollbar, sb, modal_valid=True)
        if reason is not None:
            _set_stop(reason, eof)
            break
        if page_idx + 1 >= max_pages:
            _set_stop(SCAN_STOP_PAGE_BUDGET_EXHAUSTED, False)
            break

        # Refresh from cache (no extra screenshot) in case caller tapped inside viewport_rect during yield.
        prev = _current_frame(baas, refresh=False) if getattr(baas, "latest_img_array", None) is not None else frame
        nxt, moved = page_scrollbar_down(baas, mode, prev, server=srv, has_assistant_bar=assist)
        cur_sb = read_scrollbar_state(nxt, mode, srv, has_assistant_bar=assist)
        if summary is not None:
            summary.last_frame, summary.last_scrollbar = nxt, cur_sb
        if not moved:
            chrome_ok, _ = _validate_chrome(nxt)
            if not chrome_ok:
                nxt = _current_frame(baas, refresh=True)
                cur_sb = read_scrollbar_state(nxt, mode, srv, has_assistant_bar=assist)
                chrome_ok, _ = _validate_chrome(nxt)
                _set_stop(SCAN_STOP_STALLED, False, frame_=nxt, sb_=cur_sb)
            if not chrome_ok:
                _set_stop(SCAN_STOP_STALLED, False)
                break
            saw_scrollbar = saw_scrollbar or (cur_sb.has_scrollbar and not cur_sb.uncertain)
            reason, eof = classify_scan_eof(saw_scrollbar, cur_sb, modal_valid=True)
            if reason is None and _is_sb_at_bottom(cur_sb):
                reason, eof = SCAN_STOP_CONFIRMED_EOF, True
            _set_stop(reason or SCAN_STOP_STALLED, eof if reason is not None else False)
            break
        saw_scrollbar = saw_scrollbar or (cur_sb.has_scrollbar and not cur_sb.uncertain)
        frame = nxt


def scan_candidate_tab(
    baas: Any, mode: FormationMode, tab: Literal["STRIKER", "SPECIAL"],
    *, server: str | None = None, max_pages: int = 30, stop_when_base_keys: set[str] | None = None,
    include_clipped: bool = True, source_tab: Literal["MY_STUDENTS", "ASSISTANT", "NONE"] | None = None,
    skip_dimmed: bool = False, bank: MatcherBank | None = None,
) -> list[FormationSlotState]:
    """Scan a candidate tab via scrollbar clicks and return deduplicated slots."""
    mb = bank or get_matcher_bank()
    cat = mb.catalog
    seen_canons: set[str] = set()
    seen_base_keys: set[str] = set()
    collected: list[FormationSlotState] = []
    for _idx, _frame, _sb, slots in iter_candidate_pages(
        baas, mode, tab, server=server, max_pages=max_pages, include_clipped=include_clipped,
        source_tab=source_tab, skip_dimmed=skip_dimmed, bank=mb,
    ):
        for sl in slots:
            if sl.canonical_uid and sl.canonical_uid not in seen_canons:
                seen_canons.add(sl.canonical_uid)
                collected.append(sl)
                if sl.student_uid:
                    seen_base_keys.add(cat.dual_form_base_key(sl.student_uid))
        if stop_when_base_keys is not None and stop_when_base_keys.issubset(seen_base_keys):
            break
    return collected


def ensure_left_panel_dual_form(
    baas: Any, target_uid: str, *, server: str | None = None, mode: FormationMode | None = None,
    bottom_slot_id: str | None = None, bank: MatcherBank | None = None, max_toggles: int = 3,
) -> tuple[np.ndarray, bool]:
    """Verify and toggle the open left-panel dual-form student to ``target_uid``."""
    mb = bank or get_matcher_bank()
    cat = mb.catalog
    want_style = cat.student_style_index(target_uid)
    if want_style is None:
        return _current_frame(baas), False
    srv = _resolve_server(baas, server)
    frame = _current_frame(baas)
    if not has_left_panel_style_button(frame):
        raise FormationError(
            "DUAL_FORM_PANEL_CLOSED", f"Dual-form toggle not visible for {target_uid}.", {"target_uid": target_uid},
        )

    def _read_style(cur_frame: np.ndarray) -> int | None:
        matched_uid: str | None = None
        if mode is not None and bottom_slot_id is not None and cat.dual_form_has_distinct_portraits(target_uid):
            bb = read_bottom_bar(cur_frame, mode, srv, bank=mb)
            matched_uid = next((s.student_uid for s in (*bb.strikers, *bb.specials) if s.slot_id == bottom_slot_id), None)
        return detect_left_panel_style_index(cur_frame, target_uid, cat, bottom_slot_matched_uid=matched_uid)

    toggled = False
    for _ in range(max_toggles):
        if _read_style(frame) == want_style:
            return frame, toggled
        frame = _tap(baas, LEFT_PANEL_STYLE_BTN_XY, wait_frames=2)
        toggled = True
    if _read_style(frame) == want_style:
        return frame, toggled
    raise FormationError(
        "DUAL_FORM_SWITCH_FAILED", f"Failed to switch {target_uid} to style {want_style}.",
        {"target_uid": target_uid, "want_style": want_style},
    )


def _start_skill_row_diff(prev_frame: np.ndarray, cur_frame: np.ndarray) -> float:
    rect = (START_SKILL_VISIBLE_X1, START_SKILL_CARD_Y1, START_SKILL_VISIBLE_X2, START_SKILL_CARD_Y2)
    return _normalized_viewport_diff(prev_frame, cur_frame, rect)


def _close_start_skill_popup(
    baas: Any, *, confirm: bool, mode: FormationMode = "qf", server: str | None = None, max_retries: int = 3,
) -> bool:
    """Click Confirm/Cancel and positively verify return to the expected formation modal."""
    srv = _resolve_server(baas, server)
    close_xy = START_SKILL_CONFIRM_XY if confirm else START_SKILL_CANCEL_XY
    for _ in range(max(1, max_retries)):
        cur = _settle_transition_frame(baas, _tap(baas, close_xy, wait_frames=1))
        for is_retry in (False, True):
            if is_transition_or_blank_frame(cur):
                return False
            if (not is_start_skill_popup_open(cur)) and is_formation_screen(cur, mode, srv):
                return True
            if not is_start_skill_popup_open(cur):
                return False
            if not is_retry:
                cur = _settle_transition_frame(baas, _current_frame(baas, refresh=True))
    return False


@dataclass
class _StartSkillSession:
    baas: Any
    physical_slots: list[FormationSlotState]
    bottom_crops: dict[str, np.ndarray]
    want_order: list[int]
    want_slot_ids: list[str]
    needs_scroll: bool
    frame: np.ndarray
    on_right_page: bool = False
    capacity: int = 0
    all_crops: dict[str, np.ndarray] = field(default_factory=dict)
    pages: dict[bool, dict[int, Any]] = field(default_factory=dict)

    def _collect_crops(self, right: bool) -> None:
        self.all_crops.update(extract_start_skill_upper_crops(self.frame, self.physical_slots, anchored_right=right))

    def read_tray(self, right: bool | None = None) -> StartSkillTrayState:
        r = self.on_right_page if right is None else right
        self._collect_crops(r)
        return read_start_skill_tray(self.frame, self.physical_slots, anchored_right=r, upper_crops=self.all_crops)

    def read_page(self, right: bool | None = None) -> dict[int, Any]:
        r = self.on_right_page if right is None else right
        self._collect_crops(r)
        page_map = {c.slot_index: c for c in read_start_skill_cards(self.frame, self.physical_slots, anchored_right=r)}
        self.pages[r] = page_map
        return page_map

    def tray_matches(self, tray: StartSkillTrayState) -> bool:
        return tray.capacity == self.capacity and is_start_skill_tray_matching(tray, self.want_slot_ids)

    def has_offpage_selection(self, tray: StartSkillTrayState) -> bool:
        return (not tray.confident) or any(sid is not None for sid in tray.slot_ids[:self.capacity])

    def scroll_to(self, right: bool) -> None:
        if right == self.on_right_page:
            return
        swipe_args = START_SKILL_SWIPE_RIGHT_TO_LEFT if right else START_SKILL_SWIPE_LEFT_TO_RIGHT
        prev = self.frame
        for _ in range(3):
            self.baas.swipe(*swipe_args, duration=0.35, post_sleep_time=0.5)
            for _ in range(2):
                cand = _settle_transition_frame(self.baas, _current_frame(self.baas, refresh=True))
                if not is_transition_or_blank_frame(cand) and verify_start_skill_horizontal_page(
                    cand, self.physical_slots, expected_right=right, bottom_crops=self.bottom_crops or None,
                ) and (self.bottom_crops or _start_skill_row_diff(prev, cand) >= 3.0):
                    self.frame, self.on_right_page = cand, right
                    self._collect_crops(right)
                    return
        raise FormationError(
            "START_SKILL_SWIPE_FAILED",
            f"Swipe to {'right' if right else 'left'} Start Skill page did not change visible cards.",
            {"target_right": right},
        )

    def clear_visible(self, right: bool) -> dict[int, Any]:
        page_map = self.read_page(right)
        to_clear = [c.center for c in page_map.values() if c.is_selected]
        if to_clear:
            self.frame = _burst_tap(self.baas, to_clear, duration=0.10, settle_duration=0.18, wait_frames=1)
            page_map = self.read_page(right)
            for c in list(page_map.values()):
                if c.is_selected:
                    self.frame = _tap(self.baas, c.center, wait_frames=1)
            page_map = self.read_page(right)
        return page_map

    def tap_card_safe(self, slot_idx: int, page_map: dict[int, Any]) -> dict[int, Any]:
        card = page_map.get(slot_idx)
        if card is None:
            raise FormationError("START_SKILL_VERIFY_FAILED", f"Card slot {slot_idx} not visible.", {"slot_index": slot_idx})
        self.frame = _tap(self.baas, card.center, wait_frames=1)
        for is_retry in (False, True):
            page_map = self.read_page()
            if page_map.get(slot_idx) and page_map[slot_idx].is_selected:
                return page_map
            if not is_retry:  # Settle once before re-tapping so a slow UI update is never toggled off.
                self.frame = _current_frame(self.baas, refresh=True)
        self.frame = _tap(self.baas, card.center, wait_frames=1)
        return self.read_page()

    def _ensure_visible(self, slot_idx: int, rank_idx: int) -> dict[int, Any]:
        cur_map = self.pages.get(self.on_right_page, {})
        if slot_idx not in cur_map and self.needs_scroll:
            self.scroll_to(not self.on_right_page)
            cur_map = self.read_page()
        if slot_idx not in cur_map:
            details = {"slot_index": slot_idx, "rank": rank_idx + 1}
            raise FormationError("START_SKILL_VERIFY_FAILED", f"Card slot {slot_idx} not visible.", details)
        return cur_map

    def _clear_page_and_refresh(self, right: bool) -> StartSkillTrayState:
        self.clear_visible(right)
        return self.read_tray(right)

    def _clear_both_pages(self, start_right: bool) -> StartSkillTrayState:
        tray = self._clear_page_and_refresh(start_right)
        if self.needs_scroll and self.has_offpage_selection(tray):
            self.scroll_to(not start_right)
            tray = self._clear_page_and_refresh(self.on_right_page)
        return tray

    def sequential_reapply(self) -> StartSkillTrayState:
        self._clear_both_pages(self.on_right_page)
        for rank_idx, slot_idx in enumerate(self.want_order):
            cur_map = self.tap_card_safe(slot_idx, self._ensure_visible(slot_idx, rank_idx))
            if not (cur_map.get(slot_idx) and cur_map[slot_idx].is_selected):
                break
            expected_id = self.physical_slots[slot_idx].slot_id
            for is_retry in (False, True):
                t = self.read_tray()
                if not t.confident or (len(t.slot_ids) > rank_idx and t.slot_ids[rank_idx] == expected_id):
                    break
                if is_retry:
                    return t
                self.frame = _current_frame(self.baas, refresh=True)
        return self.read_tray()

    def apply_ordered(self) -> StartSkillTrayState:
        tray = self._clear_both_pages(False)
        if not self.want_order:
            return tray
        if not self.needs_scroll:
            coords = [self._ensure_visible(idx, rank)[idx].center for rank, idx in enumerate(self.want_order)]
            self.frame = _burst_tap(self.baas, coords, duration=0.12, settle_duration=0.18, wait_frames=1)
            tray = self.read_tray(False)
        else:
            pos = 0
            while pos < len(self.want_order):
                cur_map = self._ensure_visible(self.want_order[pos], pos)
                batch: list[int] = []
                while pos + len(batch) < len(self.want_order) and self.want_order[pos + len(batch)] in cur_map:
                    batch.append(self.want_order[pos + len(batch)])
                expected_ids = [self.physical_slots[i].slot_id for i in batch]
                if len(batch) == 1:
                    cur_map = self.tap_card_safe(batch[0], cur_map)
                else:
                    coords = [cur_map[i].center for i in batch]
                    self.frame = _burst_tap(self.baas, coords, duration=0.12, settle_duration=0.18, wait_frames=1)
                    cur_map = self.read_page()
                ok = False
                for is_retry in (False, True):
                    tray = self.read_tray()
                    ok = all(cur_map.get(i) and cur_map[i].is_selected for i in batch) and (
                        not tray.confident or list(tray.slot_ids[pos:pos + len(batch)]) == expected_ids
                    )
                    if ok or is_retry:
                        break
                    self.frame = _current_frame(self.baas, refresh=True)
                    cur_map = self.read_page()
                if not ok:
                    return self.sequential_reapply()
                pos += len(batch)
        if not self.tray_matches(tray):
            self.frame = _current_frame(self.baas, refresh=True)
            tray = self.read_tray()
            if not self.tray_matches(tray):
                return self.sequential_reapply()
        return tray


def configure_start_skills(
    baas: Any, mode: FormationMode, bottom_bar: BottomBarState, target_uids: list[str],
    *, server: str | None = None, confirm: bool = False, bank: MatcherBank | None = None,
) -> tuple[list[str], int]:
    """Open the Start Skill popup, apply ordered ``target_uids``, verify tray and close."""
    srv = _resolve_server(baas, server)
    cat = (bank or get_matcher_bank()).catalog
    frame = _current_frame(baas)
    geom = get_toolbar_geometry(mode, srv, has_assistant_bar=detect_has_assistant_bar(frame, mode))

    physical_slots = [*bottom_bar.strikers, *bottom_bar.specials]  # Preserves EMPTY holes (6 QF, 10 FRR).
    base_key_to_idx = {
        cat.dual_form_base_key(sl.student_uid): idx
        for idx, sl in enumerate(physical_slots) if sl.status != "EMPTY" and sl.student_uid
    }
    want_order: list[int] = []
    for uid in target_uids:
        bk = cat.dual_form_base_key(uid)
        if bk not in base_key_to_idx:
            raise FormationError("START_SKILL_NOT_IN_TEAM", f"Start skill {uid} is not in team.", {"uid": uid})
        if base_key_to_idx[bk] not in want_order:
            want_order.append(base_key_to_idx[bk])
    want_slot_ids = [physical_slots[i].slot_id for i in want_order]

    ctx = {"mode": mode, "server": srv}
    has_populated = any(sl.student_uid is not None for sl in physical_slots)
    if is_start_skill_popup_open(frame):
        if not _close_start_skill_popup(baas, confirm=False, mode=mode, server=srv, max_retries=3):
            raise FormationError("START_SKILL_CLOSE_FAILED", "Could not close open Start Skill popup.", {**ctx, "confirm": False})
        frame = _current_frame(baas)
    if has_populated and not is_formation_screen(frame, mode, srv):
        raise FormationError("NOT_FORMATION_SCREEN", f"Expected active {mode.upper()} formation screen.", ctx)
    bottom_crops = extract_bottom_bar_crops(frame, physical_slots)
    if has_populated and not bottom_crops:
        raise FormationError("START_SKILL_WINDOW_MISMATCH", "Could not capture bottom-bar reference crops.", ctx)

    for _ in range(3):
        if is_start_skill_popup_open(frame):
            break
        frame = _tap(baas, geom.start_skill_btn_xy, wait_frames=1)
        if not is_start_skill_popup_open(frame):
            frame = _current_frame(baas, refresh=True)
    if not is_start_skill_popup_open(frame):
        raise FormationError("START_SKILL_OPEN_FAILED", "Could not open Start Skill popup.")

    try:
        if has_populated:
            for is_retry in (False, True):
                if verify_start_skill_horizontal_page(frame, physical_slots, expected_right=False, bottom_crops=bottom_crops):
                    break
                if is_retry:
                    raise FormationError("START_SKILL_WINDOW_MISMATCH", "Initial Start Skill cards mismatch team.", ctx)
                frame = _settle_transition_frame(baas, _current_frame(baas, refresh=True))

        session = _StartSkillSession(
            baas=baas, physical_slots=physical_slots, bottom_crops=bottom_crops,
            want_order=want_order, want_slot_ids=want_slot_ids,
            needs_scroll=(mode == "frr") and (len(physical_slots) > 6), frame=frame,
        )
        for is_retry in (False, True):
            tray = session.read_tray(False)
            if tray.capacity is not None and tray.capacity > 0:
                break
            if is_retry:
                cap_info = {"mode": mode, "tray_capacity": tray.capacity}
                raise FormationError("START_SKILL_CAPACITY_UNKNOWN", "Could not determine tray capacity.", cap_info)
            session.frame = _current_frame(baas, refresh=True)
        session.capacity = tray.capacity
        n_want = len(want_order)
        if n_want > session.capacity:
            msg = f"Requested {n_want} > capacity {session.capacity}."
            raise FormationError("START_SKILL_EXCEEDS_CAPACITY", msg, {"requested": n_want, "capacity": session.capacity})

        if not session.tray_matches(tray):
            tray = session.apply_ordered()
            if not session.tray_matches(tray):
                session.frame = _current_frame(baas, refresh=True)
                tray = session.read_tray()
            if not session.tray_matches(tray):
                actual = tray.slot_ids[:session.capacity]
                mismatch = {"expected_slot_ids": want_slot_ids, "actual_slot_ids": list(tray.slot_ids),
                            "confident": tray.confident, "scores": list(tray.scores), "capacity": session.capacity}
                msg = f"Tray mismatch: expected {want_slot_ids}, got {actual} (confident={tray.confident})."
                raise FormationError("START_SKILL_VERIFY_FAILED", msg, mismatch)

        verified_ids = list(tray.slot_ids[:len(want_slot_ids)])
        if not _close_start_skill_popup(baas, confirm=confirm, mode=mode, server=srv, max_retries=3):
            action = "Confirm" if confirm else "Cancel"
            raise FormationError("START_SKILL_CLOSE_FAILED", f"Failed to close popup ({action}).", {**ctx, "confirm": confirm})
        return verified_ids, session.capacity
    except Exception as exc:
        if not (isinstance(exc, FormationError) and exc.code == "START_SKILL_CLOSE_FAILED" and not confirm):
            try:
                if is_start_skill_popup_open(_current_frame(baas, refresh=True)):
                    _close_start_skill_popup(baas, confirm=False, mode=mode, server=srv, max_retries=2)
            except FormationError:
                pass
        raise


def _is_valid_modal_exit_frame(cur: np.ndarray, mode: FormationMode, server: str) -> bool:
    """Positively verify ``cur`` shows an unobstructed outer squad/formation screen."""
    return (
        not is_transition_or_blank_frame(cur) and not is_start_skill_popup_open(cur)
        and not is_filter_popup_open(cur) and not is_confirm_notice_popup_open(cur)
        and not is_formation_screen(cur, None, server)
        and not has_modal_header_chrome(cur) and bool(is_outer_formation_screen(cur, mode, server))
    )


def _confirm_cross_squad_notice(
    baas: Any, *, mode: FormationMode, server: str, code: str, details: dict[str, Any],
) -> bool:
    """Accept the cross-squad member-transfer Notice popup and verify modal exit."""
    for _ in range(2):
        cur = _tap(baas, NOTICE_CONFIRM_XY, wait_frames=1)
        still_notice = True
        for sample in range(_TRANSITION_SETTLE_FRAMES + 1):
            if sample:
                cur = _current_frame(baas, refresh=True)
            if _is_valid_modal_exit_frame(cur, mode, server):
                return True
            if is_start_skill_popup_open(cur) or is_filter_popup_open(cur):
                raise FormationError(code, "Unexpected popup after confirming cross-squad Notice.", details)
            still_notice = still_notice and is_confirm_notice_popup_open(cur)
            if not still_notice:
                break
        if still_notice:
            continue
        # Notice dismissed: allow extra frames for server save, modal close, and outer reload.
        for _ in range(_NOTICE_EXIT_SETTLE_FRAMES):
            cur = _current_frame(baas, refresh=True)
            if _is_valid_modal_exit_frame(cur, mode, server):
                return True
            if is_start_skill_popup_open(cur) or is_filter_popup_open(cur):
                raise FormationError(code, "Unexpected popup after confirming cross-squad Notice.", details)
        raise FormationError(code, "Unexpected or blank frame after confirming cross-squad Notice.", details)
    raise FormationError(code, "Cross-squad Notice popup remained open after Confirm.", details)


def close_formation_modal(
    baas: Any, *, confirm: bool = False, mode: FormationMode = "qf", server: str | None = None, max_retries: int = 3,
) -> bool:
    """Close the outer QF/FRR modal and positively verify return to the outer screen."""
    srv = _resolve_server(baas, server)
    code, action = ("CONFIRM_FAILED", "Confirm") if confirm else ("MODAL_CLOSE_FAILED", "Close")
    details = {"confirm": confirm, "mode": mode, "server": srv}
    frame = _current_frame(baas)
    if confirm and is_confirm_notice_popup_open(frame):
        return _confirm_cross_squad_notice(baas, mode=mode, server=srv, code=code, details=details)
    if not is_formation_screen(frame, mode, srv):
        if confirm:
            raise FormationError(code, "Formation modal is not open; refusing to click Confirm blindly.", details)
        if not _is_valid_modal_exit_frame(frame, mode, srv):
            frame = _settle_transition_frame(baas, frame)
            if not _is_valid_modal_exit_frame(frame, mode, srv):
                raise FormationError(code, "Cannot verify formation modal is closed.", details)
        return True
    target_xy, attempts = (MODAL_CONFIRM_XY if confirm else MODAL_CLOSE_XY), max(1, max_retries)
    for _ in range(attempts):
        cur = _tap(baas, target_xy, wait_frames=1)
        # The closing animation can still match the whole modal. Only repeat
        # a tap if the same modal stayed positively visible throughout.
        still_open = True
        for sample in range(_TRANSITION_SETTLE_FRAMES + 1):
            if sample:
                cur = _current_frame(baas, refresh=True)
            if _is_valid_modal_exit_frame(cur, mode, srv):
                return True
            if is_confirm_notice_popup_open(cur):
                if confirm:
                    return _confirm_cross_squad_notice(baas, mode=mode, server=srv, code=code, details=details)
                raise FormationError(code, f"Notice popup after {action}; refusing to repeat.", details)
            if is_start_skill_popup_open(cur) or is_filter_popup_open(cur):
                raise FormationError(code, f"Popup after {action}; refusing to repeat.", details)
            still_open = still_open and is_formation_screen(cur, mode, srv)
        if not still_open:
            raise FormationError(code, f"Unexpected or blank frame after {action}; refusing to repeat.", details)
    raise FormationError(code, f"Formation modal remained open after {action} ({attempts} attempts).", details)
