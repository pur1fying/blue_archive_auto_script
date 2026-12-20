"""Zero-resource read-only live emulator smoke check for Lesson, Crafting, and Formation."""

from __future__ import annotations

import argparse
import time

from core.matcher import (
    FormationSpec,
    assemble_team,
    match_crafting_frame,
    read_bottom_bar,
    read_candidate_grid,
    read_toolbar_state,
    scan_lesson_all_locations,
)
from core.matcher.formation_matcher import MODAL_CLOSE_XY
from core.matcher.mask_standards import ensure_720p


def run_smoke(args: argparse.Namespace) -> int:
    from core.Baas_thread import Baas_thread
    from core.config.config_set import ConfigSet

    cfg = ConfigSet(config_dir=args.config)
    baas = Baas_thread(config=cfg)
    baas.init_all_data()
    server = getattr(baas, "identifier", "CN")
    frame = ensure_720p(baas.get_screenshot_array())

    t0 = time.perf_counter()
    if args.ui == "lesson":
        rooms = scan_lesson_all_locations(frame)
        dt = (time.perf_counter() - t0) * 1000.0
        total = sum(len(v) for v in rooms.values())
        print(f"[smoke:lesson] {total} students across {len(rooms)} rooms in {dt:.1f} ms")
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
        tb = read_toolbar_state(frame, mode, server=server)
        bb = read_bottom_bar(frame, mode, server=server)
        sq = "Main" if tb.active_tab == "STRIKER" else ("Support" if tb.active_tab == "SPECIAL" else None)
        cands, info = read_candidate_grid(frame, mode, server=server, is_compact=tb.is_compact, squad_type=sq, is_multipage=True)
        dt = (time.perf_counter() - t0) * 1000.0
        print(f"[smoke:formation:{mode}] tab={tb.active_tab} compact={tb.is_compact} filter={tb.filter_active} ({dt:.1f} ms)")
        print("  Bottom:", [(s.slot_id, s.student_uid, s.status) for s in bb.ordered_non_empty()])
        print(f"  Candidates ({len(cands)} visible, y_off={info.get('y_offset')}):", [(c.slot_id, c.student_uid, c.status) for c in cands[:8]])

        if args.test_strikers or args.test_specials:
            spec = FormationSpec(
                mode=mode,
                strikers=tuple(s.strip() for s in (args.test_strikers or "").split(",") if s.strip()),
                specials=tuple(s.strip() for s in (args.test_specials or "").split(",") if s.strip()),
            )
            res = assemble_team(baas, spec, confirm=False)
            baas.click(*MODAL_CLOSE_XY, duration=0.2, wait_over=True)
            print(f"[smoke:assemble_team confirm=False] ok={res.ok} actions={res.actions_taken} (exited via X cancel)")

    return 0


def register_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("smoke", help="Zero-resource read-only live emulator smoke check.")
    p.add_argument("--config", required=True, help="BAAS config directory name.")
    p.add_argument("--ui", choices=("lesson", "crafting", "formation"), required=True)
    p.add_argument("--formation-mode", choices=("qf", "frr"), default="qf")
    p.add_argument("--multipage", action="store_true", help="Assume multipage scrollbar in crafting.")
    p.add_argument("--test-strikers", default=None, help="Optional comma-separated striker names/UIDs for confirm=False test.")
    p.add_argument("--test-specials", default=None, help="Optional comma-separated special names/UIDs for confirm=False test.")
    p.set_defaults(func=run_smoke)
