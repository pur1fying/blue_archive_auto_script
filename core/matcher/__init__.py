"""Shared template-free SchaleDB icon matching primitives (pure OpenCV + NumPy).

This package is strictly headless (zero ``gui.*`` imports and zero ``time.sleep``
calls) and hosts:
- Pure-geometry static masks and pure-backdrop HSV belt loading (``mask_standards``).
- Periodic 1D row-anchor scroll locator (``scroll_locator``).
- Two-stage margin-gated masked ZNCC engine with Sobel, foreground-alpha focus,
  and discriminative focus (``engine``).
- Active SchaleDB catalog, dual-form metadata, legacy crafting key mapping, and
  lazy matcher bank (``catalog``).
- Task-level helpers for Lesson (``lesson_matcher``), Crafting
  (``crafting_matcher``), and Formation + Start Skills (``formation_matcher``,
  ``formation_ops``, ``formation_planner``).
"""

from __future__ import annotations

from core.matcher.catalog import (
    ASSETS_ROOT,
    AmbiguousDualFormError,
    IconCatalog,
    MatcherBank,
    get_catalog,
    get_matcher_bank,
)
from core.matcher.crafting_matcher import (
    match_crafting_frame,
    match_crafting_slot_at_bar,
    match_crafting_slots_batch,
)
from core.matcher.engine import (
    DIMMED_MAX_BRIGHT_PIXELS,
    DIMMED_PIXEL_THRESHOLD,
    RARITY_TIERS,
    HsvRarityClassifier,
    MatchResult,
    TierPrediction,
    TwoStageZnccMatcher,
    is_dimmed_student_card,
)
from core.matcher.formation_matcher import (
    read_bottom_bar,
    read_candidate_grid,
    read_toolbar_state,
)
from core.matcher.formation_ops import FormationError
from core.matcher.formation_planner import FormationResult, FormationSpec, assemble_team
from core.matcher.lesson_matcher import scan_lesson_all_locations, scan_lesson_room

__all__ = [
    "ASSETS_ROOT",
    "AmbiguousDualFormError",
    "DIMMED_MAX_BRIGHT_PIXELS",
    "DIMMED_PIXEL_THRESHOLD",
    "FormationError",
    "FormationResult",
    "FormationSpec",
    "HsvRarityClassifier",
    "IconCatalog",
    "MatchResult",
    "MatcherBank",
    "RARITY_TIERS",
    "TierPrediction",
    "TwoStageZnccMatcher",
    "assemble_team",
    "get_catalog",
    "get_matcher_bank",
    "is_dimmed_student_card",
    "match_crafting_frame",
    "match_crafting_slot_at_bar",
    "match_crafting_slots_batch",
    "read_bottom_bar",
    "read_candidate_grid",
    "read_toolbar_state",
    "scan_lesson_all_locations",
    "scan_lesson_room",
]
