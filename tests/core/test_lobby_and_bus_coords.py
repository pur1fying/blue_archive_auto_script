"""Regression tests for server-specific lobby and business entry click coordinates."""
import importlib.util
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from module import (
    arena,
    clear_special_task_power,
    create,
    final_restriction_rls,
    group,
    group_story,
    joint_firing_drill,
    main_story,
    mini_story,
    rewarded_task,
    scrimmage,
    total_assault,
)
from module.explore_tasks import task_utils
from module.shop import shop_utils
from core import picture


def _load_serika_module():
    path = pathlib.Path(__file__).resolve().parents[2] / "module" / "dailyGameActivities" / "serikaSummerRamenStall.py"
    spec = importlib.util.spec_from_file_location("serikaSummerRamenStall", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


serikaSummerRamenStall = _load_serika_module()


class LobbyAndBusinessCoordsTests(unittest.TestCase):
    EXPECTED_BUS_BTN = {
        "CN": (1195, 576),
        "JP": (1200, 640),
        "Global": (1200, 640),
    }

    def _capture(self, call_fn, server: str):
        captured = {}

        def _fake_co_detect(self_arg, rgb_ends=None, rgb_possibles=None, img_ends=None, img_possibles=None, *args, **kwargs):
            captured["rgb_possibles"] = rgb_possibles
            captured["img_possibles"] = img_possibles
            return img_ends or rgb_ends

        baas = SimpleNamespace(
            server=server,
            static_config=SimpleNamespace(main_story_final_episode_num=5),
        )
        with patch.object(picture, "co_detect", side_effect=_fake_co_detect), patch.object(
            final_restriction_rls, "co_detect", side_effect=_fake_co_detect
        ):
            call_fn(baas)
        return captured

    def test_main_page_bus_button_constant(self):
        self.assertEqual(picture.MAIN_PAGE_BUS_BUTTON, self.EXPECTED_BUS_BTN)

    def test_all_business_entry_modules_use_server_bus_button(self):
        cases = [
            ("arena", lambda b: arena.to_tactical_challenge(b)),
            ("final_restriction_rls", lambda b: final_restriction_rls.to_page_select_stage_menu(b)),
            ("clear_special_task_power", lambda b: clear_special_task_power.to_commissions(b, 1)),
            ("task_utils.hard", lambda b: task_utils.to_hard_event(b)),
            ("task_utils.normal", lambda b: task_utils.to_normal_event(b)),
            ("rewarded_task.to_bounty", lambda b: rewarded_task.to_bounty(b, 1)),
            ("rewarded_task.to_choose_bounty", lambda b: rewarded_task.to_choose_bounty(b)),
            ("scrimmage.to_scrimmage", lambda b: scrimmage.to_scrimmage(b, 1)),
            ("scrimmage.to_choose_scrimmage", lambda b: scrimmage.to_choose_scrimmage(b)),
            ("joint_firing_drill", lambda b: joint_firing_drill.to_joint_firing_menu(b)),
            ("group_story", lambda b: group_story.to_group_story(b)),
            ("mini_story", lambda b: mini_story.to_mini_story(b)),
            ("main_story", lambda b: main_story.to_main_story(b)),
            ("serikaSummerRamenStall", lambda b: serikaSummerRamenStall.startGame(b)),
            ("total_assault", lambda b: total_assault.to_total_assault(b, True)),
        ]
        for server, expected_pos in self.EXPECTED_BUS_BTN.items():
            for name, fn in cases:
                with self.subTest(server=server, module=name):
                    cap = self._capture(fn, server)
                    self.assertEqual(cap["rgb_possibles"]["main_page"], expected_pos)

    def test_bottom_bar_and_business_card_server_coords(self):
        expected_shop = {"CN": (799, 653), "Global": (765, 653), "JP": (765, 653)}
        expected_craft = {"CN": (680, 650), "Global": (652, 650), "JP": (652, 650)}
        expected_group = {"CN": (578, 648), "Global": (565, 648), "JP": (565, 648)}
        expected_bounty = {"CN": (731, 431), "Global": (731, 378), "JP": (731, 378)}
        expected_drill = {"CN": (1002, 439), "Global": (1002, 439), "JP": (1002, 439)}

        for server in ("CN", "Global", "JP"):
            with self.subTest(server=server):
                self.assertEqual(self._capture(shop_utils.to_common_shop, server)["rgb_possibles"]["main_page"], expected_shop[server])
                self.assertEqual(self._capture(create.to_manufacture_store, server)["rgb_possibles"]["main_page"], expected_craft[server])
                self.assertEqual(self._capture(group.to_group, server)["rgb_possibles"]["main_page"], expected_group[server])
                self.assertEqual(self._capture(lambda b: rewarded_task.to_bounty(b, 1), server)["img_possibles"]["main_page_bus"], expected_bounty[server])
                self.assertEqual(self._capture(rewarded_task.to_choose_bounty, server)["img_possibles"]["main_page_bus"], expected_bounty[server])
                self.assertEqual(self._capture(joint_firing_drill.to_joint_firing_menu, server)["img_possibles"]["main_page_bus"], expected_drill[server])

    def test_cn_credit_points_ocr_regions(self):
        from core.Baas_thread import Baas_thread

        captured = []
        saved = {}
        baas = SimpleNamespace(
            server="CN",
            ocr=SimpleNamespace(
                get_region_res=lambda self_arg, region, *args: captured.append(region) or "592,972,328"
            ),
            config_set=SimpleNamespace(set=lambda key, val: saved.update({key: val})),
        )
        self.assertEqual(Baas_thread.get_creditpoints(baas, is_main_page=True), 592972328)
        self.assertEqual(Baas_thread.get_creditpoints(baas, is_main_page=False), 592972328)
        self.assertEqual(captured, [(671, 20, 819, 52), (745, 10, 912, 40)])
        self.assertEqual(saved["creditpoints"]["count"], 592972328)


if __name__ == "__main__":
    unittest.main()
