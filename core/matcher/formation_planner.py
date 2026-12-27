"""L3 arbitrary-team formation planner and assembler for QF (4+2) and FRR (6+4).

Clean-slate auto-formation contract:
- Pre-device spec validation and active modal check (``is_formation_screen``).
- Option A clean-slate: fast path skips clearing, toolbar cleanup, and scans when both
  rows strictly match physical slots (``strict_special_order=True`` by default),
  distinct-portrait dual-form UIDs, ``[A]`` badges (stabilized in L1), and borrow
  ownership; otherwise clears all occupied slots across both rows in one burst tap.
- Explicit ``borrow`` preflight before clearing; global 1-per-team assistant reservation.
- Completeness-gated pagination (``SCAN_INCOMPLETE`` before EOF), identity confidence
  (never bypassed at EOF or pin lookup), adjacent-page badge fusion, ordinary-over-guest
  preference, deferred EOF blocking, safe Page-1 pin reorder, safe placeholder borrow,
  dual-form left-panel switching, strict final verification, Start Skills, and
  feature-driven confirmation via ``close_formation_modal``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Mapping, Sequence

import numpy as np

from core.matcher.catalog import IconCatalog, MatcherBank, get_matcher_bank
from core.matcher.formation_matcher import (
    BottomBarState,
    FormationMode,
    FormationSlotState,
    SourceTab,
    detect_has_assistant_bar,
    detect_left_panel_style_index,
    has_left_panel_style_button,
    is_formation_screen,
    match_left_panel_portrait,
    read_bottom_bar,
    read_candidate_grid,
    read_toolbar_state,
    read_top_source_tab,
)
from core.matcher.formation_ops import (
    FormationError,
    PageScanSummary,
    SCAN_STOP_TARGET_FOUND,
    _burst_tap,
    _current_frame,
    _resolve_server,
    _tap,
    close_formation_modal,
    configure_start_skills,
    ensure_clean_compact_desc,
    ensure_left_panel_dual_form,
    ensure_source_tab,
    iter_candidate_pages,
    reset_tab_scroll_to_top,
)

SquadTab = Literal["STRIKER", "SPECIAL"]
_MAX_START_SKILLS = 5
_MAX_CLEAR_RETRIES = 3
_MAX_REORDER_RETRIES = 2
_MAX_FINAL_SETTLE_RETRIES = 2
_SLOT_SETTLE_RETRIES = 3


@dataclass(frozen=True)
class FormationSpec:
    """Desired team composition and assembly options."""

    strikers: Sequence[str | int]
    specials: Sequence[str | int]
    start_skills: Sequence[str | int] | None = None
    mode: FormationMode = "qf"
    strict_special_order: bool = True
    allow_reassign: bool = True
    confirm: bool = False
    read_only: bool = False
    borrow: str | int | None = None
    borrow_if_unavailable: bool = False


@dataclass(frozen=True)
class ResolvedFormationSpec:
    """Validated specification with canonical SchaleDB UIDs."""

    mode: FormationMode
    strikers: tuple[str, ...]
    specials: tuple[str, ...]
    start_skills: tuple[str, ...] | None
    strict_special_order: bool
    allow_reassign: bool
    confirm: bool
    read_only: bool
    borrow_uid: str | None = None
    borrow_if_unavailable: bool = False


@dataclass(frozen=True)
class SquadDiff:
    """Minimal diff between current bottom-bar students and a target squad list."""

    remove_indices: tuple[int, ...]
    missing_uids: tuple[str, ...]
    needs_reorder: bool


@dataclass
class FormationResult:
    """Structured outcome returned by ``assemble_team``."""

    ok: bool
    mode: FormationMode
    confirmed: bool
    read_only: bool
    strikers: list[str | None]
    specials: list[str | None]
    start_skills_selected: list[str] | None = None
    start_skill_max_slots: int | None = None
    pages_scanned: int = 0
    reordered_tabs: list[str] = field(default_factory=list)
    switched_dual_forms: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    borrowed_uid: str | None = None
    borrowed_slot_id: str | None = None
    unowned_uids: list[str] = field(default_factory=list)
    used_dimmed_uids: list[str] = field(default_factory=list)
    other_squad_uids: list[str] = field(default_factory=list)
    borrow_failed_uids: list[str] = field(default_factory=list)


@dataclass
class _ScanDiagnostics:
    unowned_uids: list[str] = field(default_factory=list)
    used_dimmed_uids: list[str] = field(default_factory=list)
    other_squad_uids: list[str] = field(default_factory=list)
    borrow_failed_uids: list[str] = field(default_factory=list)


@dataclass
class _TabScanOutcome:
    fallback_borrow_candidates: list[str] = field(default_factory=list)
    unrecoverable_uncertain: list[str] = field(default_factory=list)
    unrecoverable_duplicate: list[str] = field(default_factory=list)
    unrecoverable_dimmed: list[str] = field(default_factory=list)
    unrecoverable_other_squad: list[str] = field(default_factory=list)
    unrecoverable_badge: list[str] = field(default_factory=list)
    unrecoverable_unowned: list[str] = field(default_factory=list)
    anonymous_blocked_count: int = 0


@dataclass
class _BorrowBudget:
    explicit_uid: str | None = None
    explicit_base_key: str | None = None
    explicit_tab: SquadTab | None = None
    consumed_uid: str | None = None
    consumed_tab: SquadTab | None = None

    def mark_consumed(self, uid: str, tab: SquadTab) -> None:
        self.consumed_uid, self.consumed_tab = uid, tab


@dataclass(frozen=True)
class _CandidateEvidence:
    card: FormationSlotState
    page_idx: int
    rank: tuple[int, ...]


@dataclass
class _AssemblyContext:
    mode: FormationMode
    server: str
    bank: MatcherBank
    diag: _ScanDiagnostics = field(default_factory=_ScanDiagnostics)
    budget: _BorrowBudget = field(default_factory=_BorrowBudget)
    pages_scanned: int = 0
    bottom_cache: dict[tuple[int, str], tuple[np.ndarray, BottomBarState]] = field(default_factory=dict)
    verified_borrow_uids: set[str] = field(default_factory=set)

    def read_bottom(self, frame: np.ndarray) -> BottomBarState:
        key = (id(frame), self.mode)
        cached = self.bottom_cache.get(key)
        if cached is not None and cached[0] is frame:
            return cached[1]
        if len(self.bottom_cache) >= 8:
            self.bottom_cache.clear()
        bottom = read_bottom_bar(frame, self.mode, self.server, bank=self.bank)
        self.bottom_cache[key] = (frame, bottom)
        return bottom

    def invalidate_bottom(self) -> None:
        self.bottom_cache.clear()

    def row_of(self, frame: np.ndarray, tab: SquadTab) -> list[FormationSlotState]:
        bb = self.read_bottom(frame)
        return bb.strikers if tab == "STRIKER" else bb.specials


def _append_unique(items: list[str], value: str) -> None:
    if value not in items:
        items.append(value)


def _is_slot_occupied(slot: FormationSlotState) -> bool:
    return bool(slot.occupied or slot.status != "EMPTY")


def _is_unverifiable_identical_dual_form(uid: str, catalog: IconCatalog) -> bool:
    return catalog.is_dual_form(uid) and not catalog.dual_form_has_distinct_portraits(uid)


def _slot_matches_target_uid(
    slot: FormationSlotState, target_uid: str, catalog: IconCatalog, *, exact_own_dual_form: bool = True
) -> bool:
    """Match a bottom slot to ``target_uid``; assistants require exact distinct-portrait UID."""
    if not slot.student_uid:
        return False
    distinct = catalog.dual_form_has_distinct_portraits(target_uid)
    if distinct and (slot.is_assistant or exact_own_dual_form):
        return slot.student_uid == target_uid
    return catalog.dual_form_base_key(slot.student_uid) == catalog.dual_form_base_key(target_uid)


def _find_borrowed_slot(bottom: BottomBarState) -> tuple[str | None, str | None]:
    for s in (*bottom.strikers, *bottom.specials):
        if _is_slot_occupied(s) and s.is_assistant:
            return s.student_uid, s.slot_id
    return None, None


def _build_borrow_budget(resolved: ResolvedFormationSpec, catalog: IconCatalog) -> _BorrowBudget:
    if resolved.borrow_uid is None:
        return _BorrowBudget()
    bbk = catalog.dual_form_base_key(resolved.borrow_uid)
    explicit_tab: SquadTab = "STRIKER" if bbk in {catalog.dual_form_base_key(u) for u in resolved.strikers} else "SPECIAL"
    return _BorrowBudget(explicit_uid=resolved.borrow_uid, explicit_base_key=bbk, explicit_tab=explicit_tab)


def _check_formation_screen(frame: np.ndarray, mode: FormationMode, server: str) -> None:
    if not is_formation_screen(frame, mode, server):
        raise FormationError("NOT_FORMATION_SCREEN", f"Not an active {mode.upper()} formation screen ({server}).")


def _read_source_tab_checked(baas: Any, frame: np.ndarray) -> tuple[np.ndarray, SourceTab]:
    src = read_top_source_tab(frame)
    if src == "UNCERTAIN":
        frame = _current_frame(baas, refresh=True)
        src = read_top_source_tab(frame)
    if src == "UNCERTAIN":
        raise FormationError("SOURCE_TAB_UNCERTAIN", "Could not classify My Students / Assistant top tab bar.")
    return frame, src


def _ensure_my_students_tab(baas: Any, ctx: _AssemblyContext, frame: np.ndarray) -> tuple[np.ndarray, SourceTab]:
    frame, src = _read_source_tab_checked(baas, frame)
    if src == "ASSISTANT":
        frame = ensure_source_tab(baas, ctx.mode, "MY_STUDENTS", server=ctx.server)
        ctx.invalidate_bottom()
        src = "MY_STUDENTS"
    return frame, src


def _settle_if_needed(
    baas: Any, ctx: _AssemblyContext, frame: np.ndarray, predicate: Callable[[np.ndarray], bool],
    *, retries: int = 1,
) -> tuple[np.ndarray, bool]:
    for _ in range(retries):
        if predicate(frame):
            return frame, True
        frame = _current_frame(baas, refresh=True)
        ctx.invalidate_bottom()
    return frame, predicate(frame)


def _validate_max_pages(max_pages_per_tab: int) -> None:
    if isinstance(max_pages_per_tab, bool) or not isinstance(max_pages_per_tab, int) or max_pages_per_tab <= 0:
        raise FormationError("INVALID_SPEC", f"max_pages_per_tab must be > 0 int, got {max_pages_per_tab!r}.")


def resolve_formation_spec(spec: FormationSpec, catalog: IconCatalog) -> ResolvedFormationSpec:
    """Validate and resolve all student references to exact SchaleDB UIDs."""
    def _req(cond: bool, code: str, msg: str) -> None:
        if not cond:
            raise FormationError(code, msg)

    _req(spec.mode in ("qf", "frr"), "INVALID_SPEC", f"Unsupported mode {spec.mode!r}; expected 'qf' or 'frr'.")
    _req(
        not isinstance(spec.strikers, (str, bytes)) and not isinstance(spec.specials, (str, bytes)),
        "INVALID_SPEC", "strikers and specials must be sequences, not a bare string.",
    )
    _req(
        spec.start_skills is None or not isinstance(spec.start_skills, (str, bytes)),
        "INVALID_SPEC", "start_skills must be a sequence (or None), not a bare string.",
    )
    max_s, max_b = (4, 2) if spec.mode == "qf" else (6, 4)
    _req(len(spec.strikers) <= max_s, "TOO_MANY_STRIKERS", f"Mode {spec.mode!r} allows at most {max_s} strikers.")
    _req(len(spec.specials) <= max_b, "TOO_MANY_SPECIALS", f"Mode {spec.mode!r} allows at most {max_b} specials.")

    def _res_one(q: str | int, squad: str | None = None, *, ambig: bool = False) -> str:
        uid = catalog.resolve_student(q, allow_ambiguous_dual_form=ambig)
        _req(uid is not None, "UNKNOWN_STUDENT", f"Unknown student: {q!r}.")
        assert uid is not None
        if squad is not None:
            actual = catalog.student_by_uid[uid].get("squad_type")
            _req(actual == squad, "WRONG_SQUAD_TYPE", f"Student {uid} ({q!r}) is {actual}, expected {squad}.")
        return uid

    strikers = tuple(_res_one(q, "Main") for q in spec.strikers)
    specials = tuple(_res_one(q, "Support") for q in spec.specials)
    seen_base: dict[str, str] = {}
    for uid in (*strikers, *specials):
        bk = catalog.dual_form_base_key(uid)
        _req(bk not in seen_base, "DUPLICATE_STUDENT", f"Duplicate student or dual-form conflict: {uid}.")
        seen_base[bk] = uid

    borrow_uid: str | None = None
    if spec.borrow is not None:
        borrow_uid = _res_one(spec.borrow)
        bbk = catalog.dual_form_base_key(borrow_uid)
        _req(bbk in seen_base, "BORROW_NOT_IN_TEAM", f"Borrow student {borrow_uid} is not in the target team.")
        _req(
            seen_base[bbk] == borrow_uid, "BORROW_DUAL_FORM_MISMATCH",
            f"Borrow {borrow_uid} does not match team dual-form UID {seen_base[bbk]}.",
        )

    start_skills: tuple[str, ...] | None = None
    if spec.start_skills is not None:
        team_size = len(strikers) + len(specials)
        _req(
            len(spec.start_skills) <= team_size, "INVALID_SPEC",
            f"Requested {len(spec.start_skills)} start skills for a {team_size}-student team.",
        )
        _req(
            len(spec.start_skills) <= _MAX_START_SKILLS, "INVALID_SPEC",
            f"Mode {spec.mode!r} supports at most {_MAX_START_SKILLS} start skills.",
        )
        resolved_ss: list[str] = []
        seen_ss: set[str] = set()
        for q in spec.start_skills:
            uid = _res_one(q, ambig=True)
            bk = catalog.dual_form_base_key(uid)
            _req(bk in seen_base, "START_SKILL_NOT_IN_TEAM", f"Start-skill student {uid} not in target team.")
            _req(bk not in seen_ss, "DUPLICATE_START_SKILL", f"Duplicate student in start_skills: {uid}.")
            seen_ss.add(bk)
            resolved_ss.append(uid)
        start_skills = tuple(resolved_ss)

    return ResolvedFormationSpec(
        mode=spec.mode, strikers=strikers, specials=specials, start_skills=start_skills,
        strict_special_order=bool(spec.strict_special_order), allow_reassign=bool(spec.allow_reassign),
        confirm=bool(spec.confirm), read_only=bool(spec.read_only),
        borrow_uid=borrow_uid, borrow_if_unavailable=bool(spec.borrow_if_unavailable),
    )


def _match_row_slots(
    slots: Sequence[FormationSlotState],
    target_uids: Sequence[str],
    catalog: IconCatalog,
    *,
    strict_order: bool = True,
    exact_own_dual_form: bool = True,
    expected_borrow_uid: str | None = None,
    enforce_borrow_ownership: bool = False,
    hole_idx: int | None = None,
    tail_placed: bool = True,
    preserved_assistant_idx: int | None = None,
    tab_name: str = "",
) -> tuple[str, str] | None:
    """Unified row check backing fast-path, reorder, borrow-hole, and final verification."""
    p = tab_name or "ROW"
    if len(slots) < len(target_uids):
        return ("FINAL_VERIFY_FAILED", f"{p} has {len(slots)} slots, fewer than {len(target_uids)} targets.")
    for slot in slots:
        occ = _is_slot_occupied(slot)
        if occ and not slot.student_uid:
            return ("UNRESOLVED_SLOT", f"{p} slot {slot.slot_id} is occupied with unresolved UID.")
        if (not occ) and (slot.student_uid is not None or slot.is_assistant):
            return ("FINAL_VERIFY_FAILED", f"{p} slot {slot.slot_id} reports empty with leftover metadata.")

    if hole_idx is not None:
        for i, slot in enumerate(slots):
            occ = _is_slot_occupied(slot)
            want_empty = i == hole_idx or i >= len(target_uids) or (i > hole_idx and not tail_placed)
            if want_empty and occ:
                return ("BORROW_HOLE_VERIFY_FAILED", f"{p}[{i}] expected empty during borrow-hole check.")
            ok = occ and _slot_matches_target_uid(
                slot, target_uids[i], catalog, exact_own_dual_form=exact_own_dual_form
            )
            if not want_empty and not ok:
                return ("BORROW_HOLE_VERIFY_FAILED", f"{p}[{i}] mismatch during borrow-hole check.")
        return None

    for slot in slots[len(target_uids):]:
        if _is_slot_occupied(slot):
            return ("FINAL_VERIFY_FAILED", f"{p} slot {slot.slot_id} unexpectedly occupied by {slot.student_uid}.")

    expected_bk: str | None = None
    if enforce_borrow_ownership:
        assist = [s for s in slots if _is_slot_occupied(s) and s.is_assistant]
        if expected_borrow_uid is None:
            if assist:
                return ("FINAL_VERIFY_FAILED", f"{p} contains unexpected assistant slot(s).")
        else:
            if _is_unverifiable_identical_dual_form(expected_borrow_uid, catalog):
                return ("UNVERIFIABLE_BORROW_FORM", f"Identical-portrait borrow {expected_borrow_uid} unverifiable.")
            expected_bk = catalog.dual_form_base_key(expected_borrow_uid)
            t_keys = {catalog.dual_form_base_key(u) for u in target_uids}
            if expected_bk not in t_keys or len(assist) != 1 or assist[0].student_uid != expected_borrow_uid:
                return ("FINAL_VERIFY_FAILED", f"{p} assistant slot does not match {expected_borrow_uid}.")

    matched: set[int] = set()
    for i, want_uid in enumerate(target_uids):
        slot = slots[i]
        if not _is_slot_occupied(slot):
            return ("FINAL_VERIFY_FAILED", f"{p}[{i}] is empty (holes are not allowed).")
        if strict_order:
            if not _slot_matches_target_uid(slot, want_uid, catalog, exact_own_dual_form=exact_own_dual_form):
                return ("FINAL_VERIFY_FAILED", f"{p}[{i}] mismatch: expected {want_uid}, got {slot.student_uid}.")
            hit_uid = want_uid
        else:
            hit_idx = next(
                (
                    ti for ti, wu in enumerate(target_uids)
                    if ti not in matched and _slot_matches_target_uid(
                        slot, wu, catalog, exact_own_dual_form=exact_own_dual_form
                    )
                ),
                None,
            )
            if hit_idx is None:
                return ("FINAL_VERIFY_FAILED", f"{p} mismatch: expected {list(target_uids)}, got {[s.student_uid for s in slots]}.")
            matched.add(hit_idx)
            hit_uid = target_uids[hit_idx]
        if enforce_borrow_ownership:
            want_a = expected_bk is not None and catalog.dual_form_base_key(hit_uid) == expected_bk
            if bool(slot.is_assistant) != want_a:
                return ("FINAL_VERIFY_FAILED", f"{p}[{i}] assistant flag mismatch.")
        elif strict_order and preserved_assistant_idx is not None and bool(slot.is_assistant) != (i == preserved_assistant_idx):
            return ("FINAL_VERIFY_FAILED", f"{p}[{i}] preserved assistant flag mismatch.")
    return None


def is_tab_strictly_satisfied(
    slots: Sequence[FormationSlotState], target_uids: Sequence[str], catalog: IconCatalog,
    *, strict_order: bool, expected_borrow_uid: str | None = None,
) -> bool:
    return _match_row_slots(
        slots, target_uids, catalog, strict_order=strict_order,
        expected_borrow_uid=expected_borrow_uid, enforce_borrow_ownership=True,
    ) is None


def _row_matches_target_strict(
    row: Sequence[FormationSlotState], target_uids: Sequence[str], catalog: IconCatalog,
    *, preserved_assistant_idx: int | None = None,
) -> bool:
    return _match_row_slots(
        row, target_uids, catalog, exact_own_dual_form=False, preserved_assistant_idx=preserved_assistant_idx
    ) is None


def _verify_borrow_hole(
    row: Sequence[FormationSlotState], target_uids: Sequence[str], borrow_idx: int,
    catalog: IconCatalog, *, tail_placed: bool,
) -> bool:
    return not any(s.is_assistant for s in row) and _match_row_slots(
        row, target_uids, catalog, exact_own_dual_form=False, hole_idx=borrow_idx, tail_placed=tail_placed
    ) is None


def should_clear_whole_team(
    bottom: BottomBarState, resolved: ResolvedFormationSpec, catalog: IconCatalog
) -> bool:
    """Return True unless both STRIKER and SPECIAL rows strictly satisfy ``resolved``."""
    b = _build_borrow_budget(resolved, catalog)
    s_b = b.explicit_uid if b.explicit_tab == "STRIKER" else None
    b_b = b.explicit_uid if b.explicit_tab == "SPECIAL" else None
    return not (
        is_tab_strictly_satisfied(bottom.strikers, resolved.strikers, catalog, strict_order=True, expected_borrow_uid=s_b)
        and is_tab_strictly_satisfied(
            bottom.specials, resolved.specials, catalog,
            strict_order=resolved.strict_special_order, expected_borrow_uid=b_b,
        )
    )


def compute_squad_diff(
    current_uids: Sequence[str | None],
    target_uids: Sequence[str],
    catalog: IconCatalog,
    *,
    strict_order: bool,
    current_is_assistant: Sequence[bool] | None = None,
    borrow_uid: str | None = None,
) -> SquadDiff:
    """Lean backward-compatible diff helper (production uses Option A whole-team clear)."""
    if current_is_assistant is not None and len(current_is_assistant) != len(current_uids):
        raise ValueError("current_is_assistant length must match current_uids length.")
    t_keys = [catalog.dual_form_base_key(u) for u in target_uids]
    t_map = dict(zip(t_keys, target_uids))
    c_keys = [catalog.dual_form_base_key(u) if u else None for u in current_uids]
    b_key = catalog.dual_form_base_key(borrow_uid) if borrow_uid else None
    b_ident = bool(borrow_uid and _is_unverifiable_identical_dual_form(borrow_uid, catalog))
    remove: list[int] = []
    kept: set[str] = set()
    for i, ck in enumerate(c_keys):
        if ck is None:
            continue
        want = t_map.get(ck)
        is_a = bool(current_is_assistant[i]) if current_is_assistant is not None else False
        assist_bad = current_is_assistant is not None and (
            (b_key is None and is_a) or (b_key is not None and (
                (ck == b_key and not is_a)
                or (is_a and (ck != b_key or b_ident or current_uids[i] != borrow_uid))
            ))
        )
        dist_bad = want is not None and catalog.dual_form_has_distinct_portraits(want) and current_uids[i] != want
        if want is None or ck in kept or dist_bad or assist_bad:
            remove.append(i)
        else:
            kept.add(ck)
    missing = [u for u, tk in zip(target_uids, t_keys) if tk not in kept]
    pos_bad = any(
        (c_keys[i] if i < len(c_keys) else None) != t_keys[i] or (
            i < len(current_uids) and catalog.dual_form_has_distinct_portraits(target_uids[i])
            and current_uids[i] != target_uids[i]
        )
        for i in range(len(t_keys))
    ) or any(c_keys[i] is not None for i in range(len(t_keys), len(c_keys)))
    return SquadDiff(tuple(remove), tuple(missing), bool(strict_order and (remove or missing or pos_bad)))


def check_borrow_budget(
    budget: _BorrowBudget, tab: SquadTab, explicit_borrow_uid: str | None, fallback_candidates: Sequence[str]
) -> str | None:
    """Validate global 1-per-team borrow reservation and return the single UID to borrow."""
    needed: list[str] = [explicit_borrow_uid] if explicit_borrow_uid is not None else []
    for uid in fallback_candidates:
        _append_unique(needed, uid)
    if not needed:
        return None
    if len(needed) > 1:
        raise FormationError("BORROW_LIMIT_EXCEEDED", f"Need {len(needed)} borrows in {tab} ({', '.join(needed)}); max 1.")
    uid = needed[0]
    if budget.consumed_uid is not None:
        raise FormationError("BORROW_LIMIT_EXCEEDED", f"Cannot borrow {uid} in {tab}; slot used by {budget.consumed_uid} ({budget.consumed_tab}).")
    if explicit_borrow_uid is None and budget.explicit_uid is not None:
        raise FormationError("EXPLICIT_BORROW_RESERVED", f"Cannot fallback-borrow {uid} in {tab}; reserved for {budget.explicit_uid} ({budget.explicit_tab}).")
    return uid


def _card_tie_break(card: FormationSlotState, want_uid: str | None, allow_reassign: bool) -> tuple[int, ...]:
    return (
        0 if not card.is_preset_or_guest else 1,
        0 if not card.is_clipped else 1,
        0 if card.badge_visible else 1,
        0 if (want_uid is not None and card.student_uid == want_uid) else 1,
        0 if (not card.has_other_squad_badge or allow_reassign) else 1,
    )


def _candidate_preference_key(card: FormationSlotState, *, want_uid: str | None, allow_reassign: bool) -> tuple[int, ...]:
    return (0 if card.locator_confident else 1, 0 if not card.dimmed_uncertain else 1, *_card_tie_break(card, want_uid, allow_reassign))


def _evidence_rank(card: FormationSlotState, *, want_uid: str | None, allow_reassign: bool) -> tuple[int, ...]:
    usable = 0 if (not card.is_dimmed and not card.has_duplicate_banner) else 1
    return (0 if is_card_identity_confident(card) else 1, usable, *_card_tie_break(card, want_uid, allow_reassign))


def is_card_identity_confident(card: FormationSlotState) -> bool:
    """Return True iff ``card`` has trustworthy student identity independent of badge visibility."""
    if card.status != "MATCH" or not card.student_uid or not card.locator_confident or card.dimmed_uncertain:
        return False
    if card.is_clipped:
        min_s1 = 0.80 if card.mask_coverage >= 0.90 else 0.85
        return card.mask_coverage >= 0.65 and card.score1 >= min_s1 and card.margin >= 0.10
    return True


def can_fuse_adjacent_badge(
    card: FormationSlotState, page_idx: int, safe_badge_pages: Mapping[tuple[str, int], int], catalog: IconCatalog
) -> bool:
    if not card.student_uid or card.col_index is None:
        return False
    return safe_badge_pages.get((catalog.dual_form_base_key(card.student_uid), card.col_index)) == page_idx - 1


def _can_tap_candidate(
    card: FormationSlotState, *, allow_reassign: bool, at_confirmed_eof: bool, badge_fused_safe: bool = False
) -> bool:
    del at_confirmed_eof  # Never bypass identity confidence or badge safety at EOF.
    if not is_card_identity_confident(card) or card.has_duplicate_banner or card.is_dimmed:
        return False
    return True if allow_reassign else (not card.has_other_squad_badge and (card.badge_visible or badge_fused_safe))


def plan_page_selections(
    cards: Sequence[FormationSlotState], remaining_own: dict[str, str], target_order_by_bk: dict[str, int],
    catalog: IconCatalog, *, allow_reassign: bool, at_confirmed_eof: bool,
    page_idx: int = 0, safe_badge_pages: Mapping[tuple[str, int], int] | None = None,
) -> list[tuple[str, str, FormationSlotState]]:
    """Choose the best cleanly-tappable card per needed base key in desired target order."""
    badge_pages = safe_badge_pages or {}
    best_by_bk: dict[str, tuple[tuple[int, ...], str, FormationSlotState]] = {}
    for c in cards:
        if c.status != "MATCH" or not c.student_uid:
            continue
        bk = catalog.dual_form_base_key(c.student_uid)
        if bk not in remaining_own:
            continue
        want_uid = remaining_own[bk]
        fused = can_fuse_adjacent_badge(c, page_idx, badge_pages, catalog)
        if c.is_selected and is_card_identity_confident(c) and (c.badge_visible or fused):
            continue
        if not _can_tap_candidate(c, allow_reassign=allow_reassign, at_confirmed_eof=at_confirmed_eof, badge_fused_safe=fused):
            continue
        rank = _candidate_preference_key(c, want_uid=want_uid, allow_reassign=allow_reassign)
        if bk not in best_by_bk or rank < best_by_bk[bk][0]:
            best_by_bk[bk] = (rank, want_uid, c)
    return sorted(((bk, w, c) for bk, (_, w, c) in best_by_bk.items()), key=lambda item: target_order_by_bk.get(item[0], 999))


def _build_verified_pin_map(
    cards: Sequence[FormationSlotState], catalog: IconCatalog, *, target_uid_by_bk: dict[str, str] | None = None
) -> dict[str, FormationSlotState]:
    """Build Page-1 pin lookup strictly from identity-confident selected own cards."""
    ranked: dict[str, tuple[tuple[int, int, int], FormationSlotState]] = {}
    for c in cards:
        if (
            not is_card_identity_confident(c) or not c.student_uid or not c.is_selected
            or not c.badge_visible or c.is_dimmed or c.has_other_squad_badge or c.has_duplicate_banner
        ):
            continue
        bk = catalog.dual_form_base_key(c.student_uid)
        want_uid = target_uid_by_bk.get(bk) if target_uid_by_bk else None
        key = (
            0 if not c.is_preset_or_guest else 1,
            0 if not c.is_clipped else 1,
            0 if (want_uid is not None and c.student_uid == want_uid) else 1,
        )
        if bk not in ranked or key < ranked[bk][0]:
            ranked[bk] = (key, c)
    return {bk: card for bk, (_, card) in ranked.items()}


def _read_grid_pins(
    frame: np.ndarray, ctx: _AssemblyContext, tab: SquadTab, target_uid_by_bk: dict[str, str],
    *, is_compact: bool | None = None, has_assistant_bar: bool | None = None,
    is_multipage: bool = False, extra_pin_card: FormationSlotState | None = None,
) -> tuple[list[FormationSlotState], dict[str, FormationSlotState]]:
    if is_compact is None or has_assistant_bar is None:
        st = read_toolbar_state(frame, ctx.mode, ctx.server)
        is_compact, has_assistant_bar = st.is_compact, st.has_assistant_bar
    cards, _ = read_candidate_grid(
        frame, ctx.mode, ctx.server, is_compact=is_compact,
        squad_type=("Main" if tab == "STRIKER" else "Support"), include_clipped=True,
        is_multipage=is_multipage, skip_dimmed=False, has_assistant_bar=has_assistant_bar, bank=ctx.bank,
    )
    pins = _build_verified_pin_map(cards, ctx.bank.catalog, target_uid_by_bk=target_uid_by_bk)
    if extra_pin_card is not None and extra_pin_card.student_uid is not None:
        pins[ctx.bank.catalog.dual_form_base_key(extra_pin_card.student_uid)] = extra_pin_card
    return cards, pins


def select_safe_placeholder(
    cards: Sequence[FormationSlotState], target_key_set: set[str], catalog: IconCatalog, *, allow_reassign: bool
) -> FormationSlotState | None:
    """Pick an unbadged, full, unassigned non-target own card for placeholder-hole borrowing."""
    del allow_reassign  # Never touch another squad's unit as a placeholder.
    return next(
        (
            c for c in cards
            if c.status == "MATCH" and c.student_uid is not None
            and catalog.dual_form_base_key(c.student_uid) not in target_key_set
            and not c.is_selected and c.badge_visible and not c.has_other_squad_badge
            and not c.is_dimmed and not c.dimmed_uncertain and not c.has_duplicate_banner
            and c.locator_confident and not c.is_clipped
        ),
        None,
    )


def _clear_tabs_combined(
    baas: Any, ctx: _AssemblyContext, frame: np.ndarray, dirty_tabs: Sequence[SquadTab]
) -> np.ndarray:
    """Clear ALL occupied slots across ``dirty_tabs`` in one burst tap with ripple settle."""
    tabs_set = set(dirty_tabs)

    def _occupied(fr: np.ndarray) -> list[FormationSlotState]:
        bb = ctx.read_bottom(fr)
        # Iterate right-to-left within each row so left-shift compaction never shifts
        # remaining cards out from under subsequent taps in the same burst.
        return [
            s
            for n, r in (("STRIKER", bb.strikers), ("SPECIAL", bb.specials))
            if n in tabs_set
            for s in reversed(r)
            if _is_slot_occupied(s)
        ]

    for attempt in range(_MAX_CLEAR_RETRIES + 1):
        coords = [s.center for s in _occupied(frame)]
        if not coords:
            return frame
        frame = _burst_tap(baas, coords, duration=0.10, settle_duration=0.22, wait_frames=1)
        ctx.invalidate_bottom()
        _check_formation_screen(frame, ctx.mode, ctx.server)
        frame, ok = _settle_if_needed(baas, ctx, frame, lambda fr: not _occupied(fr), retries=_SLOT_SETTLE_RETRIES + 2)
        _check_formation_screen(frame, ctx.mode, ctx.server)
        if ok:
            return frame
        if attempt == _MAX_CLEAR_RETRIES:
            rem = [s.slot_id for s in _occupied(frame)]
            raise FormationError("CLEAR_FAILED", f"Failed to clear slot(s) in {sorted(tabs_set)}: {', '.join(rem)}.")
    return frame


def _tap_and_verify_bottom_add(
    baas: Any, ctx: _AssemblyContext, card: FormationSlotState, tab: SquadTab,
    *, expect_assistant: bool, target_uid: str | None = None,
) -> np.ndarray:
    """Click a candidate card and verify it entered the bottom bar with expected ownership."""
    cat = ctx.bank.catalog
    match_uid = target_uid or card.student_uid
    if not match_uid:
        raise FormationError("TAP_SELECT_FAILED", "Cannot select candidate without recognized UID.")
    tap_xy = card.click_center or card.center

    def _present(fr: np.ndarray) -> bool:
        return any(
            _is_slot_occupied(s) and s.student_uid
            and _slot_matches_target_uid(s, match_uid, cat, exact_own_dual_form=expect_assistant)
            and bool(s.is_assistant) == expect_assistant
            for s in ctx.row_of(fr, tab)
        )

    for _ in range(2):
        frame = _tap(baas, tap_xy, wait_frames=1)
        ctx.invalidate_bottom()
        frame, ok = _settle_if_needed(baas, ctx, frame, _present, retries=_SLOT_SETTLE_RETRIES)
        if ok:
            return frame
    src_lbl = "ASSISTANT" if expect_assistant else "MY_STUDENTS"
    raise FormationError("TAP_SELECT_FAILED", f"Tapped {match_uid} at {tap_xy} ({src_lbl}), not in {tab} bar.")


def _reorder_via_page1_pins(
    baas: Any, ctx: _AssemblyContext, tab: SquadTab, target_uids: tuple[str, ...],
    *, already_pinned_cards: list[FormationSlotState] | None = None,
    extra_pin_card: FormationSlotState | None = None,
    appended_idx: int | None = None,
) -> np.ndarray:
    """Reorder selected own slots via verified Page-1 pins with full-row retry verification."""
    cat = ctx.bank.catalog
    target_keys = [cat.dual_form_base_key(u) for u in target_uids]
    target_uid_by_bk = dict(zip(target_keys, target_uids))
    frame = _current_frame(baas)
    row = ctx.row_of(frame, tab)
    preserved_idx = next(
        (
            i for i, s in enumerate(row)
            if _is_slot_occupied(s) and s.is_assistant and i < len(target_uids)
            and _slot_matches_target_uid(s, target_uids[i], cat, exact_own_dual_form=False)
        ),
        None,
    )
    if _row_matches_target_strict(row, target_uids, cat, preserved_assistant_idx=preserved_idx):
        return frame

    def _diff(cur_row: Sequence[FormationSlotState]) -> tuple[list[int], list[int]]:
        if appended_idx is not None:
            # Move only the displaced tail behind the newly styled student. Removing
            # that student again could reset a form whose portrait cannot verify it.
            tail = target_uids[appended_idx + 1:]
            rotated = target_uids[:appended_idx] + tail + (target_uids[appended_idx],)
            if not _row_matches_target_strict(cur_row, rotated, cat) or any(s.is_assistant for s in cur_row[appended_idx:]):
                raise FormationError("REORDER_VERIFY_FAILED", f"Cannot safely restore compacted {tab} row.")
            return list(range(appended_idx, len(rotated) - 1)), list(range(appended_idx + 1, len(rotated)))
        wrong = [
            i for i, s in enumerate(cur_row)
            if i != preserved_idx and (
                (not _is_slot_occupied(s) or not s.student_uid
                 or not _slot_matches_target_uid(s, target_uids[i], cat, exact_own_dual_form=False))
                if i < len(target_uids) else _is_slot_occupied(s)
            )
        ]
        return wrong, [i for i in wrong if i < len(target_uids)]

    _, needed = _diff(row)
    if already_pinned_cards is not None:
        pins = _build_verified_pin_map(already_pinned_cards, cat, target_uid_by_bk=target_uid_by_bk)
        if extra_pin_card is not None and extra_pin_card.student_uid is not None:
            pins[cat.dual_form_base_key(extra_pin_card.student_uid)] = extra_pin_card
    else:
        frame, _ = _ensure_my_students_tab(baas, ctx, frame)
        tb = read_toolbar_state(frame, ctx.mode, ctx.server)
        pins = _read_grid_pins(
            frame, ctx, tab, target_uid_by_bk, is_compact=tb.is_compact,
            has_assistant_bar=tb.has_assistant_bar, is_multipage=True, extra_pin_card=extra_pin_card,
        )[1] if tb.active_tab == tab else {}
        if any(target_keys[i] not in pins for i in needed):
            frame = reset_tab_scroll_to_top(baas, ctx.mode, tab, server=ctx.server, force_repin=True)
            ctx.invalidate_bottom()
            _, pins = _read_grid_pins(
                frame, ctx, tab, target_uid_by_bk, is_multipage=False, extra_pin_card=extra_pin_card
            )

    def _require_pin(idx: int) -> FormationSlotState:
        card = pins.get(target_keys[idx])
        if card is None:
            raise FormationError("REORDER_PIN_MISSING", f"Verified Page-1 pin for {target_uids[idx]} missing.")
        return card

    for i in needed:
        _require_pin(i)

    for attempt in range(_MAX_REORDER_RETRIES + 1):
        row = ctx.row_of(frame, tab)
        if _row_matches_target_strict(row, target_uids, cat, preserved_assistant_idx=preserved_idx):
            return frame
        wrong, needed = _diff(row)
        coords = [row[i].center for i in reversed(wrong) if _is_slot_occupied(row[i])]
        coords.extend((_require_pin(i).click_center or _require_pin(i).center) for i in needed)
        frame = _burst_tap(baas, coords, duration=0.10, settle_duration=0.18, wait_frames=1)
        ctx.invalidate_bottom()
        frame, ok = _settle_if_needed(
            baas, ctx, frame,
            lambda fr: _row_matches_target_strict(
                ctx.row_of(fr, tab), target_uids, cat, preserved_assistant_idx=preserved_idx
            ),
            retries=_SLOT_SETTLE_RETRIES,
        )
        if ok:
            return frame
        if attempt == _MAX_REORDER_RETRIES:
            raise FormationError("REORDER_VERIFY_FAILED", f"{tab} row failed verification after reorder retries.")
    return frame


def _scan_and_select_own_targets(
    baas: Any, ctx: _AssemblyContext, resolved: ResolvedFormationSpec, tab: SquadTab,
    target_uids: tuple[str, ...], remaining_own: dict[str, str], *, max_pages: int,
) -> tuple[np.ndarray, _TabScanOutcome]:
    """Scan MY_STUDENTS via ``iter_candidate_pages`` with completeness and target-order taps."""
    cat = ctx.bank.catalog
    target_order_by_bk = {cat.dual_form_base_key(u): idx for idx, u in enumerate(target_uids)}
    outcome = _TabScanOutcome()
    frame, _ = _ensure_my_students_tab(baas, ctx, _current_frame(baas))
    frame = reset_tab_scroll_to_top(baas, ctx.mode, tab, server=ctx.server, force_repin=False)
    ctx.invalidate_bottom()
    frame, st = ensure_clean_compact_desc(baas, ctx.mode, server=ctx.server)
    ctx.invalidate_bottom()
    summary = PageScanSummary(stop_reason=SCAN_STOP_TARGET_FOUND)
    evidence: dict[str, _CandidateEvidence] = {}
    safe_badge_pages: dict[tuple[str, int], int] = {}

    for page_idx, page_frame, sb, cards in iter_candidate_pages(
        baas, ctx.mode, tab, server=ctx.server, max_pages=max_pages, include_clipped=True,
        source_tab=("MY_STUDENTS" if st.has_assistant_bar else "NONE"),
        skip_dimmed=False, has_assistant_bar=st.has_assistant_bar, bank=ctx.bank, summary=summary,
    ):
        if not getattr(baas, "flag_run", True):
            raise FormationError("ABORTED", "Task stopped via flag_run.")
        ctx.pages_scanned += 1
        frame = page_frame
        at_bottom = bool(((not sb.has_scrollbar) or sb.at_bottom) and not sb.uncertain)

        for c in cards:
            if c.has_duplicate_banner and not c.student_uid:
                outcome.anonymous_blocked_count += 1
            if c.status != "MATCH" or not c.student_uid:
                continue
            bk = cat.dual_form_base_key(c.student_uid)
            if bk not in remaining_own:
                continue
            rank = _evidence_rank(c, want_uid=remaining_own[bk], allow_reassign=resolved.allow_reassign)
            if bk not in evidence or rank < evidence[bk].rank:
                evidence[bk] = _CandidateEvidence(card=c, page_idx=page_idx, rank=rank)
            fused = can_fuse_adjacent_badge(c, page_idx, safe_badge_pages, cat)
            if (
                c.is_selected and is_card_identity_confident(c) and not c.is_dimmed
                and not c.has_duplicate_banner and not c.has_other_squad_badge and (c.badge_visible or fused)
            ):
                del remaining_own[bk]

        to_select = plan_page_selections(
            cards, remaining_own, target_order_by_bk, cat, allow_reassign=resolved.allow_reassign,
            at_confirmed_eof=at_bottom, page_idx=page_idx, safe_badge_pages=safe_badge_pages,
        )
        for bk, _, _ in to_select:
            del remaining_own[bk]
        for c in cards:
            if (
                c.status == "MATCH" and c.student_uid and c.col_index is not None and c.badge_visible
                and not c.has_other_squad_badge and not c.is_dimmed and not c.has_duplicate_banner
                and c.score1 >= 0.70 and c.margin >= 0.12
            ):
                safe_badge_pages[(cat.dual_form_base_key(c.student_uid), c.col_index)] = page_idx

        if len(to_select) == 1:
            _, want_uid, c = to_select[0]
            frame = _tap_and_verify_bottom_add(baas, ctx, c, tab, expect_assistant=False, target_uid=want_uid)
        elif to_select:
            coords = [c.click_center or c.center for _, _, c in to_select]
            frame = _burst_tap(baas, coords, duration=0.10, settle_duration=0.18, wait_frames=1)
            ctx.invalidate_bottom()

            def _dropped(fr: np.ndarray) -> list[tuple[str, str, FormationSlotState]]:
                row = ctx.row_of(fr, tab)
                return [
                    item for item in to_select
                    if not any(
                        _is_slot_occupied(s) and s.student_uid and not s.is_assistant
                        and _slot_matches_target_uid(s, item[1], cat, exact_own_dual_form=False)
                        for s in row
                    )
                ]

            frame, ok = _settle_if_needed(baas, ctx, frame, lambda fr: not _dropped(fr))
            if not ok:
                for _, want_uid, card in _dropped(frame):
                    frame = _tap_and_verify_bottom_add(baas, ctx, card, tab, expect_assistant=False, target_uid=want_uid)
        if not remaining_own:
            return frame, outcome

    if not summary.confirmed_eof:
        raise FormationError(
            "SCAN_INCOMPLETE",
            f"{tab} scan ended ({summary.stop_reason}) before EOF; unresolved: {', '.join(remaining_own.values())}.",
        )

    fb = outcome.fallback_borrow_candidates
    for bk, want_uid in list(remaining_own.items()):
        ev = evidence.get(bk)
        c = ev.card if ev is not None else None
        if c is not None and c.has_duplicate_banner and c.locator_confident:
            _append_unique(fb if resolved.borrow_if_unavailable else outcome.unrecoverable_duplicate, want_uid)
        elif c is not None and c.dimmed_uncertain:
            _append_unique(outcome.unrecoverable_uncertain, want_uid)
        elif c is not None and c.is_dimmed:
            _append_unique(ctx.diag.used_dimmed_uids, want_uid)
            _append_unique(fb if resolved.borrow_if_unavailable else outcome.unrecoverable_dimmed, want_uid)
        elif c is not None and c.has_other_squad_badge and not resolved.allow_reassign:
            _append_unique(ctx.diag.other_squad_uids, want_uid)
            _append_unique(outcome.unrecoverable_other_squad, want_uid)
        elif c is not None and not c.badge_visible and not resolved.allow_reassign:
            _append_unique(outcome.unrecoverable_badge, want_uid)
        elif c is not None and not is_card_identity_confident(c):
            assert ev is not None
            raise FormationError("SCAN_INCOMPLETE", f"Target {want_uid} in {tab} only seen clipped/unconfident (p{ev.page_idx}).")
        else:
            _append_unique(ctx.diag.unowned_uids, want_uid)
            _append_unique(fb if resolved.borrow_if_unavailable else outcome.unrecoverable_unowned, want_uid)
    return frame, outcome


def _borrow_from_assistant_tab(
    baas: Any, ctx: _AssemblyContext, tab: SquadTab, borrow_uid: str,
    *, max_pages: int = 30, expected_hole_check: tuple[tuple[str, ...], int, bool] | None = None,
) -> np.ndarray:
    """Switch to ASSISTANT, verify optional hole, select ``borrow_uid``, return to MY_STUDENTS."""
    cat = ctx.bank.catalog
    borrow_bk = cat.dual_form_base_key(borrow_uid)
    distinct = cat.dual_form_has_distinct_portraits(borrow_uid)
    try:
        frame = ensure_source_tab(baas, ctx.mode, "ASSISTANT", server=ctx.server)
        ctx.invalidate_bottom()
    except FormationError:
        _append_unique(ctx.diag.borrow_failed_uids, borrow_uid)
        raise

    if expected_hole_check is not None:
        target_uids, borrow_idx, tail_placed = expected_hole_check
        frame, ok = _settle_if_needed(
            baas, ctx, frame,
            lambda fr: _verify_borrow_hole(ctx.row_of(fr, tab), target_uids, borrow_idx, cat, tail_placed=tail_placed),
            retries=_SLOT_SETTLE_RETRIES,
        )
        if not ok:
            _append_unique(ctx.diag.borrow_failed_uids, borrow_uid)
            raise FormationError("BORROW_HOLE_VERIFY_FAILED", f"Expected empty hole at {tab}[{borrow_idx}] on Assistant frame.")

    frame = reset_tab_scroll_to_top(baas, ctx.mode, tab, server=ctx.server, force_repin=False)
    ctx.invalidate_bottom()
    frame, st = ensure_clean_compact_desc(baas, ctx.mode, server=ctx.server)
    ctx.invalidate_bottom()
    summary = PageScanSummary(stop_reason=SCAN_STOP_TARGET_FOUND)
    saw_dimmed = saw_duplicate = saw_anon_dup = saw_uncertain = saw_clipped = borrowed = False

    for _, page_frame, _, cards in iter_candidate_pages(
        baas, ctx.mode, tab, server=ctx.server, max_pages=max_pages, include_clipped=True,
        source_tab="ASSISTANT", skip_dimmed=False, has_assistant_bar=st.has_assistant_bar,
        bank=ctx.bank, summary=summary,
    ):
        if not getattr(baas, "flag_run", True):
            raise FormationError("ABORTED", "Task stopped via flag_run.")
        ctx.pages_scanned += 1
        frame = page_frame
        saw_anon_dup = saw_anon_dup or any(c.has_duplicate_banner and not c.student_uid for c in cards)
        matched = sorted(
            (
                c for c in cards
                if c.status == "MATCH" and c.student_uid
                and cat.dual_form_base_key(c.student_uid) == borrow_bk
                and (not distinct or c.student_uid == borrow_uid)
            ),
            key=lambda c: _candidate_preference_key(c, want_uid=borrow_uid, allow_reassign=True),
        )
        for c in matched:
            if c.has_duplicate_banner and c.locator_confident:
                saw_duplicate = True
            elif not is_card_identity_confident(c):
                is_clip = c.is_clipped and c.locator_confident and not c.dimmed_uncertain
                saw_clipped = saw_clipped or is_clip
                saw_uncertain = saw_uncertain or not is_clip
            elif c.is_dimmed:
                saw_dimmed = True
            else:
                if not (c.is_selected and c.badge_visible):
                    frame = _tap_and_verify_bottom_add(baas, ctx, c, tab, expect_assistant=True, target_uid=borrow_uid)
                borrowed = True
                break
        if borrowed:
            break

    if borrowed:
        ctx.budget.mark_consumed(borrow_uid, tab)
        if _is_unverifiable_identical_dual_form(borrow_uid, cat):
            want_style = cat.student_style_index(borrow_uid)
            portrait_ok = match_left_panel_portrait(frame, borrow_uid, bank=ctx.bank, allow_same_family=True)
            cur_style = detect_left_panel_style_index(frame, borrow_uid, cat) if portrait_ok else None
            if want_style is not None and portrait_ok and cur_style == want_style:
                ctx.verified_borrow_uids.add(borrow_uid)
            else:
                _append_unique(ctx.diag.borrow_failed_uids, borrow_uid)
                raise FormationError("UNVERIFIABLE_BORROW_FORM", f"Identical-portrait borrow {borrow_uid} cannot be verified.")
        frame = ensure_source_tab(baas, ctx.mode, "MY_STUDENTS", server=ctx.server)
        ctx.invalidate_bottom()
        return frame

    if not summary.confirmed_eof:
        raise FormationError("SCAN_INCOMPLETE", f"Assistant scan for {borrow_uid} in {tab} ended ({summary.stop_reason}) before EOF.")
    if saw_uncertain or saw_clipped:
        raise FormationError("SCAN_INCOMPLETE", f"Assistant {borrow_uid} in {tab} only seen uncertain or clipped before EOF.")
    _append_unique(ctx.diag.borrow_failed_uids, borrow_uid)
    reason = (
        "blocked by duplicate banner" if saw_duplicate
        else "all matching assistants dimmed/used" if saw_dimmed
        else "none available (saw obscured duplicate-banner card(s))" if saw_anon_dup
        else "no matching assistant available"
    )
    raise FormationError("BORROW_UNAVAILABLE", f"Could not borrow {borrow_uid} from ASSISTANT {tab} ({reason}).")


def _raise_unrecoverable_targets(tab: SquadTab, outcome: _TabScanOutcome) -> None:
    for uids, code, msg in (
        (outcome.unrecoverable_uncertain, "CANDIDATE_STATE_UNCERTAIN", f"Uncertain state in {tab}: "),
        (outcome.unrecoverable_other_squad, "STUDENT_IN_OTHER_SQUAD", "In other squad (allow_reassign=False): "),
        (outcome.unrecoverable_badge, "BADGE_UNVERIFIED", f"Hidden badge in {tab} (allow_reassign=False): "),
        (outcome.unrecoverable_duplicate, "STUDENT_DUPLICATE_BANNER", f"Duplicate banner in {tab}: "),
        (outcome.unrecoverable_dimmed, "STUDENT_UNAVAILABLE", "Dimmed/already used: "),
    ):
        if uids:
            raise FormationError(code, f"{msg}{', '.join(uids)}.")
    if outcome.unrecoverable_unowned:
        sfx = f" (saw {outcome.anonymous_blocked_count} obscured duplicate-banner card(s))" if outcome.anonymous_blocked_count else ""
        raise FormationError("STUDENT_NOT_FOUND", f"Missing target(s) in {tab}: {', '.join(outcome.unrecoverable_unowned)}{sfx}.")


def _place_borrow_at_exact_slot(
    baas: Any, ctx: _AssemblyContext, resolved: ResolvedFormationSpec, tab: SquadTab, borrow_uid: str,
    *, strict_order: bool, max_pages: int,
) -> tuple[np.ndarray, bool]:
    """Borrow ``borrow_uid`` into its exact slot via hole fast-path, last-slot, placeholder, or fallback."""
    cat = ctx.bank.catalog
    target_uids = resolved.strikers if tab == "STRIKER" else resolved.specials
    target_keys = [cat.dual_form_base_key(u) for u in target_uids]
    target_key_set = set(target_keys)
    borrow_bk = cat.dual_form_base_key(borrow_uid)
    want_b_idx = target_keys.index(borrow_bk)

    frame, src = _read_source_tab_checked(baas, _current_frame(baas))
    if src == "NONE":
        _append_unique(ctx.diag.borrow_failed_uids, borrow_uid)
        raise FormationError("ASSISTANT_UNAVAILABLE", "No My Students / Assistant top bar.")
    if not strict_order:
        return _borrow_from_assistant_tab(baas, ctx, tab, borrow_uid, max_pages=max_pages), False
    if _verify_borrow_hole(ctx.row_of(frame, tab), target_uids, want_b_idx, cat, tail_placed=True):
        return _borrow_from_assistant_tab(
            baas, ctx, tab, borrow_uid, max_pages=max_pages, expected_hole_check=(target_uids, want_b_idx, True)
        ), False
    if want_b_idx == len(target_keys) - 1:
        reordered = want_b_idx > 0
        if reordered:
            frame = _reorder_via_page1_pins(baas, ctx, tab, target_uids[:want_b_idx])
        return _borrow_from_assistant_tab(
            baas, ctx, tab, borrow_uid, max_pages=max_pages, expected_hole_check=(target_uids, want_b_idx, False)
        ), reordered

    frame, _ = _ensure_my_students_tab(baas, ctx, frame)
    target_uid_by_bk = dict(zip(target_keys, target_uids))
    own_keys = [k for k in target_keys if k != borrow_bk]
    page1_cards: list[FormationSlotState] | None = None
    placeholder: FormationSlotState | None = None
    tb = read_toolbar_state(frame, ctx.mode, ctx.server)
    if tb.active_tab == tab:
        cur_cards, cur_pins = _read_grid_pins(
            frame, ctx, tab, target_uid_by_bk, is_compact=tb.is_compact,
            has_assistant_bar=tb.has_assistant_bar, is_multipage=True,
        )
        cur_ph = select_safe_placeholder(cur_cards, target_key_set, cat, allow_reassign=resolved.allow_reassign)
        if cur_ph is not None and all(k in cur_pins for k in own_keys):
            page1_cards, placeholder = cur_cards, cur_ph
    if page1_cards is None:
        frame = reset_tab_scroll_to_top(baas, ctx.mode, tab, server=ctx.server, force_repin=True)
        ctx.invalidate_bottom()
        page1_cards, _ = _read_grid_pins(frame, ctx, tab, target_uid_by_bk, is_multipage=False)
        placeholder = select_safe_placeholder(page1_cards, target_key_set, cat, allow_reassign=resolved.allow_reassign)

    prefix_pins: list[FormationSlotState] = []
    if placeholder is not None and placeholder.student_uid is not None:
        temp = list(target_uids)
        temp[want_b_idx] = placeholder.student_uid
        frame = _reorder_via_page1_pins(
            baas, ctx, tab, tuple(temp), already_pinned_cards=page1_cards, extra_pin_card=placeholder
        )
        frame = _tap(baas, ctx.row_of(frame, tab)[want_b_idx].center, wait_frames=1)
        ctx.invalidate_bottom()
        frame, ok = _settle_if_needed(
            baas, ctx, frame,
            lambda fr: _verify_borrow_hole(ctx.row_of(fr, tab), target_uids, want_b_idx, cat, tail_placed=True),
            retries=_SLOT_SETTLE_RETRIES,
        )
        if ok:
            return _borrow_from_assistant_tab(
                baas, ctx, tab, borrow_uid, max_pages=max_pages, expected_hole_check=(target_uids, want_b_idx, True)
            ), True
        # A compacted row has no middle hole. Keep the verified prefix and
        # remove the shifted own tail from right to left before borrowing.
        row = ctx.row_of(frame, tab)
        compact = target_uids[:want_b_idx] + target_uids[want_b_idx + 1:]
        if not _row_matches_target_strict(row, compact, cat) or any(s.is_assistant for s in row):
            raise FormationError("BORROW_HOLE_VERIFY_FAILED", f"Could not verify removal at {tab}[{want_b_idx}].")
        coords = [s.center for s in reversed(row[want_b_idx:len(compact)])]
    else:
        pin_by_key = _build_verified_pin_map(page1_cards, cat, target_uid_by_bk=target_uid_by_bk)
        for i, key in enumerate(target_keys[:want_b_idx]):
            if key not in pin_by_key:
                raise FormationError("REORDER_PIN_MISSING", f"Verified Page-1 pin for {target_uids[i]} missing.")
            prefix_pins.append(pin_by_key[key])
        frame = _clear_tabs_combined(baas, ctx, frame, (tab,))
        coords = [pin.click_center or pin.center for pin in prefix_pins]
    if coords:
        frame = _burst_tap(baas, coords, duration=0.10, settle_duration=0.18, wait_frames=1)
        ctx.invalidate_bottom()
        frame, ok = _settle_if_needed(
            baas, ctx, frame,
            lambda fr: _verify_borrow_hole(ctx.row_of(fr, tab), target_uids, want_b_idx, cat, tail_placed=False),
            retries=_SLOT_SETTLE_RETRIES,
        )
        if not ok:
            if not prefix_pins:
                raise FormationError("BORROW_HOLE_VERIFY_FAILED", f"Could not clear the shifted tail at {tab}[{want_b_idx}].")
            frame = _clear_tabs_combined(baas, ctx, frame, (tab,))
            for i, pin in enumerate(prefix_pins):
                frame = _tap_and_verify_bottom_add(
                    baas, ctx, pin, tab, expect_assistant=False, target_uid=target_uids[i]
                )
    frame = _borrow_from_assistant_tab(
        baas, ctx, tab, borrow_uid, max_pages=max_pages, expected_hole_check=(target_uids, want_b_idx, False)
    )
    tail_uids = target_uids[want_b_idx + 1:]
    if not tail_uids:
        return frame, False
    tail_rem = {cat.dual_form_base_key(u): u for u in tail_uids}
    frame, tail_out = _scan_and_select_own_targets(baas, ctx, resolved, tab, tail_uids, tail_rem, max_pages=max_pages)
    _raise_unrecoverable_targets(tab, tail_out)
    if tail_out.fallback_borrow_candidates:
        raise FormationError(
            "BORROW_LIMIT_EXCEEDED",
            f"Tail target(s) unavailable while slot used by {borrow_uid}: {', '.join(tail_out.fallback_borrow_candidates)}.",
        )
    return _reorder_via_page1_pins(baas, ctx, tab, target_uids), True


def _sync_clean_tab(
    baas: Any, ctx: _AssemblyContext, resolved: ResolvedFormationSpec, tab: SquadTab, *, max_pages: int
) -> tuple[np.ndarray, bool]:
    cat = ctx.bank.catalog
    target_uids = resolved.strikers if tab == "STRIKER" else resolved.specials
    strict_order = True if tab == "STRIKER" else resolved.strict_special_order
    frame = _current_frame(baas)
    if any(_is_slot_occupied(s) for s in ctx.row_of(frame, tab)):
        raise FormationError("CLEAR_FAILED", f"Expected {tab} row empty before clean-slate assembly.")
    if not target_uids:
        return frame, False
    exp_uid = ctx.budget.explicit_uid if ctx.budget.explicit_tab == tab else None
    exp_bk = ctx.budget.explicit_base_key if ctx.budget.explicit_tab == tab else None
    rem = {cat.dual_form_base_key(u): u for u in target_uids if exp_bk is None or cat.dual_form_base_key(u) != exp_bk}
    outcome = _TabScanOutcome()
    if rem:
        frame, outcome = _scan_and_select_own_targets(baas, ctx, resolved, tab, target_uids, rem, max_pages=max_pages)
    _raise_unrecoverable_targets(tab, outcome)
    borrow_uid = check_borrow_budget(ctx.budget, tab, exp_uid, outcome.fallback_borrow_candidates)
    if borrow_uid is not None:
        return _place_borrow_at_exact_slot(baas, ctx, resolved, tab, borrow_uid, strict_order=strict_order, max_pages=max_pages)
    if strict_order and not _row_matches_target_strict(ctx.row_of(frame, tab), target_uids, cat):
        return _reorder_via_page1_pins(baas, ctx, tab, target_uids), True
    return frame, False


def _left_panel_matches_exact(frame: np.ndarray, uid: str, ctx: _AssemblyContext) -> bool:
    want_style = ctx.bank.catalog.student_style_index(uid)
    return (
        want_style is not None and has_left_panel_style_button(frame)
        and match_left_panel_portrait(frame, uid, bank=ctx.bank, allow_same_family=False)
        and detect_left_panel_style_index(frame, uid, ctx.bank.catalog) == want_style
    )


def _dual_slot(row: Sequence[FormationSlotState], uid: str, cat: IconCatalog) -> FormationSlotState:
    matches = [
        s for s in row if _is_slot_occupied(s) and _slot_matches_target_uid(s, uid, cat, exact_own_dual_form=False)
    ]
    if len(matches) != 1:
        raise FormationError("DUAL_FORM_SLOT_MISSING", f"Cannot locate a unique slot for {uid}.")
    return matches[0]


def _enforce_dual_forms(
    baas: Any, ctx: _AssemblyContext, resolved: ResolvedFormationSpec, reordered_tabs: list[str] | None = None,
) -> list[str]:
    """Ensure every own dual-form student is on its exact target StyleId."""
    cat = ctx.bank.catalog
    switched: list[str] = []
    if resolved.read_only:
        return switched
    for tab, target_uids in (("STRIKER", resolved.strikers), ("SPECIAL", resolved.specials)):
        dual_targets = [u for u in target_uids if cat.is_dual_form(u)]
        if not dual_targets:
            continue
        frame = _current_frame(baas)
        target_uid_by_bk = {cat.dual_form_base_key(u): u for u in target_uids}
        for uid in dual_targets:
            slot = _dual_slot(ctx.row_of(frame, tab), uid, cat)
            if slot.is_assistant or (cat.dual_form_has_distinct_portraits(uid) and slot.student_uid == uid):
                continue
            if _left_panel_matches_exact(frame, uid, ctx):
                continue

            # A previous switch may have reordered the row or repinned the grid.
            frame, _ = _ensure_my_students_tab(baas, ctx, frame)
            frame, st = ensure_clean_compact_desc(baas, ctx.mode, server=ctx.server)
            ctx.invalidate_bottom()
            key = cat.dual_form_base_key(uid)
            pins = _read_grid_pins(
                frame, ctx, tab, target_uid_by_bk, is_compact=st.is_compact,
                has_assistant_bar=st.has_assistant_bar, is_multipage=True,
            )[1] if st.active_tab == tab else {}
            if key not in pins:
                frame = reset_tab_scroll_to_top(baas, ctx.mode, tab, server=ctx.server, force_repin=True)
                ctx.invalidate_bottom()
                _, pins = _read_grid_pins(
                    frame, ctx, tab, target_uid_by_bk, is_compact=st.is_compact,
                    has_assistant_bar=st.has_assistant_bar, is_multipage=False,
                )
            row = ctx.row_of(frame, tab)
            slot = _dual_slot(row, uid, cat)
            if slot.is_assistant or _left_panel_matches_exact(frame, uid, ctx):
                continue
            pin_card = pins.get(key)
            if pin_card is None:
                raise FormationError("DUAL_FORM_PIN_MISSING", f"Verified Page-1 pin for {uid} not found.")

            # A removal can leave a hole or shift the tail left. Require exactly
            # the other students in order, including their ownership, in either case.
            remaining = [s for s in row if s is not slot and _is_slot_occupied(s)]

            def _removed(fr: np.ndarray) -> bool:
                if not is_formation_screen(fr, ctx.mode, ctx.server):
                    return False
                occupied = [s for s in ctx.row_of(fr, tab) if _is_slot_occupied(s)]
                return len(occupied) == len(remaining) and all(
                    old.student_uid and old.is_assistant == cur.is_assistant
                    and _slot_matches_target_uid(cur, old.student_uid, cat, exact_own_dual_form=False)
                    for old, cur in zip(remaining, occupied)
                )

            frame = _tap(baas, slot.center, wait_frames=1)
            ctx.invalidate_bottom()
            frame, removed = _settle_if_needed(baas, ctx, frame, _removed, retries=_SLOT_SETTLE_RETRIES)
            if not removed:
                raise FormationError("DUAL_FORM_PANEL_OPEN_FAILED", f"Failed to unselect {slot.slot_id} for {uid}.")
            frame = _tap_and_verify_bottom_add(baas, ctx, pin_card, tab, expect_assistant=False, target_uid=uid)
            frame, pre_ok = _settle_if_needed(
                baas, ctx, frame, lambda fr: match_left_panel_portrait(fr, uid, bank=ctx.bank, allow_same_family=True),
                retries=_SLOT_SETTLE_RETRIES,
            )
            if not pre_ok:
                raise FormationError("DUAL_FORM_PANEL_MISMATCH", f"Left panel portrait did not match {uid}.")
            current = _dual_slot(ctx.row_of(frame, tab), uid, cat)
            if current.is_assistant:
                raise FormationError("DUAL_FORM_PANEL_MISMATCH", f"Expected an own slot for {uid}.")
            frame, toggled = ensure_left_panel_dual_form(
                baas, uid, server=ctx.server, mode=ctx.mode, bottom_slot_id=current.slot_id, bank=ctx.bank
            )
            ctx.invalidate_bottom()
            frame, post_ok = _settle_if_needed(
                baas, ctx, frame, lambda fr: match_left_panel_portrait(fr, uid, bank=ctx.bank, allow_same_family=False),
                retries=_SLOT_SETTLE_RETRIES,
            )
            if not post_ok:
                raise FormationError("DUAL_FORM_SWITCH_FAILED", f"Left panel portrait mismatch for {uid} after toggle.")
            if toggled:
                switched.append(uid)
            if current.slot_id != slot.slot_id and (tab == "STRIKER" or resolved.strict_special_order):
                frame = _reorder_via_page1_pins(baas, ctx, tab, target_uids, appended_idx=target_uids.index(uid))
                if reordered_tabs is not None:
                    _append_unique(reordered_tabs, tab)
    return switched


def verify_final_bottom_bar(
    bottom: BottomBarState, resolved: ResolvedFormationSpec, catalog: IconCatalog,
    *, verified_borrow_uids: set[str] | None = None, consumed_borrow: tuple[str, SquadTab] | None = None,
) -> tuple[str | None, str | None]:
    """Strictly verify physical slots, distinct-portrait UIDs, and symmetric assistant ownership."""
    verified_set = verified_borrow_uids or set()
    target_uid_by_bk = {catalog.dual_form_base_key(u): u for u in (*resolved.strikers, *resolved.specials)}
    for tab_name, row, targets, strict in (
        ("STRIKER", bottom.strikers, resolved.strikers, True),
        ("SPECIAL", bottom.specials, resolved.specials, resolved.strict_special_order),
    ):
        err = _match_row_slots(row, targets, catalog, strict_order=strict, exact_own_dual_form=True, tab_name=tab_name)
        if err is not None:
            raise FormationError(*err)
    assist = [
        (t, s) for t, row in (("STRIKER", bottom.strikers), ("SPECIAL", bottom.specials))
        for s in row if _is_slot_occupied(s) and s.is_assistant
    ]
    if len(assist) > 1:
        raise FormationError("BORROW_LIMIT_EXCEEDED", f"Final bar contains {len(assist)} assistant slots (max 1).")
    if resolved.borrow_uid is not None:
        if len(assist) != 1:
            raise FormationError("FINAL_VERIFY_FAILED", f"Explicit borrow {resolved.borrow_uid} missing assistant flag.")
        _, b_slot = assist[0]
        if not _slot_matches_target_uid(b_slot, resolved.borrow_uid, catalog):
            raise FormationError("FINAL_VERIFY_FAILED", f"Assistant {b_slot.slot_id} holds {b_slot.student_uid}, expected {resolved.borrow_uid}.")
        if _is_unverifiable_identical_dual_form(resolved.borrow_uid, catalog) and resolved.borrow_uid not in verified_set:
            raise FormationError("UNVERIFIABLE_BORROW_FORM", f"Identical-portrait borrow {resolved.borrow_uid} unverifiable.")
        return resolved.borrow_uid, b_slot.slot_id
    if not assist:
        if consumed_borrow is not None:
            raise FormationError("FINAL_VERIFY_FAILED", f"Recorded borrow {consumed_borrow[0]} ({consumed_borrow[1]}) missing from final bar.")
        return None, None
    tab_name, b_slot = assist[0]
    if not resolved.borrow_if_unavailable:
        raise FormationError("FINAL_VERIFY_FAILED", f"Unexpected assistant slot {b_slot.slot_id} ({b_slot.student_uid}).")
    assert b_slot.student_uid is not None
    want_uid = target_uid_by_bk[catalog.dual_form_base_key(b_slot.student_uid)]
    if consumed_borrow is None or (want_uid, tab_name) != consumed_borrow:
        raise FormationError("FINAL_VERIFY_FAILED", "Unexpected unauthorized assistant slot in final bar.")
    if _is_unverifiable_identical_dual_form(want_uid, catalog) and want_uid not in verified_set:
        raise FormationError("UNVERIFIABLE_BORROW_FORM", f"Fallback identical-portrait borrow {want_uid} unverifiable.")
    return want_uid, b_slot.slot_id


def assemble_team(
    baas: Any, spec: FormationSpec, *, server: str | None = None,
    bank: MatcherBank | None = None, max_pages_per_tab: int = 30,
) -> FormationResult:
    """Assemble ``spec`` inside an already-open Quick Formation (4+2) or FRR (6+4) modal."""
    _validate_max_pages(max_pages_per_tab)
    mb = bank or get_matcher_bank()
    cat = mb.catalog
    resolved = resolve_formation_spec(spec, cat)
    srv = _resolve_server(baas, server)
    ctx = _AssemblyContext(mode=resolved.mode, server=srv, bank=mb, budget=_build_borrow_budget(resolved, cat))
    reordered_tabs: list[str] = []
    switched_dual_forms: list[str] = []

    def _result(ok: bool, **kw: Any) -> FormationResult:
        return FormationResult(
            ok=ok, mode=resolved.mode, confirmed=kw.get("confirmed", False),
            read_only=kw.get("read_only", False), strikers=kw.get("strikers", []),
            specials=kw.get("specials", []), start_skills_selected=kw.get("ss_selected"),
            start_skill_max_slots=kw.get("ss_max"), pages_scanned=ctx.pages_scanned,
            reordered_tabs=reordered_tabs, switched_dual_forms=switched_dual_forms,
            error_code=kw.get("error_code"), error_message=kw.get("error_message"),
            borrowed_uid=kw.get("borrowed_uid"), borrowed_slot_id=kw.get("borrowed_slot_id"),
            unowned_uids=list(ctx.diag.unowned_uids), used_dimmed_uids=list(ctx.diag.used_dimmed_uids),
            other_squad_uids=list(ctx.diag.other_squad_uids), borrow_failed_uids=list(ctx.diag.borrow_failed_uids),
        )

    try:
        frame = _current_frame(baas, refresh=True)
        _check_formation_screen(frame, resolved.mode, srv)
        init_bottom = ctx.read_bottom(frame)
        if resolved.read_only:
            b_uid, b_slot = _find_borrowed_slot(init_bottom)
            return _result(
                True, read_only=True, strikers=[s.student_uid for s in init_bottom.strikers],
                specials=[s.student_uid for s in init_bottom.specials],
                borrowed_uid=b_uid, borrowed_slot_id=b_slot,
            )
        if resolved.borrow_uid is not None:
            checked_frame = frame
            frame, pre_src = _read_source_tab_checked(baas, frame)
            if pre_src == "NONE":
                _append_unique(ctx.diag.borrow_failed_uids, resolved.borrow_uid)
                raise FormationError("ASSISTANT_UNAVAILABLE", "No My Students / Assistant top bar.")
            if frame is not checked_frame:
                init_bottom = ctx.read_bottom(frame)
        if should_clear_whole_team(init_bottom, resolved, cat):
            frame = _clear_tabs_combined(baas, ctx, frame, ("STRIKER", "SPECIAL"))
            tabs_needed: list[SquadTab] = [t for t in ("STRIKER", "SPECIAL") if (resolved.strikers if t == "STRIKER" else resolved.specials)]
            if tabs_needed:
                frame, _ = _ensure_my_students_tab(baas, ctx, frame)
                frame, _ = ensure_clean_compact_desc(baas, resolved.mode, server=srv)
                ctx.invalidate_bottom()
                for tab in tabs_needed:
                    frame, reordered = _sync_clean_tab(baas, ctx, resolved, tab, max_pages=max_pages_per_tab)
                    if reordered:
                        reordered_tabs.append(tab)
        switched_dual_forms = _enforce_dual_forms(baas, ctx, resolved, reordered_tabs)
        cur_frame = _current_frame(baas)
        _check_formation_screen(cur_frame, resolved.mode, srv)
        if detect_has_assistant_bar(cur_frame, resolved.mode):
            cur_frame, _ = _ensure_my_students_tab(baas, ctx, cur_frame)
        consumed = (
            (ctx.budget.consumed_uid, ctx.budget.consumed_tab)
            if ctx.budget.consumed_uid and ctx.budget.consumed_tab else None
        )
        final_bottom: BottomBarState | None = None
        borrowed_uid = borrowed_slot_id = None
        for settle_idx in range(_MAX_FINAL_SETTLE_RETRIES + 1):
            final_bottom = ctx.read_bottom(cur_frame)
            try:
                borrowed_uid, borrowed_slot_id = verify_final_bottom_bar(
                    final_bottom, resolved, cat,
                    verified_borrow_uids=ctx.verified_borrow_uids, consumed_borrow=consumed,
                )
                break
            except FormationError as exc:
                if exc.code != "UNRESOLVED_SLOT" or settle_idx >= _MAX_FINAL_SETTLE_RETRIES:
                    raise
                cur_frame = _current_frame(baas, refresh=True)
                ctx.invalidate_bottom()
                _check_formation_screen(cur_frame, resolved.mode, srv)
        assert final_bottom is not None
        ss_selected: list[str] | None = None
        ss_max: int | None = None
        if resolved.start_skills is not None:
            ss_selected, ss_max = configure_start_skills(
                baas, resolved.mode, final_bottom, list(resolved.start_skills),
                server=srv, confirm=resolved.confirm, bank=mb,
            )
        confirmed = False
        if resolved.confirm:
            close_formation_modal(baas, confirm=True, mode=resolved.mode, server=srv)
            confirmed = True
        return _result(
            True, confirmed=confirmed, strikers=[s.student_uid for s in final_bottom.strikers],
            specials=[s.student_uid for s in final_bottom.specials],
            ss_selected=ss_selected, ss_max=ss_max,
            borrowed_uid=borrowed_uid, borrowed_slot_id=borrowed_slot_id,
        )
    except FormationError as exc:
        strikers_out: list[str | None] = []
        specials_out: list[str | None] = []
        borrowed_uid = borrowed_slot_id = None
        if exc.code != "NOT_FORMATION_SCREEN":
            try:
                cur_frame = _current_frame(baas)
                if is_formation_screen(cur_frame, resolved.mode, srv):
                    cur_bb = ctx.read_bottom(cur_frame)
                    strikers_out = [s.student_uid for s in cur_bb.strikers]
                    specials_out = [s.student_uid for s in cur_bb.specials]
                    borrowed_uid, borrowed_slot_id = _find_borrowed_slot(cur_bb)
            except Exception:
                pass
        return _result(
            False, read_only=resolved.read_only, strikers=strikers_out, specials=specials_out,
            borrowed_uid=borrowed_uid, borrowed_slot_id=borrowed_slot_id,
            error_code=exc.code, error_message=str(exc),
        )
