from __future__ import annotations

import json
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .World import GameClock, World, Item, Entity, EntitySpecies, WorldChange, WorldOp, compose_world, make_game_clock, DEFAULT_TIME_SCALE, PLAYER_SELF_ID, WALL_TARGET_IDS
from .door import Door
from .verbs import Verb, TargetKind
from .Playthrough import (
    Relation,
    Condition,
    Effect,
    Unlock,
    ModifierDeclaration,
    Playthrough,
    EffectKind,
    SPECIAL_END_KINDS,
)
from .Cast import Cast
from .continuity import ContinuityTrays, canonicalize_trays, validate_trays
from .persistence import GameState


# RelationTrigger: author declares which structured action satisfies a Relation.
# Deterministic stand-in for the GameMaster plausibility verdict (no LLM in this stage).
# All given fields must hold after the turn was applied.
class RelationTrigger(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    relation_id: str = Field(..., min_length=1)
    verb: Verb
    room: str | None = None  # player_room after the turn
    door_id: str | None = None  # door used (MOVE)
    target_id: str | None = None  # ActionProposal.target_id; kind must fit the verb's TargetKind (INTERACT contract)
    on_id: str | None = None  # ActionProposal.on_id (USE only): self, a door, or a PERSON/CREATURE entity
    requires_item: str | None = None  # item held in inventory
    requires_relation_id: str | None = None  # Relation already consolidated (gate)


# Module: declarative package from the Lore pole. The engine defines these shapes;
# a game provides the content. Positions are declared by the author (no reshuffle).
class Module(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    clock: GameClock
    time_scale: int = Field(default=DEFAULT_TIME_SCALE, ge=1)
    rooms: tuple[str, ...] = Field(..., min_length=1)
    doors: tuple[Door, ...] = ()
    player_room: str = Field(..., min_length=1)
    items: tuple[Item, ...] = ()
    inventory: tuple[str, ...] = ()
    entities: tuple[Entity, ...] = ()
    relations: tuple[Relation, ...] = ()
    conditions: tuple[Condition, ...] = ()
    effects: tuple[Effect, ...] = ()
    unlocks: tuple[Unlock, ...] = ()
    modifier_declarations: tuple[ModifierDeclaration, ...] = ()
    triggers: tuple[RelationTrigger, ...] = ()
    continuity: ContinuityTrays = Field(default_factory=dict)

    @model_validator(mode="after")
    def _cross_refs(self) -> Module:
        world = initial_world(self)  # World coherence: rooms, doors, items, entities
        rel_ids = [r.id for r in self.relations]
        if len(set(rel_ids)) != len(rel_ids):
            raise ValueError("duplicate relation id")
        known = set(rel_ids)

        def need(rid: str | None, where: str) -> None:
            if rid is not None and rid not in known:
                raise ValueError(f"{where} names unknown relation {rid}")

        for c in self.conditions:
            need(c.required_relation_id, f"condition {c.id}")
        effect_ids = [e.id for e in self.effects]
        if len(set(effect_ids)) != len(effect_ids):
            raise ValueError("duplicate effect id")
        conditioned = {c.required_relation_id for c in self.conditions}
        end_relations: set[str] = set()
        for e in self.effects:
            need(e.required_relation_id, f"effect {e.id}")
            if (e.kind is None or e.kind is EffectKind.MODIFIER) and e.required_relation_id not in conditioned:
                raise ValueError(f"effect {e.id} has no matching condition for relation {e.required_relation_id}")
            if e.kind in (*SPECIAL_END_KINDS, EffectKind.MODIFIER) and e.changes:
                raise ValueError(f"effect {e.id}: {e.kind.value} cannot declare changes")
            if e.kind in SPECIAL_END_KINDS:
                if e.required_relation_id in end_relations:
                    raise ValueError(f"relation {e.required_relation_id} has more than one end effect")
                end_relations.add(e.required_relation_id)
            for change in e.changes:
                if not _change_target_exists(world, change):
                    raise ValueError(f"effect {e.id}: {change.op.value} names unknown target {change.target_id}")
        for u in self.unlocks:
            for rid in u.relation_ids:
                need(rid, f"unlock {u.id}")
        for d in self.modifier_declarations:
            need(d.relation_id, f"modifier {d.modifier_id}")
        for t in self.triggers:
            need(t.relation_id, "trigger")
            need(t.requires_relation_id, "trigger gate")
            if t.room is not None and t.room not in self.rooms:
                raise ValueError(f"trigger for {t.relation_id} names unknown room {t.room}")
            if t.door_id is not None and not any(d.id == t.door_id for d in self.doors):
                raise ValueError(f"trigger for {t.relation_id} names unknown door {t.door_id}")
            if t.requires_item is not None and not any(i.id == t.requires_item for i in self.items):
                raise ValueError(f"trigger for {t.relation_id} names unknown item {t.requires_item}")
            if t.target_id is not None and not _target_fits(self, t.verb, t.target_id):
                raise ValueError(f"trigger for {t.relation_id}: {t.verb.value} cannot target {t.target_id}")
            if t.on_id is not None and not _on_fits(self, t.verb, t.on_id):
                raise ValueError(f"trigger for {t.relation_id}: {t.verb.value} cannot be used on {t.on_id}")
        validate_trays(self.continuity)
        return self


def _target_fits(module: Module, verb: Verb, target_id: str) -> bool:
    """A declared trigger target must name a known fact matching the verb's TargetKind."""
    from .GameMaster import target_kind  # lazy: GameMaster imports Module (circular at import time)
    kind = target_kind(verb)
    doors = {d.id for d in module.doors}
    items = {i.id for i in module.items}
    entities = {e.id for e in module.entities}
    if kind is TargetKind.DOOR:
        return target_id in doors
    if kind is TargetKind.SEARCH_TARGET:
        return (target_id in module.rooms or target_id in WALL_TARGET_IDS or target_id in doors
                or target_id in items or target_id in entities)
    if kind is TargetKind.ENTITY:
        return target_id in entities
    if kind is TargetKind.ITEM_ROOM_OR_HELD:
        return target_id in items
    return False


def _on_fits(module: Module, verb: Verb, on_id: str) -> bool:
    """A declared trigger on_id: only for a verb with an on_id kind (USE): self, a module door, or an entity
    whose species is PERSON or CREATURE (FURNITURE / CORPSE rejected). A hidden PERSON/CREATURE is declarable;
    the play-time World decides."""
    from .GameMaster import on_kind  # lazy: circular at import time
    if on_kind(verb) is not TargetKind.USE_ON:
        return False
    return (on_id == PLAYER_SELF_ID or any(d.id == on_id for d in module.doors)
            or any(e.id == on_id and e.species in (EntitySpecies.PERSON, EntitySpecies.CREATURE)
                   for e in module.entities))


def _change_target_exists(world: World, change: WorldChange) -> bool:
    if change.op in (WorldOp.UNLOCK_DOOR, WorldOp.LOCK_DOOR):
        ok = any(d.id == change.target_id for d in world.doors)
    elif change.op is WorldOp.MOVE_ENTITY:
        ok = any(e.id == change.target_id for e in world.entities)
    elif change.op is WorldOp.REVEAL:
        ok = any(i.id == change.target_id for i in world.items) or any(e.id == change.target_id for e in world.entities)
    else:
        ok = any(i.id == change.target_id for i in world.items)
    return ok and (change.room is None or change.room in world.rooms)


def initial_world(module: Module) -> World:
    return compose_world(
        module.clock, module.rooms, module.doors, module.player_room,
        items=module.items, inventory=module.inventory, entities=module.entities,
        time_scale=module.time_scale,
    )



def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key!r}")
        out[key] = value
    return out


def _reject_nonstandard_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant: {value}")


def load_module_json(raw: str | bytes) -> Module:
    """Parse and strictly validate a declarative JSON Module. Pure.

    Rejects UTF-8 BOM, duplicate object keys, non-standard JSON constants (NaN/Infinity),
    unknown fields (extra="forbid"), invalid cross-references, and invalid continuity trays.
    """
    if isinstance(raw, bytes):
        if raw.startswith(b"\xef\xbb\xbf"):
            raise ValueError("UTF-8 BOM is not allowed in module JSON")
        text = raw.decode("utf-8")
    elif isinstance(raw, str):
        if raw.startswith("\ufeff"):
            raise ValueError("UTF-8 BOM is not allowed in module JSON")
        text = raw
    else:
        raise TypeError("load_module_json expects str or bytes")
    json.loads(text, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_nonstandard_constant)
    return Module.model_validate_json(text)


def load_module_file(path: str | Path) -> Module:
    """Read a UTF-8 JSON Module file from disk and validate it."""
    return load_module_json(Path(path).read_bytes())


def dump_module_json(module: Module, *, indent: int = 2) -> str:
    """Serialize a Module to canonical deterministic JSON (sorted keys, UTF-8, trailing newline)."""
    payload = json.loads(module.model_dump_json())
    return json.dumps(payload, indent=indent, sort_keys=True, ensure_ascii=False) + "\n"


def bootstrap(module: Module) -> GameState:
    """Module declaration -> initial GameState ready for new_game. Pure."""
    return GameState(
        world=initial_world(module),
        playthrough=Playthrough(relations=module.relations),
        cast=Cast(),
        mode="interact",
        continuity=canonicalize_trays(module.continuity),
    )


def trigger_flag_id(relation_id: str) -> str:
    return f"flag:{relation_id}"


def matching_triggers(
    module: Module,
    verb: Verb,
    target_id: str | None,
    world: World,
    playthrough: Playthrough,
    on_id: str | None = None,
) -> tuple[RelationTrigger, ...]:
    """Pure. Triggers satisfied by an applied action, in declaration order.
    target_id is the ActionProposal target (the door id for MOVE). "wall" and "walls" are the same target.
    on_id is the ActionProposal on_id; it must equal trigger.on_id only when the trigger declares one."""
    hits: list[RelationTrigger] = []
    for t in module.triggers:
        if t.verb is not verb:
            continue
        if t.room is not None and world.player_room != t.room:
            continue
        if t.door_id is not None and target_id != t.door_id:
            continue
        if t.target_id is not None and target_id != t.target_id and not (
            t.target_id in WALL_TARGET_IDS and target_id in WALL_TARGET_IDS
        ):
            continue
        if t.on_id is not None and on_id != t.on_id:
            continue
        if t.requires_item is not None and t.requires_item not in world.inventory:
            continue
        if t.requires_relation_id is not None and not any(
            f.relation_id == t.requires_relation_id for f in playthrough.flags
        ):
            continue
        hits.append(t)
    return tuple(hits)


def run_module_kernel_tests() -> None:
    base = dict(
        id="m", title="Test", clock=make_game_clock(1, 9, 0),
        rooms=("a", "b"), doors=(Door(id="ab", rooms=("a", "b")),), player_room="a",
        items=(Item(id="key", room="b"),), entities=(Entity(id="npc", room="a"),),
        relations=(Relation(id="r1", subject="Jogador", predicate="VISITOU", object="b"),),
    )
    ok = Module(
        **base,
        conditions=(Condition(id="c1", required_relation_id="r1"),),
        effects=(Effect(id="e1", required_relation_id="r1", payload="take key",
                        changes=(WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key"),)),),
        triggers=(RelationTrigger(relation_id="r1", verb=Verb.MOVE, room="b"),),
    )
    state = bootstrap(ok)
    assert state.world.player_room == "a" and state.world.entities[0].room == "a"  # author decides start
    assert state.playthrough.relations == ok.relations and state.playthrough.flags == ()
    assert state.cast == Cast()
    assert bootstrap(ok) == state  # deterministic
    assert state.world.time_scale == DEFAULT_TIME_SCALE
    assert bootstrap(Module(**base, time_scale=60)).world.time_scale == 60

    # triggers: room + verb must match after the turn
    moved = state.world.model_copy(update={"player_room": "b"})
    assert matching_triggers(ok, Verb.MOVE, "ab", moved, state.playthrough) == ok.triggers
    assert matching_triggers(ok, Verb.TALK, None, moved, state.playthrough) == ()
    assert matching_triggers(ok, Verb.MOVE, "ab", state.world, state.playthrough) == ()
    assert state.mode == "interact"

    # target_id triggers: must match the action target; door_id still valid for MOVE
    talk = RelationTrigger(relation_id="r1", verb=Verb.TALK, target_id="npc")
    via_door = RelationTrigger(relation_id="r1", verb=Verb.MOVE, door_id="ab")
    tm = Module(**base, triggers=(talk, via_door))
    assert matching_triggers(tm, Verb.TALK, "npc", state.world, state.playthrough) == (talk,)
    assert matching_triggers(tm, Verb.TALK, "someone", state.world, state.playthrough) == ()
    assert matching_triggers(tm, Verb.MOVE, "ab", state.world, state.playthrough) == (via_door,)
    assert matching_triggers(tm, Verb.MOVE, "zz", state.world, state.playthrough) == ()
    for verb, target in ((Verb.MOVE, "ab"), (Verb.SEARCH, "a"), (Verb.SEARCH, "b"), (Verb.SEARCH, "ab"),
                         (Verb.SEARCH, "key"), (Verb.SEARCH, "npc"), (Verb.SEARCH, "wall"), (Verb.SEARCH, "walls"),
                         (Verb.USE, "key")):
        Module(**base, triggers=(RelationTrigger(relation_id="r1", verb=verb, target_id=target),))
    for on in ("self", "ab", "npc"):
        Module(**base, triggers=(RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="key", on_id=on),))
    # USE on_id entity: PERSON / CREATURE only (hidden ones stay declarable); FURNITURE / CORPSE rejected
    kinds = {**base, "entities": (Entity(id="npc", room="a"),
                                  Entity(id="rat", room="a", species=EntitySpecies.CREATURE),
                                  Entity(id="spy", room="a", hidden=True),
                                  Entity(id="bat", room="b", species=EntitySpecies.CREATURE, hidden=True),
                                  Entity(id="statue", room="a", species=EntitySpecies.FURNITURE),
                                  Entity(id="body", room="b", species=EntitySpecies.CORPSE))}
    for on in ("npc", "rat", "spy", "bat"):
        Module(**kinds, triggers=(RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="key", on_id=on),))
    for on in ("statue", "body"):
        try:
            Module(**kinds, triggers=(RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="key", on_id=on),))
            raise AssertionError(f"accepted USE on_id {on}")
        except ValidationError as error:
            assert f"cannot be used on {on}" in str(error)
    for target in ("statue", "body"):  # SEARCH unchanged: furniture / corpse entities stay SEARCH targets
        Module(**kinds, triggers=(RelationTrigger(relation_id="r1", verb=Verb.SEARCH, target_id=target),))

    # SEARCH wall/walls: either alias matches a wall trigger
    wall = RelationTrigger(relation_id="r1", verb=Verb.SEARCH, target_id="walls")
    wm = Module(**base, triggers=(wall,))
    for alias in ("wall", "walls"):
        assert matching_triggers(wm, Verb.SEARCH, alias, state.world, state.playthrough) == (wall,)
    assert matching_triggers(wm, Verb.SEARCH, "a", state.world, state.playthrough) == ()
    # on_id: a trigger that declares on_id needs the same on_id; one that does not, matches any on_id
    use_on = RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="key", on_id="npc")
    use_any = RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="key")
    um = Module(**base, triggers=(use_on, use_any))
    assert matching_triggers(um, Verb.USE, "key", state.world, state.playthrough, "npc") == (use_on, use_any)
    assert matching_triggers(um, Verb.USE, "key", state.world, state.playthrough, "self") == (use_any,)
    assert matching_triggers(um, Verb.USE, "key", state.world, state.playthrough) == (use_any,)

    # effects may REVEAL an item or entity
    hidden_base = {**base, "items": (Item(id="key", room="b", hidden=True),)}
    rv = Module(**hidden_base, conditions=(Condition(id="c1", required_relation_id="r1"),),
                effects=(Effect(id="e1", required_relation_id="r1", payload="found",
                                changes=(WorldChange(op=WorldOp.REVEAL, target_id="key"),
                                         WorldChange(op=WorldOp.REVEAL, target_id="npc"))),))
    assert bootstrap(rv).world.items[0].hidden is True

    # invalid modules are rejected
    for bad in (
        dict(conditions=(Condition(id="c", required_relation_id="ghost"),)),
        dict(effects=(Effect(id="e", required_relation_id="r1", payload="x",
                             changes=(WorldChange(op=WorldOp.UNLOCK_DOOR, target_id="nope"),)),)),
        dict(effects=(Effect(id="e", required_relation_id="r1", payload="x",
                             changes=(WorldChange(op=WorldOp.MOVE_ENTITY, target_id="npc", room="moon"),)),)),
        dict(unlocks=(Unlock(id="u", relation_ids=("ghost",), mode="AND"),)),
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.MOVE, room="moon"),)),
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.TALK, target_id="key"),)),   # item is not an entity
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.MOVE, target_id="npc"),)),   # entity is not a door
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="npc"),)),    # entity is not an item
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="ab"),)),     # door is not an item
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.SEARCH, target_id="ghost"),)),  # unknown search target
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="key", on_id="ghost"),)),  # unknown on_id
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.USE, target_id="key", on_id="key"),)),    # item is not USE_ON
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.TALK, target_id="npc", on_id="self"),)),  # on_id only for USE
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.SEARCH, target_id="wall", on_id="npc"),)),
        dict(effects=(Effect(id="e", required_relation_id="r1", payload="x",
                             changes=(WorldChange(op=WorldOp.REVEAL, target_id="ghost"),)),)),       # unknown REVEAL target
        dict(triggers=(RelationTrigger(relation_id="r1", verb=Verb.TALK, target_id="ghost"),)), # unknown id
        dict(player_room="moon"),
        dict(effects=(Effect(id="e", required_relation_id="r1", payload="x"),
                      Effect(id="e", required_relation_id="r1", payload="y"))),
        dict(time_scale=0),
        dict(time_scale="18"),
    ):
        try:
            Module(**{**base, **bad})
        except ValidationError:
            continue
        raise AssertionError(f"accepted bad module: {bad}")

    # --- Phase 1 closure (2026-12-19) ---
    from .Playthrough import EffectKind
    cond1 = (Condition(id="c1", required_relation_id="r1"),)
    change = (WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key"),)
    # Module.time_affects removed (B(1))
    assert "time_affects" not in Module.model_fields
    try:
        Module(**base, time_affects=())
        raise AssertionError("accepted Module.time_affects")
    except ValidationError:
        pass
    # valid: normal + MODIFIER with Condition; ENDING / GAME_OVER without Condition and without changes
    Module(**base, conditions=cond1, effects=(
        Effect(id="e1", required_relation_id="r1", payload="x", changes=change),
        Effect(id="em", required_relation_id="r1", payload="m:Jogador", kind=EffectKind.MODIFIER),
        Effect(id="ee", required_relation_id="r1", payload="end", kind=EffectKind.ENDING),
    ))
    Module(**base, effects=(Effect(id="eg", required_relation_id="r1", payload="over", kind=EffectKind.GAME_OVER),))
    for label, bad_effects in (
        ("(a) normal Effect without Condition", (Effect(id="e1", required_relation_id="r1", payload="x"),)),
        ("(a) MODIFIER Effect without Condition",
         (Effect(id="em", required_relation_id="r1", payload="m:Jogador", kind=EffectKind.MODIFIER),)),
        ("(b) ENDING with changes",
         (Effect(id="ee", required_relation_id="r1", payload="end", kind=EffectKind.ENDING, changes=change),)),
        ("(b) GAME_OVER with changes",
         (Effect(id="eg", required_relation_id="r1", payload="over", kind=EffectKind.GAME_OVER, changes=change),)),
        ("(c) MODIFIER with changes",
         (Effect(id="em", required_relation_id="r1", payload="m:Jogador", kind=EffectKind.MODIFIER, changes=change),)),
        ("(d) two end Effects on one Relation",
         (Effect(id="ee", required_relation_id="r1", payload="end", kind=EffectKind.ENDING),
          Effect(id="eg", required_relation_id="r1", payload="over", kind=EffectKind.GAME_OVER))),
        ("(d) two ENDING Effects on one Relation",
         (Effect(id="ee", required_relation_id="r1", payload="end", kind=EffectKind.ENDING),
          Effect(id="ee2", required_relation_id="r1", payload="end", kind=EffectKind.ENDING))),
    ):
        conds = () if label.startswith("(a)") else cond1  # (a): no Condition at all
        try:
            Module(**base, conditions=conds, effects=bad_effects)
            raise AssertionError(f"accepted {label}")
        except ValidationError:
            pass
    # (a) a Condition on another Relation does not cover the Effect
    two = {**base, "relations": (*base["relations"], Relation(id="r2", subject="Jogador", predicate="VISITOU", object="a"))}
    try:
        Module(**two, conditions=(Condition(id="c2", required_relation_id="r2"),),
               effects=(Effect(id="e1", required_relation_id="r1", payload="x"),))
        raise AssertionError("accepted (a) condition on another relation")
    except ValidationError:
        pass

    # --- Phase 3: declarative JSON Module loader / serializer ---
    rich = Module(
        **base,
        conditions=cond1,
        effects=(
            Effect(id="e1", required_relation_id="r1", payload="take key", changes=change),
            Effect(id="em", required_relation_id="r1", payload="m:Jogador", kind=EffectKind.MODIFIER),
            Effect(id="ee", required_relation_id="r1", payload="end", kind=EffectKind.ENDING),
        ),
        triggers=(RelationTrigger(relation_id="r1", verb=Verb.MOVE, room="b"),),
        continuity={
            "npc": {"attire": {"value": "grey coat", "scope": "scene", "context": "a"}},
            "a": {"lighting": {"value": "dim bulb", "scope": "run"}},
        },
    )
    dumped = dump_module_json(rich)
    assert load_module_json(dumped) == rich
    assert load_module_json(dumped.encode("utf-8")) == rich
    # canonical determinism: key order in input continuity does not alter canonical dump
    reordered = rich.model_copy(update={
        "continuity": {
            "a": {"lighting": {"scope": "run", "value": "dim bulb"}},
            "npc": {"attire": {"context": "a", "scope": "scene", "value": "grey coat"}},
        }
    })
    assert dump_module_json(reordered) == dumped
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "rich.module.json"
        p.write_text(dumped, encoding="utf-8")
        assert load_module_file(p) == rich
        assert load_module_file(str(p)) == rich

    # JSON rejection probes
    raw_obj = json.loads(dumped)
    for label, bad_raw in (
        ("malformed JSON", "{not json"),
        ("UTF-8 BOM str", "\ufeff" + dumped),
        ("UTF-8 BOM bytes", b"\xef\xbb\xbf" + dumped.encode("utf-8")),
        ("duplicate JSON key", '{"id":"m","id":"m2"}'),
        ("NaN constant", '{"id":"m","time_scale":NaN}'),
        ("extra top-level field", json.dumps({**raw_obj, "$schema": "https://example.invalid/schema"})),
        ("invalid cross-ref", json.dumps({**raw_obj, "player_room": "nowhere"})),
        ("invalid continuity scope", json.dumps({**raw_obj, "continuity": {"npc": {"attire": {"value": "coat", "scope": "forever"}}}})),
        ("invalid continuity extra key", json.dumps({**raw_obj, "continuity": {"npc": {"attire": {"value": "coat", "scope": "scene", "extra": "x"}}}})),
        ("invalid EffectKind", json.dumps({**raw_obj, "effects": [{"id": "e1", "required_relation_id": "r1", "payload": "x", "kind": "NOPE", "changes": []}]})),
        ("ENDING with changes", json.dumps({**raw_obj, "effects": [{"id": "ee", "required_relation_id": "r1", "payload": "end", "kind": "ENDING", "changes": [{"op": "add_inventory", "target_id": "key"}]}]})),
    ):
        try:
            load_module_json(bad_raw)
            raise AssertionError(f"load_module_json accepted {label}")
        except (ValueError, ValidationError):
            pass

    print("Module kernel OK")
    print("Module Phase 1 kernel OK")
    print("Module Phase 3 JSON kernel OK")


if __name__ == "__main__":
    run_module_kernel_tests()
