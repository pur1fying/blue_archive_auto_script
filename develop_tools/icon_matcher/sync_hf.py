"""Organize redacted captures and repack latest profiles/assets into the HF dataset repo."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2

from core.matcher.catalog import ASSETS_ROOT
from core.matcher.engine import imread_unicode
from develop_tools.icon_matcher.common import (
    DEFAULT_HF_REPO,
    PROFILES_ROOT,
    redact_assistant_nicknames,
    sha256_file,
    write_pretty_json,
)


def _zip_directory(src_files: list[tuple[Path, str]], out_zip: Path) -> int:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for src, arcname in sorted(src_files, key=lambda x: x[1]):
            info = zipfile.ZipInfo(arcname, date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, src.read_bytes())
    return len(src_files)


def _import_captures(import_dir: Path, hf_repo: Path, dataset_name: str, *, redact: bool) -> int:
    """Copy newly captured frames into ``ui_benchmark/<dataset_name>/raw/`` with redaction."""
    target_root = hf_repo / "ui_benchmark" / dataset_name
    raw_dest = target_root / "raw"
    copied = 0
    for png in sorted(import_dir.rglob("*.png")):
        rel = png.relative_to(import_dir)
        dst = raw_dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if redact and "final_restriction_rls" in rel.as_posix():
            img = imread_unicode(png, cv2.IMREAD_COLOR)
            img = redact_assistant_nicknames(img, ui="final_restriction_rls")
            ok, buf = cv2.imencode(".png", img)
            if not ok:
                raise RuntimeError(f"Failed to encode redacted PNG: {dst}")
            dst.write_bytes(buf.tobytes())
        else:
            shutil.copy2(png, dst)
        copied += 1

    meta_src = import_dir / "metadata.jsonl"
    if meta_src.is_file():
        meta_dst = target_root / "metadata.jsonl"
        with open(meta_dst, "a", encoding="utf-8", newline="\n") as out_f:
            out_f.write(meta_src.read_text(encoding="utf-8"))
    print(f"[sync-hf] Imported {copied} PNGs into {raw_dest}")
    return copied


def run_sync_hf(args: argparse.Namespace) -> int:
    hf_repo = Path(args.hf_repo).resolve()
    if not (hf_repo / ".git").exists():
        print(f"[sync-hf] ERROR: HF git repo not found at {hf_repo}")
        return 1

    if args.import_dir:
        if not args.dataset_name:
            print("[sync-hf] ERROR: --dataset-name is required with --import-dir")
            return 2
        _import_captures(Path(args.import_dir).resolve(), hf_repo, args.dataset_name, redact=args.redact)

    # Repack active icons + latest zero-bias profiles into reference_catalog/<snapshot>/
    snapshot = str(args.snapshot)
    suffix = snapshot.replace("schaledb_", "")
    ref_dir = hf_repo / "ui_benchmark" / "reference_catalog" / snapshot
    ref_dir.mkdir(parents=True, exist_ok=True)

    # 1. Active pruned icons + metadata + manifest ZIP
    active_files: list[tuple[Path, str]] = []
    webp_cnt = 0
    for p in sorted(ASSETS_ROOT.rglob("*")):
        if p.is_file():
            rel = p.relative_to(ASSETS_ROOT).as_posix()
            active_files.append((p, rel))
            if p.suffix.lower() == ".webp":
                webp_cnt += 1
    active_zip = ref_dir / f"schaledb_icons_active_{suffix}.zip"
    n_act = _zip_directory(active_files, active_zip)

    # 2. Latest calibrated profiles + 2D backdrops + HSV belt ZIP
    prof_files: list[tuple[Path, str]] = [
        (p, p.relative_to(PROFILES_ROOT).as_posix())
        for p in sorted(PROFILES_ROOT.rglob("*"))
        if p.is_file()
    ]
    prof_zip = ref_dir / f"profiles_zero_bias_{suffix}.zip"
    n_prof = _zip_directory(prof_files, prof_zip)

    # Update catalog_manifest.json preserving existing full archive entries
    cman_path = ref_dir / "catalog_manifest.json"
    cman: dict[str, Any] = json.loads(cman_path.read_text(encoding="utf-8")) if cman_path.is_file() else {
        "schema_version": "baas_schaledb_catalog_meta_v2",
        "snapshot": snapshot,
        "third_party_images_included": True,
        "files": {},
    }
    files_map = cman.setdefault("files", {})
    files_map[active_zip.name] = {
        "bytes": active_zip.stat().st_size,
        "sha256": sha256_file(active_zip),
        "files_in_zip": n_act,
        "webp_count": webp_cnt,
        "lfs": True,
    }
    files_map[prof_zip.name] = {
        "bytes": prof_zip.stat().st_size,
        "sha256": sha256_file(prof_zip),
        "files_in_zip": n_prof,
        "calibration_version": "zero_bias_v2",
        "lfs": True,
    }
    cman["updated_utc"] = datetime.now(timezone.utc).isoformat()
    write_pretty_json(cman_path, cman)

    print(f"[sync-hf] Packed {active_zip.name} ({n_act} files, {active_zip.stat().st_size / 1e6:.2f} MB) and {prof_zip.name} ({n_prof} files, {prof_zip.stat().st_size / 1e3:.1f} KB).")
    status = subprocess.check_output(["git", "status", "-sb"], cwd=str(hf_repo)).decode("utf-8").strip()
    print(f"[sync-hf] HF repo status:\n{status}")

    if args.commit:
        subprocess.check_call(["git", "add", "ui_benchmark/"], cwd=str(hf_repo))
        msg = args.commit_message or f"chore(benchmark): sync zero-bias profiles and active icon pack ({snapshot})"
        subprocess.check_call(["git", "commit", "-m", msg], cwd=str(hf_repo))
        print(f"[sync-hf] Committed locally in {hf_repo}")

    if args.push:
        subprocess.check_call(["git", "push"], cwd=str(hf_repo))
        print(f"[sync-hf] Pushed {hf_repo} to remote.")
    else:
        print("[sync-hf] Local-only mode: skipped git push (pass --push explicitly to push).")
    return 0


def register_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("sync-hf", help="Organize captures and repack latest LFS assets into the HF dataset repo.")
    p.add_argument("--hf-repo", default=str(DEFAULT_HF_REPO), help="Path to local Hugging Face dataset clone.")
    p.add_argument("--snapshot", default="schaledb_2026-12", help="Reference catalog snapshot folder name.")
    p.add_argument("--import-dir", default=None, help="Optional directory of newly captured screenshots to import.")
    p.add_argument("--dataset-name", default=None, help="Target ui_benchmark/<dataset-name> when using --import-dir.")
    p.add_argument("--no-redact", dest="redact", action="store_false", help="Skip assistant nickname redaction on import.")
    p.add_argument("--commit", action="store_true", help="Create a local git commit in the HF repo.")
    p.add_argument("--commit-message", default=None, help="Custom commit message when --commit is passed.")
    p.add_argument("--push", action="store_true", help="Push to Hugging Face remote (opt-in only).")
    p.set_defaults(redact=True, func=run_sync_hf)
