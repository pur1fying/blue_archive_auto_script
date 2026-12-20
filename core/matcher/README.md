# `core/matcher/` — Shared Icon Matcher & Auto-Formation

Pure OpenCV + NumPy headless package (zero `gui.*`, zero `time.sleep`, zero runtime network I/O) backing Lesson, Crafting, and Quick Formation / FRR auto-formation across CN / JP / Global.

## Stable Public Entry Points (`from core.matcher import ...`)

| Area | Entry Points | Notes |
| --- | --- | --- |
| **Engine & Catalog** | `get_matcher_bank`, `get_catalog`, `TwoStageZnccMatcher`, `MatchResult`, `is_dimmed_student_card` | Lazy process-wide cache; 3-stage batched ZNCC funnel (`S1A 9-pt -> S1B +-3 -> S1C wall-hit +-6 px -> S2 Sobel/FG/Discriminative`) + slanted `Parallelogram` dimmed-card detector |
| **Lesson** | `scan_lesson_room`, `scan_lesson_all_locations` | 27-slot calibrated float-pitch grid (`1.0x` native res) |
| **Crafting** | `match_crafting_slot_at_bar`, `match_crafting_slots_batch`, `match_crafting_frame` | Stage 0 `516 px` pure-backdrop HSV + 2D backdrops + `157/157` legacy key map |
| **Formation** | `assemble_team`, `FormationSpec`, `FormationResult`, `FormationError`, `read_toolbar_state`, `read_bottom_bar`, `read_candidate_grid` | QF (`4+2`) & FRR (`6+4`), dual-form switching, dynamic 3/5-slot Start Skills, `skip_dimmed=True` default |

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
python -m develop_tools.icon_matcher smoke           # Zero-resource read-only live emulator check
```

Full architecture, visual region guides, edge cases, and calibration gates: see `baas-tauri/docs/content/docs/zh/reference/icon-matcher.mdx` (`https://baas.wiki/docs/zh/reference/icon-matcher`).
