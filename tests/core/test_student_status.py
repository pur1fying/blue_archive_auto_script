"""Unit tests for canonical 720p views, region color/image primitives, and core.student_status."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from core import Baas_thread, color, image
from core.device import resolution
from core.matcher.catalog import IconCatalog
from core.student_status import (
    EquipmentSlotStatus,
    FavoriteItemStatus,
    SCHEMA_VERSION,
    ScanOptions,
    SkillsBlock,
    SkillStatus,
    StudentStats,
    StudentStatusRecord,
    StudentStatusReport,
    TalentStatus,
    UniqueWeaponStatus,
    make_baas_ocr_callable,
    resolve_student_from_ocr,
    validate_student_record,
    write_json_report,
)
from core.student_status.detector import is_max_text, parse_tier_text
from core.student_status.scanner import _build_unowned_catalog, _has_lock_transition, _supports_fast_capture
from module import student_status_scan
from service.runtime import _TASK_ALIAS


def _make_valid_max_record(
    *,
    scan_index: int = 0,
    student_uid: str = "student:10066",
    student_id: int = 10066,
    raw_name: str = "爱丽丝（女仆）",
    display_name: str = "爱丽丝（女仆）",
) -> StudentStatusRecord:
    return StudentStatusRecord(
        scan_index=scan_index,
        student_uid=student_uid,
        student_id=student_id,
        linked_uids=[student_uid],
        raw_name=raw_name,
        display_name=display_name,
        name_match_method="exact",
        name_match_score=1.0,
        star_grade=5,
        level=90,
        bond_rank=86,
        stats=StudentStats(hp=41150, atk=10367, defense=434, heal=5724),
        skills=SkillsBlock(
            ex=SkillStatus(locked=False, level=5, is_max=True),
            basic=SkillStatus(locked=False, level=10, is_max=True, upgraded=True),
            enhanced=SkillStatus(locked=False, level=10, is_max=True, upgraded=True),
            sub=SkillStatus(locked=False, level=10, is_max=True),
        ),
        unique_weapon=UniqueWeaponStatus(unlocked=True, stars=3, level=50),
        equipments=[
            EquipmentSlotStatus(slot_index=1, state="equipped", tier=10, level=70),
            EquipmentSlotStatus(slot_index=2, state="equipped", tier=9, level=65),
            EquipmentSlotStatus(slot_index=3, state="equipped", tier=9, level=65),
        ],
        favorite_item=FavoriteItemStatus(state="equipped", tier=2),
        talent=TalentStatus(unlocked=True, hp=14, atk=14, heal=0),
    )


def test_canonical_720p_dual_view_and_caching():
    # 720p input returns zero-copy identical array.
    img_720 = np.full((720, 1280, 3), 120, dtype=np.uint8)
    assert resolution.to_canonical_720p(img_720) is img_720

    # Higher and lower 16:9 resolutions normalize cleanly to (720, 1280, 3).
    for h, w in ((1080, 1920), (1440, 2560), (540, 960)):
        src = np.full((h, w, 3), 90, dtype=np.uint8)
        out = resolution.to_canonical_720p(src)
        assert out.shape == (720, 1280, 3)

    # Baas_thread.get_canonical_frame caches per-frame and never mutates latest_img_array / ratio.
    baas = Baas_thread.Baas_thread.__new__(Baas_thread.Baas_thread)
    baas._canonical_img_src = None
    baas._canonical_img_720p = None
    baas.ratio = 1.5
    frame_1080_a = np.full((1080, 1920, 3), 50, dtype=np.uint8)
    baas.latest_img_array = frame_1080_a

    c1 = baas.get_canonical_frame()
    c2 = baas.get_canonical_frame()
    assert c1.shape == (720, 1280, 3)
    assert c1 is c2
    assert baas.latest_img_array is frame_1080_a
    assert baas.ratio == 1.5

    # Updating latest_img_array invalidates cache automatically.
    frame_1080_b = np.full((1080, 1920, 3), 200, dtype=np.uint8)
    baas.latest_img_array = frame_1080_b
    c3 = baas.get_canonical_frame()
    assert c3 is not c1
    assert int(c3[0, 0, 0]) == 200

    # image.canonical_frame accepts both Baas_thread and raw ndarray.
    assert image.canonical_frame(baas) is c3
    assert image.canonical_frame(img_720) is img_720


def test_color_and_image_region_primitives():
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    # Paint BGR=(20, 180, 240) -> RGB=(240, 180, 20) (golden yellow) in (10, 10, 30, 30).
    img[10:30, 10:30] = (20, 180, 240)

    mb, mg, mr = color.region_mean_bgr(img, (10, 10, 30, 30))
    assert (round(mb), round(mg), round(mr)) == (20, 180, 240)

    g_mean, g_std = color.region_gray_stats(img, (10, 10, 30, 30))
    assert g_mean > 150.0 and g_std < 0.01

    assert color.region_rgb_ratio(img, (10, 10, 30, 30), (200, 255, 150, 210, 0, 50)) == 1.0
    assert color.region_rgb_ratio(img, (10, 10, 30, 30), (0, 50, 0, 50, 0, 50)) == 0.0
    assert color.region_hsv_ratio(img, (10, 10, 30, 30), (15, 35, 150, 255, 180, 255)) == 1.0

    # Empty area safety.
    assert color.region_mean_bgr(img, (10, 10, 10, 10)) == (0.0, 0.0, 0.0)
    assert color.region_gray_stats(img, (10, 10, 10, 10)) == (0.0, 0.0)
    assert color.region_rgb_ratio(img, (10, 10, 10, 10), (0, 255, 0, 255, 0, 255)) == 0.0
    assert color.region_hsv_ratio(img, (10, 10, 10, 10), (0, 179, 0, 255, 0, 255)) == 0.0

    # image.region_diff measures exact per-channel abs diff.
    img2 = img.copy()
    img2[10:30, 10:30] = (30, 190, 250)
    assert abs(image.region_diff(img, img2, (10, 10, 30, 30)) - 10.0) < 1e-4
    assert image.region_diff(img, img2, (50, 50, 70, 70)) == 0.0


def test_task_registration_and_service_alias():
    assert Baas_thread.func_dict.get("student_status_scan") is student_status_scan.implement
    assert _TASK_ALIAS.get("start_student_status_scan") == "student_status_scan"


def test_parse_tier_text_and_max_keywords():
    assert parse_tier_text("T9") == 9
    assert parse_tier_text("T10") == 10
    assert parse_tier_text("T1O") == 10
    assert parse_tier_text("TOO") == 10
    assert parse_tier_text("TOO", max_tier=2) is None
    assert parse_tier_text("13") == 3
    assert parse_tier_text("78") == 8
    assert parse_tier_text("110") == 10
    assert parse_tier_text("T2", max_tier=2) == 2
    assert parse_tier_text("T3", max_tier=2) is None
    assert parse_tier_text("") is None

    assert is_max_text("MAX")
    assert is_max_text("最大值")
    assert is_max_text("最大")
    assert not is_max_text("Lv.5")


def test_resolve_student_from_ocr_exact_oov_dual_form_and_alt_safety():
    cat = IconCatalog()

    uid, method, score = resolve_student_from_ocr(cat, "爱丽丝（女仆）", identifier="CN")
    assert uid == "student:10066" and method == "exact" and score == 1.0

    uid, method, _ = resolve_student_from_ocr(cat, "Hina (Dress)", identifier="Global_en-us")
    assert uid == "student:10086" and method == "exact"

    uid, method, _ = resolve_student_from_ocr(cat, "星野（武装）", identifier="CN")
    assert uid == "student:10098" and method == "exact"
    uid_en, _, _ = resolve_student_from_ocr(cat, "Hoshino (Armed)", identifier="Global_en-us")
    assert uid_en == "student:10098"

    for noisy, ident, expected in (
        ("妃唉", "CN", "student:20039"),
        ("美称", "CN", "student:10058"),
        ("美称（偶像）", "CN", "student:16016"),
        ("干世", "CN", "student:13001"),
        ("噗", "CN", "student:20014"),
        ("噗（泳装）", "CN", "student:10072"),
        ("美联", "CN", "student:10041"),
        ("花凜", "Global_zh-tw", "student:20001"),
        ("瀨奈", "Global_zh-tw", "student:20012"),
        ("寧瑙(制服)", "Global_zh-tw", "student:10111"),
        ("亞伽星(正月）", "Global_zh-tw", "student:20034"),
        ("陳香", "Global_zh-tw", "student:10059"),
        ("巨千留", "Global_zh-tw", "student:16009"),
        ("ミュ", "JP", "student:10039"),
    ):
        got, m, _ = resolve_student_from_ocr(cat, noisy, identifier=ident)
        assert got == expected and m == "oov_exact", f"{noisy} -> {got} ({m})"

    got_unmatched, _, _ = resolve_student_from_ocr(cat, "NonexistentBase", identifier="Global_en-us")
    assert got_unmatched is None


def test_validate_student_record_invariants():
    rec = _make_valid_max_record()
    assert validate_student_record(rec) == []

    bad_eq = _make_valid_max_record()
    bad_eq.equipments[1].level = 70
    assert any("INVALID_EQUIP_LEVEL_S2" in w for w in validate_student_record(bad_eq))

    bad_plus = _make_valid_max_record()
    bad_plus.skills.basic.upgraded = False
    bad_plus.skills.enhanced.upgraded = False
    warns = validate_student_record(bad_plus)
    assert "FAV_T2_WITHOUT_BASIC_PLUS" in warns
    assert "UW2_PLUS_MISMATCH_ENHANCED_SKILL" in warns

    low_star = _make_valid_max_record()
    low_star.star_grade = 1
    low_star.level = 1
    warns_low = validate_student_record(low_star)
    assert "SKILL_LOCK_MISMATCH_1STAR" in warns_low
    assert "UW_UNLOCKED_BELOW_5STAR" in warns_low
    assert "EQUIP_UNLOCK_MISMATCH_S2" in warns_low
    assert "EQUIP_UNLOCK_MISMATCH_S3" in warns_low


def test_unowned_catalog_excludes_both_dual_form_members():
    cat = IconCatalog()
    armed = _make_valid_max_record(
        student_uid="student:10098",
        student_id=10098,
        raw_name="星野（武装）",
        display_name="星野（武装）",
    )
    armed.linked_uids = cat.dual_form_members("student:10098")
    unowned = _build_unowned_catalog(cat, [armed], "CN")
    unowned_uids = {u["uid"] for u in unowned}
    assert "student:10098" not in unowned_uids
    assert "student:10099" not in unowned_uids
    assert len(unowned) == 281


def test_write_json_report_progression_only_schema(tmp_path: Path):
    rec = _make_valid_max_record()
    report = StudentStatusReport(
        generated_at_utc="2026-12-20T12:00:00Z",
        server="CN",
        identifier="CN",
        ocr_language="zh-cn",
        duration_seconds=12.5,
        complete=True,
        stop_reason="wrapped_to_first_student",
        students=[rec],
        unowned_students=[{"uid": "student:10000", "id": 10000, "display_name": "爱露"}],
    )

    files = write_json_report(report, tmp_path, basename="unit_test_report")
    assert set(files.keys()) == {"json", "latest_json"}

    parsed = json.loads(Path(files["json"]).read_text(encoding="utf-8"))
    assert parsed["schema_version"] == SCHEMA_VERSION
    assert "account_assets" not in parsed
    assert parsed["summary"]["owned_count"] == 1
    assert parsed["summary"]["talent_invested_count"] == 1

    stu = parsed["students"][0]
    assert stu["skills"]["compact"] == "M/M/M/M"
    assert stu["talent"]["total"] == 28
    assert stu["stats"] == {"hp": 41150, "atk": 10367, "defense": 434, "heal": 5724}
    # Removed non-progression / static metadata fields must not reappear.
    for removed_key in ("is_favorite", "is_max_level", "effective_terrain", "squad_type", "tactic_role", "en_name"):
        assert removed_key not in stu


def test_fast_pipeline_options_multipart_thread_safety_and_lock_transitions():
    opts = ScanOptions()
    assert opts.fast_capture is True
    assert opts.ocr_workers == 4

    recorded_calls: list[dict] = []

    class _DummyOcr:
        def ocr_for_single_line(self, **kwargs):
            recorded_calls.append(kwargs)
            return "90"

    class _DummyBaas:
        ocr = _DummyOcr()
        ocr_img_pass_method = 0
        shared_memory_name = "baas_shm_test"
        logger = None

    sample = np.full((20, 40, 3), 255, dtype=np.uint8)
    seq_fn = make_baas_ocr_callable(_DummyBaas(), force_multipart=False)
    par_fn = make_baas_ocr_callable(_DummyBaas(), force_multipart=True)
    assert seq_fn(sample, language="en-us") == "90"
    assert par_fn(sample, language="en-us") == "90"
    assert recorded_calls[0]["pass_method"] == 0
    assert recorded_calls[0]["shared_memory_name"] == "baas_shm_test"
    assert recorded_calls[1]["pass_method"] == 1
    assert recorded_calls[1]["shared_memory_name"] == ""

    sig_5_uw = (5, True, (False, False, False, False), (False, False, False), False)
    sig_5_no_uw = (5, False, (False, False, False, False), (False, False, False), False)
    sig_4_no_uw = (4, False, (False, False, False, False), (False, False, False), False)
    sig_3_fav_lock = (3, False, (False, False, False, False), (False, False, False), True)

    assert not _has_lock_transition(sig_5_uw, sig_5_uw)
    assert not _has_lock_transition(sig_4_no_uw, sig_4_no_uw)
    assert _has_lock_transition(sig_4_no_uw, sig_5_uw)
    assert _has_lock_transition(sig_5_uw, sig_5_no_uw)
    assert _has_lock_transition(sig_4_no_uw, sig_5_no_uw)
    assert _has_lock_transition(sig_4_no_uw, sig_3_fav_lock)

    class _Shot:
        def __init__(self, method, inst):
            self.method = method
            self.screenshot_instance = inst

    class _BaasWrap:
        def __init__(self, shot):
            self.screenshot = shot

    assert _supports_fast_capture(_BaasWrap(_Shot("nemu", object())))
    assert _supports_fast_capture(_BaasWrap(_Shot("mss", object())))
    assert not _supports_fast_capture(_BaasWrap(_Shot("adb", object())))
    assert not _supports_fast_capture(_BaasWrap(_Shot("nemu", None)))
