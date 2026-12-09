"""Unit tests for Event Recap -> Event Stories automation across CN, JP, and Global."""
from __future__ import annotations

import ast
import importlib
import pathlib
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import cv2
import numpy as np


def _install_headless_gui_stubs() -> None:
    if "gui.util.translator" not in sys.modules:
        mod = types.ModuleType("gui.util.translator")
        mod.baasTranslator = SimpleNamespace(tr=lambda _d, v: v, undo=lambda v: v)
        sys.modules["gui.util.translator"] = mod
    if "gui.util.customized_ui" not in sys.modules:
        mod = types.ModuleType("gui.util.customized_ui")
        mod.BoundComponent = type("BoundComponent", (), {"__init__": lambda *a, **k: None})
        sys.modules["gui.util.customized_ui"] = mod


_install_headless_gui_stubs()

from core import Baas_thread, color, image, picture  # noqa: E402
from module import event_recap_story  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
ALL_IDENTIFIERS = ("CN", "JP", "Global_en-us", "Global_zh-tw", "Global_ko-kr")
EXPECTED_TEMPLATE_KEYS = frozenset(
    {
        "menu",
        "story-tab-chosen",
        "story-tab-not-chosen",
        "sort-unfinished",
        "unfinished-radio-chosen",
        "sort-asc",
        "sort-desc",
        "display-setting",
    }
)
CN_EXTRA_TEMPLATE_KEYS = frozenset({"stage-locked", "switch-event"})


class EventRecapStoryTests(unittest.TestCase):
    def _make_baas(self, server: str = "CN") -> SimpleNamespace:
        img = np.full((720, 1280, 3), 240, dtype=np.uint8)
        baas = SimpleNamespace(
            server=server,
            identifier=server,
            ratio=1.0,
            flag_run=True,
            latest_img_array=img,
            rgb_feature={},
            ocr=None,
            logger=MagicMock(),
            to_main_page=MagicMock(),
            click=MagicMock(),
            swipe=MagicMock(),
        )
        baas.update_screenshot_array = MagicMock()
        return baas

    def test_registry_and_zero_raw_click_or_screenshot_hygiene(self):
        self.assertIs(Baas_thread.func_dict.get("event_recap_story"), event_recap_story.implement)
        src_path = REPO_ROOT / "module" / "event_recap_story.py"
        tree = ast.parse(src_path.read_text(encoding="utf-8"))
        forbidden_methods = {"sleep", "click", "update_screenshot_array", "get_screenshot_array"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                self.assertFalse(node.module.startswith("gui"), f"Forbidden gui import: {node.module}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(alias.name.startswith("gui"), f"Forbidden gui import: {alias.name}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                self.assertNotIn(
                    node.func.attr,
                    forbidden_methods,
                    f"Direct {node.func.attr}() call is forbidden in event_recap_story; use co_detect / core helpers",
                )

    def test_all_five_identifier_templates_exist_and_match_xy_ranges(self):
        for identifier in ALL_IDENTIFIERS:
            xy_mod = importlib.import_module(f"src.images.{identifier}.x_y_range.event_recap")
            img_dir = REPO_ROOT / "src" / "images" / identifier / xy_mod.path
            self.assertEqual(xy_mod.prefix, "event_recap")
            expected_keys = (
                EXPECTED_TEMPLATE_KEYS | CN_EXTRA_TEMPLATE_KEYS
                if identifier == "CN"
                else EXPECTED_TEMPLATE_KEYS
            )
            self.assertEqual(set(xy_mod.x_y_range.keys()), expected_keys)
            for key, (x1, y1, x2, y2) in xy_mod.x_y_range.items():
                with self.subTest(identifier=identifier, template=key):
                    self.assertNotIn("_", key, "Template key must use hyphens, not underscores")
                    png_path = img_dir / f"{key}.png"
                    self.assertTrue(png_path.is_file(), f"Missing template PNG: {png_path}")
                    mat = cv2.imread(str(png_path), cv2.IMREAD_UNCHANGED)
                    self.assertIsNotNone(mat)
                    self.assertEqual(mat.ndim, 3)
                    self.assertEqual(mat.shape[2], 3, "Template must be 3-channel BGR PNG")
                    self.assertEqual((mat.shape[1], mat.shape[0]), (x2 - x1, y2 - y1))

    def test_unsupported_server_skips_safely(self):
        baas = self._make_baas(server="UNKNOWN")
        self.assertTrue(event_recap_story.implement(baas))
        baas.to_main_page.assert_not_called()

    def test_to_event_recap_story_navigation_and_tab_selection(self):
        expected_by_server = {
            "CN": ((1062, 560), (90, 217)),
            "JP": ((1062, 622), (106, 217)),
            "Global": ((1062, 622), (106, 217)),
        }
        for server, (expected_main_btn, expected_tab_pos) in expected_by_server.items():
            with self.subTest(server=server):
                baas = self._make_baas(server)
                calls = []

                def fake_co_detect(_self, rgb_ends, rgb_possibles, img_ends, img_possibles, **kwargs):
                    calls.append((rgb_possibles, img_ends, img_possibles, kwargs))
                    return img_ends

                with patch.object(picture, "co_detect", side_effect=fake_co_detect):
                    event_recap_story.to_event_recap_story(baas, skip_first_screenshot=True)

                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0][0]["main_page"], expected_main_btn)
                self.assertEqual(calls[0][1], "event_recap_menu")
                self.assertEqual(calls[0][2]["activity_menu"], (57, 38))
                self.assertEqual(calls[1][1], "event_recap_story-tab-chosen")
                self.assertEqual(calls[1][2]["event_recap_story-tab-not-chosen"], expected_tab_pos)

    def test_ensure_unfinished_sort_drives_modal_and_arrow_via_co_detect(self):
        expected_by_server = {
            "CN": ((700, 604), (531, 190), (1065, 108)),
            "JP": ((760, 600), (805, 185), (1095, 108)),
            "Global": ((760, 600), (805, 185), (1095, 108)),
        }
        for server, (confirm_pos, radio_pos, dropdown_pos) in expected_by_server.items():
            with self.subTest(server=server):
                baas = self._make_baas(server)
                co_calls = []

                def fake_co_detect(_self, rgb_ends, rgb_possibles, img_ends, img_possibles, **kwargs):
                    co_calls.append((img_ends, list(img_possibles.items())))
                    return img_ends

                with patch.object(picture, "co_detect", side_effect=fake_co_detect):
                    event_recap_story.ensure_unfinished_sort(baas, direction="asc")

                self.assertEqual(len(co_calls), 2)
                self.assertEqual(co_calls[0][0], "event_recap_sort-unfinished")
                # Deepest modal state must be checked before outer grid state.
                self.assertEqual(
                    co_calls[0][1],
                    [
                        ("event_recap_unfinished-radio-chosen", confirm_pos),
                        ("event_recap_display-setting", radio_pos),
                        ("event_recap_story-tab-chosen", dropdown_pos),
                    ],
                )
                self.assertEqual(co_calls[1][0], "event_recap_sort-asc")
                self.assertIn(("event_recap_sort-desc", (1204, 106)), co_calls[1][1])

    def test_to_main_page_handles_event_recap_screens_on_all_servers(self):
        for server in ("CN", "JP", "Global"):
            with self.subTest(server=server):
                captured = {}

                def fake_co_detect(_self, _rgb_ends, _rgb_reactions, _img_ends, img_reactions, *_args, **_kwargs):
                    captured["img_reactions"] = dict(img_reactions)
                    return "main_page"

                with patch.object(picture, "co_detect", side_effect=fake_co_detect):
                    Baas_thread.Baas_thread.to_main_page(SimpleNamespace(server=server))

                self.assertEqual(captured["img_reactions"]["event_recap_display-setting"], (1211, 88))
                self.assertEqual(captured["img_reactions"]["event_recap_menu"], (57, 38))

    def test_enter_archived_event_card_uses_co_detect_until_activity_menu(self):
        baas = self._make_baas("CN")
        captured = {}

        def fake_co_detect(_self, rgb_ends, rgb_possibles, img_ends, img_possibles, **kwargs):
            captured["img_ends"] = img_ends
            captured["img_possibles"] = img_possibles
            return "activity_menu"

        with patch.object(picture, "co_detect", side_effect=fake_co_detect):
            res = event_recap_story.enter_archived_event_card(baas, 685, 223)

        self.assertEqual(res, "activity_menu")
        self.assertEqual(captured["img_ends"], "activity_menu")
        self.assertEqual(captured["img_possibles"]["event_recap_story-tab-chosen"], (685, 223))
        keys = list(captured["img_possibles"].keys())
        self.assertLess(keys.index("plot_skip-plot-notice"), keys.index("plot_skip-plot-button"))
        self.assertLess(keys.index("plot_skip-plot-button"), keys.index("plot_menu"))
        self.assertEqual(keys[-1], "event_recap_story-tab-chosen")
        baas.click.assert_not_called()

    def test_implement_always_clicks_first_card_without_grid_scrolling(self):
        baas = self._make_baas("CN")
        statuses = ["cleared", "cleared", "already_cleared"]

        with (
            patch.object(event_recap_story, "to_event_recap_story"),
            patch.object(event_recap_story, "ensure_unfinished_sort") as mock_sort,
            patch.object(event_recap_story, "clear_single_archived_event", side_effect=statuses) as mock_clear,
        ):
            self.assertTrue(event_recap_story.implement(baas))

        self.assertEqual(mock_clear.call_count, 3)
        for c in mock_clear.call_args_list:
            self.assertEqual(c, call(baas, 685, 223))
        self.assertEqual(
            mock_sort.call_args_list,
            [
                call(baas, direction="asc"),
                call(baas, direction="asc"),
                call(baas, direction="asc"),
            ],
        )
        baas.swipe.assert_not_called()

    def test_inadequate_ap_returns_to_recap_via_co_detect_without_raw_click(self):
        baas = self._make_baas("CN")
        with patch.object(picture, "co_detect", return_value="purchase_ap_notice"):
            res = event_recap_story.run_story_episode(baas, "activity_task-info")
        self.assertEqual(res, "inadequate_ap")
        baas.click.assert_not_called()

        with (
            patch.object(event_recap_story, "to_event_recap_story") as mock_to_recap,
            patch.object(event_recap_story, "ensure_unfinished_sort"),
            patch.object(event_recap_story, "clear_single_archived_event", return_value="inadequate_ap"),
        ):
            self.assertTrue(event_recap_story.implement(baas))
        self.assertEqual(mock_to_recap.call_count, 2)

    def test_empty_self_formation_triggers_auto_choose_formation(self):
        baas = self._make_baas("CN")
        co_calls = [0]

        def fake_co_detect(*_args, **_kwargs):
            co_calls[0] += 1
            if co_calls[0] == 1:
                raise event_recap_story.FunctionCallTimeout("empty team")
            if co_calls[0] == 2:
                return "fighting_feature"
            return "activity_story-fight-success-confirm"

        with (
            patch.object(picture, "co_detect", side_effect=fake_co_detect),
            patch.object(event_recap_story.main_story, "auto_choose_formation") as mock_auto_form,
            patch.object(event_recap_story.main_story, "set_acc_and_auto") as mock_acc_auto,
        ):
            out = event_recap_story._start_and_finish_story_battle(baas, "plot_self-formation")

        self.assertEqual(out, "ok")
        mock_auto_form.assert_called_once()
        mock_acc_auto.assert_called_once_with(baas)

        # Non-plot formation screens must not invoke plot-only auto_choose_formation.
        with (
            patch.object(picture, "co_detect", side_effect=event_recap_story.FunctionCallTimeout("timeout")),
            patch.object(event_recap_story.main_story, "auto_choose_formation") as mock_auto_form_2,
        ):
            with self.assertRaises(event_recap_story.FunctionCallTimeout):
                event_recap_story._start_and_finish_story_battle(baas, "formation_edit1")
        mock_auto_form_2.assert_not_called()

    def test_core_mean_abs_diff_and_swipe_and_check_changed(self):
        a = np.full((20, 20, 3), 10, dtype=np.uint8)
        b = np.full((20, 20, 3), 15, dtype=np.uint8)
        self.assertAlmostEqual(color.calcTotalRGBMeanABSDiff(a, b), 5.0)
        self.assertAlmostEqual(color.calcTotalRGBMeanABSDiff(a, a), 0.0)

        baas = self._make_baas("CN")
        self.assertFalse(image.swipe_and_check_changed(baas, 907, 560, 907, 220, (680, 160, 1210, 680)))

        def shift_frame():
            baas.latest_img_array = np.full((720, 1280, 3), 120, dtype=np.uint8)

        baas.update_screenshot_array = shift_frame
        self.assertTrue(image.swipe_and_check_changed(baas, 907, 560, 907, 220, (680, 160, 1210, 680)))

        # wait_region_settle exits immediately when predicate turns truthy on a later frame.
        checks = [0]

        def advance_frame():
            checks[0] += 1
            baas.latest_img_array = np.full((720, 1280, 3), 120 + checks[0] * 10, dtype=np.uint8)

        baas.update_screenshot_array = advance_frame
        self.assertTrue(
            image.wait_region_settle(
                baas, (680, 160, 1210, 680), predicate=lambda: checks[0] >= 2, max_checks=5, stable_checks=2
            )
        )
        self.assertEqual(checks[0], 2)

        # wait_region_settle returns False once consecutive frames settle when predicate stays False.
        baas.update_screenshot_array = MagicMock()
        self.assertFalse(
            image.wait_region_settle(
                baas, (680, 160, 1210, 680), predicate=lambda: False, max_checks=5, stable_checks=2
            )
        )
        self.assertEqual(baas.update_screenshot_array.call_count, 2)

        # click_and_wait_change returns True once screenshot region changes after click, else False.
        baas_click = self._make_baas("CN")
        click_steps = [0]

        def change_on_second():
            click_steps[0] += 1
            if click_steps[0] >= 2:
                baas_click.latest_img_array = np.full((720, 1280, 3), 40, dtype=np.uint8)

        baas_click.update_screenshot_array = change_on_second
        self.assertTrue(image.click_and_wait_change(baas_click, 96, 215, (40, 155, 360, 620), max_checks=5))
        baas_click.click.assert_called_once_with(96, 215, count=1, duration=0.0)
        self.assertEqual(click_steps[0], 2)

        baas_stuck = self._make_baas("CN")
        self.assertFalse(image.click_and_wait_change(baas_stuck, 96, 215, (40, 155, 360, 620), max_checks=3))
        self.assertEqual(baas_stuck.update_screenshot_array.call_count, 3)

    def test_initial_padlock_unlock_waits_with_wait_region_settle(self):
        baas = self._make_baas("CN")
        button_calls = [0]

        def fake_find_buttons(_self):
            button_calls[0] += 1
            # First frame is covered by Stage 01 padlock-unlock glow; button appears during settle wait.
            return [] if button_calls[0] == 1 else [(1094, 170)]

        def fake_wait_settle(_self, _area, predicate=None, **_kwargs):
            return bool(predicate and predicate())

        with (
            patch.object(event_recap_story, "enter_archived_event_card", return_value="activity_menu"),
            patch.object(event_recap_story, "ensure_archived_story_tab"),
            patch.object(event_recap_story, "_find_visible_story_buttons", side_effect=fake_find_buttons),
            patch.object(event_recap_story, "_has_locked_story_stage", return_value=False),
            patch.object(image, "wait_region_settle", side_effect=fake_wait_settle) as mock_settle,
            patch.object(event_recap_story, "_is_stage_row_three_star", return_value=True),
            patch.object(image, "compare_image", return_value=True),
            patch.object(image, "swipe_and_check_changed", return_value=False),
        ):
            status = event_recap_story.clear_single_archived_event(baas, 685, 223)

        self.assertEqual(status, "already_cleared")
        mock_settle.assert_called_once()

    def test_locked_stage_without_switch_returns_blocked_not_already_cleared(self):
        baas = self._make_baas("CN")
        with (
            patch.object(event_recap_story, "enter_archived_event_card", return_value="activity_menu"),
            patch.object(event_recap_story, "ensure_archived_story_tab"),
            patch.object(event_recap_story, "_find_visible_story_buttons", return_value=[(1094, 170)]),
            patch.object(event_recap_story, "_is_stage_row_three_star", return_value=True),
            patch.object(event_recap_story, "_has_locked_story_stage", return_value=True),
            patch.object(event_recap_story, "_has_switch_event_button", return_value=False),
            patch.object(image, "compare_image", return_value=True),
            patch.object(image, "swipe_and_check_changed", return_value=False),
        ):
            status = event_recap_story.clear_single_archived_event(baas, 685, 223)

        self.assertEqual(status, "blocked_by_locked_stage")

    def test_linked_event_switch_ping_pong_clears_both_sides(self):
        baas = self._make_baas("CN")
        # Pass 1 (Side A): Stage 01 3-star, Stage 02 locked -> ("locked", False)
        # Pass 2 (Side B): Clears Wakamo stages -> ("cleared", True)
        # Pass 3 (Side A): Clears newly unlocked Stage 02 -> ("cleared", True)
        side_outcomes = [("locked", False), ("cleared", True), ("cleared", True)]
        with (
            patch.object(event_recap_story, "enter_archived_event_card", return_value="activity_menu"),
            patch.object(event_recap_story, "_clear_current_event_side", side_effect=side_outcomes) as mock_side,
            patch.object(event_recap_story, "_has_switch_event_button", return_value=True),
            patch.object(event_recap_story, "_switch_linked_event", return_value=True) as mock_switch,
        ):
            status = event_recap_story.clear_single_archived_event(baas, 685, 223)

        self.assertEqual(status, "cleared")
        self.assertEqual(mock_side.call_count, 3)
        self.assertEqual(mock_switch.call_count, 2)

    def test_linked_event_both_sides_locked_breaks_without_loop(self):
        baas = self._make_baas("CN")
        side_outcomes = [("locked", False), ("locked", False)]
        with (
            patch.object(event_recap_story, "enter_archived_event_card", return_value="activity_menu"),
            patch.object(event_recap_story, "_clear_current_event_side", side_effect=side_outcomes),
            patch.object(event_recap_story, "_has_switch_event_button", return_value=True),
            patch.object(event_recap_story, "_switch_linked_event", return_value=True) as mock_switch,
        ):
            status = event_recap_story.clear_single_archived_event(baas, 685, 223)

        self.assertEqual(status, "blocked_by_locked_stage")
        self.assertEqual(mock_switch.call_count, 1)

    def test_implement_skips_blocked_card_and_continues_to_next_card(self):
        baas = self._make_baas("CN")
        # Card #1 blocked -> skip to Card #2 (clears, next unfinished shifts into Card #2) -> Card #2 already_cleared -> stop.
        statuses = ["blocked_by_locked_stage", "cleared", "already_cleared"]
        with (
            patch.object(event_recap_story, "to_event_recap_story"),
            patch.object(event_recap_story, "ensure_unfinished_sort"),
            patch.object(event_recap_story, "clear_single_archived_event", side_effect=statuses) as mock_clear,
        ):
            self.assertTrue(event_recap_story.implement(baas))

        self.assertEqual(
            mock_clear.call_args_list,
            [
                call(baas, 685, 223),
                call(baas, 900, 223),
                call(baas, 900, 223),
            ],
        )

    def test_cooperative_stop_returns_false(self):
        baas = self._make_baas("CN")

        def stop_on_sort(_self, direction="asc"):
            _self.flag_run = False

        with (
            patch.object(event_recap_story, "to_event_recap_story"),
            patch.object(event_recap_story, "ensure_unfinished_sort", side_effect=stop_on_sort),
        ):
            self.assertFalse(event_recap_story.implement(baas))


if __name__ == "__main__":
    unittest.main()
