import os
from types import SimpleNamespace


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
            "main_page_notice2": (593, 80, 689, 112),
            "main_page_welcome-reward": (510, 105, 768, 137),
        },
        "Global_ko-kr": {
            "main_page_notice2": (614, 80, 666, 112),
            "main_page_welcome-reward": (583, 105, 697, 137),
        },
        "Global_zh-tw": {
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

    assert picture.GAME_ONE_TIME_POP_UPS["Global"]["main_page_notice2"] == (936, 96)
    assert picture.GAME_ONE_TIME_POP_UPS["Global"]["main_page_welcome-reward"] == (640, 548)

    captured = {}

    def _fake_co_detect(self, rgb_ends=None, rgb_reactions=None, img_ends=None, img_reactions=None, *a, **k):
        captured["img_reactions"] = dict(img_reactions)
        return "main_page"

    monkeypatch.setattr(picture, "co_detect", _fake_co_detect)
    Baas_thread.to_main_page(SimpleNamespace(server="Global"))

    assert captured["img_reactions"]["main_page_notice2"] == (936, 96)
    assert captured["img_reactions"]["main_page_welcome-reward"] == (640, 548)
