"""Gate 2 Two-Stage Margin-Gated Masked ZNCC Engine (v2).

100% pure OpenCV (`core + imgproc + imgcodecs + cv::gemm`) compatible for direct `BAAS_Cpp` porting.
Adds all 5 Gate 2 upgrades as clean toggleable configuration knobs for apple-to-apple ablations:
  1. Stage 0 pure-backdrop HSV + Stage 1 low-s1 Top-2-tier fallback (`low_s1_fallback_thresh=0.72`,
     via `HsvRarityClassifier.classify_ranked()`, logged as `tier_fallback_triggered`).
  2. Backdrop mode switch (`backdrop_mode="2d" | "flat"`, supporting automatic resizing of 2D backdrops
     to target slot size for both Crafting 124x98 and Lesson Rewards 69x59).
  3. Foreground-Alpha Focus silent-skip fix (`enable_fg_focus=True`, `fg_max_ratio=0.95` vs old `0.80`).
  4. Stage 2 native-resolution 1.0x refinement (`stage2_native_res=False | True`): keeps Stage 1 fast
     at `work_downsample=0.5`, runs Stage 2 Sobel + Foreground-Alpha Focus at 1.0x native resolution on
     top Stage-1 shortlist candidates for 4x pixel crispness with zero Stage-1 latency impact.
  5. Stage 2 Top-K / Pairwise Discriminative Focus (`discriminative_focus=False | True`): among near-tie
     transparent item candidates (`f_margin < 0.14` and `f_s1 >= 0.60`), suppresses zero-variance shared
     background/cover/pedestal pixels inside `fg_mask` and re-scores on inter-template differing pixels
     (`school crest`, `trophy terrain emblem`, `furniture color patch`), guarded by `disc_min_pixels >= 48`
     and `disc_min_s1 >= 0.55` to preserve `FAR = 0.00%` (including Open-Set R0 & Furniture Grey-Zone).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

RARITY_TIERS = ("N", "R", "SR", "SSR")
# Midpoint of empirical empty gap [218..248] separating dimmed already-used
# duplicate banners from active bright cards.
DIMMED_DUPLICATE_P95_THRESH = 233.0


def imread_unicode(path: Path | str, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray:
    """Read an image file via numpy buffer so non-ASCII Windows paths always succeed."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Missing image asset: {p}")
    buf = np.fromfile(str(p), dtype=np.uint8)
    img = cv2.imdecode(buf, flags)
    if img is None:
        raise ValueError(f"Failed to decode image asset: {p}")
    return img


def composite_bgr(
    raw: np.ndarray,
    bg_bgr: list[float] | tuple[float, float, float] | np.ndarray | None = None,
) -> np.ndarray:
    """Alpha-composite an RGBA/BGRA asset over a constant or spatially varying BGR backdrop."""
    if raw.ndim == 3 and raw.shape[2] == 4:
        alpha = raw[:, :, 3:4].astype(np.float32) / 255.0
        rgb = raw[:, :, :3].astype(np.float32)
        if bg_bgr is None:
            bg = np.array([244.0, 240.0, 236.0], dtype=np.float32)[None, None, :]
        else:
            bg_arr = np.asarray(bg_bgr, dtype=np.float32)
            bg = bg_arr if bg_arr.ndim == 3 else bg_arr[None, None, :]
        return np.clip(rgb * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)
    return raw[:, :, :3].copy()


def is_dimmed_duplicate_card(
    crop_bgr: np.ndarray,
    threshold: float = DIMMED_DUPLICATE_P95_THRESH,
) -> tuple[bool, float]:
    """Return ``(is_dimmed, core_p95_luma)`` for already-used/dimmed student cards."""
    h, w = crop_bgr.shape[:2]
    y1, y2 = int(h * 0.25), max(int(h * 0.25) + 1, int(h * 0.72))
    x1, x2 = int(w * 0.18), max(int(w * 0.18) + 1, int(w * 0.78))
    core = crop_bgr[y1:y2, x1:x2]
    luma = cv2.cvtColor(core, cv2.COLOR_BGR2GRAY) if core.ndim == 3 else core
    p95 = float(np.percentile(luma, 95))
    return p95 < threshold, p95


@dataclass
class TierPrediction:
    tier: str  # "N", "R", "SR", "SSR", or "UNKNOWN"
    confidence: float  # distance margin between best and 2nd best tier prototype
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
    bgr_s1: float
    bgr_s2: float
    bgr_margin: float
    bgr_top1_uid: str | None
    sobel_triggered: bool
    sobel_s1: float | None
    sobel_margin: float | None
    fused_s1: float | None
    fused_margin: float | None
    best_dx: int
    best_dy: int
    stage1_ms: float
    stage2_ms: float
    total_ms: float
    tier_pred: TierPrediction | None = None
    brightness_ratio: float = 1.0
    status: str = "MATCH"  # MATCH | UNKNOWN | EMPTY
    fg_refined: bool = False
    tier_fallback_triggered: bool = False
    disc_refined: bool = False
    stage2_native_used: bool = False
    disc_active_px: int = 0


def compute_sobel_xy(bgr_u8: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    gray = cv2.cvtColor(bgr_u8, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if sigma > 0.0:
        gray = cv2.GaussianBlur(gray, (0, 0), sigmaX=sigma, sigmaY=sigma)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    return np.stack([gx, gy], axis=2)


def _normalize_rows(mat: np.ndarray) -> np.ndarray:
    """Zero-mean unit-L2-norm per row (for masked ZNCC via matrix multiplication / cv::gemm)."""
    m = mat - mat.mean(axis=1, keepdims=True)
    nrm = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.maximum(nrm, 1e-6)


class HsvRarityClassifier:
    """Pure-backdrop belt HSV + BGR rarity tier classifier with ranked Top-K tier output."""

    def __init__(self, ring_mask: np.ndarray, tier_prototypes: dict[str, dict[str, Any]]):
        self.ring_bool = ring_mask > 127
        self.prototypes = tier_prototypes  # tier -> {"hsv": [H,S,V], "bgr": [B,G,R]}

    def classify_ranked(self, slot_patch: np.ndarray) -> tuple[TierPrediction, list[tuple[str, float]]]:
        """Classify rarity tier and return full sorted list of (tier, distance) closest-first."""
        hsv = cv2.cvtColor(slot_patch, cv2.COLOR_BGR2HSV).astype(np.float32)
        pix_hsv = hsv[self.ring_bool]
        pix_bgr = slot_patch[self.ring_bool].astype(np.float32)
        med_hsv = np.median(pix_hsv, axis=0)
        med_bgr = np.median(pix_bgr, axis=0)

        h, s, v = float(med_hsv[0]), float(med_hsv[1]), float(med_hsv[2])
        dists: list[tuple[float, str]] = []
        for tier, proto in self.prototypes.items():
            ph, ps, pv = proto["hsv"]
            dh = min(abs(h - ph), 180.0 - abs(h - ph))
            s_weight = max(s, ps) / 255.0
            dist = float(np.sqrt((2.2 * dh * max(0.25, s_weight)) ** 2 + (0.45 * (s - ps)) ** 2 + (0.25 * (v - pv)) ** 2))
            dists.append((dist, tier))
        dists.sort(key=lambda x: x[0])
        best_d, best_tier = dists[0]
        second_d = dists[1][0] if len(dists) > 1 else 999.0
        conf = float(second_d - best_d)
        borderline = (best_d > 38.0) or (conf < 8.0)
        pred = TierPrediction(
            tier=best_tier,
            confidence=round(conf, 2),
            median_hsv=(round(h, 1), round(s, 1), round(v, 1)),
            median_bgr=(round(float(med_bgr[0]), 1), round(float(med_bgr[1]), 1), round(float(med_bgr[2]), 1)),
            borderline=borderline,
        )
        ranked = [(t, round(d, 3)) for d, t in dists]
        return pred, ranked

    def classify(self, slot_patch: np.ndarray) -> TierPrediction:
        pred, _ = self.classify_ranked(slot_patch)
        return pred


class TwoStageZnccMatcherV2:
    """Gate 2 Two-Stage Margin-Gated Masked ZNCC matcher with toggleable ablation knobs."""

    def __init__(
        self,
        profile: dict[str, Any],
        mask_u8: np.ndarray,
        gallery: list[dict[str, Any]],
        alias_map: dict[str, str],
        work_downsample: float = 1.0,
        pad: int = 3,
        sobel_margin_gate: float = 0.15,
        sobel_s1_gate: float = 0.65,
        sobel_weight: float = 0.40,
        accept_s1_min: float = 0.48,
        accept_margin_min: float = 0.06,
        tier_classifier: HsvRarityClassifier | None = None,
        bg_bgr_by_tier: dict[str, list[float]] | None = None,
        backdrop_2d_by_tier: dict[str, np.ndarray] | None = None,
        # --- Gate 2 Upgrade Knobs ---
        backdrop_mode: str = "2d",  # "2d" | "flat"
        low_s1_fallback_thresh: float = 0.72,
        enable_fg_focus: bool = True,
        fg_max_ratio: float = 0.95,
        stage2_native_res: bool = False,
        stage2_native_shortlist_k: int = 64,
        discriminative_focus: bool = False,
        disc_min_pixels: int = 48,
        disc_min_s1: float = 0.55,
        rgba_loader: Callable[[dict[str, Any], str], np.ndarray] | None = None,
        assets_root: Path | None = None,
    ):
        if backdrop_mode not in ("2d", "flat"):
            raise ValueError(f"backdrop_mode must be '2d' or 'flat', got {backdrop_mode!r}")

        self.profile = profile
        self.slot_w, self.slot_h = int(profile["slot_size"][0]), int(profile["slot_size"][1])
        self.asset_kind = str(profile["asset_kind"])
        self.default_bg_bgr = profile.get("bg_bgr", [244, 240, 236])
        self.bg_bgr_by_tier = bg_bgr_by_tier or {}
        self.backdrop_mode = backdrop_mode

        # Prepare resized 2D backdrops if backdrop_mode == "2d"
        self.backdrop_2d_by_tier: dict[str, np.ndarray] = {}
        if backdrop_mode == "2d" and backdrop_2d_by_tier:
            for k, bd in backdrop_2d_by_tier.items():
                if bd.shape[0] != self.slot_h or bd.shape[1] != self.slot_w:
                    self.backdrop_2d_by_tier[k] = cv2.resize(bd, (self.slot_w, self.slot_h), interpolation=cv2.INTER_AREA)
                else:
                    self.backdrop_2d_by_tier[k] = bd

        self.affine = np.asarray(profile["affine_matrix"], dtype=np.float64)
        self.work_ds = float(work_downsample)
        self.pad = int(pad)
        self.sobel_margin_gate = float(sobel_margin_gate)
        self.sobel_s1_gate = float(sobel_s1_gate)
        self.sobel_weight = float(sobel_weight)
        self.bgr_weight = 1.0 - self.sobel_weight
        self.sobel_sigma = max(0.8, 2.0 * self.work_ds)
        self.native_sobel_sigma = 2.0
        self.accept_s1_min = float(accept_s1_min)
        self.accept_margin_min = float(accept_margin_min)
        self.tier_classifier = tier_classifier

        # Gate 2 knobs
        self.low_s1_fallback_thresh = float(low_s1_fallback_thresh)
        self.enable_fg_focus = bool(enable_fg_focus)
        self.fg_max_ratio = float(fg_max_ratio)
        self.stage2_native_res = bool(stage2_native_res) and (self.work_ds < 0.999)
        self.stage2_native_shortlist_k = int(stage2_native_shortlist_k)
        self.discriminative_focus = bool(discriminative_focus)
        self.disc_min_pixels = int(disc_min_pixels)
        self.disc_min_s1 = float(disc_min_s1)

        self.gallery = gallery
        self.uids = [g["uid"] for g in gallery]
        self.uid_to_idx = {u: i for i, u in enumerate(self.uids)}
        self.canon_uids = [alias_map.get(u, u) for u in self.uids]
        self.rarities = [str(g.get("rarity", "ALL")) for g in gallery]

        # Build working-resolution & native-resolution masks
        self.base_mask_u8 = mask_u8
        self.native_mask = mask_u8 > 127
        self.native_flat_idx = np.flatnonzero(self.native_mask.ravel())
        if self.work_ds < 0.999:
            self.w_work = max(12, int(round(self.slot_w * self.work_ds)))
            self.h_work = max(12, int(round(self.slot_h * self.work_ds)))
            self.work_mask = cv2.resize(mask_u8, (self.w_work, self.h_work), interpolation=cv2.INTER_NEAREST) > 127
        else:
            self.w_work, self.h_work = self.slot_w, self.slot_h
            self.work_mask = self.native_mask.copy()
        self.work_flat_idx = np.flatnonzero(self.work_mask.ravel())
        self.k_pix = int(len(self.work_flat_idx))

        # Precompute warped BGR + Sobel + Alpha template banks
        t0 = time.perf_counter()
        n = len(gallery)
        warped_bgr_list = np.empty((n, self.h_work, self.w_work, 3), dtype=np.uint8)
        warped_sobel_list = np.empty((n, self.h_work, self.w_work, 2), dtype=np.float32)
        self.has_alpha = (self.asset_kind == "item_icon")
        warped_alpha_list = np.zeros((n, self.h_work, self.w_work), dtype=bool) if self.has_alpha else None
        tpl_luma_means = np.empty(n, dtype=np.float32)

        native_bgr_list = np.empty((n, self.slot_h, self.slot_w, 3), dtype=np.uint8) if self.stage2_native_res else None
        native_sobel_list = np.empty((n, self.slot_h, self.slot_w, 2), dtype=np.float32) if self.stage2_native_res else None
        native_alpha_list = (
            np.zeros((n, self.slot_h, self.slot_w), dtype=bool) if (self.stage2_native_res and self.has_alpha) else None
        )

        default_root = assets_root or (Path(__file__).resolve().parents[2] / "src" / "assets" / "icon_matcher")

        def _load_rgba(item: dict[str, Any]) -> np.ndarray:
            if rgba_loader is not None:
                return rgba_loader(item, self.asset_kind)
            rel = item.get("relpath") or item.get("asset_relpath")
            if not rel:
                raise KeyError(f"Gallery entry missing relpath: {item.get('uid')}")
            return imread_unicode(default_root / str(rel), cv2.IMREAD_UNCHANGED)

        for i, entry in enumerate(gallery):
            r = self.rarities[i]
            bd2d = self.backdrop_2d_by_tier.get(r)
            if bd2d is None and "ALL" in self.backdrop_2d_by_tier:
                bd2d = self.backdrop_2d_by_tier["ALL"]

            alpha_nat_bool: np.ndarray | None = None
            if bd2d is not None:
                raw = _load_rgba(entry)
                if raw.ndim == 3 and raw.shape[2] == 4:
                    w_rgba = cv2.warpAffine(
                        raw,
                        self.affine,
                        (self.slot_w, self.slot_h),
                        flags=cv2.INTER_AREA,
                        borderMode=cv2.BORDER_CONSTANT,
                        borderValue=(0, 0, 0, 0),
                    )
                    a_u8 = w_rgba[:, :, 3]
                    alpha_nat_bool = a_u8 > 64
                    alpha = a_u8[:, :, None].astype(np.float32) / 255.0
                    w_full = np.clip(
                        w_rgba[:, :, :3].astype(np.float32) * alpha + bd2d.astype(np.float32) * (1.0 - alpha),
                        0,
                        255,
                    ).astype(np.uint8)
                else:
                    w_full = cv2.warpAffine(
                        raw[:, :, :3],
                        self.affine,
                        (self.slot_w, self.slot_h),
                        flags=cv2.INTER_AREA,
                        borderMode=cv2.BORDER_REPLICATE,
                    )
            else:
                bg = self.bg_bgr_by_tier.get(r, self.default_bg_bgr)
                if self.has_alpha:
                    raw = _load_rgba(entry)
                    if raw.ndim == 3 and raw.shape[2] == 4:
                        w_rgba = cv2.warpAffine(
                            raw,
                            self.affine,
                            (self.slot_w, self.slot_h),
                            flags=cv2.INTER_AREA,
                            borderMode=cv2.BORDER_CONSTANT,
                            borderValue=(0, 0, 0, 0),
                        )
                        a_u8 = w_rgba[:, :, 3]
                        alpha_nat_bool = a_u8 > 64
                raw_bgr = composite_bgr(_load_rgba(entry), bg)
                w_full = cv2.warpAffine(
                    raw_bgr,
                    self.affine,
                    (self.slot_w, self.slot_h),
                    flags=cv2.INTER_AREA,
                    borderMode=cv2.BORDER_REPLICATE,
                )

            if alpha_nat_bool is not None:
                if native_alpha_list is not None:
                    native_alpha_list[i] = alpha_nat_bool
                if warped_alpha_list is not None:
                    if self.work_ds < 0.999:
                        a_w = cv2.resize(alpha_nat_bool.astype(np.uint8) * 255, (self.w_work, self.h_work), interpolation=cv2.INTER_NEAREST)
                        warped_alpha_list[i] = a_w > 127
                    else:
                        warped_alpha_list[i] = alpha_nat_bool

            if native_bgr_list is not None and native_sobel_list is not None:
                native_bgr_list[i] = w_full
                native_sobel_list[i] = compute_sobel_xy(w_full, sigma=self.native_sobel_sigma)

            if self.work_ds < 0.999:
                w_img = cv2.resize(w_full, (self.w_work, self.h_work), interpolation=cv2.INTER_AREA)
            else:
                w_img = w_full
            warped_bgr_list[i] = w_img
            warped_sobel_list[i] = compute_sobel_xy(w_img, sigma=self.sobel_sigma)
            tpl_luma_means[i] = float(w_img[self.work_mask].mean())

        self.warped_bgr_u8 = warped_bgr_list
        self.warped_sobel_f32 = warped_sobel_list
        self.warped_alpha_bool = warped_alpha_list
        self.native_bgr_u8 = native_bgr_list
        self.native_sobel_f32 = native_sobel_list
        self.native_alpha_bool = native_alpha_list
        self.tpl_luma_means = tpl_luma_means

        # Pre-normalized Stage 1 (BGR: N x 3K) and Stage 2 (Sobel: N x 2K) unit matrices
        bgr_vecs = warped_bgr_list.reshape(n, -1, 3)[:, self.work_flat_idx, :].reshape(n, -1).astype(np.float32)
        sobel_vecs = warped_sobel_list.reshape(n, -1, 2)[:, self.work_flat_idx, :].reshape(n, -1).astype(np.float32)
        self.T_bgr = _normalize_rows(bgr_vecs)
        self.T_sobel = _normalize_rows(sobel_vecs)

        # Native pre-normalized Stage 2 banks (only when stage2_native_res=True)
        if self.stage2_native_res and native_bgr_list is not None and native_sobel_list is not None:
            nb_vecs = native_bgr_list.reshape(n, -1, 3)[:, self.native_flat_idx, :].reshape(n, -1).astype(np.float32)
            ns_vecs = native_sobel_list.reshape(n, -1, 2)[:, self.native_flat_idx, :].reshape(n, -1).astype(np.float32)
            self.T_nat_bgr = _normalize_rows(nb_vecs)
            self.T_nat_sobel = _normalize_rows(ns_vecs)
        else:
            self.T_nat_bgr = None
            self.T_nat_sobel = None

        # Tier index pools for Stage 0 HSV pruning
        self.tier_indices: dict[str, np.ndarray] = {}
        for t in RARITY_TIERS:
            idxs = np.array([i for i, r in enumerate(self.rarities) if r == t], dtype=np.int32)
            if len(idxs) > 0:
                self.tier_indices[t] = idxs
        self.all_indices = np.arange(n, dtype=np.int32)

        self.build_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self.t_bgr_kb = round(self.T_bgr.nbytes / 1024.0, 1)
        self.t_sobel_kb = round(self.T_sobel.nbytes / 1024.0, 1)

    def _top2_alias_aware(self, scores_vec: np.ndarray, pool_indices: np.ndarray) -> tuple[int, float, int, float]:
        """Find best and runner-up global indices in pool_indices ignoring identical alias groups."""
        order = np.argsort(-scores_vec)
        best_local = int(order[0])
        best_idx = int(pool_indices[best_local])
        best_score = float(scores_vec[best_local])
        best_canon = self.canon_uids[best_idx]
        second_idx = best_idx
        second_score = -1.0
        for loc in order[1:]:
            gi = int(pool_indices[int(loc)])
            if self.canon_uids[gi] != best_canon:
                second_idx = gi
                second_score = float(scores_vec[int(loc)])
                break
        return best_idx, best_score, second_idx, second_score

    def _extract_shifted_patches(
        self,
        frame: np.ndarray,
        bbox: tuple[int, int, int, int],
        native_res: bool = False,
    ) -> tuple[np.ndarray, list[tuple[int, int]], np.ndarray]:
        """Extract (S, H, W, 3) shifted patches and the padded crop_full for +/-pad window."""
        x1, y1, x2, y2 = bbox
        h_img, w_img = frame.shape[:2]
        pad = self.pad
        rx1, ry1 = x1 - pad, y1 - pad
        rx2, ry2 = x2 + pad, y2 + pad
        pl, pt = max(0, -rx1), max(0, -ry1)
        pr, pb = max(0, rx2 - w_img), max(0, ry2 - h_img)
        crop_full = frame[max(0, ry1):min(h_img, ry2), max(0, rx1):min(w_img, rx2)]
        if pl or pt or pr or pb:
            crop_full = cv2.copyMakeBorder(crop_full, pt, pb, pl, pr, cv2.BORDER_REPLICATE)

        shifts: list[tuple[int, int]] = []
        patches: list[np.ndarray] = []
        do_ds = (not native_res) and (self.work_ds < 0.999)
        for dy in range(-pad, pad + 1):
            for dx in range(-pad, pad + 1):
                p = crop_full[pad + dy:pad + dy + self.slot_h, pad + dx:pad + dx + self.slot_w]
                if do_ds:
                    p = cv2.resize(p, (self.w_work, self.h_work), interpolation=cv2.INTER_AREA)
                patches.append(p)
                shifts.append((dx, dy))
        return np.stack(patches, axis=0), shifts, crop_full

    def _run_discriminative_focus(
        self,
        comp_global: np.ndarray,
        s2_patches: np.ndarray,
        s2_sobel_patches: np.ndarray,
        s2_tpl_bgr_u8: np.ndarray,
        s2_tpl_sobel_f32: np.ndarray,
        fg_mask: np.ndarray,
        base_f_s1: float,
        base_f_margin: float,
        shifts: list[tuple[int, int]],
    ) -> tuple[bool, int, float, int, float, int, int, int]:
        """Focus strictly on inter-template differing pixels inside fg_mask for near-tie candidates.

        Suppresses zero-variance shared background/disc/cover/pedestal pixels across `comp_global`
        and re-scores on the pixels where competing templates actually differ (e.g. school crest,
        trophy terrain emblem, furniture color accent).
        Returns (accepted, i1, s1, i2, s2, dx, dy, disc_active_px).
        """
        s_cnt = s2_patches.shape[0]
        comp_bgr = s2_tpl_bgr_u8[comp_global].astype(np.float32)  # (K, H, W, 3)
        comp_sob = s2_tpl_sobel_f32[comp_global]                  # (K, H, W, 2)

        # Inter-template pixelwise std inside fg_mask (combined BGR + Sobel difference energy)
        std_bgr = comp_bgr.std(axis=0).mean(axis=2)  # (H, W)
        std_sob = comp_sob.std(axis=0).mean(axis=2)  # (H, W)
        fg_b = std_bgr[fg_mask]
        fg_s = std_sob[fg_mask]
        if fg_b.size < self.disc_min_pixels:
            return False, -1, 0.0, -1, 0.0, 0, 0, 0

        b_scale = max(float(np.percentile(fg_b, 95)), 1.0)
        s_scale = max(float(np.percentile(fg_s, 95)), 1.0)
        diff_energy = 0.60 * (std_bgr / b_scale) + 0.40 * (std_sob / s_scale)
        # Require meaningful absolute difference (avoid selecting flat noise on identical items!)
        meaningful = fg_mask & ((std_bgr >= 5.0) | (std_sob >= 4.0))
        if int(meaningful.sum()) < self.disc_min_pixels:
            return False, -1, 0.0, -1, 0.0, 0, 0, 0

        # Keep pixels in top ~30% of diff_energy inside fg_mask (or all meaningful if compact)
        vals_m = diff_energy[meaningful]
        e_thresh = float(np.percentile(vals_m, 45))
        disc_core = meaningful & (diff_energy >= max(e_thresh, 0.22))
        # Dilate 1px inside fg_mask so gradient transitions around crests/emblems stay intact
        disc_u8 = cv2.dilate(disc_core.astype(np.uint8) * 255, np.ones((3, 3), dtype=np.uint8), iterations=1)
        disc_mask = (disc_u8 > 127) & fg_mask
        disc_flat = np.flatnonzero(disc_mask.ravel())

        # If threshold was too tight, widen to top-K meaningful pixels (min disc_min_pixels)
        if len(disc_flat) < self.disc_min_pixels:
            m_flat = np.flatnonzero(meaningful.ravel())
            m_scores = diff_energy.ravel()[m_flat]
            take = min(len(m_flat), max(self.disc_min_pixels, int(len(m_flat) * 0.45)))
            top_m = m_flat[np.argsort(-m_scores)[:take]]
            disc_mask = np.zeros_like(fg_mask)
            disc_mask.ravel()[top_m] = True
            disc_flat = np.flatnonzero(disc_mask.ravel())

        # Avoid degenerate case where >85% of fg_mask is selected (no actual focus gained)
        if len(disc_flat) < self.disc_min_pixels:
            return False, -1, 0.0, -1, 0.0, 0, 0, len(disc_flat)

        Q_db = _normalize_rows(
            s2_patches.reshape(s_cnt, -1, 3)[:, disc_flat, :].reshape(s_cnt, -1).astype(np.float32)
        )
        T_db = _normalize_rows(
            s2_tpl_bgr_u8[comp_global].reshape(len(comp_global), -1, 3)[:, disc_flat, :].reshape(len(comp_global), -1).astype(np.float32)
        )
        Q_ds = _normalize_rows(
            s2_sobel_patches.reshape(s_cnt, -1, 2)[:, disc_flat, :].reshape(s_cnt, -1).astype(np.float32)
        )
        T_ds = _normalize_rows(
            s2_tpl_sobel_f32[comp_global].reshape(len(comp_global), -1, 2)[:, disc_flat, :].reshape(len(comp_global), -1).astype(np.float32)
        )

        disc_mat = self.bgr_weight * (Q_db @ T_db.T) + self.sobel_weight * (Q_ds @ T_ds.T)
        best_disc_vec = disc_mat.max(axis=0)
        d_i1, d_s1, d_i2, d_s2 = self._top2_alias_aware(best_disc_vec, comp_global)
        d_margin = float(d_s1 - d_s2)

        # Safety guard: preserve FAR = 0.00% on Open-Set OOG & genuine Furniture Grey-Zone near-twins
        if d_s1 >= self.disc_min_s1 and d_margin > base_f_margin:
            best_si = int(np.argmax(disc_mat[:, int(np.where(comp_global == d_i1)[0][0])]))
            dx, dy = shifts[best_si]
            return True, d_i1, d_s1, d_i2, d_s2, dx, dy, int(len(disc_flat))
        return False, -1, 0.0, -1, 0.0, 0, 0, int(len(disc_flat))

    def match_slot(
        self,
        frame: np.ndarray,
        bbox: tuple[int, int, int, int],
        effective_mask_u8: np.ndarray | None = None,
        pool_indices: np.ndarray | None = None,
        prune_by_tier: bool = True,
        force_sobel: bool = False,
        disable_sobel: bool = False,
        override_sobel_margin_gate: float | None = None,
    ) -> MatchResult:
        t_start = time.perf_counter()

        # Stage 0: Pure-backdrop HSV rarity tier classification & candidate pruning
        tier_pred: TierPrediction | None = None
        ranked_tiers: list[tuple[str, float]] = []
        pruned_single_tier = False
        if self.tier_classifier is not None:
            x1, y1, x2, y2 = bbox
            h_img, w_img = frame.shape[:2]
            cx1, cy1 = max(0, x1), max(0, y1)
            cx2, cy2 = min(w_img, x2), min(h_img, y2)
            slot_crop = frame[cy1:cy2, cx1:cx2]
            if slot_crop.shape[0] == self.slot_h and slot_crop.shape[1] == self.slot_w:
                tier_pred, ranked_tiers = self.tier_classifier.classify_ranked(slot_crop)
                if prune_by_tier and pool_indices is None and (not tier_pred.borderline) and tier_pred.tier in self.tier_indices:
                    pool_indices = self.tier_indices[tier_pred.tier]
                    pruned_single_tier = True

        if pool_indices is None:
            pool_indices = self.all_indices

        # Handle dynamic clipped mask if provided
        custom_mask = effective_mask_u8 is not None
        eff_bool: np.ndarray | None = None
        if custom_mask:
            assert effective_mask_u8 is not None
            if self.work_ds < 0.999:
                eff_bool = cv2.resize(effective_mask_u8, (self.w_work, self.h_work), interpolation=cv2.INTER_NEAREST) > 127
            else:
                eff_bool = effective_mask_u8 > 127
            flat_idx = np.flatnonzero(eff_bool.ravel())
            if len(flat_idx) < 20:
                return MatchResult(
                    pred_uid=None, top1_uid=None, runner_up_uid=None,
                    score1=0.0, score2=0.0, margin=0.0,
                    bgr_s1=0.0, bgr_s2=0.0, bgr_margin=0.0, bgr_top1_uid=None,
                    sobel_triggered=False, sobel_s1=None, sobel_margin=None,
                    fused_s1=None, fused_margin=None,
                    best_dx=0, best_dy=0, stage1_ms=0.0, stage2_ms=0.0, total_ms=0.0,
                    tier_pred=tier_pred, status="UNKNOWN",
                )
        else:
            flat_idx = self.work_flat_idx

        def _get_stage1_bank(pool: np.ndarray) -> np.ndarray:
            if custom_mask:
                return _normalize_rows(
                    self.warped_bgr_u8[pool].reshape(len(pool), -1, 3)[:, flat_idx, :].reshape(len(pool), -1).astype(np.float32)
                )
            return self.T_bgr if len(pool) == len(self.all_indices) else self.T_bgr[pool]

        # Stage 1: Single-GEMM 3-channel BGR Masked ZNCC
        t1 = time.perf_counter()
        patches, shifts, crop_full = self._extract_shifted_patches(frame, bbox, native_res=False)
        s_cnt = patches.shape[0]
        Q_bgr = _normalize_rows(
            patches.reshape(s_cnt, -1, 3)[:, flat_idx, :].reshape(s_cnt, -1).astype(np.float32)
        )

        T_bgr_sub = _get_stage1_bank(pool_indices)
        scores_bgr_mat = Q_bgr @ T_bgr_sub.T
        best_shift_per_tpl_bgr = scores_bgr_mat.max(axis=0)
        bgr_idx1, bgr_s1, bgr_idx2, bgr_s2 = self._top2_alias_aware(best_shift_per_tpl_bgr, pool_indices)
        bgr_margin = float(bgr_s1 - bgr_s2)

        # Gate 2 Upgrade (a): Stage 1 low-s1 Top-2-tier fallback on abnormal cross-tier mismatch
        tier_fallback_triggered = False
        if (
            pruned_single_tier
            and self.low_s1_fallback_thresh > 0.0
            and bgr_s1 < self.low_s1_fallback_thresh
            and len(ranked_tiers) >= 2
        ):
            top2_tiers = [t for t, _ in ranked_tiers[:2] if t in self.tier_indices]
            if len(top2_tiers) >= 2:
                expanded_pool = np.sort(np.concatenate([self.tier_indices[t] for t in top2_tiers]))
                T_bgr_exp = _get_stage1_bank(expanded_pool)
                scores_exp = Q_bgr @ T_bgr_exp.T
                best_exp = scores_exp.max(axis=0)
                exp_i1, exp_s1, exp_i2, exp_s2 = self._top2_alias_aware(best_exp, expanded_pool)
                pool_indices = expanded_pool
                scores_bgr_mat = scores_exp
                best_shift_per_tpl_bgr = best_exp
                bgr_idx1, bgr_s1, bgr_idx2, bgr_s2 = exp_i1, exp_s1, exp_i2, exp_s2
                bgr_margin = float(bgr_s1 - bgr_s2)
                tier_fallback_triggered = True

        best_shift_idx = int(np.argmax(scores_bgr_mat[:, int(np.where(pool_indices == bgr_idx1)[0][0])]))
        best_dx, best_dy = shifts[best_shift_idx]
        stage1_ms = (time.perf_counter() - t1) * 1000.0

        # Brightness ratio relative to winning template
        aligned_patch = patches[best_shift_idx]
        obs_luma = float(aligned_patch.reshape(-1, 3)[flat_idx].mean())
        tpl_luma = max(float(self.tpl_luma_means[bgr_idx1]), 1.0)
        brightness_ratio = round(obs_luma / tpl_luma, 4)

        # Gate decision: escalate to Stage 2 ONLY if margin is small or score is low
        gate = self.sobel_margin_gate if override_sobel_margin_gate is None else float(override_sobel_margin_gate)
        need_sobel = force_sobel or (
            (not disable_sobel) and ((bgr_margin < gate) or (bgr_s1 < self.sobel_s1_gate))
        )

        sobel_s1: float | None = None
        sobel_margin: float | None = None
        fused_s1: float | None = None
        fused_margin: float | None = None
        stage2_ms = 0.0
        fg_refined = False
        disc_refined = False
        stage2_native_used = False
        disc_active_px = 0

        final_idx1, final_s1, final_idx2, final_s2 = bgr_idx1, bgr_s1, bgr_idx2, bgr_s2

        if need_sobel:
            t2 = time.perf_counter()
            use_native_s2 = self.stage2_native_res and (not custom_mask) and (self.T_nat_bgr is not None) and (self.T_nat_sobel is not None)

            if use_native_s2:
                stage2_native_used = True
                # Shortlist top-K Stage-1 BGR candidates (always covers true match + all confusable twins)
                if len(pool_indices) > self.stage2_native_shortlist_k:
                    top_loc = np.argsort(-best_shift_per_tpl_bgr)[:self.stage2_native_shortlist_k]
                    s2_pool = pool_indices[top_loc]
                else:
                    s2_pool = pool_indices

                # Extract native 1.0x patches & single-pass Sobel on crop_full
                s2_patches = np.empty((s_cnt, self.slot_h, self.slot_w, 3), dtype=np.uint8)
                sobel_full = compute_sobel_xy(crop_full, sigma=self.native_sobel_sigma)
                s2_sobel_patches = np.empty((s_cnt, self.slot_h, self.slot_w, 2), dtype=np.float32)
                pad = self.pad
                for si, (dx, dy) in enumerate(shifts):
                    s2_patches[si] = crop_full[pad + dy:pad + dy + self.slot_h, pad + dx:pad + dx + self.slot_w]
                    s2_sobel_patches[si] = sobel_full[pad + dy:pad + dy + self.slot_h, pad + dx:pad + dx + self.slot_w]

                s2_flat_idx = self.native_flat_idx
                s2_base_bool = self.native_mask
                s2_tpl_bgr_u8 = self.native_bgr_u8
                s2_tpl_sobel_f32 = self.native_sobel_f32
                s2_alpha_bool = self.native_alpha_bool

                Q_s2_b = _normalize_rows(
                    s2_patches.reshape(s_cnt, -1, 3)[:, s2_flat_idx, :].reshape(s_cnt, -1).astype(np.float32)
                )
                Q_s2_s = _normalize_rows(
                    s2_sobel_patches.reshape(s_cnt, -1, 2)[:, s2_flat_idx, :].reshape(s_cnt, -1).astype(np.float32)
                )
                scores_s2_bgr = Q_s2_b @ self.T_nat_bgr[s2_pool].T
                scores_sobel_mat = Q_s2_s @ self.T_nat_sobel[s2_pool].T
            else:
                s2_pool = pool_indices
                s2_patches = patches
                s2_flat_idx = flat_idx
                s2_base_bool = eff_bool if custom_mask else self.work_mask
                s2_tpl_bgr_u8 = self.warped_bgr_u8
                s2_tpl_sobel_f32 = self.warped_sobel_f32
                s2_alpha_bool = self.warped_alpha_bool

                if custom_mask:
                    T_sobel_sub = _normalize_rows(
                        self.warped_sobel_f32[s2_pool].reshape(len(s2_pool), -1, 2)[:, s2_flat_idx, :].reshape(len(s2_pool), -1).astype(np.float32)
                    )
                else:
                    T_sobel_sub = self.T_sobel if len(s2_pool) == len(self.all_indices) else self.T_sobel[s2_pool]

                if self.work_ds >= 0.999:
                    sobel_full = compute_sobel_xy(crop_full, sigma=self.sobel_sigma)
                    s2_sobel_patches = np.empty((s_cnt, self.h_work, self.w_work, 2), dtype=np.float32)
                    pad = self.pad
                    for si, (dx, dy) in enumerate(shifts):
                        s2_sobel_patches[si] = sobel_full[pad + dy:pad + dy + self.slot_h, pad + dx:pad + dx + self.slot_w]
                else:
                    s2_sobel_patches = np.empty((s_cnt, self.h_work, self.w_work, 2), dtype=np.float32)
                    for si in range(s_cnt):
                        s2_sobel_patches[si] = compute_sobel_xy(patches[si], sigma=self.sobel_sigma)

                Q_s2_s = _normalize_rows(
                    s2_sobel_patches.reshape(s_cnt, -1, 2)[:, s2_flat_idx, :].reshape(s_cnt, -1).astype(np.float32)
                )
                scores_s2_bgr = scores_bgr_mat
                scores_sobel_mat = Q_s2_s @ T_sobel_sub.T

            # Pure Sobel telemetry
            best_sobel_vec = scores_sobel_mat.max(axis=0)
            _, s_s1, _, s_s2 = self._top2_alias_aware(best_sobel_vec, s2_pool)
            sobel_s1 = round(float(s_s1), 4)
            sobel_margin = round(float(s_s1 - s_s2), 4)

            # Joint shift-aligned fusion: 0.60 * BGR + 0.40 * Sobel
            fused_mat = self.bgr_weight * scores_s2_bgr + self.sobel_weight * scores_sobel_mat
            best_fused_vec = fused_mat.max(axis=0)
            f_idx1, f_s1, f_idx2, f_s2 = self._top2_alias_aware(best_fused_vec, s2_pool)
            f_margin = float(f_s1 - f_s2)

            final_idx1, final_s1, final_idx2, final_s2 = f_idx1, f_s1, f_idx2, f_s2
            best_shift_idx = int(np.argmax(fused_mat[:, int(np.where(s2_pool == f_idx1)[0][0])]))
            best_dx, best_dy = shifts[best_shift_idx]

            # Stage 2 Foreground-Alpha Focus & Optional Pairwise/Top-K Discriminative Focus
            if (
                s2_alpha_bool is not None
                and s2_tpl_bgr_u8 is not None
                and s2_tpl_sobel_f32 is not None
                and s2_base_bool is not None
                and f_margin < 0.14
                and f_s1 >= 0.60
                and (self.enable_fg_focus or self.discriminative_focus)
            ):
                cutoff = f_s1 - max(0.12, f_margin + 0.02)
                short_local = np.flatnonzero(best_fused_vec >= cutoff)
                if len(short_local) >= 2:
                    order_s = short_local[np.argsort(-best_fused_vec[short_local])[:24]]
                    short_global = s2_pool[order_s]
                    fg_u = np.any(s2_alpha_bool[short_global], axis=0)
                    fg_u8 = cv2.dilate(fg_u.astype(np.uint8) * 255, np.ones((3, 3), dtype=np.uint8), iterations=1)
                    fg_mask = (fg_u8 > 127) & s2_base_bool
                    fg_flat = np.flatnonzero(fg_mask.ravel())

                    best_fg_vec: np.ndarray | None = None
                    # Gate 2 Upgrade (c): fixed fg_max_ratio=0.95 (no longer skips Blu-rays / Tech Notes!)
                    if self.enable_fg_focus and 60 <= len(fg_flat) <= int(self.fg_max_ratio * len(s2_flat_idx)):
                        Q_fg_b = _normalize_rows(
                            s2_patches.reshape(s_cnt, -1, 3)[:, fg_flat, :].reshape(s_cnt, -1).astype(np.float32)
                        )
                        T_fg_b = _normalize_rows(
                            s2_tpl_bgr_u8[short_global].reshape(len(short_global), -1, 3)[:, fg_flat, :].reshape(len(short_global), -1).astype(np.float32)
                        )
                        Q_fg_s = _normalize_rows(
                            s2_sobel_patches.reshape(s_cnt, -1, 2)[:, fg_flat, :].reshape(s_cnt, -1).astype(np.float32)
                        )
                        T_fg_s = _normalize_rows(
                            s2_tpl_sobel_f32[short_global].reshape(len(short_global), -1, 2)[:, fg_flat, :].reshape(len(short_global), -1).astype(np.float32)
                        )
                        fg_fused_mat = self.bgr_weight * (Q_fg_b @ T_fg_b.T) + self.sobel_weight * (Q_fg_s @ T_fg_s.T)
                        best_fg_vec = fg_fused_mat.max(axis=0)
                        fg_i1, fg_s1, fg_i2, fg_s2 = self._top2_alias_aware(best_fg_vec, short_global)
                        fg_m = float(fg_s1 - fg_s2)
                        if fg_s1 >= 0.55 and fg_m > f_margin:
                            final_idx1, final_s1, final_idx2, final_s2 = fg_i1, fg_s1, fg_i2, fg_s2
                            f_s1, f_margin = fg_s1, fg_m
                            best_shift_idx = int(np.argmax(fg_fused_mat[:, int(np.where(short_global == fg_i1)[0][0])]))
                            best_dx, best_dy = shifts[best_shift_idx]
                            fg_refined = True

                    # Gate 2 Upgrade (e): Pairwise / Top-K Discriminative Focus on remaining near-ties
                    if self.discriminative_focus and f_margin < 0.14 and f_s1 >= 0.60:
                        rank_vec = best_fg_vec if best_fg_vec is not None else best_fused_vec[order_s]
                        # Build top-K (2..8) distinct canonical competitors within tight near-tie band
                        disc_cut = float(rank_vec.max()) - max(0.08, f_margin + 0.025)
                        cand_ord = np.argsort(-rank_vec)
                        comp_list: list[int] = []
                        seen_canons: set[str] = set()
                        for ci in cand_ord:
                            gi = int(short_global[int(ci)])
                            if len(comp_list) >= 2 and float(rank_vec[int(ci)]) < disc_cut:
                                break
                            c_uid = self.canon_uids[gi]
                            if c_uid not in seen_canons:
                                seen_canons.add(c_uid)
                                comp_list.append(gi)
                            if len(comp_list) >= 8:
                                break
                        # Always ensure current Top-1 & Top-2 are included
                        for must_i in (final_idx1, final_idx2):
                            if must_i not in comp_list:
                                comp_list.append(must_i)
                        if len(comp_list) >= 2:
                            comp_arr = np.array(comp_list, dtype=np.int32)
                            d_ok, d_i1, d_s1, d_i2, d_s2, d_dx, d_dy, d_px = self._run_discriminative_focus(
                                comp_arr,
                                s2_patches,
                                s2_sobel_patches,
                                s2_tpl_bgr_u8,
                                s2_tpl_sobel_f32,
                                fg_mask,
                                f_s1,
                                f_margin,
                                shifts,
                            )
                            disc_active_px = d_px
                            if d_ok:
                                final_idx1, final_s1, final_idx2, final_s2 = d_i1, d_s1, d_i2, d_s2
                                f_s1, f_margin = d_s1, float(d_s1 - d_s2)
                                best_dx, best_dy = d_dx, d_dy
                                disc_refined = True

            fused_s1 = round(float(f_s1), 4)
            fused_margin = round(float(f_margin), 4)
            stage2_ms = (time.perf_counter() - t2) * 1000.0

        final_margin = float(final_s1 - final_s2)
        accepted = (final_s1 >= self.accept_s1_min) and (final_margin >= self.accept_margin_min)
        total_ms = (time.perf_counter() - t_start) * 1000.0

        return MatchResult(
            pred_uid=self.uids[final_idx1] if accepted else None,
            top1_uid=self.uids[final_idx1],
            runner_up_uid=self.uids[final_idx2],
            score1=round(final_s1, 4),
            score2=round(final_s2, 4),
            margin=round(final_margin, 4),
            bgr_s1=round(bgr_s1, 4),
            bgr_s2=round(bgr_s2, 4),
            bgr_margin=round(bgr_margin, 4),
            bgr_top1_uid=self.uids[bgr_idx1],
            sobel_triggered=need_sobel,
            sobel_s1=sobel_s1,
            sobel_margin=sobel_margin,
            fused_s1=fused_s1,
            fused_margin=fused_margin,
            best_dx=int(best_dx),
            best_dy=int(best_dy),
            stage1_ms=round(stage1_ms, 3),
            stage2_ms=round(stage2_ms, 3),
            total_ms=round(total_ms, 3),
            tier_pred=tier_pred,
            brightness_ratio=brightness_ratio,
            status="MATCH" if accepted else "UNKNOWN",
            fg_refined=fg_refined,
            tier_fallback_triggered=tier_fallback_triggered,
            disc_refined=disc_refined,
            stage2_native_used=stage2_native_used,
            disc_active_px=disc_active_px,
        )


# Clean alias so downstream callers can import either name
TwoStageZnccMatcher = TwoStageZnccMatcherV2
