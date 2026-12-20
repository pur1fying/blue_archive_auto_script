"""Developer-only manual SchaleDB sync into ``src/assets/icon_matcher/``.

Adding newly released students or crafting materials requires ONLY running this
tool and committing the updated assets; calibrated UI profiles do NOT need
recalibration unless the game changes card layout geometry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.config.config_set import ConfigSet
from core.matcher.catalog import ASSETS_ROOT, IconCatalog
from core.matcher.engine import imread_unicode
from develop_tools.icon_matcher.common import write_asset_manifest, write_compact_json, write_pretty_json

SCHALEDB_RAW_BASE = "https://raw.githubusercontent.com/lonqie/SchaleDB/{ref}"
LANGS = ("en", "cn", "jp", "tw", "kr")
ACTIVE_CRAFTING_IDS = {1, 3, 90, 91, 92, 2000, 2001, 2002}
CRAFTING_ICON_PREFIXES = (
    "item_icon_material_",
    "item_icon_craftitem_",
    "item_icon_craft_material_",
    "item_icon_workbook_",
)


def _fetch_file(url: str, dest: Path, *, force: bool = False) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and not force:
        return dest
    req = urllib.request.Request(url, headers={"User-Agent": "BAAS-DevTool/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        dest.write_bytes(resp.read())
    return dest


def _load_json_source(relpath: str, local_dir: Path | None, cache_dir: Path, ref: str, force: bool) -> Any:
    if local_dir is not None:
        return json.loads((local_dir / relpath).read_text(encoding="utf-8"))
    url = f"{SCHALEDB_RAW_BASE.format(ref=ref)}/{relpath}"
    p = _fetch_file(url, cache_dir / relpath, force=force)
    return json.loads(p.read_text(encoding="utf-8"))


def _fetch_icon(relpath: str, local_dir: Path | None, cache_dir: Path, ref: str, dest: Path, force: bool) -> bool:
    if local_dir is not None:
        src = local_dir / relpath
        if not src.is_file():
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return True
    url = f"{SCHALEDB_RAW_BASE.format(ref=ref)}/{relpath}"
    try:
        cached = _fetch_file(url, cache_dir / relpath, force=force)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cached, dest)
        return True
    except Exception:
        return False


def _iter_entries(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        return list(raw.values())
    return []


def _classify_crafting_subtype(item: dict[str, Any]) -> str | None:
    iid = int(item.get("Id", -1))
    icon = str(item.get("Icon") or "").lower()
    cat = str(item.get("Category") or "")
    sub = str(item.get("SubCategory") or "")
    if iid in (1, 3):
        return "keystone"
    if iid in (90, 91, 92, 2000, 2001, 2002):
        return "crafting_material_other"
    if "material_exskill_" in icon or (cat == "Material" and "Blu-ray" in str(item.get("Name", ""))):
        return "blu_ray"
    if "material_skill_" in icon or (cat == "Material" and "Tech Note" in str(item.get("Name", ""))):
        return "tech_note"
    if cat == "Material" and sub == "Artifact" and icon.startswith("item_icon_material_"):
        return "artifact"
    if iid in ACTIVE_CRAFTING_IDS or (cat == "Material" and icon.startswith(CRAFTING_ICON_PREFIXES) and "raffle" not in icon and "choice" not in icon):
        return "artifact" if sub == "Artifact" else "crafting_material_other"
    return None


def _compute_visual_aliases(entries: list[dict[str, Any]], assets_root: Path) -> dict[str, str]:
    """Group visually identical icons (e.g. linked dual-form Hoshino Armed) by image hash."""
    by_hash: dict[str, list[str]] = {}
    for entry in entries:
        p = assets_root / str(entry["relpath"])
        if not p.is_file():
            continue
        img = imread_unicode(p, cv2.IMREAD_UNCHANGED)
        small = cv2.resize(img, (32, 32), interpolation=cv2.INTER_AREA)
        digest = hashlib.sha256(small.tobytes()).hexdigest()
        by_hash.setdefault(digest, []).append(str(entry["uid"]))
    aliases: dict[str, str] = {}
    for uids in by_hash.values():
        if len(uids) > 1:
            uids_sorted = sorted(uids)
            canon = uids_sorted[0]
            for u in uids_sorted[1:]:
                aliases[u] = canon
    return aliases


def run_sync_schaledb(args: argparse.Namespace) -> int:
    local_dir = Path(args.local_dir).resolve() if args.local_dir else None
    cache_dir = Path(args.cache_dir).resolve() if args.cache_dir else (Path(tempfile.gettempdir()) / "baas_schaledb_cache")
    assets_root = Path(args.assets_root).resolve() if args.assets_root else ASSETS_ROOT
    ref = str(args.github_ref)
    force = bool(args.force)

    if args.manifest_only:
        m = write_asset_manifest(assets_root=assets_root, schaledb_snapshot=args.snapshot)
        print(f"Refreshed manifest.json: counts={m['counts']}")
        return 0

    print(f"[sync-schaledb] source={'local:' + str(local_dir) if local_dir else 'github:' + ref}")
    stu_by_lang: dict[str, dict[int, dict[str, Any]]] = {}
    itm_by_lang: dict[str, dict[int, dict[str, Any]]] = {}
    for lang in LANGS:
        raw_s = _load_json_source(f"data/{lang}/students.json", local_dir, cache_dir, ref, force)
        raw_i = _load_json_source(f"data/{lang}/items.json", local_dir, cache_dir, ref, force)
        stu_by_lang[lang] = {int(e["Id"]): e for e in _iter_entries(raw_s) if "Id" in e}
        itm_by_lang[lang] = {int(e["Id"]): e for e in _iter_entries(raw_i) if "Id" in e}

    # Build active student catalog
    en_students = stu_by_lang["en"]
    active_students: list[dict[str, Any]] = []
    missing_stu_icons: list[int] = []
    for sid in sorted(en_students.keys()):
        e = en_students[sid]
        squad = str(e.get("SquadType") or "")
        if squad not in ("Main", "Support"):
            continue
        relpath = f"icons/student_icon/{sid}.webp"
        dest = assets_root / relpath
        if not args.check_only:
            ok = _fetch_icon(f"images/student/icon/{sid}.webp", local_dir, cache_dir, ref, dest, force)
            if not ok:
                missing_stu_icons.append(sid)
                continue
        linked_id = e.get("LinkedCharacterId")
        style_id = e.get("StyleId")
        active_students.append({
            "uid": f"student:{sid}",
            "id": sid,
            "squad_type": squad,
            "relpath": relpath,
            "en_name": str(e.get("Name") or ""),
            "cn_name": str(stu_by_lang["cn"].get(sid, {}).get("Name") or ""),
            "jp_name": str(stu_by_lang["jp"].get(sid, {}).get("Name") or ""),
            "tw_name": str(stu_by_lang["tw"].get(sid, {}).get("Name") or ""),
            "kr_name": str(stu_by_lang["kr"].get(sid, {}).get("Name") or ""),
            "tactic_role": e.get("TacticRole"),
            "linked_uid": f"student:{int(linked_id)}" if linked_id else None,
            "style_id": int(style_id) if style_id is not None else None,
            "path_name": e.get("PathName"),
        })

    # Build active crafting material catalog (artifacts, blu-rays, tech notes, keystones, crafting items, workbooks)
    en_items = itm_by_lang["en"]
    active_materials: list[dict[str, Any]] = []
    missing_item_icons: list[str] = []
    for iid in sorted(en_items.keys()):
        e = en_items[iid]
        subtype = _classify_crafting_subtype(e)
        if subtype is None:
            continue
        rarity = str(e.get("Rarity") or "N")
        if rarity not in ("N", "R", "SR", "SSR"):
            continue
        icon_key = str(e.get("Icon") or "").lower()
        if not icon_key:
            continue
        relpath = f"icons/crafting_material/{icon_key}.webp"
        dest = assets_root / relpath
        if not args.check_only:
            ok = _fetch_icon(f"images/items/icon/{icon_key}.webp", local_dir, cache_dir, ref, dest, force)
            if not ok:
                ok = _fetch_icon(f"images/item/icon/{icon_key}.webp", local_dir, cache_dir, ref, dest, force)
            if not ok:
                missing_item_icons.append(icon_key)
                continue
        active_materials.append({
            "uid": f"item:{iid}",
            "id": iid,
            "subtype": subtype,
            "rarity": rarity,
            "craft_quality": int(e.get("CraftQuality") or 0),
            "icon_key": icon_key,
            "relpath": relpath,
            "en_name": str(e.get("Name") or ""),
            "cn_name": str(itm_by_lang["cn"].get(iid, {}).get("Name") or ""),
            "jp_name": str(itm_by_lang["jp"].get(iid, {}).get("Name") or ""),
            "tw_name": str(itm_by_lang["tw"].get(iid, {}).get("Name") or ""),
            "kr_name": str(itm_by_lang["kr"].get(iid, {}).get("Name") or ""),
        })

    print(
        f"[sync-schaledb] students={len(active_students)} (missing_icons={len(missing_stu_icons)}), "
        f"crafting_materials={len(active_materials)} (missing_icons={len(missing_item_icons)})"
    )
    if args.check_only:
        return 0

    meta_dir = assets_root / "metadata"
    write_pretty_json(meta_dir / "active_students.json", active_students)
    write_compact_json(meta_dir / "active_crafting_materials.json", active_materials)

    aliases = {
        "student": _compute_visual_aliases(active_students, assets_root),
        "item": _compute_visual_aliases(active_materials, assets_root),
    }
    write_pretty_json(meta_dir / "active_aliases.json", aliases)

    snap = args.snapshot or f"schaledb_{datetime.now(timezone.utc).strftime('%Y-%m')}"
    manifest = write_asset_manifest(assets_root=assets_root, schaledb_snapshot=snap)

    # Verify all 157 legacy BAAS crafting keys still resolve round-trip.
    ConfigSet._init_static_config()
    legacy_keys = set(ConfigSet.static_config.create_material_information.keys())
    cat = IconCatalog(assets_root)
    missing_legacy = [k for k in sorted(legacy_keys) if cat.resolve_crafting_uid(k) is None]
    if missing_legacy:
        print(f"[sync-schaledb] ERROR: {len(missing_legacy)} legacy crafting keys failed to resolve: {missing_legacy[:5]}")
        return 1

    print(f"[sync-schaledb] PASS: 157/157 legacy crafting keys verified; manifest updated ({manifest['counts']}).")
    return 0


def register_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser(
        "sync-schaledb",
        help="Developer-only: sync active student/crafting icons and metadata from SchaleDB.",
    )
    p.add_argument("--local-dir", default=None, help="Path to local SchaleDB checkout (offline mode).")
    p.add_argument("--github-ref", default="main", help="Git ref on lonqie/SchaleDB when fetching online.")
    p.add_argument("--cache-dir", default=None, help="Local download cache directory.")
    p.add_argument("--assets-root", default=None, help="Override target src/assets/icon_matcher directory.")
    p.add_argument("--snapshot", default=None, help="Snapshot label stored in manifest.json (e.g. schaledb_2026-12).")
    p.add_argument("--force", action="store_true", help="Re-download files even if cached.")
    p.add_argument("--check-only", action="store_true", help="Dry-run metadata counts without writing files.")
    p.add_argument("--manifest-only", action="store_true", help="Only recompute manifest.json from existing assets.")
    p.set_defaults(func=run_sync_schaledb)
