# `core/matcher/` — Shared Icon Matcher & Auto-Formation

Pure OpenCV + NumPy headless package (zero `gui.*`, zero `time.sleep`, zero runtime network I/O) backing Lesson, Crafting, and Quick Formation / FRR auto-formation across CN / JP / Global.

## Stable Public Entry Points (`from core.matcher import ...`)

| Area | Entry Points | Notes |
| --- | --- | --- |
| **Engine & Catalog** | `get_matcher_bank`, `get_catalog`, `TwoStageZnccMatcher`, `MatchResult`, `is_dimmed_student_card` | Lazy process-wide cache; 3-stage batched ZNCC funnel (`S1A 9-pt -> S1B +-3 -> S1C wall-hit +-6 px -> S2 Sobel/FG/Discriminative`) + slanted `Parallelogram` dimmed-card detector |
| **Lesson** | `scan_lesson_room`, `scan_lesson_all_locations` | 27-slot calibrated float-pitch grid (`1.0x` native res) |
| **Crafting** | `match_crafting_slot_at_bar`, `match_crafting_slots_batch`, `match_crafting_frame` | Stage 0 `516 px` pure-backdrop HSV + 2D backdrops + `157/157` legacy key map |
| **Formation** | `assemble_team`, `FormationSpec`, `FormationResult`, `FormationError`, `is_formation_screen`, `read_toolbar_state`, `read_bottom_bar`, `read_candidate_grid`, `read_top_source_tab`, `detect_has_assistant_bar`, `read_scrollbar_state`, `read_start_skill_tray`, `extract_start_skill_upper_crops`, `StartSkillTrayState`, `SourceTab`, `ScrollbarState` (plus `core.matcher.formation_ops`: `PageScanSummary`, `iter_candidate_pages`) | QF (`4+2`) & FRR (`6+4`), Option A clean-slate policy, global 1-per-team assistant reservation, completeness-gated paging, dual-form switching, ordered Start Skills tray verification, feature-driven confirmation |

## Formation Behavior & Safety Guarantees

- **Option A clean-slate policy**: Fast path skips clearing, toolbar cleanup, and roster scans when both `STRIKER` and `SPECIAL` rows already strictly match exact physical slots (`strict_special_order=True` by default; `False` opts in to order-insensitive `SPECIAL` matching), distinct-portrait dual-form UIDs, `[A]` badges (`2×2` closing stabilized in `is_assistant`), and strict borrow ownership. Otherwise ALL occupied slots across both rows (including `UNKNOWN` and stale `[A]` assistants) are cleared in one combined burst tap and verified empty (up to 2 retries with ripple settle, else `CLEAR_FAILED`). Explicit `borrow` availability is preflighted before clearing.
- **Dual-form verification & switching**: `_enforce_dual_forms` skips clicks when the open left detail panel matches exact UID (`allow_same_family=False`) and style. Switching uses verified unselect + reselection with pre-toggle `allow_same_family=True` and post-toggle `allow_same_family=False` (else `DUAL_FORM_SWITCH_FAILED`).
- **Global borrow reservation & symmetric verification**: At most 1 assistant is allowed across `STRIKER` + `SPECIAL`. Explicit `borrow` reserves the sole assistant slot before scanning (`EXPLICIT_BORROW_RESERVED` / `BORROW_LIMIT_EXCEEDED`). Identical-portrait dual-form borrows fail closed with `UNVERIFIABLE_BORROW_FORM` unless the left panel matches (`allow_same_family=True`) and confirms style index. Final verification binds assistant slots symmetrically to `(uid, tab)` recorded in `consumed_borrow` (`FINAL_VERIFY_FAILED` if missing or unauthorized).
- **Scan completeness & identity gates**: `iter_candidate_pages` enforces `source_tab` (`MY_STUDENTS` / `ASSISTANT` / `NONE`) on every page and EOF stop; stopping before confirmed EOF aborts with `SCAN_INCOMPLETE` instead of treating targets as unowned or triggering fallback borrow. `is_card_identity_confident` is never bypassed at EOF or pin lookup; `can_fuse_adjacent_badge` recovers overlapping adjacent-page cards, and ordinary copies outrank guest/preset copies.
- **`read_only` & failure semantics**: `read_only=True` validates spec and `is_formation_screen`, returning current bottom-bar state (`pages_scanned=0`, `confirmed=False`) without editing or scanning. Pre-confirm failures leave edits visible without clicking Confirm; confirm failures return `FormationResult(ok=False, confirmed=False, error_code="CONFIRM_FAILED", ...)`.
- **Start Skills & modal exit**: Captures trusted bottom-bar references before reopening Start Skills, enforces `verify_start_skill_horizontal_page` (`START_SKILL_WINDOW_MISMATCH`), checks rendered `1..N` bottom-tray order against `3`/`5`-slot capacity whitelist, and exits/confirms via pure `is_outer_formation_screen` + `not has_modal_header_chrome` verification. Global 5-slot QF is live-verified; CN 3-slot and FRR horizontal Start Skills are verified offline/synthetically pending dedicated live captures.

## Module Layout

- `engine.py`: Core `TwoStageZnccMatcher`, `HsvRarityClassifier`, `is_dimmed_student_card`.
- `catalog.py`: `IconCatalog` (active students/materials, dual-form metadata, `manifest.json`) & `MatcherBank`.
- `mask_standards.py` / `scroll_locator.py`: Deterministic geometry masks & 1D periodic `row_anchor` locator with `row_pitch_exact`.
- `lesson_matcher.py` / `crafting_matcher.py`: Task-level batched wrappers.
- `formation_matcher.py` (L1 pure frame readers) / `formation_ops.py` (L2 UI ops) / `formation_planner.py` (L3 planner & `assemble_team`).

## Developer Maintenance CLI (Developer-Only, Never Run by End Users)

```powershell
python -m develop_tools.icon_matcher sync-schaledb   # Pull new students/items into src/assets/icon_matcher/ (no recalibration needed)
python -m develop_tools.icon_matcher calibrate       # Re-fit zero-bias profiles & float pitches on 5-server GT
python -m develop_tools.icon_matcher eval            # Full 5-server GT regression, zero-bias gate, batch equiv & latency
python -m develop_tools.icon_matcher capture         # Zero-resource scripted emulator capture + nickname redaction
python -m develop_tools.icon_matcher sync-hf         # Redact, organize & repack LFS catalog into HF dataset repo
python -m develop_tools.icon_matcher smoke           # Live emulator check (read-only unless --test-strikers/--test-specials is set)
```

Full architecture, visual region guides, edge cases, and calibration gates: see `baas-tauri/docs/content/docs/zh/reference/icon-matcher.mdx` (`https://baas.wiki/docs/zh/reference/icon-matcher`).
