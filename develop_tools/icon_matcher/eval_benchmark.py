"""Offline 5-server GT regression, zero-bias gate, batch equivalence, and latency benchmark."""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.matcher.catalog import ASSETS_ROOT, MatcherBank, server_bucket
from core.matcher.crafting_matcher import CREATE_BAR_POSSIBLE_X, CREATE_BAR_TO_SLOT_DY, match_crafting_slot_at_bar
from core.matcher.engine import composite_bgr, imread_unicode, is_dimmed_student_card
from core.matcher.lesson_matcher import LESSON_ROOM_SLOT_BBOXES
from core.matcher.scroll_locator import locate_scrollable_slots
from develop_tools.icon_matcher.common import DEFAULT_DATASET_DIR, DEFAULT_HF_REPO, FrameCache, REPO_ROOT


def _build_native_tpl_bank(matcher) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    sw, sh, aff = matcher.slot_w, matcher.slot_h, matcher.affine
    for i, entry in enumerate(matcher.gallery):
        uid = entry["uid"]
        r = matcher.rarities[i]
        bd2d = matcher.backdrop_2d_by_tier.get(r)
        raw = imread_unicode(ASSETS_ROOT / str(entry.get("relpath") or entry.get("asset_relpath")), cv2.IMREAD_UNCHANGED)
        if bd2d is not None and raw.ndim == 3 and raw.shape[2] == 4:
            w_rgba = cv2.warpAffine(raw, aff, (sw, sh), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
            a = w_rgba[:, :, 3:4].astype(np.float32) / 255.0
            w_full = np.clip(w_rgba[:, :, :3].astype(np.float32) * a + bd2d.astype(np.float32) * (1.0 - a), 0, 255).astype(np.uint8)
        else:
            w_full = cv2.warpAffine(composite_bgr(raw, matcher.bg_bgr_by_tier.get(r, matcher.default_bg_bgr)), aff, (sw, sh), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
        out[uid] = w_full
    return out


def _subpixel_shift(frame: np.ndarray, bbox: tuple[int, int, int, int], tpl_u8: np.ndarray, mask_bool: np.ndarray, pad: int = 6) -> tuple[int, int, float, float]:
    x1, y1, _, _ = bbox
    sh, sw = tpl_u8.shape[:2]
    h_img, w_img = frame.shape[:2]
    rx1, ry1, rx2, ry2 = x1 - pad, y1 - pad, x1 + sw + pad, y1 + sh + pad
    crop = frame[max(0, ry1):min(h_img, ry2), max(0, rx1):min(w_img, rx2)]
    pl, pt, pr, pb = max(0, -rx1), max(0, -ry1), max(0, rx2 - w_img), max(0, ry2 - h_img)
    if pl or pt or pr or pb:
        crop = cv2.copyMakeBorder(crop, pt, pb, pl, pr, cv2.BORDER_REPLICATE)
    flat = np.flatnonzero(mask_bool.ravel())
    tv = tpl_u8.reshape(-1, 3)[flat].reshape(-1).astype(np.float32)
    tv -= tv.mean()
    tv /= max(float(np.linalg.norm(tv)), 1e-6)
    grid = np.empty((2 * pad + 1, 2 * pad + 1), dtype=np.float32)
    for iy, dy in enumerate(range(-pad, pad + 1)):
        for ix, dx in enumerate(range(-pad, pad + 1)):
            q = crop[pad + dy:pad + dy + sh, pad + dx:pad + dx + sw].reshape(-1, 3)[flat].reshape(-1).astype(np.float32)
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
    return bx - pad, by - pad, sdx, sdy


def run_eval(args: argparse.Namespace) -> int:
    dataset_dir = Path(args.dataset_dir).resolve()
    raw_root = dataset_dir / "raw"
    gt = json.loads((dataset_dir / "gt_frozen" / "gt_labels.json").read_text(encoding="utf-8"))
    if args.debug_dir:
        ddir = Path(args.debug_dir).resolve()
        if REPO_ROOT in ddir.parents or ddir == REPO_ROOT:
            print("[eval] ERROR: --debug-dir must point outside the git repository.")
            return 2
        ddir.mkdir(parents=True, exist_ok=True)

    fc = FrameCache(raw_root)
    mb = MatcherBank(ASSETS_ROOT)
    cat = mb.catalog

    m_lesson = mb.get_student_matcher("lesson_student", "CN")
    m_craft = mb.get_crafting_matcher()

    stats = defaultdict(lambda: {"n": 0, "top1": 0, "match": 0, "far": 0, "unk": 0, "s2": 0, "exp": 0, "bdiff": 0})
    expanded_examples: list[str] = []
    shift_records: dict[str, list[tuple[float, float]]] = defaultdict(list)

    tpl_banks: dict[str, dict[str, np.ndarray]] = {}
    if not args.skip_zero_bias:
        tpl_banks["lesson"] = _build_native_tpl_bank(m_lesson)
        tpl_banks["crafting"] = _build_native_tpl_bank(m_craft)
        for bkt in ("CN", "JP_Global"):
            tpl_banks[f"cand_{bkt}"] = _build_native_tpl_bank(mb.get_student_matcher("qf_cand", bkt))
            tpl_banks[f"qfb_{bkt}"] = _build_native_tpl_bank(mb.get_student_matcher("qf_bottom", bkt))
            tpl_banks[f"frrb_{bkt}"] = _build_native_tpl_bank(mb.get_student_matcher("frr_bottom", bkt))

    def _record(tag: str, res, gt_uid: str, is_stu: bool, single_res=None, extra_desc: str = "") -> None:
        st = stats[tag]
        st["n"] += 1
        if res.sobel_triggered:
            st["s2"] += 1
        if res.expanded_window:
            st["exp"] += 1
            if len(expanded_examples) < 12:
                expanded_examples.append(f"  {tag:16s} {extra_desc} gt={gt_uid} -> pred={res.pred_uid} s1={res.score1:.4f} m={res.margin:.4f} d=({res.best_dx},{res.best_dy})")
        gt_c = cat.canonical_student_uid(gt_uid) if is_stu else cat.item_aliases.get(gt_uid, gt_uid)
        t1_c = (cat.canonical_student_uid(res.top1_uid) if is_stu else cat.item_aliases.get(res.top1_uid, res.top1_uid)) if res.top1_uid else None
        pr_c = (cat.canonical_student_uid(res.pred_uid) if is_stu else cat.item_aliases.get(res.pred_uid, res.pred_uid)) if res.pred_uid else None
        if t1_c == gt_c:
            st["top1"] += 1
        if res.status == "MATCH":
            if pr_c == gt_c:
                st["match"] += 1
            else:
                st["far"] += 1
        else:
            st["unk"] += 1
        if single_res is not None:
            sp_c = (cat.canonical_student_uid(single_res.pred_uid) if is_stu else cat.item_aliases.get(single_res.pred_uid, single_res.pred_uid)) if single_res.pred_uid else None
            if sp_c != pr_c:
                st["bdiff"] += 1

    # 1. Lesson (grouped per frame so batching runs identically to production)
    by_frame_lesson: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in gt["lesson_student_slots"]:
        if s.get("variant") == "all_locations" and s["gt_uid"] in cat.student_by_uid:
            by_frame_lesson[s["image_relpath"]].append(s)
    lesson_lat_ms: list[float] = []
    for rel, items in by_frame_lesson.items():
        fr = fc.get(rel)
        bboxes = [LESSON_ROOM_SLOT_BBOXES[int(s["slot_id"][2])][int(s["slot_id"][4])] for s in items]
        t0 = time.perf_counter()
        bres = m_lesson.match_slots_batch(fr, bboxes)
        lesson_lat_ms.append((time.perf_counter() - t0) * 1000.0)
        sres_list = [m_lesson.match_slot(fr, bb) for bb in bboxes] if args.check_batch_equiv else [None] * len(bboxes)
        for s, bb, br, sr in zip(items, bboxes, bres, sres_list):
            _record("lesson", br, s["gt_uid"], True, sr, f"{s['server']} {s['slot_id']}")
            if not args.skip_zero_bias:
                _, _, sdx, sdy = _subpixel_shift(fr, bb, tpl_banks["lesson"][s["gt_uid"]], m_lesson.native_mask)
                shift_records["lesson"].append((sdx, sdy))

    # 2. Candidate grids (grouped per frame + squad_type)
    by_frame_cand: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for s in gt["qf_frr_slots"]:
        vk = s.get("view_kind")
        if vk in ("default_named", "compact") and not s.get("is_clipped") and s["gt_uid"] in cat.student_by_uid:
            bkt = server_bucket(s["server"])
            mode = "qf" if s["ui"] == "quick_formation" else "frr"
            by_frame_cand[(s["image_relpath"], bkt, f"{mode}_{'compact' if vk == 'compact' else 'default'}", str(s.get("squad_type") or ""))].append(s)
    cand_lat_ms: list[float] = []
    for (rel, bkt, pname, sq), items in by_frame_cand.items():
        fr = fc.get(rel)
        prof = mb.get_profile(pname, bkt)
        located, _ = locate_scrollable_slots(fr, prof, is_multipage=True)
        matched_pairs = []
        for s in items:
            gcx, gcy = 0.5 * (s["bbox"][0] + s["bbox"][2]), 0.5 * (s["bbox"][1] + s["bbox"][3])
            best = min((sl for sl in located if sl.status == "FULL"), key=lambda sl: abs(0.5 * (sl.bbox[0] + sl.bbox[2]) - gcx) + abs(0.5 * (sl.bbox[1] + sl.bbox[3]) - gcy), default=None)
            if best is None or (abs(0.5 * (best.bbox[0] + best.bbox[2]) - gcx) + abs(0.5 * (best.bbox[1] + best.bbox[3]) - gcy)) > 25:
                continue
            x1, y1, x2, y2 = best.bbox
            if is_dimmed_student_card(fr[y1:y2, x1:x2]):
                continue
            matched_pairs.append((s, best.bbox))
        if not matched_pairs:
            continue
        m_c = mb.get_student_matcher("qf_cand", bkt)
        pool = mb.get_squad_pool(m_c, sq or None)
        bboxes = [bb for _, bb in matched_pairs]
        t0 = time.perf_counter()
        bres = m_c.match_slots_batch(fr, bboxes, pool_indices=pool, pool_key=sq or None)
        cand_lat_ms.append((time.perf_counter() - t0) * 1000.0)
        sres_list = [m_c.match_slot(fr, bb, pool_indices=pool, pool_key=sq or None) for bb in bboxes] if args.check_batch_equiv else [None] * len(bboxes)
        for (s, bb), br, sr in zip(matched_pairs, bres, sres_list):
            _record(f"cand_{bkt}", br, s["gt_uid"], True, sr, f"{s['server']} {pname} {s['slot_id']}")
            if not args.skip_zero_bias:
                _, _, sdx, sdy = _subpixel_shift(fr, bb, tpl_banks[f"cand_{bkt}"][s["gt_uid"]], m_c.native_mask)
                shift_records[f"cand_{bkt}"].append((sdx, sdy))

    # 3. Bottom bars (QF 4+2 and FRR 6+4)
    by_frame_bot: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for s in gt["qf_frr_slots"]:
        if s.get("view_kind") == "bottom_slot" and s["gt_uid"] in cat.student_by_uid:
            bkt = server_bucket(s["server"])
            kind = "qf_bottom" if s["ui"] == "quick_formation" else "frr_bottom"
            sq = "Main" if s["slot_id"].startswith("F") else "Support"
            by_frame_bot[(s["image_relpath"], bkt, kind, sq)].append(s)
    bot_lat_ms: list[float] = []
    for (rel, bkt, kind, sq), items in by_frame_bot.items():
        fr = fc.get(rel)
        m_b = mb.get_student_matcher(kind, bkt)
        smap = {e["slot_id"]: tuple(e["bbox"]) for e in (*m_b.profile["striker_slots"], *m_b.profile["special_slots"])}
        pairs = [(s, smap[s["slot_id"]]) for s in items if s["slot_id"] in smap]
        if not pairs:
            continue
        pool = mb.get_squad_pool(m_b, sq)
        bboxes = [bb for _, bb in pairs]
        t0 = time.perf_counter()
        bres = m_b.match_slots_batch(fr, bboxes, pool_indices=pool, pool_key=sq)
        bot_lat_ms.append((time.perf_counter() - t0) * 1000.0)
        sres_list = [m_b.match_slot(fr, bb, pool_indices=pool, pool_key=sq) for bb in bboxes] if args.check_batch_equiv else [None] * len(bboxes)
        tb_key = f"{'qfb' if kind == 'qf_bottom' else 'frrb'}_{bkt}"
        for (s, bb), br, sr in zip(pairs, bres, sres_list):
            _record(f"{kind}_{bkt}", br, s["gt_uid"], True, sr, f"{s['server']} {s['slot_id']}")
            if not args.skip_zero_bias:
                _, _, sdx, sdy = _subpixel_shift(fr, bb, tpl_banks[tb_key][s["gt_uid"]], m_b.native_mask)
                shift_records[f"{kind}_{bkt}"].append((sdx, sdy))

    # 4. Crafting (grouped per frame)
    by_frame_craft: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in gt["crafting_slots"]:
        if s["gt_uid"] in cat.material_by_uid and not s.get("is_clipped"):
            by_frame_craft[s["image_relpath"]].append(s)
    craft_lat_ms: list[float] = []
    for rel, items in by_frame_craft.items():
        fr = fc.get(rel)
        located, _ = locate_scrollable_slots(fr, m_craft.profile, is_multipage=("phase1" not in rel))
        pairs = []
        for s in items:
            gcx, gcy = 0.5 * (s["bbox"][0] + s["bbox"][2]), 0.5 * (s["bbox"][1] + s["bbox"][3])
            best = min((sl for sl in located if sl.status == "FULL"), key=lambda sl: abs(0.5 * (sl.bbox[0] + sl.bbox[2]) - gcx) + abs(0.5 * (sl.bbox[1] + sl.bbox[3]) - gcy), default=None)
            if best is not None and (abs(0.5 * (best.bbox[0] + best.bbox[2]) - gcx) + abs(0.5 * (best.bbox[1] + best.bbox[3]) - gcy)) <= 25:
                pairs.append((s, best.bbox))
        if not pairs:
            continue
        bboxes = [bb for _, bb in pairs]
        t0 = time.perf_counter()
        bres = m_craft.match_slots_batch(fr, bboxes)
        craft_lat_ms.append((time.perf_counter() - t0) * 1000.0)
        sres_list = [m_craft.match_slot(fr, bb) for bb in bboxes] if args.check_batch_equiv else [None] * len(bboxes)
        for (s, bb), br, sr in zip(pairs, bres, sres_list):
            _record("crafting", br, s["gt_uid"], False, sr, f"{s['server']} {s['slot_id']}")
            if not args.skip_zero_bias:
                _, _, sdx, sdy = _subpixel_shift(fr, bb, tpl_banks["crafting"][s["gt_uid"]], m_craft.native_mask)
                shift_records["crafting"].append((sdx, sdy))

    # 5. Open-Set Lesson R0 OOG & Bar-aligned crafting smoke
    oog_far = sum(
        1 for s in gt.get("openset_r0_slots", [])
        if m_craft.match_slot(fc.get(s["image_relpath"]), tuple(s["bbox"])).status == "MATCH"
    )
    oog_n = len(gt.get("openset_r0_slots", []))

    bar_ok = bar_n = 0
    for s in gt["crafting_slots"]:
        uid = s["gt_uid"]
        if uid not in cat.material_by_uid or s.get("is_clipped"):
            continue
        c_idx = int(s["slot_id"][-1])
        lkey, r = match_crafting_slot_at_bar(
            fc.get(s["image_relpath"]), CREATE_BAR_POSSIBLE_X[c_idx], s["bbox"][1] - CREATE_BAR_TO_SLOT_DY,
            is_multipage=("phase1" not in s["image_relpath"]), bank=mb,
        )
        bar_n += 1
        if r.status == "MATCH" and r.pred_uid == uid and lkey == cat.to_legacy_crafting_key(uid):
            bar_ok += 1
        if bar_n >= 200:
            break

    print("=== 5-SERVER PRODUCTION REGRESSION SUMMARY ===")
    tot = defaultdict(int)
    for k in sorted(stats.keys()):
        st = stats[k]
        for fk in ("n", "top1", "match", "far", "unk", "s2", "exp", "bdiff"):
            tot[fk] += st[fk]
        print(
            f"  {k:20s}: N={st['n']:4d} | Top1={st['top1']}/{st['n']} ({100*st['top1']/st['n']:.2f}%) "
            f"| Match={st['match']}/{st['n']} ({100*st['match']/st['n']:.2f}%) "
            f"| FAR={st['far']} | S2={st['s2']:3d} ({100*st['s2']/st['n']:4.1f}%) "
            f"| Exp6px={st['exp']:2d} | BatchDiff={st['bdiff']}"
        )
    print(
        f"  {'TOTAL':20s}: N={tot['n']:4d} | Top1={tot['top1']}/{tot['n']} ({100*tot['top1']/tot['n']:.2f}%) "
        f"| Match={tot['match']}/{tot['n']} ({100*tot['match']/tot['n']:.2f}%) "
        f"| FAR={tot['far']} | S2={tot['s2']:4d} | Exp6px={tot['exp']} | BatchDiff={tot['bdiff']}"
    )
    print(f"  Open-Set OOG (Lesson R0): FAR={oog_far}/{oog_n} | Bar-aligned crafting: {bar_ok}/{bar_n}")

    if expanded_examples:
        print("\n=== WALL-HIT +-6PX EXPANSION SAMPLES ===")
        for line in expanded_examples:
            print(line)

    zero_bias_ok = True
    if not args.skip_zero_bias:
        print("\n=== ZERO-BIAS GATE (|median(dx, dy)| <= 0.30 px) ===")
        for k in sorted(shift_records.keys()):
            arr = np.asarray(shift_records[k], dtype=np.float64)
            mx, my = float(np.median(arr[:, 0])), float(np.median(arr[:, 1]))
            ok = abs(mx) <= 0.30 and abs(my) <= 0.30
            zero_bias_ok = zero_bias_ok and ok
            print(f"  {k:20s}: N={len(arr):4d} | med_sub=({mx:+.3f}, {my:+.3f}) [{'PASS' if ok else 'FAIL'}]")

    if args.benchmark_latency:
        print("\n=== BATCHED PER-FRAME LATENCY (ms, median / mean) ===")
        for lbl, vals in (
            ("Lesson (all rooms)", lesson_lat_ms),
            ("Cand (QF/FRR frame)", cand_lat_ms),
            ("Bottom (per squad)", bot_lat_ms),
            ("Crafting (per frame)", craft_lat_ms),
        ):
            if vals:
                print(f"  {lbl:22s}: med={np.median(vals):5.2f} ms | mean={np.mean(vals):5.2f} ms (frames={len(vals)})")

    holdout_ok = True
    holdout_dir = Path(args.holdout_lesson).resolve() if args.holdout_lesson else (DEFAULT_HF_REPO / "ui_benchmark" / "lesson_holdout_20261219")
    holdout_ref_file = holdout_dir / "eval_reference" / "holdout_slots.json"
    if not args.skip_holdout and holdout_ref_file.is_file():
        href = json.loads(holdout_ref_file.read_text(encoding="utf-8"))
        h_fc = FrameCache(holdout_dir / "raw")
        h_by_frame: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for s in href.get("lesson_all_locations_slots", []):
            h_by_frame[s["image_relpath"]].append(s)
        h_avail_n = h_avail_m = h_avail_far = h_done_n = h_done_m = h_done_far = h_bdiff = h_exp = 0
        h_lat: list[float] = []
        h_shifts: list[tuple[float, float]] = []
        h_gl_preds: dict[tuple[str, int, int, int], str | None] = {}
        for rel, items in sorted(h_by_frame.items()):
            fr = h_fc.get(rel)
            bboxes = [LESSON_ROOM_SLOT_BBOXES[int(s["room_id"])][int(s["pos_in_room"])] for s in items]
            t0 = time.perf_counter()
            bres = m_lesson.match_slots_batch(fr, bboxes)
            h_lat.append((time.perf_counter() - t0) * 1000.0)
            sres = [m_lesson.match_slot(fr, bb) for bb in bboxes] if args.check_batch_equiv else [None] * len(bboxes)
            for s, bb, br, sr in zip(items, bboxes, bres, sres):
                gt_c = cat.canonical_student_uid(s["gt_uid"])
                pr_c = cat.canonical_student_uid(br.pred_uid) if br.pred_uid else None
                if br.expanded_window:
                    h_exp += 1
                if sr is not None:
                    sp_c = cat.canonical_student_uid(sr.pred_uid) if sr.pred_uid else None
                    if sp_c != pr_c:
                        h_bdiff += 1
                if s["server"].startswith("Global_"):
                    h_gl_preds[(s["server"], int(s["region_index"]), int(s["room_id"]), int(s["pos_in_room"]))] = pr_c
                is_av = s.get("room_status") == "available"
                if is_av:
                    h_avail_n += 1
                    if br.status == "MATCH":
                        if pr_c == gt_c:
                            h_avail_m += 1
                        else:
                            h_avail_far += 1
                    if not args.skip_zero_bias and s["gt_uid"] in tpl_banks["lesson"]:
                        _, _, sdx, sdy = _subpixel_shift(fr, bb, tpl_banks["lesson"][s["gt_uid"]], m_lesson.native_mask)
                        h_shifts.append((sdx, sdy))
                else:
                    h_done_n += 1
                    if br.status == "MATCH":
                        if pr_c == gt_c:
                            h_done_m += 1
                        else:
                            h_done_far += 1
        h_oog_n = len(href.get("openset_r0_slots", []))
        h_oog_far = sum(
            1 for s in href.get("openset_r0_slots", [])
            if m_craft.match_slot(h_fc.get(s["image_relpath"]), tuple(s["bbox"])).status == "MATCH"
        )
        gl_keys = sorted({(k[1], k[2], k[3]) for k in h_gl_preds})
        gl_ok = sum(
            1 for reg, rm, pos in gl_keys
            if len({h_gl_preds[(srv, reg, rm, pos)] for srv in ("Global_en-us", "Global_zh-tw", "Global_ko-kr") if (srv, reg, rm, pos) in h_gl_preds}) == 1
        )
        h_zb_ok = True
        h_zb_str = "skipped"
        if h_shifts:
            h_arr = np.asarray(h_shifts, dtype=np.float64)
            h_mx, h_my = float(np.median(h_arr[:, 0])), float(np.median(h_arr[:, 1]))
            h_zb_ok = abs(h_mx) <= 0.30 and abs(h_my) <= 0.30
            h_zb_str = f"({h_mx:+.3f}, {h_my:+.3f}) [{'PASS' if h_zb_ok else 'FAIL'}]"
        print("\n=== UNSEEN LESSON HOLDOUT WAVE (2026-12-19, 89 PNGs) ===")
        print(
            f"  Available rooms : {h_avail_m}/{h_avail_n} MATCH ({100*h_avail_m/max(h_avail_n,1):.2f}%) "
            f"| FAR={h_avail_far} | Done(dark)={h_done_m}/{h_done_n} (FAR={h_done_far})"
        )
        print(
            f"  Global 3-lang   : {gl_ok}/{len(gl_keys)} | Open-Set R0 FAR={h_oog_far}/{h_oog_n} "
            f"| Exp6px={h_exp} | BatchDiff={h_bdiff} | med_sub={h_zb_str}"
        )
        if args.benchmark_latency and h_lat:
            print(f"  Holdout latency : med={np.median(h_lat):5.2f} ms | mean={np.mean(h_lat):5.2f} ms (frames={len(h_lat)})")
        holdout_ok = (h_avail_m == h_avail_n) and (h_avail_far == 0) and (h_done_far == 0) and (h_oog_far == 0) and (h_bdiff == 0) and (gl_ok == len(gl_keys)) and h_zb_ok

    passed = (tot["top1"] == tot["n"]) and (tot["far"] == 0) and (oog_far == 0) and (tot["bdiff"] == 0) and zero_bias_ok and holdout_ok
    print(f"\n[eval] OVERALL GATE: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


def register_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("eval", help="Run 5-server GT regression, zero-bias gate, batch equivalence, and latency benchmark.")
    p.add_argument("--dataset-dir", default=str(DEFAULT_DATASET_DIR), help="Path to multi_ui_v2 GT dataset.")
    p.add_argument("--holdout-lesson", default=None, help="Optional path to lesson_holdout_20261219 dataset.")
    p.add_argument("--skip-holdout", action="store_true", help="Skip unseen Lesson holdout wave evaluation.")
    p.add_argument("--check-batch-equiv", action="store_true", help="Compare match_slots_batch() against per-slot match_slot().")
    p.add_argument("--benchmark-latency", action="store_true", help="Print per-frame batched latency statistics.")
    p.add_argument("--skip-zero-bias", action="store_true", help="Skip native-res subpixel shift scan for faster accuracy-only runs.")
    p.add_argument("--debug-dir", default=None, help="Optional directory OUTSIDE the repo for local debug reports.")
    p.set_defaults(func=run_eval)
