"""Deterministic pure-geometry static masks and HSV rarity belt helpers.

All static masks are synthesized procedurally at runtime (uint8, 0/255) to avoid
residual-based hole-punching and per-server mask duplication:
- ``qf_cand`` (96x82): 2,723 active px (QF/FRR candidate and assistant cards).
- ``qf_bottom`` (88x78): 2,619 active px (QF 4+2 bottom squad slots).
- ``frr_bottom`` (84x74): 2,322 active px (FRR 6+4 bottom squad slots).
- ``lesson_student`` (68x60): 1,758 active px (Lesson 3x3 and detail portraits).
- ``crafting`` (124x98): 4,243 active px (Crafting Phase 1-3 material slots).
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


def para(
    w: int,
    h: int,
    xl_t: float,
    xl_b: float,
    xr_t: float,
    xr_b: float,
    yt: int,
    yb: int,
) -> np.ndarray:
    """Return a uint8 (0/255) parallelogram mask interpolating left/right X edges."""
    yy, xx = np.mgrid[0:h, 0:w]
    t = (yy - yt) / float(max(1, yb - yt))
    xl = xl_t + (xl_b - xl_t) * t
    xr = xr_t + (xr_b - xr_t) * t
    return np.where((yy >= yt) & (yy < yb) & (xx >= xl) & (xx < xr), 255, 0).astype(np.uint8)


def cut_rect(mask: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> np.ndarray:
    """Zero out axis-aligned rectangle ``[y1:y2, x1:x2]`` in-place and return mask."""
    h, w = mask.shape[:2]
    mask[max(0, y1):min(h, y2), max(0, x1):min(w, x2)] = 0
    return mask


def cut_circle(mask: np.ndarray, cx: float, cy: float, r: float) -> np.ndarray:
    """Zero out circular cutout centered at ``(cx, cy)`` with radius ``r`` in-place."""
    h, w = mask.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    mask[((xx - cx) ** 2 + (yy - cy) ** 2) <= (r ** 2)] = 0
    return mask


def build_static_masks() -> dict[str, np.ndarray]:
    """Build all finalized deterministic geometry static masks (uint8 0/255)."""
    # 1. qf_cand (96x82, shared by QF/FRR candidate & assistant) -> 2,723 px
    m_qf_cand = para(96, 82, 13, 6, 85, 79, 22, 67)
    cut_rect(m_qf_cand, 0, 54, 26, 82)
    cut_rect(m_qf_cand, 60, 54, 96, 82)
    cut_rect(m_qf_cand, 74, 0, 96, 25)

    # 2. qf_bottom (88x78, QF 4+2 bottom slots) -> 2,619 px
    m_qf_bottom = para(88, 78, 11, 4, 83, 77, 23, 68)
    cut_rect(m_qf_bottom, 0, 51, 24, 78)
    cut_rect(m_qf_bottom, 59, 51, 88, 78)

    # 3. frr_bottom (84x74, FRR 6+4 bottom slots) -> 2,322 px
    m_frr_bottom = para(84, 74, 10, 4, 79, 73, 22, 64)
    cut_rect(m_frr_bottom, 0, 48, 23, 74)
    cut_rect(m_frr_bottom, 56, 48, 84, 74)

    # 4. lesson_student (68x60, Lesson 3x3 & detail) -> 1,758 px
    m_lesson_student = para(68, 60, 15, 8, 62, 56, 6, 52)
    cut_rect(m_lesson_student, 42, 33, 68, 60)  # bottom-right heart/rank badge
    cut_rect(m_lesson_student, 0, 38, 17, 60)   # bottom-left rounded card bevel
    cut_rect(m_lesson_student, 0, 0, 18, 10)    # top-left rounded card corner
    cut_rect(m_lesson_student, 60, 0, 68, 11)   # top-right rounded card corner

    # 5. crafting (124x98, Design A+) -> 4,243 px
    # Clears bottom quantity bar (y >= 67) and both top-right red '-' and blue
    # interactive smiley badges via two tight circular cutouts.
    m_crafting = para(124, 98, 23, 13, 113, 103, 10, 67)
    cut_circle(m_crafting, 108, 14, 24)
    cut_circle(m_crafting, 95, 21, 18)

    return {
        "qf_cand": m_qf_cand,
        "qf_bottom": m_qf_bottom,
        "frr_bottom": m_frr_bottom,
        "lesson_student": m_lesson_student,
        "crafting": m_crafting,
    }


def load_mask_png(path: Path) -> np.ndarray:
    """Load a single-channel binary mask PNG (Unicode-safe on Windows)."""
    buf = np.fromfile(str(path), dtype=np.uint8)
    mask = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
    if mask is None:
        raise FileNotFoundError(f"Failed to load mask PNG: {path}")
    return np.where(mask > 127, 255, 0).astype(np.uint8)


def ensure_720p(frame: np.ndarray) -> np.ndarray:
    """Return ``frame`` normalized to the canonical 1280x720 BGR resolution."""
    if frame is None:
        raise ValueError("Input frame is None.")
    h, w = frame.shape[:2]
    if w == 1280 and h == 720:
        return frame
    interp = cv2.INTER_AREA if (w > 1280 or h > 720) else cv2.INTER_LINEAR
    return cv2.resize(frame, (1280, 720), interpolation=interp)
