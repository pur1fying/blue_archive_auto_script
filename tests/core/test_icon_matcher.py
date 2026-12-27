"""Unit tests for stateless core.matcher invariants, catalog maps, and formation planner."""

from __future__ import annotations

import inspect
import json

import cv2
import numpy as np
import pytest

from core.config.default_config import STATIC_DEFAULT_CONFIG
from core.matcher import (
    ASSETS_ROOT,
    AmbiguousDualFormError,
    FormationError,
    FormationSpec,
    HsvRarityClassifier,
    IconCatalog,
    TwoStageZnccMatcher,
    assemble_team,
    is_dimmed_student_card,
    read_candidate_grid,
)
from core.matcher import formation_ops as ops, formation_planner as planner
from core.matcher.catalog import MatcherBank
from core.matcher.formation_matcher import (
    BottomBarState,
    FormationSlotState,
    ScrollbarState,
    StartSkillTrayState,
    ToolbarState,
    is_start_skill_tray_matching,
)
from core.matcher.formation_ops import (
    SCAN_STOP_CONFIRMED_EOF,
    SCAN_STOP_STALLED,
    SCAN_STOP_UNCERTAIN_THUMB,
    classify_scan_eof,
)
from core.matcher.formation_planner import (
    _BorrowBudget,
    _build_verified_pin_map,
    _row_matches_target_strict,
    _verify_borrow_hole,
    can_fuse_adjacent_badge,
    check_borrow_budget,
    compute_squad_diff,
    is_card_identity_confident,
    is_tab_strictly_satisfied,
    plan_page_selections,
    resolve_formation_spec,
    select_safe_placeholder,
    should_clear_whole_team,
    verify_final_bottom_bar,
)
from core.matcher.mask_standards import build_static_masks, load_mask_png
from core.matcher.scroll_locator import estimate_x_shift, locate_scrollable_slots


def _slot(
    slot_id: str,
    uid: str | None = None,
    *,
    squad_type: str = "Main",
    occupied: bool | None = None,
    status: str | None = None,
    is_assistant: bool = False,
    is_selected: bool = False,
    is_dimmed: bool = False,
    dimmed_uncertain: bool = False,
    has_other_squad_badge: bool = False,
    has_duplicate_banner: bool = False,
    badge_visible: bool = True,
    locator_confident: bool = True,
    is_clipped: bool = False,
    mask_coverage: float = 1.0,
    score1: float = 0.0,
    margin: float = 0.0,
    col_index: int | None = None,
    is_preset_or_guest: bool = False,
) -> FormationSlotState:
    occ = (uid is not None) if occupied is None else occupied
    st = status or ("EMPTY" if not occ else ("UNKNOWN" if uid is None else "MATCH"))
    return FormationSlotState(
        slot_id=slot_id, bbox=(0, 0, 10, 10), center=(0, 0), squad_type=squad_type,
        student_uid=uid, canonical_uid=uid, status=st, score1=score1, margin=margin,
        is_selected=is_selected, is_dimmed=is_dimmed, dimmed_uncertain=dimmed_uncertain,
        has_other_squad_badge=has_other_squad_badge, has_duplicate_banner=has_duplicate_banner,
        badge_visible=badge_visible, locator_confident=locator_confident, is_clipped=is_clipped,
        mask_coverage=mask_coverage, is_assistant=is_assistant, col_index=col_index,
        is_preset_or_guest=is_preset_or_guest, occupied=occ, click_center=(0, 0),
    )


def _bb(strikers: list[FormationSlotState], specials: list[FormationSlotState]) -> BottomBarState:
    return BottomBarState(mode="qf", strikers=strikers, specials=specials)


def _err_code(fn, *args, **kwargs) -> str:
    with pytest.raises(FormationError) as exc:
        fn(*args, **kwargs)
    return exc.value.code


def test_static_mask_dimensions_and_counts():
    masks = build_static_masks()
    expected = {
        "qf_cand": ((82, 96), 2723),
        "qf_bottom": ((78, 88), 2619),
        "frr_bottom": ((74, 84), 2322),
        "lesson_student": ((60, 68), 1758),
        "crafting": ((98, 124), 4243),
    }
    assert set(masks.keys()) == set(expected.keys())
    for name, (shape, count) in expected.items():
        m = masks[name]
        assert m.dtype == np.uint8
        assert m.shape == shape
        assert set(np.unique(m).tolist()).issubset({0, 255})
        assert int((m > 127).sum()) == count, f"{name} pixel count mismatch"

    # Crafting top-right red '-' and blue smiley regions must stay strictly masked out.
    assert masks["crafting"][14, 108] == 0
    assert masks["crafting"][21, 95] == 0
    assert masks["crafting"][67:, :].sum() == 0

    # Student masks must clear bottom ATK stripe and bottom-left/right role & star corners.
    assert masks["qf_cand"][67:, :].sum() == 0
    assert masks["qf_cand"][54:, :26].sum() == 0
    assert masks["qf_cand"][54:, 60:].sum() == 0
    assert masks["qf_cand"][:25, 74:].sum() == 0

    # Saved pure-backdrop crafting HSV belt must match Gate 2 (516 px).
    belt = load_mask_png(ASSETS_ROOT / "profiles" / "crafting_CN" / "mask_crafting_hsv_belt.png")
    assert belt.shape == (98, 124)
    assert int((belt > 127).sum()) == 516


def test_catalog_covers_all_legacy_crafting_keys():
    legacy_keys = set(json.loads(STATIC_DEFAULT_CONFIG)["create_material_information"])
    assert len(legacy_keys) == 157

    cat = IconCatalog()
    assert len(cat.students) == 284
    assert len(cat.crafting_materials) == 184

    missing = []
    for key in sorted(legacy_keys):
        uid = cat.resolve_crafting_uid(key)
        if uid is None:
            missing.append(key)
        else:
            assert cat.to_legacy_crafting_key(uid) == key
    assert missing == []

    # Verify all 4 historical typos map cleanly.
    assert cat.to_legacy_crafting_key("item:110") == "Phasitos-Disc-Piece"
    assert cat.to_legacy_crafting_key("item:151") == "Broken-Rohonc-Codex"
    assert cat.to_legacy_crafting_key("item:162") == "Aether-Shared"
    assert cat.to_legacy_crafting_key("item:292") == "Damage-Winnipesaukee-Stone"


def test_catalog_dual_form_resolution_and_ambiguity():
    cat = IconCatalog()
    assert cat.is_dual_form("student:10098")
    assert cat.is_dual_form("student:10099")
    assert cat.dual_form_members("student:10098") == ["student:10098", "student:10099"]
    assert not cat.dual_form_has_distinct_portraits("student:10098")
    assert cat.dual_form_has_distinct_roles("student:10098")

    assert cat.is_dual_form("student:10143")
    assert cat.is_dual_form("student:10144")
    assert cat.dual_form_has_distinct_portraits("student:10143")
    assert not cat.dual_form_has_distinct_roles("student:10143")

    # Bare ambiguous localized names raise when strict, collapse when allowed (e.g. Lesson).
    with pytest.raises(AmbiguousDualFormError) as exc_info:
        cat.resolve_student("Hoshino (Armed)", allow_ambiguous_dual_form=False)
    assert exc_info.value.candidates == ["student:10098", "student:10099"]

    assert cat.resolve_student("Hoshino (Armed)", allow_ambiguous_dual_form=True) == "student:10098"
    assert cat.resolve_student("student:10099") == "student:10099"
    assert cat.resolve_student(10099) == "student:10099"
    assert cat.resolve_student("Hoshino (Armed) [Tank]") == "student:10098"
    assert cat.resolve_student("Hoshino (Armed) [Dealer]") == "student:10099"
    assert cat.resolve_student("星野（武装）[攻击]") == "student:10099"
    assert cat.resolve_student("星野（武装）[1]") == "student:10098"
    assert cat.resolve_student("星野（武装）[2]") == "student:10099"
    assert cat.resolve_student("hoshino_battle_dealer") == "student:10099"

    # Distinctly named dual-form pair resolves without ambiguity.
    assert cat.resolve_student("Shun (Swimsuit)") == "student:10143"
    assert cat.resolve_student("Shunling (Swimsuit)") == "student:10144"


def test_synthetic_two_stage_zncc_and_alias_awareness():
    rng = np.random.default_rng(7)
    tpl_a = rng.integers(0, 256, size=(40, 40, 3), dtype=np.uint8)
    tpl_b = rng.integers(0, 256, size=(40, 40, 3), dtype=np.uint8)
    tpl_c = rng.integers(0, 256, size=(40, 40, 3), dtype=np.uint8)
    assets = {"a": tpl_a, "a_alias": tpl_a.copy(), "b": tpl_b, "c": tpl_c}

    profile = {
        "slot_size": [40, 40],
        "asset_kind": "student_icon",
        "bg_bgr": [240, 240, 240],
        "affine_matrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
    }
    mask = np.full((40, 40), 255, dtype=np.uint8)
    gallery = [{"uid": k, "rarity": "ALL"} for k in assets]
    alias_map = {"a_alias": "a"}

    matcher = TwoStageZnccMatcher(
        profile=profile,
        mask_u8=mask,
        gallery=gallery,
        alias_map=alias_map,
        work_downsample=1.0,
        pad=2,
        accept_s1_min=0.5,
        accept_margin_min=0.05,
        rgba_loader=lambda entry, _kind: assets[entry["uid"]],
    )

    # Shifted by (+1, -1) and affine brightness-scaled: alias 'a_alias' must NOT crush margin.
    frame = np.full((80, 80, 3), 120, dtype=np.uint8)
    scaled = np.clip(tpl_a.astype(np.float32) * 0.75 + 20.0, 0, 255).astype(np.uint8)
    frame[19:59, 21:61] = scaled
    res = matcher.match_slot(frame, (20, 20, 60, 60))
    assert res.status == "MATCH"
    assert alias_map.get(res.pred_uid, res.pred_uid) == "a"
    assert res.score1 > 0.99
    assert res.margin > 0.50

    # Dimmed card detector reusing Parallelogram + check_geometry_pixels (<= 140, < 50 bright px).
    bright_card = np.full((82, 96, 3), 250, dtype=np.uint8)
    dark_portrait_bright_card = np.full((82, 96, 3), 165, dtype=np.uint8)  # e.g. Karin
    dim_card = np.full((82, 96, 3), 126, dtype=np.uint8)
    clipped_dim_card = np.full((82, 96, 3), 126, dtype=np.uint8)
    clipped_dim_card[56:, :] = 255  # bright viewport border below clip line
    assert is_dimmed_student_card(bright_card) is False
    assert is_dimmed_student_card(dark_portrait_bright_card) is False
    assert is_dimmed_student_card(dim_card) is True
    assert is_dimmed_student_card(clipped_dim_card, local_clip=(0, 0, 96, 64)) is True


def test_hsv_rarity_classifier_and_multipage_x_shift_guard():
    belt = np.full((20, 20), 255, dtype=np.uint8)
    protos = {
        "N": {"hsv": [100.0, 15.0, 240.0], "bgr": [240.0, 232.0, 224.0]},
        "R": {"hsv": [105.0, 70.0, 250.0], "bgr": [250.0, 215.0, 180.0]},
        "SR": {"hsv": [21.0, 115.0, 245.0], "bgr": [135.0, 205.0, 245.0]},
        "SSR": {"hsv": [150.0, 90.0, 240.0], "bgr": [240.0, 155.0, 240.0]},
    }
    clf = HsvRarityClassifier(belt, protos)
    sr_patch = np.full((20, 20, 3), [135, 205, 245], dtype=np.uint8)
    pred, ranked = clf.classify_ranked(sr_patch)
    assert pred.tier == "SR"
    assert ranked[0][0] == "SR"

    # When is_multipage=True, even a completely white scrollbar strip must return 0.
    prof = {"scrollable": True, "viewport_rect": [0, 0, 100, 100], "col_x": [10], "row_y_ref": [10], "slot_size": [20, 20]}
    white = np.full((120, 120, 3), 255, dtype=np.uint8)
    assert estimate_x_shift(white, prof, is_multipage=True) == 0


def test_formation_spec_validation_and_diff():
    cat = IconCatalog()
    aru, iori, mika, hibiki, ako = (cat.resolve_student(n) for n in ("Aru", "Iori", "Mika", "Hibiki", "Ako"))
    assert all((aru, iori, mika, hibiki, ako))

    bad_specs = [
        (FormationSpec(strikers=[aru], specials=[], mode="invalid"), "INVALID_SPEC"),  # type: ignore[arg-type]
        (FormationSpec(strikers="Aru", specials=[]), "INVALID_SPEC"),  # type: ignore[arg-type]
        (FormationSpec(strikers=[ako], specials=[]), "WRONG_SQUAD_TYPE"),
        (FormationSpec(strikers=["student:10098", "student:10099"], specials=[]), "DUPLICATE_STUDENT"),
        (FormationSpec(strikers=[aru], specials=[ako], start_skills=[hibiki]), "START_SKILL_NOT_IN_TEAM"),
        (FormationSpec(strikers=[aru], specials=[ako], start_skills=[aru, ako, aru]), "INVALID_SPEC"),
        (
            FormationSpec(
                mode="frr",
                strikers=[aru, iori, mika, "student:10098"],
                specials=[ako, hibiki],
                start_skills=[aru, iori, mika, "student:10098", ako, hibiki],
            ),
            "INVALID_SPEC",
        ),
        (
            FormationSpec(
                strikers=["student:10098", aru],
                specials=[ako],
                start_skills=["student:10098", "student:10099"],
            ),
            "DUPLICATE_START_SKILL",
        ),
        (FormationSpec(strikers=[aru, iori, mika, "student:10098", "student:10002"], specials=[]), "TOO_MANY_STRIKERS"),
    ]
    for spec, code in bad_specs:
        assert _err_code(resolve_formation_spec, spec, cat) == code

    for bad_pages in (0, -3, True):
        spec = FormationSpec(strikers=[aru], specials=[ako])
        assert _err_code(assemble_team, None, spec, max_pages_per_tab=bad_pages) == "INVALID_SPEC"

    default_spec = FormationSpec(strikers=[aru], specials=[ako, hibiki])
    assert default_spec.strict_special_order is True
    assert resolve_formation_spec(default_spec, cat).strict_special_order is True
    unord_spec = FormationSpec(strikers=[aru], specials=[ako, hibiki], strict_special_order=False)
    assert resolve_formation_spec(unord_spec, cat).strict_special_order is False

    res = resolve_formation_spec(
        FormationSpec(strikers=[aru, "student:10099"], specials=[ako, hibiki], start_skills=["Hoshino (Armed)", ako]),
        cat,
    )
    assert res.strikers == (aru, "student:10099") and len(res.start_skills) == 2

    d_same = compute_squad_diff([aru, "student:10098", None, None], [aru, "student:10099"], cat, strict_order=True)
    assert (d_same.remove_indices, d_same.missing_uids, d_same.needs_reorder) == ((), (), False)
    assert compute_squad_diff(["student:10098", aru, None, None], [aru, "student:10099"], cat, strict_order=True).needs_reorder is True
    d_dist = compute_squad_diff(["student:10143", aru, None, None], ["student:10144", aru], cat, strict_order=True)
    assert (d_dist.remove_indices, d_dist.missing_uids) == ((0,), ("student:10144",))
    assert compute_squad_diff([hibiki, ako], [ako, hibiki], cat, strict_order=False).needs_reorder is False


def test_clean_slate_option_a_and_final_verification():
    cat = IconCatalog()
    aru, iori, hibiki, ako = (cat.resolve_student(n) for n in ("Aru", "Iori", "Hibiki", "Ako"))
    assert all((aru, iori, hibiki, ako))
    spc_ok = [_slot("B0", ako, squad_type="Support"), _slot("B1", hibiki, squad_type="Support")]
    spc_swap = [_slot("B0", hibiki, squad_type="Support"), _slot("B1", ako, squad_type="Support")]
    spc_one = [_slot("B0", ako, squad_type="Support"), _slot("B1", squad_type="Support")]

    assert is_tab_strictly_satisfied([_slot("F0", aru), _slot("F1", iori), _slot("F2"), _slot("F3")], (aru, iori), cat, strict_order=True) is True
    assert is_tab_strictly_satisfied([_slot("F0", aru), _slot("F1", None, occupied=True, status="UNKNOWN")], (aru, iori), cat, strict_order=True) is False
    assert is_tab_strictly_satisfied([_slot("F0", aru), _slot("F1", iori, is_assistant=True)], (aru, iori), cat, strict_order=True) is False
    assert is_tab_strictly_satisfied([_slot("F0", "student:10143"), _slot("F1", aru)], ("student:10144", aru), cat, strict_order=True) is False
    assert is_tab_strictly_satisfied(
        [_slot("F0", "student:10099", is_assistant=True), _slot("F1", aru)],
        ("student:10099", aru), cat, strict_order=True, expected_borrow_uid="student:10099",
    ) is False
    assert is_tab_strictly_satisfied(spc_swap, (ako, hibiki), cat, strict_order=False) is True
    assert is_tab_strictly_satisfied(spc_swap, (ako, hibiki), cat, strict_order=True) is False
    assert is_tab_strictly_satisfied([_slot("B0", squad_type="Support"), _slot("B1", ako, squad_type="Support")], (ako,), cat, strict_order=False) is False

    r_ord = resolve_formation_spec(FormationSpec(strikers=[aru, iori], specials=[ako, hibiki]), cat)
    r_unord = resolve_formation_spec(FormationSpec(strikers=[aru, iori], specials=[ako, hibiki], strict_special_order=False), cat)
    str_ok = [_slot("F0", aru), _slot("F1", iori), _slot("F2"), _slot("F3")]
    bb_exact, bb_swap = _bb(str_ok, spc_ok), _bb(str_ok, spc_swap)
    assert should_clear_whole_team(bb_exact, r_ord, cat) is False
    assert should_clear_whole_team(bb_swap, r_ord, cat) is True
    assert should_clear_whole_team(bb_swap, r_unord, cat) is False

    r_plain = resolve_formation_spec(FormationSpec(strikers=[aru], specials=[ako]), cat)
    bb_unk = _bb([_slot("F0", aru), _slot("F1", None, occupied=True, status="UNKNOWN"), _slot("F2"), _slot("F3")], spc_one)
    assert _err_code(verify_final_bottom_bar, bb_unk, r_plain, cat) == "UNRESOLVED_SLOT"

    r_fb = resolve_formation_spec(FormationSpec(strikers=[aru], specials=[ako], borrow_if_unavailable=True), cat)
    bb_fb = _bb([_slot("F0", aru, is_assistant=True), _slot("F1"), _slot("F2"), _slot("F3")], spc_one)
    for bad_consumed in (None, (aru, "SPECIAL"), (iori, "STRIKER")):
        assert _err_code(verify_final_bottom_bar, bb_fb, r_fb, cat, consumed_borrow=bad_consumed) == "FINAL_VERIFY_FAILED"
    assert verify_final_bottom_bar(bb_fb, r_fb, cat, consumed_borrow=(aru, "STRIKER")) == (aru, "F0")

    bb_no_a = _bb([_slot("F0", aru), _slot("F1"), _slot("F2"), _slot("F3")], spc_one)
    assert _err_code(verify_final_bottom_bar, bb_no_a, r_fb, cat, consumed_borrow=(aru, "STRIKER")) == "FINAL_VERIFY_FAILED"
    assert verify_final_bottom_bar(bb_no_a, r_fb, cat, consumed_borrow=None) == (None, None)
    assert _err_code(verify_final_bottom_bar, bb_swap, r_ord, cat) == "FINAL_VERIFY_FAILED"
    assert verify_final_bottom_bar(bb_swap, r_unord, cat) == (None, None)

    r_ident = resolve_formation_spec(FormationSpec(strikers=["student:10099", aru], specials=[ako], borrow="student:10099"), cat)
    bb_ident = _bb([_slot("F0", "student:10099", is_assistant=True), _slot("F1", aru), _slot("F2"), _slot("F3")], spc_one)
    assert _err_code(verify_final_bottom_bar, bb_ident, r_ident, cat) == "UNVERIFIABLE_BORROW_FORM"


def test_formation_borrow_validation_reservation_and_assistant_diff():
    cat = IconCatalog()
    aru, iori, mika, hibiki, ako = (cat.resolve_student(n) for n in ("Aru", "Iori", "Mika", "Hibiki", "Ako"))
    assert all((aru, iori, mika, hibiki, ako))

    assert _err_code(resolve_formation_spec, FormationSpec(strikers=[aru, iori], specials=[ako], borrow=mika), cat) == "BORROW_NOT_IN_TEAM"
    assert _err_code(
        resolve_formation_spec,
        FormationSpec(strikers=[aru, "student:10098"], specials=[ako], borrow="student:10099"), cat,
    ) == "BORROW_DUAL_FORM_MISMATCH"

    d_rep = compute_squad_diff(
        [aru, iori, None, None], [aru, iori], cat,
        strict_order=True, current_is_assistant=[False, False, False, False], borrow_uid=iori,
    )
    assert (d_rep.remove_indices, d_rep.missing_uids, d_rep.needs_reorder) == ((1,), (iori,), True)
    d_stale = compute_squad_diff(
        [aru, iori, None, None], [aru, iori], cat,
        strict_order=True, current_is_assistant=[False, True, False, False],
    )
    assert (d_stale.remove_indices, d_stale.missing_uids) == ((1,), (iori,))
    d_ident = compute_squad_diff(
        ["student:10099", aru, None, None], ["student:10099", aru], cat,
        strict_order=True, current_is_assistant=[True, False, False, False], borrow_uid="student:10099",
    )
    d_dist = compute_squad_diff(
        ["student:10143", aru, None, None], ["student:10144", aru], cat,
        strict_order=True, current_is_assistant=[True, False, False, False], borrow_uid="student:10144",
    )
    assert d_ident.remove_indices == (0,) and d_dist.remove_indices == (0,)

    budget_res = _BorrowBudget(
        explicit_uid=ako, explicit_base_key=cat.dual_form_base_key(ako), explicit_tab="SPECIAL"
    )
    assert _err_code(check_borrow_budget, budget_res, "STRIKER", None, [aru]) == "EXPLICIT_BORROW_RESERVED"
    assert check_borrow_budget(budget_res, "SPECIAL", ako, []) == ako

    budget_fb = _BorrowBudget()
    assert check_borrow_budget(budget_fb, "STRIKER", None, [aru]) == aru
    budget_fb.mark_consumed(aru, "STRIKER")
    assert _err_code(check_borrow_budget, budget_fb, "SPECIAL", None, [hibiki]) == "BORROW_LIMIT_EXCEEDED"

    with pytest.raises(ValueError):
        compute_squad_diff([aru, None], [aru], cat, strict_order=True, current_is_assistant=[False])


def test_target_order_selection_overlap_fusion_and_placeholders():
    cat = IconCatalog()
    aru, iori, mika, shiroko = (cat.resolve_student(n) for n in ("Aru", "Iori", "Mika", "Shiroko"))
    assert all((aru, iori, mika, shiroko))
    aru_bk = cat.dual_form_base_key(aru)
    rem = {cat.dual_form_base_key(u): u for u in (mika, aru, iori)}
    order = {cat.dual_form_base_key(u): idx for idx, u in enumerate((mika, aru, iori))}

    cards = [
        _slot("C0", aru, is_clipped=True, mask_coverage=0.80, score1=0.95, margin=0.30),
        _slot("C1", iori), _slot("C2", aru), _slot("C3", mika),
    ]
    picked = plan_page_selections(cards, rem, order, cat, allow_reassign=False, at_confirmed_eof=False)
    assert [u for _, u, _ in picked] == [mika, aru, iori] and picked[1][2].slot_id == "C2"

    guarded = [
        _slot("G0", aru, badge_visible=False),
        _slot("G1", iori, dimmed_uncertain=True),
        _slot("G2", mika, has_duplicate_banner=True),
    ]
    assert plan_page_selections(guarded, dict(rem), order, cat, allow_reassign=False, at_confirmed_eof=True) == []

    weak_clipped = [
        _slot("CL0", aru, is_clipped=True, mask_coverage=0.45, score1=0.95, margin=0.40, is_selected=True),
        _slot("CL_S", iori, is_clipped=True, mask_coverage=0.80, score1=0.84, margin=0.30, is_selected=True),
        _slot("CL_M", mika, is_clipped=True, mask_coverage=0.80, score1=0.92, margin=0.09, is_selected=True),
    ]
    assert all(not is_card_identity_confident(c) for c in weak_clipped)
    assert plan_page_selections(weak_clipped, dict(rem), order, cat, allow_reassign=True, at_confirmed_eof=True) == []
    assert _build_verified_pin_map(weak_clipped, cat) == {}

    top_clip = _slot("CL1", aru, is_clipped=True, mask_coverage=0.65, score1=0.85, margin=0.10, badge_visible=False)
    assert is_card_identity_confident(top_clip) is True
    assert plan_page_selections([top_clip], {aru_bk: aru}, {aru_bk: 0}, cat, allow_reassign=False, at_confirmed_eof=False) == []
    re_pick = plan_page_selections([top_clip], {aru_bk: aru}, {aru_bk: 0}, cat, allow_reassign=True, at_confirmed_eof=False)
    assert [c.slot_id for _, _, c in re_pick] == ["CL1"]

    safe_pages = {(aru_bk, 2): 4}
    overlap = _slot("P5", aru, is_clipped=True, mask_coverage=1.0, score1=0.95, margin=0.35, badge_visible=False, col_index=2)
    assert can_fuse_adjacent_badge(overlap, 5, safe_pages, cat) is True
    assert can_fuse_adjacent_badge(overlap, 6, safe_pages, cat) is False
    fused = plan_page_selections(
        [overlap], {aru_bk: aru}, {aru_bk: 0}, cat,
        allow_reassign=False, at_confirmed_eof=False, page_idx=5, safe_badge_pages=safe_pages,
    )
    assert [c.slot_id for _, _, c in fused] == ["P5"]
    assert plan_page_selections(
        [overlap], {aru_bk: aru}, {aru_bk: 0}, cat,
        allow_reassign=False, at_confirmed_eof=False, page_idx=5, safe_badge_pages={},
    ) == []

    guest = _slot("GUEST", aru, is_preset_or_guest=True)
    ord_clip = _slot("ORD", aru, is_clipped=True, mask_coverage=0.80, score1=0.96, margin=0.40)
    ord_pick = plan_page_selections([guest, ord_clip], {aru_bk: aru}, {aru_bk: 0}, cat, allow_reassign=False, at_confirmed_eof=False)
    assert [c.slot_id for _, _, c in ord_pick] == ["ORD"]

    bad_ph = [
        _slot("P0", shiroko, has_other_squad_badge=True),
        _slot("P1", shiroko, is_clipped=True),
        _slot("P2", shiroko, badge_visible=False),
        _slot("P3", shiroko, is_selected=True),
    ]
    assert select_safe_placeholder(bad_ph, {aru_bk}, cat, allow_reassign=True) is None
    good_ph = _slot("P4", shiroko)
    assert select_safe_placeholder([*bad_ph, good_ph], {aru_bk}, cat, allow_reassign=True) is good_ph


def test_pure_scan_eof_and_tray_matching_invariants():
    sb_no = ScrollbarState(False, 0, 100, None, None, True, True, 0.0)
    sb_bot = ScrollbarState(True, 0, 100, 70, 100, False, True, 1.0)
    sb_unc = ScrollbarState(True, 0, 100, 20, 50, False, False, 0.3, uncertain=True)
    assert classify_scan_eof(True, sb_no, modal_valid=True) == (SCAN_STOP_UNCERTAIN_THUMB, False)
    assert classify_scan_eof(False, sb_no, modal_valid=True) == (SCAN_STOP_CONFIRMED_EOF, True)
    assert classify_scan_eof(False, sb_no, modal_valid=False) == (SCAN_STOP_STALLED, False)
    assert classify_scan_eof(True, sb_unc, modal_valid=True) == (SCAN_STOP_UNCERTAIN_THUMB, False)
    assert classify_scan_eof(True, sb_bot, modal_valid=True) == (SCAN_STOP_CONFIRMED_EOF, True)

    t3 = StartSkillTrayState(3, ["F0", "F1", "F2"], [None] * 3, True, [0.99] * 3)
    t5 = StartSkillTrayState(5, ["F0", "F2", "F3", "F1", "B0"], [None] * 5, True, [0.99] * 5)
    t_part = StartSkillTrayState(5, ["F0", "F1", "F2", None, None], [None] * 5, True, [0.99] * 5)
    t_perm = StartSkillTrayState(5, ["F3", "F0", "F2", "B0", "F1"], [None] * 5, True, [0.99] * 5)
    t_unconf = StartSkillTrayState(5, ["F0", "F2", "F3", "F1", "B0"], [None] * 5, False, [0.4] * 5)
    assert is_start_skill_tray_matching(t3, ["F0", "F1", "F2"]) is True
    assert is_start_skill_tray_matching(t5, ["F0", "F2", "F3", "F1", "B0"]) is True
    assert is_start_skill_tray_matching(t_part, ["F0", "F1", "F2"]) is True
    assert is_start_skill_tray_matching(t_part, ["F0", "F1"]) is False
    assert is_start_skill_tray_matching(t_perm, ["F0", "F2", "F3", "F1", "B0"]) is False
    assert is_start_skill_tray_matching(t_unconf, ["F0", "F2", "F3", "F1", "B0"]) is False
    for bad_cap in (None, 1, 2, 4):
        ids = [f"F{i}" for i in range(bad_cap or 3)]
        assert is_start_skill_tray_matching(
            StartSkillTrayState(bad_cap, ids, [None] * len(ids), True, [0.99] * len(ids)), ids
        ) is False


def test_batch_matches_single_slot_and_wall_hit_expansion_to_6px():
    rng = np.random.default_rng(42)
    h, w = 48, 48
    # Build spatially structured (portrait-like) synthetic icons so shifts within +-6px
    # produce a monotonic autocorrelation slope toward the +-3px boundary wall.
    assets = {}
    for i in range(6):
        base = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
        smooth = cv2.GaussianBlur(base, (11, 11), 2.8)
        detail = rng.integers(0, 40, size=(h, w, 3), dtype=np.uint8)
        assets[f"u{i}"] = np.clip(smooth.astype(np.int32) + detail - 20, 0, 255).astype(np.uint8)
    profile = {
        "slot_size": [w, h],
        "asset_kind": "student_icon",
        "bg_bgr": [240, 240, 240],
        "affine_matrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
    }
    mask = np.full((h, w), 255, dtype=np.uint8)
    gallery = [{"uid": k, "rarity": "ALL"} for k in assets]

    for work_ds in (1.0, 0.5):
        matcher = TwoStageZnccMatcher(
            profile=profile,
            mask_u8=mask,
            gallery=gallery,
            alias_map={},
            work_downsample=work_ds,
            pad=3,
            expand_pad=6,
            accept_s1_min=0.70,
            accept_margin_min=0.08,
            rgba_loader=lambda entry, _kind: assets[entry["uid"]],
        )

        # Build synthetic frame with 6 slots placed at known shifts including wall-hit +-6px and out-of-range +9px.
        frame = np.full((240, 420, 3), 128, dtype=np.uint8)
        placements = [
            ("u0", (20, 20), (0, 0)),
            ("u1", (140, 20), (2, -1)),
            ("u2", (260, 20), (-3, 2)),
            ("u3", (20, 130), (5, -4)),   # beyond pad=3, inside expand_pad=6
            ("u4", (140, 130), (-6, 0)),  # exact expand_pad=6 wall
            ("u5", (260, 130), (10, 0)),  # beyond expand_pad=6 -> must stay UNKNOWN
        ]
        bboxes = []
        for uid, (bx, by), (dx, dy) in placements:
            frame[by + dy : by + dy + h, bx + dx : bx + dx + w] = assets[uid]
            bboxes.append((bx, by, bx + w, by + h))

        single_res = [matcher.match_slot(frame, bb) for bb in bboxes]
        batch_res = matcher.match_slots_batch(frame, bboxes, pool_key="all")
        assert len(batch_res) == len(single_res)
        for s_r, b_r in zip(single_res, batch_res):
            assert b_r.status == s_r.status
            assert b_r.pred_uid == s_r.pred_uid
            assert (b_r.best_dx, b_r.best_dy) == (s_r.best_dx, s_r.best_dy)
            assert b_r.expanded_window == s_r.expanded_window
            assert abs(b_r.score1 - s_r.score1) < 1e-4

        # First 3 slots match within base +-3 window without expansion.
        for idx in range(3):
            assert batch_res[idx].status == "MATCH"
            assert batch_res[idx].pred_uid == placements[idx][0]
            assert batch_res[idx].expanded_window is False

        # Slots 3 & 4 trigger conditional +-6px expansion and recover cleanly.
        for idx in (3, 4):
            assert batch_res[idx].status == "MATCH"
            assert batch_res[idx].pred_uid == placements[idx][0]
            assert batch_res[idx].expanded_window is True

        # Slot 5 (+8px) exceeds +-6px bound and must remain UNKNOWN (zero false acceptance).
        assert batch_res[5].status == "UNKNOWN"


def test_scroll_locator_row_pitch_exact():
    frame = np.full((720, 1280, 3), 240, dtype=np.uint8)
    prof_exact = {
        "scrollable": True,
        "is_multipage": True,
        "viewport_rect": [680, 160, 1245, 700],
        "col_x": [701, 837],
        "row_y_ref": [174, 320, 466],
        "slot_size": [124, 98],
        "row_pitch": 146,
        "row_pitch_exact": 146.4,
        "row_anchor": [[0.0, 0.0, 0.0]] * 146,
    }
    slots_exact, _ = locate_scrollable_slots(frame, prof_exact, override_y_offset=174, is_multipage=True)
    ys_exact = sorted({s.bbox[1] for s in slots_exact})
    # r = 0, 1, 2, 3 -> round(174 + r * 146.4) = 174, 320, 467, 613
    assert ys_exact == [174, 320, 467, 613]

    # Fallback to integer row_pitch when row_pitch_exact is absent.
    prof_int = dict(prof_exact)
    prof_int.pop("row_pitch_exact")
    slots_int, _ = locate_scrollable_slots(frame, prof_int, override_y_offset=174, is_multipage=True)
    ys_int = sorted({s.bbox[1] for s in slots_int})
    assert ys_int == [174, 320, 466, 612]


def test_asset_manifest_and_profiles_integrity():
    cat = IconCatalog()
    manifest = cat.manifest
    assert manifest.get("schema_version") == "baas_icon_matcher_manifest_v1"
    counts = manifest.get("counts", {})
    assert counts["active_students"] == 284
    assert counts["student_webp_files"] == 284
    assert counts["active_crafting_materials"] == 184
    assert counts["crafting_webp_files"] == 184
    assert counts["profiles"] == 14

    profile_files = sorted((ASSETS_ROOT / "profiles").rglob("profile_*.json"))
    assert len(profile_files) == 14
    for pf in profile_files:
        data = json.loads(pf.read_text(encoding="utf-8"))
        assert "slot_size" in data and len(data["slot_size"]) == 2
        assert "affine_matrix" in data and len(data["affine_matrix"]) == 2 and len(data["affine_matrix"][0]) == 3
        assert data.get("asset_kind") in ("student_icon", "item_icon")

    # Verify read_candidate_grid skips dimmed duplicate cards by default.
    sig = inspect.signature(read_candidate_grid)
    assert sig.parameters["skip_dimmed"].default is True


def test_distinct_portrait_dual_form_intermediate_vs_final_invariants():
    cat = IconCatalog()
    aru, ako = cat.resolve_student("Aru"), cat.resolve_student("Ako")
    assert aru and ako

    own_sibling = [_slot("F0", "student:10144"), _slot("F1", aru), _slot("F2"), _slot("F3")]
    hole_sibling = [_slot("F0", "student:10144"), _slot("F1"), _slot("F2", aru), _slot("F3")]
    assert _row_matches_target_strict(own_sibling, ("student:10143", aru), cat) is True
    assert _verify_borrow_hole(hole_sibling, ("student:10143", "student:10002", aru), 1, cat, tail_placed=True) is True

    assist_sibling = [_slot("F0", "student:10144", is_assistant=True), _slot("F1", aru), _slot("F2"), _slot("F3")]
    assist_hole = [_slot("F0", "student:10144", is_assistant=True), _slot("F1"), _slot("F2", aru), _slot("F3")]
    assert _row_matches_target_strict(assist_sibling, ("student:10143", aru), cat, preserved_assistant_idx=0) is False
    assert _verify_borrow_hole(assist_hole, ("student:10143", "student:10002", aru), 1, cat, tail_placed=True) is False

    resolved = resolve_formation_spec(FormationSpec(strikers=["student:10143", aru], specials=[ako]), cat)
    final_bb = _bb(own_sibling, [_slot("B0", ako, squad_type="Support"), _slot("B1", squad_type="Support")])
    assert _err_code(verify_final_bottom_bar, final_bb, resolved, cat) == "FINAL_VERIFY_FAILED"


class _FormationBar:
    """Replay bottom-slot and card taps with a reused screenshot buffer."""

    def __init__(self, monkeypatch, row, cards, *, compact, unreadable_frames=2):
        self.row = list(row)
        self.cards = cards
        self.compact = compact
        self.unreadable_frames = unreadable_frames
        self.ripple = 0
        self.removed = []
        self.assistant = None
        self.specials = []
        self.latest_img_array = np.zeros((720, 1280, 3), dtype=np.uint8)
        toolbar = ToolbarState("STRIKER", False, True, True, has_assistant_bar=True)
        monkeypatch.setattr(planner, "is_formation_screen", lambda *_: True)
        monkeypatch.setattr(planner, "detect_has_assistant_bar", lambda *_: True)
        monkeypatch.setattr(planner, "read_top_source_tab", lambda *_: "MY_STUDENTS")
        monkeypatch.setattr(planner, "read_toolbar_state", lambda *_: toolbar)
        monkeypatch.setattr(planner, "ensure_clean_compact_desc", lambda *a, **k: (self.latest_img_array, toolbar))
        monkeypatch.setattr(planner, "reset_tab_scroll_to_top", lambda *a, **k: self.latest_img_array)
        monkeypatch.setattr(planner, "read_bottom_bar", self.read_bar)
        monkeypatch.setattr(planner, "read_candidate_grid", lambda *a, **k: (self.grid(), {}))

    def get_screenshot_array(self):
        self.latest_img_array[0, 0, 0] = self.ripple > 0
        self.ripple = max(0, self.ripple - 1)
        return self.latest_img_array

    def click(self, index, grid, **kwargs):
        if grid:
            uid = self.cards[index]
            assert uid not in self.row
            self.row[self.row.index(None)] = uid
            return
        uid = self.row[index]
        assert uid and uid != self.assistant
        self.removed.append(uid)
        if self.compact:
            self.row.pop(index)
            self.row.append(None)
        else:
            self.row[index] = None
        self.ripple = self.unreadable_frames

    def read_bar(self, frame, *args, **kwargs):
        slots = []
        for i, uid in enumerate(self.row):
            if uid is None and frame[0, 0, 0]:
                slot = _slot(f"F{i}", occupied=True, status="UNKNOWN")
            else:
                slot = _slot(f"F{i}", uid, is_assistant=bool(uid and uid == self.assistant))
            slot.center = (i, 0)
            slots.append(slot)
        return _bb(slots, self.specials)

    def grid(self):
        cards = []
        for i, uid in enumerate(self.cards):
            card = _slot(f"C{i}", uid, is_selected=uid in self.row)
            card.click_center = (i, 1)
            cards.append(card)
        return cards


@pytest.mark.parametrize("compact", [False, True], ids=["hole", "left-shift"])
def test_middle_dual_form_uses_current_slot_and_preserves_strict_order(monkeypatch, compact):
    strikers = ("student:10100", "student:10135", "student:10099", "student:10129")
    specials = ("student:20051", "student:20058")
    # Both forms share the same recognized portrait.
    row = [*strikers[:2], "student:10098", strikers[3]]
    bar = _FormationBar(monkeypatch, row, row, compact=compact)
    bar.specials = [_slot("B0", specials[0]), _slot("B1", specials[1], is_assistant=True)]
    monkeypatch.setattr(planner, "has_left_panel_style_button", lambda _: False)
    monkeypatch.setattr(planner, "match_left_panel_portrait", lambda *a, **k: True)
    checked = []

    def switch(baas, uid, *, bottom_slot_id, **kwargs):
        checked.append((uid, bottom_slot_id))
        return baas.latest_img_array, True

    monkeypatch.setattr(planner, "ensure_left_panel_dual_form", switch)
    spec = FormationSpec(strikers, specials, borrow=specials[1], strict_special_order=False)
    result = assemble_team(bar, spec, server="Global", bank=MatcherBank())
    assert result.ok, result.error_message
    assert checked == [(strikers[2], "F3" if compact else "F2")]
    assert result.strikers == row and result.borrowed_slot_id == "B1"
    assert result.switched_dual_forms == [strikers[2]]
    assert result.reordered_tabs == (["STRIKER"] if compact else [])
    assert bar.removed == ([row[2], row[3]] if compact else [row[2]])


def test_compacted_dual_form_never_removes_displaced_assistant(monkeypatch):
    bank = MatcherBank()
    ctx = planner._AssemblyContext("qf", "Global", bank)
    targets = ("student:10100", "student:10135", "student:10099", "student:10129")
    bar = _FormationBar(monkeypatch, [*targets[:2], targets[3], targets[2]], targets, compact=True)
    bar.assistant = targets[3]
    assert _err_code(
        planner._reorder_via_page1_pins, bar, ctx, "STRIKER", targets, appended_idx=2,
    ) == "REORDER_VERIFY_FAILED"
    assert not bar.removed


@pytest.mark.parametrize("layout", ["hole", "left-shift", "unresolved"])
def test_middle_borrow_requires_verified_hole_before_assistant(monkeypatch, layout):
    bank = MatcherBank()
    ctx = planner._AssemblyContext("qf", "Global", bank)
    a, b, borrow, tail = "student:10123", "student:10014", "student:10141", "student:10045"
    spec = resolve_formation_spec(FormationSpec((a, b, borrow, tail), (), borrow=borrow), bank.catalog)
    placeholder = "student:10129"
    bar = _FormationBar(
        monkeypatch, [a, b, tail, None], [a, b, tail, placeholder, borrow],
        compact=layout == "left-shift", unreadable_frames=20 if layout == "unresolved" else 2,
    )
    switches = []

    def source(baas, mode, tab, **kwargs):
        switches.append(tab)
        if tab == "ASSISTANT":
            assert baas.row == [a, b, None, None if baas.compact else tail]
            baas.assistant = borrow
            baas.ripple = 2
        return baas.get_screenshot_array()

    def pages(baas, *args, source_tab, **kwargs):
        cards = baas.grid()
        sb = ScrollbarState(False, 0, 100, None, None, True, True, 0.0)
        yield 0, baas.latest_img_array, sb, [cards[-1] if source_tab == "ASSISTANT" else cards[2]]

    monkeypatch.setattr(planner, "ensure_source_tab", source)
    monkeypatch.setattr(planner, "iter_candidate_pages", pages)
    args = (bar, ctx, spec, "STRIKER", borrow)
    if layout == "unresolved":
        assert _err_code(
            planner._place_borrow_at_exact_slot, *args, strict_order=True, max_pages=1,
        ) == "BORROW_HOLE_VERIFY_FAILED"
        assert not switches
        return
    frame, _ = planner._place_borrow_at_exact_slot(*args, strict_order=True, max_pages=1)
    assert switches == ["ASSISTANT", "MY_STUDENTS"]
    assert a not in bar.removed and b not in bar.removed
    assert verify_final_bottom_bar(ctx.read_bottom(frame), spec, bank.catalog) == (borrow, "F2")


@pytest.mark.parametrize(("frames", "success", "expected_taps"), [
    (["outer"], True, 1),
    (["modal", "modal", "header", "outer"], True, 1),
    (["modal", "modal", "blank", "outer"], True, 1),
    (["modal"] * 6 + ["outer"], True, 2),
    (["notice", "outer"], True, 2),
    (["modal", "notice", "notice", "outer"], True, 2),
    (["notice", "modal", "modal", "header", "blank", "blank", "blank", "outer"], True, 2),
    (["notice"] * 10, False, 3),
    (["popup"], False, 1),
    (["header", "modal", "modal", "modal"], False, 1),
    (["modal"] * 12, False, 3),
])
def test_confirm_waits_for_positive_exit_without_blind_retap(monkeypatch, frames, success, expected_taps):
    states = iter(["modal", *frames])
    taps = []

    class Replay:
        def click(self, *args, **kwargs):
            taps.append(args)

        def get_screenshot_array(self):
            self.state = next(states)
            return np.zeros((720, 1280, 3), dtype=np.uint8)

    baas = Replay()
    monkeypatch.setattr(ops, "is_formation_screen", lambda *_: baas.state == "modal")
    monkeypatch.setattr(ops, "is_outer_formation_screen", lambda *_: baas.state == "outer")
    monkeypatch.setattr(ops, "is_transition_or_blank_frame", lambda *_: baas.state == "blank")
    monkeypatch.setattr(ops, "has_modal_header_chrome", lambda *_: baas.state == "header")
    monkeypatch.setattr(ops, "is_start_skill_popup_open", lambda *_: baas.state == "popup")
    monkeypatch.setattr(ops, "is_filter_popup_open", lambda *_: False)
    monkeypatch.setattr(ops, "is_confirm_notice_popup_open", lambda *_: baas.state == "notice")
    if success:
        assert ops.close_formation_modal(baas, confirm=True, server="Global")
    else:
        assert _err_code(ops.close_formation_modal, baas, confirm=True, server="Global") == "CONFIRM_FAILED"
    assert len(taps) == expected_taps
