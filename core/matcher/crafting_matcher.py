"""Crafting Phase 1-3 material icon recognition helper (Gate 2 M5)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from core.matcher.catalog import MatcherBank, get_matcher_bank
from core.matcher.engine import MatchResult
from core.matcher.mask_standards import ensure_720p
from core.matcher.scroll_locator import (
    estimate_x_shift,
    locate_scrollable_slots,
    make_effective_mask,
)

# Column bar X coordinates scanned by module.create.CreateItemCheckState.possible_x.
CREATE_BAR_POSSIBLE_X = (717, 851, 992, 1133)
# Vertical offset from the calibrated 124x98 card top to the selection-count bar top.
CREATE_BAR_TO_SLOT_DY = -99


@dataclass
class CraftingSlotMatch:
    """Recognized crafting material card."""

    slot_id: str
    bbox: tuple[int, int, int, int]
    uid: str | None
    legacy_key: str | None
    result: MatchResult


def _bar_x_to_col_index(bar_x: int) -> int:
    return min(range(len(CREATE_BAR_POSSIBLE_X)), key=lambda i: abs(CREATE_BAR_POSSIBLE_X[i] - bar_x))


def match_crafting_slot_at_bar(
    frame: np.ndarray,
    bar_x: int,
    bar_y: int,
    *,
    is_multipage: bool = False,
    col_index: int | None = None,
    x_shift: int | None = None,
    bank: MatcherBank | None = None,
) -> tuple[str | None, MatchResult]:
    """Match a crafting card given ``module.create.get_item_position()`` bar top-left.

    Returns ``(legacy_key, MatchResult)`` where ``legacy_key`` matches BAAS
    ``static_config.create_material_information`` hyphenated SchaleDB names
    for all 157 configured materials, or a hyphenated English name for newer active
    materials (Highlander/Wildhunt/Odyssey notes/Blu-rays and crafting materials).
    """
    frame_720 = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    matcher = mb.get_crafting_matcher()
    prof = matcher.profile

    c_idx = _bar_x_to_col_index(int(bar_x)) if col_index is None else int(col_index)
    shift = estimate_x_shift(frame_720, prof, is_multipage=is_multipage) if x_shift is None else int(x_shift)
    slot_w, slot_h = int(prof["slot_size"][0]), int(prof["slot_size"][1])
    x1 = int(prof["col_x"][c_idx]) + shift
    y1 = int(bar_y) + CREATE_BAR_TO_SLOT_DY
    bbox = (x1, y1, x1 + slot_w, y1 + slot_h)

    res = matcher.match_slot(frame_720, bbox)
    legacy_key = mb.catalog.to_legacy_crafting_key(res.pred_uid) if res.pred_uid else None
    return legacy_key, res


def match_crafting_slots_batch(
    frame: np.ndarray,
    bar_positions: list[tuple[int, int]],
    *,
    is_multipage: bool = False,
    x_shift: int | None = None,
    bank: MatcherBank | None = None,
) -> list[tuple[str | None, MatchResult]]:
    """Batch-match crafting cards given ``module.create`` ``(bar_x, bar_y)`` pairs."""
    if not bar_positions:
        return []
    frame_720 = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    matcher = mb.get_crafting_matcher()
    prof = matcher.profile

    shift = estimate_x_shift(frame_720, prof, is_multipage=is_multipage) if x_shift is None else int(x_shift)
    slot_w, slot_h = int(prof["slot_size"][0]), int(prof["slot_size"][1])
    bboxes: list[tuple[int, int, int, int]] = []
    for bar_x, bar_y in bar_positions:
        c_idx = _bar_x_to_col_index(int(bar_x))
        x1 = int(prof["col_x"][c_idx]) + shift
        y1 = int(bar_y) + CREATE_BAR_TO_SLOT_DY
        bboxes.append((x1, y1, x1 + slot_w, y1 + slot_h))

    results = matcher.match_slots_batch(frame_720, bboxes)
    return [
        (mb.catalog.to_legacy_crafting_key(res.pred_uid) if res.pred_uid else None, res)
        for res in results
    ]


def match_crafting_frame(
    frame: np.ndarray,
    *,
    is_multipage: bool = False,
    include_clipped: bool = False,
    bank: MatcherBank | None = None,
) -> list[CraftingSlotMatch]:
    """Locate and match all visible crafting material slots in a full 1280x720 frame."""
    frame_720 = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    matcher = mb.get_crafting_matcher()
    prof = matcher.profile
    base_mask = mb.get_static_mask("crafting")

    located, _ = locate_scrollable_slots(frame_720, prof, is_multipage=is_multipage)
    full_slots = [sl for sl in located if sl.status == "FULL"]
    clipped_slots = [sl for sl in located if sl.status == "CLIPPED"] if include_clipped else []

    res_by_id: dict[str, MatchResult] = {}
    if full_slots:
        for sl, res in zip(full_slots, matcher.match_slots_batch(frame_720, [sl.bbox for sl in full_slots])):
            res_by_id[sl.slot_id] = res
    for sl in clipped_slots:
        eff_mask = make_effective_mask(base_mask, sl.local_clip)
        res_by_id[sl.slot_id] = matcher.match_slot(frame_720, sl.bbox, effective_mask_u8=eff_mask)

    out: list[CraftingSlotMatch] = []
    for sl in located:
        res = res_by_id.get(sl.slot_id)
        if res is None:
            continue
        legacy_key = mb.catalog.to_legacy_crafting_key(res.pred_uid) if res.pred_uid else None
        out.append(
            CraftingSlotMatch(
                slot_id=sl.slot_id,
                bbox=sl.bbox,
                uid=res.pred_uid,
                legacy_key=legacy_key,
                result=res,
            )
        )
    return out
