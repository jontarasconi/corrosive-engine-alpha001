# Corrosive Engine — JSON Module Authoring Guide

> **Schema:** `docs/module.schema.json` (Draft 2020-12)
> **Loader:** `load_module_json` / `load_module_file` (`alpha001.ENGINE.deterministic.Module`)
> **Reference Fixture:** `modules/heist/heist.module.json`

A Corrosive **Module** is a single self-contained UTF-8 JSON file declaring a playable world, its progression graph, its deterministic action triggers, and any initial continuity trays.

---

## 1. Strict JSON Parsing Rules

`load_module_json` and `load_module_file` enforce strict determinism on load:
- **No UTF-8 BOM** (`\ufeff`).
- **No duplicate keys** anywhere in any JSON object.
- **No non-standard JSON constants** (`NaN`, `Infinity`, `-Infinity`).
- **No unknown fields** (`extra="forbid"` on every model).
- **Strict types** (no string-to-int coercion; enums must match exact lowercase/uppercase values).

---

## 2. Top-Level `Module` Fields

| Field | Required | Type | Notes |
|-------|----------|------|-------|
| `id` | Yes | `string` (non-empty) | Unique module identifier |
| `title` | Yes | `string` (non-empty) | Display title |
| `clock` | Yes | `GameClock` | `{"day": int>=1, "hour": 0..23, "minute": 0..59, "second": 0..59}` |
| `time_scale` | No | `int >= 1` | Game seconds per real second (default `18`) |
| `rooms` | Yes | `string[]` (min 1) | Unique room IDs; `"self"` is reserved |
| `doors` | No | `Door[]` | Each links two distinct rooms in `rooms` |
| `player_room` | Yes | `string` | Must be in `rooms` |
| `items` | No | `Item[]` | `room` is a room ID or `null` (held/offstage); `species`: `object` / `furniture` / `wall` / `corpse`; `hidden`: `bool` |
| `inventory` | No | `string[]` | Item IDs initially held by the player (their `Item.room` must be `null`) |
| `entities` | No | `Entity[]` | `room` must be in `rooms`; `species`: `person` / `creature` / `furniture` / `corpse`; `hidden`: `bool` |
| `relations` | No | `Relation[]` | `{"id", "subject", "predicate", "object"}` — unique `id`s |
| `conditions` | No | `Condition[]` | `{"id", "required_relation_id"}` |
| `effects` | No | `Effect[]` | `{"id", "required_relation_id", "payload", "kind", "changes"}` |
| `unlocks` | No | `Unlock[]` | `{"id", "relation_ids", "mode": "AND" \| "OR"}` |
| `modifier_declarations` | No | `ModifierDeclaration[]` | `{"relation_id", "modifier_id", "character_id"}` |
| `triggers` | No | `RelationTrigger[]` | Maps applied `INTERACT` actions to `Relation` consolidation |
| `continuity` | No | `ContinuityTrays` | Initial `{subject_id: {key: {"value", "scope", "context"?}}}` |

---

## 3. Cross-Reference & Validation Rules (`_cross_refs`)

When a `Module` is validated, the engine enforces all of the following:
1. **World coherence:** No duplicate room/door/item/entity IDs; `"self"` cannot be used as an ID; every door links two distinct known rooms; `player_room` exists; every item's `room` (if not `null`) exists; every held item in `inventory` exists in `items` with `room: null`; every entity's `room` exists.
2. **Relation references:** Every `condition`, `effect`, `unlock`, `modifier_declaration`, and `trigger` (`relation_id` and `requires_relation_id`) must reference a declared `Relation.id`.
3. **`EffectKind` rules:**
   - `kind: null` (normal effect) or `kind: "MODIFIER"` **must** have a matching `Condition` with the same `required_relation_id`.
   - `kind: "ENDING"`, `kind: "GAME_OVER"`, and `kind: "MODIFIER"` **cannot** declare `changes` (must be `[]`).
   - A `Relation` can have **at most one** end-of-run effect (`ENDING` or `GAME_OVER`).
   - For `kind: "MODIFIER"`, `payload` must use `"<modifier_id>:<character_id>"`.
4. **`WorldChange` rules:**
   - `room` is **required** for `move_item` and `move_entity`, and **must be `null`** for `unlock_door`, `lock_door`, `add_inventory`, `remove_inventory`, and `reveal`.
   - Every `target_id` and `room` must exist in the declared World.
5. **`RelationTrigger` rules (`INTERACT` contract):**
   - `verb: "move"` — `target_id` (if set) must be a declared door ID; `door_id` must be a declared door ID; `on_id` must be `null`.
   - `verb: "search"` — `target_id` (if set) may be any room ID (floor), door ID, item ID (including `hidden: true`), entity ID, or `"wall"` / `"walls"` (aliases that match each other even with no `WALL` item declared); `on_id` must be `null`.
   - `verb: "talk"` — `target_id` (if set) must be a declared entity ID (at play time, hidden entities cannot be targeted); `on_id` must be `null`.
   - `verb: "use"` — `target_id` (if set) must be a declared item ID; `on_id` (if set) must be `"self"`, a declared door ID, or a declared `person`/`creature` entity ID (`furniture` and `corpse` are rejected).
6. **Hidden subjects & `reveal`:** Items or entities with `"hidden": true` are omitted from `RoomGlance` and `NarrationContext.continuity` until an approved `Effect` applies `{"op": "reveal", "target_id": "<id>", "room": null}`.
7. **Initial `continuity` trays:** Structure is `{ "<subject_id>": { "<fact_key>": { "value": "<non-empty>", "scope": "scene" | "run", "context"?: "<non-empty>" } } }`. Only keys `value`, `scope`, and optional `context` are allowed.

---

## 4. Minimal Valid JSON Module Example

Save the JSON below as `minimal_corridor.module.json` and load it with `load_module_file`:

```json
{
  "id": "minimal_corridor",
  "title": "Minimal Corridor",
  "clock": {
    "day": 1,
    "hour": 9,
    "minute": 0,
    "second": 0
  },
  "time_scale": 18,
  "rooms": ["hall", "courtyard"],
  "doors": [
    {
      "id": "side_door",
      "locked": true,
      "key_id": "brass_key",
      "rooms": ["hall", "courtyard"]
    }
  ],
  "player_room": "hall",
  "items": [
    {
      "id": "bench",
      "room": "hall",
      "species": "furniture",
      "hidden": false
    },
    {
      "id": "brass_key",
      "room": "hall",
      "species": "object",
      "hidden": true
    }
  ],
  "inventory": [],
  "entities": [
    {
      "id": "porter",
      "room": "hall",
      "species": "person",
      "hidden": false
    }
  ],
  "relations": [
    {
      "id": "r_find_key",
      "subject": "player",
      "predicate": "FOUND",
      "object": "brass_key"
    },
    {
      "id": "r_exit",
      "subject": "player",
      "predicate": "EXITED",
      "object": "courtyard"
    }
  ],
  "conditions": [
    {
      "id": "c_find_key",
      "required_relation_id": "r_find_key"
    }
  ],
  "effects": [
    {
      "id": "e_reveal_and_take_key",
      "required_relation_id": "r_find_key",
      "payload": "brass key found under bench",
      "kind": null,
      "changes": [
        {
          "op": "reveal",
          "target_id": "brass_key",
          "room": null
        },
        {
          "op": "add_inventory",
          "target_id": "brass_key",
          "room": null
        }
      ]
    },
    {
      "id": "e_escaped",
      "required_relation_id": "r_exit",
      "payload": "reached the courtyard",
      "kind": "ENDING",
      "changes": []
    }
  ],
  "unlocks": [
    {
      "id": "u_courtyard",
      "relation_ids": ["r_exit"],
      "mode": "AND"
    }
  ],
  "modifier_declarations": [],
  "triggers": [
    {
      "relation_id": "r_find_key",
      "verb": "search",
      "room": "hall",
      "door_id": null,
      "target_id": "bench",
      "on_id": null,
      "requires_item": null,
      "requires_relation_id": null
    },
    {
      "relation_id": "r_exit",
      "verb": "move",
      "room": "courtyard",
      "door_id": "side_door",
      "target_id": "side_door",
      "on_id": null,
      "requires_item": "brass_key",
      "requires_relation_id": "r_find_key"
    }
  ],
  "continuity": {
    "hall": {
      "lighting": {
        "value": "dim morning sun",
        "scope": "scene",
        "context": "hall"
      }
    },
    "porter": {
      "coat": {
        "value": "grey wool overcoat",
        "scope": "run"
      }
    }
  }
}
```

For a full multi-room fixture exercising all four `INTERACT` verbs, hidden items, `USE` + `on_id`, entity relocation, and replay parity, inspect `modules/heist/heist.module.json`.
