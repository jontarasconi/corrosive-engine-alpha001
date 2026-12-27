# Corrosive Engine — Soft Engine Integration Guide

> **Audience:** Post-freeze Soft Engine / Narrator engineering team
> **Scope:** Exact read/propose boundary across the Golden Loop

Corrosive Engine separates deterministic simulation (**ENGINE**) from prose generation and natural-language interpretation (**Soft Engine**). The Soft layer may use any narration stack or language model; the ENGINE is strictly vendor-neutral and exposes only structured Python/JSON contracts.

---

## 1. The Golden Loop Boundary

Every interaction follows one strict direction of authority:

1. **Interpret player intent** in the Soft layer into a structured `ActionProposal(verb, action_id, target_id, on_id)`.
2. **Submit** to `GameMaster.play_step(slot, state, module, proposal, data_dir)`.
3. **Inspect** the returned `StepResult` (or catch `ActionDenied`).
4. **Build the read-only narration view** with `context.build_context(before_clock, TickApplication(status=result.status, world=result.state.world), result.state)`.
5. **Narrate** strictly from `NarrationContext` (plus optional POV/veto checks).
6. **Anchor any newly established descriptive facts** via `record_continuity_declaration` / `record_continuity_transition`, and clear scene-scoped facts on scene/context transitions via `record_scene_advance`.

---

## 2. What the Soft Layer READS

### 2.1 `NarrationContext` (`ENGINE.deterministic.context`)
Built via `build_context(before, application, state)` (for the initial opening context before the first turn, pass `state.world.clock` and `TickApplication(status=TickStatus.APPLIED, world=state.world)`):
- `clock: GameClock` — current in-game day, hour, minute, second.
- `phase: DayPhase` — `morning`, `afternoon`, `evening`, or `night`.
- `mode: GameMode` — active mode (Alpha 001: `interact`).
- `status: TickStatus` — `applied`, `duplicate`, or `conflict`.
- `warnings: tuple[PlayerWarning, ...]` — e.g. `WhyWarn.PHASE_CHANGED` when an elapsed clock tick crosses a `DayPhase` boundary.
- `glance: RoomGlance` — current room perception:
  - `room_id: str`
  - `exits: tuple[Exit, ...]` (`door_id`, `leads_to` — lock state and `key_id` are intentionally omitted)
  - `items: tuple[str, ...]` (visible items lying in the room only; held and `hidden=True` items are omitted)
  - `entities: tuple[str, ...]` (visible entities in the room only; `hidden=True` entities are omitted)
- `continuity: ReadOnlyContinuityTrays` — deep read-only `MappingProxyType` view of active descriptive continuity facts filtered through the perception boundary:
  - Exposes `player_room`, adjacent doors, held items, visible items/entities in `player_room`, `"self"`, and non-spatial subjects (whose `scene` facts are not pinned to another room).
  - Omits `hidden` items/entities and subjects located in other rooms.
  - Attempting to mutate `ctx.continuity` raises `TypeError`.

### 2.2 `StepResult` (`ENGINE.deterministic.GameMaster`)
- `status`: `applied`, `duplicate`, or `conflict`.
- `state`: updated immutable `GameState`.
- `new_flags`: tuple of newly consolidated flag IDs (`flag:<relation_id>`).
- `decisions`: tuple of `EffectDecision` verdicts (`approved`, `reason`, `do_not_narrate`).
- `run_end`: `RunEndResult(kind, effect_id)` when the run reaches `ENDING` or `GAME_OVER`, otherwise `None`.

### 2.3 POV & Narration-Veto Helpers (Optional Soft-Layer Guardrails)
The Soft layer may reconstruct the player's epistemic window and gate draft narration before outputting prose:
- `pov = build_player_pov(state.playthrough, current_tick, time_affects)`
- `annotate_unknown(decision, state.playthrough, pov)` / `annotate_defined_else(...)` / `annotate_behind_shield(...)` — returns an `EffectDecision` with `do_not_narrate=True` when a consolidated flag is not yet observable in `pov`.
- `veto_unknown_name(pov, name)` — `True` if the player has not been introduced to `name`.
- `veto_unvisited_room(pov, room_id)` — `True` if the player has never visited `room_id`.
- `veto_treat_as_permanent(pov, item_key)` — `True` if the fact is unknown or not tagged `"permanent"`.
- `veto_gross_causality(pov, known_relation_id, claimed_before)` — `True` if draft narration inverts a known temporal boundary.

---

## 3. What the Soft Layer PROPOSES

### 3.1 Player Actions (`ActionProposal`)
- `ActionProposal(verb=Verb.MOVE, action_id="...", target_id="<door_id>")`
- `ActionProposal(verb=Verb.SEARCH, action_id="...", target_id="<room_id | door_id | item_id | entity_id | 'wall' | 'walls'>")`
- `ActionProposal(verb=Verb.TALK, action_id="...", target_id="<visible_entity_id>")`
- `ActionProposal(verb=Verb.USE, action_id="...", target_id="<visible_room_item_id | held_item_id>", on_id=None | "self" | "<door_id>" | "<visible_person_or_creature_id>")`
  - `on_id` is valid **only** for `Verb.USE` on a **held** item. Passing `on_id` on any other verb or on an unheld room item raises `ActionDenied(WhyDeny.TARGET_NOT_FOUND)`.
- Every distinct player action must carry a unique `action_id`. Re-submitting the exact same `action_id` + payload returns `TickStatus.DUPLICATE`; re-using an `action_id` with a different payload returns `TickStatus.CONFLICT`.

### 3.2 Descriptive Continuity Proposals
Descriptive Lore details that must remain cohesive (attire, room-level stance/position, wounds, caliber, object markings) are anchored via `GameMaster`:
- **Declare a new fact:**
  `record_continuity_declaration(slot, state, ContinuityDeclaration(subject_id="guard", key="attire", value="navy blazer", scope=ContinuityScope.SCENE, context="lobby"), data_dir)`
  - Returns `ContinuityResult(state, decision)` with `ContinuityStatus.APPLIED` (new), `UNCHANGED` (exact duplicate), or `REJECTED` (contradiction or scope downgrade).
- **Transition an existing fact explicitly:**
  `record_continuity_transition(slot, state, ContinuityTransition(subject_id="guard", key="attire", from_value="navy blazer", to_value="torn navy blazer", scope=ContinuityScope.RUN, reason="scuffle"), data_dir)`
  - Requires exact `from_value` match so silent overwrites are impossible.
  - A `scene` fact may be promoted to `run`; a `run` fact can **never** be downgraded to `scene`.
- **Advance scene/context:**
  `record_scene_advance(slot, state, data_dir, context="lobby")`
  - Clears matching `scene`-scoped facts while strictly preserving all `run`-scoped facts.

### 3.3 Elapsed Time (`WORLD` Clock)
Actions **never** advance the clock. The host / Soft runtime measures real elapsed seconds between turns (or during pauses) and calls:
- `record_elapsed(slot, state.world, real_seconds, tick_id, data_dir)` (persisted) or `apply_elapsed(state.world, real_seconds, tick_id)` (pure).
- Scaled internally by `world.time_scale` (default `18` game seconds per real second) via `make_world_tick`.
- Passing the resulting `TickApplication` and the pre-tick `GameClock` to `build_context` emits `PlayerWarning(why=WhyWarn.PHASE_CHANGED)` whenever the day phase shifts.

---

## 4. What the Soft Layer MUST NEVER Touch

The Soft layer must **never**:
- Construct or mutate `World`, `Playthrough`, `Flag`, `Cast`, or `GameState.mode` directly.
- Bypass `GameMaster.play_step` or `GameMaster.commit_approved_effect` to change doors, inventory, item/entity positions, or `hidden` visibility.
- Reveal `hidden` items, `hidden` entities, door lock/key internals, or continuity facts outside `NarrationContext.continuity`.
- Mutate `state.continuity` dictionaries directly instead of calling `apply_continuity_*` / `record_continuity_*`.
- Invent new `WorldOp` values or new `WhyDeny` codes.

---

## 5. Error & Denial Handling

### Action Denials (`ActionDenied`)
`play_step` raises `ActionDenied(why: WhyDeny)` without modifying state. The closed 5-value `WhyDeny` enum:
- `target_not_found` — missing/invalid target, hidden entity on `TALK`, invalid `on_id`, or target not in current room.
- `locked` — `MOVE` attempted through a locked door without the required `key_id` in `world.inventory`.
- `no_consent` — reserved denial code for consent-gated actions.
- `no_flag` — required consolidated `Flag` is absent.
- `run_ended` — `world.run_end` is already set (`ENDING` or `GAME_OVER`); no further actions are accepted.

### Continuity Denials (`WhyContinuityDeny`)
Continuity validators never raise on business-rule refusal; they return `ContinuityDecision(status=ContinuityStatus.REJECTED, reason=...)`:
- `run_ended` — run has ended; continuity trays are frozen.
- `contradiction` — declaration conflicts with an already-established fact for `(subject_id, key)`.
- `fact_not_found` — transition targets an undeclared `(subject_id, key)`.
- `from_value_mismatch` — transition's `from_value` does not match the current stored value.
- `scope_downgrade` — attempt to downgrade a `run`-scoped fact to `scene`.
- `invalid_fact` — blank/whitespace-only identifier, value, or context.
