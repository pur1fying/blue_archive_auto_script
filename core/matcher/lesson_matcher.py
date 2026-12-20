"""Lesson (Schedule) 3x3 all-locations student portrait recognition helper."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import cv2
import numpy as np

from core.matcher.catalog import MatcherBank, get_matcher_bank
from core.matcher.engine import MatchResult
from core.matcher.mask_standards import ensure_720p

# Fixed 9-room x 3-slot (68x60) bboxes on the unswiped 1280x720 All Locations modal.
# Uses empirically calibrated floating-point Unity layout pitches to avoid cumulative
# integer step drift across rows (151.35 px) and columns/slots (344.20 / 72.16 px).
LESSON_SLOT_W = 68
LESSON_SLOT_H = 60
_LESSON_X0 = 143.95
_LESSON_ROOM_COL_PITCH = 344.20
_LESSON_SLOT_PITCH = 72.20
_LESSON_Y0 = 254.37
_LESSON_ROOM_ROW_PITCH = 151.35
LESSON_ROOM_SLOT_BBOXES: tuple[tuple[tuple[int, int, int, int], ...], ...] = tuple(
    tuple(
        (
            int(round(_LESSON_X0 + (room % 3) * _LESSON_ROOM_COL_PITCH + slot * _LESSON_SLOT_PITCH)),
            int(round(_LESSON_Y0 + (room // 3) * _LESSON_ROOM_ROW_PITCH)),
            int(round(_LESSON_X0 + (room % 3) * _LESSON_ROOM_COL_PITCH + slot * _LESSON_SLOT_PITCH)) + LESSON_SLOT_W,
            int(round(_LESSON_Y0 + (room // 3) * _LESSON_ROOM_ROW_PITCH)) + LESSON_SLOT_H,
        )
        for slot in range(3)
    )
    for room in range(9)
)


@dataclass
class LessonSlotMatch:
    """Recognized student inside one fixed Lesson room slot."""

    room_idx: int
    slot_idx: int
    slot_id: str
    bbox: tuple[int, int, int, int]
    uid: str | None
    canonical_uid: str | None
    result: MatchResult


def _is_empty_lesson_slot(frame_720p: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    """Quickly skip flat empty/unoccupied portrait boxes before running ZNCC."""
    x1, y1, x2, y2 = bbox
    crop = frame_720p[y1 + 12:y2 - 12, x1 + 14:x2 - 14]
    if crop.size == 0:
        return True
    gray_std = float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).std())
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    sat_p90 = float(np.percentile(hsv[:, :, 1], 90))
    return gray_std < 14.0 and sat_p90 < 20.0


def scan_lesson_room(
    frame: np.ndarray,
    room_idx: int,
    *,
    expected_count: int = 3,
    bank: MatcherBank | None = None,
) -> list[LessonSlotMatch]:
    """Scan up to 3 portrait slots in Lesson room ``room_idx`` (0..8)."""
    if not (0 <= room_idx < 9) or expected_count <= 0:
        return []
    frame_720 = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    matcher = mb.get_student_matcher("lesson_student")
    cat = mb.catalog

    matches: list[LessonSlotMatch] = []
    seen_canons: set[str] = set()
    limit = min(3, int(expected_count))
    for slot_idx in range(3):
        bbox = LESSON_ROOM_SLOT_BBOXES[room_idx][slot_idx]
        if _is_empty_lesson_slot(frame_720, bbox):
            continue
        res = matcher.match_slot(frame_720, bbox)
        uid = res.pred_uid
        canon = cat.canonical_student_uid(uid) if uid else None
        if canon and canon in seen_canons:
            continue
        if canon:
            seen_canons.add(canon)
        matches.append(
            LessonSlotMatch(
                room_idx=room_idx,
                slot_idx=slot_idx,
                slot_id=f"Rm{room_idx}S{slot_idx}",
                bbox=bbox,
                uid=uid,
                canonical_uid=canon,
                result=res,
            )
        )
        if canon and len(seen_canons) >= limit:
            break
    return matches


def scan_lesson_all_locations(
    frame: np.ndarray,
    *,
    available_rooms: Iterable[int] | None = None,
    expected_counts: dict[int, int] | list[int] | None = None,
    bank: MatcherBank | None = None,
) -> dict[int, list[LessonSlotMatch]]:
    """Scan all specified Lesson rooms on an All Locations screenshot in one batched pass."""
    frame_720 = ensure_720p(frame)
    mb = bank or get_matcher_bank()
    matcher = mb.get_student_matcher("lesson_student")
    cat = mb.catalog
    rooms = list(range(9)) if available_rooms is None else list(available_rooms)

    limits: dict[int, int] = {}
    pending_meta: list[tuple[int, int, tuple[int, int, int, int]]] = []
    out: dict[int, list[LessonSlotMatch]] = {}

    for room_idx in rooms:
        if not (0 <= room_idx < 9):
            out[room_idx] = []
            continue
        if isinstance(expected_counts, dict):
            cnt = int(expected_counts.get(room_idx, 3))
        elif isinstance(expected_counts, (list, tuple)) and 0 <= room_idx < len(expected_counts):
            cnt = int(expected_counts[room_idx])
        else:
            cnt = 3
        limit = min(3, max(0, cnt))
        limits[room_idx] = limit
        out[room_idx] = []
        if limit <= 0:
            continue
        for slot_idx in range(3):
            bbox = LESSON_ROOM_SLOT_BBOXES[room_idx][slot_idx]
            if not _is_empty_lesson_slot(frame_720, bbox):
                pending_meta.append((room_idx, slot_idx, bbox))

    if not pending_meta:
        return out

    batch_res = matcher.match_slots_batch(frame_720, [m[2] for m in pending_meta])
    seen_by_room: dict[int, set[str]] = {r: set() for r in limits}
    for (room_idx, slot_idx, bbox), res in zip(pending_meta, batch_res):
        seen_canons = seen_by_room[room_idx]
        if len(seen_canons) >= limits[room_idx]:
            continue
        uid = res.pred_uid
        canon = cat.canonical_student_uid(uid) if uid else None
        if canon and canon in seen_canons:
            continue
        if canon:
            seen_canons.add(canon)
        out[room_idx].append(
            LessonSlotMatch(
                room_idx=room_idx,
                slot_idx=slot_idx,
                slot_id=f"Rm{room_idx}S{slot_idx}",
                bbox=bbox,
                uid=uid,
                canonical_uid=canon,
                result=res,
            )
        )
    return out
