import json
import logging
import os
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

from core.exception import FunctionCallTimeout
from core.geometry.parallelogram import Parallelogram
from core.image import check_geometry_pixels
from module import final_restriction_rls as frr
from module import main_story
from core import picture


class _DummyLogger:
    def __init__(self):
        self.messages = []

    def info(self, msg):
        self.messages.append(("info", msg))

    def warning(self, msg):
        self.messages.append(("warning", msg))

    def error(self, msg):
        self.messages.append(("error", msg))


def test_parse_battle_open_time_handles_missing_spaces_and_separators():
    now = datetime(2026, 11, 28, 20, 0)
    # CN live dropped-space OCR output
    start, end = frr._parse_battle_open_time("11/2714:00~ 12/17 03:59", now=now)
    assert start == datetime(2026, 11, 27, 14, 0)
    assert end == datetime(2026, 12, 17, 3, 59)

    # Global_zh-tw live dropped-space OCR output with hyphens
    start, end = frr._parse_battle_open_time("11-1110:00~12-08 02:59", now=now)
    assert start == datetime(2026, 11, 11, 10, 0)
    assert end == datetime(2026, 12, 8, 2, 59)

    # Missing '~' separator (must not split on date hyphen)
    start, end = frr._parse_battle_open_time("11-11 10:00-12-08 02:59", now=now)
    assert start == datetime(2026, 11, 11, 10, 0)
    assert end == datetime(2026, 12, 8, 2, 59)

    # Cross-year rollover (Dec -> Jan when currently in Dec)
    start, end = frr._parse_battle_open_time("12/20 10:00 ~ 01/15 02:59", now=datetime(2026, 12, 25, 12, 0))
    assert start == datetime(2026, 12, 20, 10, 0)
    assert end == datetime(2027, 1, 15, 2, 59)

    # Cross-year rollover (Dec -> Jan when currently in Jan)
    start, end = frr._parse_battle_open_time("12/20 10:00 ~ 01/15 02:59", now=datetime(2027, 1, 2, 12, 0))
    assert start == datetime(2026, 12, 20, 10, 0)
    assert end == datetime(2027, 1, 15, 2, 59)

    # Unparseable text returns None instead of raising ValueError
    assert frr._parse_battle_open_time("garbage", now=now) is None
    assert frr._parse_battle_open_time("13/99 25:99 ~ 12/08 02:59", now=now) is None


def test_parse_battle_next_open_time_supports_hyphen_and_slash():
    now = datetime(2026, 11, 28, 20, 0)
    assert frr._parse_battle_next_open_time("12-15", "Global", now=now) == datetime(2026, 12, 15, 10, 0)
    assert frr._parse_battle_next_open_time("12/15", "CN", now=now) == datetime(2026, 12, 15, 11, 0)
    # Cross-year rollover when parsed date is > 7 days in the past
    assert frr._parse_battle_next_open_time("01-10", "JP", now=now) == datetime(2027, 1, 10, 10, 0)
    assert frr._parse_battle_next_open_time("", "Global", now=now) is None

    # Opening-day delayed unlock (e.g. JP 11:00 or CN 14:00) must retry in +1h, NOT jump +1 year
    jp_open_day = datetime(2026, 11, 26, 10, 1)
    assert frr._parse_battle_next_open_time("11/26", "JP", now=jp_open_day) == datetime(2026, 11, 26, 11, 1)
    cn_open_day = datetime(2026, 11, 27, 11, 5)
    assert frr._parse_battle_next_open_time("11/27", "CN", now=cn_open_day) == datetime(2026, 11, 27, 12, 5)
    # Exact tie and <= 7-day boundary retry in +1h; > 7 days rolls over +1 year
    assert frr._parse_battle_next_open_time("11/26", "JP", now=datetime(2026, 11, 26, 10, 0)) == datetime(2026, 11, 26, 11, 0)
    assert frr._parse_battle_next_open_time("11/26", "JP", now=datetime(2026, 12, 3, 10, 0)) == datetime(2026, 12, 3, 11, 0)
    assert frr._parse_battle_next_open_time("11/26", "JP", now=datetime(2026, 12, 3, 10, 1)) == datetime(2027, 11, 26, 10, 0)


def test_parse_highest_passed_stage():
    assert frr._parse_highest_passed_stage("") == 0
    assert frr._parse_highest_passed_stage("24 (2026/11/28)") == 24
    assert frr._parse_highest_passed_stage("99(11-28)") == 99
    assert frr._parse_highest_passed_stage("124") == 124
    # Dropped '(' with trailing date must not clamp year/date garbage to 124
    assert frr._parse_highest_passed_stage("20261128") == 0
    assert frr._parse_highest_passed_stage("49 2026/11/28") == 49
    # All 5 server formats: CN, JP, Global_en-us, Global_zh-tw, Global_ko-kr
    assert frr._parse_highest_passed_stage("62阶 (04:06.567)") == 62
    assert frr._parse_highest_passed_stage("62阶（04:06.567）") == 62
    assert frr._parse_highest_passed_stage("24段階 (01:23.456)") == 24
    assert frr._parse_highest_passed_stage("クリア記録がありません。") == 0
    assert frr._parse_highest_passed_stage("Stage 16 (02:03.333)") == 16
    assert frr._parse_highest_passed_stage("16 (02:03.333)") == 16
    assert frr._parse_highest_passed_stage("12階段(02:17.100)") == 12
    # Korean dict lacks '('; strip MM:SS timestamp so stage digits extract cleanly and time never leaks
    assert frr._parse_highest_passed_stage("62단계 04:06 567") == 62
    assert frr._parse_highest_passed_stage("16단계102:033332") == 16
    assert frr._parse_highest_passed_stage("단계 04:06") == 0
    assert frr._parse_highest_passed_stage("단계102:033332") == 0
    assert frr._parse_highest_passed_stage("623(04:06.567)") == 0


def test_log_clear_unit_info_does_not_let_later_empty_row_override_valid_row():
    baas = SimpleNamespace(logger=_DummyLogger())
    # Row 0 valid (all owned), Row 1-3 empty
    state = np.zeros((4, 10), dtype=int)
    state[0, :] = 2
    assert frr.log_clear_unit_info(baas, state, 0, 0.01) == 0

    # All 4 rows empty -> -1
    empty_state = np.zeros((4, 10), dtype=int)
    assert frr.log_clear_unit_info(baas, empty_state, 0, 0.01) == -1

    # Row 0 invalid (2 unavailable > max_absent=0), Rows 1-3 empty -> None (not -1)
    partial_invalid = np.zeros((4, 10), dtype=int)
    partial_invalid[0, :] = 2
    partial_invalid[0, 0] = 1
    partial_invalid[0, 1] = 1
    assert frr.log_clear_unit_info(baas, partial_invalid, 0, 0.01) is None


def test_push_stage_selects_new_region_when_crossing_24_to_49(monkeypatch):
    calls = []
    baas = SimpleNamespace(
        logger=_DummyLogger(),
        config=SimpleNamespace(final_restriction_rls={}),
        config_set=SimpleNamespace(set=lambda k, v: calls.append(("set", k, dict(v)))),
    )

    monkeypatch.setattr(frr, "to_page_select_stage", lambda self, click=True: calls.append(("to_select_stage", click)))
    monkeypatch.setattr(frr, "select_stage", lambda self, idx: calls.append(("select_stage", idx)) or True)
    monkeypatch.setattr(
        frr,
        "select_accurate_stage",
        lambda self, stage, idx: calls.append(("select_accurate_stage", stage, idx)) or True,
    )
    # Win stage 24, then lose stage 49 and everything in binary search
    outcomes = {24: True}
    monkeypatch.setattr(
        frr,
        "complete_battle",
        lambda self: outcomes.get(calls[-1][1], False),
    )

    assert frr.push_stage(baas, 0) is True
    # Must enter select_stage with click=True for BOTH region 0 (01-24) and region 1 (25-49)
    assert ("to_select_stage", True) == calls[0]
    assert ("select_stage", 0) == calls[1]
    assert ("select_accurate_stage", 24, 0) == calls[2]
    region_1_pos = calls.index(("select_stage", 1))
    assert calls[region_1_pos - 1] == ("to_select_stage", True)
    assert calls[region_1_pos + 1] == ("select_accurate_stage", 49, 1)


def test_implement_closed_state_skips_reward_details(monkeypatch):
    calls = []
    baas = SimpleNamespace(
        logger=_DummyLogger(),
        to_main_page=lambda: calls.append("to_main_page"),
        next_time=0,
    )
    monkeypatch.setattr(frr, "to_page_select_stage_menu", lambda self: calls.append("to_menu"))
    monkeypatch.setattr(frr, "get_open_state", lambda self: "Close")
    monkeypatch.setattr(
        frr,
        "get_highest_passed_stage",
        lambda self: pytest.fail("get_highest_passed_stage must not be called when closed"),
    )
    future = datetime.now().replace(microsecond=0)
    monkeypatch.setattr(frr, "detect_battle_next_open_time", lambda self: future)

    assert frr.implement(baas) is True
    assert calls == ["to_main_page", "to_menu"]


def test_select_accurate_stage_preserves_box_index_pairing_on_ocr_glitch(monkeypatch):
    captured = {}

    class _FakeOcr:
        def __init__(self):
            # Box 0 -> 1, Box 1 -> 2, Box 2 -> 37 (out of range), Box 3 -> 4, Box 4 -> 5
            self.vals = iter([1, 2, 37, 4, 5])
            self.preprocess_callbacks = []

        def recognize_int(self, baas, region, log_info="", preprocess_img=None):
            self.preprocess_callbacks.append(preprocess_img)
            return next(self.vals)

    baas = SimpleNamespace(
        logger=_DummyLogger(),
        ocr=_FakeOcr(),
        rgb_feature={},
        swipe=lambda *a, **k: None,
        update_screenshot_array=lambda: None,
    )
    # 5 boxes at distinct x positions
    monkeypatch.setattr(
        frr,
        "get_stage_index_boxes",
        lambda self: [(583, 1), (691, 0), (804, 0), (915, 0), (1025, 0)],
    )

    def _fake_co_detect(self, rgb_end=None, rgb_possibles=None, **kwargs):
        captured["rgb_end"] = rgb_end
        captured["rgb_possibles"] = rgb_possibles
        captured["check_points"] = self.rgb_feature[rgb_end][0]
        return rgb_end

    monkeypatch.setattr(frr, "co_detect", _fake_co_detect)

    # Searching for stage 4 MUST select box x=915, NOT box x=804!
    assert frr.select_accurate_stage(baas, 4, 0) is True
    click_x, click_y = captured["rgb_possibles"]["final-restriction-rls-target-stage-not-selected"]
    assert click_x == 915 + 45
    assert click_y == 486
    # Check points must be decoupled from click point
    for px, py in captured["check_points"]:
        assert (px, py) != (click_x, click_y)
        assert px == 915 + 66 or px == 915 + 78
        assert py == 472


def test_check_geometry_pixels_uses_bgr_to_rgb_channel_order():
    # Pure red in OpenCV BGR is (B=0, G=0, R=255)
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    img[:, :, 2] = 255  # R = 255, G = 0, B = 0
    para = Parallelogram(20, 60, 0, 20, -2, 10)
    # Color range allows R in [200, 255], G in [0, 50], B in [0, 50]
    assert check_geometry_pixels(img, para, (200, 255, 0, 50, 0, 50), threshold=10) is True
    # Color range allows B in [200, 255], R in [0, 50] -> must fail for pure red image
    assert check_geometry_pixels(img, para, (0, 50, 0, 50, 200, 255), threshold=10) is False


def test_flatten_stage_index_bg_unselected_and_selected():
    # Unselected card: left dark bg, right bright bg across diagonal, top-left dark wedge, neutral grey digit
    unsel = np.zeros((10, 10, 3), dtype=np.uint8)
    unsel[:, :5] = (137, 94, 78)   # BGR of RGB(78, 94, 137) dark bg
    unsel[:, 5:] = (169, 127, 107) # BGR of RGB(107, 127, 169) bright bg across diagonal
    unsel[0:2, 0:2] = (77, 42, 41) # BGR of RGB(41, 42, 77) dark top-left border wedge
    unsel[4:6, 2:4] = (177, 162, 157)  # BGR of RGB(157, 162, 177) digit core

    flat_u = frr._flatten_stage_index_bg(unsel, is_selected=False)
    # Digit core preserved verbatim
    assert np.all(flat_u[4:6, 2:4] == (177, 162, 157))
    # Right bright bg and top-left dark wedge both flattened to uniform (137, 94, 78)
    assert np.all(flat_u[:, 5:] == (137, 94, 78))
    assert np.all(flat_u[0:2, 0:2] == (137, 94, 78))

    # Selected card: lavender bg, Pointer Location pure red dot, cyan glow, dark-purple digit core
    sel = np.full((10, 10, 3), (244, 199, 204), dtype=np.uint8)  # BGR of RGB(204, 199, 244)
    sel[2:4, 6:8] = (0, 0, 255)      # BGR of pure red Pointer Location dot RGB(255, 0, 0)
    sel[0:2, 8:10] = (255, 250, 180) # BGR of bright cyan/white glow
    sel[4:6, 2:4] = (110, 61, 94)    # BGR of RGB(94, 61, 110) dark-purple digit core

    flat_s = frr._flatten_stage_index_bg(sel, is_selected=True)
    # Digit core preserved verbatim
    assert np.all(flat_s[4:6, 2:4] == (110, 61, 94))
    # Pointer Location red dot and bright glow flattened to uniform (244, 199, 204)
    assert np.all(flat_s[2:4, 6:8] == (244, 199, 204))
    assert np.all(flat_s[0:2, 8:10] == (244, 199, 204))


def test_to_page_select_stage_menu_uses_server_bus_position(monkeypatch):
    expected = {
        "CN": (1118, 589),
        "Global": (1010, 589),
        "JP": (1010, 589),
    }
    for server, bus_pos in expected.items():
        captured = {}

        def _fake_co_detect(self, rgb_end=None, rgb_possibles=None, img_end=None, img_possibles=None, **kwargs):
            captured["rgb_possibles"] = rgb_possibles
            captured["img_possibles"] = img_possibles
            captured["img_end"] = img_end
            return img_end

        monkeypatch.setattr(frr, "co_detect", _fake_co_detect)
        baas = SimpleNamespace(server=server)
        frr.to_page_select_stage_menu(baas)
        assert captured["rgb_possibles"] == {
            "main_page": frr.MAIN_PAGE_BUS_BUTTON[server],
            "story_spoiler_warning": (772, 658),
        }
        assert captured["img_possibles"]["main_page_bus"] == bus_pos
        assert captured["img_end"] == "final_restriction_rls_menu"


def _make_battle_hud_frame(speed_rgb, auto_left_rgb, auto_right_rgb=None):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    # OpenCV stores BGR
    frame[621, 1180] = speed_rgb[::-1]
    frame[677, 1170] = auto_left_rgb[::-1]
    frame[677, 1250] = (auto_right_rgb or auto_left_rgb)[::-1]
    return frame


def test_rgb_feature_jsons_define_exact_baas_cpp_battle_features():
    expected = {
        "fight_acc_phase1": [[[1180, 621]], [[195, 245, 195, 245, 195, 255]]],
        "fight_acc_phase2": [[[1180, 621]], [[100, 150, 200, 255, 200, 255]]],
        "fight_acc_phase3": [[[1180, 621]], [[200, 255, 180, 255, 0, 80]]],
        "fight_auto_off": [[[1170, 677]], [[195, 255, 195, 255, 195, 234]]],
        "fight_auto_on": [[[1170, 677]], [[200, 255, 180, 255, 0, 150]]],
    }
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for srv in ["CN", "JP", "Global_en-us", "Global_ko-kr", "Global_zh-tw"]:
        path = os.path.join(root, "src", "rgb_feature", f"{srv}.json")
        with open(path, "r", encoding="utf-8") as f:
            rf = json.load(f)["rgb_feature"]
        for key, value in expected.items():
            assert rf[key] == value, f"{srv}.json mismatch for {key}: {rf.get(key)}"


def test_main_story_get_acceleration_and_get_auto_reject_white_flash():
    def _baas(frame):
        return SimpleNamespace(ratio=1.0, latest_img_array=frame)

    # Pure-white intro flashes must NOT be misclassified as 1x
    assert main_story.get_acceleration(_baas(_make_battle_hud_frame((255, 255, 255), (216, 217, 214)))) == -1
    assert main_story.get_acceleration(_baas(_make_battle_hud_frame((255, 255, 227), (215, 215, 212)))) == -1
    # Settled 1x / 2x / 3x
    assert main_story.get_acceleration(_baas(_make_battle_hud_frame((220, 222, 226), (210, 212, 215)))) == 1
    assert main_story.get_acceleration(_baas(_make_battle_hud_frame((118, 235, 253), (211, 214, 214)))) == 2
    assert main_story.get_acceleration(_baas(_make_battle_hud_frame((255, 219, 32), (207, 210, 212)))) == 3

    # Auto OFF (B <= 234), Auto ON (B <= 150), and off->on white flash (B >= 235 -> ON, never OFF)
    assert main_story.get_auto(_baas(_make_battle_hud_frame((255, 219, 32), (212, 214, 218)))) == 0
    assert main_story.get_auto(_baas(_make_battle_hud_frame((255, 219, 32), (245, 220, 120)))) == 1
    assert main_story.get_auto(_baas(_make_battle_hud_frame((255, 219, 32), (245, 248, 250)))) == 1
    assert main_story.get_auto(_baas(_make_battle_hud_frame((255, 219, 32), (100, 100, 100), (245, 248, 250)))) == 1


def test_main_story_set_acc_and_auto_closed_loop_and_timeout(monkeypatch):
    # Closed-loop through real picture.co_detect:
    # Speed: white flash (0 clicks) -> 1x (click) -> 2x (click) -> 3x (done)
    # Auto:  off (click) -> off->on white flash (0 clicks!) -> on (done)
    frames = [
        _make_battle_hud_frame((255, 255, 255), (212, 214, 218)),  # 0: speed flash
        _make_battle_hud_frame((220, 222, 226), (212, 214, 218)),  # 1: 1x + auto off
        _make_battle_hud_frame((118, 235, 253), (212, 214, 218)),  # 2: 2x + auto off
        _make_battle_hud_frame((255, 219, 32), (212, 214, 218)),   # 3: 3x + auto off (set_acc ends, set_auto clicks)
        _make_battle_hud_frame((255, 219, 32), (245, 248, 250)),   # 4: off->on white flash (must NOT click)
        _make_battle_hud_frame((255, 219, 32), (245, 220, 120)),   # 5: 3x + auto on (done)
    ]
    idx = {"i": 0}
    clicks = []

    def _update():
        idx["i"] = min(idx["i"] + 1, len(frames) - 1)
        baas.latest_img_array = frames[idx["i"]]

    baas = SimpleNamespace(
        flag_run=True,
        is_android_device=False,
        ratio=1.0,
        logger=_DummyLogger(),
        rgb_feature={},
        latest_img_array=frames[0],
        click=lambda x, y, **kw: clicks.append((idx["i"], x, y)),
        update_screenshot_array=_update,
    )
    monkeypatch.setattr(picture.color, "wait_loading", lambda self: None)
    monkeypatch.setattr(picture, "match_img_feature", lambda self, *a, **k: False)
    monkeypatch.setattr(picture, "deal_with_pop_ups", lambda self, *a, **k: False)

    res = main_story.set_acc_and_auto(baas)
    assert res == "fight_auto_on"
    assert clicks == [
        (1, 1254, 610),
        (2, 1254, 610),
        (3, 1249, 689),
    ]

    # Timeout safety: FunctionCallTimeout is caught and logged as warning, returning None
    timeout_logger = _DummyLogger()
    baas_to = SimpleNamespace(logger=timeout_logger, rgb_feature={})

    def _raise_timeout(*a, **k):
        raise FunctionCallTimeout("Co_detect function timeout reached.")

    monkeypatch.setattr(main_story.picture, "co_detect", _raise_timeout)
    assert main_story.set_acc(baas_to, time_out=5) is None
    assert main_story.set_auto(baas_to, time_out=5) is None
    assert len([m for lvl, m in timeout_logger.messages if lvl == "warning"]) == 2

    # Short-circuit: if set_acc exits on battle-end image, set_auto is skipped
    calls = []
    monkeypatch.setattr(main_story, "set_acc", lambda self, **k: (calls.append("set_acc"), "normal_task_fight-confirm")[1])
    monkeypatch.setattr(main_story, "set_auto", lambda self, **k: (calls.append("set_auto"), "fight_auto_on")[1])
    assert main_story.set_acc_and_auto(baas_to) == "normal_task_fight-confirm"
    assert calls == ["set_acc"]


def test_enter_battle_registers_fighting_ready_with_pause_button(monkeypatch):
    base_pts = [[755, 694], [715, 678], [744, 681]]
    base_rgbs = [[0, 75, 165, 227, 235, 255], [0, 90, 57, 92, 120, 200], [0, 90, 57, 92, 120, 200]]
    captured = {}

    def _fake_co_detect(self, rgb_end=None, *a, **k):
        captured["rgb_end"] = rgb_end
        return rgb_end

    baas = SimpleNamespace(
        rgb_feature={"final-restriction-rls-fighting_feature": [list(base_pts), list(base_rgbs)]},
    )
    monkeypatch.setattr(frr, "co_detect", _fake_co_detect)

    ret = frr.enter_battle(baas)
    assert ret == "final-restriction-rls-fighting-ready"
    assert captured["rgb_end"] == "final-restriction-rls-fighting-ready"
    # Base fighting_feature remains untouched for wait_battle_result()
    assert baas.rgb_feature["final-restriction-rls-fighting_feature"] == [base_pts, base_rgbs]
    ready_pts, ready_rgbs = baas.rgb_feature["final-restriction-rls-fighting-ready"]
    assert ready_pts == base_pts + frr.FINAL_RESTRICTION_RLS_BATTLE_PAUSE_POINTS
    assert ready_rgbs == base_rgbs + frr.FINAL_RESTRICTION_RLS_BATTLE_PAUSE_RGBS


def test_complete_battle_calls_set_acc_and_auto_only_when_fighting_ready(monkeypatch):
    # Case 1: enter_battle returns fighting-ready -> calls set_acc_and_auto once, zero sleep
    events = []
    baas = SimpleNamespace(
        ratio=1.0,
        logger=_DummyLogger(),
        config=SimpleNamespace(final_restriction_rls_employ_formation_method="default"),
    )
    monkeypatch.setattr(frr, "enter_battle", lambda self: (events.append("enter_battle"), "final-restriction-rls-fighting-ready")[1])
    monkeypatch.setattr(
        frr,
        "set_acc_and_auto",
        lambda self, img_ends=None: events.append(("set_acc_and_auto", tuple(img_ends or ()))),
    )
    monkeypatch.setattr(frr, "wait_battle_result", lambda self: (events.append("wait_battle_result"), True)[1])
    monkeypatch.setattr(frr, "to_page_select_accurate_stage", lambda self, x=None: events.append("to_accurate"))
    monkeypatch.setattr(frr.time, "sleep", lambda s: pytest.fail("time.sleep must not be called"))

    assert frr.complete_battle(baas) is True
    assert events == [
        "enter_battle",
        ("set_acc_and_auto", tuple(frr.FINAL_RESTRICTION_RLS_BATTLE_END_IMGS)),
        "wait_battle_result",
        "to_accurate",
    ]

    # Case 2: enter_battle already ended on fight-confirm -> skips set_acc_and_auto
    events_ended = []
    monkeypatch.setattr(frr, "enter_battle", lambda self: (events_ended.append("enter_battle"), "normal_task_fight-confirm")[1])
    monkeypatch.setattr(frr, "set_acc_and_auto", lambda self, **kw: events_ended.append("set_acc_and_auto"))
    monkeypatch.setattr(frr, "wait_battle_result", lambda self: (events_ended.append("wait_battle_result"), True)[1])
    monkeypatch.setattr(frr, "to_page_select_accurate_stage", lambda self, x=None: events_ended.append("to_accurate"))

    assert frr.complete_battle(baas) is True
    assert events_ended == [
        "enter_battle",
        "wait_battle_result",
        "to_accurate",
    ]


def test_select_accurate_stage_dismisses_delayed_best_record_popup(monkeypatch):
    state = {"best_record_open": True, "dismissed": 0}

    class _FakeOcr:
        def recognize_int(self, baas, region, log_info="", preprocess_img=None):
            return 18

    baas_sel = SimpleNamespace(
        logger=_DummyLogger(),
        ocr=_FakeOcr(),
        rgb_feature={},
        swipe=lambda *a, **k: None,
        update_screenshot_array=lambda: None,
    )
    monkeypatch.setattr(
        frr,
        "get_stage_index_boxes",
        lambda self: [] if state["best_record_open"] else [(700, 0)],
    )
    monkeypatch.setattr(
        frr,
        "compare_image",
        lambda self, name, *a, **k: name == "final_restriction_rls_best-record" and state["best_record_open"],
    )

    def _dismiss(self, x=None):
        state["dismissed"] += 1
        state["best_record_open"] = False

    monkeypatch.setattr(frr, "to_page_select_accurate_stage", _dismiss)
    monkeypatch.setattr(frr, "co_detect", lambda self, *a, **k: "final-restriction-rls-target-stage-selected")

    assert frr.select_accurate_stage(baas_sel, 18, 0) is True
    assert state["dismissed"] == 1


def test_global_zh_tw_network_unstable_template_and_popup_handler(monkeypatch):
    from core import position

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    baas = SimpleNamespace(
        identifier="Global_zh-tw",
        server="Global",
        ratio=1.0,
        logger=_DummyLogger(),
        project_dir=root,
        current_game_activity=None,
        dailyGameActivity=None,
    )
    assert position.init_image_data(baas) is True
    area = position.get_area("Global_zh-tw", "main_page_net-work-unstable")
    assert area == (440, 290, 840, 380)
    tpl = position.image_dic["Global_zh-tw"]["main_page_net-work-unstable"]
    assert tpl.shape[:2] == (90, 400)

    # deal_with_pop_ups clicks Reconnect (767, 501) on first match and throttles repeat clicks within 2s
    clicks = []
    baas.last_click_time = 0
    baas.last_click_position = (0, 0)
    baas.last_click_name = ""
    baas.click = lambda x, y, **kw: clicks.append((x, y))
    monkeypatch.setattr(picture.color, "match_rgb_feature", lambda self, name: False)
    monkeypatch.setattr(picture.image, "compare_image", lambda self, name, *a, **k: name == "main_page_net-work-unstable")

    assert picture.deal_with_pop_ups(baas) == (True, "main_page_net-work-unstable")
    assert clicks == [(767, 501)]
    # Immediate second call within 2s must not spam-click while reconnect settles
    assert picture.deal_with_pop_ups(baas) == (True, "main_page_net-work-unstable")
    assert clicks == [(767, 501)]

    # Baas_thread.to_main_page must check main_page_net-work-unstable BEFORE generic normal_task_unlock-notice
    from core.Baas_thread import Baas_thread
    captured_reactions = {}

    def _fake_co_detect(self, rgb_ends=None, rgb_reactions=None, img_ends=None, img_reactions=None, *a, **k):
        captured_reactions["keys"] = list(img_reactions.keys())
        captured_reactions["map"] = dict(img_reactions)
        return "main_page"

    monkeypatch.setattr(picture, "co_detect", _fake_co_detect)
    Baas_thread.to_main_page(SimpleNamespace(server="Global"))
    keys = captured_reactions["keys"]
    assert captured_reactions["map"]["main_page_net-work-unstable"] == (767, 501)
    assert captured_reactions["map"]["final_restriction_rls_fail-confirm"] == (772, 658)
    assert keys.index("main_page_net-work-unstable") < keys.index("normal_task_unlock-notice")


def test_all_servers_have_frr_fail_confirm_asset_and_region():
    from core import position

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    expected_boxes = {
        "CN": (775, 637, 803, 676),
        "JP": (732, 637, 803, 676),
        "Global_en-us": (692, 637, 832, 676),
        "Global_zh-tw": (732, 637, 812, 676),
        "Global_ko-kr": (742, 637, 802, 676),
    }
    for ident, exp_box in expected_boxes.items():
        baas = SimpleNamespace(
            identifier=ident,
            server="Global" if ident.startswith("Global") else ident,
            ratio=1.0,
            logger=_DummyLogger(),
            project_dir=root,
            current_game_activity=None,
            dailyGameActivity=None,
        )
        assert position.init_image_data(baas) is True
        area = position.get_area(ident, "final_restriction_rls_fail-confirm")
        assert area == exp_box
        tpl = position.image_dic[ident]["final_restriction_rls_fail-confirm"]
        assert tpl.shape[:2] == (exp_box[3] - exp_box[1], exp_box[2] - exp_box[0])


def test_wait_battle_result_handles_2button_defeat_and_pause_guard(monkeypatch):
    for end_feat, expected in [
        ("final_restriction_rls_fail-confirm", False),
        ("normal_task_fail-confirm", False),
        ("normal_task_fight-confirm", True),
    ]:
        captured = {}

        def _fake_co_detect(self, rgb_ends=None, rgb_reactions=None, img_ends=None, img_reactions=None, **kw):
            captured["rgb_reactions"] = rgb_reactions
            captured["img_ends"] = img_ends
            captured["max_fail_cnt"] = kw.get("max_fail_cnt")
            return end_feat

        monkeypatch.setattr(frr, "co_detect", _fake_co_detect)
        baas = SimpleNamespace(logger=_DummyLogger(), rgb_feature={})
        assert frr.wait_battle_result(baas) is expected
        assert captured["rgb_reactions"] == {
            "final-restriction-rls-fighting_feature": (-1, -1),
            "final-restriction-rls-battle-pause": (-1, -1),
        }
        assert "final_restriction_rls_fail-confirm" in captured["img_ends"]
        assert captured["max_fail_cnt"] == 15
        assert baas.rgb_feature["final-restriction-rls-battle-pause"] == [
            frr.FINAL_RESTRICTION_RLS_BATTLE_PAUSE_POINTS,
            frr.FINAL_RESTRICTION_RLS_BATTLE_PAUSE_RGBS,
        ]

    # to_page_select_accurate_stage must click (772, 658) for 2-button defeat confirm
    captured_stage = {}
    monkeypatch.setattr(
        frr,
        "co_detect",
        lambda self, rgb_ends, rgb_reactions, img_ends, img_reactions, **kw: captured_stage.update(
            img_reactions=img_reactions
        ),
    )
    frr.to_page_select_accurate_stage(SimpleNamespace())
    assert captured_stage["img_reactions"]["final_restriction_rls_fail-confirm"] == (772, 658)
    assert captured_stage["img_reactions"]["normal_task_fail-confirm"] == (640, 654)


def test_nemu_screenshot_progressive_retry_and_update_screenshot_none_guard():
    import asyncio
    from core.Baas_thread import Baas_thread
    from core.device.nemu_client import NemuIpcError
    from core.device.screenshot.nemu import NemuScreenshot

    # 1. Progressive timeouts + reconnect succeeds on retry
    calls = []

    class _FlakyNemuClient:
        def __init__(self, fail_times):
            self.fail_times = fail_times
            self.reconnects = 0

        def screenshot(self, timeout=1.0):
            calls.append(timeout)
            if len(calls) <= self.fail_times:
                raise asyncio.TimeoutError()
            return np.zeros((720, 1280, 3), dtype=np.uint8)

        def reconnect(self):
            self.reconnects += 1

    ns = NemuScreenshot.__new__(NemuScreenshot)
    ns.logger = _DummyLogger()
    ns.nemu_client = _FlakyNemuClient(fail_times=2)
    img = ns.screenshot()
    assert img.shape == (720, 1280, 3)
    assert calls == [0.5, 1.0, 2.0]
    assert ns.nemu_client.reconnects == 2

    # 2. All 3 retries failing raises NemuIpcError instead of returning None
    calls.clear()
    ns.nemu_client = _FlakyNemuClient(fail_times=3)
    raised = False
    try:
        ns.screenshot()
    except NemuIpcError:
        raised = True
    assert raised is True
    assert calls == [0.5, 1.0, 2.0]
    assert ns.nemu_client.reconnects == 2

    # 3. Baas_thread.update_screenshot_array preserves previous frame if capture returns None
    prev = np.ones((720, 1280, 3), dtype=np.uint8)
    dummy = SimpleNamespace(
        logger=_DummyLogger(),
        latest_img_array=prev,
        get_screenshot_array=lambda: None,
    )
    Baas_thread.update_screenshot_array(dummy)
    assert dummy.latest_img_array is prev


def test_story_spoiler_warning_rgb_feature_and_handlers(monkeypatch):
    import json
    import pathlib
    from core import color, picture
    from core.Baas_thread import Baas_thread

    root = pathlib.Path(frr.__file__).resolve().parents[1]
    for ident in ("CN", "JP", "Global_en-us", "Global_ko-kr", "Global_zh-tw"):
        data = json.loads((root / "src" / "rgb_feature" / f"{ident}.json").read_text(encoding="utf-8"))
        assert data["rgb_feature"]["story_spoiler_warning"] == frr.STORY_SPOILER_WARNING_FEATURE

    # Positive synthetic spoiler screen matches; blank screen does not
    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    for x in (100, 1180):
        img[220, x] = (1, 0, 224)  # BGR -> RGB=(224, 0, 1)
        img[477, x] = (0, 0, 229)  # BGR -> RGB=(229, 0, 0)
    for x in (420, 600):
        img[657, x] = (241, 235, 214)  # BGR -> RGB=(214, 235, 241)
    for x in (680, 860):
        img[657, x] = (255, 217, 111)  # BGR -> RGB=(111, 217, 255)
    baas_rgb = SimpleNamespace(
        latest_img_array=img,
        ratio=1.0,
        rgb_feature={"story_spoiler_warning": frr.STORY_SPOILER_WARNING_FEATURE},
    )
    assert color.match_rgb_feature(baas_rgb, "story_spoiler_warning") is True
    baas_rgb.latest_img_array = np.zeros((720, 1280, 3), dtype=np.uint8)
    assert color.match_rgb_feature(baas_rgb, "story_spoiler_warning") is False

    # to_page_select_stage_menu clicks OK (772, 658) on story_spoiler_warning
    captured_enter = {}
    monkeypatch.setattr(
        frr,
        "co_detect",
        lambda self, rgb_ends, rgb_reactions, img_ends, img_reactions, **kw: captured_enter.update(
            rgb_reactions=rgb_reactions, img_reactions=img_reactions
        ),
    )
    baas_enter = SimpleNamespace(server="JP", rgb_feature={})
    frr.to_page_select_stage_menu(baas_enter)
    assert captured_enter["rgb_reactions"]["story_spoiler_warning"] == (772, 658)
    assert captured_enter["img_reactions"]["main_page_bus"] == (1010, 589)

    # Baas_thread.to_main_page clicks Cancel (508, 658) on story_spoiler_warning
    captured_home = {}
    monkeypatch.setattr(
        picture,
        "co_detect",
        lambda self, rgb_ends, rgb_reactions, img_ends, img_reactions, *a, **kw: captured_home.update(
            rgb_reactions=rgb_reactions
        ),
    )
    Baas_thread.to_main_page(SimpleNamespace(server="JP"))
    assert captured_home["rgb_reactions"]["story_spoiler_warning"] == (508, 658)


def test_get_open_state_and_implement_graceful_fallback_without_state_close_asset(monkeypatch):
    import pathlib
    from core import position

    root = str(pathlib.Path(frr.__file__).resolve().parents[1])
    for ident in ("CN", "JP", "Global_zh-tw", "Global_en-us", "Global_ko-kr"):
        b = SimpleNamespace(
            identifier=ident,
            logger=_DummyLogger(),
            project_dir=root,
            current_game_activity=None,
            dailyGameActivity=None,
        )
        assert position.init_image_data(b) is True
        assert frr._has_state_close_asset(b) is (ident == "JP")

    # 1. JP (has state-close): co_detect checks both open and close without 5s fallback timeout
    captured = {}

    def _fake_co_detect_jp(self, rgb_ends, rgb_reactions, img_ends, img_reactions, **kw):
        captured["img_ends"] = img_ends
        captured["time_out"] = kw.get("time_out")
        return "final_restriction_rls_state-close"

    monkeypatch.setattr(frr, "co_detect", _fake_co_detect_jp)
    jp_cfg = {}
    baas_jp = SimpleNamespace(
        identifier="JP",
        logger=_DummyLogger(),
        config=SimpleNamespace(final_restriction_rls=jp_cfg),
        config_set=SimpleNamespace(set=lambda k, v: jp_cfg.update(v)),
    )
    assert frr.get_open_state(baas_jp) == "Close"
    assert captured["img_ends"] == ["final_restriction_rls_state-open", "final_restriction_rls_state-close"]
    assert captured["time_out"] is None
    assert jp_cfg["open"] == "Close"

    # 2. CN (missing state-close): open matches immediately with time_out=5; timeout falls back to Close
    captured.clear()

    def _fake_co_detect_cn_open(self, rgb_ends, rgb_reactions, img_ends, img_reactions, **kw):
        captured["img_ends"] = img_ends
        captured["time_out"] = kw.get("time_out")
        return "final_restriction_rls_state-open"

    monkeypatch.setattr(frr, "co_detect", _fake_co_detect_cn_open)
    cn_cfg = {}
    baas_cn = SimpleNamespace(
        identifier="CN",
        logger=_DummyLogger(),
        config=SimpleNamespace(final_restriction_rls=cn_cfg),
        config_set=SimpleNamespace(set=lambda k, v: cn_cfg.update(v)),
        to_main_page=lambda: None,
        next_time=0,
    )
    assert frr.get_open_state(baas_cn) == "Open"
    assert captured["img_ends"] == "final_restriction_rls_state-open"
    assert captured["time_out"] == frr.FINAL_RESTRICTION_RLS_OPEN_STATE_FALLBACK_TIMEOUT

    def _fake_co_detect_cn_timeout(self, rgb_ends, rgb_reactions, img_ends, img_reactions, **kw):
        raise FunctionCallTimeout("timeout")

    monkeypatch.setattr(frr, "co_detect", _fake_co_detect_cn_timeout)
    assert frr.get_open_state(baas_cn) == "Close"
    assert cn_cfg["open"] == "Close"

    # 3. implement() on CN when closed skips next-open-time OCR and keeps next_time=0 (default schedule)
    monkeypatch.setattr(frr, "to_page_select_stage_menu", lambda self: None)
    monkeypatch.setattr(
        frr,
        "detect_battle_next_open_time",
        lambda self: pytest.fail("detect_battle_next_open_time must be skipped when state-close asset is missing"),
    )
    assert frr.implement(baas_cn) is True
    assert baas_cn.next_time == 0

    # 4. implement() on JP when closed DOES call detect_battle_next_open_time and sets next_time > 0
    monkeypatch.setattr(frr, "get_open_state", lambda self: "Close")
    baas_jp.to_main_page = lambda: None
    baas_jp.next_time = 0
    future = datetime.now().replace(microsecond=0) + frr.timedelta(hours=3)
    monkeypatch.setattr(frr, "detect_battle_next_open_time", lambda self: future)
    assert frr.implement(baas_jp) is True
    assert baas_jp.next_time > 0


def test_get_highest_passed_stage_uses_native_language_and_retries_out_of_range(monkeypatch):
    monkeypatch.setattr(frr, "to_page_reward_details", lambda self: None)
    monkeypatch.setattr(frr, "to_page_select_stage_menu", lambda self: None)

    cases = [
        ("CN", "zh-cn", (535, 549, 725, 575), ["62阶 (04:06.567)"], 62),
        ("JP", "ja-jp", (535, 549, 745, 575), ["24段階(02:12.900)"], 24),
        ("Global_en-us", "en-us", (555, 549, 805, 575), ["Stage 16 (02:03.333)"], 16),
        ("Global_zh-tw", "zh-tw", (538, 549, 725, 575), ["16階段(02:03.333）"], 16),
        ("Global_ko-kr", "ko-kr", (524, 549, 725, 575), ["16단계102:033332"], 16),
        ("CN", "zh-cn", (535, 549, 725, 575), ["623(04:06.567)", "62阶 (04:06.567)"], 62),
        ("JP", "ja-jp", (535, 549, 745, 575), ["クリア記録がありません。"], 0),
    ]
    for ident, expected_lang, expected_region, responses, expected_stage in cases:
        calls = []
        updates = []
        cfg = {}
        it = iter(responses)

        class _FakeOcr:
            def get_region_res(self, baas, region, language, log_info="", candidates="", filter_score=0.2):
                calls.append((region, language, candidates, filter_score))
                return next(it)

        baas = SimpleNamespace(
            identifier=ident,
            ocr_language=expected_lang,
            ocr=_FakeOcr(),
            logger=_DummyLogger(),
            config=SimpleNamespace(final_restriction_rls=cfg),
            config_set=SimpleNamespace(set=lambda k, v: cfg.update(v)),
            update_screenshot_array=lambda: updates.append(1),
        )
        assert frr.get_highest_passed_stage(baas) == expected_stage
        assert cfg["passed_stage"] == expected_stage
        assert len(calls) == len(responses)
        assert len(updates) == len(responses) - 1
        for reg, lang, candidates, _ in calls:
            assert reg == expected_region
            assert lang == expected_lang
            assert candidates == ""

    # detect_battle_open_time uses x1=124 for Global_en-us (shorter "Period" label) and x1=136 elsewhere
    for ident, exp_x1 in [("Global_en-us", 124), ("CN", 136), ("JP", 136), ("Global_zh-tw", 136), ("Global_ko-kr", 136)]:
        seen_regions = []
        cfg = {}

        class _OpenOcr:
            def get_region_res(self, baas, region, language, log_info="", candidates="", filter_score=0.2):
                seen_regions.append(region)
                return "11/11 10:00 - 12/08 02:59"

        baas = SimpleNamespace(
            identifier=ident,
            ocr=_OpenOcr(),
            logger=_DummyLogger(),
            config=SimpleNamespace(final_restriction_rls=cfg),
            config_set=SimpleNamespace(set=lambda k, v: cfg.update(v)),
            update_screenshot_array=lambda: None,
        )
        assert frr.detect_battle_open_time(baas) is not None
        assert seen_regions == [(exp_x1, 653, 410, 680)]


def test_get_stage_index_boxes_and_select_cleared_unselected_card(monkeypatch):
    # Synthetic 1280x720 strip containing: cleared-unselected (Type 2), uncleared-unselected (Type 0), selected (Type 1)
    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    # BGR for RGB(169, 189, 225) at x=644..749 (106 px)
    img[470:505, 644:750] = (225, 189, 169)
    # BGR for RGB(79, 95, 137) at x=755..860 (106 px)
    img[470:505, 755:861] = (137, 95, 79)
    # BGR for RGB(204, 199, 244) at x=866..971 (106 px)
    img[470:505, 866:972] = (244, 199, 204)

    baas = SimpleNamespace(latest_img_array=img, ratio=1.0)
    boxes = frr.get_stage_index_boxes(baas)
    assert boxes == [(643, 2), (754, 0), (865, 1)]

    # Flatten cleared unselected card: preserves dark navy digits, flattens silver-blue bg and red dot
    cleared = np.full((10, 10, 3), (225, 189, 169), dtype=np.uint8)
    cleared[2:4, 6:8] = (0, 0, 255)    # Pointer Location red dot
    cleared[4:6, 2:4] = (60, 37, 33)   # BGR of dark navy digit RGB(33, 37, 60)
    flat_c = frr._flatten_stage_index_bg(cleared, is_selected=False, is_cleared=True)
    assert np.all(flat_c[4:6, 2:4] == (60, 37, 33))
    assert np.all(flat_c[2:4, 6:8] == (225, 189, 169))
    assert np.all(flat_c[0:2, 0:2] == (225, 189, 169))

    # select_accurate_stage must use CLEARED_NOT_SELECTED RGB when clicking a Type 2 box
    captured = {}

    class _FakeOcr:
        def __init__(self):
            self.vals = iter([62, 63, 64])

        def recognize_int(self, baas_obj, region, log_info="", preprocess_img=None):
            if preprocess_img is not None:
                preprocess_img(cleared)
            return next(self.vals)

    baas_sel = SimpleNamespace(
        latest_img_array=img,
        ratio=1.0,
        logger=_DummyLogger(),
        ocr=_FakeOcr(),
        rgb_feature={},
        swipe=lambda *a, **k: None,
        update_screenshot_array=lambda: None,
    )

    def _fake_co_detect(self, rgb_end=None, rgb_possibles=None, **kw):
        captured["not_sel_rgb"] = self.rgb_feature["final-restriction-rls-target-stage-not-selected"][1]
        captured["click"] = rgb_possibles["final-restriction-rls-target-stage-not-selected"]
        return rgb_end

    monkeypatch.setattr(frr, "co_detect", _fake_co_detect)
    assert frr.select_accurate_stage(baas_sel, 62, 2) is True
    assert captured["not_sel_rgb"] == [
        frr.FINAL_RESTRICTION_RLS_PIXEL_STAGE_CLEARED_NOT_SELECTED,
        frr.FINAL_RESTRICTION_RLS_PIXEL_STAGE_CLEARED_NOT_SELECTED,
    ]
    assert captured["click"] == (643 + 45, 486)
