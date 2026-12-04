import json
import os

from core import color, picture, image
from core.exception import FunctionCallTimeout
from module.explore_tasks.task_utils import execute_grid_task

FIGHT_BATTLE_RGB_FEATURES = {
    "fight_acc_phase1": [[[1180, 621]], [[195, 245, 195, 245, 195, 255]]],
    "fight_acc_phase2": [[[1180, 621]], [[100, 150, 200, 255, 200, 255]]],
    "fight_acc_phase3": [[[1180, 621]], [[200, 255, 180, 255, 0, 80]]],
    "fight_auto_off": [[[1170, 677]], [[195, 255, 195, 255, 195, 234]]],
    "fight_auto_on": [[[1170, 677]], [[200, 255, 180, 255, 0, 150]]],
}
DEFAULT_FIGHT_END_IMGS = ["normal_task_fight-confirm", "normal_task_fail-confirm"]


def implement(self):
    self.logger.info("Pushing Main Story.")
    self.main_story_stage_data = get_stage_data()
    self.to_main_page()
    to_main_story(self, True, "main")
    push_episode_list = process_regions(self, self.config.main_story_regions)
    if not push_episode_list:
        self.logger.warning("Use Default Push Episode List.")
        default_list = self.static_config.main_story_available_episodes
        push_episode_list = default_list[self.server]

    for episode in push_episode_list:
        push_episode(self, episode)
    return True

def episode_stage(episode):
    """
        JP and Global servers use a second main-story stage.
        We need to enter correct stage before pushing episode.
    """
    if episode in range(0, 10):
        return 1
    if episode in range(10, 13):
        return 2


def get_stage_data():
    path = "src/explore_task_data/main_story/main_story.json"
    with open(path, "r") as f:
        data = json.load(f)
    return data


def _ensure_fight_rgb_features(self):
    if not hasattr(self, "rgb_feature") or self.rgb_feature is None:
        self.rgb_feature = {}
    for name, feature in FIGHT_BATTLE_RGB_FEATURES.items():
        self.rgb_feature.setdefault(name, feature)


def get_acceleration(self) -> int:
    """
    Determine the current acceleration phase based on the RGB value at (1180, 621),
    aligned with BAAS_Cpp fight_acc_phase1..3 (R/G capped at 245 for 1x to reject
    battle-intro pure-white flashes).

    Returns:
    int: 1, 2, 3 for acceleration phases, or -1 if unable to determine.
    """
    if color.rgb_in_range(self, 1180, 621, 195, 245, 195, 245, 195, 255):
        return 1
    elif color.rgb_in_range(self, 1180, 621, 100, 150, 200, 255, 200, 255):
        return 2
    elif color.rgb_in_range(self, 1180, 621, 200, 255, 180, 255, 0, 80):
        return 3
    return -1  # Unable to determine acceleration phase


def get_auto(self) -> int:
    """
    Determine the current auto mode status aligned with BAAS_Cpp fight_auto_off/on
    and off->on white flash at (1170, 677) / (1250, 677).

    Returns:
    int: 0 if Auto is off, 1 if Auto is on (or transitioning off->on), -1 if unknown.
    """
    if color.rgb_in_range(self, 1170, 677, 195, 255, 195, 255, 195, 234):
        return 0
    elif color.rgb_in_range(self, 1170, 677, 200, 255, 180, 255, 0, 150):
        return 1
    elif color.rgb_in_range(self, 1250, 677, 235, 255, 235, 255, 235, 255) or \
            color.rgb_in_range(self, 1170, 677, 235, 255, 235, 255, 235, 255):
        return 1
    return -1


def set_acc(self, target=3, img_ends=None, time_out=5):
    if target not in (1, 2, 3):
        raise ValueError(f"Unsupported acceleration phase target: {target}")
    _ensure_fight_rgb_features(self)
    end_imgs = DEFAULT_FIGHT_END_IMGS if img_ends is None else img_ends
    rgb_ends = f"fight_acc_phase{target}"
    rgb_reactions = {
        f"fight_acc_phase{phase}": (1254, 610)
        for phase in (1, 2, 3)
        if phase != target
    }
    try:
        return picture.co_detect(
            self,
            rgb_ends=rgb_ends,
            rgb_reactions=rgb_reactions,
            img_ends=end_imgs,
            skip_first_screenshot=True,
            time_out=time_out,
        )
    except FunctionCallTimeout:
        self.logger.warning(f"Timed out setting battle acceleration phase to {target} after {time_out}s.")
        return None


def set_auto(self, on=True, img_ends=None, time_out=5):
    _ensure_fight_rgb_features(self)
    end_imgs = DEFAULT_FIGHT_END_IMGS if img_ends is None else img_ends
    rgb_ends = "fight_auto_on" if on else "fight_auto_off"
    rgb_reactions = {"fight_auto_off": (1249, 689)} if on else {"fight_auto_on": (1249, 689)}
    try:
        return picture.co_detect(
            self,
            rgb_ends=rgb_ends,
            rgb_reactions=rgb_reactions,
            img_ends=end_imgs,
            skip_first_screenshot=True,
            time_out=time_out,
        )
    except FunctionCallTimeout:
        self.logger.warning(f"Timed out setting battle auto mode to {'on' if on else 'off'} after {time_out}s.")
        return None


def set_acc_and_auto(self, img_ends=None, time_out=5):
    end_imgs = DEFAULT_FIGHT_END_IMGS if img_ends is None else img_ends
    res = set_acc(self, target=3, img_ends=end_imgs, time_out=time_out)
    end_list = list(end_imgs) if isinstance(end_imgs, (list, tuple)) else [end_imgs]
    if res in end_list:
        return res
    return set_auto(self, on=True, img_ends=end_imgs, time_out=time_out)

def enter_battle(self):
    self.logger.info("Entering battle.")
    img_possibles = {
        'normal_task_present': (640, 519),
        'normal_task_teleport-notice': (886, 165),
        'plot_formation': (1157, 651),
        'plot_self-formation': (1157, 651)
    }
    img_ends = [
        "normal_task_fight-confirm",
        "normal_task_fail-confirm"
    ]
    rgb_ends = "fighting_feature"
    img_pop_ups = {
        "activity_choose-buff": (644, 570)
    }
    ret = picture.co_detect(self, rgb_ends, None, img_ends, img_possibles, True, pop_ups_img_reactions=img_pop_ups)
    if ret != "fighting_feature":
        self.logger.info("Fight Ended.")
    return ret


def auto_fight(self, need_change_acc=True):
    ret = enter_battle(self)
    if need_change_acc and ret == "fighting_feature":
        self.update_screenshot_array()
        set_acc_and_auto(self)


def check_episode(self):
    position1 = [982, 282]
    position2 = [833, 537]
    k = (position2[1] - position1[1]) / (position2[0] - position1[0])
    b = position1[1] - k * position1[0]
    for i in range(833, 982):
        y = int(k * i + b)
        if color.rgb_in_range(self, i, y, 250, 255, 177, 200, 0, 80):
            return i + 155, y + 17
    return "ALL_CLEAR"


def to_episode(self, num, stage):
    """
        ensure goto required episode page, may not single swipe
    """
    final_num = self.static_config.main_story_final_episode_num
    if num == final_num:
        img_possibles = {
            "main_story_menu": (850, 630),
            "main_story_select-episode": (60, 36)
        }
        img_ends = "main_story_episode" + str(num)
        return picture.co_detect(self, None, None, img_ends, img_possibles, True)
    detect_episode_list = self.static_config.main_story_available_episodes[self.server].copy()
    detect_episode_list.remove(final_num)
    detect_episode_list = [ep for ep in detect_episode_list if episode_stage(ep) == stage]

    wait_to_detect_list = detect_episode_list.copy()

    while self.flag_run:
        last_detected_ep, last_detected_pos = search_episode(self, wait_to_detect_list)
        if not last_detected_ep:
            to_main_story(self, False, "episode")
            continue
        if num in last_detected_ep:
            img_possibles = {
                "main_story_menu": last_detected_pos[last_detected_ep.index(num)],
                "main_story_select-episode": (60, 36)
            }
            img_ends = "main_story_episode" + str(num)
            return picture.co_detect(self, None, None, img_ends, img_possibles, True)
        else:
            _min = min(last_detected_ep)
            _max = max(last_detected_ep)
            x_start, x_end = 0, 400
            if num < _min:  # search left to _max
                wait_to_detect_list = detect_episode_list[:detect_episode_list.index(_max)]
            else:  # search right from _min
                x_start, x_end = x_end, x_start
                wait_to_detect_list = detect_episode_list[detect_episode_list.index(_min) + 1:]
            self.swipe(x_start, 142, x_end, 142, 0.7, post_sleep_time=1)
            to_main_story(self, False, "episode")
    return True


def search_episode(self, possible_list):
    self.logger.info("Search Episode " + str(possible_list))
    regions = [
        [0, 293, 910, 362],
        [0, 506, 812, 588],
    ]
    appeared_episodes = []
    position = []
    for i in range(0, len(possible_list)):
        for j in range(0, len(regions)):
            ret = image.search_in_area(self, "main_story_episode-" + str(possible_list[i]) + "-title", regions[j], 0.8)
            if ret:
                self.logger.info("Episode " + str(possible_list[i]) + " detected at " + str(ret))
                appeared_episodes.append(possible_list[i])
                position.append(ret)
                break
    if len(appeared_episodes) == 0:
        return False, False
    return appeared_episodes, position


def check_current_plot_status(self, position):
    if color.rgb_in_range(self, position[0], position[1], 245, 255, 214, 234, 0, 40):
        return "CLEAR"
    if color.rgb_in_range(self, position[0], position[1], 170, 196, 178, 199, 178, 199):
        return "UNLOCK"
    if color.rgb_in_range(self, position[0], position[1], 197, 207, 200, 210, 200, 210):
        return "UNCLEAR"


def clear_current_plot(self, skip_first_screenshot=False):
    rgb_possibles = {
        'reward_acquired': (640, 100),
    }
    img_possibles = {
        "main_story_episode-info": (650, 511),
        'plot_menu': (1202, 37),
        'plot_skip-plot-button': (1208, 116),
        'plot_skip-plot-notice': (770, 519),
        'main_page_notice': (887, 166),
        'normal_task_fight-confirm': (1168, 659),
        'normal_task_fail-confirm': (643, 658),
        'normal_task_task-finish': (1038, 662),
        'main_story_get-new-search-data': (514, 510),
    }
    img_ends = [
        "main_story_episode-cleared-feature",
        "main_story_plot-index",
        "main_story_plot-not-open",
        ("plot_formation", 0.9),
        ("plot_self-formation", 0.9),
        "normal_task_task-wait-to-begin-feature",
        "main_story_continue-plot",
    ]
    res = picture.co_detect(self, None, rgb_possibles, img_ends, img_possibles, skip_first_screenshot)
    if res == "main_story_continue-plot":
        self.click(772, 516, wait_over=True)
        return clear_current_plot(self)
    if res in ["main_story_episode-cleared-feature", "main_story_plot-index", "main_story_plot-not-open"]:
        return res
    if res == "normal_task_task-wait-to-begin-feature":
        stage_data = check_state_and_get_stage_data(self)
        execute_grid_task(self, stage_data)
    auto_fight(self)
    return clear_current_plot(self)


def auto_choose_formation(self, skip_first_screenshot=False, rgb_possibles=None, rgb_ends=None):
    self.logger.info("AUTO choose formation")
    img_possibles = {"plot_self-formation": (1180, 183)}
    img_ends = [
        "plot_change-unit-formation",
        "plot_edit-self-formation"
    ]
    ret = picture.co_detect(self, None, rgb_possibles, img_ends, img_possibles, skip_first_screenshot)
    if ret == "plot_change-unit-formation":
        self.click(649, 596, wait_over=True)
    else:
        self.click(936, 592, wait_over=True)
    img_possibles = {
        "plot_edit-self-formation": (1174, 595),
        "plot_change-unit-formation": (1130, 586)
    }
    img_ends = "plot_self-formation"
    picture.co_detect(self, rgb_ends, None, img_ends, img_possibles, True)

def push_episode(self, num):
    is_final = False
    if num == self.static_config.main_story_final_episode_num:
        is_final = True
    if not is_final:
        self.logger.info("-- Pushing Episode " + str(num) + " --")
        to_main_story(self, True, "episode")
    else:
        self.logger.info("-- Pushing Final Episode --")
    stage = episode_stage(num)
    to_stage(self, stage)
    to_episode(self, num, stage)
    episode_status = check_episode(self)
    while episode_status != "ALL_CLEAR":
        res = to_select_episode(self, episode_status, skip_first_screenshot=True)
        while res == "main_story_plot-index":
            possible_pos = [[728, 257], [668, 362]]
            for pos in possible_pos:
                if check_current_plot_status(self, pos) == "UNCLEAR":
                    to_episode_info(self, pos, True)
                    res = clear_current_plot(self, True)
                    break
            else:
                res = to_select_episode(self, episode_status, False)
        if not is_final:
            to_main_story(self, True, "episode")
        to_episode(self, num, stage)
        episode_status = check_episode(self)
    if not is_final:
        self.logger.warning("-- Episode " + str(num) + " ALL Cleared --")
    else:
        self.logger.warning("-- Final Episode ALL Cleared --")


def to_main_story(self, skip_first_screenshot=False, _from="main"):
    rgb_possibles = {
        'main_page': picture.MAIN_PAGE_BUS_BUTTON[self.server]
    }
    final_num = self.static_config.main_story_final_episode_num
    img_possibles = {
        "main_page_bus": (1098, 261),
        "main_story_enter-main-story": (327, 510),
        "main_story_episode" + str(final_num): (149, 109),
        "main_story_select-episode": (327, 510) if _from == "main" else (60, 36),
        "main_story_get-new-search-data": (514, 510),
    }
    img_ends = "main_story_menu"
    img_possibles.update(picture.GAME_ONE_TIME_POP_UPS[self.server])
    picture.co_detect(self, None, rgb_possibles, img_ends, img_possibles, skip_first_screenshot)


def to_select_episode(self, res, skip_first_screenshot):
    final_num = self.static_config.main_story_final_episode_num
    img_possibles = {
        "main_story_menu": res,
        "main_story_episode" + str(final_num): res
    }
    img_ends = [
        "main_story_episode-cleared-feature",
        "main_story_plot-index",
        "main_story_plot-not-open",
    ]
    return picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot)


def to_episode_info(self, pos, skip_first_screenshot=False):
    img_possibles = {"main_story_select-episode": (pos[0] + 466, pos[1])}
    img_ends = "main_story_episode-info"
    picture.co_detect(self, None, None, img_ends, img_possibles, skip_first_screenshot)


def check_state_and_get_stage_data(self):
    self.logger.info("-- CHECKING CURRENT STATE --")
    img_possibles = {"normal_task_task-wait-to-begin-feature": (993, 642)}
    img_ends = "normal_task_mission-operating-task-info-notice"
    picture.co_detect(self, None, None, img_ends, img_possibles, True)
    path = "src/images" + "/" + self.server + "/main_story/grid_mission_info"
    for files, dirs, filenames in os.walk(path):
        for filename in filenames:
            if filename.endswith(".png"):
                name = "main_story_" + filename[:-4]
                if image.compare_image(self, name):
                    self.logger.info("CURRENT STATE: " + filename[:-4])
                    img_possibles = {"normal_task_mission-operating-task-info-notice": (993, 97)}
                    img_ends = "normal_task_task-wait-to-begin-feature"
                    picture.co_detect(self, None, None, img_ends, img_possibles, True)
                    return self.main_story_stage_data[filename[:-4]]


def to_stage(self, stage):
    if self.server not in ["JP", "Global"]:
        return

    all_stage = [1, 2]
    img_ends =  f"main_story_stage-{stage}"
    all_stage.remove(stage)
    img_possibles = {
        "main_story_episode6": (42, 84)
    }
    for stage in all_stage:
        img_possibles[f"main_story_stage-{stage}"] = (173, 95)

    picture.co_detect(self, None, None, img_ends, img_possibles, True)


def process_regions(self, value):
    if type(value) is list:
        return value
    if type(value) is int:
        return [value]
    value = value.split(',')
    res = []
    for i in range(0, len(value)):
        try:
            res.append(int(value[i]))
        except ValueError:
            self.logger.error("Invalid region value : " + value[i])
    return res
