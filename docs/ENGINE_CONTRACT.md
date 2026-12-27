# Corrosive Engine — Alpha 001 API Contract

> **Status:** Frozen for Alpha 001 (Deterministic ENGINE)
> **Package root:** `alpha001.ENGINE.deterministic`
> **Runtime:** Python 3.13.5, `pydantic==2.14.4`

This document defines the frozen public API surface of **Corrosive Engine Alpha 001**. All core models use Pydantic v2 with `ConfigDict(frozen=True, extra="forbid", strict=True)`.

---

## 1. Package Re-Exports (`alpha001.ENGINE.deterministic`)

The package `__init__.py` re-exports the primary entry points and models listed below. Additional supporting types (`Door`, `ItemSpecies`, `EntitySpecies`, `DayPhase`, `TickOrigin`, `Verb`, `TargetKind`, `WhyDeny`, `ActionDenied`, `GameMode`, `ActionProposal`, `TurnResult`, `RoomGlance`, `Exit`, `NarrationContext`, `PlayerWarning`, `WhyWarn`, `SaveSlot`, `ActionRecord`, `Snapshot`, `SaveError`, `WhySaveFail`, `RunEnd`, `EffectKind`) are imported from their respective deterministic submodules noted in Sections 2–5.

---

## 2. Core Data Models

### 2.1 World, Spatial Layout & Clock (`ENGINE.deterministic.World`, `door.py`)

| Symbol | Module | Key Fields / Values |
|--------|--------|---------------------|
| `GameClock` | `World` | `day: int (>=1)`, `hour: int (0..23)`, `minute: int (0..59)`, `second: int (0..59, default 0)` |
| `DayPhase` | `World` | Enum: `morning` (06:00–11:59), `afternoon` (12:00–17:59), `evening` (18:00–23:59), `night` (00:00–05:59) |
| `TickOrigin` | `World` | Enum: `action`, `world` |
| `Tick` | `World` | `tick_id: str`, `origin: TickOrigin`, `amount: int (>=1)` |
| `TickStatus` | `World` | Enum: `applied`, `duplicate`, `conflict` |
| `TickApplication` | `World` | `status: TickStatus`, `world: World` |
| `Door` | `door` | `id: str`, `locked: bool = False`, `key_id: str \| None = None`, `rooms: tuple[str, str]` (no self-link) |
| `ItemSpecies` | `World` | Enum: `object`, `furniture`, `wall`, `corpse` |
| `Item` | `World` | `id: str`, `room: str \| None = None`, `species: ItemSpecies = OBJECT`, `hidden: bool = False` |
| `EntitySpecies` | `World` | Enum: `person`, `creature`, `furniture`, `corpse` |
| `Entity` | `World` | `id: str`, `room: str`, `species: EntitySpecies = PERSON`, `hidden: bool = False` |
| `WorldOp` | `World` | Enum: `unlock_door`, `lock_door`, `add_inventory`, `remove_inventory`, `move_item`, `move_entity`, `reveal` |
| `WorldChange` | `World` | `op: WorldOp`, `target_id: str`, `room: str \| None = None` (`room` required iff `op` is `move_item` or `move_entity`) |
| `World` | `World` | `clock: GameClock`, `time_scale: int = 18`, `applied_ticks: tuple[Tick, ...]`, `effect_released: tuple[str, ...]`, `applied_effects: tuple[str, ...]`, `run_end: Literal["ENDING", "GAME_OVER"] \| None`, `rooms: tuple[str, ...]` (string room IDs), `doors: tuple[Door, ...]`, `player_room: str`, `items: tuple[Item, ...]`, `inventory: tuple[str, ...]`, `entities: tuple[Entity, ...]` |

Constants in `World`: `DEFAULT_TIME_SCALE = 18`, `PLAYER_SELF_ID = "self"`, `WALL_TARGET_IDS = frozenset({"wall", "walls"})`, `ROOM_OPS = frozenset({WorldOp.MOVE_ITEM, WorldOp.MOVE_ENTITY})`.

### 2.2 Playthrough & Progression (`ENGINE.deterministic.Playthrough`)

| Symbol | Key Fields / Values |
|--------|---------------------|
| `Relation` | `id: str`, `subject: str`, `predicate: str`, `object: str` |
| `Flag` | `id: str`, `source_action_id: str`, `relation_id: str`, `consolidated_at_tick: int \| None = None` |
| `Modifier` | `id: str`, `character_id: str`, `source_flag_id: str` |
| `ModifierDeclaration` | `relation_id: str`, `modifier_id: str`, `character_id: str` |
| `TemporalMarker` | `valid_from: int \| None = None`, `valid_until: int \| None = None`, `tag: str \| None = None` (`"permanent"`, `"irrelevant"`, or `None`) |
| `POVItem` | `key: str`, `kind: str` (`"relation"`, `"name"`, `"room"`), `marker: TemporalMarker` |
| `PlayerPOV` | `items: tuple[POVItem, ...] = ()` |
| `TimeAffect` | `source: str`, `target: str`, `operation: str` (`"shorten"`, `"extend"`, `"set_permanent"`, `"set_irrelevant"`), `value: int \| None = None` |
| `Condition` | `id: str`, `required_relation_id: str` |
| `Unlock` | `id: str`, `relation_ids: tuple[str, ...]`, `mode: "AND" \| "OR"` |
| `EffectKind` | Enum: `MODIFIER`, `ENDING`, `GAME_OVER` (`None` on `Effect.kind` means normal Effect) |
| `Effect` | `id: str`, `required_relation_id: str`, `payload: str`, `kind: EffectKind \| None = None`, `changes: tuple[WorldChange, ...] = ()` |
| `EffectProposal` | `effect_id: str`, `required_relation_id: str`, `payload: str`, `kind: EffectKind \| None = None`, `changes: tuple[WorldChange, ...] = ()` |
| `EffectDecision` | `proposal: EffectProposal`, `approved: bool`, `reason: str`, `do_not_narrate: bool = False` |
| `RunEndResult` | `kind: Literal[EffectKind.ENDING, EffectKind.GAME_OVER]`, `effect_id: str` |
| `Playthrough` | `relations`, `flags`, `modifiers`, `permanent_unlocks`, `applied_modifiers` (all tuples) |

### 2.3 Cast, Persistence & Module (`Cast.py`, `persistence.py`, `Module.py`)

| Symbol | Module | Key Fields |
|--------|--------|------------|
| `Cast` | `Cast` | `notified_effects: tuple[str, ...] = ()` |
| `SaveSlot` | `persistence` | `player_id: str`, `playthrough_id: str` (both must match `^[A-Za-z0-9-]+$`; underscores are rejected) |
| `ActionRecord` | `persistence` | `action_id: str`, `verb: Verb`, `target_id: str \| None = None`, `on_id: str \| None = None` |
| `GameState` | `persistence` | `world: World`, `playthrough: Playthrough`, `cast: Cast`, `mode: str = "interact"`, `actions: tuple[ActionRecord, ...]`, `continuity: ContinuityTrays` |
| `Snapshot` | `persistence` | `state_id: str` (SHA-256 fingerprint), `state: GameState` |
| `RelationTrigger` | `Module` | `relation_id: str`, `verb: Verb`, `room`, `door_id`, `target_id`, `on_id`, `requires_item`, `requires_relation_id` (all optional `str \| None`) |
| `Module` | `Module` | `id`, `title`, `clock`, `time_scale`, `rooms`, `doors`, `player_room`, `items`, `inventory`, `entities`, `relations`, `conditions`, `effects`, `unlocks`, `modifier_declarations`, `triggers`, `continuity` |

### 2.4 Actions, Denials, Continuity & Read Views (`verbs.py`, `deny.py`, `continuity.py`, `glance.py`, `warn.py`, `context.py`, `GameMaster.py`)

| Symbol | Module | Key Fields / Values |
|--------|--------|---------------------|
| `Verb` | `verbs` | Enum: `move`, `search`, `talk`, `use` |
| `TargetKind` | `verbs` | Enum: `door`, `item_in_room`, `item_held`, `item_room_or_held`, `entity`, `search_target`, `use_on` |
| `WhyDeny` | `deny` | Enum: `target_not_found`, `no_consent`, `locked`, `no_flag`, `run_ended` |
| `ActionDenied` | `deny` | Exception carrying `why: WhyDeny` |
| `GameMode` | `GameMaster` | Enum: `interact` |
| `ActionProposal` | `GameMaster` | `verb: Verb`, `action_id: str`, `target_id: str \| None = None`, `on_id: str \| None = None` |
| `StepResult` | `GameMaster` | `status: TickStatus`, `state: GameState`, `warnings: tuple[PlayerWarning, ...]`, `new_flags: tuple[str, ...]`, `decisions: tuple[EffectDecision, ...]`, `run_end: RunEndResult \| None` |
| `ContinuityScope` | `continuity` | Enum: `scene`, `run` |
| `ContinuityStatus` | `continuity` | Enum: `applied`, `unchanged`, `rejected` |
| `WhyContinuityDeny` | `continuity` | Enum: `run_ended`, `contradiction`, `fact_not_found`, `from_value_mismatch`, `scope_downgrade`, `invalid_fact` |
| `ContinuityDeclaration` | `continuity` | `subject_id: str`, `key: str`, `value: str`, `scope: ContinuityScope = SCENE`, `context: str \| None = None` |
| `ContinuityTransition` | `continuity` | `subject_id: str`, `key: str`, `from_value: str`, `to_value: str`, `scope: ContinuityScope \| None = None`, `context: str \| None = None`, `reason: str \| None = None` |
| `ContinuityDecision` | `continuity` | `status: ContinuityStatus`, `reason: WhyContinuityDeny \| None`, `subject_id: str \| None`, `key: str \| None`, `detail: str = ""` |
| `ContinuityResult` | `GameMaster` | `state: GameState`, `decision: ContinuityDecision` |
| `Exit` | `glance` | `door_id: str`, `leads_to: str` |
| `RoomGlance` | `glance` | `room_id: str`, `exits: tuple[Exit, ...]`, `clock: GameClock`, `items: tuple[str, ...]`, `entities: tuple[str, ...]` |
| `WhyWarn` | `warn` | Enum: `phase_changed` |
| `PlayerWarning` | `warn` | `why: WhyWarn`, `detail: str = ""` |
| `NarrationContext` | `context` | `clock: GameClock`, `phase: DayPhase`, `mode: GameMode`, `status: TickStatus`, `warnings: tuple[PlayerWarning, ...]`, `glance: RoomGlance`, `continuity: ReadOnlyContinuityTrays` (alias `ReadOnlyTrays`) |

---

## 3. Primary Entry Points

### Module Loading & Bootstrap (`ENGINE.deterministic.Module`)
- `load_module_json(raw: str | bytes) -> Module` — strict JSON parser (rejects UTF-8 BOM, duplicate keys, `NaN`/`Infinity`, unknown fields, broken cross-refs, invalid continuity trays).
- `load_module_file(path: str | Path) -> Module` — reads UTF-8 file and delegates to `load_module_json`.
- `dump_module_json(module: Module, *, indent: int = 2) -> str` — canonical deterministic JSON (sorted keys, UTF-8, trailing newline).
- `bootstrap(module: Module) -> GameState` — pure conversion from validated `Module` to initial `GameState`.

### Persistence (`ENGINE.deterministic.persistence`)
- `new_game(slot: SaveSlot, world: World, data_dir: Path, playthrough: Playthrough | None = None, cast: Cast | None = None, mode: str = "interact", continuity: ContinuityTrays | None = None) -> World` — initializes snapshot + log files for a new slot.
- `load_state(slot: SaveSlot, data_dir: Path) -> GameState` — loads and verifies SHA-256 snapshot integrity, continuity tray structure, and replays any un-snapshotted world ticks from the log.
- `record_state(slot: SaveSlot, state: GameState, data_dir: Path) -> GameState` — atomically writes a fingerprinted `Snapshot` for `slot`.
- `write_snapshot(state: GameState, path: Path) -> None` / `read_snapshot(path: Path) -> GameState` — low-level atomic snapshot I/O.
- `state_fingerprint(state: GameState) -> str` — deterministic SHA-256 hex digest of canonical `GameState`.

### Gameplay & Clock Execution (`ENGINE.deterministic.GameMaster`)
- `play_step(slot: SaveSlot, state: GameState, module: Module, proposal: ActionProposal, data_dir: Path) -> StepResult` — full deterministic action turn: validates `proposal`, applies `MOVE` via `cross_door` (no clock tick), evaluates matching `RelationTrigger`s (re-checked against live `World`), consolidates `Flag`s, proposes/validates/vetoes/commits `Effect`s, applies `Modifier`s, evaluates `run_end`, concretizes `Unlock`s, and persists updated `GameState`. Raises `ActionDenied` on denied actions.
- `apply_elapsed(world: World, real_seconds: int, tick_id: str) -> TickApplication` — pure `WORLD` clock advance (`real_seconds * world.time_scale` game seconds).
- `record_elapsed(slot: SaveSlot, world: World, real_seconds: int, tick_id: str, data_dir: Path) -> TickApplication` — applies and persists a `WORLD` tick.
- `build_context(before: GameClock, application: TickApplication, state: GameState) -> NarrationContext` (`ENGINE.deterministic.context`) — assembles the read-only narration payload including `RoomGlance` and perception-filtered `continuity`.

### Continuity Trays (`ENGINE.deterministic.GameMaster`, `continuity.py`)
- Pure validators:
  - `apply_continuity_declaration(state: GameState, proposal: ContinuityDeclaration) -> ContinuityResult`
  - `apply_continuity_transition(state: GameState, proposal: ContinuityTransition) -> ContinuityResult`
  - `apply_scene_advance(state: GameState, context: str | None = None, subject_ids: tuple[str, ...] | None = None) -> ContinuityResult`
- Persisted wrappers (write snapshot on `ContinuityStatus.APPLIED`):
  - `record_continuity_declaration(slot, state, proposal, data_dir) -> ContinuityResult`
  - `record_continuity_transition(slot, state, proposal, data_dir) -> ContinuityResult`
  - `record_scene_advance(slot, state, data_dir, context=None, subject_ids=None) -> ContinuityResult`
- Read-only perception filter: `visible_continuity_trays(world: World, trays: ContinuityTrays) -> ReadOnlyContinuityTrays`.

---

## 4. Alpha 001 Freeze Decision: POV & Narration-Veto Helpers

The following POV reconstruction, narration-suppression, and narrator-veto helpers are **intentionally frozen as first-class exported Soft-layer helpers** rather than bundled into `StepResult`:

- `build_player_pov(playthrough, current_tick, time_affects=()) -> PlayerPOV` (re-exported in `alpha001.ENGINE.deterministic`)
- `is_known(playthrough, relation_id, pov) -> bool` (re-exported in `alpha001.ENGINE.deterministic`)
- `annotate_unknown(decision, playthrough, pov) -> EffectDecision` (sets `do_not_narrate=True`; re-exported in `alpha001.ENGINE.deterministic`)
- `annotate_defined_else(decision, playthrough, pov, defined_effect_ids) -> EffectDecision` (sets `do_not_narrate=True`; re-exported in `alpha001.ENGINE.deterministic`)
- `annotate_behind_shield(decision, playthrough, pov, behind_shield_ids) -> EffectDecision` (sets `do_not_narrate=True`; re-exported in `alpha001.ENGINE.deterministic`)
- `veto_unknown_name(pov, name) -> bool` (re-exported in `alpha001.ENGINE.deterministic`)
- `veto_unvisited_room(pov, room_id) -> bool` (re-exported in `alpha001.ENGINE.deterministic`)
- `veto_treat_as_permanent(pov, item_key) -> bool` (re-exported in `alpha001.ENGINE.deterministic`)
- `veto_gross_causality(pov, known_relation_id, claimed_before) -> bool` (re-exported in `alpha001.ENGINE.deterministic`)

**Rationale:** Keeping `StepResult` free of narrator-specific POV inputs (`current_tick`, `time_affects`, `defined_effect_ids`, `behind_shield_ids`) preserves a lean, deterministic core hot-path while giving the post-freeze Soft Engine direct, pure, side-effect-free access to every POV filter and narration veto.

---

## 5. JSON Schemas

Draft 2020-12 JSON Schemas generated from the live Pydantic models are published alongside this contract:
- `docs/module.schema.json` — validates declarative JSON Modules (`Module`).
- `docs/snapshot.schema.json` — validates persisted run snapshots (`Snapshot` / `GameState`).
