import logging
import runpy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from core import position
from module import collect_daily_free_power as free


ROOT = Path(__file__).resolve().parents[2]
MENU = "purchase-pyroxenes-menu"
AVAILABLE = "purchase-pyroxenes-daily-free-purchasable"
SOLD_OUT = "purchase-pyroxenes-daily-free-non-purchasable"
CONFIRM = "purchase-pyroxenes-confirm-purchase-notice"


class CollectDailyFreePowerTest(unittest.TestCase):
    def test_cn_purchase_finishes_when_the_package_sells_out(self):
        image_root = ROOT / "src/images/CN"
        areas = runpy.run_path(str(image_root / "x_y_range/main_page.py"))["x_y_range"]
        templates = {
            name: cv2.imread(str(image_root / "main_page" / f"{name}.png"))
            for name in (MENU, AVAILABLE, SOLD_OUT, CONFIRM)
        }
        images = {f"main_page_{name}": img for name, img in templates.items()}

        # Sold-out card from a 2560x1440 game screenshot after purchase.
        sold_out = cv2.imread(str(Path(__file__).with_name("fixtures") / "cn_daily_free_ap_sold_out.png"))
        self.assertIsNotNone(sold_out)

        def screenshot(features):
            frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
            for name, crop in features:
                x1, y1, x2, y2 = (value * 2 for value in areas[name])
                frame[y1:y2, x1:x2] = cv2.resize(crop, (x2 - x1, y2 - y1))
            return frame

        clicks = iter([(385, 479), (749, 571)])
        frames = iter([
            screenshot([(CONFIRM, templates[CONFIRM])]),
            screenshot([(MENU, templates[MENU]), (SOLD_OUT, sold_out)]),
        ])
        baas = SimpleNamespace(
            identifier="CN", server="CN", ratio=2, flag_run=True, is_android_device=False,
            rgb_feature={}, logger=logging.getLogger(__name__),
            latest_img_array=screenshot([(MENU, templates[MENU]), (AVAILABLE, templates[AVAILABLE])]),
        )

        def click(x, y):
            self.assertEqual((x, y), next(clicks, None), f"Unexpected click at {(x, y)}")

        def update_screenshot():
            baas.latest_img_array = next(frames)

        baas.click = click
        baas.update_screenshot_array = update_screenshot

        with patch.dict(position.image_dic, {"CN": images}), patch.dict(
            position.image_x_y_range, {"CN": {"main_page": areas}}
        ):
            self.assertEqual(free.collect_daily_free_power(baas), f"main_page_{SOLD_OUT}")
        self.assertIsNone(next(clicks, None))
