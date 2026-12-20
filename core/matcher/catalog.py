"""Active SchaleDB catalog, name resolution, legacy key maps, and lazy matcher bank."""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.matcher.engine import (
    RARITY_TIERS,
    HsvRarityClassifier,
    TwoStageZnccMatcher,
    imread_unicode,
)
from core.matcher.mask_standards import build_static_masks, load_mask_png

ASSETS_ROOT = Path(__file__).resolve().parents[2] / "src" / "assets" / "icon_matcher"

# Legacy BAAS static_config.create_material_information spellings (typos and
# lowercase casing quirks) mapped to canonical SchaleDB item UIDs so
# default_config / static_config stay untouched for frontend sync.
LEGACY_CRAFTING_KEY_OVERRIDES: dict[str, str] = {
    "Phasitos-Disc-Piece": "item:110",
    "Broken-Rohonc-Codex": "item:151",
    "Aether-Shared": "item:162",
    "Damage-Winnipesaukee-Stone": "item:292",
    "Wolfsegg-Iron-ore": "item:120",
    "Wolfsegg-steel": "item:121",
    "Low-Purity-Wolfsegg-steel": "item:122",
    "High-Purity-Wolfsegg-steel": "item:123",
}
UID_TO_LEGACY_CRAFTING_KEY_OVERRIDE: dict[str, str] = {
    v: k for k, v in LEGACY_CRAFTING_KEY_OVERRIDES.items()
}

_DUAL_FORM_STYLE_HINTS: dict[str, tuple[int | None, str | None]] = {
    "1": (0, None),
    "1号": (0, None),
    "1號": (0, None),
    "form1": (0, None),
    "tank": (None, "Tanker"),
    "tanker": (None, "Tanker"),
    "def": (None, "Tanker"),
    "defense": (None, "Tanker"),
    "防御": (None, "Tanker"),
    "防禦": (None, "Tanker"),
    "坦克": (None, "Tanker"),
    "盾": (None, "Tanker"),
    "2": (1, None),
    "2号": (1, None),
    "2號": (1, None),
    "form2": (1, None),
    "dealer": (None, "DamageDealer"),
    "damagedealer": (None, "DamageDealer"),
    "dps": (None, "DamageDealer"),
    "atk": (None, "DamageDealer"),
    "attack": (None, "DamageDealer"),
    "攻击": (None, "DamageDealer"),
    "攻擊": (None, "DamageDealer"),
    "输出": (None, "DamageDealer"),
    "輸出": (None, "DamageDealer"),
    "打手": (None, "DamageDealer"),
}

_BRACKET_SUFFIX_RE = re.compile(r"^\s*(.+?)\s*[\[\(\{（【]\s*([^\]\)\}）】]+?)\s*[\]\)\}）】]\s*$")
_NON_ALNUM_RE = re.compile(r"[^\w]+", flags=re.UNICODE)


class AmbiguousDualFormError(ValueError):
    """Raised when a student query matches multiple linked dual-form UIDs ambiguously."""

    def __init__(self, query: str, candidates: list[str]) -> None:
        self.query = query
        self.candidates = list(candidates)
        joined = ", ".join(self.candidates)
        super().__init__(
            f"Ambiguous dual-form student query {query!r}; specify an exact UID or form ({joined})."
        )


def normalize_lookup_key(text: str) -> str:
    """Normalize multilingual student/item lookup names (NFKC, lowercase, strip punctuation)."""
    s = unicodedata.normalize("NFKC", str(text)).strip().lower()
    return _NON_ALNUM_RE.sub("", s)


def server_bucket(server_or_identifier: str | None) -> str:
    """Map any BAAS server/identifier string to its calibrated affine bucket."""
    if not server_or_identifier:
        return "CN"
    return "CN" if str(server_or_identifier).strip().upper().startswith("CN") else "JP_Global"


class IconCatalog:
    """Immutable metadata catalog for active students and crafting materials."""

    def __init__(self, assets_root: Path = ASSETS_ROOT) -> None:
        self.assets_root = Path(assets_root)
        meta = self.assets_root / "metadata"
        manifest_path = self.assets_root / "manifest.json"
        self.manifest: dict[str, Any] = (
            json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
        )
        self.students: list[dict[str, Any]] = json.loads(
            (meta / "active_students.json").read_text(encoding="utf-8")
        )
        self.crafting_materials: list[dict[str, Any]] = json.loads(
            (meta / "active_crafting_materials.json").read_text(encoding="utf-8")
        )
        aliases = json.loads((meta / "active_aliases.json").read_text(encoding="utf-8"))
        self.student_aliases: dict[str, str] = dict(aliases.get("student") or {})
        self.item_aliases: dict[str, str] = dict(aliases.get("item") or {})

        self.student_by_uid: dict[str, dict[str, Any]] = {}
        self.student_by_id: dict[int, dict[str, Any]] = {}
        self._student_name_index: dict[str, list[str]] = {}
        self._dual_form_groups: dict[str, list[str]] = {}

        for entry in self.students:
            uid = str(entry["uid"])
            sid = int(entry["id"])
            entry["namespace"] = "student"
            entry.setdefault("rarity", "ALL")
            self.student_by_uid[uid] = entry
            self.student_by_id[sid] = entry

            keys = {
                normalize_lookup_key(uid),
                normalize_lookup_key(str(sid)),
            }
            for field in ("en_name", "cn_name", "jp_name", "tw_name", "kr_name", "path_name"):
                val = entry.get(field)
                if val:
                    keys.add(normalize_lookup_key(str(val)))
            for k in keys:
                if not k:
                    continue
                bucket = self._student_name_index.setdefault(k, [])
                if uid not in bucket:
                    bucket.append(uid)

            linked = entry.get("linked_uid")
            if linked:
                pair = sorted({uid, str(linked)})
                self._dual_form_groups[uid] = pair

        # Build dual-form groups sorted by style_id so index 0 is StyleId 0 and 1 is StyleId 1.
        for uid, members in list(self._dual_form_groups.items()):
            self._dual_form_groups[uid] = sorted(
                members,
                key=lambda u: (
                    int(self.student_by_uid.get(u, {}).get("style_id") or 0),
                    int(self.student_by_uid.get(u, {}).get("id") or 0),
                ),
            )

        self.material_by_uid: dict[str, dict[str, Any]] = {}
        self.legacy_key_by_uid: dict[str, str] = {}
        self.uid_by_legacy_key: dict[str, str] = {}
        self._material_norm_index: dict[str, str] = {}

        for entry in self.crafting_materials:
            uid = str(entry["uid"])
            entry["namespace"] = "item"
            self.material_by_uid[uid] = entry
            en_name = str(entry.get("en_name") or "")
            # BAAS keeps spaces inside parenthetical school names such as "(Red Winter)".
            default_legacy_key = re.sub(
                r"\s+(?![^()]*\))",
                "-",
                en_name,
            )
            legacy_key = UID_TO_LEGACY_CRAFTING_KEY_OVERRIDE.get(uid) or default_legacy_key
            self.legacy_key_by_uid[uid] = legacy_key
            self.uid_by_legacy_key[legacy_key] = uid
            for field in ("en_name", "cn_name", "jp_name", "tw_name", "kr_name"):
                val = entry.get(field)
                if val:
                    nk = normalize_lookup_key(str(val))
                    if nk and nk not in self._material_norm_index:
                        self._material_norm_index[nk] = uid

        for legacy_key, uid in LEGACY_CRAFTING_KEY_OVERRIDES.items():
            self.uid_by_legacy_key[legacy_key] = uid
            self._material_norm_index[normalize_lookup_key(legacy_key)] = uid

    def canonical_student_uid(self, uid: str) -> str:
        """Return the alias-collapsed canonical student UID (for portrait matching)."""
        return self.student_aliases.get(uid, uid)

    def is_dual_form(self, uid: str) -> bool:
        """Return True if ``uid`` belongs to a ``LinkedCharacterId`` dual-form pair."""
        return uid in self._dual_form_groups

    def dual_form_members(self, uid: str) -> list[str]:
        """Return ordered dual-form sibling UIDs (by ``style_id``), or ``[uid]``."""
        return list(self._dual_form_groups.get(uid, [uid]))

    def dual_form_has_distinct_portraits(self, uid: str) -> bool:
        """Return True if the linked pair does NOT share a visual portrait alias."""
        members = self.dual_form_members(uid)
        if len(members) <= 1:
            return False
        canons = {self.canonical_student_uid(m) for m in members}
        return len(canons) > 1

    def dual_form_has_distinct_roles(self, uid: str) -> bool:
        """Return True if the linked pair has distinct ``tactic_role`` values."""
        members = self.dual_form_members(uid)
        if len(members) <= 1:
            return False
        roles = {self.student_by_uid[m].get("tactic_role") for m in members if m in self.student_by_uid}
        return len(roles) > 1

    def dual_form_base_key(self, uid: str) -> str:
        """Return a stable identifier representing a student across linked forms."""
        members = self.dual_form_members(uid)
        return members[0]

    def student_style_index(self, uid: str) -> int | None:
        """Return 0-based ``style_id`` for a dual-form student, else ``None``."""
        info = self.student_by_uid.get(uid)
        if not info or not self.is_dual_form(uid):
            return None
        sid = info.get("style_id")
        return 0 if sid is None else int(sid)

    def student_uid_for_style(self, uid: str, style_index: int) -> str | None:
        """Resolve the linked UID matching ``style_index`` (0 or 1)."""
        for m in self.dual_form_members(uid):
            if self.student_style_index(m) == style_index:
                return m
        return None

    def student_display_name(self, uid: str, identifier: str = "CN") -> str:
        """Return a localized human-readable name for logs and error messages."""
        info = self.student_by_uid.get(uid)
        if not info:
            return uid
        ident = (identifier or "CN").lower()
        if ident.startswith("cn"):
            return str(info.get("cn_name") or info.get("en_name") or uid)
        if ident.startswith("jp"):
            return str(info.get("jp_name") or info.get("en_name") or uid)
        if "zh-tw" in ident or "tw" in ident:
            return str(info.get("tw_name") or info.get("en_name") or uid)
        if "ko" in ident or "kr" in ident:
            return str(info.get("kr_name") or info.get("en_name") or uid)
        return str(info.get("en_name") or uid)

    def resolve_student(
        self,
        query: str | int,
        *,
        allow_ambiguous_dual_form: bool = False,
    ) -> str | None:
        """Resolve a student UID, numeric ID, or multilingual name to an active UID.

        Raises ``AmbiguousDualFormError`` when ``allow_ambiguous_dual_form=False``
        and the query matches multiple forms of a linked dual-form student without
        disambiguating the form (e.g. bare ``"Hoshino (Armed)"``).
        """
        if isinstance(query, int):
            uid = f"student:{query}"
            return uid if uid in self.student_by_uid else None

        raw = str(query).strip()
        if not raw:
            return None
        if raw in self.student_by_uid:
            return raw
        if raw.isdigit():
            uid = f"student:{int(raw)}"
            return uid if uid in self.student_by_uid else None

        nk = normalize_lookup_key(raw)
        direct = self._student_name_index.get(nk)
        if direct:
            if len(direct) == 1:
                return direct[0]
            ordered = self.dual_form_members(direct[0]) if self.is_dual_form(direct[0]) else list(direct)
            if allow_ambiguous_dual_form:
                return ordered[0]
            raise AmbiguousDualFormError(raw, ordered)

        # Support optional trailing form qualifier: e.g. "Hoshino (Armed) [Tank]" or "[2]".
        match = _BRACKET_SUFFIX_RE.match(raw)
        if match:
            base_part, hint_raw = match.group(1), match.group(2)
            hint_key = normalize_lookup_key(hint_raw)
            hint = _DUAL_FORM_STYLE_HINTS.get(hint_key)
            if hint is not None:
                cands = self._student_name_index.get(normalize_lookup_key(base_part)) or []
                if cands:
                    want_style, want_role = hint
                    filtered = []
                    for c in self.dual_form_members(cands[0]) if self.is_dual_form(cands[0]) else cands:
                        info = self.student_by_uid.get(c, {})
                        if want_style is not None and int(info.get("style_id") or 0) != want_style:
                            continue
                        if want_role is not None and info.get("tactic_role") != want_role:
                            continue
                        filtered.append(c)
                    if len(filtered) == 1:
                        return filtered[0]

        return None

    def resolve_crafting_uid(self, legacy_or_name: str) -> str | None:
        """Resolve a legacy ``create_material_information`` key or name to item UID."""
        raw = str(legacy_or_name).strip()
        if raw in self.material_by_uid:
            return raw
        if raw in self.uid_by_legacy_key:
            return self.uid_by_legacy_key[raw]
        return self._material_norm_index.get(normalize_lookup_key(raw))

    def to_legacy_crafting_key(self, uid: str) -> str | None:
        """Return the BAAS ``create_material_information`` key for an active item UID."""
        return self.legacy_key_by_uid.get(uid)


class MatcherBank:
    """Thread-safe lazy cache for production profiles, matchers, and RGBA templates."""

    def __init__(self, assets_root: Path = ASSETS_ROOT) -> None:
        self.assets_root = Path(assets_root)
        self.catalog = IconCatalog(self.assets_root)
        self._lock = threading.Lock()
        self._static_masks: dict[str, np.ndarray] | None = None
        self._profiles: dict[tuple[str, str], dict[str, Any]] = {}
        self._matchers: dict[tuple[str, str], TwoStageZnccMatcher] = {}
        self._rgba_cache: dict[str, np.ndarray] = {}
        self._squad_pools: dict[tuple[str, str], np.ndarray] = {}

    def _load_rgba(self, entry: dict[str, Any], _asset_kind: str) -> np.ndarray:
        rel = str(entry.get("relpath") or entry.get("asset_relpath"))
        cached = self._rgba_cache.get(rel)
        if cached is not None:
            return cached
        img = imread_unicode(self.assets_root / rel, cv2.IMREAD_UNCHANGED)
        self._rgba_cache[rel] = img
        return img

    def get_static_mask(self, name: str) -> np.ndarray:
        """Return a copy of one deterministic static geometry mask."""
        with self._lock:
            if self._static_masks is None:
                self._static_masks = build_static_masks()
            if name not in self._static_masks:
                raise KeyError(f"Unknown static mask: {name!r}")
            return self._static_masks[name]

    def get_profile(self, name: str, server: str | None = "CN") -> dict[str, Any]:
        """Load and cache a calibrated profile JSON by logical name and server."""
        bucket = server_bucket(server)
        key = (name, bucket if name.startswith(("qf_", "frr_")) else "CN")
        with self._lock:
            cached = self._profiles.get(key)
            if cached is not None:
                return cached

            proot = self.assets_root / "profiles"
            if name == "crafting":
                path = proot / "crafting_CN" / "profile_crafting.json"
            elif name == "lesson_student":
                path = proot / "lesson_CN" / "profile_lesson_student.json"
            elif name in ("qf_default", "qf_compact", "qf_bottom"):
                path = proot / f"student_qf_{bucket}" / f"profile_{name}.json"
            elif name in ("frr_default", "frr_compact", "frr_bottom"):
                path = proot / f"student_frr_{bucket}" / f"profile_{name}.json"
            else:
                raise KeyError(f"Unknown profile name: {name!r}")

            prof = json.loads(path.read_text(encoding="utf-8"))
            self._profiles[key] = prof
            return prof

    def get_student_matcher(self, kind: str, server: str | None = "CN") -> TwoStageZnccMatcher:
        """Return a cached student matcher for ``qf_cand``, ``qf_bottom``, ``frr_bottom``, or ``lesson_student``."""
        bucket = "CN" if kind == "lesson_student" else server_bucket(server)
        key = (kind, bucket)
        with self._lock:
            cached = self._matchers.get(key)
            if cached is not None:
                return cached

        # Formation matchers use exact 0.5x to hit OpenCV INTER_AREA 2:1 fast-path
        # (~3.4x faster and ~2.3x less RAM than 0.75x with 100% 5-server accuracy);
        # Lesson stays at 1.0x because its 68x60 slots are already compact.
        if kind == "qf_cand":
            prof = self.get_profile("qf_default", bucket)
            ds = 0.5
        elif kind == "qf_bottom":
            prof = self.get_profile("qf_bottom", bucket)
            ds = 0.5
        elif kind == "frr_bottom":
            prof = self.get_profile("frr_bottom", bucket)
            ds = 0.5
        elif kind == "lesson_student":
            prof = self.get_profile("lesson_student", "CN")
            ds = 1.0
        else:
            raise KeyError(f"Unknown student matcher kind: {kind!r}")

        mask_u8 = self.get_static_mask(kind)
        matcher = TwoStageZnccMatcher(
            profile=prof,
            mask_u8=mask_u8,
            gallery=self.catalog.students,
            alias_map=self.catalog.student_aliases,
            work_downsample=ds,
            pad=3,
            expand_pad=6,
            sobel_margin_gate=0.15,
            sobel_s1_gate=0.65,
            accept_s1_min=0.45,
            accept_margin_min=0.05,
            rgba_loader=self._load_rgba,
            assets_root=self.assets_root,
        )
        with self._lock:
            self._matchers[key] = matcher
            return matcher

    def get_squad_pool(self, matcher: TwoStageZnccMatcher, squad_type: str | None) -> np.ndarray | None:
        """Return gallery index array filtered to ``Main`` (STRIKER) or ``Support`` (SPECIAL)."""
        if not squad_type:
            return None
        key = (str(id(matcher)), squad_type)
        with self._lock:
            cached = self._squad_pools.get(key)
            if cached is not None:
                return cached
            indices = np.array(
                [i for i, g in enumerate(matcher.gallery) if g.get("squad_type") == squad_type],
                dtype=np.int32,
            )
            self._squad_pools[key] = indices
            return indices

    def get_crafting_matcher(self) -> TwoStageZnccMatcher:
        """Return the cached Gate 2 M5 crafting material matcher (184 materials)."""
        key = ("crafting", "CN")
        with self._lock:
            cached = self._matchers.get(key)
            if cached is not None:
                return cached

        prof = self.get_profile("crafting", "CN")
        mask_u8 = self.get_static_mask("crafting")
        cdir = self.assets_root / "profiles" / "crafting_CN"
        belt_u8 = load_mask_png(cdir / "mask_crafting_hsv_belt.png")
        tier_protos = prof["tier_prototypes"]
        clf = HsvRarityClassifier(belt_u8, tier_protos)
        bg_by_tier = {t: tier_protos[t]["bgr"] for t in RARITY_TIERS}
        backdrops_2d = {
            t: imread_unicode(cdir / f"backdrop_2d_{t}.png", cv2.IMREAD_COLOR)
            for t in RARITY_TIERS
        }

        matcher = TwoStageZnccMatcher(
            profile=prof,
            mask_u8=mask_u8,
            gallery=self.catalog.crafting_materials,
            alias_map=self.catalog.item_aliases,
            work_downsample=0.5,
            pad=3,
            expand_pad=6,
            sobel_margin_gate=0.15,
            sobel_s1_gate=0.65,
            accept_s1_min=0.48,
            accept_margin_min=0.06,
            tier_classifier=clf,
            bg_bgr_by_tier=bg_by_tier,
            backdrop_2d_by_tier=backdrops_2d,
            low_s1_fallback_thresh=0.72,
            enable_fg_focus=True,
            discriminative_focus=True,
            rgba_loader=self._load_rgba,
            assets_root=self.assets_root,
        )
        with self._lock:
            self._matchers[key] = matcher
            return matcher

    def release(self) -> None:
        """Drop all cached matchers, profiles, and raw RGBA arrays to reclaim RAM."""
        with self._lock:
            self._matchers.clear()
            self._profiles.clear()
            self._rgba_cache.clear()
            self._squad_pools.clear()


_GLOBAL_BANK_LOCK = threading.Lock()
_GLOBAL_BANK: MatcherBank | None = None


def get_matcher_bank() -> MatcherBank:
    """Return the process-wide lazy singleton ``MatcherBank``."""
    global _GLOBAL_BANK
    if _GLOBAL_BANK is None:
        with _GLOBAL_BANK_LOCK:
            if _GLOBAL_BANK is None:
                _GLOBAL_BANK = MatcherBank()
    return _GLOBAL_BANK


def get_catalog() -> IconCatalog:
    """Return the process-wide ``IconCatalog``."""
    return get_matcher_bank().catalog
