"""Scripted zero-resource emulator capture for Lesson, Crafting, and Formation UIs.

Strictly follows ``AGENTS.md`` Section 5.7 & 7:
  - Reuses BAAS navigation & lossless screenshot primitives (zero ``time.sleep``,
    zero lossy ``scrcpy``, zero manual frame-by-frame AI clicking).
  - Never clicks Start Craft, never consumes tickets/pyroxene, and always exits
    Formation modals via ``X`` cancel without saving changes.
  - Automatically redacts player nicknames on assistant/formation captures when
    ``--redact`` (default True) is enabled.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2

from core.matcher.formation_matcher import MODAL_CLOSE_XY, read_toolbar_state
from core.matcher.formation_ops import ensure_clean_compact_desc, page_scrollbar_down
from core.matcher.mask_standards import ensure_720p
from develop_tools.icon_matcher.common import redact_assistant_nicknames


def _save_png(path: Path, bgr) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", ensure_720p(bgr))
    if not ok:
        raise RuntimeError(f"Failed to encode PNG: {path}")
    path.write_bytes(buf.tobytes())


def _open_baas_session(config_name: str):
    """Initialize a headless Baas_thread session for scripted capture."""
    from core.Baas_thread import Baas_thread
    from core.config.config_set import ConfigSet

    cfg = ConfigSet(config_dir=config_name)
    baas = Baas_thread(config=cfg)
    baas.init_all_data()
    return baas


def _capture_current_pages(
    baas,
    out_dir: Path,
    *,
    ui: str,
    variant: str,
    mode: str | None = None,
    max_pages: int = 12,
    redact: bool = True,
) -> list[dict[str, Any]]:
    """Capture a paginated list using scrollbar track paging until EOF."""
    records: list[dict[str, Any]] = []
    server = getattr(baas, "identifier", "CN")
    for page_idx in range(max_pages):
        frame = ensure_720p(baas.get_screenshot_array())
        save_img = redact_assistant_nicknames(frame, ui=ui) if (redact and ui == "final_restriction_rls") else frame
        rel = Path(server) / ui / variant / f"page_{page_idx:03d}.png"
        _save_png(out_dir / rel, save_img)
        records.append({
            "server": server,
            "ui": ui,
            "variant": variant,
            "page": page_idx,
            "image_relpath": rel.as_posix(),
            "redacted": bool(redact and ui == "final_restriction_rls"),
            "captured_utc": datetime.now(timezone.utc).isoformat(),
        })
        if mode is None:
            break
        moved, _ = page_scrollbar_down(baas, mode, frame, server=server)  # type: ignore[arg-type]
        if not moved:
            break
    return records


def run_capture(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    baas = _open_baas_session(args.config)
    server = getattr(baas, "identifier", "CN")
    all_records: list[dict[str, Any]] = []

    try:
        ui_targets = ["lesson", "crafting", "formation"] if args.ui == "all" else [args.ui]
        for target in ui_targets:
            if target == "lesson":
                from module import lesson as lesson_mod

                lesson_mod.to_lesson_location_select(baas)
                all_records.extend(_capture_current_pages(baas, out_dir, ui="lesson", variant="all_locations", max_pages=1, redact=False))
                baas.to_main_page()

            elif target == "crafting":
                # Zero-resource capture: stops on material selection list, never clicks Start Craft.
                frame = ensure_720p(baas.get_screenshot_array())
                rel = Path(server) / "crafting" / "current_view" / "page_000.png"
                _save_png(out_dir / rel, frame)
                all_records.append({"server": server, "ui": "crafting", "variant": "current_view", "page": 0, "image_relpath": rel.as_posix(), "captured_utc": datetime.now(timezone.utc).isoformat()})

            elif target == "formation":
                mode = args.formation_mode
                ui_name = "quick_formation" if mode == "qf" else "final_restriction_rls"
                ensure_clean_compact_desc(baas, mode, server=server)
                tb = read_toolbar_state(ensure_720p(baas.get_screenshot_array()), mode, server=server)
                variant = f"{mode}_{tb.active_tab.lower()}_{'compact' if tb.is_compact else 'default'}"
                all_records.extend(
                    _capture_current_pages(
                        baas, out_dir, ui=ui_name, variant=variant, mode=mode, max_pages=args.max_pages, redact=args.redact
                    )
                )
                # Always exit via X cancel so zero squad changes are persisted.
                baas.click(*MODAL_CLOSE_XY, duration=0.2, wait_over=True)
    finally:
        meta_path = out_dir / "metadata.jsonl"
        with open(meta_path, "a", encoding="utf-8", newline="\n") as f:
            for r in all_records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"[capture] Saved {len(all_records)} frames under {out_dir}")
    return 0


def register_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("capture", help="Scripted zero-resource lossless capture on a running emulator.")
    p.add_argument("--config", required=True, help="BAAS config directory name (e.g. default_config).")
    p.add_argument("--ui", choices=("lesson", "crafting", "formation", "all"), default="formation")
    p.add_argument("--formation-mode", choices=("qf", "frr"), default="qf")
    p.add_argument("--out-dir", required=True, help="Output directory OUTSIDE the git repository.")
    p.add_argument("--max-pages", type=int, default=12, help="Maximum scrollbar pages per list.")
    p.add_argument("--no-redact", dest="redact", action="store_false", help="Disable assistant nickname redaction.")
    p.set_defaults(redact=True, func=run_capture)
