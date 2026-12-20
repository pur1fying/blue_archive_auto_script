"""Unit tests for stateless core.matcher invariants, catalog maps, and formation planner."""

from __future__ import annotations

import numpy as np
import pytest

from core.config.config_set import ConfigSet
from core.matcher import (
    ASSETS_ROOT,
    AmbiguousDualFormError,
    FormationError,
    FormationSpec,
    HsvRarityClassifier,
    IconCatalog,
    TwoStageZnccMatcher,
    is_dimmed_duplicate_card,
)
from core.matcher.formation_planner import compute_squad_diff, resolve_formation_spec
from core.matcher.mask_standards import build_static_masks, load_mask_png
from core.matcher.scroll_locator import estimate_x_shift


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
    ConfigSet._init_static_config()
    legacy_keys = set(ConfigSet.static_config.create_material_information.keys())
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

    # Dimmed duplicate card detector around threshold 233.
    bright_card = np.full((82, 96, 3), 250, dtype=np.uint8)
    dim_card = np.full((82, 96, 3), 130, dtype=np.uint8)
    assert is_dimmed_duplicate_card(bright_card)[0] is False
    assert is_dimmed_duplicate_card(dim_card)[0] is True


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
    aru = cat.resolve_student("Aru")
    iori = cat.resolve_student("Iori")
    mika = cat.resolve_student("Mika")
    hibiki = cat.resolve_student("Hibiki")
    ako = cat.resolve_student("Ako")
    assert all((aru, iori, mika, hibiki, ako))

    # Wrong squad type rejected.
    with pytest.raises(FormationError) as exc:
        resolve_formation_spec(FormationSpec(strikers=[ako], specials=[]), cat)
    assert exc.value.code == "WRONG_SQUAD_TYPE"

    # Conflicting dual forms rejected.
    with pytest.raises(FormationError) as exc:
        resolve_formation_spec(FormationSpec(strikers=["student:10098", "student:10099"], specials=[]), cat)
    assert exc.value.code == "DUPLICATE_STUDENT"

    # Start skill outside team rejected.
    with pytest.raises(FormationError) as exc:
        resolve_formation_spec(FormationSpec(strikers=[aru], specials=[ako], start_skills=[hibiki]), cat)
    assert exc.value.code == "START_SKILL_NOT_IN_TEAM"

    # Too many strikers rejected.
    with pytest.raises(FormationError) as exc:
        resolve_formation_spec(FormationSpec(strikers=[aru, iori, mika, "student:10098", "student:10002"], specials=[]), cat)
    assert exc.value.code == "TOO_MANY_STRIKERS"

    # Valid spec with dual-form start skill and exact-set diff.
    res = resolve_formation_spec(
        FormationSpec(
            strikers=[aru, "student:10099"],
            specials=[ako, hibiki],
            start_skills=["Hoshino (Armed)", ako],
        ),
        cat,
    )
    assert res.strikers == (aru, "student:10099")
    assert len(res.start_skills) == 2

    # Diff checks: strict order vs unordered.
    d_same = compute_squad_diff([aru, "student:10098", None, None], [aru, "student:10099"], cat, strict_order=True)
    assert d_same.remove_indices == ()
    assert d_same.missing_uids == ()
    assert d_same.needs_reorder is False

    d_swap = compute_squad_diff(["student:10098", aru, None, None], [aru, "student:10099"], cat, strict_order=True)
    assert d_swap.needs_reorder is True

    d_spc_unord = compute_squad_diff([hibiki, ako], [ako, hibiki], cat, strict_order=False)
    assert d_spc_unord.needs_reorder is False
