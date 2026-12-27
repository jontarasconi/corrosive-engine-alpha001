from __future__ import annotations
from pydantic import BaseModel, ConfigDict
from .World import GameClock, World, Item, Entity, WorldChange, WorldOp, apply_world_change, compose_world, make_game_clock
from .door import Door, other_side

## 1. Exit: class
class Exit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    door_id: str
    leads_to: str

## 2. RoomGlance: class
class RoomGlance(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    room_id: str
    exits: tuple[Exit, ...]
    clock: GameClock
    items: tuple[str, ...] = ()     # ids of visible items lying in the room (held and hidden items are not here)
    entities: tuple[str, ...] = ()  # ids of visible entities in the room (hidden ones are not here)

## 3. read_glance: world -> what the player sees in current room
def read_glance(world: World) -> RoomGlance:
    room = world.player_room
    exits = tuple(
        Exit(
            door_id=door.id,
            leads_to=other_side(door, room),
        )
        for door in world.doors
        if room in door.rooms
    )
    items = tuple(item.id for item in world.items if item.room == room and not item.hidden)
    entities = tuple(entity.id for entity in world.entities if entity.room == room and not entity.hidden)
    return RoomGlance(room_id=room, exits=exits, clock=world.clock, items=items, entities=entities)



## 4. Tests
def run_glance_kernel_tests() -> None:
    clock = make_game_clock(1, 9, 0)
    doors = (
        Door(id="cellar_door", rooms=("hall", "cellar"), locked=True, key_id="old key"),
        Door(id="garden_door", rooms=("garden", "hall")),
        Door(id="back_door", rooms=("cellar", "garden")),
    )
    world = compose_world(clock, rooms=("hall", "cellar", "garden"), doors=doors, player_room="hall")
    glance = read_glance(world)

    # 1. room and clock come from the world
    assert glance.room_id == "hall"
    assert glance.clock == clock

    # 2. only doors touching the room, leading to the other side
    assert glance.exits == (
        Exit(door_id="cellar_door", leads_to="cellar"),
        Exit(door_id="garden_door", leads_to="garden"),
    )

    # 3. the lock stays hidden
    assert "locked" not in Exit.model_fields
    assert "key_id" not in Exit.model_fields

    # 4. room with no doors has no exits
    lonely = compose_world(clock, rooms=("start",), doors=(), player_room="start")
    assert read_glance(lonely).exits == ()
    assert read_glance(lonely).items == () and read_glance(lonely).entities == ()

    # 5. items and entities of the current room only; held items are not in the room
    stocked = compose_world(clock, rooms=("hall", "cellar", "garden"), doors=doors, player_room="hall",
                            items=(Item(id="lamp", room="hall"), Item(id="old key"), Item(id="rope", room="cellar"),
                                   Item(id="vase", room="hall")),
                            inventory=("old key",),
                            entities=(Entity(id="cook", room="hall"), Entity(id="cat", room="garden")))
    seen = read_glance(stocked)
    assert seen.items == ("lamp", "vase") and seen.entities == ("cook",)
    # 6. lock data never exposed on the glance
    assert "locked" not in RoomGlance.model_fields and "key_id" not in RoomGlance.model_fields
    assert "locked" not in seen.model_dump_json() and "key_id" not in seen.model_dump_json()

    # 7. hidden items / entities are absent from the glance; after REVEAL they appear. Doors are never hidden.
    secret = compose_world(clock, rooms=("hall", "cellar", "garden"), doors=doors, player_room="hall",
                           items=(Item(id="lamp", room="hall"), Item(id="note", room="hall", hidden=True)),
                           entities=(Entity(id="cook", room="hall"), Entity(id="spy", room="hall", hidden=True)))
    before = read_glance(secret)
    assert before.items == ("lamp",) and before.entities == ("cook",)
    assert before.exits == glance.exits  # doors are not omitted
    revealed = apply_world_change(apply_world_change(secret, WorldChange(op=WorldOp.REVEAL, target_id="note")),
                                  WorldChange(op=WorldOp.REVEAL, target_id="spy"))
    after = read_glance(revealed)
    assert after.items == ("lamp", "note") and after.entities == ("cook", "spy")
    assert after.exits == before.exits
    assert "hidden" not in RoomGlance.model_fields

    print("Glance kernel OK")


if __name__ == "__main__":
    run_glance_kernel_tests()
