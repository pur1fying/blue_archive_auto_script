"""Two-stage coarse-to-fine batched Masked ZNCC icon matching engine.

Pure OpenCV + NumPy (zero ``gui.*`` imports, zero network I/O):
  - Stage 0 (optional, crafting): pure-backdrop HSV rarity tier pruning.
  - Stage 1A: batched 9-point probe ``{-2, 0, +2}^2`` with 4-phase 2:1
    downsampling and L2-cache-friendly in-place row normalization.
  - Stage 1B: full ``+-pad`` (49-shift) refinement only for non-fast-pass slots,
    plus zero-recompute Top-2 tier fallback when single-tier ``bgr_s1 < 0.72``.
  - Stage 1C: conditional wall-hit directional expansion up to ``+-expand_pad``
    (default ``6 px``) when ``max(|dx|, |dy|) == pad`` and score/margin is low.
  - Stage 2: margin/score-gated Sobel fusion (0.60 BGR + 0.40 Sobel) with
    Foreground-Alpha Focus and Pairwise/Top-K Discriminative Focus.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from core.geometry.parallelogram import Parallelogram
from core.image import check_geometry_pixels

RARITY_TIERS = ("N", "R", "SR", "SSR")
DIMMED_PIXEL_THRESHOLD = 140
DIMMED_MAX_BRIGHT_PIXELS = 50


def imread_unicode(path: Path | str, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray:
    """Read an image file via numpy buffer so non-ASCII Windows paths always succeed."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Missing image asset: {p}")
    img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), flags)
    if img is None:
        raise ValueError(f"Failed to decode image asset: {p}")
    return img


def composite_bgr(
    raw: np.ndarray,
    bg_bgr: list[float] | tuple[float, float, float] | np.ndarray | None = None,
) -> np.ndarray:
    """Alpha-composite an RGBA/BGRA asset over a constant or 2D BGR backdrop."""
    if raw.ndim == 3 and raw.shape[2] == 4:
        alpha = raw[:, :, 3:4].astype(np.float32) / 255.0
        bg_arr = np.asarray([244.0, 240.0, 236.0] if bg_bgr is None else bg_bgr, dtype=np.float32)
        bg = bg_arr if bg_arr.ndim == 3 else bg_arr[None, None, :]
        return np.clip(raw[:, :, :3].astype(np.float32) * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)
    return raw[:, :, :3].copy()


def is_dimmed_student_card(
    crop_bgr: np.ndarray,
    *,
    local_clip: tuple[int, int, int, int] | None = None,
    pixel_threshold: int = DIMMED_PIXEL_THRESHOLD,
    max_bright_pixels: int = DIMMED_MAX_BRIGHT_PIXELS,
) -> bool:
    """Return True if a student card crop is darkened/unavailable.

    Reuses BAAS's slanted ``Parallelogram`` + ``core.image.check_geometry_pixels``
    criterion (``R, G, B <= 140`` with fewer than ``50`` bright pixels).
    """
    if crop_bgr is None or crop_bgr.ndim != 3:
        return False
    h, w = crop_bgr.shape[:2]
    if h < 16 or w < 16:
        return False
    start_x, y_bot, y_top = int(round(w * 12 / 96)), int(round(h * 64 / 82)), int(round(h * 22 / 82))
    dx1 = max(8, int(round(w * 56 / 96)))
    if local_clip is not None:
        _, ly1, _, ly2 = local_clip
        if ly1 > 0:
            y_top = max(y_top, int(ly1) + 4)
        if ly2 < h:
            y_bot = min(y_bot, int(ly2) - 10)
        if y_bot - y_top < 12:
            return False
    para = Parallelogram(start_x, y_bot, 0, dx1, -5.3, max(2, int((y_bot - y_top) / 5.3)))
    return bool(check_geometry_pixels(crop_bgr, para, (0, pixel_threshold) * 3, max_bright_pixels))


@dataclass
class TierPrediction:
    tier: str
    confidence: float
    median_hsv: tuple[float, float, float]
    median_bgr: tuple[float, float, float]
    borderline: bool


@dataclass
class MatchResult:
    pred_uid: str | None
    top1_uid: str | None
    runner_up_uid: str | None
    score1: float
    score2: float
    margin: float
    best_dx: int = 0
    best_dy: int = 0
    sobel_triggered: bool = False
    tier_pred: TierPrediction | None = None
    brightness_ratio: float = 1.0
    status: str = "MATCH"  # MATCH | UNKNOWN | EMPTY
    fg_refined: bool = False
    disc_refined: bool = False
    expanded_window: bool = False


def compute_sobel_xy(bgr_u8: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    gray = cv2.cvtColor(bgr_u8, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if sigma > 0.0:
        gray = cv2.GaussianBlur(gray, (0, 0), sigmaX=sigma, sigmaY=sigma)
    return np.stack([cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)], axis=2)


def _normalize_rows(mat: np.ndarray) -> np.ndarray:
    """Zero-mean unit-L2-norm per row for masked ZNCC via matrix multiplication."""
    m = mat - mat.mean(axis=1, keepdims=True)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-6)


def _gather_norm(arr: np.ndarray, flat_idx: np.ndarray) -> np.ndarray:
    """Gather masked pixels from ``(B, H, W, C)`` and zero-mean unit-L2 normalize rows."""
    n, c = arr.shape[0], arr.shape[-1]
    return _normalize_rows(arr.reshape(n, -1, c)[:, flat_idx, :].reshape(n, -1).astype(np.float32))


def _normalize_row_inplace(row: np.ndarray) -> None:
    row -= float(row.mean())
    nrm = float(np.linalg.norm(row))
    if nrm > 1e-6:
        row *= 1.0 / nrm
    else:
        row.fill(0.0)


class HsvRarityClassifier:
    """Pure-backdrop belt HSV + BGR rarity tier classifier with ranked Top-K output."""

    def __init__(self, ring_mask: np.ndarray, tier_prototypes: dict[str, dict[str, Any]]):
        self.ring_bool = ring_mask > 127
        self.prototypes = tier_prototypes

    def classify_ranked(self, slot_patch: np.ndarray) -> tuple[TierPrediction, list[tuple[str, float]]]:
        hsv = cv2.cvtColor(slot_patch, cv2.COLOR_BGR2HSV).astype(np.float32)
        med_hsv = np.median(hsv[self.ring_bool], axis=0)
        med_bgr = np.median(slot_patch[self.ring_bool].astype(np.float32), axis=0)
        h, s, v = float(med_hsv[0]), float(med_hsv[1]), float(med_hsv[2])
        dists: list[tuple[float, str]] = []
        for tier, proto in self.prototypes.items():
            ph, ps, pv = proto["hsv"]
            dh = min(abs(h - ph), 180.0 - abs(h - ph))
            sw = max(0.25, max(s, ps) / 255.0)
            dist = float(np.sqrt((2.2 * dh * sw) ** 2 + (0.45 * (s - ps)) ** 2 + (0.25 * (v - pv)) ** 2))
            dists.append((dist, tier))
        dists.sort(key=lambda x: x[0])
        best_d, best_tier = dists[0]
        conf = float((dists[1][0] if len(dists) > 1 else 999.0) - best_d)
        pred = TierPrediction(
            tier=best_tier,
            confidence=round(conf, 2),
            median_hsv=(round(h, 1), round(s, 1), round(v, 1)),
            median_bgr=(round(float(med_bgr[0]), 1), round(float(med_bgr[1]), 1), round(float(med_bgr[2]), 1)),
            borderline=(best_d > 38.0) or (conf < 8.0),
        )
        return pred, [(t, round(d, 3)) for d, t in dists]

    def classify(self, slot_patch: np.ndarray) -> TierPrediction:
        return self.classify_ranked(slot_patch)[0]


class TwoStageZnccMatcher:
    """Coarse-to-fine batched Masked ZNCC matcher with conditional wall-hit expansion."""

    def __init__(
        self,
        profile: dict[str, Any],
        mask_u8: np.ndarray,
        gallery: list[dict[str, Any]],
        alias_map: dict[str, str],
        *,
        work_downsample: float = 0.5,
        pad: int = 3,
        expand_pad: int = 6,
        sobel_margin_gate: float = 0.15,
        sobel_s1_gate: float = 0.65,
        sobel_weight: float = 0.40,
        accept_s1_min: float = 0.45,
        accept_margin_min: float = 0.05,
        tier_classifier: HsvRarityClassifier | None = None,
        bg_bgr_by_tier: dict[str, list[float]] | None = None,
        backdrop_2d_by_tier: dict[str, np.ndarray] | None = None,
        low_s1_fallback_thresh: float = 0.72,
        enable_fg_focus: bool = True,
        discriminative_focus: bool = False,
        rgba_loader: Callable[[dict[str, Any], str], np.ndarray] | None = None,
        assets_root: Path | None = None,
    ):
        self.profile = profile
        self.slot_w, self.slot_h = int(profile["slot_size"][0]), int(profile["slot_size"][1])
        self.asset_kind = str(profile["asset_kind"])
        self.default_bg_bgr = profile.get("bg_bgr", [244, 240, 236])
        self.bg_bgr_by_tier = bg_bgr_by_tier or {}
        self.backdrop_2d_by_tier: dict[str, np.ndarray] = {
            k: (cv2.resize(bd, (self.slot_w, self.slot_h), interpolation=cv2.INTER_AREA)
                if bd.shape[:2] != (self.slot_h, self.slot_w) else bd)
            for k, bd in (backdrop_2d_by_tier or {}).items()
        }

        self.affine = np.asarray(profile["affine_matrix"], dtype=np.float64)
        self.work_ds = float(work_downsample)
        self.pad = int(pad)
        self.expand_pad = max(self.pad, int(expand_pad))
        self.sobel_margin_gate, self.sobel_s1_gate = float(sobel_margin_gate), float(sobel_s1_gate)
        self.sobel_weight, self.bgr_weight = float(sobel_weight), 1.0 - float(sobel_weight)
        self.sobel_sigma = max(0.8, 2.0 * self.work_ds)
        self.accept_s1_min, self.accept_margin_min = float(accept_s1_min), float(accept_margin_min)
        self.tier_classifier = tier_classifier
        self.low_s1_fallback_thresh = float(low_s1_fallback_thresh)
        self.enable_fg_focus, self.discriminative_focus = bool(enable_fg_focus), bool(discriminative_focus)
        self.disc_min_pixels, self.disc_min_s1 = 48, 0.55

        self.gallery = gallery
        self.uids = [g["uid"] for g in gallery]
        self.uid_to_idx = {u: i for i, u in enumerate(self.uids)}
        self.canon_uids = [alias_map.get(u, u) for u in self.uids]
        self.rarities = [str(g.get("rarity", "ALL")) for g in gallery]

        # Working-resolution mask & shift schedule
        self.base_mask_u8 = mask_u8
        self.native_mask = mask_u8 > 127
        self.is_exact_half = abs(self.work_ds - 0.5) < 1e-4 and (self.slot_w % 2 == 0) and (self.slot_h % 2 == 0)
        if self.work_ds < 0.999:
            self.w_work = max(12, int(round(self.slot_w * self.work_ds)))
            self.h_work = max(12, int(round(self.slot_h * self.work_ds)))
            self.work_mask = cv2.resize(mask_u8, (self.w_work, self.h_work), interpolation=cv2.INTER_NEAREST) > 127
        else:
            self.w_work, self.h_work = self.slot_w, self.slot_h
            self.work_mask = self.native_mask.copy()
        self.work_flat_idx = np.flatnonzero(self.work_mask.ravel())
        self.k_pix = int(len(self.work_flat_idx))

        self._all_base_shifts = [
            (dx, dy) for dy in range(-self.pad, self.pad + 1) for dx in range(-self.pad, self.pad + 1)
        ]
        if self.pad >= 3:
            coarse = {(dx, dy) for dy in (-2, 0, 2) for dx in (-2, 0, 2)}
            self._s1a_shifts = [s for s in self._all_base_shifts if s in coarse]
            self._s1b_shifts = [s for s in self._all_base_shifts if s not in coarse]
        else:
            self._s1a_shifts, self._s1b_shifts = list(self._all_base_shifts), []

        # Precompute warped BGR, Sobel, and Alpha template banks once
        n = len(gallery)
        warped_bgr = np.empty((n, self.h_work, self.w_work, 3), dtype=np.uint8)
        warped_sobel = np.empty((n, self.h_work, self.w_work, 2), dtype=np.float32)
        self.has_alpha = self.asset_kind == "item_icon"
        warped_alpha = np.zeros((n, self.h_work, self.w_work), dtype=bool) if self.has_alpha else None
        tpl_luma_means = np.empty(n, dtype=np.float32)
        default_root = assets_root or (Path(__file__).resolve().parents[2] / "src" / "assets" / "icon_matcher")

        for i, entry in enumerate(gallery):
            r = self.rarities[i]
            bd2d = self.backdrop_2d_by_tier.get(r)
            if bd2d is None:
                bd2d = self.backdrop_2d_by_tier.get("ALL")
            if rgba_loader is not None:
                raw = rgba_loader(entry, self.asset_kind)
            else:
                rel = entry.get("relpath") or entry.get("asset_relpath")
                if not rel:
                    raise KeyError(f"Gallery entry missing relpath: {entry.get('uid')}")
                raw = imread_unicode(default_root / str(rel), cv2.IMREAD_UNCHANGED)

            alpha_nat: np.ndarray | None = None
            if bd2d is not None and raw.ndim == 3 and raw.shape[2] == 4:
                w_rgba = cv2.warpAffine(raw, self.affine, (self.slot_w, self.slot_h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
                alpha_nat = w_rgba[:, :, 3] > 64
                a = w_rgba[:, :, 3:4].astype(np.float32) / 255.0
                w_full = np.clip(w_rgba[:, :, :3].astype(np.float32) * a + bd2d.astype(np.float32) * (1.0 - a), 0, 255).astype(np.uint8)
            else:
                if self.has_alpha and raw.ndim == 3 and raw.shape[2] == 4:
                    w_rgba = cv2.warpAffine(raw, self.affine, (self.slot_w, self.slot_h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
                    alpha_nat = w_rgba[:, :, 3] > 64
                raw_bgr = composite_bgr(raw, self.bg_bgr_by_tier.get(r, self.default_bg_bgr))
                w_full = cv2.warpAffine(raw_bgr, self.affine, (self.slot_w, self.slot_h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)

            if alpha_nat is not None and warped_alpha is not None:
                warped_alpha[i] = (
                    cv2.resize(alpha_nat.astype(np.uint8) * 255, (self.w_work, self.h_work), interpolation=cv2.INTER_NEAREST) > 127
                    if self.work_ds < 0.999 else alpha_nat
                )
            w_img = cv2.resize(w_full, (self.w_work, self.h_work), interpolation=cv2.INTER_AREA) if self.work_ds < 0.999 else w_full
            warped_bgr[i] = w_img
            warped_sobel[i] = compute_sobel_xy(w_img, sigma=self.sobel_sigma)
            tpl_luma_means[i] = float(w_img[self.work_mask].mean())

        self.warped_bgr_u8, self.warped_sobel_f32, self.warped_alpha_bool = warped_bgr, warped_sobel, warped_alpha
        self.tpl_luma_means = tpl_luma_means
        self.T_bgr = np.ascontiguousarray(_gather_norm(warped_bgr, self.work_flat_idx))
        self.T_sobel = np.ascontiguousarray(_gather_norm(warped_sobel, self.work_flat_idx))
        self.tier_indices = {
            t: np.array([i for i, r in enumerate(self.rarities) if r == t], dtype=np.int32)
            for t in RARITY_TIERS
            if any(r == t for r in self.rarities)
        }
        self.all_indices = np.arange(n, dtype=np.int32)
        self._pool_cache: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

    def _get_pool_banks(
        self, pool_indices: np.ndarray | None, pool_key: str | None = None
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if pool_indices is None or len(pool_indices) == len(self.all_indices):
            return self.all_indices, self.T_bgr, self.T_sobel
        if pool_key is not None:
            cached = self._pool_cache.get(pool_key)
            if cached is not None and len(cached[0]) == len(pool_indices):
                return cached
            entry = (pool_indices, np.ascontiguousarray(self.T_bgr[pool_indices]), np.ascontiguousarray(self.T_sobel[pool_indices]))
            self._pool_cache[pool_key] = entry
            return entry
        return pool_indices, self.T_bgr[pool_indices], self.T_sobel[pool_indices]

    def _top2_alias_aware(self, scores_vec: np.ndarray, pool_indices: np.ndarray) -> tuple[int, float, int, float]:
        order = np.argsort(-scores_vec)
        best_loc = int(order[0])
        best_idx, best_score = int(pool_indices[best_loc]), float(scores_vec[best_loc])
        best_canon = self.canon_uids[best_idx]
        second_idx, second_score = best_idx, -1.0
        for loc in order[1:]:
            gi = int(pool_indices[int(loc)])
            if self.canon_uids[gi] != best_canon:
                return best_idx, best_score, gi, float(scores_vec[int(loc)])
        return best_idx, best_score, second_idx, second_score

    def _crop_padded(self, frame: np.ndarray, bbox: tuple[int, int, int, int], margin: int) -> np.ndarray:
        x1, y1, _, _ = bbox
        h_img, w_img = frame.shape[:2]
        rx1, ry1, rx2, ry2 = x1 - margin, y1 - margin, x1 + self.slot_w + margin, y1 + self.slot_h + margin
        pl, pt, pr, pb = max(0, -rx1), max(0, -ry1), max(0, rx2 - w_img), max(0, ry2 - h_img)
        crop = frame[max(0, ry1):min(h_img, ry2), max(0, rx1):min(w_img, rx2)]
        return cv2.copyMakeBorder(crop, pt, pb, pl, pr, cv2.BORDER_REPLICATE) if (pl or pt or pr or pb) else crop

    def _get_half_phase(self, crop: np.ndarray, key: tuple[int, int], cache: dict[tuple[int, int], np.ndarray]) -> np.ndarray:
        ds = cache.get(key)
        if ds is None:
            ch, cw = crop.shape[:2]
            py, px = key
            uh, uw = ((ch - py) // 2) * 2, ((cw - px) // 2) * 2
            ds = cv2.resize(crop[py:py + uh, px:px + uw], (uw // 2, uh // 2), interpolation=cv2.INTER_AREA)
            cache[key] = ds
        return ds

    def _extract_patches(
        self, crop: np.ndarray, margin: int, shifts: list[tuple[int, int]], cache: dict[tuple[int, int], np.ndarray]
    ) -> np.ndarray:
        out = np.empty((len(shifts), self.h_work, self.w_work, 3), dtype=np.uint8)
        if self.work_ds >= 0.999:
            for i, (dx, dy) in enumerate(shifts):
                out[i] = crop[margin + dy:margin + dy + self.slot_h, margin + dx:margin + dx + self.slot_w]
        elif self.is_exact_half:
            for i, (dx, dy) in enumerate(shifts):
                oy, ox = margin + dy, margin + dx
                key = (oy & 1, ox & 1)
                ds = self._get_half_phase(crop, key, cache)
                sy, sx = (oy - key[0]) // 2, (ox - key[1]) // 2
                out[i] = ds[sy:sy + self.h_work, sx:sx + self.w_work]
        else:
            for i, (dx, dy) in enumerate(shifts):
                p = crop[margin + dy:margin + dy + self.slot_h, margin + dx:margin + dx + self.slot_w]
                out[i] = cv2.resize(p, (self.w_work, self.h_work), interpolation=cv2.INTER_AREA)
        return out

    def _extract_sobel(
        self, crop: np.ndarray, margin: int, shifts: list[tuple[int, int]], patches: np.ndarray, cache: dict[tuple[int, int], np.ndarray]
    ) -> np.ndarray:
        out = np.empty((len(shifts), self.h_work, self.w_work, 2), dtype=np.float32)
        if self.work_ds >= 0.999:
            sob_full = compute_sobel_xy(crop, sigma=self.sobel_sigma)
            for i, (dx, dy) in enumerate(shifts):
                out[i] = sob_full[margin + dy:margin + dy + self.slot_h, margin + dx:margin + dx + self.slot_w]
        elif self.is_exact_half:
            sob_cache: dict[tuple[int, int], np.ndarray] = {}
            for i, (dx, dy) in enumerate(shifts):
                oy, ox = margin + dy, margin + dx
                key = (oy & 1, ox & 1)
                sob = sob_cache.get(key)
                if sob is None:
                    sob = compute_sobel_xy(self._get_half_phase(crop, key, cache), sigma=self.sobel_sigma)
                    sob_cache[key] = sob
                sy, sx = (oy - key[0]) // 2, (ox - key[1]) // 2
                out[i] = sob[sy:sy + self.h_work, sx:sx + self.w_work]
        else:
            for i in range(len(shifts)):
                out[i] = compute_sobel_xy(patches[i], sigma=self.sobel_sigma)
        return out

    def _fill_bgr_rows(self, patches: np.ndarray, flat_idx: np.ndarray, dest: np.ndarray, offset: int) -> None:
        flat_p = patches.reshape(patches.shape[0], -1, 3)
        for i in range(patches.shape[0]):
            row = dest[offset + i]
            row[:] = flat_p[i, flat_idx, :].reshape(-1)
            _normalize_row_inplace(row)

    def _wall_expansion_shifts(self, best_dx: int, best_dy: int) -> list[tuple[int, int]]:
        p, ep = self.pad, self.expand_pad
        x_lo = -ep if best_dx == -p else max(-ep, best_dx - 2)
        x_hi = ep if best_dx == p else min(ep, best_dx + 2)
        y_lo = -ep if best_dy == -p else max(-ep, best_dy - 2)
        y_hi = ep if best_dy == p else min(ep, best_dy + 2)
        return [(dx, dy) for dy in range(y_lo, y_hi + 1) for dx in range(x_lo, x_hi + 1) if abs(dx) > p or abs(dy) > p]

    def _run_discriminative_focus(
        self, comp_global: np.ndarray, patches: np.ndarray, sobel_patches: np.ndarray,
        fg_mask: np.ndarray, base_f_margin: float, shifts: list[tuple[int, int]],
    ) -> tuple[bool, int, float, int, float, int, int]:
        """Re-score near-tie candidates strictly on inter-template differing pixels."""
        std_bgr = self.warped_bgr_u8[comp_global].astype(np.float32).std(axis=0).mean(axis=2)
        std_sob = self.warped_sobel_f32[comp_global].std(axis=0).mean(axis=2)
        fg_b, fg_s = std_bgr[fg_mask], std_sob[fg_mask]
        if fg_b.size < self.disc_min_pixels:
            return False, -1, 0.0, -1, 0.0, 0, 0
        diff_e = 0.60 * (std_bgr / max(float(np.percentile(fg_b, 95)), 1.0)) + 0.40 * (std_sob / max(float(np.percentile(fg_s, 95)), 1.0))
        meaningful = fg_mask & ((std_bgr >= 5.0) | (std_sob >= 4.0))
        if int(meaningful.sum()) < self.disc_min_pixels:
            return False, -1, 0.0, -1, 0.0, 0, 0

        disc_core = meaningful & (diff_e >= max(float(np.percentile(diff_e[meaningful], 45)), 0.22))
        disc_mask = (cv2.dilate(disc_core.astype(np.uint8) * 255, np.ones((3, 3), dtype=np.uint8), iterations=1) > 127) & fg_mask
        disc_flat = np.flatnonzero(disc_mask.ravel())
        if len(disc_flat) < self.disc_min_pixels:
            m_flat = np.flatnonzero(meaningful.ravel())
            take = min(len(m_flat), max(self.disc_min_pixels, int(len(m_flat) * 0.45)))
            disc_flat = np.sort(m_flat[np.argsort(-diff_e.ravel()[m_flat])[:take]])
        if len(disc_flat) < self.disc_min_pixels:
            return False, -1, 0.0, -1, 0.0, 0, 0

        disc_mat = (
            self.bgr_weight * (_gather_norm(patches, disc_flat) @ _gather_norm(self.warped_bgr_u8[comp_global], disc_flat).T)
            + self.sobel_weight * (_gather_norm(sobel_patches, disc_flat) @ _gather_norm(self.warped_sobel_f32[comp_global], disc_flat).T)
        )
        d_i1, d_s1, d_i2, d_s2 = self._top2_alias_aware(disc_mat.max(axis=0), comp_global)
        if d_s1 >= self.disc_min_s1 and float(d_s1 - d_s2) > base_f_margin:
            dx, dy = shifts[int(np.argmax(disc_mat[:, int(np.where(comp_global == d_i1)[0][0])]))]
            return True, d_i1, d_s1, d_i2, d_s2, dx, dy
        return False, -1, 0.0, -1, 0.0, 0, 0

    def _run_stage2(
        self, crop: np.ndarray, margin: int, shifts: list[tuple[int, int]], patches: np.ndarray,
        cache: dict[tuple[int, int], np.ndarray], scores_bgr_mat: np.ndarray,
        s2_pool: np.ndarray, T_sobel_sub: np.ndarray, flat_idx: np.ndarray, base_bool: np.ndarray,
    ) -> tuple[int, float, int, float, int, int, bool, bool]:
        sobel_patches = self._extract_sobel(crop, margin, shifts, patches, cache)
        fused_mat = self.bgr_weight * scores_bgr_mat + self.sobel_weight * (_gather_norm(sobel_patches, flat_idx) @ T_sobel_sub.T)
        best_fused = fused_mat.max(axis=0)
        f_i1, f_s1, f_i2, f_s2 = self._top2_alias_aware(best_fused, s2_pool)
        f_margin = float(f_s1 - f_s2)
        best_dx, best_dy = shifts[int(np.argmax(fused_mat[:, int(np.where(s2_pool == f_i1)[0][0])]))]
        fg_ref = disc_ref = False

        if self.warped_alpha_bool is not None and f_margin < 0.14 and f_s1 >= 0.60 and (self.enable_fg_focus or self.discriminative_focus):
            short_loc = np.flatnonzero(best_fused >= (f_s1 - max(0.12, f_margin + 0.02)))
            if len(short_loc) >= 2:
                order_s = short_loc[np.argsort(-best_fused[short_loc])[:24]]
                short_g = s2_pool[order_s]
                fg_u = np.any(self.warped_alpha_bool[short_g], axis=0)
                fg_mask = (cv2.dilate(fg_u.astype(np.uint8) * 255, np.ones((3, 3), dtype=np.uint8), iterations=1) > 127) & base_bool
                fg_flat = np.flatnonzero(fg_mask.ravel())
                best_fg: np.ndarray | None = None
                if self.enable_fg_focus and 60 <= len(fg_flat) <= int(0.95 * len(flat_idx)):
                    fg_mat = (
                        self.bgr_weight * (_gather_norm(patches, fg_flat) @ _gather_norm(self.warped_bgr_u8[short_g], fg_flat).T)
                        + self.sobel_weight * (_gather_norm(sobel_patches, fg_flat) @ _gather_norm(self.warped_sobel_f32[short_g], fg_flat).T)
                    )
                    best_fg = fg_mat.max(axis=0)
                    g_i1, g_s1, g_i2, g_s2 = self._top2_alias_aware(best_fg, short_g)
                    if g_s1 >= 0.55 and float(g_s1 - g_s2) > f_margin:
                        f_i1, f_s1, f_i2, f_s2, f_margin = g_i1, g_s1, g_i2, g_s2, float(g_s1 - g_s2)
                        best_dx, best_dy = shifts[int(np.argmax(fg_mat[:, int(np.where(short_g == g_i1)[0][0])]))]
                        fg_ref = True

                if self.discriminative_focus and f_margin < 0.14 and f_s1 >= 0.60:
                    rank_v = best_fg if best_fg is not None else best_fused[order_s]
                    disc_cut = float(rank_v.max()) - max(0.08, f_margin + 0.025)
                    comp_list: list[int] = []
                    seen_c: set[str] = set()
                    for ci in np.argsort(-rank_v):
                        gi = int(short_g[int(ci)])
                        if len(comp_list) >= 2 and float(rank_v[int(ci)]) < disc_cut:
                            break
                        if self.canon_uids[gi] not in seen_c:
                            seen_c.add(self.canon_uids[gi])
                            comp_list.append(gi)
                        if len(comp_list) >= 8:
                            break
                    for must_i in (f_i1, f_i2):
                        if must_i not in comp_list:
                            comp_list.append(must_i)
                    if len(comp_list) >= 2:
                        d_ok, d_i1, d_s1, d_i2, d_s2, d_dx, d_dy = self._run_discriminative_focus(
                            np.array(comp_list, dtype=np.int32), patches, sobel_patches, fg_mask, f_margin, shifts
                        )
                        if d_ok:
                            f_i1, f_s1, f_i2, f_s2, best_dx, best_dy, disc_ref = d_i1, d_s1, d_i2, d_s2, d_dx, d_dy, True
        return f_i1, f_s1, f_i2, f_s2, best_dx, best_dy, fg_ref, disc_ref

    def _finalize_slot(
        self, idx1: int, s1: float, idx2: int, s2: float, best_dx: int, best_dy: int,
        aligned_patch: np.ndarray, flat_idx: np.ndarray, *, sobel_triggered: bool,
        tier_pred: TierPrediction | None, fg_refined: bool = False, disc_refined: bool = False,
        expanded_window: bool = False,
    ) -> MatchResult:
        obs_luma = float(aligned_patch.reshape(-1, 3)[flat_idx].mean())
        margin = float(s1 - s2)
        accepted = (s1 >= self.accept_s1_min) and (margin >= self.accept_margin_min)
        return MatchResult(
            pred_uid=self.uids[idx1] if accepted else None,
            top1_uid=self.uids[idx1],
            runner_up_uid=self.uids[idx2],
            score1=round(s1, 4),
            score2=round(s2, 4),
            margin=round(margin, 4),
            best_dx=int(best_dx),
            best_dy=int(best_dy),
            sobel_triggered=sobel_triggered,
            tier_pred=tier_pred,
            brightness_ratio=round(obs_luma / max(float(self.tpl_luma_means[idx1]), 1.0), 4),
            status="MATCH" if accepted else "UNKNOWN",
            fg_refined=fg_refined,
            disc_refined=disc_refined,
            expanded_window=expanded_window,
        )

    def _score_with_tier_fallback(
        self, gemm_mat: np.ndarray, sp: np.ndarray, use_tier_slicing: bool,
        pruned_single: bool, ranked_tiers: list[tuple[str, float]],
    ) -> tuple[np.ndarray, np.ndarray, int, float, int, float]:
        sub = gemm_mat[:, sp] if use_tier_slicing else gemm_mat
        i1, s1, i2, s2 = self._top2_alias_aware(sub.max(axis=0), sp)
        if use_tier_slicing and pruned_single and self.low_s1_fallback_thresh > 0.0 and s1 < self.low_s1_fallback_thresh and len(ranked_tiers) >= 2:
            top2 = [t for t, _ in ranked_tiers[:2] if t in self.tier_indices]
            if len(top2) >= 2:
                sp = np.sort(np.concatenate([self.tier_indices[t] for t in top2]))
                sub = gemm_mat[:, sp]
                i1, s1, i2, s2 = self._top2_alias_aware(sub.max(axis=0), sp)
        return sp, sub, i1, s1, i2, s2

    def match_slots_batch(
        self,
        frame: np.ndarray,
        bboxes: list[tuple[int, int, int, int]],
        *,
        pool_indices: np.ndarray | None = None,
        pool_key: str | None = None,
    ) -> list[MatchResult]:
        """Match multiple full (unclipped) slots in one coarse-to-fine batched pass."""
        n_slots = len(bboxes)
        if n_slots == 0:
            return []

        flat_idx, dim = self.work_flat_idx, self.k_pix * 3
        h_img, w_img = frame.shape[:2]
        tier_preds: list[TierPrediction | None] = [None] * n_slots
        ranked_all: list[list[tuple[str, float]]] = [[] for _ in range(n_slots)]
        pruned_single = [False] * n_slots
        use_tier = (self.tier_classifier is not None) and (pool_indices is None)

        if use_tier:
            assert self.tier_classifier is not None
            slot_pools: list[np.ndarray] = []
            for i, (x1, y1, x2, y2) in enumerate(bboxes):
                crop_s = frame[max(0, y1):min(h_img, y2), max(0, x1):min(w_img, x2)]
                if crop_s.shape[:2] == (self.slot_h, self.slot_w):
                    tp, rk = self.tier_classifier.classify_ranked(crop_s)
                    tier_preds[i], ranked_all[i] = tp, rk
                    if (not tp.borderline) and tp.tier in self.tier_indices:
                        slot_pools.append(self.tier_indices[tp.tier])
                        pruned_single[i] = True
                        continue
                slot_pools.append(self.all_indices)
            gemm_pool, T_bgr_g, T_sob_g = self.all_indices, self.T_bgr, self.T_sobel
            fast_s1, fast_m = max(self.sobel_s1_gate, self.low_s1_fallback_thresh) + 0.03, self.sobel_margin_gate
        else:
            gemm_pool, T_bgr_g, T_sob_g = self._get_pool_banks(pool_indices, pool_key=pool_key)
            slot_pools = [gemm_pool] * n_slots
            fast_s1, fast_m = self.sobel_s1_gate, max(self.sobel_margin_gate, 0.18)

        crops = [self._crop_padded(frame, bb, self.pad) for bb in bboxes]
        caches: list[dict[tuple[int, int], np.ndarray]] = [{} for _ in range(n_slots)]

        # Stage 1A: Batched 9-point coarse probe {-2, 0, +2}^2
        s1a_cnt = len(self._s1a_shifts)
        patches_a = [self._extract_patches(crops[i], self.pad, self._s1a_shifts, caches[i]) for i in range(n_slots)]
        Q_a = np.empty((n_slots * s1a_cnt, dim), dtype=np.float32)
        for i in range(n_slots):
            self._fill_bgr_rows(patches_a[i], flat_idx, Q_a, i * s1a_cnt)
        scores_a = (Q_a @ T_bgr_g.T).reshape(n_slots, s1a_cnt, len(gemm_pool))

        results: list[MatchResult | None] = [None] * n_slots
        pending: list[int] = []
        for i in range(n_slots):
            sp = slot_pools[i]
            mat_a = scores_a[i][:, sp] if use_tier else scores_a[i]
            i1, s1, i2, s2 = self._top2_alias_aware(mat_a.max(axis=0), sp)
            m_a = float(s1 - s2)
            if (not self._s1b_shifts and s1 >= self.sobel_s1_gate and m_a >= self.sobel_margin_gate) or (
                self._s1b_shifts and s1 >= fast_s1 and m_a >= fast_m
            ):
                si = int(np.argmax(mat_a[:, int(np.where(sp == i1)[0][0])]))
                dx, dy = self._s1a_shifts[si]
                results[i] = self._finalize_slot(i1, s1, i2, s2, dx, dy, patches_a[i][si], flat_idx, sobel_triggered=False, tier_pred=tier_preds[i])
            else:
                pending.append(i)

        if not pending:
            return [r for r in results if r is not None]

        # Stage 1B: Batched 40-shift completion for non-fast-pass slots
        s1b_cnt = len(self._s1b_shifts)
        patches_b: dict[int, np.ndarray] = {}
        scores_b: dict[int, np.ndarray] = {}
        if s1b_cnt > 0:
            Q_b = np.empty((len(pending) * s1b_cnt, dim), dtype=np.float32)
            for k, i in enumerate(pending):
                patches_b[i] = self._extract_patches(crops[i], self.pad, self._s1b_shifts, caches[i])
                self._fill_bgr_rows(patches_b[i], flat_idx, Q_b, k * s1b_cnt)
            sb_all = (Q_b @ T_bgr_g.T).reshape(len(pending), s1b_cnt, len(gemm_pool))
            for k, i in enumerate(pending):
                scores_b[i] = sb_all[k]

        full_shifts = self._s1a_shifts + self._s1b_shifts
        for i in pending:
            full_gemm = np.concatenate([scores_a[i], scores_b[i]], axis=0) if s1b_cnt > 0 else scores_a[i]
            slot_patches = np.concatenate([patches_a[i], patches_b[i]], axis=0) if s1b_cnt > 0 else patches_a[i]
            cur_shifts, cur_crop, cur_margin, cur_cache = full_shifts, crops[i], self.pad, caches[i]

            sp, s_mat, b_i1, b_s1, b_i2, b_s2 = self._score_with_tier_fallback(
                full_gemm, slot_pools[i], use_tier, pruned_single[i], ranked_all[i]
            )
            b_m = float(b_s1 - b_s2)
            best_si = int(np.argmax(s_mat[:, int(np.where(sp == b_i1)[0][0])]))
            best_dx, best_dy = cur_shifts[best_si]

            # Stage 1C: Wall-hit conditional directional expansion up to +-expand_pad (6 px)
            expanded = False
            if self.expand_pad > self.pad and max(abs(best_dx), abs(best_dy)) == self.pad and (b_s1 < 0.80 or b_m < self.sobel_margin_gate):
                extra = self._wall_expansion_shifts(best_dx, best_dy)
                if extra:
                    exp_crop = self._crop_padded(frame, bboxes[i], self.expand_pad)
                    exp_cache: dict[tuple[int, int], np.ndarray] = {}
                    exp_patches = self._extract_patches(exp_crop, self.expand_pad, extra, exp_cache)
                    Q_exp = np.empty((len(extra), dim), dtype=np.float32)
                    self._fill_bgr_rows(exp_patches, flat_idx, Q_exp, 0)
                    merged_gemm = np.concatenate([full_gemm, Q_exp @ T_bgr_g.T], axis=0)
                    sp, s_mat, b_i1, b_s1, b_i2, b_s2 = self._score_with_tier_fallback(
                        merged_gemm, slot_pools[i], use_tier, pruned_single[i], ranked_all[i]
                    )
                    b_m = float(b_s1 - b_s2)
                    slot_patches = np.concatenate([slot_patches, exp_patches], axis=0)
                    cur_shifts, cur_crop, cur_margin, cur_cache = cur_shifts + extra, exp_crop, self.expand_pad, exp_cache
                    best_si = int(np.argmax(s_mat[:, int(np.where(sp == b_i1)[0][0])]))
                    best_dx, best_dy, expanded = cur_shifts[best_si][0], cur_shifts[best_si][1], True

            # Stage 2: Margin/score-gated Sobel + FG/Discriminative focus
            if b_m < self.sobel_margin_gate or b_s1 < self.sobel_s1_gate:
                T_s2 = T_sob_g[sp] if use_tier else T_sob_g
                f_i1, f_s1, f_i2, f_s2, best_dx, best_dy, fg_ref, disc_ref = self._run_stage2(
                    cur_crop, cur_margin, cur_shifts, slot_patches, cur_cache, s_mat, sp, T_s2, flat_idx, self.work_mask
                )
                results[i] = self._finalize_slot(
                    f_i1, f_s1, f_i2, f_s2, best_dx, best_dy, slot_patches[cur_shifts.index((best_dx, best_dy))], flat_idx,
                    sobel_triggered=True, tier_pred=tier_preds[i], fg_refined=fg_ref, disc_refined=disc_ref, expanded_window=expanded,
                )
            else:
                results[i] = self._finalize_slot(
                    b_i1, b_s1, b_i2, b_s2, best_dx, best_dy, slot_patches[best_si], flat_idx,
                    sobel_triggered=False, tier_pred=tier_preds[i], expanded_window=expanded,
                )
        return [r for r in results if r is not None]

    def match_slot(
        self,
        frame: np.ndarray,
        bbox: tuple[int, int, int, int],
        *,
        effective_mask_u8: np.ndarray | None = None,
        pool_indices: np.ndarray | None = None,
        pool_key: str | None = None,
    ) -> MatchResult:
        """Match a single slot (delegating standard unclipped slots to ``match_slots_batch``)."""
        if effective_mask_u8 is None:
            return self.match_slots_batch(frame, [bbox], pool_indices=pool_indices, pool_key=pool_key)[0]

        eff_bool = (
            cv2.resize(effective_mask_u8, (self.w_work, self.h_work), interpolation=cv2.INTER_NEAREST) > 127
            if self.work_ds < 0.999 else (effective_mask_u8 > 127)
        )
        flat_idx = np.flatnonzero(eff_bool.ravel())
        if len(flat_idx) < 20:
            return MatchResult(None, None, None, 0.0, 0.0, 0.0, status="UNKNOWN")

        sp = self.all_indices if pool_indices is None else pool_indices
        crop = self._crop_padded(frame, bbox, self.pad)
        cache: dict[tuple[int, int], np.ndarray] = {}
        shifts = self._all_base_shifts
        patches = self._extract_patches(crop, self.pad, shifts, cache)
        s_mat = _gather_norm(patches, flat_idx) @ _gather_norm(self.warped_bgr_u8[sp], flat_idx).T
        b_i1, b_s1, b_i2, b_s2 = self._top2_alias_aware(s_mat.max(axis=0), sp)
        best_si = int(np.argmax(s_mat[:, int(np.where(sp == b_i1)[0][0])]))
        best_dx, best_dy = shifts[best_si]

        if (b_s1 - b_s2) < self.sobel_margin_gate or b_s1 < self.sobel_s1_gate:
            f_i1, f_s1, f_i2, f_s2, best_dx, best_dy, fg_ref, disc_ref = self._run_stage2(
                crop, self.pad, shifts, patches, cache, s_mat, sp,
                _gather_norm(self.warped_sobel_f32[sp], flat_idx), flat_idx, eff_bool,
            )
            return self._finalize_slot(
                f_i1, f_s1, f_i2, f_s2, best_dx, best_dy, patches[shifts.index((best_dx, best_dy))], flat_idx,
                sobel_triggered=True, tier_pred=None, fg_refined=fg_ref, disc_refined=disc_ref,
            )
        return self._finalize_slot(
            b_i1, b_s1, b_i2, b_s2, best_dx, best_dy, patches[best_si], flat_idx, sobel_triggered=False, tier_pred=None
        )
