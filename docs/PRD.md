# Corrosive Engine — Alpha 001 PRD

> **Status:** Active North Star (`alpha001/docs/PRD.md`)
> **Target Milestone:** Deterministic Engine Freeze — **2026-12-30**
> **Scope:** Deterministic ENGINE only (Alpha 001). Soft Engine / Lore prose layer comes after freeze with a separate team and LLM.

---

## 1. Product Overview & Core Problem

**Corrosive Engine** is a deterministic narrative-game engine that separates authoritative game state, rules, progression, and time (**ENGINE**) from prose generation, setting, and player text interpretation (**Soft Engine / LORE**).

**The problem it solves:** LLMs cannot be trusted as the source of truth for a game world. Across long sessions they hallucinate items, forget state changes, break causality, drift on time, and silently overwrite facts—both hard mechanics (inventory, locks, room) and Lore-level descriptive details that cannot be soft-treated (attire or item attributes, an NPC's position/stance in a room, a wound's site/flank, weapon caliber, or any established descriptive detail). Corrosive Engine makes a deterministic Python core the sole authority over world state and rules, paired with structured JSON continuity trays so any Soft Engine team and any LLM can build narrative experiences on top without losing cohesion.

---

## 2. Target Users (Consumers of Alpha 001)

1. **Module Authors:** Designers and engineers who declare playable worlds (rooms, doors, items, entities, relations, triggers, effects, and initial continuity trays) in declarative **JSON Modules** validated against the Corrosive Module schema. Reference demo: `modules/heist/`.
2. **Soft Engine / Lore Team (Post-Dec 30):** An external team and LLM that:
   - **Reads** `NarrationContext` (including `RoomGlance`, active continuity JSON trays, warnings, clock, phase, and status).
   - **Proposes** structured `ActionProposal`s translated from player input, and may **propose** continuity declarations/transitions for `GameMaster` validation.
   - **Never touches** `World`, `Flags`, `Cast`, or `Mode` directly.

---

## 3. Core Architecture & Golden Loop

### Six Motors
Corrosive Engine is organized into six motors: **World**, **Game Master**, **Playthrough**, **Cast**, **Player**, and **Narrator**. Narrator is built last (post-freeze). Deterministic work follows the locked build order:

1. `World` & `persistence` *(done)*
2. `GameMaster` (`run_turn` / `play_step` / `INTERACT`) *(done)*
3. `Playthrough` (`Relation` → `Flag` → `Effect`) *(next)*
4. `Module` JSON schema, continuity trays & demo import *(in scope)*
5. All kernels green before additional Modes open.

### The Golden Loop
1. Player / Soft layer submits a structured `ActionProposal(verb, action_id, target_id, on_id)` (and, when needed, a continuity fact proposal).
2. `GameMaster` validates the proposal purely against current `World`, `Cast`, and the active `ModeContract` (`INTERACT`: `MOVE`, `SEARCH`, `TALK`, `USE`).
3. Validated actions are matched against Module `RelationTrigger`s (revalidated against live `World` room lists) to emit `Flag`s.
4. `Playthrough` evaluates `Relation`s and proposes `Effect`s.
5. `GameMaster` vetoes illegal changes via closed `WhyDeny` reasons, enables approved `Effect`s (`World.effect_released`), and commits changes atomically via `GameMaster.commit_approved_effect` → `WorldChange`.
6. Deterministic `GameState` (`World + Playthrough + Cast`) advances and produces a frozen `NarrationContext` + `RoomGlance` alongside the active continuity JSON trays for the Soft layer.

### Non-Negotiable Product Invariants
- **ENGINE vs LORE separation:** Zero setting names, characters, or prose rules inside ENGINE code or ENGINE docs.
- **LLM never writes World, Cast, or Flags:** The Soft layer only proposes; `GameMaster` is the sole validator and committer.
- **Determinism:** Same initial `GameState` + same sequence of structured actions, continuity proposals, and elapsed ticks → identical resulting `GameState` and `NarrationContext`.
- **Clock Lock:** Player actions are **not** Ticks and never advance the clock. Time advances only via the continuous `WORLD` clock (`apply_elapsed`, `Tick.amount >= 1`, `DEFAULT_TIME_SCALE = 18`). `World` never reads the system wall clock.
- **Descriptive Continuity (Hard-Anchored Lore Trays):** Established descriptive facts on a room, item, entity, or Cast member—Lore in content, but **never soft-treated**—live in structured **JSON continuity trays** with an explicit durability scope (`context`/`scene`-scoped for facts that hold constant within a scene and may shift when time/context advances, or `run`-scoped for persistent facts such as injuries, item attributes, or permanent traits). They are served read-only alongside `RoomGlance` / `NarrationContext` and validated/updated by `GameMaster` only when declared or transitioned, keeping the strict Pydantic hot-path lean while preventing silent retcons or contradictory re-narration.
- **Strict Core Models:** Core ENGINE models remain frozen Pydantic (`strict`, `extra="forbid"`).

---

## 4. MVP Scope — Alpha 001 Deterministic Freeze (by 2026-12-30)

### 4.1 Already Built & Verified (15 Kernels Green)
- **World & Persistence:** Rooms, doors, items and entities with `species` (`OBJECT`, `FURNITURE`, `WALL`, `CORPSE`, `PERSON`, `CREATURE`) and `hidden` visibility; closed `WorldOp` (including `REVEAL`); `WorldChange` mutations; `effect_released` underpinning `applied_effects`; `GameClock` and idempotent `Tick`; `GameState` snapshots.
- **GameMaster & INTERACT Mode:** Verb set `MOVE`, `SEARCH` (target required; `wall`/`walls` alias always valid), `TALK`, `USE` (room item, held item, or held item + `on_id` restricted to `self`, door, `PERSON`, or `CREATURE`); closed 5-value `WhyDeny`; pure validation before Module matching; trigger revalidation against live World.
- **Perception Boundary:** `RoomGlance` exposes visible exits, items, and entities only (omits `hidden` items/entities, locks, keys, and internal effect ids). `NarrationContext` packages `clock`, `phase`, `mode`, `status`, `warnings`, and `glance`.
- **Reference Demo (`modules/heist/`):** End-to-end deterministic replay exercising all four verbs, hidden reveal, and run completion.

### 4.2 Remaining Work to Reach Freeze
- **Playthrough Completion:** Close `Relation` → `Flag` → `Effect` execution; harden `Effect.kind` (prevent silent typos), resolve `time_affects` / unused `Relation.unlocked_by` fields, and define `ENDING` + `changes` behavior.
- **Continuity JSON Trays & Validator (`World` / `Cast` / `GameMaster`):** Define the lore-free JSON tray contract and `GameMaster` declaration/transition validator supporting `context`-scoped and `run`-scoped descriptive facts, served alongside `RoomGlance` / `NarrationContext` without bloating the Pydantic per-turn hot-path.
- **JSON Modules & Schemas:** Deliver declarative JSON Module loading and schema validation (`module.schema.json` + `snapshot.schema.json` updated with `effect_released`, `on_id`, `REVEAL`, and continuity tray references), proven by importing `heist` from JSON with identical replay results.
- **ENGINE ↔ Soft Handoff Contract:** Publish vendor-neutral documentation for the Soft team (`ENGINE_CONTRACT`, `SOFT_INTEGRATION`, `MODULE_AUTHORING`, `GLOSSARY`, `INVARIANTS`, `RUNNING` / reproducible environment), and confirm whether `build_player_pov` and narration vetoes (`do_not_narrate` / `veto_*`) are wired directly into the turn output before freeze.

---

## 5. Out of Scope (Do NOT Build Before 2026-12-30)

- **Soft Engine / Narrator / LLM integration:** No LLM API calls, no model-specific prompts or servers, no prose generation, no natural-language parser turning free text into `ActionProposal`.
- **Lore & Setting Content:** No narrative modules beyond the neutral `heist` test fixture; no setting-specific terms in ENGINE docs.
- **Additional Modes:** No Modes beyond `INTERACT`.
- **Deferred World/Crawler Mechanics:** Hidden doors in `RoomGlance`, doorless player-relocation `WorldOp`, `WORLD`-clock stay-pressure conditions, and Module-declared inventory capacity (all explicitly deferred to post-Alpha passes).
- **Legacy Save Migration:** No backfill or backward compatibility for pre-`effect_released` Alpha snapshots.
- **UI / Frontend / Network Layer:** Headless Python engine and local verification kernels only.

---

## 6. Definition of Done (2026-12-30 Freeze)

1. **Green Kernels:** All deterministic engine kernels, `test_imports`, and `modules/heist` replay (loaded from JSON) pass via a single documented command in a reproducible Python 3.13 + pinned Pydantic environment.
2. **Frozen API:** Public ENGINE models, verbs, `WhyDeny`, `NarrationContext` (with continuity JSON trays), JSON Module schema, and `GameState` snapshot contract are frozen and version-tagged locally.
3. **Clean Separation:** Zero lore terms and zero vendor-specific LLM references in ENGINE code or handoff docs.
4. **Cold Handoff Test:** An external engineer or fresh LLM with zero prior conversation context can run the kernels, understand the ENGINE↔Soft contract, and author a minimal valid JSON Module using only the repository documentation.
