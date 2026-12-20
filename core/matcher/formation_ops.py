"""L2 atomic interaction primitives for Quick Formation, FRR, and Start Skills.

Zero ``time.sleep()`` calls: all frame waits reuse ``baas.update_screenshot_array()``
(throttled by ``Screenshot.ensure_interval()``) and ``click(..., duration=...)``.
Scrolling uses fixed-step clicks on the right-side Unity scrollbar track instead
of swipe drags (zero inertia, zero accidental card tap, ~1-row overlap).
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np

from core.matcher.catalog import MatcherBank, get_matcher_bank
from core.matcher.formation_matcher import (
    FILTER_CONFIRM_XY,
    FILTER_RESET_XY,
    FILTER_TAB_XY,
    LEFT_PANEL_STYLE_BTN_XY,
    MODAL_CLOSE_XY,
    MODAL_CONFIRM_XY,
    START_SKILL_CANCEL_XY,
    START_SKILL_CONFIRM_XY,
    START_SKILL_SWIPE_LEFT_TO_RIGHT,
    START_SKILL_SWIPE_RIGHT_TO_LEFT,
    BottomBarState,
    FormationMode,
    FormationSlotState,
    ToolbarState,
    count_start_skill_slots,
    detect_left_panel_style_index,
    get_toolbar_geometry,
    has_left_panel_style_button,
    is_filter_popup_open,
    is_start_skill_popup_open,
    read_bottom_bar,
    read_candidate_grid,
    read_start_skill_cards,
    read_toolbar_state,
)
from core.matcher.mask_standards import ensure_720p


class FormationError(RuntimeError):
    """Structured fail-closed error raised when formation assembly cannot complete."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.details = dict(details or {})
        super().__init__(f"[{code}] {message}")


def _tap(baas: Any, xy: tuple[int, int], wait_frames: int = 2) -> np.ndarray:
    """Click a 1280x720 coordinate and advance throttled screenshots."""
    baas.click(int(xy[0]), int(xy[1]), wait_over=True, duration=0.05)
    frame = baas.latest_img_array
    for _ in range(max(1, wait_frames)):
        frame = baas.update_screenshot_array()
    return ensure_720p(frame)


def _current_frame(baas: Any, refresh: bool = False) -> np.ndarray:
    if refresh or getattr(baas, "latest_img_array", None) is None:
        return ensure_720p(baas.update_screenshot_array())
    return ensure_720p(baas.latest_img_array)


def _viewport_diff(prev_frame: np.ndarray, cur_frame: np.ndarray, vp: tuple[int, int, int, int]) -> float:
    x1, y1, x2, y2 = vp
    a = prev_frame[y1:y2, x1:x2].astype(np.float32)
    b = cur_frame[y1:y2, x1:x2].astype(np.float32)
    return float(np.abs(a - b).mean())


def ensure_tab(
    baas: Any,
    mode: FormationMode,
    tab: Literal["STRIKER", "SPECIAL"],
    *,
    server: str | None = None,
    max_retries: int = 3,
) -> np.ndarray:
    """Ensure the requested ``STRIKER`` or ``SPECIAL`` tab is active."""
    srv = server or getattr(baas, "server", "CN")
    geom = get_toolbar_geometry(mode, srv)
    target_xy = geom.striker_xy if tab == "STRIKER" else geom.special_xy
    frame = _current_frame(baas)
    for _ in range(max_retries):
        st = read_toolbar_state(frame, mode, srv)
        if st.active_tab == tab:
            return frame
        frame = _tap(baas, target_xy, wait_frames=2)
    st = read_toolbar_state(frame, mode, srv)
    if st.active_tab != tab:
        raise FormationError("TAB_SWITCH_FAILED", f"Could not switch to {tab} tab (saw {st.active_tab}).")
    return frame


def reset_tab_scroll_to_top(
    baas: Any,
    mode: FormationMode,
    tab: Literal["STRIKER", "SPECIAL"],
    *,
    server: str | None = None,
) -> np.ndarray:
    """Snap scroll to Page 1 row 0 and re-pin selected students by toggling tabs."""
    other: Literal["STRIKER", "SPECIAL"] = "SPECIAL" if tab == "STRIKER" else "STRIKER"
    ensure_tab(baas, mode, other, server=server)
    return ensure_tab(baas, mode, tab, server=server)


def reset_dirty_filter(
    baas: Any,
    mode: FormationMode,
    *,
    server: str | None = None,
    max_retries: int = 3,
) -> np.ndarray:
    """Open the filter modal and press Reset All -> Confirm whenever the funnel is active."""
    srv = server or getattr(baas, "server", "CN")
    geom = get_toolbar_geometry(mode, srv)
    frame = _current_frame(baas)
    if not read_toolbar_state(frame, mode, srv).filter_active:
        return frame

    for _ in range(max_retries):
        if not is_filter_popup_open(frame):
            frame = _tap(baas, geom.filter_btn_xy, wait_frames=2)
        if not is_filter_popup_open(frame):
            continue
        # Ensure we are on the Filter tab (not Sort) before pressing Reset All.
        frame = _tap(baas, FILTER_TAB_XY, wait_frames=1)
        frame = _tap(baas, FILTER_RESET_XY, wait_frames=1)
        frame = _tap(baas, FILTER_CONFIRM_XY, wait_frames=2)
        if not read_toolbar_state(frame, mode, srv).filter_active:
            return frame

    raise FormationError("FILTER_RESET_FAILED", "Filter funnel remained active after Reset All -> Confirm.")


def ensure_clean_compact_desc(
    baas: Any,
    mode: FormationMode,
    *,
    server: str | None = None,
    read_only: bool = False,
) -> tuple[np.ndarray, ToolbarState]:
    """Ensure compact view (6x3), descending sort, and no active filter."""
    srv = server or getattr(baas, "server", "CN")
    geom = get_toolbar_geometry(mode, srv)
    frame = _current_frame(baas)
    st = read_toolbar_state(frame, mode, srv)
    if read_only:
        return frame, st

    if st.filter_active:
        frame = reset_dirty_filter(baas, mode, server=srv)
        st = read_toolbar_state(frame, mode, srv)

    for _ in range(3):
        if st.is_compact:
            break
        frame = _tap(baas, geom.compact_btn_xy, wait_frames=2)
        st = read_toolbar_state(frame, mode, srv)
    if not st.is_compact:
        raise FormationError("COMPACT_TOGGLE_FAILED", "Could not switch candidate grid to compact view.")

    for _ in range(3):
        if st.sort_descending:
            break
        frame = _tap(baas, geom.sort_btn_xy, wait_frames=2)
        st = read_toolbar_state(frame, mode, srv)
    if not st.sort_descending:
        raise FormationError("SORT_DESC_FAILED", "Could not switch sort direction to descending.")

    return frame, st


def page_scrollbar_down(
    baas: Any,
    mode: FormationMode,
    prev_frame: np.ndarray,
    *,
    server: str | None = None,
    min_diff: float = 2.0,
) -> tuple[np.ndarray, bool]:
    """Advance the candidate list by one fixed scrollbar-track click.

    Returns ``(new_frame, moved)`` where ``moved=False`` indicates EOF.
    """
    srv = server or getattr(baas, "server", "CN")
    geom = get_toolbar_geometry(mode, srv)
    cur = _tap(baas, geom.sb_down_xy, wait_frames=2)
    diff = _viewport_diff(prev_frame, cur, geom.viewport_rect)
    return cur, diff >= min_diff


def scroll_to_top_via_scrollbar(
    baas: Any,
    mode: FormationMode,
    *,
    server: str | None = None,
    max_clicks: int = 25,
    min_diff: float = 2.0,
) -> np.ndarray:
    """Click the upper scrollbar track until reaching the top (used when preserving state)."""
    srv = server or getattr(baas, "server", "CN")
    geom = get_toolbar_geometry(mode, srv)
    frame = _current_frame(baas)
    no_move = 0
    for _ in range(max_clicks):
        nxt = _tap(baas, geom.sb_up_xy, wait_frames=2)
        if _viewport_diff(frame, nxt, geom.viewport_rect) < min_diff:
            no_move += 1
            if no_move >= 2:
                return nxt
        else:
            no_move = 0
        frame = nxt
    return frame


def scan_candidate_tab(
    baas: Any,
    mode: FormationMode,
    tab: Literal["STRIKER", "SPECIAL"],
    *,
    server: str | None = None,
    max_pages: int = 30,
    stop_when_base_keys: set[str] | None = None,
    include_clipped: bool = False,
    bank: MatcherBank | None = None,
) -> list[FormationSlotState]:
    """Scan a candidate tab sequentially via scrollbar clicks (pure read of roster).

    Returns deduplicated ``FormationSlotState`` entries (first seen wins) keyed by
    canonical UID. Stops early once every key in ``stop_when_base_keys`` is found.
    """
    srv = server or getattr(baas, "server", "CN")
    mb = bank or get_matcher_bank()
    cat = mb.catalog
    squad_type: Literal["Main", "Support"] = "Main" if tab == "STRIKER" else "Support"
    frame = ensure_tab(baas, mode, tab, server=srv)
    st = read_toolbar_state(frame, mode, srv)

    seen_canons: set[str] = set()
    seen_base_keys: set[str] = set()
    collected: list[FormationSlotState] = []
    no_move_streak = 0

    for page_idx in range(max_pages):
        if not getattr(baas, "flag_run", True):
            break
        slots, _ = read_candidate_grid(
            frame,
            mode,
            srv,
            is_compact=st.is_compact,
            squad_type=squad_type,
            include_clipped=include_clipped,
            is_multipage=(page_idx > 0),
            bank=mb,
        )
        for sl in slots:
            if sl.canonical_uid and sl.canonical_uid not in seen_canons:
                seen_canons.add(sl.canonical_uid)
                collected.append(sl)
                if sl.student_uid:
                    seen_base_keys.add(cat.dual_form_base_key(sl.student_uid))
        if stop_when_base_keys is not None and stop_when_base_keys.issubset(seen_base_keys):
            break
        nxt, moved = page_scrollbar_down(baas, mode, frame, server=srv)
        if not moved:
            no_move_streak += 1
            if no_move_streak >= 2:
                break
        else:
            no_move_streak = 0
        frame = nxt
    return collected


def ensure_left_panel_dual_form(
    baas: Any,
    target_uid: str,
    *,
    server: str | None = None,
    mode: FormationMode | None = None,
    bottom_slot_id: str | None = None,
    bank: MatcherBank | None = None,
    max_toggles: int = 3,
) -> tuple[np.ndarray, bool]:
    """Verify and toggle the open left-panel dual-form student to ``target_uid``.

    Returns ``(frame, toggled)`` where ``toggled`` is True if the style button was clicked.
    """
    mb = bank or get_matcher_bank()
    cat = mb.catalog
    want_style = cat.student_style_index(target_uid)
    if want_style is None:
        return _current_frame(baas), False

    srv = server or getattr(baas, "server", "CN")
    frame = _current_frame(baas)
    if not has_left_panel_style_button(frame):
        raise FormationError(
            "DUAL_FORM_PANEL_CLOSED",
            f"Left-side dual-form toggle button not visible when configuring {target_uid}.",
            {"target_uid": target_uid},
        )

    toggled = False
    for _ in range(max_toggles):
        matched_bottom_uid: str | None = None
        if mode is not None and bottom_slot_id is not None and cat.dual_form_has_distinct_portraits(target_uid):
            bb = read_bottom_bar(frame, mode, srv, bank=mb)
            for s in (*bb.strikers, *bb.specials):
                if s.slot_id == bottom_slot_id:
                    matched_bottom_uid = s.student_uid
                    break
        cur_style = detect_left_panel_style_index(
            frame,
            target_uid,
            cat,
            bottom_slot_matched_uid=matched_bottom_uid,
        )
        if cur_style == want_style:
            return frame, toggled
        frame = _tap(baas, LEFT_PANEL_STYLE_BTN_XY, wait_frames=2)
        toggled = True

    raise FormationError(
        "DUAL_FORM_SWITCH_FAILED",
        f"Failed to switch {target_uid} to style index {want_style}.",
        {"target_uid": target_uid, "want_style": want_style},
    )


def configure_start_skills(
    baas: Any,
    mode: FormationMode,
    bottom_bar: BottomBarState,
    target_uids: list[str],
    *,
    server: str | None = None,
    confirm: bool = False,
    bank: MatcherBank | None = None,
) -> tuple[list[str], int]:
    """Open the Start Skill popup and apply exact-set selection ``target_uids``.

    Returns ``(selected_slot_ids, max_available_slots)``.
    Always unselects unwanted skills before selecting new ones so the 3- or 5-slot
    cap is never hit mid-update. Closes via Confirm only when ``confirm=True`` and
    verification succeeds; otherwise closes via Cancel.
    """
    srv = server or getattr(baas, "server", "CN")
    mb = bank or get_matcher_bank()
    cat = mb.catalog
    geom = get_toolbar_geometry(mode, srv)

    ordered = bottom_bar.ordered_non_empty()
    base_key_to_idx: dict[str, int] = {}
    for idx, sl in enumerate(ordered):
        if sl.student_uid:
            base_key_to_idx[cat.dual_form_base_key(sl.student_uid)] = idx

    want_indices: set[int] = set()
    for uid in target_uids:
        bk = cat.dual_form_base_key(uid)
        if bk not in base_key_to_idx:
            raise FormationError(
                "START_SKILL_NOT_IN_TEAM",
                f"Requested start skill {uid} is not present in the assembled team.",
                {"uid": uid},
            )
        want_indices.add(base_key_to_idx[bk])

    # Open popup.
    frame = _current_frame(baas)
    for _ in range(3):
        if is_start_skill_popup_open(frame):
            break
        frame = _tap(baas, geom.start_skill_btn_xy, wait_frames=2)
    if not is_start_skill_popup_open(frame):
        raise FormationError("START_SKILL_OPEN_FAILED", "Could not open Start Skill popup.")

    try:
        max_slots = count_start_skill_slots(frame)
        if max_slots <= 0:
            max_slots = 5 if mode == "frr" else 3
        if len(want_indices) > max_slots:
            raise FormationError(
                "START_SKILL_LIMIT_EXCEEDED",
                f"Requested {len(want_indices)} start skills, but UI allows at most {max_slots}.",
                {"requested": len(want_indices), "max_slots": max_slots},
            )

        needs_scroll = len(ordered) > 6
        selected_state: dict[int, bool] = {}

        def _sync_visible(anchored_right: bool, *, unselect_only: bool = False, select_only: bool = False) -> None:
            nonlocal frame
            cards = read_start_skill_cards(frame, ordered, anchored_right=anchored_right)
            for c in cards:
                selected_state[c.slot_index] = c.is_selected
                want = c.slot_index in want_indices
                if c.is_selected and not want and not select_only:
                    frame = _tap(baas, c.center, wait_frames=1)
                    selected_state[c.slot_index] = False
                elif (not c.is_selected) and want and not unselect_only:
                    frame = _tap(baas, c.center, wait_frames=1)
                    selected_state[c.slot_index] = True

        # Pass 1 (left page): remove unwanted first.
        on_right_page = False
        _sync_visible(anchored_right=False, unselect_only=True)
        if not needs_scroll:
            _sync_visible(anchored_right=False, select_only=True)
        else:
            # Swipe to right page: remove unwanted, then select wanted on right page.
            baas.swipe(*START_SKILL_SWIPE_RIGHT_TO_LEFT, duration=0.35, post_sleep_time=0.5)
            frame = _current_frame(baas, refresh=True)
            on_right_page = True
            _sync_visible(anchored_right=True, unselect_only=True)
            _sync_visible(anchored_right=True, select_only=True)
            # If any wanted index on the left page is still unselected, swipe back left.
            missing_left = [i for i in want_indices if not selected_state.get(i, False)]
            if missing_left:
                baas.swipe(*START_SKILL_SWIPE_LEFT_TO_RIGHT, duration=0.35, post_sleep_time=0.5)
                frame = _current_frame(baas, refresh=True)
                on_right_page = False
                _sync_visible(anchored_right=False, select_only=True)

        # Re-read the active page so verification reflects actual rendered borders.
        for c in read_start_skill_cards(frame, ordered, anchored_right=on_right_page):
            selected_state[c.slot_index] = c.is_selected

        actual_indices = {i for i, on in selected_state.items() if on}
        if actual_indices != want_indices:
            raise FormationError(
                "START_SKILL_VERIFY_FAILED",
                f"Start skill mismatch: expected indices {sorted(want_indices)}, got {sorted(actual_indices)}.",
                {"expected": sorted(want_indices), "actual": sorted(actual_indices)},
            )

        selected_slot_ids = [ordered[i].slot_id for i in sorted(actual_indices)]
        _tap(baas, START_SKILL_CONFIRM_XY if confirm else START_SKILL_CANCEL_XY, wait_frames=2)
        return selected_slot_ids, max_slots
    except Exception:
        # Never leave the Start Skill popup dangling on error.
        cur = _current_frame(baas, refresh=True)
        if is_start_skill_popup_open(cur):
            _tap(baas, START_SKILL_CANCEL_XY, wait_frames=2)
        raise


def close_formation_modal(baas: Any, *, confirm: bool = False) -> np.ndarray:
    """Close the outer Quick Formation / FRR modal via Confirm or Cancel (X)."""
    return _tap(baas, MODAL_CONFIRM_XY if confirm else MODAL_CLOSE_XY, wait_frames=2)
