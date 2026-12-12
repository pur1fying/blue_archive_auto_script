import os
from types import SimpleNamespace

import cv2
import numpy as np


class _DummyLogger:
    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


def test_global_notice2_and_welcome_reward_assets_and_registrations(monkeypatch):
    from core.Baas_thread import Baas_thread
    from core import picture, position

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    expected_areas = {
        "Global_en-us": {
            "main_page_news": (38, 85, 70, 114),
            "main_page_notice2": (593, 80, 689, 112),
            "main_page_welcome-reward": (510, 105, 768, 137),
        },
        "Global_ko-kr": {
            "main_page_news": (38, 85, 70, 114),
            "main_page_notice2": (614, 80, 666, 112),
            "main_page_welcome-reward": (583, 105, 697, 137),
        },
        "Global_zh-tw": {
            "main_page_news": (38, 85, 70, 114),
            "main_page_notice2": (610, 80, 670, 112),
            "main_page_welcome-reward": (579, 105, 701, 137),
        },
    }

    for identifier, areas in expected_areas.items():
        baas = SimpleNamespace(
            identifier=identifier,
            server="Global",
            ratio=1.0,
            logger=_DummyLogger(),
            project_dir=root,
            current_game_activity=None,
            dailyGameActivity=None,
        )
        assert position.init_image_data(baas) is True
        for key, area in areas.items():
            assert position.get_area(identifier, key) == area
            tpl = position.image_dic[identifier][key]
            assert tpl.shape == (area[3] - area[1], area[2] - area[0], 3)

    assert picture.GAME_ONE_TIME_POP_UPS["Global"]["main_page_news"] == (1222, 42)
    assert picture.GAME_ONE_TIME_POP_UPS["Global"]["main_page_notice2"] == (936, 96)
    assert picture.GAME_ONE_TIME_POP_UPS["Global"]["main_page_welcome-reward"] == (640, 548)

    captured = {}

    def _fake_co_detect(self, rgb_ends=None, rgb_reactions=None, img_ends=None, img_reactions=None, *a, **k):
        captured["img_reactions"] = dict(img_reactions)
        return "main_page"

    monkeypatch.setattr(picture, "co_detect", _fake_co_detect)
    Baas_thread.to_main_page(SimpleNamespace(server="Global"))

    assert captured["img_reactions"]["main_page_news"] == (1222, 42)
    assert captured["img_reactions"]["main_page_notice2"] == (936, 96)
    assert captured["img_reactions"]["main_page_welcome-reward"] == (640, 548)


def _render_scaled_news_frame(template, scale, left, top, ratio=1.0):
    """Synthesize a 1280x720 (scaled by ratio) frame with a DPI-scaled news sidebar."""
    frame = np.full((720, 1280, 3), 24, dtype=np.uint8)
    frame[max(0, top - 15):680, max(0, left - 15):1250] = 255
    w = max(1, int(round(template.shape[1] * scale)))
    h = max(1, int(round(template.shape[0] * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    scaled = cv2.resize(template, (w, h), interpolation=interp)
    frame[top:top + h, left:left + w] = scaled
    if ratio != 1.0:
        frame = cv2.resize(frame, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
    return frame


def test_global_news_multiscale_detection_across_dpis_and_ratios(monkeypatch):
    from core import image, picture, position

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    init_baas = SimpleNamespace(
        identifier="Global_zh-tw",
        server="Global",
        ratio=1.0,
        logger=_DummyLogger(),
        project_dir=root,
        current_game_activity=None,
        dailyGameActivity=None,
    )
    assert position.init_image_data(init_baas) is True
    tpl = position.image_dic["Global_zh-tw"]["main_page_news"]

    # Simulate 160 / 180 / 213 / 240 / 320 DPI icon sizes and positions.
    dpi_cases = [
        (0.89, 34, 80, 1.0),
        (1.00, 38, 85, 1.0),
        (1.18, 46, 95, 1.0),
        (1.33, 50, 100, 1.0),
        (1.78, 67, 120, 1.0),
        (1.33, 50, 100, 0.75),
        (1.33, 50, 100, 1.5),
    ]
    for scale, left, top, ratio in dpi_cases:
        frame = _render_scaled_news_frame(tpl, scale, left, top, ratio=ratio)
        baas = SimpleNamespace(
            identifier="Global_zh-tw",
            server="Global",
            is_android_device=True,
            ratio=ratio,
            latest_img_array=frame,
        )
        assert picture.match_img_feature(baas, "main_page_news") is True

    # Negative: icon outside top-left search box or plain background must not match.
    far_frame = _render_scaled_news_frame(tpl, 1.0, 400, 300)
    far_baas = SimpleNamespace(
        identifier="Global_zh-tw",
        server="Global",
        is_android_device=True,
        ratio=1.0,
        latest_img_array=far_frame,
    )
    assert picture.match_img_feature(far_baas, "main_page_news") is False

    # Non-Android (e.g. Steam) skips Android multiscale search and keeps compare_image behavior.
    shifted_240 = _render_scaled_news_frame(tpl, 1.33, 50, 100)
    steam_baas = SimpleNamespace(
        identifier="Global_zh-tw",
        server="Global",
        is_android_device=False,
        ratio=1.0,
        latest_img_array=shifted_240,
    )
    assert picture.match_img_feature(steam_baas, "main_page_news") is False

    # Non-Global servers must keep using standard compare_image.
    called = []
    monkeypatch.setattr(image, "compare_image", lambda *args, **kwargs: called.append(args[1]) or False)
    cn_baas = SimpleNamespace(
        identifier="CN",
        server="CN",
        is_android_device=True,
        ratio=1.0,
        latest_img_array=shifted_240,
    )
    assert picture.match_img_feature(cn_baas, "main_page_news") is False
    assert called == ["main_page_news"]


def test_deal_with_pop_ups_clicks_global_news_at_updated_coord(monkeypatch):
    from core import color, picture, position

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    init_baas = SimpleNamespace(
        identifier="Global_zh-tw",
        server="Global",
        ratio=1.0,
        logger=_DummyLogger(),
        project_dir=root,
        current_game_activity=None,
        dailyGameActivity=None,
    )
    assert position.init_image_data(init_baas) is True
    tpl = position.image_dic["Global_zh-tw"]["main_page_news"]
    frame_240 = _render_scaled_news_frame(tpl, 1.33, 50, 100)

    clicks = []
    baas = SimpleNamespace(
        identifier="Global_zh-tw",
        server="Global",
        is_android_device=True,
        ratio=1.0,
        latest_img_array=frame_240,
        logger=_DummyLogger(),
        click=lambda x, y, *a, **k: clicks.append((x, y)),
    )
    monkeypatch.setattr(color, "match_rgb_feature", lambda *a, **k: False)

    res = picture.deal_with_pop_ups(
        baas,
        pop_ups_img_reactions={"main_page_news": picture.GAME_ONE_TIME_POP_UPS["Global"]["main_page_news"]},
    )
    assert res == (True, "main_page_news")
    assert clicks == [(1222, 42)]


def test_search_in_area_multiscale_edge_cases():
    from core import image, position

    baas = SimpleNamespace(
        identifier="Global_zh-tw",
        server="Global",
        ratio=1.0,
        latest_img_array=np.zeros((720, 1280, 3), dtype=np.uint8),
    )
    assert image.search_in_area_multiscale(baas, "main_page_nonexistent") is False
    assert image.search_in_area_multiscale(baas, "main_page_nonexistent", ret_max_val=True) == (False, 0)

    # Scale larger than search ROI should be skipped safely without OpenCV error.
    if "Global_zh-tw" in position.image_dic and "main_page_news" in position.image_dic["Global_zh-tw"]:
        found, score = image.search_in_area_multiscale(
            baas,
            "main_page_news",
            area=(0, 0, 20, 20),
            scales=(2.0,),
            ret_max_val=True,
        )
        assert found is False
        assert score == 0.0
