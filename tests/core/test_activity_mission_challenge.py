import json
from types import SimpleNamespace
import unicodedata
import unittest
from unittest.mock import patch

import numpy as np

from module import explore_activity_mission as explore_activity_mission_entry
from module import main_story
from module.activities import activity_utils
from module.explore_tasks import task_utils
from core import color, picture


class _DummyLogger:
    def __init__(self):
        self.messages = []

    def info(self, msg):
        self.messages.append(("info", msg))

    def warning(self, msg):
        self.messages.append(("warning", msg))

    def error(self, msg):
        self.messages.append(("error", msg))


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _make_baas():
    logger = _DummyLogger()
    return SimpleNamespace(
        flag_run=True,
        logger=logger,
        identifier="CN",
        server="CN",
        ratio=1.0,
        rgb_feature={},
        latest_img_array=None,
        is_android_device=True,
        current_game_activity="TestActivity",
        config=SimpleNamespace(choose_team_method="order", manual_boss=False),
        to_main_page=lambda: None,
        update_screenshot_array=lambda: None,
        click=lambda *args, **kwargs: None,
    )


class ActivityMissionChallengeTests(unittest.TestCase):
    def test_match_each_rgb_and_get_task_stars_state(self):
        baas = _make_baas()
        with open("src/rgb_feature/CN.json", encoding="utf-8") as f:
            baas.rgb_feature = json.load(f)["rgb_feature"]
        img = np.zeros((720, 1280, 3), dtype=np.uint8)
        # BGR: yellow=(40, 220, 240), grey=(200, 200, 200)
        img[368, 169] = (40, 220, 240)
        img[402, 169] = (200, 200, 200)
        img[437, 169] = (40, 220, 240)

        img[401, 169] = (40, 220, 240)
        img[436, 169] = (40, 220, 240)
        img[469, 169] = (200, 200, 200)
        baas.latest_img_array = img

        self.assertEqual(color.match_each_rgb_in_feature(baas, "sideTaskSSS"), [True, False, True])
        self.assertEqual(color.match_each_rgb_in_feature(baas, "sideTaskNoPass"), [False, True, False])
        self.assertEqual(color.get_task_stars_state(baas, is_mainline=False), (1, 0, 1))
        self.assertEqual(color.get_task_stars_state(baas, is_mainline=True), (1, 1, 0))

    def test_format_activity_summary_table_compact_english(self):
        lines = activity_utils.format_activity_summary_table(
            ["01", "02", "03", "04", "05"],
            {
                1: ("sss", (1, 1, 1), 1),
                2: ("sss", (1, 1, 1), 0),
                3: ("no-pass", (0, 0, 0), 0),
                4: ("sss", "no-goals", "no-challenge"),
            },
            {
                1: ("sss", (1, 1, 1), 1),
                2: ("sss", (1, 1, 1), 1),
                3: ("pass", (1, 0, 1), 0),
                4: ("sss", "no-goals", "no-challenge"),
            },
        )
        widths = {_display_width(line) for line in lines}
        self.assertEqual(len(widths), 1)
        self.assertTrue(all(line.isascii() for line in lines))
        self.assertIn("Stage", lines[1])
        self.assertIn("Start", lines[1])
        self.assertIn("End", lines[1])
        self.assertEqual(lines[3].count("***  C: O"), 2)
        self.assertIn("***  C: X", lines[4])
        self.assertIn("***  C: O", lines[4])
        self.assertIn("---  C: X", lines[5])
        self.assertIn("*-*  C: X", lines[5])
        self.assertEqual(lines[6].count("O    C: /"), 2)
        self.assertEqual(lines[7], "| 05    | /         | /         |")

    def test_get_activity_challenge_state_handles_no_goals_and_button_presence(self):
        baas = _make_baas()
        refreshed = []
        baas.update_screenshot_array = lambda: refreshed.append(True)

        with patch.object(
            activity_utils,
            "compare_image",
            side_effect=lambda self_, name, *args, **kwargs: name == "activity_task-no-goals",
        ):
            self.assertEqual(
                activity_utils.get_activity_challenge_state(baas, "activity_task-info"),
                "no-challenge",
            )
            self.assertEqual(refreshed, [])

        with patch.object(activity_utils, "compare_image", return_value=False):
            self.assertEqual(
                activity_utils.get_activity_challenge_state(baas, "activity_task-info"),
                "no-challenge",
            )
            self.assertEqual(len(refreshed), 1)

        with (
            patch.object(
                activity_utils,
                "compare_image",
                side_effect=lambda self_, name, *args, **kwargs: name == "activity_quest-challenge-button",
            ),
            patch.object(activity_utils, "get_challenge_state", return_value=[0]),
        ):
            self.assertEqual(
                activity_utils.get_activity_challenge_state(baas, "activity_task-info"),
                0,
            )

    def test_to_mission_info_ignores_lock_pixel_when_closing_challenge_menu(self):
        baas = _make_baas()
        captured = {}

        def fake_co_detect(self_, rgb_ends=None, rgb_possibles=None, img_ends=None, img_possibles=None, skip=False):
            captured["rgb_possibles"] = rgb_possibles
            captured["img_possibles"] = img_possibles
            return "activity_task-info"

        with (
            patch.object(color, "rgb_in_range", return_value=True),
            patch.object(picture, "co_detect", side_effect=fake_co_detect),
        ):
            self.assertTrue(task_utils.to_mission_info(baas))
            self.assertIsNone(captured["rgb_possibles"])
            self.assertEqual(captured["img_possibles"], {"normal_task_challenge-menu": (640, 490)})
            self.assertFalse(task_utils.to_mission_info(baas, mission_button_y=250))

    def test_explore_activity_mission_fights_unfinished_challenge_and_logs_table(self):
        baas = _make_baas()
        current_opened = {"idx": None}
        stage_states = {
            1: ("sss", (1, 1, 1), 1),
            2: ("sss", (1, 1, 1), 0),
            3: ("no-pass", (0, 0, 0), 0),
        }
        fought = []

        def fake_to_mission_task_info(self_, idx, total):
            current_opened["idx"] = idx
            return "activity_task-info"

        def fake_start_mission(self_, attr):
            idx = current_opened["idx"]
            fought.append((idx, attr))
            stage_states[idx] = ("sss", (1, 1, 1), 1)
            return "fight_complete"

        with (
            patch.object(
                activity_utils,
                "get_stage_data",
                return_value={"total_story": 1, "mission": ["burst", "pierce", "mystic"]},
            ),
            patch.object(activity_utils, "to_activity", return_value=True),
            patch.object(activity_utils, "to_mission_task_info", side_effect=fake_to_mission_task_info),
            patch.object(
                activity_utils,
                "inspect_activity_task_state",
                side_effect=lambda self_, plot: stage_states[current_opened["idx"]],
            ),
            patch.object(activity_utils, "start_mission", side_effect=fake_start_mission),
        ):
            self.assertTrue(activity_utils.explore_activity_mission(baas))

        self.assertEqual(fought, [(2, "pierce"), (3, "mystic")])
        info_lines = [msg for lvl, msg in baas.logger.messages if lvl == "info"]
        self.assertIn("Activity Mission Summary:", info_lines)
        self.assertIn("All MISSION SSS", info_lines)
        row_01 = next(line for line in info_lines if line.startswith("| 01"))
        row_02 = next(line for line in info_lines if line.startswith("| 02"))
        row_03 = next(line for line in info_lines if line.startswith("| 03"))
        self.assertEqual(row_01.count("***  C: O"), 2)
        self.assertIn("***  C: X", row_02)
        self.assertIn("***  C: O", row_02)
        self.assertIn("---  C: X", row_03)
        self.assertIn("***  C: O", row_03)

    def test_explore_activity_mission_handles_incomplete_retry_and_inadequate_ap(self):
        baas = _make_baas()
        opened = {"idx": None}
        stage_states = {
            1: ("pass", (1, 0, 1), 0),
            2: ("no-pass", (0, 0, 0), 0),
            3: ("no-pass", (0, 0, 0), 0),
        }
        attempts = []

        def fake_start_mission(self_, attr):
            idx = opened["idx"]
            attempts.append(idx)
            if idx == 1:
                return "fight_complete"
            return "inadequate_ap"

        with (
            patch.object(
                activity_utils,
                "get_stage_data",
                return_value={"total_story": 0, "mission": ["burst", "pierce", "mystic"]},
            ),
            patch.object(activity_utils, "to_activity", return_value=True),
            patch.object(
                activity_utils,
                "to_mission_task_info",
                side_effect=lambda self_, idx, total: opened.update(idx=idx) or "activity_task-info",
            ),
            patch.object(
                activity_utils,
                "inspect_activity_task_state",
                side_effect=lambda self_, plot: stage_states[opened["idx"]],
            ),
            patch.object(activity_utils, "start_mission", side_effect=fake_start_mission),
        ):
            self.assertTrue(activity_utils.explore_activity_mission(baas))

        self.assertEqual(attempts, [1, 2])
        info_lines = [msg for lvl, msg in baas.logger.messages if lvl == "info"]
        row_01 = next(line for line in info_lines if line.startswith("| 01"))
        row_02 = next(line for line in info_lines if line.startswith("| 02"))
        row_03 = next(line for line in info_lines if line.startswith("| 03"))
        self.assertEqual(row_01.count("*-*  C: X"), 2)
        self.assertEqual(row_02.count("---  C: X"), 2)
        self.assertEqual(row_03, "| 03    | /         | /         |")

    def test_explore_activity_challenge_skips_completed_challenge_and_runs_unfinished(self):
        baas = _make_baas()
        opened = {"num": None}
        states = {
            2: ("sss", (1, 1, 1), 1),
            4: ("sss", (1, 1, 1), 0),
        }
        executed = []

        def fake_execute_grid_task(self_, data):
            executed.append(opened["num"])
            states[opened["num"]] = ("sss", (1, 1, 1), 1)
            return True

        with (
            patch.object(
                activity_utils,
                "get_stage_data",
                return_value={
                    "challenge2_sss": {"action": []},
                    "challenge2_task": {"action": []},
                    "challenge4_task": {"action": []},
                },
            ),
            patch.object(activity_utils, "to_activity", return_value=True),
            patch.object(
                activity_utils,
                "to_challenge_task_info",
                side_effect=lambda self_, num: opened.update(num=num) or "normal_task_task-info",
            ),
            patch.object(
                activity_utils,
                "inspect_activity_task_state",
                side_effect=lambda self_, plot: states[opened["num"]],
            ),
            patch.object(activity_utils, "execute_grid_task", side_effect=fake_execute_grid_task),
            patch.object(main_story, "auto_fight", return_value=None),
        ):
            self.assertTrue(activity_utils.explore_activity_challenge(baas))

        self.assertEqual(executed, [4])
        info_lines = [msg for lvl, msg in baas.logger.messages if lvl == "info"]
        self.assertIn("Activity Challenge Summary:", info_lines)
        row_c2 = next(line for line in info_lines if "Challenge 02" in line)
        row_c4 = next(line for line in info_lines if "Challenge 04" in line)
        self.assertEqual(row_c2.count("***  C: O"), 2)
        self.assertIn("***  C: X", row_c4)
        self.assertIn("***  C: O", row_c4)

    def test_explore_activity_mission_entrypoint_normalizes_none_return(self):
        baas = _make_baas()
        fake_mod = SimpleNamespace(explore_mission=lambda self_: None)
        with patch.object(explore_activity_mission_entry.importlib, "import_module", return_value=fake_mod):
            self.assertTrue(explore_activity_mission_entry.implement(baas))


if __name__ == "__main__":
    unittest.main()
