from __future__ import annotations

import unicodedata

from core.image import compare_image, search_in_area
from core.position import has_template
from core.utils import is_android_native_capture
from module.explore_tasks.task_utils import *

MISSION_TAB_IMAGES = [
    "activity_mission-chosen-0",
    "activity_mission-chosen-1",
    "activity_mission-chosen-2",
]

_SSS_STATE_LABELS = {
    "sss": "***",
    "pass": "**-",
    "no-pass": "---",
    "unknown": "???",
}

_STAR_ITEM_LABELS = {
    1: "*",
    0: "-",
    -1: "?",
}

_CHALLENGE_STATE_LABELS = {
    1: "O",
    0: "X",
    "no-challenge": "/",
    -1: "?",
}


# korean 11 will be recognized as ll
def ocr_str_replace_func(st):
    return st.replace("l", "1")


# activity config
def get_stage_data(self):
    json_path = 'src/explore_task_data/activities/' + self.current_game_activity + '.json'
    with open(json_path, 'r') as f:
        stage_data = json.load(f)
    return stage_data


def _open_activity_from_lobby(self, region):
    self.to_main_page()
    if self.server == "CN":
        # Some reruns have no banner. Match the active countdown on the same slide as the event logo.
        check_countdown = has_template(self.identifier, "activity_time-left")
        pending = {"activity_enter1", "activity_time-left" if check_countdown else "activity_enter3"}
        deadline = time.monotonic() + 25
        while self.flag_run and time.monotonic() < deadline:
            if color.match_rgb_feature(self, "main_page"):
                if check_countdown:
                    if compare_image(self, "activity_enter1", threshold=0.9) and search_in_area(
                        self, "activity_time-left", (1100, 130, 1230, 160), threshold=0.85
                    ):
                        break
                else:
                    # The lobby icon and banner rotate independently.
                    pending = {key for key in pending if not compare_image(self, key, threshold=0.9)}
                    if not pending:
                        break
            self.update_screenshot_array()
        else:
            if self.flag_run:
                self.logger.warning(
                    f"Skipping CN activity {self.current_game_activity}: lobby did not match "
                    f"{sorted(pending)} within 25s. Check the active event and BAAS updates."
                )
            return False
    to_activity(self, region, True)
    return True


def to_activity(self, region=None, skip_first_screenshot=False):
    rgb_possibles = {
        "reward_acquired": (640, 100),
        "level_up": (640, 200),
        "relationship_rank_up": (640, 360),
    }
    img_possibles = {
        "main_page_get-character": (640, 360),
        "activity_enter1": (1196, 195),
        "activity_enter2": (100, 149),
        "activity_enter3": (218, 530),
        'activity_fight-success-confirm': (640, 663),
        'activity_story-fight-success-confirm': (640, 663),
        "plot_menu": (1205, 34),
        "plot_skip-plot-button": (1213, 116),
        "purchase_ap_notice": (919, 168),
        'purchase_ap_notice-localized': (919, 168),
        "plot_skip-plot-notice": (766, 520),
        "activity_get-collectable-item1": (508, 505),
        "activity_get-collectable-item2": (505, 537),
        "normal_task_help": (1017, 131),
        "activity_task-info": (1128, 141),
        "normal_task_task-info": (1126, 115),
        "normal_task_challenge-menu": (640, 490),
        "activity_play-guide": (1184, 152),
        'main_story_fight-confirm': (1168, 659),
        "main_story_episode-info": (917, 161),
        'normal_task_prize-confirm': (776, 655),
        'normal_task_fail-confirm': (643, 658),
        'normal_task_task-finish': (1038, 662),
        'normal_task_fight-confirm': (1168, 659),
        "normal_task_sweep-complete": (643, 585),
        "normal_task_start-sweep-notice": (887, 164),
        'normal_task_skip-sweep-complete': (643, 506),
        'normal_task_fight-complete-confirm': (1160, 666),
        'normal_task_reward-acquired-confirm': (800, 660),
        "activity_exchange-confirm": (673, 603),
    }
    if self.server == "CN" and is_android_native_capture():
        img_possibles["activity_reward-acquired"] = rgb_possibles["reward_acquired"]

    # Lobby pop-ups: dismiss main-page pop-ups that block entering activity on CN
    # (mirrors SERVER_MAIN_PAGE_IMG_REACTIONS['CN'], excluding auth-timeout notice)
    if self.server == "CN":
        img_possibles.update(
            {
                "main_page_news": (1142, 104),
                "main_page_news2": (1142, 104),
                "main_page_event-ending-notice": (925, 119),
                "main_page_net-work-unstable": (753, 500),
                "main_page_fail-to-load-game-resources": (740, 437),
            }
        )
    img_ends = "activity_menu"
    picture.co_detect(self, None, rgb_possibles, img_ends, img_possibles, skip_first_screenshot=skip_first_screenshot)
    if region is None:
        return True

    img_possibles = {
        "story": {
            "activity_story-not-chosen-0": (844, 89),
            "activity_story-not-chosen-1": (936, 89),
        },
        "mission": {
            "activity_mission-not-chosen-0": (1028, 91),
            "activity_mission-not-chosen-1": (1200, 91),
            "activity_mission-not-chosen-2": (936, 91),
        },
        "challenge": {
            "activity_challenge-not-chosen-0": (1200, 89),
            "activity_challenge-not-chosen-1": (1200, 89)
        },
    }

    img_ends = {
        "story": [
            "activity_story-chosen-0",
            "activity_story-chosen-1",
        ],
        "mission": MISSION_TAB_IMAGES,
        "challenge": [
            "activity_challenge-chosen-0",
            "activity_challenge-chosen-1",
        ]
    }
    img_possibles = img_possibles[region]
    img_ends = img_ends[region]
    picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot=True)


# sweep
def activity_sweep(self):
    times = preprocess_activity_sweep_times(self.config.activity_sweep_times)
    number = preprocess_activity_region(self.config.activity_sweep_task_number)
    self.logger.info("activity sweep task number : " + str(number))
    self.logger.info("activity sweep times : " + str(times))
    if len(times) == 0:
        return True
    if not _open_activity_from_lobby(self, "mission"):
        return True
    ap = self.get_ap()
    self.stage_data = get_stage_data(self)
    sweep_one_time_ap = self.stage_data["sweep_ap_cost_mission"]
    total_mission = len(self.stage_data["mission"])
    if len(times) == 1 and type(times[0]) is int and times[0] == -1:
        valid_cost = sum(
            sweep_one_time_ap[num]
            for num in number
            if 1 <= num <= total_mission and num < len(sweep_one_time_ap)
        )
        times = [int(ap / valid_cost) if valid_cost > 0 else 0] * len(number)
    remaining_ap = ap
    pair_count = min(len(number), len(times))
    for i in range(pair_count):
        sweep_times = times[i]
        if not (type(sweep_times) is int and sweep_times == -1) and sweep_times <= 0:
            continue
        stage_num = number[i]
        if stage_num <= 0 or stage_num > total_mission or stage_num >= len(sweep_one_time_ap):
            self.logger.warning(f"activity sweep task number {stage_num} out of range (1..{total_mission}), skip")
            continue
        cost = sweep_one_time_ap[stage_num]
        if sweep_times == -1:
            sweep_times = int(remaining_ap // cost)
        elif type(sweep_times) is float:
            sweep_times = int(ap * sweep_times / cost)
        sweep_times = max(0, min(int(sweep_times), int(remaining_ap // cost)))
        # The plus button adds one sweep per click, even for large counts.
        click_times = sweep_times - 1
        duration = 0.3 if sweep_times > 50 else 1
        if sweep_times <= 0:
            self.logger.warning("inadequate ap")
            continue
        self.logger.info("Start sweep task " + str(number[i]) + " :" + str(sweep_times) + " times")
        to_mission_task_info(self, number[i], total_mission)
        res = color.check_sweep_availability(self)
        if res == "sss":
            self.click(1032, 299, count=click_times, duration=duration, wait_over=True)
            res = start_sweep(self, True)
            if res == "inadequate_ap":
                self.logger.warning("inadequate ap")
                return True
            elif res == "sweep_complete":
                remaining_ap = max(0, remaining_ap - sweep_times * cost)
                self.logger.info("Current sweep task " + str(number[i]) + " :" + str(sweep_times) + " times complete")
                if i != pair_count - 1:
                    to_activity(self, "mission", True)
                    refreshed_ap = self.get_ap()
                    if refreshed_ap != 999:
                        remaining_ap = refreshed_ap
        elif res == "pass" or res == "no-pass":
            self.logger.warning("task not sss, sweep unavailable")
            continue
    return True


def start_sweep(self, skip_first_screenshot=False):
    img_ends = [
        "purchase_ap_notice",
        "purchase_ap_notice-localized",
        "normal_task_start-sweep-notice",
    ]
    img_possibles = {"activity_task-info": (941, 411)}
    res = picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot)
    if res == "purchase_ap_notice-localized" or res == "purchase_ap_notice":
        return "inadequate_ap"
    rgb_ends = [
        "skip_sweep_complete",
        "sweep_complete"
    ]
    rgb_possibles = {"start_sweep_notice": (765, 501)}
    img_ends = [
        "normal_task_skip-sweep-complete",
        "normal_task_sweep-complete",
    ]
    img_possibles = {
        "normal_task_start-sweep-notice": (765, 501),
        "main_page_full-notice": (887, 165)
    }
    picture.co_detect(self, rgb_ends, rgb_possibles, img_ends, img_possibles, skip_first_screenshot)
    return "sweep_complete"


# explore activity

def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _pad_display(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def format_activity_task_state(state: tuple | None) -> str:
    if state is None:
        return "/"
    if len(state) == 3:
        sss_state, stars_detail, challenge_state = state
    else:
        sss_state, challenge_state = state
        stars_detail = None

    if stars_detail == "no-goals":
        stars_label = "O  " if sss_state == "sss" else "X  "
    elif isinstance(stars_detail, tuple) and len(stars_detail) == 3 and stars_detail != (-1, -1, -1):
        stars_label = "".join(_STAR_ITEM_LABELS.get(v, "?") for v in stars_detail)
    else:
        stars_label = _SSS_STATE_LABELS.get(sss_state, "???")

    challenge_label = _CHALLENGE_STATE_LABELS.get(challenge_state, "?")
    return f"{stars_label}  C: {challenge_label}"


def format_activity_summary_table(
    stage_names: list[str],
    start_states: dict[int, tuple],
    end_states: dict[int, tuple],
) -> list[str]:
    headers = ("Stage", "Start", "End")
    rows = []
    for idx, stage_name in enumerate(stage_names, start=1):
        rows.append((
            str(stage_name),
            format_activity_task_state(start_states.get(idx)),
            format_activity_task_state(end_states.get(idx)),
        ))
    widths = [
        max([_display_width(headers[col])] + [_display_width(row[col]) for row in rows])
        for col in range(3)
    ]
    border = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    header_line = "| " + " | ".join(_pad_display(headers[col], widths[col]) for col in range(3)) + " |"
    lines = [border, header_line, border]
    for row in rows:
        lines.append("| " + " | ".join(_pad_display(row[col], widths[col]) for col in range(3)) + " |")
    lines.append(border)
    return lines


def log_activity_summary_table(
    self,
    title: str,
    stage_names: list[str],
    start_states: dict[int, tuple],
    end_states: dict[int, tuple],
) -> None:
    self.logger.info(title)
    for line in format_activity_summary_table(stage_names, start_states, end_states):
        self.logger.info(line)


def _has_challenge_button(self) -> bool:
    return (
        compare_image(self, "activity_quest-challenge-button")
        or compare_image(self, "normal_task_challenge-button")
    )


def get_activity_stars_detail(
    self, plot: str, sss_state: str
) -> tuple[int, int, int] | str | None:
    """Inspect individual completion status of the 3 star sub-objectives."""
    if plot not in ("activity_task-info", "normal_task_task-info"):
        return None
    if compare_image(self, "activity_task-no-goals"):
        return "no-goals"
    stars = color.get_task_stars_state(self, False)
    if stars == (-1, -1, -1):
        if sss_state == "sss":
            return (1, 1, 1)
        if sss_state == "no-pass":
            return (0, 0, 0)
    return stars


def get_activity_challenge_state(self, plot: str) -> int | str:
    """Inspect whether the current activity stage challenge is finished."""
    if plot not in ("activity_task-info", "normal_task_task-info"):
        return "no-challenge"
    if compare_image(self, "activity_task-no-goals"):
        return "no-challenge"
    if not _has_challenge_button(self):
        self.update_screenshot_array()
        if not _has_challenge_button(self):
            return "no-challenge"
    return get_challenge_state(self, 1)[0]


def inspect_activity_task_state(
    self, plot: str
) -> tuple[str, tuple[int, int, int] | str | None, int | str]:
    """Detect (sss_state, stars_detail, challenge_state) on an open task-info modal."""
    sss_state = check_sweep_availability(self, plot)
    stars_detail = get_activity_stars_detail(self, plot, sss_state)
    challenge_state = get_activity_challenge_state(self, plot)
    return sss_state, stars_detail, challenge_state


def _is_activity_mission_complete(sss_state: str, challenge_state: int | str) -> bool:
    return sss_state == "sss" and challenge_state in (1, "no-challenge")


def explore_activity_mission(self):
    self.stage_data = get_stage_data(self)
    if not self.stage_data["mission"]:
        self.logger.info("No activity mission configured.")
        return True
    if not _open_activity_from_lobby(self, "mission"):
        return True
    return explore_missions_from_list(self, self.stage_data)


def explore_missions_from_list(self, stage_data):
    """Run the shared mission loop on an already selected activity Quest tab."""
    total_mission = len(stage_data["mission"])
    mission_names = build_activity_task_name_list(total_mission)
    start_states: dict[int, tuple] = {}
    end_states: dict[int, tuple] = {}
    last_target_task = 1
    attempted_tasks = set()
    try:
        while self.flag_run and last_target_task <= total_mission:
            plot = to_mission_task_info(self, last_target_task, total_mission)
            state = inspect_activity_task_state(self, plot)
            sss_state, _, challenge_state = state
            if last_target_task not in start_states:
                start_states[last_target_task] = state
            end_states[last_target_task] = state
            stage_label = mission_names[last_target_task - 1]
            self.logger.info(f"Mission {stage_label} state: {format_activity_task_state(state)}")

            if _is_activity_mission_complete(sss_state, challenge_state):
                if last_target_task == total_mission:
                    break
                self.logger.info(f"Mission {stage_label} complete, check next mission")
                to_activity(self, "mission", True)
                last_target_task += 1
                continue

            if last_target_task in attempted_tasks:
                if sss_state in ("sss", "pass"):
                    if last_target_task == total_mission:
                        self.logger.warning(
                            f"Mission {stage_label} incomplete after attempt ({format_activity_task_state(state)})"
                        )
                        break
                    self.logger.warning(
                        f"Mission {stage_label} incomplete after attempt "
                        f"({format_activity_task_state(state)}), moving to next mission"
                    )
                    to_activity(self, "mission", True)
                    last_target_task += 1
                    continue
                self.logger.warning(
                    f"Mission {stage_label} did not clear after attempt "
                    f"({format_activity_task_state(state)}), stopping explore_activity_mission"
                )
                break

            attempted_tasks.add(last_target_task)
            res = start_mission(self, stage_data["mission"][last_target_task - 1])
            if res == "inadequate_ap":
                self.logger.warning("inadequate ap")
                break
            tar = "story"
            if stage_data["total_story"] == 0:
                tar = "challenge"
            to_activity(self, tar, True)
            to_activity(self, "mission", True)
    finally:
        if start_states:
            log_activity_summary_table(self, "Activity Mission Summary:", mission_names, start_states, end_states)

    if not self.flag_run:
        return False
    if len(end_states) == total_mission and all(
        _is_activity_mission_complete(end_states[i][0], end_states[i][-1])
        for i in range(1, total_mission + 1)
    ):
        self.logger.info("All MISSION SSS")
    return True


def to_mission_task_info(self, target_index, total_mission):
    possible_strs = build_activity_task_name_list(total_mission)
    ocr_region_offsets = {
        "CN": (-384, -8, 43, 28),
        "Global_en-us": (-384, 0, 43, 36),
        "Global_zh-tw": (-384, 0, 43, 36),
        "Global_ko-kr": (-384, 0, 43, 36),
        "JP": (-384, -8, 43, 28),
    }
    p = swipe_search_target_str(
        self,
        "activity_mission-enter-task-button",
        (1060, 143, 1195, 686),
        0.8,
        possible_strs,
        target_str_index=target_index - 1,
        swipe_params=(907, 432, 907, 156, 0.1 if self.is_android_device else 0.5, 0.5),
        ocr_language='en-us',
        ocr_region_offsets=ocr_region_offsets[self.identifier],
        ocr_str_replace_func=ocr_str_replace_func,
        max_swipe_times=10,
        ocr_candidates="0123456789l",
        first_retry_dir=1
    )
    y = p[1] + 10  # move down a little bit in case click to challenge page
    possibles = {'activity_menu': (1124, y)}
    ends = "activity_task-info"
    return picture.co_detect(self, None, None, ends, possibles, True)


def explore_activity_story(self):
    self.stage_data = get_stage_data(self)
    total_story = self.stage_data["total_story"]
    if not _open_activity_from_lobby(self, "story"):
        return True
    last_target_task = 1
    while self.flag_run:
        plot = to_story_task_info(self, last_target_task, total_story)
        res = check_sweep_availability(self, plot)
        while res == "sss" and last_target_task <= total_story - 1:
            self.logger.info("Current story sss check next story")
            to_activity(self, "story", True)
            last_target_task += 1
            plot = to_story_task_info(self, last_target_task, total_story)
            res = check_sweep_availability(self, plot)
        if last_target_task == total_story and res == "sss":
            self.logger.info("All STORY SSS")
            return True
        res = start_story(self)
        if res == "inadequate_ap":
            self.logger.warning("inadequate ap")
            return True
        to_activity(self, "mission", True)
        to_activity(self, "story", True)
    return False


def to_challenge_task_info(self, number):
    lo = [0, 178, 279, 377, 477, 564]
    img_possibles = {'activity_menu': (1124, lo[number])}
    img_ends = [
        "activity_task-info",
        "normal_task_task-info",
        "normal_task_SUB"
    ]
    return picture.co_detect(self, None, None, img_ends, img_possibles, True)


def explore_activity_challenge(self):
    tasks = [
        "challenge2_sss",
        "challenge2_task",
        "challenge2_sss_task",
        "challenge4_sss",
        "challenge4_task",
        "challenge4_sss_task"
    ]
    stage_data = get_stage_data(self)
    active_tasks = []
    for task_key in tasks:
        if task_key not in stage_data:
            self.logger.info(f"Activity challenge data [ {task_key} ] not exist, skip.")
        else:
            active_tasks.append(task_key)
    if not active_tasks:
        return True

    stage_numbers = sorted({int(t.split("_")[0].replace("challenge", "")) for t in active_tasks})
    stage_index_map = {num: idx for idx, num in enumerate(stage_numbers, start=1)}
    stage_names = [f"Challenge {num:02d}" for num in stage_numbers]
    start_states: dict[int, tuple] = {}
    end_states: dict[int, tuple] = {}

    if not _open_activity_from_lobby(self, "challenge"):
        return True
    try:
        for task_key in active_tasks:
            if not self.flag_run:
                return False
            data = task_key.split("_")
            task_number = int(data[0].replace("challenge", ""))
            row_idx = stage_index_map[task_number]
            plot = to_challenge_task_info(self, task_number)
            state = inspect_activity_task_state(self, plot)
            sss_state, _, challenge_state = state
            start_states.setdefault(row_idx, state)
            end_states[row_idx] = state

            need_fight = False
            if "sss" in data and sss_state in ("no-pass", "pass"):
                need_fight = True
            if "task" in data and challenge_state not in (1, "no-challenge"):
                need_fight = True

            if not need_fight:
                self.logger.info(f"Challenge {task_number} ({task_key}) already finished, no need to fight")
                to_activity(self, "challenge", True)
                continue

            current_task_stage_data = stage_data[task_key]
            if not execute_grid_task(self, current_task_stage_data):
                self.logger.error("Skipping task due to error.")
                if not _open_activity_from_lobby(self, "challenge"):
                    return True
                continue
            main_story.auto_fight(self)
            if self.config.manual_boss:
                self.click(1235, 41)
            to_activity(self, "mission", True)
            to_activity(self, "challenge", True)
            plot = to_challenge_task_info(self, task_number)
            end_states[row_idx] = inspect_activity_task_state(self, plot)
            to_activity(self, "challenge", True)
    finally:
        if start_states:
            log_activity_summary_table(self, "Activity Challenge Summary:", stage_names, start_states, end_states)
    return True


def _detect_activity_entry(self, rgb_ends, rgb_possibles, img_ends, img_possibles):
    # A sparkle can cover the yellow RGB samples on the reward title.
    if self.server == "CN" and is_android_native_capture():
        img_ends = [*img_ends, "activity_reward-acquired"]
    res = picture.co_detect(self, rgb_ends, rgb_possibles, img_ends, img_possibles, skip_first_screenshot=True)
    return "reward_acquired" if res == "activity_reward-acquired" else res


def start_mission(self, attribute_str: str):
    rgb_possibles = {
        "story_spoiler_warning": (772, 658),
    }
    img_possibles = {
        "activity_task-info": (940, 538),
        "normal_task_task-info": (940, 538),
        "plot_menu": (1205, 34),
        "plot_skip-plot-button": (1213, 116),
        "plot_skip-plot-notice": (766, 520),
        "main_story_episode-info": (629, 518),
        "activity_story-fight-success-confirm": (640, 663),
    }
    rgb_ends = [
        "formation_edit1",
        "formation_edit2",
        "formation_edit3",
        "formation_edit4",
        "reward_acquired"
    ]
    img_ends = [
        "purchase_ap_notice",
        "purchase_ap_notice-localized",
        "activity_unit-formation",
        "activity_formation",
        "activity_self-formation",
    ]
    res = _detect_activity_entry(self, rgb_ends, rgb_possibles, img_ends, img_possibles)
    if res in ("purchase_ap_notice", "purchase_ap_notice-localized"):
        return "inadequate_ap"
    if res == "reward_acquired":
        return res

    # we are not refactoring employ_units function for now, so we fake a task_data here
    fake_task_data = {
        "start": [
            [
                attribute_str,
                [
                    0,
                    0
                ]
            ]
        ]
    }
    employ_units(self, self.config.choose_team_method, fake_task_data, convert_team_config(self))
    start_fight(self, 1)
    main_story.auto_fight(self)
    return "fight_complete"


def start_story(self):
    rgb_possibles = {
        "formation_edit2": (151, 387),
        "formation_edit3": (151, 387),
        "formation_edit4": (151, 387),
        "story_spoiler_warning": (772, 658),
    }
    img_possibles = {
        "main_page_get-character": (640, 360),
        "activity_task-info": (940, 538),
        "normal_task_task-info": (940, 538),
        "plot_menu": (1205, 34),
        "plot_skip-plot-button": (1213, 116),
        "plot_skip-plot-notice": (766, 520),
        "main_story_episode-info": (629, 518),
        "activity_story-fight-success-confirm": (640, 663),
    }
    rgb_ends = [
        "formation_edit1",
        "reward_acquired"
    ]
    img_ends = [
        "purchase_ap_notice",
        "purchase_ap_notice-localized",
        "activity_unit-formation",
        "activity_formation",
        "activity_self-formation",
        "plot_formation",
        "plot_self-formation",
    ]
    res = _detect_activity_entry(self, rgb_ends, rgb_possibles, img_ends, img_possibles)
    if res in ("purchase_ap_notice", "purchase_ap_notice-localized"):
        return "inadequate_ap"
    if res in [
        "formation_edit1",
        "activity_unit-formation",
        "activity_formation",
        "activity_self-formation",
        "plot_formation",
        "plot_self-formation",
    ]:
        start_fight(self, 1)
        main_story.auto_fight(self)
        return "fight_complete"
    return res


def start_fight(self, i):
    rgb_possibles = {"formation_edit" + str(i): (1156, 659)}
    rgb_ends = ["fighting_feature"]
    img_ends = [
        "normal_task_fight-confirm",
        "normal_task_fail-confirm"
    ]
    img_possibles = {
        "activity_unit-formation": (1156, 659),
        "activity_self-formation": (1156, 659),
        "activity_formation": (1156, 659),
        "plot_formation": (1157, 651),
        "plot_self-formation": (1157, 651),
    }
    ret = picture.co_detect(self, rgb_ends, rgb_possibles, img_ends, img_possibles, skip_first_screenshot=True)
    if ret != "fighting_feature":
        self.logger.info("fight end.")
    return ret


def check_sweep_availability(self, plot):
    if plot in ("activity_task-info", "normal_task_task-info"):
        if compare_image(self, "activity_task-no-goals"):
            self.logger.info("Judge Task Without Goal")
            if not color.match_rgb_feature(self, "no-goal-task_passed"):
                return "sss"
            else:
                return "no-pass"
        else:
            return color.check_sweep_availability(self)
    elif plot == "main_story_episode-info":
        if not color.rgb_in_range(self, 362, 322, 232, 255, 219, 255, 0, 30):
            return "sss"
        else:
            return "no-pass"
    return "no-pass"


def build_activity_task_name_list(total_task):
    if total_task < 10:
        return ["0" + str(i) for i in range(1, total_task + 1)]
    else:
        ret = [
            "01",
            "02",
            "03",
            "04",
            "05",
            "06",
            "07",
            "08",
            "09"
        ]
        for i in range(10, total_task + 1):
            ret.append(str(i))
        return ret


def to_story_task_info(self, target_index, total_story):
    possible_strs = build_activity_task_name_list(total_story)
    p = swipe_search_target_str(
        self,
        "activity_story-enter-task-button",
        (1067, 149, 1195, 686),
        0.8,
        possible_strs,
        target_str_index=target_index - 1,
        swipe_params=(907, 432, 907, 156, 0.1 if self.is_android_device else 0.5, 0.5),
        ocr_language='en-us',
        ocr_region_offsets=(-387, -6, 50, 28),
        ocr_str_replace_func=ocr_str_replace_func,
        max_swipe_times=10,
        ocr_candidates="0123456789l"
    )
    y = p[1]
    img_possibles = {'activity_menu': (1124, y)}
    img_ends = [
        "activity_task-info",
        "main_story_episode-info"
    ]
    ret = picture.co_detect(self, None, None, img_ends, img_possibles, True)
    return ret


# exchange reward
def exchange_reward(self):
    to_activity(self, "story", True)
    to_exchange(self, True)
    to_set_exchange_times_menu(self, True)
    if not compare_image(self, "activity_exchange-50-times-at-once"):
        self.logger.info("set exchange times to 50 times at once")
        self.click(778, 320, wait_over=True)
    img_possibles = {"activity_set-exchange-times-menu": (772, 482)}
    img_ends = "activity_exchange-menu"
    picture.co_detect(self, None, None, img_ends, img_possibles, True)
    while 1:
        while color.rgb_in_range(self, 314, 684, 235, 255, 223, 243, 65, 85):
            self.click(453, 651, wait_over=True, duration=0.5)
            time.sleep(0.5)
            continue_exchange(self)
            to_exchange(self, True)
        if color.rgb_in_range(self, 45, 684, 185, 225, 185, 225, 185, 225):
            if get_exchange_assets(self) >= 6:
                self.logger.info("refresh exchange times")
                refresh_exchange_times(self)
                continue
            else:
                self.logger.info("exchange complete")
                return True


def refresh_exchange_times(self):
    img_possibles = {"activity_exchange-menu": (1155, 114)}
    img_ends = "activity_refresh-exchange-times-notice"
    picture.co_detect(self, None, None, img_ends, img_possibles, True)
    img_possibles = {"activity_refresh-exchange-times-notice": (768, 500)}
    img_ends = "activity_exchange-menu"
    picture.co_detect(self, None, None, img_ends, img_possibles, True)


def to_exchange(self, skip_first_screenshot=False):
    img_possibles = {
        "activity_menu": (279, 639),
        "activity_set-exchange-times-menu": (935, 195),
        "activity_exchange-confirm": (673, 603),
    }
    img_ends = "activity_exchange-menu"
    picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot)


def to_set_exchange_times_menu(self, skip_first_screenshot=False):
    img_possibles = {"activity_exchange-menu": (122, 105)}
    img_ends = "activity_set-exchange-times-menu"
    picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot)


def continue_exchange(self):
    img_possibles = {"activity_continue-exchange": (931, 600)}
    img_ends = "activity_continue-exchange-grey"
    picture.co_detect(self, None, None, img_ends, img_possibles, True, tentative_click=True, max_fail_cnt=5)


def get_exchange_assets(self):
    region = {
        "CN": (710, 98, 805, 130),
        "JP": (710, 98, 805, 130),
        "Global": (710, 98, 805, 130),
    }
    return self.ocr.recognize_int(self, region[self.server], "Activity Exchange Assets")


def preprocess_activity_region(region):
    if type(region) is int:
        return [region]
    if type(region) is str:
        region = region.split(",")
        for i in range(0, len(region)):
            region[i] = int(region[i])
        return region
    if type(region) is list:
        for i in range(0, len(region)):
            if type(region[i]) is int:
                continue
            region[i] = int(region[i])
        return region


def preprocess_activity_sweep_times(times):
    if type(times) in (int, float):
        return [times]
    if isinstance(times, str):
        values = times.split(",")
    elif isinstance(times, list):
        values = times
    else:
        raise ValueError("Activity sweep times must be a number, list or comma-separated text")
    result = []
    for value in values:
        if type(value) in (int, float):
            result.append(value)
            continue
        value = str(value).strip()
        if value.lower() == "max":
            result.append(-1)
        elif "/" in value:
            numerator, denominator = value.split("/")
            result.append(min(int(numerator) / int(denominator), 1.0))
        elif "." in value:
            result.append(min(float(value), 1.0))
        else:
            result.append(int(value))
    return result
