"""Generalized 1D periodic row-anchor scroll locator for Unity ScrollRect grids.

Locates visible card slots in scrollable UI grids (Quick Formation, Final
Restriction Release, and Crafting) with sub-pixel-aligned periodic phase
estimation and multi-page thin-scrollbar protection.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np


@dataclass
class LocatedSlot:
    """Geometry and visibility metadata for one located grid slot."""

    slot_id: str
    row_idx: int
    col_idx: int
    bbox: tuple[int, int, int, int]
    visible_bbox: tuple[int, int, int, int]
    local_clip: tuple[int, int, int, int]
    visible_ratio: float
    status: str  # "FULL" | "CLIPPED" | "SKIPPED_CLIPPED"


def compute_viewport_1d_profile(
    frame: np.ndarray,
    viewport_rect: list[int] | tuple[int, int, int, int],
    col_x: list[int] | tuple[int, ...],
    slot_w: int,
) -> np.ndarray:
    """Extract ``(H_vp, 3)`` vertical structural profile ``[gray, |grad_y|, sat]``."""
    vx1, vy1, vx2, vy2 = viewport_rect
    h_img, w_img = frame.shape[:2]
    vy1_c, vy2_c = max(0, int(vy1)), min(h_img, int(vy2))
    vx1_c, vx2_c = max(0, int(vx1)), min(w_img, int(vx2))

    vp = frame[vy1_c:vy2_c, :]
    full_cols = [int(cx) for cx in col_x if cx >= vx1_c and (cx + slot_w) <= vx2_c]
    if not full_cols:
        full_cols = [max(vx1_c, min(vx2_c - slot_w, int(col_x[0])))]

    gray = cv2.cvtColor(vp, cv2.COLOR_BGR2GRAY).astype(np.float32)
    hsv = cv2.cvtColor(vp, cv2.COLOR_BGR2HSV).astype(np.float32)
    sat = hsv[:, :, 1]
    grad_y = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))

    h_vp = vp.shape[0]
    acc_g = np.zeros(h_vp, dtype=np.float32)
    acc_dy = np.zeros(h_vp, dtype=np.float32)
    acc_s = np.zeros(h_vp, dtype=np.float32)
    for cx in full_cols:
        acc_g += gray[:, cx:cx + slot_w].mean(axis=1)
        acc_dy += grad_y[:, cx:cx + slot_w].mean(axis=1)
        acc_s += sat[:, cx:cx + slot_w].mean(axis=1)
    n = float(len(full_cols))
    return np.stack([acc_g / n, acc_dy / n, acc_s / n], axis=1)


def estimate_y_offset_detailed(frame: np.ndarray, profile: dict[str, Any]) -> dict[str, Any]:
    """Estimate periodic row phase ``y_offset = vy1 + best_phi`` with sharpness stats."""
    t0 = time.perf_counter()
    _, vy1, _, _ = profile["viewport_rect"]
    slot_w = int(profile["slot_size"][0])
    row_pitch = int(profile["row_pitch"])
    anchor = np.asarray(profile["row_anchor"], dtype=np.float32)

    prof = compute_viewport_1d_profile(frame, profile["viewport_rect"], profile["col_x"], slot_w)
    h_vp = prof.shape[0]

    obs_norm = np.empty_like(prof)
    for c in range(3):
        v = prof[:, c] - prof[:, c].mean()
        nrm = float(np.linalg.norm(v))
        obs_norm[:, c] = v / max(nrm, 1e-6)

    ys = np.arange(h_vp, dtype=np.int32)
    weights = (0.45, 0.35, 0.20)
    phis = np.arange(row_pitch, dtype=np.int32)[:, None]
    idx = (ys[None, :] - phis) % row_pitch
    total_scores = np.zeros(row_pitch, dtype=np.float32)

    for c, w in enumerate(weights):
        tiled = anchor[idx, c]
        tiled = tiled - tiled.mean(axis=1, keepdims=True)
        norms = np.linalg.norm(tiled, axis=1, keepdims=True)
        tiled = tiled / np.maximum(norms, 1e-6)
        total_scores += w * (tiled @ obs_norm[:, c])

    best_phi = int(np.argmax(total_scores))
    best_score = float(total_scores[best_phi])

    excl_radius = max(10, row_pitch // 10)
    circ_dist = np.minimum(
        np.abs(np.arange(row_pitch) - best_phi),
        row_pitch - np.abs(np.arange(row_pitch) - best_phi),
    )
    other_mask = circ_dist > excl_radius
    if np.any(other_mask):
        other_scores = np.where(other_mask, total_scores, -2.0)
        second_phi = int(np.argmax(other_scores))
        second_score = float(total_scores[second_phi])
    else:
        second_phi = (best_phi + row_pitch // 2) % row_pitch
        second_score = float(total_scores[second_phi])

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "y_offset": int(vy1 + best_phi),
        "phase": int(best_phi),
        "anchor_corr": round(best_score, 4),
        "second_peak_phi": int(second_phi),
        "second_peak_corr": round(second_score, 4),
        "peak_sharpness": round(best_score - second_score, 4),
        "locate_ms": round(elapsed_ms, 3),
    }


def make_effective_mask(base_mask: np.ndarray, local_clip: tuple[int, int, int, int]) -> np.ndarray:
    """Intersect static card mask with dynamic viewport-visible region."""
    lx1, ly1, lx2, ly2 = local_clip
    eff = np.zeros_like(base_mask)
    if lx2 > lx1 and ly2 > ly1:
        eff[ly1:ly2, lx1:lx2] = base_mask[ly1:ly2, lx1:lx2]
    return eff


def estimate_x_shift(
    frame: np.ndarray,
    profile: dict[str, Any],
    is_multipage: bool = False,
) -> int:
    """Detect Unity ScrollRect horizontal centering shift (+7 px when scrollbar hides).

    When ``is_multipage=True`` (or the profile itself sets ``is_multipage``), a
    scrollbar is always present even if its thumb is thinner than 5% of the track
    height, so 0 is returned immediately.
    """
    if is_multipage or profile.get("is_multipage", False) or (not profile.get("scrollable", True)):
        return 0
    _, vy1, vx2, vy2 = profile["viewport_rect"]
    h_img, w_img = frame.shape[:2]
    y1c, y2c = max(0, int(vy1) + 6), min(h_img, int(vy2) - 6)
    x1c, x2c = max(0, int(vx2) - 2), min(w_img, int(vx2) + 12)
    if y2c <= y1c or x2c <= x1c:
        return 0
    sb = cv2.cvtColor(frame[y1c:y2c, x1c:x2c], cv2.COLOR_BGR2GRAY)
    sb_p05 = float(np.percentile(sb, 5))
    sb_p01 = float(np.percentile(sb, 1))
    if sb_p05 < 192.0 or sb_p01 < 172.0:
        return 0

    col0 = int(profile["col_x"][0])
    ry0 = int(profile["row_y_ref"][0])
    sh = int(profile["slot_size"][1])
    s_y1, s_y2 = max(0, ry0 + 12), min(h_img, ry0 + sh - 12)
    m0 = float(cv2.cvtColor(frame[s_y1:s_y2, max(0, col0 - 2):min(w_img, col0 + 3)], cv2.COLOR_BGR2GRAY).mean())
    m7 = float(cv2.cvtColor(frame[s_y1:s_y2, max(0, col0 + 5):min(w_img, col0 + 10)], cv2.COLOR_BGR2GRAY).mean())
    return 7 if ((m7 - m0) > 10.0 and m0 < 222.0) else 0


def locate_scrollable_slots(
    frame: np.ndarray,
    profile: dict[str, Any],
    min_visible_full: float = 0.90,
    min_visible_clipped: float = 0.50,
    override_y_offset: int | None = None,
    is_multipage: bool = False,
) -> tuple[list[LocatedSlot], dict[str, Any]]:
    """Locate all visible slots in a scrollable grid using 1D periodic row_anchor."""
    h_img, w_img = frame.shape[:2]
    vx1, vy1, vx2, vy2 = profile["viewport_rect"]
    vx1, vy1 = max(0, int(vx1)), max(0, int(vy1))
    vx2, vy2 = min(w_img, int(vx2)), min(h_img, int(vy2))
    slot_w, slot_h = int(profile["slot_size"][0]), int(profile["slot_size"][1])
    row_pitch = int(profile["row_pitch"])
    row_pitch_exact = float(profile.get("row_pitch_exact", row_pitch))
    x_shift = estimate_x_shift(frame, profile, is_multipage=is_multipage)
    col_x = [int(c) + x_shift for c in profile["col_x"]]
    vx2_eff = min(w_img, vx2 + x_shift)

    if override_y_offset is None:
        loc_info = estimate_y_offset_detailed(frame, profile)
        y_offset = int(loc_info["y_offset"])
    else:
        y_offset = int(override_y_offset)
        loc_info = {
            "y_offset": y_offset,
            "phase": (y_offset - vy1) % row_pitch,
            "anchor_corr": 1.0,
            "locate_ms": 0.0,
        }
    loc_info["x_shift"] = int(x_shift)
    loc_info["is_multipage"] = bool(is_multipage or profile.get("is_multipage", False))

    first_r = int(np.floor((vy1 - slot_h - y_offset) / row_pitch))
    last_r = int(np.ceil((vy2 - y_offset) / row_pitch))

    slots: list[LocatedSlot] = []
    out_row = 0
    for r in range(first_r, last_r + 1):
        ry = int(round(y_offset + r * row_pitch_exact))
        if (ry + slot_h) <= vy1 or ry >= vy2:
            continue
        row_has_any = False
        for c_idx, cx in enumerate(col_x):
            bx1, by1, bx2, by2 = cx, ry, cx + slot_w, ry + slot_h
            ix1, iy1 = max(bx1, vx1), max(by1, vy1)
            ix2, iy2 = min(bx2, vx2_eff), min(by2, vy2)
            vis_w, vis_h = max(0, ix2 - ix1), max(0, iy2 - iy1)
            vis_ratio = (vis_w * vis_h) / float(slot_w * slot_h)
            if vis_ratio <= 0.01:
                continue
            row_has_any = True
            local_clip = (ix1 - bx1, iy1 - by1, ix2 - bx1, iy2 - by1)
            if vis_ratio >= min_visible_full:
                st = "FULL"
            elif vis_ratio >= min_visible_clipped:
                st = "CLIPPED"
            else:
                st = "SKIPPED_CLIPPED"
            slots.append(
                LocatedSlot(
                    slot_id=f"R{out_row}C{c_idx}",
                    row_idx=out_row,
                    col_idx=c_idx,
                    bbox=(bx1, by1, bx2, by2),
                    visible_bbox=(ix1, iy1, ix2, iy2),
                    local_clip=local_clip,
                    visible_ratio=round(vis_ratio, 4),
                    status=st,
                )
            )
        if row_has_any:
            out_row += 1
    return slots, loc_info
