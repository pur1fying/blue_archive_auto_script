"""Shared utilities, paths, nickname redaction, and asset manifest helpers."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.matcher.catalog import ASSETS_ROOT
from core.matcher.engine import imread_unicode

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILES_ROOT = ASSETS_ROOT / "profiles"
METADATA_ROOT = ASSETS_ROOT / "metadata"
MANIFEST_PATH = ASSETS_ROOT / "manifest.json"
DEFAULT_HF_REPO = Path(r"D:\github\BlueArchive-YOLO-CharacterDetection-dataset")
DEFAULT_DATASET_DIR = DEFAULT_HF_REPO / "ui_benchmark" / "multi_ui_v2"
ALL_SERVERS = ("CN", "JP", "Global_en-us", "Global_zh-tw", "Global_ko-kr")


class FrameCache:
    """In-memory 1280x720 BGR screenshot cache for offline calibration and evaluation."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._cache: dict[str, np.ndarray] = {}

    def get(self, rel: str) -> np.ndarray:
        img = self._cache.get(rel)
        if img is None:
            img = imread_unicode(self.root / rel, cv2.IMREAD_COLOR)
            if img.shape[0] != 720 or img.shape[1] != 1280:
                img = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)
            self._cache[rel] = img
        return img


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_compact_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def write_pretty_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def decompose_affine(M: np.ndarray) -> dict[str, float]:
    s = round(float(M[0, 0]), 5)
    return {
        "scale_x": s,
        "scale_y": s,
        "shear": 0.0,
        "rotation_deg": 0.0,
        "tx": round(float(M[0, 2]), 3),
        "ty": round(float(M[1, 2]), 3),
    }


def redact_assistant_nicknames(frame_720: np.ndarray, *, ui: str = "final_restriction_rls") -> np.ndarray:
    """Mask friend/club assistant nickname banners on 1280x720 screenshots before dataset export.

    Covers the white player-name strip rendered below assistant cards inside the
    FRR assistant viewport without touching portrait interiors or bottom squad bars.
    """
    out = frame_720.copy()
    if ui == "final_restriction_rls":
        # Assistant grid cards sit inside viewport [568, 240, 1244, 520];
        # player nicknames sit in the white pill directly underneath each portrait row.
        # Mask the full horizontal name-strip bands across the assistant card rows.
        for y1, y2 in ((342, 366), (494, 518)):
            cv2.rectangle(out, (576, y1), (1236, y2), (242, 242, 242), -1)
    return out


def build_asset_manifest(
    *,
    assets_root: Path = ASSETS_ROOT,
    schaledb_snapshot: str | None = None,
    calibration_version: str = "zero_bias_v2",
) -> dict[str, Any]:
    """Compute a versioned SHA256 manifest for ``src/assets/icon_matcher``."""
    meta_dir = assets_root / "metadata"
    prof_dir = assets_root / "profiles"
    existing: dict[str, Any] = {}
    mpath = assets_root / "manifest.json"
    if mpath.is_file():
        try:
            existing = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    students = json.loads((meta_dir / "active_students.json").read_text(encoding="utf-8"))
    materials = json.loads((meta_dir / "active_crafting_materials.json").read_text(encoding="utf-8"))
    student_webps = sorted((assets_root / "icons" / "student_icon").glob("*.webp"))
    item_webps = sorted((assets_root / "icons" / "crafting_material").glob("*.webp"))
    profile_files = sorted(prof_dir.rglob("profile_*.json"))

    meta_hashes = {
        p.relative_to(assets_root).as_posix(): sha256_file(p)
        for p in sorted(meta_dir.glob("*.json"))
    }
    profile_hashes = {
        p.relative_to(assets_root).as_posix(): sha256_file(p)
        for p in profile_files
    }
    aux_hashes = {
        p.relative_to(assets_root).as_posix(): sha256_file(p)
        for p in sorted(prof_dir.rglob("*.png"))
    }

    return {
        "schema_version": "baas_icon_matcher_manifest_v1",
        "schaledb_snapshot": schaledb_snapshot or existing.get("schaledb_snapshot", "schaledb_2026-12"),
        "calibration_version": calibration_version,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "counts": {
            "active_students": len(students),
            "student_webp_files": len(student_webps),
            "active_crafting_materials": len(materials),
            "crafting_webp_files": len(item_webps),
            "profiles": len(profile_files),
        },
        "metadata_sha256": meta_hashes,
        "profiles_sha256": profile_hashes,
        "aux_assets_sha256": aux_hashes,
    }


def write_asset_manifest(
    *,
    assets_root: Path = ASSETS_ROOT,
    schaledb_snapshot: str | None = None,
    calibration_version: str = "zero_bias_v2",
) -> dict[str, Any]:
    manifest = build_asset_manifest(
        assets_root=assets_root,
        schaledb_snapshot=schaledb_snapshot,
        calibration_version=calibration_version,
    )
    write_pretty_json(assets_root / "manifest.json", manifest)
    return manifest
