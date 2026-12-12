from __future__ import annotations

import re

from core import color, image, picture
from core.exception import FunctionCallTimeout
from module import main_story
from module.activities.activity_utils import check_sweep_availability

SUPPORTED_SERVERS = frozenset({"CN", "JP", "Global"})

MAIN_PAGE_EVENT_RECAP_BUTTON = {
    "CN": (1062, 560),
    "JP": (1062, 622),
    "Global": (1062, 622),
}

STORY_TAB_CLICK_POS = {
    "CN": (90, 217),
    "JP": (106, 217),
    "Global": (106, 217),
}

SORT_DROPDOWN_POS = {
    "CN": (1065, 108),
    "JP": (1095, 108),
    "Global": (1095, 108),
}

UNFINISHED_RADIO_POS = {
    "CN": (531, 190),
    "JP": (805, 185),
    "Global": (805, 185),
}

DISPLAY_SETTING_CONFIRM_POS = {
    "CN": (700, 604),
    "JP": (760, 600),
    "Global": (760, 600),
}

SORT_TOGGLE_POS = {
    "CN": (1204, 106),
    "JP": (1204, 106),
    "Global": (1204, 106),
}

FIRST_CARD_POS = {
    "CN": (685, 223),
    "JP": (685, 223),
    "Global": (685, 223),
}

EVENT_RECAP_GRID_AREA = (575, 155, 1215, 655)
GRID_COL_X = (685, 900, 1115)
GRID_ROW_Y = (223, 405, 575)

STAGE_LIST_COMPARE_AREA = (680, 160, 1210, 680)
STAGE_ENTER_SEARCH_AREA = (1060, 145, 1200, 685)
STAGE_LOCK_SEARCH_AREA = (1095, 150, 1165, 680)

EVENT_SWITCH_CLICK_POS = (96, 215)
# Bottom-left static event title logo (far from the tap ripple at (96, 215) and below speech bubbles).
EVENT_SWITCH_DIFF_AREA = (175, 480, 485, 595)

MAX_ARCHIVED_EVENTS = 100
MAX_STAGE_LOOP_STEPS = 100
MAX_LINKED_EVENT_SWITCHES = 20


def _select_grid_card(self, card_index: int) -> tuple[int, int] | None:
    """Resolve click coordinates for the card at `card_index`, scrolling only if beyond the top 3x3 grid."""
    if card_index == 0:
        return FIRST_CARD_POS[self.server]
    row, col = divmod(card_index, len(GRID_COL_X))
    if row < len(GRID_ROW_Y):
        return (GRID_COL_X[col], GRID_ROW_Y[row])
    extra_rows = row - (len(GRID_ROW_Y) - 1)
    for _ in range(extra_rows):
        if not self.flag_run:
            return None
        if not image.swipe_and_check_changed(
            self, 900, 575, 900, 405, EVENT_RECAP_GRID_AREA, duration=0.4, post_sleep_time=0.6
        ):
            return None
    return (GRID_COL_X[col], GRID_ROW_Y[-1])


def implement(self) -> bool:
    """Push unfinished archived event stories by filtering 'Unfinished' and clearing from the first card."""
    if self.server not in SUPPORTED_SERVERS:
        self.logger.warning(f"Event recap story is not supported on server: {self.server}")
        return True

    self.logger.info("Pushing Event Recap Stories.")
    self.to_main_page()
    to_event_recap_story(self, skip_first_screenshot=True)

    cleared_count = 0
    skipped_count = 0
    card_index = 0

    for _ in range(MAX_ARCHIVED_EVENTS):
        if not self.flag_run:
            return False

        # Live CN/JP/Global verification confirmed 'Unfinished' + 'asc' places unfinished events first
        # and moves completed events to the bottom.
        ensure_unfinished_sort(self, direction="asc")
        if not self.flag_run:
            return False

        card_pos = _select_grid_card(self, card_index)
        if not self.flag_run:
            return False
        if card_pos is None:
            self.logger.info(
                f"Reached end of archived event grid (cleared_in_run={cleared_count}, skipped={skipped_count})."
            )
            return True

        card_x, card_y = card_pos
        self.logger.info(
            f"Entering archived event card #{card_index + 1} @ ({card_x}, {card_y}) [sort=asc]"
        )
        status = clear_single_archived_event(self, card_x, card_y)

        if not self.flag_run or status == "stopped":
            return False
        if status == "inadequate_ap":
            self.logger.warning("Stopping event recap story due to inadequate AP.")
            to_event_recap_story(self, skip_first_screenshot=True)
            return True

        if status == "already_cleared":
            to_event_recap_story(self, skip_first_screenshot=True)
            self.logger.info(
                f"All event recap stories cleared (cleared_in_run={cleared_count}, skipped={skipped_count})."
            )
            return True

        if status == "cleared":
            cleared_count += 1
            self.logger.info(f"Archived event story cleared (count={cleared_count}).")
            to_event_recap_story(self, skip_first_screenshot=True)
            continue

        skipped_count += 1
        card_index += 1
        self.logger.warning(
            f"Archived event card #{card_index} could not be cleared (reason: {status}); skipping to next card."
        )
        to_event_recap_story(self, skip_first_screenshot=True)

    self.logger.warning("Reached maximum archived event count limit; stopping.")
    return bool(self.flag_run)


def _common_popup_rgb_reactions() -> dict[str, tuple[int, int]]:
    return {
        "reward_acquired": (640, 100),
        "level_up": (640, 200),
        "relationship_rank_up": (640, 360),
        "story_spoiler_warning": (772, 658),
    }


def _common_popup_img_reactions() -> dict[str, tuple[int, int]]:
    return {
        "event_recap_display-setting": (1211, 88),
        "main_page_get-character": (640, 360),
        "activity_play-guide": (1184, 152),
        "normal_task_help": (1017, 131),
        "activity_task-info": (1128, 141),
        "normal_task_task-info": (1126, 115),
        "main_story_episode-info": (917, 161),
        "purchase_ap_notice": (919, 168),
        "purchase_ap_notice-localized": (919, 168),
        "plot_skip-plot-notice": (766, 520),
        "plot_skip-plot-button": (1213, 116),
        "plot_menu": (1205, 34),
        "activity_fight-success-confirm": (640, 663),
        "activity_story-fight-success-confirm": (640, 663),
        "main_story_fight-confirm": (1168, 659),
        "normal_task_fight-confirm": (1168, 659),
        "normal_task_fail-confirm": (643, 658),
        "normal_task_prize-confirm": (776, 655),
        "normal_task_task-finish": (1038, 662),
        "normal_task_fight-complete-confirm": (1160, 666),
        "normal_task_reward-acquired-confirm": (800, 660),
    }


def to_event_recap_story(self, skip_first_screenshot: bool = False) -> None:
    """Navigate from main page, business page, or inside an archived event to Event Recap -> Event Stories."""
    rgb_possibles = {
        "main_page": MAIN_PAGE_EVENT_RECAP_BUTTON[self.server],
        "formation_edit1": (57, 38),
        "formation_edit2": (57, 38),
        "formation_edit3": (57, 38),
        "formation_edit4": (57, 38),
        **_common_popup_rgb_reactions(),
    }
    img_possibles = {
        **_common_popup_img_reactions(),
        "normal_task_formation-menu": (57, 38),
        "activity_formation": (57, 38),
        "activity_unit-formation": (57, 38),
        "activity_self-formation": (57, 38),
        "plot_formation": (57, 38),
        "plot_self-formation": (57, 38),
        "main_page_bus": (57, 38),
        "activity_menu": (57, 38),
        **picture.GAME_ONE_TIME_POP_UPS[self.server],
    }
    picture.co_detect(
        self,
        None,
        rgb_possibles,
        "event_recap_menu",
        img_possibles,
        skip_first_screenshot=skip_first_screenshot,
    )

    tab_possibles = {
        "event_recap_story-tab-not-chosen": STORY_TAB_CLICK_POS[self.server],
        "event_recap_display-setting": (1211, 88),
    }
    picture.co_detect(
        self,
        None,
        None,
        "event_recap_story-tab-chosen",
        tab_possibles,
        skip_first_screenshot=True,
    )


def ensure_unfinished_sort(self, direction: str = "asc") -> None:
    """Ensure 'Unfinished' sort mode and sort direction purely via feature-driven co_detect."""
    if direction not in ("asc", "desc"):
        raise ValueError(f"Unsupported sort direction: {direction}")

    # Ordered from deepest modal state back to grid state so co_detect advances or retries cleanly.
    sort_mode_reactions = {
        "event_recap_unfinished-radio-chosen": DISPLAY_SETTING_CONFIRM_POS[self.server],
        "event_recap_display-setting": UNFINISHED_RADIO_POS[self.server],
        "event_recap_story-tab-chosen": SORT_DROPDOWN_POS[self.server],
    }
    picture.co_detect(
        self,
        None,
        None,
        "event_recap_sort-unfinished",
        sort_mode_reactions,
        skip_first_screenshot=True,
        time_out=20,
    )

    opposite = "desc" if direction == "asc" else "asc"
    target_arrow = f"event_recap_sort-{direction}"
    opposite_arrow = f"event_recap_sort-{opposite}"
    picture.co_detect(
        self,
        None,
        None,
        target_arrow,
        {
            opposite_arrow: SORT_TOGGLE_POS[self.server],
            "event_recap_display-setting": (1211, 88),
        },
        skip_first_screenshot=True,
        time_out=10,
    )


def enter_archived_event_card(self, click_x: int, click_y: int, enter_timeout: int = 60) -> str:
    """Click the target archived event card via co_detect until the archived event lobby opens."""
    rgb_possibles = _common_popup_rgb_reactions()
    img_possibles = {
        **_common_popup_img_reactions(),
        "event_recap_story-tab-chosen": (click_x, click_y),
    }
    try:
        return picture.co_detect(
            self,
            None,
            rgb_possibles,
            "activity_menu",
            img_possibles,
            skip_first_screenshot=True,
            time_out=enter_timeout,
        )
    except FunctionCallTimeout:
        self.logger.warning("Timed out entering archived event lobby from card.")
        return "unsupported"


def _has_locked_story_stage(self) -> bool:
    """Return True if any locked stage padlock icon is visible in the archived story stage list."""
    return bool(
        image.get_image_all_appear_position(self, "event_recap_stage-locked", STAGE_LOCK_SEARCH_AREA, 0.8)
    )


def _has_switch_event_button(self) -> bool:
    """Return True if the dual-event 'Event Switch' circular badge is present in the lobby."""
    return bool(image.compare_image(self, "event_recap_switch-event"))


def _switch_linked_event(self) -> bool:
    """Click the dual-event switch badge and settle the linked sub-event lobby."""
    self.logger.info(f"Switching linked archived sub-event @ {EVENT_SWITCH_CLICK_POS}.")
    changed = image.click_and_wait_change(
        self,
        EVENT_SWITCH_CLICK_POS[0],
        EVENT_SWITCH_CLICK_POS[1],
        area=EVENT_SWITCH_DIFF_AREA,
        max_checks=12,
        diff_threshold=20.0,
    )
    if not self.flag_run or not changed:
        return False
    page = to_archived_event_lobby(self, skip_first_screenshot=True, enter_timeout=30)
    if page != "activity_menu":
        return False
    image.wait_region_settle(
        self,
        STAGE_LIST_COMPARE_AREA,
        max_checks=6,
        stable_checks=2,
        diff_threshold=1.0,
    )
    return bool(self.flag_run)


def clear_single_archived_event(self, click_x: int, click_y: int) -> str:
    """Enter one archived event card and push all story stages, including linked dual-event sides."""
    page = enter_archived_event_card(self, click_x, click_y, enter_timeout=60)
    if page == "unsupported":
        return "unsupported"

    any_progress = False
    other_side_pending = False
    last_side_progress = False
    switches = 0

    for _ in range(MAX_LINKED_EVENT_SWITCHES + 1):
        side_status, side_progress = _clear_current_event_side(self)
        if side_progress:
            any_progress = True

        if side_status in ("stopped", "inadequate_ap", "battle_failed", "unsupported", "stage_limit"):
            return side_status

        if side_status == "exited_to_recap":
            return "cleared" if any_progress else "already_cleared"

        if side_status == "locked":
            if not _has_switch_event_button(self) or switches >= MAX_LINKED_EVENT_SWITCHES:
                self.logger.warning("Archived event has remaining locked stages with no further switch available.")
                return "blocked_by_locked_stage"
            if switches > 0 and not side_progress and not last_side_progress:
                self.logger.warning("Linked archived sub-events are both locked with no progress; stopping card.")
                return "blocked_by_locked_stage"
            other_side_pending = True
            last_side_progress = side_progress
            if not _switch_linked_event(self):
                return "stopped" if not self.flag_run else "blocked_by_locked_stage"
            switches += 1
            continue

        # Current side has zero remaining unlocked un-cleared stages and zero locked stages.
        if other_side_pending:
            if side_progress and _has_switch_event_button(self) and switches < MAX_LINKED_EVENT_SWITCHES:
                other_side_pending = False
                last_side_progress = True
                if not _switch_linked_event(self):
                    return "stopped" if not self.flag_run else "blocked_by_locked_stage"
                switches += 1
                continue
            return "blocked_by_locked_stage"

        return "cleared" if any_progress else "already_cleared"

    return "blocked_by_locked_stage"


def _clear_current_event_side(self) -> tuple[str, bool]:
    """Push all unlocked story stages in the currently open archived event lobby.

    Returns (status, made_progress), where status is one of:
    'cleared', 'already_cleared', 'locked', 'exited_to_recap',
    'stopped', 'inadequate_ap', 'battle_failed', 'unsupported', 'stage_limit'.
    """
    ensure_archived_story_tab(self)

    cleared_stages: set[str] = set()
    attempted_stages: set[str] = set()
    scroll_index = 0
    awaiting_unlock = False
    saw_locked = False

    def _select_next_stage() -> tuple[tuple[int, int] | None, str | None]:
        buttons = _find_visible_story_buttons(self)
        for idx, (bx, by) in enumerate(buttons):
            if _is_stage_row_three_star(self, bx, by):
                continue
            stage_id = _read_stage_id(self, bx, by, scroll_index, idx)
            if stage_id in cleared_stages or stage_id in attempted_stages:
                continue
            return (bx, by), stage_id
        return None, None

    for _ in range(MAX_STAGE_LOOP_STEPS):
        if not self.flag_run:
            return "stopped", bool(attempted_stages)

        if awaiting_unlock:
            # Wait for post-clear padlock-unlock / auto-scroll animation to reveal the next stage
            # (or for the stage list region to settle) before deciding to swipe.
            image.wait_region_settle(
                self,
                STAGE_LIST_COMPARE_AREA,
                predicate=lambda: _select_next_stage()[0] is not None,
                max_checks=15,
                stable_checks=6,
                diff_threshold=0.5,
            )
            awaiting_unlock = False
            if not self.flag_run:
                return "stopped", bool(attempted_stages)

        buttons = _find_visible_story_buttons(self)
        if not buttons and not attempted_stages and scroll_index == 0:
            # A newly entered archived event plays a ~1.5s white padlock-unlock glow over Stage 01's
            # Enter button right after Play Guide closes; wait until the button becomes readable.
            image.wait_region_settle(
                self,
                STAGE_LIST_COMPARE_AREA,
                predicate=lambda: bool(_find_visible_story_buttons(self)),
                max_checks=15,
                stable_checks=4,
                diff_threshold=0.5,
            )
            if not self.flag_run:
                return "stopped", False
            buttons = _find_visible_story_buttons(self)
            if not buttons:
                if _has_locked_story_stage(self):
                    return "locked", False
                self.logger.warning("No standard story stage buttons found in archived event.")
                return "unsupported", False

        target_button, target_stage_id = _select_next_stage()

        if target_button is not None and target_stage_id is not None:
            bx, by = target_button
            modal = open_story_stage_modal(self, bx, by)
            if modal is None:
                return "unsupported", bool(attempted_stages)

            if check_sweep_availability(self, modal) == "sss":
                self.logger.info(f"Archived story stage {target_stage_id} already cleared.")
                cleared_stages.add(target_stage_id)
                page = to_archived_event_lobby(self, skip_first_screenshot=True)
                if page == "event_recap_menu":
                    return "exited_to_recap", bool(attempted_stages)
                if page == "unsupported":
                    return "unsupported", bool(attempted_stages)
                continue

            self.logger.info(f"Starting archived story stage {target_stage_id}.")
            attempted_stages.add(target_stage_id)
            saw_locked = False
            outcome = run_story_episode(self, modal)
            if outcome == "inadequate_ap":
                return "inadequate_ap", bool(attempted_stages)
            if outcome == "battle_failed":
                return "battle_failed", bool(attempted_stages)

            page = to_archived_event_lobby(self, skip_first_screenshot=True)
            if page == "event_recap_menu":
                return "exited_to_recap", True
            if page == "unsupported":
                return "unsupported", True
            ensure_archived_story_tab(self)
            awaiting_unlock = True
            continue

        if not image.compare_image(self, "activity_menu"):
            page = to_archived_event_lobby(self, skip_first_screenshot=True, enter_timeout=30)
            if page == "event_recap_menu":
                return "exited_to_recap", bool(attempted_stages)
            if page != "activity_menu":
                return "unsupported", bool(attempted_stages)
            continue

        if _has_locked_story_stage(self):
            saw_locked = True

        if image.swipe_and_check_changed(
            self, 907, 560, 907, 220, STAGE_LIST_COMPARE_AREA, duration=0.4, post_sleep_time=0.8
        ):
            scroll_index += 1
        else:
            if saw_locked or _has_locked_story_stage(self):
                return "locked", bool(attempted_stages)
            return ("cleared" if attempted_stages else "already_cleared"), bool(attempted_stages)

    self.logger.warning("Reached stage loop limit inside archived event.")
    return "stage_limit", bool(attempted_stages)


def to_archived_event_lobby(
    self, skip_first_screenshot: bool = False, enter_timeout: int = 120
) -> str:
    """Settle popups/dialogues and return to the archived event lobby (or Event Recap if exited)."""
    img_ends = ["activity_menu", "event_recap_menu"]
    try:
        return picture.co_detect(
            self,
            None,
            _common_popup_rgb_reactions(),
            img_ends,
            _common_popup_img_reactions(),
            skip_first_screenshot=skip_first_screenshot,
            time_out=enter_timeout,
        )
    except FunctionCallTimeout:
        self.logger.warning("Timed out waiting for archived event lobby.")
        return "unsupported"


def ensure_archived_story_tab(self) -> None:
    """Select the Story sub-tab if the archived event displays multi-section tabs."""
    if image.compare_image(self, "activity_story-not-chosen-0") or image.compare_image(
        self, "activity_story-not-chosen-1"
    ):
        img_possibles = {
            "activity_story-not-chosen-0": (844, 89),
            "activity_story-not-chosen-1": (936, 89),
        }
        img_ends = ["activity_story-chosen-0", "activity_story-chosen-1"]
        try:
            picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot=True, time_out=10)
        except FunctionCallTimeout:
            self.logger.warning("Timed out switching archived event to story tab.")


def _find_visible_story_buttons(self) -> list[tuple[int, int]]:
    raw_positions = image.get_image_all_appear_position(
        self, "activity_story-enter-task-button", STAGE_ENTER_SEARCH_AREA, 0.8
    )
    distinct: list[tuple[int, int]] = []
    for bx, by in sorted(raw_positions, key=lambda pos: (pos[1], pos[0])):
        if by < 150 or by > 635:
            continue
        if any(abs(by - prev_y) < 25 for _, prev_y in distinct):
            continue
        distinct.append((bx, by))
    return distinct


def _read_stage_id(self, bx: int, by: int, scroll_index: int, row_index: int) -> str:
    if getattr(self, "ocr", None) is not None:
        region = (max(0, bx - 387), max(0, by - 6), bx - 337, min(720, by + 22))
        raw = str(
            self.ocr.get_region_res(self, region, "en-us", "Event Recap Story Stage", "0123456789l")
        )
        normalized = raw.replace("l", "1").strip()
        match = re.search(r"\d{1,2}", normalized)
        if match is not None:
            return f"{int(match.group(0)):02d}"
    return f"s{scroll_index}_r{row_index}"


def _is_stage_row_three_star(self, bx: int, by: int) -> bool:
    star_offsets = (-379, -363, -347)
    star_y = by + 40
    if star_y >= 715:
        return False
    return all(
        color.rgb_in_range(self, bx + dx, star_y, 220, 255, 185, 255, 0, 125)
        for dx in star_offsets
    )


def open_story_stage_modal(self, bx: int, by: int) -> str | None:
    """Click an archived story stage's Enter button and wait for its task/episode modal."""
    img_possibles = {"activity_menu": (bx + 34, by + 22)}
    img_ends = [
        "activity_task-info",
        "normal_task_task-info",
        "main_story_episode-info",
    ]
    try:
        return picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot=True, time_out=15)
    except FunctionCallTimeout:
        self.logger.warning(f"Timed out opening story stage modal @ ({bx + 34}, {by + 22}).")
        return None


def run_story_episode(self, modal_type: str) -> str:
    """Start an archived story episode, skip dialogue, and complete any fixed or own-unit battle."""
    formation_screens = (
        "formation_edit1",
        "normal_task_formation-menu",
        "activity_unit-formation",
        "activity_formation",
        "activity_self-formation",
        "plot_formation",
        "plot_self-formation",
    )
    rgb_possibles = {
        "formation_edit2": (74, 195),
        "formation_edit3": (74, 195),
        "formation_edit4": (74, 195),
        "story_spoiler_warning": (772, 658),
    }
    # Never include activity_menu in img_ends: after skipping pre-battle dialogue, the game briefly
    # flashes activity_menu before entering the formation screen.
    img_possibles = {
        "main_page_get-character": (640, 360),
        "plot_skip-plot-notice": (766, 520),
        "plot_skip-plot-button": (1213, 116),
        "plot_menu": (1205, 34),
        "activity_task-info": (940, 538),
        "normal_task_task-info": (940, 538),
        "main_story_episode-info": (629, 518),
        "activity_story-fight-success-confirm": (640, 663),
        "activity_fight-success-confirm": (640, 663),
    }
    rgb_ends = [
        "formation_edit1",
        "fighting_feature",
        "reward_acquired",
    ]
    img_ends = [
        "purchase_ap_notice",
        "purchase_ap_notice-localized",
        *formation_screens[1:],
    ]
    timeout = 30 if modal_type == "main_story_episode-info" else 120
    try:
        res = picture.co_detect(
            self,
            rgb_ends,
            rgb_possibles,
            img_ends,
            img_possibles,
            skip_first_screenshot=True,
            time_out=timeout,
        )
    except FunctionCallTimeout:
        if image.compare_image(self, "activity_menu") or image.compare_image(self, "event_recap_menu"):
            self.logger.info("Story episode returned directly to lobby without battle or reward popup.")
            return "ok"
        raise

    if res in ("purchase_ap_notice", "purchase_ap_notice-localized"):
        return "inadequate_ap"
    if res == "reward_acquired":
        return "ok"
    if res == "fighting_feature":
        main_story.set_acc_and_auto(self)
        return _wait_story_battle_end(self)
    if res in formation_screens:
        return _start_and_finish_story_battle(self, res)
    return "ok"


def _start_and_finish_story_battle(self, initial_screen: str) -> str:
    rgb_possibles = {"formation_edit1": (1156, 659)}
    img_possibles = {
        "normal_task_formation-menu": (1156, 659),
        "activity_unit-formation": (1156, 659),
        "activity_self-formation": (1156, 659),
        "activity_formation": (1156, 659),
        "plot_formation": (1157, 651),
        "plot_self-formation": (1157, 651),
        "normal_task_present": (640, 519),
        "normal_task_teleport-notice": (886, 165),
    }
    rgb_ends = ["fighting_feature"]
    img_ends = [
        "normal_task_fight-confirm",
        "normal_task_fail-confirm",
        "activity_fight-success-confirm",
        "activity_story-fight-success-confirm",
    ]
    pop_ups = {"activity_choose-buff": (644, 570)}

    # Keep a shorter timeout on plot_self-formation so an empty team falls back to auto-formation promptly,
    # while giving standard formation screens enough time for cold battle-asset loads.
    start_timeout = 15 if initial_screen == "plot_self-formation" else 40
    try:
        ret = picture.co_detect(
            self,
            rgb_ends,
            rgb_possibles,
            img_ends,
            img_possibles,
            skip_first_screenshot=True,
            pop_ups_img_reactions=pop_ups,
            time_out=start_timeout,
        )
    except FunctionCallTimeout:
        if initial_screen == "plot_self-formation":
            self.logger.info("Plot self-formation appears empty; invoking auto formation selection.")
            main_story.auto_choose_formation(self, skip_first_screenshot=False)
            ret = picture.co_detect(
                self,
                rgb_ends,
                rgb_possibles,
                img_ends,
                img_possibles,
                skip_first_screenshot=True,
                pop_ups_img_reactions=pop_ups,
                time_out=25,
            )
        else:
            raise

    if ret == "normal_task_fail-confirm":
        return "battle_failed"
    if ret != "fighting_feature":
        return "ok"

    main_story.set_acc_and_auto(self)
    return _wait_story_battle_end(self)


def _wait_story_battle_end(self) -> str:
    rgb_ends = ["reward_acquired"]
    img_ends = [
        "normal_task_fight-confirm",
        "normal_task_fail-confirm",
        "activity_fight-success-confirm",
        "activity_story-fight-success-confirm",
        "main_story_fight-confirm",
        "plot_menu",
        "activity_menu",
        "event_recap_menu",
    ]
    img_possibles = {
        "main_page_get-character": (640, 360),
    }
    pop_ups = {"activity_choose-buff": (644, 570)}
    res = picture.co_detect(
        self,
        rgb_ends,
        None,
        img_ends,
        img_possibles,
        skip_first_screenshot=False,
        pop_ups_img_reactions=pop_ups,
        time_out=300,
    )
    if res == "normal_task_fail-confirm":
        return "battle_failed"
    return "ok"
