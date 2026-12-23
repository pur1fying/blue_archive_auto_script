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
    is_dimmed_student_card,
    read_candidate_grid,
)
from core.matcher.formation_planner import compute_squad_diff, resolve_formation_spec
from core.matcher.mask_standards import build_static_masks, load_mask_png
from core.matcher.scroll_locator import estimate_x_shift, locate_scrollable_slots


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
    static_cfg = json.loads(STATIC_DEFAULT_CONFIG)
    legacy_keys = set(static_cfg["create_material_information"].keys())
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

    # Verify standardized SchaleDB hyphenated names map cleanly without override tables.
    assert cat.to_legacy_crafting_key("item:110") == "Phaistos-Disc-Piece"
    assert cat.to_legacy_crafting_key("item:151") == "Damaged-Rohonc-Codex"
    assert cat.to_legacy_crafting_key("item:162") == "Aether-Shard"
    assert cat.to_legacy_crafting_key("item:292") == "Damaged-Winnipesaukee-Stone"
    assert cat.to_legacy_crafting_key("item:120") == "Wolfsegg-Iron-Ore"
    assert cat.to_legacy_crafting_key("item:121") == "Wolfsegg-Steel"
    assert cat.to_legacy_crafting_key("item:122") == "Low-Purity-Wolfsegg-Steel"
    assert cat.to_legacy_crafting_key("item:123") == "High-Purity-Wolfsegg-Steel"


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
