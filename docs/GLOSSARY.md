# Corrosive Engine — Glossary

| Term | Definition |
|------|------------|
| **ENGINE** | The deterministic Python simulation core (`alpha001.ENGINE.deterministic`). Sole authority over state, rules, progression, continuity validation, and time. |
| **LORE** | Setting-specific content, characters, prose, and module narratives. Strictly separated from ENGINE code and ENGINE docs. |
| **Soft Engine** | Post-freeze layer (narrator + player-input interpreter) that reads `NarrationContext`, proposes `ActionProposal`s and continuity updates, and never mutates ENGINE state directly. |
| **Golden Loop** | The authoritative turn cycle: Soft proposes → `GameMaster` validates → `Module` triggers emit `Flag`s → `Playthrough` proposes `Effect`s → `GameMaster` vetoes/commits `WorldChange`s → frozen `NarrationContext` is returned. |
| **Six Motors** | Conceptual architecture of Corrosive Engine: **World**, **Game Master**, **Playthrough**, **Cast**, **Player**, and **Narrator** (built post-freeze). |
| **Module** | A declarative JSON package (`Module`) defining initial rooms, doors, items, entities, clock, relations, conditions, effects, unlocks, triggers, and continuity trays. |
| **Room** | A spatial location identified by a unique non-empty `str` in `World.rooms`. |
| **Door** | A bidirectional connection (`Door`) linking two distinct rooms, with optional `locked` flag and `key_id`. |
| **Item** | A world object (`Item`) with `room: str \| None`, `species` (`object`, `furniture`, `wall`, `corpse`), and `hidden: bool`. |
| **Entity** | A placed character/actor (`Entity`) with `room: str`, `species` (`person`, `creature`, `furniture`, `corpse`), and `hidden: bool`. |
| **WorldOp / WorldChange** | The closed 7-operation vocabulary (`unlock_door`, `lock_door`, `add_inventory`, `remove_inventory`, `move_item`, `move_entity`, `reveal`) used by `GameMaster` to mutate `World` facts. |
| **Relation** | A declared semantic triple (`id`, `subject`, `predicate`, `object`) representing a potential milestone or fact in `Playthrough`. |
| **Flag** | A consolidated `Relation` instance created when a trigger fires during an applied action. |
| **Condition** | A gate linking an `Effect` to a `required_relation_id` that must have a consolidated `Flag`. |
| **Effect / EffectKind** | An author-declared consequence proposed when its `Condition` is met. `EffectKind` is `MODIFIER`, `ENDING`, `GAME_OVER`, or `None` (normal world-changing effect). |
| **Tick / GameClock / DayPhase** | `GameClock` tracks `day`, `hour`, `minute`, `second`. `Tick` represents an idempotent time advance (`WORLD` origin for elapsed time). `DayPhase` buckets time into `morning`, `afternoon`, `evening`, `night`. |
| **ModeContract / INTERACT** | The active verb contract governing allowed actions. Alpha 001 ships one mode: `INTERACT` (`move`, `search`, `talk`, `use`). |
| **WhyDeny** | The closed 5-value action refusal enum: `target_not_found`, `no_consent`, `locked`, `no_flag`, `run_ended`. |
| **RoomGlance** | The player's perception-filtered snapshot of the current room: visible exits (without lock/key internals), visible room items, and visible entities. |
| **NarrationContext** | The frozen read-only bundle handed to the Soft layer: `clock`, `phase`, `mode`, `status`, `warnings`, `glance`, and read-only `continuity`. |
| **Continuity Trays (`scene` / `run`)** | Plain JSON key-value trays holding established descriptive facts outside the per-turn Pydantic hot-path. `scene` facts clear on scene/context advance; `run` facts persist for the entire run and cannot be downgraded. |
| **PlayerPOV** | Pure epistemic projection (`build_player_pov`) of relations, introduced names, and visited rooms known to the player at a given tick, used by Soft-layer veto helpers. |
| **GameState / Snapshot** | `GameState` combines `world`, `playthrough`, `cast`, `mode`, `actions`, and `continuity`. `Snapshot` pairs `GameState` with its SHA-256 `state_id` fingerprint. |
| **Kernel** | A self-contained deterministic test suite runnable directly via `python3 -m <module>` with zero external test framework dependencies. |
