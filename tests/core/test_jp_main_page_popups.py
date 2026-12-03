import os
from types import SimpleNamespace


class _DummyLogger:
    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


def test_jp_account_transfer_notice_asset_and_registrations(monkeypatch):
    from core.Baas_thread import Baas_thread
    from core import picture, position

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    baas = SimpleNamespace(
        identifier="JP",
        server="JP",
        ratio=1.0,
        logger=_DummyLogger(),
        project_dir=root,
        current_game_activity=None,
        dailyGameActivity=None,
    )
    assert position.init_image_data(baas) is True

    area = position.get_area("JP", "main_page_account-transfer-notice")
    assert area == (416, 121, 863, 157)
    tpl = position.image_dic["JP"]["main_page_account-transfer-notice"]
    assert tpl.shape[:2] == (area[3] - area[1], area[2] - area[0])

    assert picture.GAME_ONE_TIME_POP_UPS["JP"]["main_page_account-transfer-notice"] == (1006, 138)
    assert picture.GAME_ONE_TIME_POP_UPS["JP"]["main_page_draw-card-point-exchange-to-stone-piece-notice"] == (
        933,
        155,
    )
    assert "main_page_draw-card-point-exchange-to-stone-piece-notice" in position.image_dic["JP"]

    captured = {}

    def _fake_co_detect(self, rgb_ends=None, rgb_reactions=None, img_ends=None, img_reactions=None, *a, **k):
        captured["img_reactions"] = dict(img_reactions)
        return "main_page"

    monkeypatch.setattr(picture, "co_detect", _fake_co_detect)
    Baas_thread.to_main_page(SimpleNamespace(server="JP"))

    assert captured["img_reactions"]["main_page_account-transfer-notice"] == (1006, 138)
    assert captured["img_reactions"]["main_page_draw-card-point-exchange-to-stone-piece-notice"] == (933, 155)
