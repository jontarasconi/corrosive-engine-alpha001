# Corrosive Engine — Architectural Invariants

These invariants are non-negotiable across Alpha 001 and any post-freeze Soft Engine integration.

1. **ENGINE vs LORE Separation**
   - Zero setting names, character lore, prose templates, or vendor-specific model names exist inside `ENGINE/` or ENGINE handoff documentation.
   - All game-specific content enters exclusively through declarative JSON `Module`s.

2. **LLM / Soft Layer Never Writes Authoritative State**
   - The Soft layer only submits proposals (`ActionProposal`, `ContinuityDeclaration`, `ContinuityTransition`) and reads frozen views (`NarrationContext`, `StepResult`, `PlayerPOV`).
   - `World`, `Playthrough`, `Flag`, `Cast`, and `GameState.mode` are mutated solely through `GameMaster`-approved paths.

3. **Strict Determinism & Canonical Serialization**
   - Same initial `GameState` + same sequence of structured actions, continuity proposals, and elapsed ticks → bit-for-bit identical `GameState`, `state_fingerprint`, and `NarrationContext`.
   - `dump_module_json` and `canonicalize_trays` emit sorted keys; `Snapshot.state_id` verifies SHA-256 integrity on load.

4. **Clock Lock**
   - Player actions are **not** Ticks and **never** advance `GameClock`.
   - Time advances exclusively via external `WORLD` ticks (`apply_elapsed` / `record_elapsed` → `make_world_tick`), with `Tick.amount >= 1` and `DEFAULT_TIME_SCALE = 18` (Module-overridable, `>= 1`).
   - `World` never reads the system wall clock.

5. **Frozen, Strict Core Models**
   - Every core Pydantic model declares `ConfigDict(frozen=True, extra="forbid", strict=True)`.
   - Unknown fields, silent type coercions, and in-place mutations are forbidden.

6. **Closed Action & Mutation Vocabularies**
   - `WorldOp` is closed (7 operations). All world fact mutations flow through `WorldChange` validated by `veto_world_change` and committed by `GameMaster.commit_approved_effect` (recording `World.effect_released` and `World.applied_effects`).
   - `WhyDeny` is closed (5 reasons). `Verb` in `INTERACT` is closed (4 verbs: `move`, `search`, `talk`, `use`).

7. **Perception Boundary**
   - `hidden=True` items and entities are omitted from `RoomGlance`, blocked on `TALK` and `USE`, and excluded from `NarrationContext.continuity` until a `WorldOp.REVEAL` change is committed.
   - Door lock status and `key_id` are never exposed in `RoomGlance.exits`.
   - Continuity facts for subjects outside `player_room` (or `scene` facts pinned to another room) are omitted from `NarrationContext.continuity`.

8. **Run-End Lock (`World.run_end`)**
   - Once `World.run_end` is set to `"ENDING"` or `"GAME_OVER"`, further player actions raise `ActionDenied(WhyDeny.RUN_ENDED)`, further `WorldChange`s are vetoed with `WhyDeny.RUN_ENDED`, and further continuity mutations are rejected with `WhyContinuityDeny.RUN_ENDED`.

9. **Continuity Anti-Contradiction & Scope Durability**
   - Descriptive continuity facts live in plain JSON trays outside the per-turn Pydantic hot-path, validated by `GameMaster` on declaration/transition/scene-advance.
   - Declaring a conflicting value for an existing `(subject_id, key)` is rejected (`CONTRADICTION`).
   - Changing an existing fact requires an explicit `ContinuityTransition` matching `from_value` (`FROM_VALUE_MISMATCH` otherwise).
   - `scene`-scoped facts may promote to `run`; `run`-scoped facts can never downgrade to `scene` (`SCOPE_DOWNGRADE`) and survive `apply_scene_advance`.
