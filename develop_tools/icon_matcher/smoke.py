"""Zero-resource live emulator smoke check for Lesson, Crafting, and Formation.

Read-only by default. Supplying ``--test-strikers`` or ``--test-specials`` runs an
interactive ``confirm=False`` assembly inside an open modal and exits via verified X cancel.
"""

from __future__ import annotations

import argparse
import time

from core.matcher import (
    FormationSpec,
    assemble_team,
    is_formation_screen,
    match_crafting_frame,
    read_bottom_bar,
    read_candidate_grid,
    read_scrollbar_state,
    read_toolbar_state,
    scan_lesson_all_locations,
)
from core.matcher.formation_ops import FormationError, close_formation_modal
from core.matcher.mask_standards import ensure_720p


def run_smoke(args: argparse.Namespace) -> int:
    from core.Baas_thread import Baas_thread
    from core.config.config_set import ConfigSet

    baas = Baas_thread(config=ConfigSet(config_dir=args.config))
    if not baas.init_all_data():
        print("[smoke] Baas_thread.init_all_data() failed")
        return 1
    server = getattr(baas, "identifier", "CN")
    raw_frame = baas.get_screenshot_array()
    if raw_frame is None:
        print("[smoke] Failed to capture initial screenshot")
        return 1
    frame = ensure_720p(raw_frame)

    t0 = time.perf_counter()
    if args.ui == "lesson":
        rooms = scan_lesson_all_locations(frame)
        dt = (time.perf_counter() - t0) * 1000.0
        print(f"[smoke:lesson] {sum(len(v) for v in rooms.values())} students across {len(rooms)} rooms in {dt:.1f} ms")
        for rm, hits in sorted(rooms.items()):
            if hits:
                print(f"  Rm{rm}: " + ", ".join(f"{h.uid}({h.result.score1:.2f})" for h in hits))

    elif args.ui == "crafting":
        hits = match_crafting_frame(frame, is_multipage=args.multipage)
        dt = (time.perf_counter() - t0) * 1000.0
        print(f"[smoke:crafting] {len(hits)} slots recognized in {dt:.1f} ms")
        for h in hits:
            print(f"  {h.slot_id}: {h.legacy_key or h.uid} (s1={h.result.score1:.3f}, m={h.result.margin:.3f})")

    elif args.ui == "formation":
        mode = args.formation_mode
        if not is_formation_screen(frame, mode, server):
            print(f"[smoke:formation:{mode}] Active screen is not a {mode.upper()} formation modal ({server})")
            return 1
        tb = read_toolbar_state(frame, mode, server=server)
        sb = read_scrollbar_state(frame, mode, server=server, has_assistant_bar=tb.has_assistant_bar)
        bb = read_bottom_bar(frame, mode, server=server)
        sq = "Main" if tb.active_tab == "STRIKER" else ("Support" if tb.active_tab == "SPECIAL" else None)
        cands, info = read_candidate_grid(
            frame, mode, server=server, is_compact=tb.is_compact, squad_type=sq,
            is_multipage=True, has_assistant_bar=tb.has_assistant_bar,
        )
        dt = (time.perf_counter() - t0) * 1000.0
        print(
            f"[smoke:formation:{mode}] source_tab={tb.source_tab} has_assistant_bar={tb.has_assistant_bar} "
            f"tab={tb.active_tab} compact={tb.is_compact} filter={tb.filter_active} "
            f"scrollbar=(has={sb.has_scrollbar}, y1={sb.thumb_y1}, y2={sb.thumb_y2}, "
            f"top={sb.at_top}, bot={sb.at_bottom}, p={sb.progress:.2f}, uncertain={sb.uncertain}) ({dt:.1f} ms)"
        )
        print("  Bottom:", [(s.slot_id, s.student_uid, s.status, s.is_assistant) for s in bb.ordered_non_empty()])
        print(
            f"  Candidates ({len(cands)} visible, y_off={info.get('y_offset')}):",
            [(c.slot_id, c.student_uid, c.status) for c in cands[:8]],
        )

        if args.test_strikers or args.test_specials:
            spec = FormationSpec(
                mode=mode,
                strikers=tuple(s.strip() for s in (args.test_strikers or "").split(",") if s.strip()),
                specials=tuple(s.strip() for s in (args.test_specials or "").split(",") if s.strip()),
                confirm=False,
                borrow=args.borrow,
                borrow_if_unavailable=bool(args.borrow_if_unavailable),
            )
            res = assemble_team(baas, spec, server=server)
            cancel_ok = False
            cur_raw = baas.get_screenshot_array()
            if cur_raw is not None and getattr(cur_raw, "ndim", 0) == 3 and cur_raw.size > 0 and cur_raw.shape[2] >= 3:
                baas.latest_img_array = cur_raw
                try:
                    cancel_ok = bool(close_formation_modal(baas, confirm=False, mode=mode, server=server))
                    cancel_note = "exited via verified X cancel" if cancel_ok else "X cancel failed (outer destination not verified)"
                except FormationError as exc:
                    cancel_note = f"X cancel failed ({exc.code}: {exc})"
            else:
                cancel_note = "skipped X cancel (fresh screenshot capture failed)"
            print(
                f"[smoke:assemble_team confirm=False] ok={res.ok} pages={res.pages_scanned} "
                f"reordered={res.reordered_tabs} dual={res.switched_dual_forms} "
                f"borrowed={res.borrowed_uid}@{res.borrowed_slot_id} "
                f"err={res.error_code} msg={res.error_message} ({cancel_note})"
            )
            if not res.ok or not cancel_ok:
                return 1

    return 0


def register_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("smoke", help="Live emulator smoke check (read-only unless --test-strikers/--test-specials is supplied).")
    p.add_argument("--config", required=True, help="BAAS config directory name.")
    p.add_argument("--ui", choices=("lesson", "crafting", "formation"), required=True)
    p.add_argument("--formation-mode", choices=("qf", "frr"), default="qf")
    p.add_argument("--multipage", action="store_true", help="Assume multipage scrollbar in crafting.")
    p.add_argument("--test-strikers", default=None, help="Comma-separated striker names/UIDs for interactive confirm=False test (cancels via X).")
    p.add_argument("--test-specials", default=None, help="Comma-separated special names/UIDs for interactive confirm=False test (cancels via X).")
    p.add_argument("--borrow", default=None, help="Optional student name/UID to borrow from the Assistant tab.")
    p.add_argument("--borrow-if-unavailable", action="store_true", help="Auto-borrow from Assistant tab when an own target is dimmed or unowned.")
    p.set_defaults(func=run_smoke)
