"""Heist demo module. Lore-pole content only: declarations of the engine's Module shapes."""
from alpha001.ENGINE.deterministic.World import Item, ItemSpecies, Entity, WorldChange, WorldOp, make_game_clock
from alpha001.ENGINE.deterministic.door import Door
from alpha001.ENGINE.deterministic.verbs import Verb
from alpha001.ENGINE.deterministic.Playthrough import (
    Relation, Condition, Effect, EffectKind, Unlock, ModifierDeclaration,
)
from alpha001.ENGINE.deterministic.Module import Module, RelationTrigger


def _rel(rid: str, predicate: str, obj: str) -> Relation:
    return Relation(id=rid, subject="Jogador", predicate=predicate, object=obj)


HEIST = Module(
    id="heist",
    title="Night at the jewellery",
    clock=make_game_clock(1, 22, 30),
    rooms=("street", "lobby", "office", "vault", "alley"),
    doors=(
        Door(id="front_door", rooms=("street", "lobby")),
        Door(id="office_door", rooms=("lobby", "office")),
        Door(id="vault_door", rooms=("lobby", "vault"), locked=True, key_id="vault_key"),
        Door(id="back_door", rooms=("lobby", "alley"), locked=True),  # the guard keeps it shut
    ),
    player_room="street",
    items=(
        Item(id="vault_key", room="office"),  # visible OBJECT
        Item(id="jewels", room="vault"),
        Item(id="lamp", room="lobby"),
        Item(id="desk", room="office", species=ItemSpecies.FURNITURE),
        Item(id="note", room="office", hidden=True),  # found by searching the desk
    ),
    entities=(Entity(id="guard", room="lobby"),),
    relations=(
        _rel("r_lobby", "VISITOU", "lobby"),
        _rel("r_distract", "DISTRAIU", "guard"),
        _rel("r_key", "ENCONTROU", "vault_key"),
        _rel("r_vault", "VISITOU", "vault"),
        _rel("r_jewels", "PEGOU", "jewels"),
        _rel("r_escape", "FUGIU", "alley"),
        _rel("r_lamp", "USOU", "lamp"),
        _rel("r_note", "ACHOU", "note"),
    ),
    conditions=(
        Condition(id="c_distract", required_relation_id="r_distract"),
        Condition(id="c_key", required_relation_id="r_key"),
        Condition(id="c_jewels", required_relation_id="r_jewels"),
        Condition(id="c_note", required_relation_id="r_note"),
    ),
    effects=(
        Effect(id="e_guard_leaves", required_relation_id="r_distract", payload="guard steps out; back door left open",
               changes=(WorldChange(op=WorldOp.MOVE_ENTITY, target_id="guard", room="street"),
                        WorldChange(op=WorldOp.UNLOCK_DOOR, target_id="back_door"))),
        Effect(id="e_take_key", required_relation_id="r_key", payload="vault key pocketed",
               changes=(WorldChange(op=WorldOp.ADD_INVENTORY, target_id="vault_key"),)),
        Effect(id="e_take_jewels", required_relation_id="r_jewels", payload="jewels in the bag",
               changes=(WorldChange(op=WorldOp.ADD_INVENTORY, target_id="jewels"),)),
        Effect(id="e_escape", required_relation_id="r_escape", payload="out through the alley", kind=EffectKind.ENDING),
        Effect(id="e_reveal_note", required_relation_id="r_note", payload="a note was tucked in the desk",
               changes=(WorldChange(op=WorldOp.REVEAL, target_id="note"),)),
    ),
    unlocks=(Unlock(id="u_clean_job", relation_ids=("r_distract", "r_jewels"), mode="AND"),),
    modifier_declarations=(ModifierDeclaration(relation_id="r_distract", modifier_id="suspicious", character_id="guard"),),
    triggers=(
        RelationTrigger(relation_id="r_lobby", verb=Verb.MOVE, room="lobby"),
        RelationTrigger(relation_id="r_distract", verb=Verb.TALK, room="lobby", target_id="guard", requires_relation_id="r_lobby"),
        RelationTrigger(relation_id="r_key", verb=Verb.SEARCH, room="office", target_id="office"),     # floor
        RelationTrigger(relation_id="r_key", verb=Verb.SEARCH, room="office", target_id="vault_key"),  # the item
        RelationTrigger(relation_id="r_vault", verb=Verb.MOVE, room="vault"),
        RelationTrigger(relation_id="r_jewels", verb=Verb.SEARCH, room="vault", target_id="vault"),    # floor
        RelationTrigger(relation_id="r_jewels", verb=Verb.SEARCH, room="vault", target_id="jewels"),   # the item
        RelationTrigger(relation_id="r_escape", verb=Verb.MOVE, room="alley", requires_item="jewels"),
        RelationTrigger(relation_id="r_lamp", verb=Verb.USE, room="lobby", target_id="lamp"),
        RelationTrigger(relation_id="r_note", verb=Verb.SEARCH, room="office", target_id="desk"),
    ),
)
