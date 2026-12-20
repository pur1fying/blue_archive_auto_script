"""Offline zero-bias calibration CLI for all 14 icon-matcher profiles.

Uses center-pivoted multi-sample trimmed-Huber coordinate descent across diverse
5-server GT slots plus multi-frame periodic ``row_anchor`` / ``col_anchor_x``
extraction, eliminating approximate cross-view affine reuse.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.matcher.catalog import ASSETS_ROOT, IconCatalog, server_bucket
from core.matcher.engine import RARITY_TIERS, composite_bgr, imread_unicode, is_dimmed_student_card
from core.matcher.lesson_matcher import LESSON_ROOM_SLOT_BBOXES
from core.matcher.mask_standards import build_static_masks
from core.matcher.scroll_locator import compute_viewport_1d_profile, locate_scrollable_slots
from develop_tools.icon_matcher.common import (
    DEFAULT_DATASET_DIR,
    FrameCache,
    PROFILES_ROOT,
    decompose_affine,
    write_asset_manifest,
    write_compact_json,
)

CAND_COL_X = [582, 693, 804, 915, 1026, 1137]
CRAFT_COL_X = [701, 837, 974, 1110]
QF_BOT_STRIKER = [("F0", [26, 560, 114, 638]), ("F1", [116, 560, 204, 638]), ("F2", [206, 560, 294, 638]), ("F3", [296, 560, 384, 638])]
QF_BOT_SPECIAL = [("B0", [390, 560, 478, 638]), ("B1", [480, 560, 568, 638])]
FRR_BOT_STRIKER = [
    ("F0", [26, 563, 110, 637]), ("F1", [112, 563, 196, 637]), ("F2", [198, 563, 282, 637]),
    ("F3", [283, 563, 367, 637]), ("F4", [369, 563, 453, 637]), ("F5", [455, 563, 539, 637]),
]
FRR_BOT_SPECIAL = [
    ("B0", [544, 563, 628, 637]), ("B1", [630, 563, 714, 637]), ("B2", [716, 563, 800, 637]), ("B3", [801, 563, 885, 637]),
]
CAND_VIEW_SPECS = {
    "qf_default":  {"ui": "quick_formation",       "prefix": "qf_striker_default",  "vp": [568, 200, 1244, 522], "ry": [213, 365],      "pitch": 152, "pitch_exact": 152.14},
    "qf_compact":  {"ui": "quick_formation",       "prefix": "qf_striker_compact",  "vp": [568, 200, 1244, 522], "ry": [213, 317, 421], "pitch": 104, "pitch_exact": 103.75},
    "frr_default": {"ui": "final_restriction_rls", "prefix": "frr_striker_default", "vp": [568, 240, 1244, 520], "ry": [256, 408],      "pitch": 152, "pitch_exact": 152.14},
    "frr_compact": {"ui": "final_restriction_rls", "prefix": "frr_striker_compact", "vp": [568, 240, 1244, 520], "ry": [256, 360, 464], "pitch": 104, "pitch_exact": 103.80},
}


def extract_row_anchor_multi(
    frames: list[np.ndarray], viewport_rect: list[int], col_x: list[int], slot_w: int, row_y_ref: list[int], row_pitch: int
) -> list[list[float]]:
    _, vy1, _, _ = viewport_rect
    phase0 = (int(row_y_ref[0]) - int(vy1)) % int(row_pitch)
    acc = np.zeros((row_pitch, 3), dtype=np.float64)
    cnt = np.zeros((row_pitch, 1), dtype=np.float64)
    for fr in frames:
        prof = compute_viewport_1d_profile(fr, viewport_rect, col_x, slot_w)
        for y in range(prof.shape[0]):
            p = (y - phase0) % row_pitch
            acc[p] += prof[y]
            cnt[p] += 1.0
    return [[round(float(v), 4) for v in row] for row in (acc / np.maximum(cnt, 1.0))]


def extract_col_anchor_x_multi(frames: list[np.ndarray], viewport_rect: list[int]) -> list[float]:
    vx1, vy1, vx2, vy2 = viewport_rect
    accs = [
        np.abs(cv2.Sobel(cv2.cvtColor(fr[vy1:vy2, vx1:vx2], cv2.COLOR_BGR2GRAY).astype(np.float32), cv2.CV_32F, 1, 0, ksize=3)).mean(axis=0)
        for fr in frames
    ]
    return [round(float(v), 4) for v in np.mean(np.stack(accs, axis=0), axis=0)]


def _pick_stratified_unique(candidates: list[dict[str, Any]], key_fn, max_n: int = 60) -> list[dict[str, Any]]:
    buckets: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for c in candidates:
        buckets[key_fn(c)].append(c)
    keys = sorted(buckets.keys(), key=lambda x: str(x))
    chosen: list[dict[str, Any]] = []
    seen: set[str] = set()
    idx = {k: 0 for k in keys}
    while len(chosen) < max_n:
        progressed = False
        for k in keys:
            lst = buckets[k]
            while idx[k] < len(lst) and lst[idx[k]]["uid"] in seen:
                idx[k] += 1
            if idx[k] < len(lst):
                item = lst[idx[k]]
                idx[k] += 1
                seen.add(item["uid"])
                chosen.append(item)
                progressed = True
                if len(chosen) >= max_n:
                    break
        if not progressed:
            break
    return chosen


def robust_solve_affine_pivoted(
    patches: list[np.ndarray],
    raw_imgs: list[np.ndarray],
    mask_u8: np.ndarray,
    *,
    bg_bgr: list[float] | None = None,
    backdrops_2d: list[np.ndarray] | None = None,
    init_s: float = 0.64,
    init_tx: float = 7.5,
    init_ty: float = 0.0,
    trim_frac: float = 0.20,
    huber_delta: float = 0.12,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Center-pivoted isotropic ``(scale, ux, uy)`` coordinate descent with trimmed Huber ZNCC."""
    sh, sw = mask_u8.shape[:2]
    flat_idx = np.flatnonzero((mask_u8 > 127).ravel())
    src_h, src_w = raw_imgs[0].shape[:2]
    cx, cy = 0.5 * src_w, 0.5 * src_h

    q_vecs = np.empty((len(patches), len(flat_idx) * 3), dtype=np.float32)
    for i, p in enumerate(patches):
        v = p.reshape(-1, 3)[flat_idx].reshape(-1).astype(np.float32)
        v -= v.mean()
        v /= max(float(np.linalg.norm(v)), 1e-6)
        q_vecs[i] = v

    pre_bgrs = [composite_bgr(r, bg_bgr) for r in raw_imgs] if backdrops_2d is None else None

    def eval_piv(s: float, ux: float, uy: float) -> tuple[float, np.ndarray]:
        M = np.array([[s, 0.0, ux - cx * s], [0.0, s, uy - cy * s]], dtype=np.float64)
        znccs = np.empty(len(patches), dtype=np.float64)
        for i in range(len(patches)):
            if backdrops_2d is not None:
                raw, bd = raw_imgs[i], backdrops_2d[i]
                if raw.ndim == 3 and raw.shape[2] == 4:
                    w_rgba = cv2.warpAffine(raw, M, (sw, sh), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
                    a = w_rgba[:, :, 3:4].astype(np.float32) / 255.0
                    w_img = np.clip(w_rgba[:, :, :3].astype(np.float32) * a + bd.astype(np.float32) * (1.0 - a), 0, 255).astype(np.uint8)
                else:
                    w_img = cv2.warpAffine(raw[:, :, :3], M, (sw, sh), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
            else:
                assert pre_bgrs is not None
                w_img = cv2.warpAffine(pre_bgrs[i], M, (sw, sh), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
            tv = w_img.reshape(-1, 3)[flat_idx].reshape(-1).astype(np.float32)
            tv -= tv.mean()
            znccs[i] = float(np.dot(q_vecs[i], tv) / max(float(np.linalg.norm(tv)), 1e-6))
        kept = np.sort(znccs)[int(len(znccs) * trim_frac):]
        err = np.maximum(0.0, 1.0 - kept)
        huber = np.where(err <= huber_delta, 0.5 * err * err / huber_delta, err - 0.5 * huber_delta)
        return -float(huber.mean()), znccs

    s, ux, uy = float(init_s), float(init_tx + cx * init_s), float(init_ty + cy * init_s)
    best_obj, _ = eval_piv(s, ux, uy)
    for ds, du in ((0.010, 0.50), (0.004, 0.20), (0.0015, 0.08), (0.0005, 0.02)):
        for _ in range(10):
            improved = False
            for cand_s in (s - ds, s + ds):
                if 0.35 <= cand_s <= 1.0:
                    obj, _ = eval_piv(cand_s, ux, uy)
                    if obj > best_obj + 1e-7:
                        s, best_obj, improved = cand_s, obj, True
            for cand_ux in (ux - du, ux + du):
                obj, _ = eval_piv(s, cand_ux, uy)
                if obj > best_obj + 1e-7:
                    ux, best_obj, improved = cand_ux, obj, True
            for cand_uy in (uy - du, uy + du):
                obj, _ = eval_piv(s, ux, cand_uy)
                if obj > best_obj + 1e-7:
                    uy, best_obj, improved = cand_uy, obj, True
            if not improved:
                break

    tx, ty = round(ux - cx * s, 3), round(uy - cy * s, 3)
    s_r = round(s, 5)
    M = np.array([[s_r, 0.0, tx], [0.0, s_r, ty]], dtype=np.float64)
    _, final_z = eval_piv(s_r, tx + cx * s_r, ty + cy * s_r)
    kept_z = np.sort(final_z)[int(len(final_z) * trim_frac):]
    return M, {
        "method": "robust_trimmed_huber_center_pivoted_multisample_cd",
        "n_samples": len(patches),
        "trim_frac": trim_frac,
        "mean_zncc_all": round(float(final_z.mean()), 4),
        "median_zncc_all": round(float(np.median(final_z)), 4),
        "trimmed_mean_zncc": round(float(kept_z.mean()), 4),
    }


def _median_subpixel_bias(
    samples: list[dict[str, Any]], M: np.ndarray, mask_u8: np.ndarray, raw_cache: dict[str, np.ndarray],
    *, bg_bgr: list[float] | None = None, backdrops_by_tier: dict[str, np.ndarray] | None = None, pad: int = 4,
) -> tuple[float, float]:
    sh, sw = mask_u8.shape[:2]
    flat_idx = np.flatnonzero((mask_u8 > 127).ravel())
    tpl_cache: dict[str, np.ndarray] = {}
    dxs, dys = [], []
    for s in samples:
        uid = s["uid"]
        if uid not in tpl_cache:
            raw = raw_cache[uid]
            if backdrops_by_tier is not None and raw.ndim == 3 and raw.shape[2] == 4:
                w_rgba = cv2.warpAffine(raw, M, (sw, sh), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
                a = w_rgba[:, :, 3:4].astype(np.float32) / 255.0
                w_img = np.clip(w_rgba[:, :, :3].astype(np.float32) * a + backdrops_by_tier[s["tier"]].astype(np.float32) * (1.0 - a), 0, 255).astype(np.uint8)
            else:
                w_img = cv2.warpAffine(composite_bgr(raw, bg_bgr), M, (sw, sh), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
            tv = w_img.reshape(-1, 3)[flat_idx].reshape(-1).astype(np.float32)
            tv -= tv.mean()
            tv /= max(float(np.linalg.norm(tv)), 1e-6)
            tpl_cache[uid] = tv
        tv = tpl_cache[uid]
        fr = s["frame"]
        x1, y1, _, _ = s["bbox"]
        h_img, w_img = fr.shape[:2]
        rx1, ry1, rx2, ry2 = x1 - pad, y1 - pad, x1 + sw + pad, y1 + sh + pad
        crop = fr[max(0, ry1):min(h_img, ry2), max(0, rx1):min(w_img, rx2)]
        pl, pt, pr, pb = max(0, -rx1), max(0, -ry1), max(0, rx2 - w_img), max(0, ry2 - h_img)
        if pl or pt or pr or pb:
            crop = cv2.copyMakeBorder(crop, pt, pb, pl, pr, cv2.BORDER_REPLICATE)
        grid = np.empty((2 * pad + 1, 2 * pad + 1), dtype=np.float32)
        for iy, dy in enumerate(range(-pad, pad + 1)):
            for ix, dx in enumerate(range(-pad, pad + 1)):
                q = crop[pad + dy:pad + dy + sh, pad + dx:pad + dx + sw].reshape(-1, 3)[flat_idx].reshape(-1).astype(np.float32)
                q -= q.mean()
                grid[iy, ix] = float(np.dot(q, tv) / max(float(np.linalg.norm(q)), 1e-6))
        by, bx = divmod(int(np.argmax(grid)), 2 * pad + 1)
        sdx, sdy = float(bx - pad), float(by - pad)
        if 0 < bx < 2 * pad:
            vl, vc, vr = float(grid[by, bx - 1]), float(grid[by, bx]), float(grid[by, bx + 1])
            d = vl - 2 * vc + vr
            if d < -1e-6:
                sdx += float(np.clip(0.5 * (vl - vr) / d, -0.5, 0.5))
        if 0 < by < 2 * pad:
            vu, vc, vd = float(grid[by - 1, bx]), float(grid[by, bx]), float(grid[by + 1, bx])
            d = vu - 2 * vc + vd
            if d < -1e-6:
                sdy += float(np.clip(0.5 * (vu - vd) / d, -0.5, 0.5))
        dxs.append(sdx)
        dys.append(sdy)
    return float(np.median(dxs)), float(np.median(dys))


def run_calibrate(args: argparse.Namespace) -> int:
    dataset_dir = Path(args.dataset_dir).resolve()
    raw_root = dataset_dir / "raw"
    gt = json.loads((dataset_dir / "gt_frozen" / "gt_labels.json").read_text(encoding="utf-8"))
    cat = IconCatalog(ASSETS_ROOT)
    masks = build_static_masks()
    fc = FrameCache(raw_root)

    raw_stu = {s["uid"]: imread_unicode(ASSETS_ROOT / str(s["relpath"]), cv2.IMREAD_UNCHANGED) for s in cat.students}
    raw_item = {it["uid"]: imread_unicode(ASSETS_ROOT / str(it["relpath"]), cv2.IMREAD_UNCHANGED) for it in cat.crafting_materials}
    cdir = PROFILES_ROOT / "crafting_CN"
    backdrops_2d = {t: imread_unicode(cdir / f"backdrop_2d_{t}.png", cv2.IMREAD_COLOR) for t in RARITY_TIERS}

    # 1. Lesson
    lesson_all = []
    for s in gt["lesson_student_slots"]:
        if s.get("variant") != "all_locations" or s["gt_uid"] not in raw_stu:
            continue
        rm, sl = int(s["slot_id"][2]), int(s["slot_id"][4])
        x1, y1, x2, y2 = LESSON_ROOM_SLOT_BBOXES[rm][sl]
        fr = fc.get(s["image_relpath"])
        lesson_all.append({"uid": s["gt_uid"], "server": s["server"], "row": rm // 3, "slot": sl, "bbox": (x1, y1, x2, y2), "frame": fr, "patch": fr[y1:y2, x1:x2]})
    l_fit = _pick_stratified_unique(lesson_all, lambda x: (x["server"], x["row"], x["slot"]), max_n=60)
    M_lesson, diag_lesson = robust_solve_affine_pivoted(
        [x["patch"] for x in l_fit], [raw_stu[x["uid"]] for x in l_fit], masks["lesson_student"],
        bg_bgr=[242.0, 238.0, 234.0], init_s=0.490, init_tx=7.11, init_ty=0.58, trim_frac=0.20,
    )
    mdx, mdy = _median_subpixel_bias(lesson_all, M_lesson, masks["lesson_student"], raw_stu, bg_bgr=[242.0, 238.0, 234.0])
    M_lesson[0, 2] = round(float(M_lesson[0, 2] + mdx), 3)
    M_lesson[1, 2] = round(float(M_lesson[1, 2] + mdy), 3)
    mdx2, mdy2 = _median_subpixel_bias(lesson_all, M_lesson, masks["lesson_student"], raw_stu, bg_bgr=[242.0, 238.0, 234.0])
    print(f"[calibrate] lesson: {decompose_affine(M_lesson)} med=({mdx2:+.3f}, {mdy2:+.3f})")

    # 2. Candidate grids (CN & JP_Global)
    cand_out: dict[str, Any] = {}
    for bkt, srvs in (("CN", ("CN",)), ("JP_Global", ("JP", "Global_en-us", "Global_zh-tw", "Global_ko-kr"))):
        view_profs: dict[str, dict[str, Any]] = {}
        for vname, sp in CAND_VIEW_SPECS.items():
            p0s = [
                fc.get((d / "page_000.png").relative_to(raw_root).as_posix())
                for srv in srvs for d in sorted((raw_root / srv / sp["ui"]).iterdir())
                if d.is_dir() and d.name.startswith(sp["prefix"]) and (d / "page_000.png").exists()
            ]
            view_profs[vname] = {
                "scrollable": True, "viewport_rect": sp["vp"], "col_x": CAND_COL_X, "slot_size": [96, 82],
                "row_y_ref": sp["ry"], "row_pitch": sp["pitch"], "row_pitch_exact": sp["pitch_exact"],
                "row_anchor": extract_row_anchor_multi(p0s, sp["vp"], CAND_COL_X, 96, sp["ry"], sp["pitch"]),
                "col_anchor_x": extract_col_anchor_x_multi(p0s, sp["vp"]),
            }
        cand_all = []
        loc_cache: dict[tuple[str, str], list] = {}
        for s in gt["qf_frr_slots"]:
            if server_bucket(s["server"]) != bkt or s.get("view_kind") not in ("default_named", "compact") or s.get("is_clipped") or s["gt_uid"] not in raw_stu:
                continue
            vname = f"{'qf' if s['ui'] == 'quick_formation' else 'frr'}_{'compact' if s['view_kind'] == 'compact' else 'default'}"
            rel = s["image_relpath"]
            fr = fc.get(rel)
            if (rel, vname) not in loc_cache:
                loc_cache[(rel, vname)] = locate_scrollable_slots(fr, view_profs[vname], is_multipage=True)[0]
            gcx, gcy = 0.5 * (s["bbox"][0] + s["bbox"][2]), 0.5 * (s["bbox"][1] + s["bbox"][3])
            best = min((sl for sl in loc_cache[(rel, vname)] if sl.status == "FULL"), key=lambda sl: abs(0.5 * (sl.bbox[0] + sl.bbox[2]) - gcx) + abs(0.5 * (sl.bbox[1] + sl.bbox[3]) - gcy), default=None)
            if best is None:
                continue
            x1, y1, x2, y2 = best.bbox
            crop = fr[y1:y2, x1:x2]
            if is_dimmed_student_card(crop):
                continue
            cand_all.append({"uid": s["gt_uid"], "server": s["server"], "vname": vname, "col": best.col_idx, "bbox": best.bbox, "frame": fr, "patch": crop})
        c_fit = _pick_stratified_unique(cand_all, lambda x: (x["server"], x["vname"], x["col"]), max_n=60)
        M_c, diag_c = robust_solve_affine_pivoted(
            [x["patch"] for x in c_fit], [raw_stu[x["uid"]] for x in c_fit], masks["qf_cand"],
            bg_bgr=[244.0, 240.0, 236.0], init_s=0.646, init_tx=7.8, init_ty=(-0.6 if bkt == "CN" else 1.7), trim_frac=0.20,
        )
        mdx, mdy = _median_subpixel_bias(cand_all, M_c, masks["qf_cand"], raw_stu, bg_bgr=[244.0, 240.0, 236.0])
        M_c[0, 2], M_c[1, 2] = round(float(M_c[0, 2] + mdx), 3), round(float(M_c[1, 2] + mdy), 3)
        mdx2, mdy2 = _median_subpixel_bias(cand_all, M_c, masks["qf_cand"], raw_stu, bg_bgr=[244.0, 240.0, 236.0])
        print(f"[calibrate] cand[{bkt}]: {decompose_affine(M_c)} med=({mdx2:+.3f}, {mdy2:+.3f})")
        cand_out[bkt] = {"M": M_c, "diag": diag_c, "view_profs": view_profs}

    # 3. Bottom bars (pooled 5-server real solves)
    bot_out: dict[str, Any] = {}
    for ui, bname, st_l, sp_l, init_s in (
        ("quick_formation", "qf_bottom", QF_BOT_STRIKER, QF_BOT_SPECIAL, 0.6475),
        ("final_restriction_rls", "frr_bottom", FRR_BOT_STRIKER, FRR_BOT_SPECIAL, 0.6139),
    ):
        smap = {sid: tuple(b) for sid, b in (*st_l, *sp_l)}
        all_b = []
        for s in gt["qf_frr_slots"]:
            if s["ui"] == ui and s.get("view_kind") == "bottom_slot" and s["gt_uid"] in raw_stu and s["slot_id"] in smap:
                x1, y1, x2, y2 = smap[s["slot_id"]]
                fr = fc.get(s["image_relpath"])
                all_b.append({"uid": s["gt_uid"], "server": s["server"], "slot_id": s["slot_id"], "bbox": (x1, y1, x2, y2), "frame": fr, "patch": fr[y1:y2, x1:x2]})
        b_fit = _pick_stratified_unique(all_b, lambda x: (x["server"], x["slot_id"]), max_n=60)
        M_b, diag_b = robust_solve_affine_pivoted(
            [x["patch"] for x in b_fit], [raw_stu[x["uid"]] for x in b_fit], masks[bname],
            bg_bgr=[244.0, 240.0, 236.0], init_s=init_s, init_tx=6.9, init_ty=0.0, trim_frac=0.15,
        )
        mdx2, mdy2 = _median_subpixel_bias(all_b, M_b, masks[bname], raw_stu, bg_bgr=[244.0, 240.0, 236.0])
        print(f"[calibrate] {bname}: {decompose_affine(M_b)} med=({mdx2:+.3f}, {mdy2:+.3f})")
        bot_out[bname] = {"M": M_b, "diag": diag_b, "striker": st_l, "special": sp_l}

    # 4. Crafting
    craft_vp, craft_ry = [694, 138, 1244, 545], [148, 294, 440]
    craft_p0s = [
        fc.get((d / "page_000.png").relative_to(raw_root).as_posix())
        for srv in ("CN", "JP", "Global_en-us") for d in sorted((raw_root / srv / "crafting").iterdir())
        if d.is_dir() and "phase2" in d.name and (d / "page_000.png").exists()
    ]
    craft_ra = extract_row_anchor_multi(craft_p0s, craft_vp, CRAFT_COL_X, 124, craft_ry, 146)
    craft_ca = extract_col_anchor_x_multi(craft_p0s, craft_vp)
    c_prof_tmp = {"scrollable": True, "viewport_rect": craft_vp, "col_x": CRAFT_COL_X, "slot_size": [124, 98], "row_y_ref": craft_ry, "row_pitch": 146, "row_pitch_exact": 146.12, "row_anchor": craft_ra, "col_anchor_x": craft_ca}
    craft_all, cloc = [], {}
    for s in gt["crafting_slots"]:
        uid = s["gt_uid"]
        if uid not in raw_item or s.get("is_clipped"):
            continue
        rel = s["image_relpath"]
        fr = fc.get(rel)
        if rel not in cloc:
            cloc[rel] = locate_scrollable_slots(fr, c_prof_tmp, is_multipage=("phase1" not in rel))[0]
        gcx, gcy = 0.5 * (s["bbox"][0] + s["bbox"][2]), 0.5 * (s["bbox"][1] + s["bbox"][3])
        best = min((sl for sl in cloc[rel] if sl.status == "FULL"), key=lambda sl: abs(0.5 * (sl.bbox[0] + sl.bbox[2]) - gcx) + abs(0.5 * (sl.bbox[1] + sl.bbox[3]) - gcy), default=None)
        if best is None:
            continue
        x1, y1, x2, y2 = best.bbox
        craft_all.append({"uid": uid, "server": s["server"], "tier": str(cat.material_by_uid[uid].get("rarity", "N")), "col": best.col_idx, "bbox": best.bbox, "frame": fr, "patch": fr[y1:y2, x1:x2]})
    cr_fit = _pick_stratified_unique(craft_all, lambda x: (x["tier"], x["col"], x["server"]), max_n=60)
    M_cr, diag_cr = robust_solve_affine_pivoted(
        [x["patch"] for x in cr_fit], [raw_item[x["uid"]] for x in cr_fit], masks["crafting"],
        backdrops_2d=[backdrops_2d[x["tier"]] for x in cr_fit], init_s=0.7314, init_tx=6.31, init_ty=6.88, trim_frac=0.10,
    )
    mdx, mdy = _median_subpixel_bias(craft_all, M_cr, masks["crafting"], raw_item, backdrops_by_tier=backdrops_2d)
    M_cr[0, 2], M_cr[1, 2] = round(float(M_cr[0, 2] + mdx), 3), round(float(M_cr[1, 2] + mdy), 3)
    mdx2, mdy2 = _median_subpixel_bias(craft_all, M_cr, masks["crafting"], raw_item, backdrops_by_tier=backdrops_2d)
    print(f"[calibrate] crafting: {decompose_affine(M_cr)} med=({mdx2:+.3f}, {mdy2:+.3f})")

    if not args.apply:
        print("[calibrate] Dry-run complete (pass --apply to write src/assets/icon_matcher/profiles/).")
        return 0

    def _patch_profile(path: Path, updates: dict[str, Any]) -> None:
        d = json.loads(path.read_text(encoding="utf-8"))
        d.update(updates)
        for stale in ("reuse_from", "calib_zncc_final", "calib_slots"):
            d.pop(stale, None)
        write_compact_json(path, d)

    _patch_profile(PROFILES_ROOT / "lesson_CN" / "profile_lesson_student.json", {"affine_matrix": M_lesson.tolist(), "affine_decomposed": decompose_affine(M_lesson), "em_diag": diag_lesson, "calib_zncc_mean": diag_lesson["trimmed_mean_zncc"]})
    _patch_profile(PROFILES_ROOT / "crafting_CN" / "profile_crafting.json", {"col_x": CRAFT_COL_X, "row_pitch_exact": 146.12, "affine_matrix": M_cr.tolist(), "affine_decomposed": decompose_affine(M_cr), "em_diag": diag_cr, "calib_zncc_mean": diag_cr["trimmed_mean_zncc"], "row_anchor": craft_ra, "col_anchor_x": craft_ca})
    for bkt in ("CN", "JP_Global"):
        co = cand_out[bkt]
        for udir, pref in ((f"student_qf_{bkt}", "qf"), (f"student_frr_{bkt}", "frr")):
            for kind in ("default", "compact"):
                vp = co["view_profs"][f"{pref}_{kind}"]
                _patch_profile(PROFILES_ROOT / udir / f"profile_{pref}_{kind}.json", {"col_x": vp["col_x"], "row_y_ref": vp["row_y_ref"], "row_pitch_exact": vp["row_pitch_exact"], "affine_matrix": co["M"].tolist(), "affine_decomposed": decompose_affine(co["M"]), "em_diag": co["diag"], "calib_zncc_mean": co["diag"]["trimmed_mean_zncc"], "row_anchor": vp["row_anchor"], "col_anchor_x": vp["col_anchor_x"]})
        for udir, bname in ((f"student_qf_{bkt}", "qf_bottom"), (f"student_frr_{bkt}", "frr_bottom")):
            bo = bot_out[bname]
            _patch_profile(PROFILES_ROOT / udir / f"profile_{bname}.json", {"striker_slots": [{"slot_id": sid, "bbox": b} for sid, b in bo["striker"]], "special_slots": [{"slot_id": sid, "bbox": b} for sid, b in bo["special"]], "affine_matrix": bo["M"].tolist(), "affine_decomposed": decompose_affine(bo["M"]), "em_diag": bo["diag"], "calib_zncc_mean": bo["diag"]["trimmed_mean_zncc"]})

    write_asset_manifest(assets_root=ASSETS_ROOT)
    print("[calibrate] Applied all 14 profiles and refreshed manifest.json.")
    return 0


def register_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("calibrate", help="Run offline zero-bias multi-sample calibration on 5-server GT.")
    p.add_argument("--dataset-dir", default=str(DEFAULT_DATASET_DIR), help="Path to multi_ui_v2 GT dataset.")
    p.add_argument("--apply", action="store_true", help="Write updated profiles into src/assets/icon_matcher/profiles/.")
    p.set_defaults(func=run_calibrate)
