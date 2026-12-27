# Changelog — Corrosive Engine Alpha 001

All notable changes for the deterministic ENGINE freeze (`engine-freeze-2026-12-30`).

## [Alpha 001 — Freeze] - 2026-12-30 (tagged 2026-12-26)

### Added
- **Phase 2 — Descriptive Continuity JSON Trays (`ENGINE/deterministic/continuity.py`):**
  - Lore-free JSON continuity trays (`scope`: `"scene"` or `"run"`) stored outside the strict Pydantic per-turn hot-path.
  - Pure and persisted `GameMaster` validators (`apply_continuity_*`, `record_continuity_*`, `apply_scene_advance`, `record_scene_advance`) blocking silent contradictions, enforcing `from_value` transitions, preventing `run` -> `scene` downgrades, and respecting `World.run_end`.
  - Read-only `MappingProxyType` exposure in `NarrationContext.continuity` filtered through the perception boundary (`hidden` subjects never leak before `REVEAL`).
  - Deterministic `GameState.continuity` serialization and optional `Module.continuity` bootstrap trays.
- **Phase 3 — Declarative JSON Modules & Schemas:**
  - Strict JSON Module loader and canonical serializer (`load_module_json`, `load_module_file`, `dump_module_json`) rejecting UTF-8 BOM, duplicate keys, and `NaN`/`Infinity`.
  - Live Draft 2020-12 JSON Schemas: `docs/module.schema.json` and `docs/snapshot.schema.json`.
  - Declarative `modules/heist/heist.module.json` fixture with verified round-trip and bit-for-bit identical replay parity against Python `HEIST`.
- **Phase 4 — Frozen Public API & ENGINE↔Soft Handoff Kit:**
  - Pinned runtime dependency in `requirements.txt` (`pydantic==2.14.4`, verified on Python `3.13.5`).
  - Six vendor-neutral English handoff documents in `docs/`: `ENGINE_CONTRACT.md`, `SOFT_INTEGRATION.md`, `MODULE_AUTHORING.md`, `GLOSSARY.md`, `INVARIANTS.md`, and `RUNNING.md`.
  - Top-level re-exports in `alpha001.ENGINE.deterministic` for continuity APIs, JSON Module loaders, and narration `veto_*` helpers.
- **Phase 5 — Cold Handoff Rehearsal & Freeze:**
  - Verified zero-context cold handoff rehearsal against all 16 verification modules and a fresh declarative JSON Module authored from `docs/` alone.

### Changed
- **Phase 1 — Playthrough Completion:**
  - Closed `EffectKind` enum (`MODIFIER`, `ENDING`, `GAME_OVER`) and `World.run_end` (`Literal["ENDING", "GAME_OVER"] | None`).
  - Added `Playthrough.applied_modifiers` tracking via `commit_modifier` in `GameMaster`.
  - Hardened `Module._cross_refs` (forbidding `changes` on `ENDING`/`GAME_OVER`/`MODIFIER`, enforcing matching `Condition`, max one end effect per `Relation`).
  - Removed unused `Module.time_affects` and `Relation.unlocked_by` fields.
  - Updated `CONSTRAINTS.md` import check command and added `docs/PRD.md`.
