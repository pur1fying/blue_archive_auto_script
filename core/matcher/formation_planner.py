"""L3 arbitrary-team formation planner and assembler for QF (4+2) and FRR (6+4).

Implements the finalized design contract:
- Pure diff against the current bottom squad bar first (zero redundant scrolling).
- Compact 6x3 view, descending sort, automatic dirty-filter reset (Reset All ->
  Confirm), and scrollbar-track click paging (no swipe drags).
- Single-pass early-stop batch selection per tab.
- Fast O(1) Page-1 reordering for strict STRIKER order (and optional
  ``strict_special_order=True``): toggling tabs re-pins all selected students to
  row 0 of Page 1, and unselecting a bottom slot leaves its candidate card pinned
  in place, so wrong-position slots are re-clicked directly without rescanning.
- Metadata-driven dual-form handling (``LinkedCharacterId`` / ``StyleId``): bare
  ambiguous names raise ``AmbiguousDualFormError``; exact UIDs are verified and
  switched via the static left-panel toggle after reordering completes.
- Exact-set Start Skill configuration (``None`` = untouched, ``[]`` = clear all).
- Fail-closed safety: missing or dimmed/already-used cards abort without clicking
  Confirm; other-squad grey badges are reassigned by default unless
  ``allow_reassign=False``; ``confirm=False`` and ``read_only=False`` defaults
  protect the player's saved squad during debugging and data collection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Sequence

import numpy as np

from core.matcher.catalog import IconCatalog, MatcherBank, get_matcher_bank
from core.matcher.formation_matcher import (
    BottomBarState,
    FormationMode,
    FormationSlotState,
    read_bottom_bar,
    read_candidate_grid,
    read_toolbar_state,
)
from core.matcher.formation_ops import (
    FormationError,
    _current_frame,
    _tap,
    close_formation_modal,
    configure_start_skills,
    ensure_clean_compact_desc,
    ensure_left_panel_dual_form,
    page_scrollbar_down,
    reset_tab_scroll_to_top,
)


@dataclass(frozen=True)
class FormationSpec:
    """Desired team composition and assembly options."""

    strikers: Sequence[str | int]
    specials: Sequence[str | int]
    start_skills: Sequence[str | int] | None = None
    mode: FormationMode = "qf"
    strict_special_order: bool = False
    allow_reassign: bool = True
    confirm: bool = False
    read_only: bool = False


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


@dataclass(frozen=True)
class SquadDiff:
    """Minimal diff between current bottom-bar students and a target squad list."""

    remove_indices: tuple[int, ...]  # Bottom slots holding unwanted students
    missing_uids: tuple[str, ...]    # Target UIDs absent from current bottom bar
    needs_reorder: bool              # True when membership matches (after add/remove) but order differs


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


def resolve_formation_spec(spec: FormationSpec, catalog: IconCatalog) -> ResolvedFormationSpec:
    """Validate and resolve all student references to exact SchaleDB UIDs."""
    max_s = 4 if spec.mode == "qf" else 6
    max_b = 2 if spec.mode == "qf" else 4
    if len(spec.strikers) > max_s:
        raise FormationError(
            "TOO_MANY_STRIKERS",
            f"Mode {spec.mode!r} supports at most {max_s} strikers, got {len(spec.strikers)}.",
        )
    if len(spec.specials) > max_b:
        raise FormationError(
            "TOO_MANY_SPECIALS",
            f"Mode {spec.mode!r} supports at most {max_b} specials, got {len(spec.specials)}.",
        )

    def _resolve_one(q: str | int, expected_squad: str | None = None) -> str:
        uid = catalog.resolve_student(q, allow_ambiguous_dual_form=False)
        if uid is None:
            raise FormationError("UNKNOWN_STUDENT", f"Unknown student identifier: {q!r}.", {"query": q})
        if expected_squad is not None:
            actual = catalog.student_by_uid[uid].get("squad_type")
            if actual != expected_squad:
                raise FormationError(
                    "WRONG_SQUAD_TYPE",
                    f"Student {uid} ({q!r}) is {actual}, expected {expected_squad}.",
                    {"uid": uid, "actual": actual, "expected": expected_squad},
                )
        return uid

    strikers = tuple(_resolve_one(q, "Main") for q in spec.strikers)
    specials = tuple(_resolve_one(q, "Support") for q in spec.specials)

    seen_base: set[str] = set()
    for uid in (*strikers, *specials):
        bk = catalog.dual_form_base_key(uid)
        if bk in seen_base:
            raise FormationError(
                "DUPLICATE_STUDENT",
                f"Duplicate student (or conflicting dual forms) in target team: {uid}.",
                {"uid": uid, "base_key": bk},
            )
        seen_base.add(bk)

    start_skills: tuple[str, ...] | None = None
    if spec.start_skills is not None:
        resolved_ss = []
        seen_ss: set[str] = set()
        for q in spec.start_skills:
            uid = catalog.resolve_student(q, allow_ambiguous_dual_form=True)
            if uid is None:
                raise FormationError("UNKNOWN_STUDENT", f"Unknown start-skill student: {q!r}.", {"query": q})
            bk = catalog.dual_form_base_key(uid)
            if bk not in seen_base:
                raise FormationError(
                    "START_SKILL_NOT_IN_TEAM",
                    f"Start-skill student {uid} ({q!r}) is not in the target team.",
                    {"uid": uid},
                )
            if bk not in seen_ss:
                seen_ss.add(bk)
                resolved_ss.append(uid)
        start_skills = tuple(resolved_ss)

    return ResolvedFormationSpec(
        mode=spec.mode,
        strikers=strikers,
        specials=specials,
        start_skills=start_skills,
        strict_special_order=bool(spec.strict_special_order),
        allow_reassign=bool(spec.allow_reassign),
        confirm=bool(spec.confirm),
        read_only=bool(spec.read_only),
    )


def compute_squad_diff(
    current_uids: Sequence[str | None],
    target_uids: Sequence[str],
    catalog: IconCatalog,
    *,
    strict_order: bool,
) -> SquadDiff:
    """Compute minimal remove/add/reorder diff using dual-form base-key equivalence."""
    target_keys = [catalog.dual_form_base_key(u) for u in target_uids]
    target_key_set = set(target_keys)
    current_keys = [catalog.dual_form_base_key(u) if u else None for u in current_uids]

    remove_indices: list[int] = []
    kept_keys: set[str] = set()
    for idx, ck in enumerate(current_keys):
        if ck is None:
            continue
        if ck not in target_key_set or ck in kept_keys:
            remove_indices.append(idx)
        else:
            kept_keys.add(ck)

    missing_uids = [u for u, tk in zip(target_uids, target_keys) if tk not in kept_keys]

    if not strict_order:
        needs_reorder = False
    else:
        # Order already matches iff every target[i] sits at current[i] (or there are
        # missing items that we will check again after batch-adding).
        if missing_uids or remove_indices:
            needs_reorder = True
        else:
            needs_reorder = any(
                (current_keys[i] if i < len(current_keys) else None) != target_keys[i]
                for i in range(len(target_keys))
            )

    return SquadDiff(
        remove_indices=tuple(remove_indices),
        missing_uids=tuple(missing_uids),
        needs_reorder=needs_reorder,
    )


def _reorder_via_page1_pins(
    baas: Any,
    mode: FormationMode,
    tab: Literal["STRIKER", "SPECIAL"],
    target_uids: tuple[str, ...],
    server: str,
    bank: MatcherBank,
) -> np.ndarray:
    """Reorder currently-selected squad slots on Page 1 without rescanning the roster."""
    cat = bank.catalog
    squad_type: Literal["Main", "Support"] = "Main" if tab == "STRIKER" else "Support"
    target_keys = [cat.dual_form_base_key(u) for u in target_uids]

    # Toggle tabs once to snap to Page 1 and pin all selected students to row 0.
    frame = reset_tab_scroll_to_top(baas, mode, tab, server=server)
    st = read_toolbar_state(frame, mode, server)
    bottom = read_bottom_bar(frame, mode, server, bank=bank)
    row = bottom.strikers if tab == "STRIKER" else bottom.specials
    cur_keys = [cat.dual_form_base_key(s.student_uid) if s.student_uid else None for s in row]

    wrong_indices = [
        i for i in range(len(row))
        if (i < len(target_keys) and cur_keys[i] != target_keys[i])
        or (i >= len(target_keys) and cur_keys[i] is not None)
    ]
    if not wrong_indices:
        return frame

    # Snapshot Page-1 candidate positions BEFORE unselecting (they stay pinned in place).
    page1_cards, _ = read_candidate_grid(
        frame,
        mode,
        server,
        is_compact=st.is_compact,
        squad_type=squad_type,
        include_clipped=False,
        is_multipage=False,
        bank=bank,
    )
    pin_center_by_key: dict[str, tuple[int, int]] = {}
    for c in page1_cards:
        if c.student_uid:
            bk = cat.dual_form_base_key(c.student_uid)
            pin_center_by_key.setdefault(bk, c.center)

    # Remove every wrong-position bottom slot (creates empty gaps in left-to-right order).
    for i in wrong_indices:
        if row[i].status != "EMPTY":
            frame = _tap(baas, row[i].center, wait_frames=1)

    # Re-add target students for each emptied target slot index from left to right.
    needed_indices = [i for i in wrong_indices if i < len(target_keys)]
    for i in needed_indices:
        tk = target_keys[i]
        xy = pin_center_by_key.get(tk)
        if xy is None:
            raise FormationError(
                "REORDER_PIN_MISSING",
                f"Expected pinned student {target_uids[i]} on Page 1 during reorder, not found.",
                {"uid": target_uids[i], "tab": tab},
            )
        frame = _tap(baas, xy, wait_frames=1)

    return frame


def _sync_squad_tab(
    baas: Any,
    resolved: ResolvedFormationSpec,
    tab: Literal["STRIKER", "SPECIAL"],
    server: str,
    bank: MatcherBank,
    *,
    max_pages: int = 30,
) -> tuple[np.ndarray, int, bool]:
    """Synchronize one squad tab (remove unwanted, single-pass add, optional reorder)."""
    cat = bank.catalog
    mode = resolved.mode
    squad_type: Literal["Main", "Support"] = "Main" if tab == "STRIKER" else "Support"
    target_uids = resolved.strikers if tab == "STRIKER" else resolved.specials
    strict_order = True if tab == "STRIKER" else resolved.strict_special_order

    frame = _current_frame(baas)
    bottom = read_bottom_bar(frame, mode, server, bank=bank)
    row = bottom.strikers if tab == "STRIKER" else bottom.specials
    cur_uids = [s.student_uid for s in row]

    diff = compute_squad_diff(cur_uids, target_uids, cat, strict_order=strict_order)
    if not diff.remove_indices and not diff.missing_uids and not diff.needs_reorder:
        return frame, 0, False

    if resolved.read_only:
        return frame, 0, False

    # Step 1: remove unwanted / duplicate students directly from the bottom bar.
    for idx in diff.remove_indices:
        frame = _tap(baas, row[idx].center, wait_frames=1)

    pages_scanned = 0
    if diff.missing_uids:
        frame = reset_tab_scroll_to_top(baas, mode, tab, server=server)
        frame, st = ensure_clean_compact_desc(baas, mode, server=server)
        remaining = {cat.dual_form_base_key(u): u for u in diff.missing_uids}
        no_move_streak = 0

        for page_idx in range(max_pages):
            if not getattr(baas, "flag_run", True):
                raise FormationError("ABORTED", "Task stopped via flag_run.")
            pages_scanned += 1
            cards, _ = read_candidate_grid(
                frame,
                mode,
                server,
                is_compact=st.is_compact,
                squad_type=squad_type,
                include_clipped=False,
                is_multipage=(page_idx > 0),
                bank=bank,
            )
            for c in cards:
                if not c.student_uid:
                    continue
                bk = cat.dual_form_base_key(c.student_uid)
                if bk not in remaining:
                    continue
                want_uid = remaining[bk]
                if c.is_dimmed:
                    raise FormationError(
                        "STUDENT_UNAVAILABLE",
                        f"Target student {want_uid} is dimmed/already used.",
                        {"uid": want_uid},
                    )
                if c.has_other_squad_badge and not resolved.allow_reassign:
                    raise FormationError(
                        "STUDENT_IN_OTHER_SQUAD",
                        f"Target student {want_uid} is assigned to another squad and allow_reassign=False.",
                        {"uid": want_uid},
                    )
                if not c.is_selected:
                    frame = _tap(baas, c.center, wait_frames=2)
                del remaining[bk]
                if not remaining:
                    break

            if not remaining:
                break

            nxt, moved = page_scrollbar_down(baas, mode, frame, server=server)
            if not moved:
                no_move_streak += 1
                if no_move_streak >= 2:
                    break
            else:
                no_move_streak = 0
            frame = nxt

        if remaining:
            missing_list = list(remaining.values())
            raise FormationError(
                "STUDENT_NOT_FOUND",
                f"Could not find target student(s) in {tab} tab: {', '.join(missing_list)}.",
                {"missing": missing_list, "tab": tab},
            )

    # Step 2: verify exact order (and reorder on Page 1 if required).
    reordered = False
    if strict_order:
        bottom = read_bottom_bar(frame, mode, server, bank=bank)
        row = bottom.strikers if tab == "STRIKER" else bottom.specials
        target_keys = [cat.dual_form_base_key(u) for u in target_uids]
        cur_keys = [cat.dual_form_base_key(s.student_uid) if s.student_uid else None for s in row]
        if any(
            (cur_keys[i] if i < len(cur_keys) else None) != target_keys[i]
            for i in range(len(target_keys))
        ):
            frame = _reorder_via_page1_pins(baas, mode, tab, target_uids, server, bank)
            reordered = True

    return frame, pages_scanned, reordered


def _enforce_dual_forms(
    baas: Any,
    resolved: ResolvedFormationSpec,
    server: str,
    bank: MatcherBank,
) -> list[str]:
    """Ensure every dual-form student in the assembled team is on its exact target StyleId."""
    cat = bank.catalog
    mode = resolved.mode
    switched: list[str] = []

    for tab, target_uids in (("STRIKER", resolved.strikers), ("SPECIAL", resolved.specials)):
        dual_targets = [u for u in target_uids if cat.is_dual_form(u)]
        if not dual_targets or resolved.read_only:
            continue
        frame = reset_tab_scroll_to_top(baas, mode, tab, server=server)
        st = read_toolbar_state(frame, mode, server)
        squad_type: Literal["Main", "Support"] = "Main" if tab == "STRIKER" else "Support"
        page1_cards, _ = read_candidate_grid(
            frame,
            mode,
            server,
            is_compact=st.is_compact,
            squad_type=squad_type,
            include_clipped=False,
            is_multipage=False,
            bank=bank,
        )
        pin_by_key = {
            cat.dual_form_base_key(c.student_uid): c.center
            for c in page1_cards
            if c.student_uid
        }
        bottom = read_bottom_bar(frame, mode, server, bank=bank)
        row = bottom.strikers if tab == "STRIKER" else bottom.specials

        for uid in dual_targets:
            bk = cat.dual_form_base_key(uid)
            slot = next((s for s in row if s.student_uid and cat.dual_form_base_key(s.student_uid) == bk), None)
            if slot is None:
                raise FormationError("DUAL_FORM_SLOT_MISSING", f"Dual-form target {uid} missing from bottom bar.")
            # If portrait itself already distinguishes forms (e.g. Shun Swimsuit) and matches, skip re-open.
            if cat.dual_form_has_distinct_portraits(uid) and slot.student_uid == uid:
                continue
            pin_xy = pin_by_key.get(bk)
            if pin_xy is None:
                raise FormationError("DUAL_FORM_PIN_MISSING", f"Dual-form target {uid} not pinned on Page 1.")
            # Unselect and immediately re-select pinned card to open her left detail panel in place.
            _tap(baas, slot.center, wait_frames=1)
            _tap(baas, pin_xy, wait_frames=2)
            _, toggled = ensure_left_panel_dual_form(
                baas,
                uid,
                server=server,
                mode=mode,
                bottom_slot_id=slot.slot_id,
                bank=bank,
            )
            if toggled:
                switched.append(uid)

    return switched


def assemble_team(
    baas: Any,
    spec: FormationSpec,
    *,
    server: str | None = None,
    bank: MatcherBank | None = None,
    max_pages_per_tab: int = 30,
) -> FormationResult:
    """Assemble ``spec`` inside an already-open Quick Formation (4+2) or FRR (6+4) modal.

    Raises ``AmbiguousDualFormError`` if a dual-form name is ambiguous, and raises
    ``FormationError`` for invalid specs before touching the device. Any runtime
    ``FormationError`` returns ``FormationResult(ok=False, ...)`` without ever
    clicking the modal Confirm button.
    """
    mb = bank or get_matcher_bank()
    cat = mb.catalog
    srv = server or getattr(baas, "server", "CN")
    resolved = resolve_formation_spec(spec, cat)

    total_pages = 0
    reordered_tabs: list[str] = []
    switched_dual_forms: list[str] = []
    ss_selected: list[str] | None = None
    ss_max: int | None = None

    try:
        frame = _current_frame(baas, refresh=True)
        if not resolved.read_only:
            frame, _ = ensure_clean_compact_desc(baas, resolved.mode, server=srv)

        frame, p_s, re_s = _sync_squad_tab(baas, resolved, "STRIKER", srv, mb, max_pages=max_pages_per_tab)
        total_pages += p_s
        if re_s:
            reordered_tabs.append("STRIKER")

        frame, p_b, re_b = _sync_squad_tab(baas, resolved, "SPECIAL", srv, mb, max_pages=max_pages_per_tab)
        total_pages += p_b
        if re_b:
            reordered_tabs.append("SPECIAL")

        switched_dual_forms = _enforce_dual_forms(baas, resolved, srv, mb)

        final_bottom = read_bottom_bar(_current_frame(baas), resolved.mode, srv, bank=mb)
        # Final fail-closed verification before touching Start Skills or Confirm.
        if not resolved.read_only:
            for tab_name, row, targets, strict in (
                ("STRIKER", final_bottom.strikers, resolved.strikers, True),
                ("SPECIAL", final_bottom.specials, resolved.specials, resolved.strict_special_order),
            ):
                got_keys = [cat.dual_form_base_key(s.student_uid) for s in row if s.student_uid]
                want_keys = [cat.dual_form_base_key(u) for u in targets]
                if len(got_keys) != len(want_keys) or (
                    (got_keys != want_keys) if strict else (set(got_keys) != set(want_keys))
                ):
                    raise FormationError(
                        "FINAL_VERIFY_FAILED",
                        f"{tab_name} final bar mismatch: expected {want_keys}, got {got_keys}.",
                        {"tab": tab_name, "expected": want_keys, "actual": got_keys},
                    )

        if resolved.start_skills is not None and not resolved.read_only:
            ss_selected, ss_max = configure_start_skills(
                baas,
                resolved.mode,
                final_bottom,
                list(resolved.start_skills),
                server=srv,
                confirm=resolved.confirm,
                bank=mb,
            )

        confirmed = False
        if resolved.confirm and not resolved.read_only:
            close_formation_modal(baas, confirm=True)
            confirmed = True

        return FormationResult(
            ok=True,
            mode=resolved.mode,
            confirmed=confirmed,
            read_only=resolved.read_only,
            strikers=[s.student_uid for s in final_bottom.strikers],
            specials=[s.student_uid for s in final_bottom.specials],
            start_skills_selected=ss_selected,
            start_skill_max_slots=ss_max,
            pages_scanned=total_pages,
            reordered_tabs=reordered_tabs,
            switched_dual_forms=switched_dual_forms,
        )
    except FormationError as exc:
        cur_bb = read_bottom_bar(_current_frame(baas), resolved.mode, srv, bank=mb)
        return FormationResult(
            ok=False,
            mode=resolved.mode,
            confirmed=False,
            read_only=resolved.read_only,
            strikers=[s.student_uid for s in cur_bb.strikers],
            specials=[s.student_uid for s in cur_bb.specials],
            pages_scanned=total_pages,
            reordered_tabs=reordered_tabs,
            switched_dual_forms=switched_dual_forms,
            error_code=exc.code,
            error_message=str(exc),
        )
