import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from core import position
from module import joint_firing_drill
from src.images.CN.x_y_range import joint_firing_drill as cn_drill_range


class _DummyLogger:
    def __init__(self):
        self.messages = []

    def info(self, msg):
        self.messages.append(msg)

    def error(self, msg):
        self.messages.append(msg)


class TestJointFiringDrillCN(unittest.TestCase):
    def test_cn_templates_exact_case_and_dimensions(self):
        img_dir = os.path.join("src", "images", "CN", cn_drill_range.path)
        actual_files = set(os.listdir(img_dir))
        for key, area in cn_drill_range.x_y_range.items():
            filename = f"{key}.png"
            self.assertIn(
                filename,
                actual_files,
                f"Template filename mismatch or missing (case-sensitive check): {filename}",
            )
            img = cv2.imread(os.path.join(img_dir, filename))
            self.assertIsNotNone(img, f"Failed to read template: {filename}")
            self.assertEqual(img.ndim, 3)
            self.assertEqual(img.shape[2], 3)
            expected_w = area[2] - area[0]
            expected_h = area[3] - area[1]
            self.assertEqual(
                (img.shape[1], img.shape[0]),
                (expected_w, expected_h),
                f"Template {filename} size does not match x_y_range {area}",
            )

    def test_cn_check_drill_state_detects_left_slot_open_without_retry(self):
        # Build a synthetic 1280x720 BGR frame placing CN templates at their registered coordinates.
        frame = np.full((720, 1280, 3), 240, dtype=np.uint8)
        for key in ("Assault-open", "Defense-next", "Shooting-lock"):
            x1, y1, x2, y2 = cn_drill_range.x_y_range[key]
            tpl = cv2.imread(os.path.join("src", "images", "CN", cn_drill_range.path, f"{key}.png"))
            frame[y1:y2, x1:x2] = tpl

        logger = _DummyLogger()
        retries = []

        def _update_screenshot():
            retries.append(True)

        baas = SimpleNamespace(
            identifier="CN",
            server="CN",
            ratio=1.0,
            latest_img_array=frame,
            logger=logger,
            current_game_activity=None,
            dailyGameActivity=None,
            update_screenshot_array=_update_screenshot,
        )
        position.initialized_image["CN"] = False
        self.assertTrue(position.init_image_data(baas))

        result = joint_firing_drill.check_drill_state(baas)
        self.assertEqual(result, ("Assault", "open"))
        self.assertEqual(retries, [])

    def test_cn_to_drill_uses_updated_left_slot_button_coordinate(self):
        captured = {}

        def _fake_co_detect(baas, rgb_ends, rgb_possibles, img_ends, img_possibles, skip_first):
            captured["img_possibles"] = img_possibles
            return "drill_Season-Record"

        baas = SimpleNamespace(server="CN")
        with patch.object(joint_firing_drill.picture, "co_detect", side_effect=_fake_co_detect):
            joint_firing_drill.to_drill(baas, "Assault")

        self.assertEqual(captured["img_possibles"]["drill_select-drill-menu"], (166, 440))


if __name__ == "__main__":
    unittest.main()
