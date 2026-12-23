"""Single-frame canonical 1280x720 detectors for Blue Archive student progression.

All callers pass canonical 1280x720 BGR frames (via ``baas.get_canonical_frame()``).
Pixel/color checks delegate to ``core.color`` stateless region primitives.
Zero ``gui.*`` imports and zero ``time.sleep()`` calls.
"""

from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Any, Protocol

import cv2
import numpy as np

from core import color
from core.matcher.catalog import IconCatalog, get_matcher_bank, normalize_lookup_key
from core.student_status.schema import (
    EquipmentSlotStatus,
    FavoriteItemStatus,
    SkillStatus,
    SkillsBlock,
    StudentStats,
    StudentStatusRecord,
    TalentStatus,
    UniqueWeaponStatus,
    validate_student_record,
)

# ---------------------------------------------------------------------------
# Calibrated canonical 1280x720 UI coordinates (shared across CN / Global / JP)
# ---------------------------------------------------------------------------

LOBBY_STUDENTS_BTN_XY: tuple[int, int] = (326, 655)
ROSTER_ALL_TAB_XY: tuple[int, int] = (445, 115)
ROSTER_FILTER_BTN_XY: tuple[int, int] = (1010, 115)
ROSTER_FIRST_CARD_XY: tuple[int, int] = (140, 295)
DETAIL_NEXT_ARROW_XY: tuple[int, int] = (1256, 382)

# Pure opaque interiors strictly excluding animated golden stars (x>=265) and Live2D edges.
DETAIL_NAME_CHANGE_ROI: tuple[int, int, int, int] = (74, 560, 255, 588)
DETAIL_STATS_BOX_ROI: tuple[int, int, int, int] = (678, 224, 1085, 286)
DETAIL_RIGHT_PANEL_ROI: tuple[int, int, int, int] = (668, 218, 1205, 642)

# Right-aligned golden student stars (1*..5*, rightmost -> leftmost) at y=576.
GOLDEN_STAR_Y = 576
GOLDEN_STAR_XS: tuple[int, ...] = (327, 313, 299, 285, 271)

# Right-aligned cyan Unique Weapon stars (1*..4*, rightmost -> leftmost) at y=521.
UW_STAR_Y = 521
UW_STAR_XS: tuple[int, ...] = (1077, 1061, 1044, 1028)

SKILL_CARD_XS: tuple[tuple[int, int], ...] = (
    (674, 780),
    (784, 888),
    (892, 996),
    (1000, 1104),
)

# Three regular equipment slots: (card_x1, card_x2, e_badge_x1, e_badge_x2), pitch=93 px.
EQUIP_SLOT_SPECS: tuple[tuple[int, int, int, int], ...] = (
    (678, 772, 759, 772),
    (771, 865, 852, 865),
    (864, 958, 945, 958),
)
FAVORITE_ITEM_X1 = 957
FAVORITE_ITEM_X2 = 1051

# Authentic in-game OCR keywords preserved in original languages.
MAX_KEYWORDS: tuple[str, ...] = ("MAX", "最大值", "最大", "최대")
_PARENS_RE = re.compile(r"[\(\（\[\【]")

# Precomputed circular core/ring masks for 17x17 cyan UW star verification.
_UW_YY, _UW_XX = np.ogrid[:17, :17]
_UW_DIST2 = (_UW_XX - 8) ** 2 + (_UW_YY - 8) ** 2
_UW_CORE_MASK = _UW_DIST2 <= 2.5 ** 2
_UW_RING_MASK = (_UW_DIST2 > 3.0 ** 2) & (_UW_DIST2 <= 7.8 ** 2)


class OcrCallable(Protocol):
    """Minimal callable interface for single-line OCR on a cropped BGR image."""

    def __call__(
        self,
        crop_bgr: np.ndarray,
        *,
        language: str,
        candidates: str = "",
        filter_score: float = 0.15,
        log_info: str = "",
    ) -> str: ...


class _SilentLogger:
    """No-op logger suppressing per-crop OCR spam during batch roster scans."""

    def info(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warning(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def error(self, *_args: Any, **_kwargs: Any) -> None:
        return None


_SILENT_LOGGER = _SilentLogger()


def make_baas_ocr_callable(
    baas: Any,
    *,
    verbose_logger: bool = False,
    force_multipart: bool = False,
) -> OcrCallable:
    """Wrap ``baas.ocr.ocr_for_single_line`` into a clean ``OcrCallable``.

    When ``force_multipart=True`` (required for concurrent multi-thread OCR),
    always uses ``pass_method=1`` so worker threads never race on shared memory.
    """
    ocr = getattr(baas, "ocr", None)
    if ocr is None:
        raise RuntimeError("Baas_thread.ocr is not initialized; OCR is required for student status detection.")

    pass_method = 1 if force_multipart else int(getattr(baas, "ocr_img_pass_method", 1))
    shm_name = "" if force_multipart else str(getattr(baas, "shared_memory_name", "") or "")
    if pass_method == 0 and not shm_name:
        pass_method = 1
    logger = baas.logger if verbose_logger else _SILENT_LOGGER

    def _run(
        crop_bgr: np.ndarray,
        *,
        language: str,
        candidates: str = "",
        filter_score: float = 0.15,
        log_info: str = "",
    ) -> str:
        if crop_bgr is None or crop_bgr.size == 0:
            return ""
        img = np.ascontiguousarray(crop_bgr, dtype=np.uint8)
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        pm = 1 if (pass_method == 0 and img.size > 1280 * 720 * 3) else pass_method
        return str(
            ocr.ocr_for_single_line(
                language=language,
                log_info=log_info,
                origin_image=img,
                candidates=candidates,
                pass_method=pm,
                local_path="",
                shared_memory_name=shm_name if pm == 0 else "",
                _logger=logger,
                filter_score=filter_score,
            )
            or ""
        )

    return _run


def default_ocr_language(server: str | None, identifier: str | None = None) -> str:
    """Infer BAAS OCR model language from server/identifier when not explicitly provided."""
    ident = (identifier or server or "CN").lower()
    if ident.startswith("cn") or "zh-cn" in ident:
        return "zh-cn"
    if ident.startswith("jp") or "ja" in ident:
        return "ja-jp"
    if "zh-tw" in ident or "tw" in ident:
        return "zh-tw"
    if "ko" in ident or "kr" in ident:
        return "ko-kr"
    return "en-us"


# ---------------------------------------------------------------------------
# Lightweight 720p state guards (delegating to core.color primitives)
# ---------------------------------------------------------------------------

def is_detail_page_ready(frame: np.ndarray) -> bool:
    """Fast 0-template frame guard confirming Student Detail Basic Info is visible."""
    mb, _mg, mr = color.region_mean_bgr(frame, (700, 192, 1040, 212))
    is_navy = (mb > mr + 24.0) and (mr < 88.0) and (mb < 160.0)
    is_light = color.region_gray_stats(frame, (700, 228, 1080, 288))[0] > 180.0
    top_white = color.region_gray_stats(frame, (260, 10, 440, 36))[0] > 225.0
    return bool(is_navy and is_light and top_white)


def is_roster_loaded(frame: np.ndarray) -> bool:
    """Return True if the first Students Roster card slot has rendered (not blank white)."""
    return color.region_gray_stats(frame, (62, 205, 220, 380))[1] > 18.0


def is_roster_filter_active(frame: np.ndarray) -> bool:
    """Return True if the Roster sort/filter funnel corner is highlighted blue."""
    return color.region_hsv_ratio(frame, (878, 98, 908, 128), (90, 125, 70, 255, 120, 255)) > 0.20


def is_talent_button_unlocked(frame: np.ndarray) -> bool:
    """Return True if the Talent Unlock button is bright sky-blue (unlocked)."""
    mb, mg, mr = color.region_mean_bgr(frame, (1114, 232, 1190, 288))
    return bool(mb > 175.0 and mg > 145.0 and (mb - mr) > 40.0)


# ---------------------------------------------------------------------------
# Text parsing & pure-pixel progression classifiers
# ---------------------------------------------------------------------------

def parse_last_int(text: str) -> int | None:
    m = re.findall(r"\d+", str(text or ""))
    return int(m[-1]) if m else None


def parse_joined_int(text: str) -> int | None:
    m = re.findall(r"\d+", str(text or ""))
    return int("".join(m)) if m else None


def is_max_text(text: str) -> bool:
    upper = str(text or "").strip().upper()
    return any(k in upper for k in MAX_KEYWORDS)


def parse_tier_text(text: str, *, max_tier: int = 10) -> int | None:
    """Parse tier integer (1..max_tier) from OCR text of a T-badge."""
    s = str(text or "").strip().upper().replace("O", "0")
    if not s:
        return None
    if "T" in s:
        m = re.findall(r"\d+", s.split("T", 1)[1])
        if m:
            if m[0] == "00" and max_tier >= 10:
                return 10
            if 1 <= int(m[0]) <= max_tier:
                return int(m[0])
    digits = "".join(ch for ch in s if ch.isdigit())
    if not digits:
        return None
    val = int(digits)
    if 1 <= val <= max_tier:
        return val
    # Handle italic 'T' occasionally misread as leading '1' or '7' (e.g. 'T3' -> '13', 'T10' -> '110').
    if len(digits) == 2 and digits[0] in ("1", "7"):
        sub = int(digits[1])
        if 1 <= sub <= min(9, max_tier):
            return sub
    if len(digits) == 3 and digits[0] in ("1", "7") and digits[1:] == "10" and max_tier >= 10:
        return 10
    return None


def detect_star_grade(frame: np.ndarray) -> int:
    """Count right-aligned golden student stars (1..5)."""
    count = 0
    for cx in GOLDEN_STAR_XS:
        area = (cx - 6, GOLDEN_STAR_Y - 6, cx + 6, GOLDEN_STAR_Y + 6)
        if color.region_rgb_ratio(frame, area, (186, 255, 146, 255, 0, 134)) > 0.35:
            count += 1
        else:
            break
    return count


def detect_uw_unlocked(frame: np.ndarray) -> bool:
    """Detect whether the Unique Weapon is unlocked via its bottom-left orange badge."""
    return color.region_rgb_ratio(frame, (772, 504, 796, 529), (201, 255, 111, 255, 0, 99)) > 0.25


def detect_panel_lock_signature(
    frame: np.ndarray,
) -> tuple[int, bool, tuple[bool, ...], tuple[bool, ...], bool]:
    """Return a fast pixel-only lock signature of the detail panel (<0.5 ms, 0 OCR)."""
    stars = detect_star_grade(frame)
    uw_unlocked = detect_uw_unlocked(frame)
    skill_locks = tuple(
        color.region_gray_stats(frame, (sx1 + 10, 325, sx2 - 10, 412))[0] < 140.0
        for sx1, sx2 in SKILL_CARD_XS
    )
    equip_locks = tuple(
        color.region_gray_stats(frame, (ex1 + 6, 558, ex2 - 6, 630))[0] < 130.0
        for ex1, ex2, _bx1, _bx2 in EQUIP_SLOT_SPECS
    )
    fav_locked = color.region_gray_stats(frame, (FAVORITE_ITEM_X1 + 9, 558, FAVORITE_ITEM_X2 - 5, 630))[0] < 130.0
    return (stars, uw_unlocked, skill_locks, equip_locks, fav_locked)


def detect_uw_stars(frame: np.ndarray) -> int:
    """Count right-aligned cyan Unique Weapon stars (1..4), immune to cyan gun artwork."""
    count = 0
    for cx in UW_STAR_XS:
        found = False
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                patch = frame[UW_STAR_Y - 8 + dy : UW_STAR_Y + 9 + dy, cx - 8 + dx : cx + 9 + dx]
                hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
                cb, cg, cr = patch[_UW_CORE_MASK].mean(axis=0)
                ring_h = hsv[:, :, 0][_UW_RING_MASK]
                ring_s = hsv[:, :, 1][_UW_RING_MASK]
                ring_v = hsv[:, :, 2][_UW_RING_MASK]
                ring_cyan = float(np.mean((ring_h >= 85) & (ring_h <= 115) & (ring_s >= 45) & (ring_v >= 170)))
                if cb >= 242.0 and cg >= 225.0 and 115.0 <= cr <= 178.0 and ring_cyan >= 0.52:
                    found = True
                    break
            if found:
                break
        if found:
            count += 1
        else:
            break
    return count


# ---------------------------------------------------------------------------
# OCR crop preprocessors
# ---------------------------------------------------------------------------

def _find_navy_pill(row_img: np.ndarray, x_offset: int) -> tuple[int, int] | None:
    """Locate an inline dark-navy talent badge (e.g. [Lv.14]) in a stat row."""
    b = row_img[:, :, 0].astype(np.int16)
    g = row_img[:, :, 1].astype(np.int16)
    r = row_img[:, :, 2].astype(np.int16)
    navy = (b > r + 18) & (r < 115) & (b > 95) & (b < 180) & (g > 65) & (g < 145)
    cols = np.where(navy.mean(axis=0) > 0.45)[0]
    return (int(x_offset + cols[0]), int(x_offset + cols[-1] + 1)) if len(cols) >= 20 else None


def _split_stat_value_crop(frame: np.ndarray, y1: int, y2: int, row_x1: int, row_x2: int) -> np.ndarray | None:
    """Isolate the numeric value to the right of a localized stat label via largest gap."""
    if row_x2 <= row_x1 + 10:
        return None
    crop = frame[y1:y2, row_x1:row_x2]
    has_ink = (cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) < 155).any(axis=0)
    runs: list[list[int]] = []
    for i, present in enumerate(has_ink):
        if present:
            if not runs or i > runs[-1][1] + 4:
                runs.append([i, i])
            else:
                runs[-1][1] = i
    if not runs:
        return None
    if len(runs) >= 2:
        max_gap, split_idx = max(
            ((runs[k + 1][0] - runs[k][1], k) for k in range(len(runs) - 1)),
            key=lambda item: (item[0], item[1]),
        )
        vx1, vx2 = (runs[split_idx + 1][0], runs[-1][1]) if max_gap >= 5 else (runs[-1][0], runs[-1][1])
    else:
        vx1, vx2 = runs[0]
    sub = crop[:, max(0, vx1 - 3) : min(crop.shape[1], vx2 + 4)]
    ys, _ = np.where(cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY) < 155)
    if len(ys) < 2:
        return None
    sub = sub[max(0, int(ys.min()) - 2) : min(sub.shape[0], int(ys.max()) + 3), :]
    padded = cv2.copyMakeBorder(sub, 6, 6, 8, 8, cv2.BORDER_CONSTANT, value=(246, 248, 250))
    return cv2.resize(padded, None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)


def _prep_white_text_on_navy(
    bgr: np.ndarray,
    *,
    thresh: int = 170,
    mask_cyan: bool = False,
    pad: int = 8,
    scale: int = 2,
) -> np.ndarray | None:
    """Tight-crop white text on dark-navy card ribbon so trailing patterns never hallucinate."""
    work = bgr.copy()
    if mask_cyan:
        b = work[:, :, 0].astype(np.int16)
        r = work[:, :, 2].astype(np.int16)
        work[(b > 175) & ((b - r) > 55)] = (80, 56, 36)
    ys, xs = np.where(cv2.cvtColor(work, cv2.COLOR_BGR2GRAY) > thresh)
    if len(xs) < 4:
        return None
    crop = work[
        max(0, int(ys.min()) - 2) : min(work.shape[0], int(ys.max()) + 3),
        max(0, int(xs.min()) - 2) : min(work.shape[1], int(xs.max()) + 3),
    ]
    crop = cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(80, 56, 36))
    return cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR) if scale > 1 else crop


def _prep_bond_heart_crop(frame: np.ndarray) -> np.ndarray | None:
    """Strip dark heart-border corners and return clean upscaled interior bond digits (1..100)."""
    patch = frame[557:585, 35:73]
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    r = patch[:, :, 2].astype(np.int16)
    g = patch[:, :, 1].astype(np.int16)
    clean = np.where(((r > 180) & ((r - g) > 18)) | (gray > 185), 255, gray).astype(np.uint8)

    dark = (clean < 170).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    h, w = dark.shape
    keep = np.zeros_like(dark)
    for i in range(1, n):
        x, y, cw, ch, area = stats[i]
        if x > 0 and y > 0 and (x + cw) < w and (y + ch) < h and area >= 4 and ch >= 6:
            keep[labels == i] = 1
    ys, xs = np.where(keep > 0)
    if len(xs) < 3:
        return None
    dil = cv2.dilate(keep, np.ones((3, 3), np.uint8), iterations=1)
    out = np.where(dil > 0, clean, 255).astype(np.uint8)
    sub = out[max(0, int(ys.min()) - 2) : min(h, int(ys.max()) + 3), max(0, int(xs.min()) - 2) : min(w, int(xs.max()) + 3)]
    sub = np.clip((sub.astype(np.float32) - 45.0) * (255.0 / 180.0), 0, 255).astype(np.uint8)
    pad = cv2.copyMakeBorder(sub, 10, 10, 14, 14, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(cv2.resize(pad, None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR), cv2.COLOR_GRAY2BGR)


def _prep_tier_badge_no_ring(frame: np.ndarray, slot_x1: int) -> np.ndarray | None:
    """Remove the cyan oval border around T1..T10 and deskew interior glyphs for crisp OCR."""
    patch = frame[612:635, max(0, slot_x1 - 2) : slot_x1 + 44]
    b = patch[:, :, 0].astype(np.int16)
    r = patch[:, :, 2].astype(np.int16)
    ink = ((b > 110) & ((b - r) > 35)).astype(np.uint8)

    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    clean = np.zeros_like(ink)
    h, w = ink.shape
    for i in range(1, n):
        x, y, cw, ch, area = stats[i]
        if cw >= 26 and ch >= 15:
            continue
        if area >= 8 and ch >= 7 and x >= 3 and y >= 2 and (y + ch) <= h - 1:
            clean[labels == i] = 1
    ys, xs = np.where(clean > 0)
    if len(xs) < 6:
        return None
    red = patch[:, :, 2].copy()
    red[(ink > 0) & (clean == 0)] = 255
    sub = red[max(0, int(ys.min()) - 2) : min(h, int(ys.max()) + 3), max(0, int(xs.min()) - 2) : min(w, int(xs.max()) + 3)]
    sub = np.clip((sub.astype(np.float32) - 40.0) * (255.0 / 195.0), 0, 255).astype(np.uint8)
    sh, sw = sub.shape
    deskew = cv2.warpAffine(sub, np.array([[1.0, 0.22, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32), (sw + 5, sh), borderValue=255)
    pad = cv2.copyMakeBorder(deskew, 10, 10, 12, 12, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(cv2.resize(pad, None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR), cv2.COLOR_GRAY2BGR)


# ---------------------------------------------------------------------------
# Student name -> canonical UID resolver (multilingual + OOV + fuzzy + dual-form)
# ---------------------------------------------------------------------------

def _preferred_name_fields(identifier: str | None) -> tuple[str, ...]:
    ident = (identifier or "CN").lower()
    if ident.startswith("cn") or "zh-cn" in ident:
        return ("cn_name", "tw_name", "en_name", "jp_name", "kr_name")
    if ident.startswith("jp") or "ja" in ident:
        return ("jp_name", "en_name", "cn_name", "tw_name", "kr_name")
    if "zh-tw" in ident or "tw" in ident:
        return ("tw_name", "cn_name", "en_name", "jp_name", "kr_name")
    if "ko" in ident or "kr" in ident:
        return ("kr_name", "en_name", "jp_name", "cn_name", "tw_name")
    return ("en_name", "cn_name", "jp_name", "tw_name", "kr_name")


# PaddleOCR CJK out-of-vocabulary / TW-vs-Shinjitai char substitutions; accepted only on exact catalog hit.
_CJK_OCR_CHAR_SUBSTITUTIONS: dict[str, tuple[str, ...]] = {
    # CN PaddleOCR rare-kanji confusions
    "唉": ("咲",), "噗": ("咲",), "哄": ("咲",), "咪": ("咲",), "咦": ("咲",), "咬": ("咲",), "联": ("咲",),
    "称": ("祢",), "弥": ("祢",), "你": ("祢",),
    "干": ("千",), "于": ("千",),
    "留": ("瑠",), "榴": ("瑠",),
    "细": ("䌷",), "绸": ("䌷",), "轴": ("䌷",),
    "风": ("凪",), "凤": ("凪",),
    # Global zh-tw vs SchaleDB Shinjitai variants & zh-tw OCR confusions
    "凜": ("凛",),
    "瀨": ("瀬",), "灝": ("瀬",),
    "淚": ("涙",),
    "瑙": ("瑠",),
    "巨": ("三",),
    "黑": ("里",), "星": ("里",),
    "陳": ("彌",),
    "談": ("詠",),
    # JP PaddleOCR small/full katakana size confusions (e.g. ミュ -> ミユ)
    "ュ": ("ユ",), "ユ": ("ュ",),
    "ョ": ("ヨ",), "ヨ": ("ョ",),
    "ャ": ("ヤ",), "ヤ": ("ャ",),
    "ッ": ("ツ",), "ツ": ("ッ",),
    "ィ": ("イ",), "イ": ("ィ",),
    "ェ": ("エ",), "エ": ("ェ",),
    "ァ": ("ア",), "ア": ("ァ",),
    "ォ": ("オ",), "オ": ("ォ",),
}


def _cjk_oov_name_variants(text: str) -> list[str]:
    variants: list[str] = []
    for idx, ch in enumerate(text):
        for rep in _CJK_OCR_CHAR_SUBSTITUTIONS.get(ch, ()):
            cand = text[:idx] + rep + text[idx + 1 :]
            if cand not in variants:
                variants.append(cand)
    combined = "".join(_CJK_OCR_CHAR_SUBSTITUTIONS.get(ch, (ch,))[0] for ch in text)
    if combined != text and combined not in variants:
        variants.append(combined)
    return variants


def resolve_student_from_ocr(
    catalog: IconCatalog,
    raw_name: str,
    *,
    identifier: str | None = None,
) -> tuple[str | None, str, float]:
    """Resolve an OCR student name to ``(canonical_uid, match_method, match_score)``."""
    cleaned = str(raw_name or "").strip()
    if not cleaned:
        return None, "empty", 0.0

    direct = catalog.resolve_student(cleaned, allow_ambiguous_dual_form=True)
    if direct is not None:
        return catalog.dual_form_base_key(direct), "exact", 1.0

    for variant in _cjk_oov_name_variants(cleaned):
        hit = catalog.resolve_student(variant, allow_ambiguous_dual_form=True)
        if hit is not None:
            return catalog.dual_form_base_key(hit), "oov_exact", 0.99

    query_norm = normalize_lookup_key(cleaned)
    if not query_norm:
        return None, "empty", 0.0
    query_has_parens = bool(_PARENS_RE.search(cleaned))

    fields = _preferred_name_fields(identifier)
    best_by_base: dict[str, tuple[float, int]] = {}
    for entry in catalog.students:
        base_uid = catalog.dual_form_base_key(str(entry["uid"]))
        for f_idx, field_name in enumerate(fields):
            cand_raw = str(entry.get(field_name) or "").strip()
            if not cand_raw or query_has_parens != bool(_PARENS_RE.search(cand_raw)):
                continue
            cand_norm = normalize_lookup_key(cand_raw)
            if not cand_norm:
                continue
            if cand_norm == query_norm:
                return base_uid, f"norm:{field_name}", 1.0
            ratio = SequenceMatcher(None, query_norm, cand_norm).ratio()
            bonus = 0.01 if f_idx == 0 else 0.0
            prev = best_by_base.get(base_uid)
            if prev is None or (ratio + bonus) > (prev[0] + (0.01 if prev[1] == 0 else 0.0)):
                best_by_base[base_uid] = (ratio, f_idx)

    if not best_by_base:
        return None, "unmatched", 0.0

    ranked = sorted(best_by_base.items(), key=lambda kv: (-kv[1][0], kv[1][1]))
    top_uid, (top_score, _) = ranked[0]
    margin = top_score - (ranked[1][1][0] if len(ranked) > 1 else 0.0)
    min_score = 0.78 if len(query_norm) <= 4 else 0.82
    if top_score >= min_score and (margin >= 0.06 or top_score >= 0.94):
        return top_uid, "fuzzy", float(top_score)
    return None, "unmatched", float(top_score)


# ---------------------------------------------------------------------------
# Full single-frame Student Detail progression detector
# ---------------------------------------------------------------------------

def detect_student_detail(
    frame: np.ndarray,
    ocr_fn: OcrCallable,
    *,
    server: str = "CN",
    identifier: str | None = None,
    ocr_language: str | None = None,
    catalog: IconCatalog | None = None,
    scan_index: int = 0,
    include_talent: bool = True,
) -> StudentStatusRecord:
    """Detect progression-only fields + stats from one canonical 1280x720 Basic Info frame."""
    ident = identifier or server
    lang = ocr_language or default_ocr_language(server, ident)
    # Only CN renders localized level/MAX badges ('等级90', '最大值'); JP and Global (en-us/zh-tw/ko-kr) use ASCII.
    badge_lang = "zh-cn" if lang == "zh-cn" else "en-us"
    cat = catalog if catalog is not None else get_matcher_bank().catalog

    # 1. Star grade (1..5) determines dynamic right bound for name OCR.
    star_grade = detect_star_grade(frame)

    # 2. Student name -> canonical UID.
    name_x2 = max(140, 334 - max(star_grade, 1) * 14 - 4)
    name_prep = _prep_white_text_on_navy(frame[553:590, 72:name_x2], thresh=170, pad=8, scale=2)
    raw_name = ocr_fn(name_prep, language=lang, filter_score=0.05, log_info="student_name").strip() if name_prep is not None else ""
    student_uid, match_method, match_score = resolve_student_from_ocr(cat, raw_name, identifier=ident)
    if student_uid is None:
        fallbacks: list[tuple[np.ndarray, float]] = [(frame[553:590, 72:name_x2], 0.0)]
        if name_prep is not None:
            # Inverted black-on-white tight crop matches PaddleOCR's standard training distribution for short CJK names.
            inv = 255 - cv2.cvtColor(name_prep, cv2.COLOR_BGR2GRAY)
            fallbacks.insert(0, (cv2.cvtColor(inv, cv2.COLOR_GRAY2BGR), 0.0))
            fallbacks.insert(0, (name_prep, 0.0))
        for fb_crop, fb_fs in fallbacks:
            cand_raw = ocr_fn(fb_crop, language=lang, filter_score=fb_fs, log_info="student_name_raw").strip()
            if cand_raw and cand_raw != raw_name:
                uid2, m2, s2 = resolve_student_from_ocr(cat, cand_raw, identifier=ident)
                if uid2 is not None:
                    raw_name, student_uid, match_method, match_score = cand_raw, uid2, m2, s2
                    break

    student_id: int | None = None
    linked_uids: list[str] = []
    display_name = raw_name
    if student_uid is not None and student_uid in cat.student_by_uid:
        student_id = int(cat.student_by_uid[student_uid]["id"])
        linked_uids = cat.dual_form_members(student_uid)
        display_name = cat.student_display_name(student_uid, ident)

    # 3. Bond rank inside pink heart.
    bond_prep = _prep_bond_heart_crop(frame)
    bond_raw = ocr_fn(bond_prep, language="en-us", candidates="0123456789", filter_score=0.1, log_info="student_bond") if bond_prep is not None else ""
    bond_rank = parse_joined_int(bond_raw)

    # 4. Student level (strictly left of EXP bar: x=95 on CN, x=80 on Global/JP).
    lv_x2 = 95 if str(server).upper().startswith("CN") else 80
    lv_crop = cv2.resize(frame[591:615, 34:lv_x2], None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)
    level = parse_last_int(ocr_fn(lv_crop, language=badge_lang, log_info="student_lv"))
    if level is None or not (1 <= level <= 100):
        lv_prep = _prep_white_text_on_navy(frame[591:615, 34:lv_x2], thresh=165, mask_cyan=True, pad=8, scale=2)
        if lv_prep is not None:
            for cand_lang, cand_chars in ((badge_lang, ""), ("en-us", "0123456789")):
                val = parse_last_int(ocr_fn(lv_prep, language=cand_lang, candidates=cand_chars, log_info="student_lv_fb"))
                if val is not None and 1 <= val <= 100:
                    level = val
                    break

    # 5. Effective stats + inline Talent Unlock pills (0-click).
    hp_pill = _find_navy_pill(frame[225:250, 750:880], 750)
    atk_pill = _find_navy_pill(frame[225:250, 975:1088], 975)
    heal_pill = _find_navy_pill(frame[260:285, 975:1088], 975)

    def _read_stat(y1: int, y2: int, rx1: int, rx2: int, key: str) -> int | None:
        sub = _split_stat_value_crop(frame, y1, y2, rx1, rx2)
        if sub is not None:
            val = parse_joined_int(ocr_fn(sub, language="en-us", candidates="0123456789", filter_score=0.1, log_info=f"stat_{key}"))
            if val is not None:
                return val
        row_crop = frame[y1:y2, rx1:rx2]
        if row_crop.size == 0:
            return None
        row_up = cv2.resize(row_crop, None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)
        return parse_last_int(ocr_fn(row_up, language=lang, filter_score=0.1, log_info=f"stat_{key}_row"))

    stats = StudentStats(
        hp=_read_stat(224, 251, 678, (hp_pill[0] - 3) if hp_pill else 875, "hp"),
        atk=_read_stat(224, 251, 892, (atk_pill[0] - 3) if atk_pill else 1085, "atk"),
        defense=_read_stat(259, 286, 678, 875, "def"),
        heal=_read_stat(259, 286, 892, (heal_pill[0] - 3) if heal_pill else 1085, "heal"),
    )

    talent_unlocked = is_talent_button_unlocked(frame)
    talent = TalentStatus(unlocked=talent_unlocked)
    if include_talent and talent_unlocked:
        def _read_inline_pill(pill: tuple[int, int] | None, y1: int, y2: int, key: str) -> int:
            if pill is None:
                return 0
            # Skip top 5px where a 'MAX' superscript overlaps the upper pill edge on maxed Lv.25 pills.
            crop = cv2.resize(frame[y1 + 5 : y2, pill[0] : pill[1]], None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)
            raw = ocr_fn(crop, language=badge_lang, log_info=f"talent_{key}")
            if is_max_text(raw):
                return 25
            val = parse_last_int(raw)
            if val is None or not (0 <= val <= 25):
                val = parse_last_int(ocr_fn(crop, language="en-us", candidates="0123456789", log_info=f"talent_{key}_en"))
            return int(val) if val is not None else 0

        talent.hp = _read_inline_pill(hp_pill, 224, 251, "hp")
        talent.atk = _read_inline_pill(atk_pill, 224, 251, "atk")
        talent.heal = _read_inline_pill(heal_pill, 259, 286, "heal")

    # 6. Four skill cards (EX / Basic / Enhanced / Sub).
    skill_list: list[SkillStatus] = []
    for idx, ((sx1, sx2), max_lv) in enumerate(zip(SKILL_CARD_XS, (5, 10, 10, 10))):
        if color.region_gray_stats(frame, (sx1 + 10, 325, sx2 - 10, 412))[0] < 140.0:
            skill_list.append(SkillStatus(locked=True, raw_text="LOCK"))
            continue
        upgraded = idx in (1, 2) and color.region_hsv_ratio(frame, (sx1 + 73, 344, sx1 + 94, 365), (0, 179, 61, 255, 0, 234)) > 0.20
        sk_patch = frame[395:418, sx1 + 12 : sx2 - 12]
        sk_raw = ocr_fn(sk_patch, language=badge_lang, log_info=f"skill_{idx}").strip()
        if is_max_text(sk_raw):
            skill_list.append(SkillStatus(locked=False, level=max_lv, is_max=True, upgraded=upgraded, raw_text=sk_raw))
        else:
            sk_lv = parse_last_int(sk_raw)
            if sk_lv is None:
                sk_up = cv2.resize(sk_patch, None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)
                sk_lv = parse_last_int(ocr_fn(sk_up, language="en-us", candidates="0123456789", log_info=f"skill_{idx}_en"))
            skill_list.append(SkillStatus(locked=False, level=sk_lv, is_max=(sk_lv == max_lv), upgraded=upgraded, raw_text=sk_raw))
    skills = SkillsBlock(ex=skill_list[0], basic=skill_list[1], enhanced=skill_list[2], sub=skill_list[3])

    # 7. Unique Weapon (unlock + cyan stars + level).
    if detect_uw_unlocked(frame):
        uw_stars = detect_uw_stars(frame)
        uw_patch = frame[448:476, 772:868]
        uw_raw = ocr_fn(uw_patch, language=badge_lang, log_info="uw_level").strip()
        uw_lv = parse_last_int(uw_raw)
        if uw_lv is None:
            uw_lv = parse_last_int(ocr_fn(uw_patch, language="en-us", candidates="0123456789", log_info="uw_level_en"))
        unique_weapon = UniqueWeaponStatus(unlocked=True, stars=uw_stars, level=uw_lv, raw_level_text=uw_raw)
    else:
        unique_weapon = UniqueWeaponStatus()

    # 8. Regular equipment slots 1..3.
    equipments: list[EquipmentSlotStatus] = []
    eq_lv_w = 64 if str(server).upper().startswith("CN") else 58
    for slot_idx, (ex1, ex2, bx1, bx2) in enumerate(EQUIP_SLOT_SPECS, start=1):
        if color.region_gray_stats(frame, (ex1 + 6, 558, ex2 - 6, 630))[0] < 130.0:
            equipments.append(EquipmentSlotStatus(slot_index=slot_idx, state="locked"))
            continue
        if color.region_rgb_ratio(frame, (bx1, 554, bx2, 570), (0, 115, 0, 120, 0, 140)) <= 0.30:
            equipments.append(EquipmentSlotStatus(slot_index=slot_idx, state="empty"))
            continue

        tier_prep = _prep_tier_badge_no_ring(frame, ex1)
        tier_raw = ocr_fn(tier_prep, language="en-us", candidates="T0123456789O", filter_score=0.1, log_info=f"eq{slot_idx}_t") if tier_prep is not None else ""
        tier_val = parse_tier_text(tier_raw, max_tier=10)
        if tier_val is None and tier_prep is not None:
            tier_free = ocr_fn(tier_prep, language="en-us", filter_score=0.1, log_info=f"eq{slot_idx}_t_free")
            tier_val = parse_tier_text(tier_free, max_tier=10)
            if tier_free:
                tier_raw = f"{tier_raw}|{tier_free}"

        lv_crop = cv2.resize(frame[553:575, ex1 : ex1 + eq_lv_w], None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)
        eq_lv_raw = ocr_fn(lv_crop, language=badge_lang, log_info=f"eq{slot_idx}_lv").strip()
        eq_lv = parse_last_int(eq_lv_raw)
        if eq_lv is None:
            tight = cv2.resize(frame[553:575, ex1 : ex1 + 44], None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)
            eq_lv_tight = ocr_fn(tight, language=badge_lang, filter_score=0.05, log_info=f"eq{slot_idx}_lv_tight")
            eq_lv = parse_last_int(eq_lv_tight)
            if eq_lv is None:
                eq_lv = parse_last_int(ocr_fn(tight, language="en-us", candidates="0123456789", filter_score=0.05, log_info=f"eq{slot_idx}_lv_en"))
            if eq_lv is None:
                # Skip "Lv." prefix and pad at 3x so single-digit levels (e.g. Lv.1 over bright icons) isolate cleanly.
                num_x1 = ex1 + (26 if str(server).upper().startswith("CN") else 18)
                digits_patch = frame[553:575, num_x1 : ex1 + eq_lv_w]
                if digits_patch.size > 0:
                    digits_up = cv2.resize(
                        cv2.copyMakeBorder(digits_patch, 6, 6, 8, 8, cv2.BORDER_CONSTANT, value=(240, 240, 240)),
                        None, fx=3, fy=3, interpolation=cv2.INTER_LINEAR,
                    )
                    eq_lv = parse_last_int(ocr_fn(digits_up, language="en-us", candidates="0123456789", filter_score=0.02, log_info=f"eq{slot_idx}_lv_num"))
            if eq_lv_tight:
                eq_lv_raw = eq_lv_tight

        # When ring removal clips '0' from T10 (reading T1 on Lv.65..70) or drops a thin digit, retry untouched badge crop.
        if tier_val is None or (tier_val == 1 and eq_lv is not None and eq_lv > 10):
            raw_badge = frame[612:635, max(0, ex1 - 2) : ex1 + 44]
            if raw_badge.size > 0:
                badge_up = cv2.resize(
                    cv2.copyMakeBorder(raw_badge, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=(255, 255, 255)),
                    None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR,
                )
                raw_try = ocr_fn(badge_up, language="en-us", candidates="T0123456789O", filter_score=0.05, log_info=f"eq{slot_idx}_t_raw")
                raw_tier = parse_tier_text(raw_try, max_tier=10)
                if raw_tier is not None and (tier_val is None or raw_tier > tier_val):
                    tier_val = raw_tier
                    tier_raw = f"{tier_raw}|{raw_try}" if tier_raw else raw_try
        if tier_val == 1 and eq_lv is not None and 66 <= eq_lv <= 70:
            # Levels 66..70 exist exclusively on T10; 'T1' occurs when T10's '0' touches the cyan badge ring.
            tier_val = 10

        equipments.append(
            EquipmentSlotStatus(
                slot_index=slot_idx,
                state="equipped",
                tier=tier_val,
                level=eq_lv,
                raw_tier_text=tier_raw,
                raw_level_text=eq_lv_raw,
            )
        )

    # 9. Favorite item (slot 4).
    fav_area = (FAVORITE_ITEM_X1 + 9, 558, FAVORITE_ITEM_X2 - 5, 630)
    fav_mean, fav_std = color.region_gray_stats(frame, fav_area)
    fav_sat_ratio = color.region_hsv_ratio(frame, fav_area, (0, 179, 45, 255, 0, 255))
    if fav_mean < 130.0:
        favorite_item = FavoriteItemStatus(state="locked")
    elif fav_std < 22.0 and fav_sat_ratio < 0.05:
        favorite_item = FavoriteItemStatus(state="none")
    else:
        fi_prep = _prep_tier_badge_no_ring(frame, FAVORITE_ITEM_X1)
        fi_raw = ocr_fn(fi_prep, language="en-us", candidates="T0123456789", filter_score=0.1, log_info="fav_item_t") if fi_prep is not None else ""
        fi_tier = parse_tier_text(fi_raw, max_tier=2)
        if fi_tier is None:
            fi_tier = 2 if skills.basic.upgraded else 1
        favorite_item = FavoriteItemStatus(state="equipped", tier=fi_tier, raw_tier_text=fi_raw)

    record = StudentStatusRecord(
        scan_index=scan_index,
        student_uid=student_uid,
        student_id=student_id,
        linked_uids=linked_uids,
        raw_name=raw_name,
        display_name=display_name,
        name_match_method=match_method,
        name_match_score=match_score,
        star_grade=star_grade,
        level=level,
        bond_rank=bond_rank,
        stats=stats,
        skills=skills,
        unique_weapon=unique_weapon,
        equipments=equipments,
        favorite_item=favorite_item,
        talent=talent,
    )
    record.warnings = validate_student_record(record)
    return record
