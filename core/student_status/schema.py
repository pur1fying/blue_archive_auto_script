"""Canonical data structures, JSON report persistence, and invariants for student status scans."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Literal

SCHEMA_VERSION = "baas_student_status_report_v1"

EquipmentState = Literal["locked", "empty", "equipped"]
FavoriteItemState = Literal["none", "locked", "equipped"]

# Maximum level allowed per equipment tier in Blue Archive (T1..T10).
EQUIPMENT_TIER_MAX_LEVEL: dict[int, int] = {
    1: 10,
    2: 20,
    3: 30,
    4: 40,
    5: 45,
    6: 50,
    7: 55,
    8: 60,
    9: 65,
    10: 70,
}

# Maximum level allowed per unique weapon star rank (1*..4*).
UW_STAR_MAX_LEVEL: dict[int, int] = {1: 30, 2: 40, 3: 50, 4: 60}

# Minimum student level required to unlock regular equipment slots 1..3.
EQUIPMENT_SLOT_UNLOCK_LEVEL: tuple[int, int, int] = (1, 10, 20)


@dataclass
class SkillStatus:
    """Progression state for one student skill slot (EX / Basic / Enhanced / Sub)."""

    locked: bool = False
    level: int | None = None
    is_max: bool = False
    upgraded: bool = False  # True for Basic+ (Favorite Item T2) or Enhanced+ (UW 2*+)
    raw_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SkillsBlock:
    """All four skill slots of a student."""

    ex: SkillStatus = field(default_factory=SkillStatus)
    basic: SkillStatus = field(default_factory=SkillStatus)
    enhanced: SkillStatus = field(default_factory=SkillStatus)
    sub: SkillStatus = field(default_factory=SkillStatus)

    def compact_str(self) -> str:
        """Return compact progression notation like ``M/M/M/M`` or ``5/7/7/M``."""
        parts: list[str] = []
        for sk in (self.ex, self.basic, self.enhanced, self.sub):
            if sk.locked:
                parts.append("-")
            elif sk.is_max:
                parts.append("M")
            elif sk.level is not None:
                parts.append(str(sk.level))
            else:
                parts.append("?")
        return "/".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ex": self.ex.to_dict(),
            "basic": self.basic.to_dict(),
            "enhanced": self.enhanced.to_dict(),
            "sub": self.sub.to_dict(),
            "compact": self.compact_str(),
        }


@dataclass
class UniqueWeaponStatus:
    """Unique weapon unlock state, star rank (1..4), and level."""

    unlocked: bool = False
    stars: int = 0
    level: int | None = None
    raw_level_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EquipmentSlotStatus:
    """State of one regular equipment slot (slots 1..3)."""

    slot_index: int  # 1, 2, or 3
    state: EquipmentState = "empty"
    tier: int | None = None
    level: int | None = None
    raw_tier_text: str = ""
    raw_level_text: str = ""

    def compact_str(self) -> str:
        if self.state == "locked":
            return "LOCK"
        if self.state == "empty":
            return "-"
        t = f"T{self.tier}" if self.tier is not None else "T?"
        lv = f"/{self.level}" if self.level is not None else ""
        return f"{t}{lv}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FavoriteItemStatus:
    """State of slot 4 (Favorite Item / Bond Gear)."""

    state: FavoriteItemState = "none"
    tier: int | None = None  # 1 or 2 when equipped
    raw_tier_text: str = ""

    def compact_str(self) -> str:
        if self.state == "none":
            return "-"
        if self.state == "locked":
            return "LOCK"
        return f"T{self.tier}" if self.tier is not None else "T?"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TalentStatus:
    """Limit Break / Talent Unlock progression across HP / ATK / HEAL (0..25)."""

    unlocked: bool = False
    hp: int = 0
    atk: int = 0
    heal: int = 0

    def total(self) -> int:
        return int(self.hp) + int(self.atk) + int(self.heal)

    def compact_str(self) -> str:
        if not self.unlocked:
            return "-"
        return f"{self.hp}/{self.atk}/{self.heal}"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["total"] = self.total()
        return d


@dataclass
class StudentStats:
    """Effective combat stats shown in the Basic Stats panel."""

    hp: int | None = None
    atk: int | None = None
    defense: int | None = None
    heal: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StudentStatusRecord:
    """Progression-only account state record for one owned student."""

    scan_index: int
    student_uid: str | None
    student_id: int | None
    linked_uids: list[str] = field(default_factory=list)
    raw_name: str = ""
    display_name: str = ""
    name_match_method: str = "unmatched"
    name_match_score: float = 0.0

    star_grade: int = 0
    level: int | None = None
    bond_rank: int | None = None

    stats: StudentStats = field(default_factory=StudentStats)
    skills: SkillsBlock = field(default_factory=SkillsBlock)
    unique_weapon: UniqueWeaponStatus = field(default_factory=UniqueWeaponStatus)
    equipments: list[EquipmentSlotStatus] = field(default_factory=list)
    favorite_item: FavoriteItemStatus = field(default_factory=FavoriteItemStatus)
    talent: TalentStatus = field(default_factory=TalentStatus)

    warnings: list[str] = field(default_factory=list)

    def identity_key(self) -> str:
        """Stable key used to detect circular traversal wrap-around."""
        return self.student_uid or f"raw:{self.raw_name.strip().lower()}"

    def equipment_compact_str(self) -> str:
        return " ".join(e.compact_str() for e in sorted(self.equipments, key=lambda e: e.slot_index))

    def to_dict(self) -> dict[str, Any]:
        return {
            "scan_index": self.scan_index,
            "student_uid": self.student_uid,
            "student_id": self.student_id,
            "linked_uids": list(self.linked_uids),
            "raw_name": self.raw_name,
            "display_name": self.display_name,
            "name_match_method": self.name_match_method,
            "name_match_score": round(float(self.name_match_score), 4),
            "star_grade": self.star_grade,
            "level": self.level,
            "bond_rank": self.bond_rank,
            "stats": self.stats.to_dict(),
            "skills": self.skills.to_dict(),
            "unique_weapon": self.unique_weapon.to_dict(),
            "equipments": [e.to_dict() for e in self.equipments],
            "favorite_item": self.favorite_item.to_dict(),
            "talent": self.talent.to_dict(),
            "warnings": list(self.warnings),
        }


@dataclass
class ScanOptions:
    """Configuration options controlling a one-off student status scan."""

    include_talent: bool = True
    reset_dirty_filter: bool = True
    return_to_main_page: bool = True
    max_students: int = 400
    retry_on_warning: bool = True
    fast_capture: bool = True  # Bypass 0.3s sleep throttle on fast lossless backends (nemu/mss)
    ocr_workers: int = 4  # Async OCR worker threads (>1 uses thread-safe multipart; 1 = sequential)
    save_report: bool = True
    output_dir: str | None = None
    debug_dump_dir: str | None = None


@dataclass
class StudentStatusReport:
    """Top-level report returned by a full owned-student status scan."""

    schema_version: str = SCHEMA_VERSION
    generated_at_utc: str = ""
    server: str = ""
    identifier: str = ""
    ocr_language: str = ""
    duration_seconds: float = 0.0
    complete: bool = False
    stop_reason: str = ""
    students: list[StudentStatusRecord] = field(default_factory=list)
    unowned_students: list[dict[str, Any]] = field(default_factory=list)
    report_files: dict[str, str] = field(default_factory=dict)

    def build_summary(self) -> dict[str, Any]:
        """Compute aggregate roster progression statistics."""
        owned_count = len(self.students)
        mapped_count = sum(1 for s in self.students if s.student_uid is not None)
        warning_students = sum(1 for s in self.students if s.warnings)
        star_dist: dict[str, int] = {f"{k}*": 0 for k in range(1, 6)}
        uw_dist: dict[str, int] = {"none": 0, "1*": 0, "2*": 0, "3*": 0, "4*": 0}
        fi_dist: dict[str, int] = {"none": 0, "locked": 0, "T1": 0, "T2": 0}
        talent_invested_count = 0
        max_skills_count = 0

        for s in self.students:
            if 1 <= s.star_grade <= 5:
                star_dist[f"{s.star_grade}*"] += 1
            if not s.unique_weapon.unlocked:
                uw_dist["none"] += 1
            elif 1 <= s.unique_weapon.stars <= 4:
                uw_dist[f"{s.unique_weapon.stars}*"] += 1
            if s.favorite_item.state in ("none", "locked"):
                fi_dist[s.favorite_item.state] += 1
            elif s.favorite_item.tier in (1, 2):
                fi_dist[f"T{s.favorite_item.tier}"] += 1
            if s.talent.total() > 0:
                talent_invested_count += 1
            if s.skills.ex.is_max and s.skills.basic.is_max and s.skills.enhanced.is_max and s.skills.sub.is_max:
                max_skills_count += 1

        bonds = [s.bond_rank for s in self.students if s.bond_rank is not None]
        levels = [s.level for s in self.students if s.level is not None]
        return {
            "owned_count": owned_count,
            "unowned_catalog_count": len(self.unowned_students),
            "mapped_catalog_count": mapped_count,
            "unmapped_count": owned_count - mapped_count,
            "warning_student_count": warning_students,
            "max_skills_count": max_skills_count,
            "talent_invested_count": talent_invested_count,
            "avg_level": round(sum(levels) / len(levels), 1) if levels else 0.0,
            "avg_bond": round(sum(bonds) / len(bonds), 1) if bonds else 0.0,
            "max_bond": max(bonds) if bonds else 0,
            "star_distribution": star_dist,
            "unique_weapon_distribution": uw_dist,
            "favorite_item_distribution": fi_dist,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "generated_at_utc": self.generated_at_utc,
            "server": self.server,
            "identifier": self.identifier,
            "ocr_language": self.ocr_language,
            "duration_seconds": round(float(self.duration_seconds), 2),
            "complete": self.complete,
            "stop_reason": self.stop_reason,
            "summary": self.build_summary(),
            "students": [s.to_dict() for s in self.students],
            "unowned_students": list(self.unowned_students),
            "report_files": dict(self.report_files),
        }


def write_json_report(
    report: StudentStatusReport,
    output_dir: str | Path,
    *,
    basename: str | None = None,
) -> dict[str, str]:
    """Write timestamped JSON report and ``latest.json`` into ``output_dir``."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    if basename is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        ident_slug = (report.identifier or report.server or "baas").replace(" ", "_")
        basename = f"student_status_{ident_slug}_{stamp}"

    json_path = out / f"{basename}.json"
    latest_path = out / "latest.json"
    files = {"json": str(json_path.resolve()), "latest_json": str(latest_path.resolve())}
    report.report_files = dict(files)
    payload = json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n"
    for target in (json_path, latest_path):
        with target.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
    return files


def validate_student_record(record: StudentStatusRecord) -> list[str]:
    """Run deterministic game-rule cross-checks and return warning codes."""
    warnings: list[str] = []

    if not record.raw_name.strip():
        warnings.append("MISSING_STUDENT_NAME")
    elif record.student_uid is None:
        warnings.append("UNMAPPED_STUDENT_NAME")

    if not (1 <= record.star_grade <= 5):
        warnings.append(f"INVALID_STAR_GRADE:{record.star_grade}")
    if record.level is None or not (1 <= record.level <= 100):
        warnings.append(f"INVALID_LEVEL:{record.level}")
    if record.bond_rank is None or not (1 <= record.bond_rank <= 100):
        warnings.append(f"INVALID_BOND:{record.bond_rank}")

    for stat_name, val, allow_zero in (
        ("hp", record.stats.hp, False),
        ("atk", record.stats.atk, False),
        ("defense", record.stats.defense, True),
        ("heal", record.stats.heal, False),
    ):
        if val is None or (val < 0 if allow_zero else val <= 0):
            warnings.append(f"INVALID_STAT_{stat_name.upper()}:{val}")

    # Skill lock / range invariants
    if record.star_grade == 1:
        if not record.skills.enhanced.locked or not record.skills.sub.locked:
            warnings.append("SKILL_LOCK_MISMATCH_1STAR")
    elif record.star_grade == 2:
        if record.skills.enhanced.locked or not record.skills.sub.locked:
            warnings.append("SKILL_LOCK_MISMATCH_2STAR")
    elif record.star_grade >= 3:
        if any(s.locked for s in (record.skills.ex, record.skills.basic, record.skills.enhanced, record.skills.sub)):
            warnings.append("SKILL_LOCK_MISMATCH_3STAR_PLUS")

    for sk_name, sk, max_lv in (
        ("ex", record.skills.ex, 5),
        ("basic", record.skills.basic, 10),
        ("enhanced", record.skills.enhanced, 10),
        ("sub", record.skills.sub, 10),
    ):
        if not sk.locked and (sk.level is None or not (1 <= sk.level <= max_lv)):
            warnings.append(f"INVALID_SKILL_{sk_name.upper()}:{sk.level}")

    # Unique weapon invariants
    uw = record.unique_weapon
    if record.star_grade < 5 and uw.unlocked:
        warnings.append("UW_UNLOCKED_BELOW_5STAR")
    if uw.unlocked:
        if not (1 <= uw.stars <= 4):
            warnings.append(f"INVALID_UW_STARS:{uw.stars}")
        else:
            max_uw_lv = UW_STAR_MAX_LEVEL[uw.stars]
            if uw.level is None or not (1 <= uw.level <= max_uw_lv):
                warnings.append(f"INVALID_UW_LEVEL:{uw.level}/max{max_uw_lv}")
        if uw.stars >= 2 and not record.skills.enhanced.upgraded:
            warnings.append("UW2_PLUS_MISMATCH_ENHANCED_SKILL")
    if record.skills.enhanced.upgraded and (not uw.unlocked or uw.stars < 2):
        warnings.append("ENHANCED_PLUS_WITHOUT_UW2")

    # Equipment slot invariants
    for eq in record.equipments:
        if eq.state == "equipped":
            if eq.tier is None or eq.tier not in EQUIPMENT_TIER_MAX_LEVEL:
                warnings.append(f"INVALID_EQUIP_TIER_S{eq.slot_index}:{eq.tier}")
            else:
                max_eq_lv = EQUIPMENT_TIER_MAX_LEVEL[eq.tier]
                if eq.level is None or not (1 <= eq.level <= max_eq_lv):
                    warnings.append(f"INVALID_EQUIP_LEVEL_S{eq.slot_index}:T{eq.tier}/Lv{eq.level}")
        if record.level is not None and 1 <= eq.slot_index <= 3:
            if record.level < EQUIPMENT_SLOT_UNLOCK_LEVEL[eq.slot_index - 1] and eq.state != "locked":
                warnings.append(f"EQUIP_UNLOCK_MISMATCH_S{eq.slot_index}")

    # Favorite item vs Basic+ invariant
    fi = record.favorite_item
    if fi.state == "equipped":
        if fi.tier not in (1, 2):
            warnings.append(f"INVALID_FAVORITE_ITEM_TIER:{fi.tier}")
        elif fi.tier == 2 and not record.skills.basic.upgraded:
            warnings.append("FAV_T2_WITHOUT_BASIC_PLUS")
        elif fi.tier == 1 and record.skills.basic.upgraded:
            warnings.append("FAV_T1_WITH_BASIC_PLUS")
    elif record.skills.basic.upgraded:
        warnings.append("BASIC_PLUS_WITHOUT_FAVORITE_ITEM")

    # Talent invariants
    tal = record.talent
    if tal.unlocked:
        for axis, val in (("hp", tal.hp), ("atk", tal.atk), ("heal", tal.heal)):
            if not (0 <= val <= 25):
                warnings.append(f"INVALID_TALENT_{axis.upper()}:{val}")

    return warnings
