from __future__ import annotations

from enum import Enum
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from .door import Door, try_move, other_side
from .deny import ActionDenied, WhyDeny



# # Time Clock # # 
# Chronographic clock: the base unit is the game second. The World never reads the wall clock;
# the GameMaster measures elapsed real time and feeds the World a Tick (origin WORLD).

SECONDS_PER_MINUTE: Final[int] = 60
SECONDS_PER_HOUR: Final[int] = 60 * SECONDS_PER_MINUTE
SECONDS_PER_DAY: Final[int] = 24 * SECONDS_PER_HOUR
# Default time scale: game seconds per real second. 18 -> 1 game day = 86400 / 18 = 4800 real s = 80 real min.
# A Module overrides it through World.time_scale (compose_world(..., time_scale=...)).
DEFAULT_TIME_SCALE: Final[int] = 18


# GameClock: the single World clock (day, hour, minute, second). CHECK is_valid_clock_state
class GameClock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    day: int = Field(..., ge=1)
    hour: int = Field(..., ge=0, le=23)
    minute: int = Field(..., ge=0, le=59)
    second: int = Field(default=0, ge=0, le=59)


def is_valid_clock_state(day: object, hour: object, minute: object, second: object = 0) -> bool:
    if type(day) is not int or type(hour) is not int or type(minute) is not int or type(second) is not int:
        return False
    return (
        day >= 1
        and 0 <= hour <= 23
        and 0 <= minute <= 59
        and 0 <= second <= 59
    )


# TickOrigin: who caused the time to pass.
class TickOrigin(str, Enum):
    ACTION = "action"  # a player action priced by the GameMaster (verb cost, ellipse)
    WORLD = "world"    # elapsed real time measured by the GameMaster, scaled to game seconds; no player action


# Tick: time advance step. amount is in game seconds. source_action_id is the tick id (idempotency key).
class Tick(BaseModel):    
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    amount: int = Field(..., ge=1)
    reason: str
    source_action_id: str = Field(..., min_length=1)
    door_id: str | None = None
    origin: TickOrigin = TickOrigin.ACTION

    @model_validator(mode="after")
    def _world_tick_has_no_door(self) -> Tick:
        if self.origin is TickOrigin.WORLD and self.door_id is not None:
            raise ValueError("world-origin tick cannot cross a door")
        return self


# TickStatus: read
class TickStatus(str, Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"


# Reserved id: the player as a USE target. Never a room, door, item or entity id.
PLAYER_SELF_ID: Final[str] = "self"
# SEARCH aliases for the walls of the current room. Same fact, same result; always valid SEARCH targets.
WALL_TARGET_IDS: Final[frozenset[str]] = frozenset({"wall", "walls"})


# ItemSpecies: what kind of thing an Item is. At most one WALL item per room (declared, never auto-created).
class ItemSpecies(str, Enum):
    OBJECT = "object"
    FURNITURE = "furniture"
    WALL = "wall"
    CORPSE = "corpse"


# EntitySpecies: what kind of being an Entity is.
class EntitySpecies(str, Enum):
    PERSON = "person"
    CREATURE = "creature"
    FURNITURE = "furniture"
    CORPSE = "corpse"


# Item: an object fact. room=None means it is not lying in any room (held or offstage).
# hidden=True: in the room but not shown on the RoomGlance until a REVEAL change.
class Item(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    room: str | None = None
    species: ItemSpecies = ItemSpecies.OBJECT
    hidden: bool = False


# Entity: a character placed in the World (position fact only; behavior lives in Cast).
class Entity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    room: str = Field(..., min_length=1)
    species: EntitySpecies = EntitySpecies.PERSON
    hidden: bool = False


# WorldOp: closed list of fact changes. Only the GameMaster applies them (commit_approved_effect).
class WorldOp(str, Enum):
    UNLOCK_DOOR = "unlock_door"
    LOCK_DOOR = "lock_door"
    ADD_INVENTORY = "add_inventory"
    REMOVE_INVENTORY = "remove_inventory"
    MOVE_ITEM = "move_item"
    MOVE_ENTITY = "move_entity"
    REVEAL = "reveal"  # item or entity: hidden -> visible (no room)


ROOM_OPS: Final[frozenset[WorldOp]] = frozenset({WorldOp.MOVE_ITEM, WorldOp.MOVE_ENTITY})


# WorldChange: one typed change of a World fact. room only for MOVE_ITEM / MOVE_ENTITY.
class WorldChange(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    op: WorldOp
    target_id: str = Field(..., min_length=1)
    room: str | None = None

    @model_validator(mode="after")
    def _room_rule(self) -> WorldChange:
        if (self.op in ROOM_OPS) != (self.room is not None):
            raise ValueError(f"{self.op.value}: room required only for move ops")
        return self


# World: counts Tick, clock is GameClock (seconds). &&&  # .apply_tick
class World(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    clock: GameClock
    time_scale: int = Field(default=DEFAULT_TIME_SCALE, ge=1)  # game s per real s; Module-overridable
    applied_ticks: tuple[Tick, ...] = ()
    effect_released: tuple[str, ...] = ()  # DISPARAR: Effects the GameMaster enabled; underpins applied_effects
    applied_effects: tuple[str, ...] = ()
    run_end: Literal["ENDING", "GAME_OVER"] | None = None
    rooms: tuple[str, ...]
    doors: tuple[Door, ...]
    player_room: str = Field(..., min_length=1)
    items: tuple[Item, ...] = ()
    inventory: tuple[str, ...] = ()
    entities: tuple[Entity, ...] = ()

    @model_validator(mode="after")
    def _coherent(self) -> World:
        if len(set(self.rooms)) != len(self.rooms):
            raise ValueError("duplicate room")
        if len(set(self.effect_released)) != len(self.effect_released):
            raise ValueError("duplicate released effect")
        unreleased = [e for e in self.applied_effects if e not in self.effect_released]
        if unreleased:
            raise ValueError(f"applied effects not released: {unreleased}")
        reserved = [x for x in (*self.rooms, *(d.id for d in self.doors), *(i.id for i in self.items),
                                *(e.id for e in self.entities)) if x == PLAYER_SELF_ID]
        if reserved:
            raise ValueError(f"id {PLAYER_SELF_ID!r} is reserved for the player")
        if self.player_room not in self.rooms:
            raise ValueError("player_room not in rooms")
        door_ids = [d.id for d in self.doors]
        if len(set(door_ids)) != len(door_ids):
            raise ValueError("duplicate door id")
        for door in self.doors:
            if door.rooms[0] not in self.rooms or door.rooms[1] not in self.rooms:
                raise ValueError(f"door {door.id} leads to unknown room")
        item_ids = [i.id for i in self.items]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("duplicate item id")
        for item in self.items:
            if item.room is not None and item.room not in self.rooms:
                raise ValueError(f"item {item.id} in unknown room")
        wall_rooms: list[str] = []
        for item in self.items:
            if item.species is not ItemSpecies.WALL:
                continue
            if item.room is None:
                raise ValueError(f"wall item {item.id} must lie in a room")
            if item.room in wall_rooms:
                raise ValueError(f"room {item.room} has more than one wall item")
            wall_rooms.append(item.room)
        if len(set(self.inventory)) != len(self.inventory):
            raise ValueError("duplicate inventory item")
        for held in self.inventory:
            item = next((i for i in self.items if i.id == held), None)
            if item is None:
                raise ValueError(f"inventory holds unknown item {held}")
            if item.room is not None:
                raise ValueError(f"held item {held} is also in a room")
        entity_ids = [e.id for e in self.entities]
        if len(set(entity_ids)) != len(entity_ids):
            raise ValueError("duplicate entity id")
        for entity in self.entities:
            if entity.room not in self.rooms:
                raise ValueError(f"entity {entity.id} in unknown room")
        return self

    def read_clock(self) -> GameClock:
        return self.clock

    def apply_tick(self, tick: Tick) -> TickApplication:
        if self.run_end is not None:
            raise ActionDenied(WhyDeny.RUN_ENDED)
        for applied in self.applied_ticks:
            if applied.source_action_id != tick.source_action_id:
                continue
            if (applied.amount, applied.reason, applied.door_id, applied.origin) == (
                tick.amount, tick.reason, tick.door_id, tick.origin
            ):
                return TickApplication(status=TickStatus.DUPLICATE, world=self)
            return TickApplication(status=TickStatus.CONFLICT, world=self)
        room = self.player_room
        doors = self.doors
        if tick.door_id is not None:
            door = next((d for d in self.doors if d.id == tick.door_id and room in d.rooms), None)
            if door is None:
                raise ActionDenied(WhyDeny.TARGET_NOT_FOUND)
            passed = try_move(door, self.inventory)  # key in inventory unlocks; else LOCKED
            if passed is not door:
                doors = tuple(passed if d.id == door.id else d for d in self.doors)  # unlocked door stays open
            room = other_side(door, room)
        advanced = self.model_copy(update={
            "clock": advance_clock(self.clock, tick.amount),
            "applied_ticks": (*self.applied_ticks, tick),
            "doors": doors,
            "player_room": room,
        })
        return TickApplication(status=TickStatus.APPLIED, world=advanced)


def veto_world_change(world: World, change: WorldChange) -> WhyDeny | None:
    """Pure. Why this change cannot apply to this World, or None if it can."""
    if world.run_end is not None:
        return WhyDeny.RUN_ENDED
    op, target = change.op, change.target_id
    if op in (WorldOp.UNLOCK_DOOR, WorldOp.LOCK_DOOR):
        door = next((d for d in world.doors if d.id == target), None)
        return None if door is not None else WhyDeny.TARGET_NOT_FOUND
    if op is WorldOp.MOVE_ENTITY:
        if not any(e.id == target for e in world.entities) or change.room not in world.rooms:
            return WhyDeny.TARGET_NOT_FOUND
        return None
    if op is WorldOp.REVEAL:
        known = any(i.id == target for i in world.items) or any(e.id == target for e in world.entities)
        return None if known else WhyDeny.TARGET_NOT_FOUND
    if not any(i.id == target for i in world.items):
        return WhyDeny.TARGET_NOT_FOUND
    if op is WorldOp.REMOVE_INVENTORY and target not in world.inventory:
        return WhyDeny.TARGET_NOT_FOUND
    if op is WorldOp.MOVE_ITEM and change.room not in world.rooms:
        return WhyDeny.TARGET_NOT_FOUND
    item = next(i for i in world.items if i.id == target)
    if item.species is ItemSpecies.WALL:
        if op is WorldOp.ADD_INVENTORY:
            return WhyDeny.TARGET_NOT_FOUND  # a WALL stays in its room; it is never held
        if op is WorldOp.MOVE_ITEM and any(
            i.species is ItemSpecies.WALL and i.room == change.room and i.id != target for i in world.items
        ):
            return WhyDeny.TARGET_NOT_FOUND  # at most one WALL item per room
    return None


def apply_world_change(world: World, change: WorldChange) -> World:
    """Apply one typed change. Called only from GameMaster.commit_approved_effect.
    Raises ActionDenied if the change is illegal for this World. Result is re-validated.
    """
    why = veto_world_change(world, change)
    if why is not None:
        raise ActionDenied(why)
    op, target = change.op, change.target_id
    data = {name: getattr(world, name) for name in World.model_fields}
    if op in (WorldOp.UNLOCK_DOOR, WorldOp.LOCK_DOOR):
        locked = op is WorldOp.LOCK_DOOR
        doors = tuple(d.model_copy(update={"locked": locked}) if d.id == target else d for d in world.doors)
        return World.model_validate({**data, "doors": doors})
    if op is WorldOp.MOVE_ENTITY:
        entities = tuple(e.model_copy(update={"room": str(change.room)}) if e.id == target else e for e in world.entities)
        return World.model_validate({**data, "entities": entities})
    if op is WorldOp.REVEAL:  # idempotent: an already visible target stays as it is
        items = tuple(i.model_copy(update={"hidden": False}) if i.id == target else i for i in world.items)
        entities = tuple(e.model_copy(update={"hidden": False}) if e.id == target else e for e in world.entities)
        return World.model_validate({**data, "items": items, "entities": entities})
    if op is WorldOp.ADD_INVENTORY:
        items = tuple(i.model_copy(update={"room": None}) if i.id == target else i for i in world.items)
        inventory = world.inventory if target in world.inventory else (*world.inventory, target)
        return World.model_validate({**data, "items": items, "inventory": inventory})
    if op is WorldOp.REMOVE_INVENTORY:
        inventory = tuple(i for i in world.inventory if i != target)
        return World.model_validate({**data, "inventory": inventory})
    # MOVE_ITEM: item goes to room; leaves inventory if held
    items = tuple(i.model_copy(update={"room": str(change.room)}) if i.id == target else i for i in world.items)
    inventory = tuple(i for i in world.inventory if i != target)
    return World.model_validate({**data, "items": items, "inventory": inventory})



def cross_door(world: World, door_id: str) -> World:
    """Pure. Player MOVE through a door of the current room. Not a Tick: the clock and
    applied_ticks are untouched. RUN_ENDED first; missing / not-in-room door TARGET_NOT_FOUND;
    locked without key LOCKED (try_move). A door opened by its key stays open."""
    if world.run_end is not None:
        raise ActionDenied(WhyDeny.RUN_ENDED)
    room = world.player_room
    door = next((d for d in world.doors if d.id == door_id and room in d.rooms), None)
    if door is None:
        raise ActionDenied(WhyDeny.TARGET_NOT_FOUND)
    passed = try_move(door, world.inventory)  # key in inventory unlocks; else LOCKED
    doors = world.doors if passed is door else tuple(passed if d.id == door.id else d for d in world.doors)
    return world.model_copy(update={"doors": doors, "player_room": other_side(door, room)})

# status + World  &&  boot world 
class TickApplication(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    status: TickStatus
    world: World


def compose_world(
    clock: GameClock,
    rooms: tuple[str, ...],
    doors: tuple[Door, ...],
    player_room: str,
    items: tuple[Item, ...] = (),
    inventory: tuple[str, ...] = (),
    entities: tuple[Entity, ...] = (),
    time_scale: int = DEFAULT_TIME_SCALE,
) -> World:
    return World(
        clock=clock, rooms=rooms, doors=doors, player_room=player_room,
        items=items, inventory=inventory, entities=entities, time_scale=time_scale,
    )


# boot game clock
# clock  state
def make_game_clock(day: int, hour: int, minute: int, second: int = 0) -> GameClock:
    return GameClock(day=day, hour=hour, minute=minute, second=second)


class DayPhase(str, Enum):
    MORNING = "morning"      # 06:00-11:59
    AFTERNOON = "afternoon"  # 12:00-17:59
    EVENING = "evening"      # 18:00-23:59
    NIGHT = "night"          # 00:00-05:59


def read_clock_state(clock: GameClock) -> tuple[int, int, int, int]:
    return (clock.day, clock.hour, clock.minute, clock.second)


def clock_to_seconds(clock: GameClock) -> int:
    """Game seconds since day 1, 00:00:00."""
    return (clock.day - 1) * SECONDS_PER_DAY + clock.hour * SECONDS_PER_HOUR + clock.minute * SECONDS_PER_MINUTE + clock.second


def clock_from_seconds(total: int) -> GameClock:
    days, rest = divmod(total, SECONDS_PER_DAY)
    hour, rest = divmod(rest, SECONDS_PER_HOUR)
    minute, second = divmod(rest, SECONDS_PER_MINUTE)
    return GameClock(day=days + 1, hour=hour, minute=minute, second=second)


def advance_clock(clock: GameClock, seconds: int) -> GameClock:
    """Pure integer arithmetic in game seconds; never reads the wall clock."""
    return clock_from_seconds(clock_to_seconds(clock) + seconds)


def scale_elapsed(real_seconds: int, time_scale: int = DEFAULT_TIME_SCALE) -> int:
    """Real seconds measured by the GameMaster -> game seconds."""
    if type(real_seconds) is not int or real_seconds < 1 or type(time_scale) is not int or time_scale < 1:
        raise ValueError("real_seconds and time_scale must be int >= 1")
    return real_seconds * time_scale


def make_world_tick(real_seconds: int, tick_id: str, time_scale: int = DEFAULT_TIME_SCALE) -> Tick:
    """World-origin Tick for elapsed real time (no player action). The GameMaster supplies the
    measured real seconds and a unique tick_id; the World only applies it."""
    return Tick(amount=scale_elapsed(real_seconds, time_scale), reason="elapsed",
                source_action_id=tick_id, origin=TickOrigin.WORLD)


# teste
def run_tick_kernel_tests() -> None:
    world = compose_world(make_game_clock(3, 14, 0), rooms=("start",), doors=(), player_room="start")
    first = Tick(amount=15 * SECONDS_PER_MINUTE, reason="touch", source_action_id="a1")

    applied = world.apply_tick(first)
    assert applied.status is TickStatus.APPLIED
    assert read_clock_state(world.clock) == (3, 14, 0, 0)
    assert world.applied_ticks == ()
    assert read_clock_state(applied.world.clock) == (3, 14, 15, 0)
    assert applied.world.applied_ticks == (first,)

    repeated = applied.world.apply_tick(
        Tick(amount=15 * SECONDS_PER_MINUTE, reason="touch", source_action_id="a1")
    )
    assert repeated.status is TickStatus.DUPLICATE
    assert repeated.world is applied.world
    assert read_clock_state(repeated.world.clock) == (3, 14, 15, 0)
    assert repeated.world.applied_ticks == (first,)

    for reused in (
        Tick(amount=20 * SECONDS_PER_MINUTE, reason="touch", source_action_id="a1"),
        Tick(amount=15 * SECONDS_PER_MINUTE, reason="talk", source_action_id="a1"),
        Tick(amount=15 * SECONDS_PER_MINUTE, reason="touch", source_action_id="a1", origin=TickOrigin.WORLD),
    ):
        conflict = applied.world.apply_tick(reused)
        assert conflict.status is TickStatus.CONFLICT
        assert conflict.world is applied.world
        assert read_clock_state(conflict.world.clock) == (3, 14, 15, 0)
        assert conflict.world.applied_ticks == (first,)

    second = Tick(amount=20 * SECONDS_PER_MINUTE, reason="item", source_action_id="a2")
    both = applied.world.apply_tick(second)
    assert both.status is TickStatus.APPLIED
    assert read_clock_state(both.world.clock) == (3, 14, 35, 0)
    assert both.world.applied_ticks == (first, second)

    # seconds advance: amount is in game seconds
    secs = world.apply_tick(Tick(amount=45, reason="wait", source_action_id="s1")).world.clock
    assert secs == make_game_clock(3, 14, 0, 45)
    secs = compose_world(secs, rooms=("start",), doors=(), player_room="start").apply_tick(
        Tick(amount=30, reason="wait", source_action_id="s2")).world.clock
    assert secs == make_game_clock(3, 14, 1, 15)

    late = compose_world(make_game_clock(3, 23, 50), rooms=("start",), doors=(), player_room="start")
    rolled = late.apply_tick(Tick(amount=20 * SECONDS_PER_MINUTE, reason="item", source_action_id="a3"))
    assert rolled.status is TickStatus.APPLIED
    assert read_clock_state(rolled.world.clock) == (4, 0, 10, 0)

    # world advancing with no player action: elapsed-time tick fed by the GameMaster
    idle = compose_world(make_game_clock(1, 9, 0), rooms=("start",), doors=(), player_room="start")
    elapsed = make_world_tick(real_seconds=10, tick_id="w1")  # 10 real s * 18 = 180 game s
    assert elapsed.origin is TickOrigin.WORLD and elapsed.amount == 180 and elapsed.door_id is None
    passed = idle.apply_tick(elapsed)
    assert passed.status is TickStatus.APPLIED
    assert passed.world.clock == make_game_clock(1, 9, 3, 0)
    assert passed.world.player_room == idle.player_room and passed.world.inventory == idle.inventory
    replay = passed.world.apply_tick(make_world_tick(real_seconds=10, tick_id="w1"))
    assert replay.status is TickStatus.DUPLICATE and replay.world is passed.world
    clash = passed.world.apply_tick(make_world_tick(real_seconds=11, tick_id="w1"))
    assert clash.status is TickStatus.CONFLICT and clash.world is passed.world
    # Module-overridable scale lives on the World
    fast = compose_world(make_game_clock(1, 9, 0), rooms=("start",), doors=(), player_room="start", time_scale=60)
    assert fast.time_scale == 60 and idle.time_scale == DEFAULT_TIME_SCALE
    sped = fast.apply_tick(make_world_tick(real_seconds=60, tick_id="w2", time_scale=fast.time_scale))
    assert sped.world.clock == make_game_clock(1, 10, 0)

    for payload in (
        {"amount": 0, "reason": "talk", "source_action_id": "x"},
        {"amount": -10, "reason": "talk", "source_action_id": "x"},
        {"amount": True, "reason": "talk", "source_action_id": "x"},
        {"amount": "10", "reason": "talk", "source_action_id": "x"},
        {"amount": 10, "reason": "talk", "source_action_id": ""},
        {"amount": 10, "reason": "talk"},
        {"amount": 10, "reason": "talk", "source_action_id": "x", "extra": 1},
        {"amount": 10, "reason": "elapsed", "source_action_id": "x", "origin": TickOrigin.WORLD, "door_id": "d"},
        {"amount": 10, "reason": "talk", "source_action_id": "x", "origin": "world"},  # strict: enum instance only
    ):
        try:
            Tick(**payload)  # type: ignore[arg-type]
        except ValidationError:
            continue
        raise AssertionError(f"expected invalid Tick: {payload}")
    # JSON round trip (event log) keeps the origin
    assert Tick.model_validate_json(elapsed.model_dump_json()) == elapsed
    for bad_real, bad_scale in ((0, 18), (-5, 18), (10, 0), (True, 18)):
        try:
            scale_elapsed(bad_real, bad_scale)  # type: ignore[arg-type]
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError: {(bad_real, bad_scale)}")
    for bad_scale in (0, -1, 1.5, True):
        try:
            compose_world(make_game_clock(1, 9, 0), ("start",), (), "start", time_scale=bad_scale)  # type: ignore[arg-type]
        except ValidationError:
            continue
        raise AssertionError(f"expected invalid time_scale: {bad_scale}")

    # run ended: no tick (ACTION or WORLD), no time, no move
    ended = world.model_copy(update={"run_end": "ENDING"})
    for blocked in (
        Tick(amount=15 * SECONDS_PER_MINUTE, reason="touch", source_action_id="end1"),
        make_world_tick(real_seconds=10, tick_id="endw"),
    ):
        try:
            ended.apply_tick(blocked)
        except ActionDenied as error:
            assert error.reason is WhyDeny.RUN_ENDED
            continue
        raise AssertionError(f"expected RUN_ENDED for {blocked.origin}")
    assert ended.clock == world.clock and ended.applied_ticks == () and ended.player_room == world.player_room
    still = world.apply_tick(Tick(amount=1, reason="wait", source_action_id="ok1"))
    assert still.status is TickStatus.APPLIED and still.world.run_end is None


def run_clock_kernel_tests() -> None:
    start = make_game_clock(1, 0, 0)
    assert (start.day, start.hour, start.minute, start.second) == (1, 0, 0, 0)
    assert clock_to_seconds(start) == 0

    one = advance_clock(start, 1)
    assert (one.day, one.hour, one.minute, one.second) == (1, 0, 0, 1)
    assert start.second == 0  # frozen: advance returns a new GameClock

    five_min = advance_clock(make_game_clock(1, 11, 58), 5 * SECONDS_PER_MINUTE)
    assert (five_min.day, five_min.hour, five_min.minute, five_min.second) == (1, 12, 3, 0)

    midnight = advance_clock(make_game_clock(1, 23, 59, 59), 1)
    assert (midnight.day, midnight.hour, midnight.minute, midnight.second) == (2, 0, 0, 0)

    two_days = advance_clock(make_game_clock(1, 6, 0), 2 * SECONDS_PER_DAY + 1)
    assert two_days == make_game_clock(3, 6, 0, 1)

    for clock in (start, make_game_clock(7, 13, 45, 9), midnight):
        assert clock_from_seconds(clock_to_seconds(clock)) == clock

    # 80-minute day: 18 game s per real s
    assert DEFAULT_TIME_SCALE == 18
    assert SECONDS_PER_DAY // DEFAULT_TIME_SCALE == 80 * 60
    day_later = advance_clock(make_game_clock(1, 8, 30), scale_elapsed(80 * 60))  # 4800 real s
    assert day_later == make_game_clock(2, 8, 30)
    assert advance_clock(make_game_clock(1, 0, 0), scale_elapsed(1)) == make_game_clock(1, 0, 0, 18)
    assert advance_clock(make_game_clock(1, 0, 0), scale_elapsed(200)) == make_game_clock(1, 1, 0)  # 200 real s = 1 game h


def run_clock_state_kernel_tests() -> None:
    assert read_clock_state(make_game_clock(1, 14, 15, 45)) == (1, 14, 15, 45)
    assert read_clock_state(make_game_clock(1, 14, 15)) == (1, 14, 15, 0)
    assert is_valid_clock_state(1, 12, 30) is True
    assert is_valid_clock_state(1, 12, 30, 59) is True
    for day, hour, minute, second in ((1, 25, 0, 0), (1, 12, 60, 0), (0, 12, 0, 0), (1, -1, 0, 0), (1, 12, 0, 60), (1, 12, 0, -1)):
        assert is_valid_clock_state(day, hour, minute, second) is False
        try:
            make_game_clock(day, hour, minute, second)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError: {(day, hour, minute, second)}")


def run_world_facts_kernel_tests() -> None:
    doors = (Door(id="vault_door", rooms=("hall", "vault"), locked=True, key_id="key"),)
    world = compose_world(make_game_clock(1, 9, 0), ("hall", "vault"), doors, "hall",
                          items=(Item(id="key", room="hall"), Item(id="gold", room="vault")),
                          entities=(Entity(id="guard", room="hall"),))
    # locked without key
    try:
        world.apply_tick(Tick(amount=25, reason="move", source_action_id="m1", door_id="vault_door"))
        raise AssertionError("expected LOCKED")
    except ActionDenied as e:
        assert e.reason is WhyDeny.LOCKED
    # typed changes
    held = apply_world_change(world, WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key"))
    assert held.inventory == ("key",) and held.items[0].room is None and world.inventory == ()
    # key in inventory opens the door and the door STAYS open in the World
    went = held.apply_tick(Tick(amount=25, reason="move", source_action_id="m2", door_id="vault_door"))
    assert went.world.player_room == "vault" and went.world.doors[0].locked is False
    back = went.world.apply_tick(Tick(amount=25, reason="move", source_action_id="m3", door_id="vault_door"))
    assert back.world.player_room == "hall"
    relocked = apply_world_change(back.world, WorldChange(op=WorldOp.LOCK_DOOR, target_id="vault_door"))
    assert relocked.doors[0].locked is True
    opened = apply_world_change(world, WorldChange(op=WorldOp.UNLOCK_DOOR, target_id="vault_door"))
    assert opened.doors[0].locked is False and world.doors[0].locked is True
    dropped = apply_world_change(held, WorldChange(op=WorldOp.MOVE_ITEM, target_id="key", room="vault"))
    assert dropped.inventory == () and dropped.items[0].room == "vault"
    gone = apply_world_change(held, WorldChange(op=WorldOp.REMOVE_INVENTORY, target_id="key"))
    assert gone.inventory == () and gone.items[0].room is None
    walked = apply_world_change(world, WorldChange(op=WorldOp.MOVE_ENTITY, target_id="guard", room="vault"))
    assert walked.entities[0].room == "vault"
    # illegal changes are vetoed
    for bad in (
        WorldChange(op=WorldOp.UNLOCK_DOOR, target_id="nope"),
        WorldChange(op=WorldOp.ADD_INVENTORY, target_id="nope"),
        WorldChange(op=WorldOp.REMOVE_INVENTORY, target_id="key"),
        WorldChange(op=WorldOp.MOVE_ITEM, target_id="key", room="moon"),
        WorldChange(op=WorldOp.MOVE_ENTITY, target_id="ghost", room="hall"),
    ):
        assert veto_world_change(world, bad) is WhyDeny.TARGET_NOT_FOUND
        try:
            apply_world_change(world, bad)
            raise AssertionError(f"accepted {bad}")
        except ActionDenied:
            pass
    # shape rules
    for payload in ({"op": WorldOp.MOVE_ITEM, "target_id": "key"},
                    {"op": WorldOp.UNLOCK_DOOR, "target_id": "d", "room": "hall"}):
        try:
            WorldChange(**payload)
            raise AssertionError(f"accepted {payload}")
        except ValidationError:
            pass
    # incoherent facts are rejected
    for kwargs in ({"items": (Item(id="k", room="moon"),)},
                   {"items": (Item(id="k", room="hall"),), "inventory": ("k",)},
                   {"inventory": ("ghost",)},
                   {"entities": (Entity(id="g", room="moon"),)}):
        try:
            compose_world(make_game_clock(1, 9, 0), ("hall",), (), "hall", **kwargs)
            raise AssertionError(f"accepted {kwargs}")
        except ValidationError:
            pass
    # run ended: no WorldChange. A World without run_end still applies as above.
    ended = world.model_copy(update={"run_end": "ENDING"})
    take = WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key")
    assert veto_world_change(ended, take) is WhyDeny.RUN_ENDED
    try:
        apply_world_change(ended, take)
    except ActionDenied as error:
        assert error.reason is WhyDeny.RUN_ENDED
    else:
        raise AssertionError("expected RUN_ENDED")
    assert ended.inventory == () and ended.items[0].room == "hall"
    held_ok = apply_world_change(world, take)
    assert held_ok.inventory == ("key",) and world.run_end is None


def run_species_reveal_kernel_tests() -> None:
    clock = make_game_clock(1, 9, 0)
    # defaults keep existing worlds compiling
    assert Item(id="k").species is ItemSpecies.OBJECT and Item(id="k").hidden is False
    assert Entity(id="g", room="hall").species is EntitySpecies.PERSON and Entity(id="g", room="hall").hidden is False
    assert {s.value for s in ItemSpecies} == {"object", "furniture", "wall", "corpse"}
    assert {s.value for s in EntitySpecies} == {"person", "creature", "furniture", "corpse"}
    assert PLAYER_SELF_ID == "self" and WALL_TARGET_IDS == frozenset({"wall", "walls"})
    doors = (Door(id="hv", rooms=("hall", "vault")),)
    world = compose_world(clock, ("hall", "vault"), doors, "hall",
                          items=(Item(id="desk", room="hall", species=ItemSpecies.FURNITURE),
                                 Item(id="note", room="hall", hidden=True),
                                 Item(id="hall_wall", room="hall", species=ItemSpecies.WALL),
                                 Item(id="vault_wall", room="vault", species=ItemSpecies.WALL)),
                          entities=(Entity(id="rat", room="hall", species=EntitySpecies.CREATURE, hidden=True),
                                    Entity(id="cook", room="hall")))
    # "self" is reserved on rooms, doors, items, entities
    for kwargs in ({"rooms": ("hall", "self")},
                   {"doors": (Door(id="self", rooms=("hall", "vault")),)},
                   {"items": (Item(id="self", room="hall"),)},
                   {"entities": (Entity(id="self", room="hall"),)},
                   # at most one WALL item per room; a WALL item must lie in a room
                   {"items": (Item(id="w1", room="hall", species=ItemSpecies.WALL),
                              Item(id="w2", room="hall", species=ItemSpecies.WALL))},
                   {"items": (Item(id="w1", species=ItemSpecies.WALL),)}):
        args = {"rooms": ("hall", "vault"), "doors": (), "items": (), "entities": (), **kwargs}
        try:
            compose_world(clock, args["rooms"], args["doors"], "hall", items=args["items"], entities=args["entities"])
            raise AssertionError(f"accepted {kwargs}")
        except ValidationError:
            pass
    # REVEAL: room must be None; hidden -> visible; idempotent on a visible target
    try:
        WorldChange(op=WorldOp.REVEAL, target_id="note", room="hall")
        raise AssertionError("REVEAL with room accepted")
    except ValidationError:
        pass
    shown = apply_world_change(world, WorldChange(op=WorldOp.REVEAL, target_id="note"))
    assert next(i for i in shown.items if i.id == "note").hidden is False
    assert next(i for i in world.items if i.id == "note").hidden is True
    assert apply_world_change(shown, WorldChange(op=WorldOp.REVEAL, target_id="note")) == shown  # idempotent no-op
    assert apply_world_change(world, WorldChange(op=WorldOp.REVEAL, target_id="desk")) == world  # already visible
    seen_rat = apply_world_change(world, WorldChange(op=WorldOp.REVEAL, target_id="rat"))
    rat = next(e for e in seen_rat.entities if e.id == "rat")
    assert rat.hidden is False and rat.species is EntitySpecies.CREATURE
    # unknown REVEAL target vetoes
    for target in ("ghost", "hv", "hall"):
        bad = WorldChange(op=WorldOp.REVEAL, target_id=target)
        assert veto_world_change(world, bad) is WhyDeny.TARGET_NOT_FOUND
        try:
            apply_world_change(world, bad)
            raise AssertionError(f"accepted REVEAL {target}")
        except ActionDenied as error:
            assert error.reason is WhyDeny.TARGET_NOT_FOUND
    # other ops keep species / hidden
    held = apply_world_change(world, WorldChange(op=WorldOp.ADD_INVENTORY, target_id="desk"))
    assert next(i for i in held.items if i.id == "desk").species is ItemSpecies.FURNITURE
    moved = apply_world_change(world, WorldChange(op=WorldOp.MOVE_ENTITY, target_id="rat", room="vault"))
    rat2 = next(e for e in moved.entities if e.id == "rat")
    assert rat2.room == "vault" and rat2.hidden is True and rat2.species is EntitySpecies.CREATURE
    # WALL veto: no second WALL in a room, no WALL in the inventory (TARGET_NOT_FOUND, no ValidationError)
    for bad in (WorldChange(op=WorldOp.MOVE_ITEM, target_id="vault_wall", room="hall"),
                WorldChange(op=WorldOp.ADD_INVENTORY, target_id="hall_wall")):
        assert veto_world_change(world, bad) is WhyDeny.TARGET_NOT_FOUND
    assert next(i for i in world.items if i.id == "vault_wall").room == "vault"
    assert world.inventory == () and next(i for i in world.items if i.id == "hall_wall").room == "hall"
    same = WorldChange(op=WorldOp.MOVE_ITEM, target_id="hall_wall", room="hall")  # its own room: not a second wall
    assert veto_world_change(world, same) is None and apply_world_change(world, same) == world
    desk_in = WorldChange(op=WorldOp.MOVE_ITEM, target_id="desk", room="vault")  # non-WALL into a walled room
    assert veto_world_change(world, desk_in) is None
    assert next(i for i in apply_world_change(world, desk_in).items if i.id == "desk").room == "vault"
    open_yard = compose_world(clock, ("hall", "yard"), (), "hall",
                              items=(Item(id="hall_wall", room="hall", species=ItemSpecies.WALL),))
    to_yard = WorldChange(op=WorldOp.MOVE_ITEM, target_id="hall_wall", room="yard")  # into a room with no WALL
    assert veto_world_change(open_yard, to_yard) is None
    assert apply_world_change(open_yard, to_yard).items[0].room == "yard"
    # no wall items are auto-created
    plain = compose_world(clock, ("hall",), (), "hall")
    assert plain.items == ()


def run_effect_released_kernel_tests() -> None:
    clock = make_game_clock(1, 9, 0)
    world = compose_world(clock, ("hall",), (), "hall")
    assert world.effect_released == () and world.applied_effects == ()  # defaults keep worlds compiling
    data = {name: getattr(world, name) for name in World.model_fields}
    # applied_effects ⊆ effect_released; released may run ahead of applied
    ok = World.model_validate({**data, "effect_released": ("e1", "e2"), "applied_effects": ("e1",)})
    assert ok.effect_released == ("e1", "e2") and ok.applied_effects == ("e1",)
    assert World.model_validate({**data, "effect_released": ("e1",), "applied_effects": ("e1",)}).applied_effects == ("e1",)
    for bad in ({"applied_effects": ("e1",)},                                     # applied but never released
                {"effect_released": ("e2",), "applied_effects": ("e1",)},
                {"effect_released": ("e1", "e1"), "applied_effects": ("e1",)}):  # duplicate release
        try:
            World.model_validate({**data, **bad})
            raise AssertionError(f"accepted {bad}")
        except ValidationError:
            pass
    # JSON round trip keeps the fact; a World JSON without the key loads as () when nothing was applied
    assert World.model_validate_json(ok.model_dump_json()) == ok
    import json
    legacy = json.loads(world.model_dump_json())
    del legacy["effect_released"]
    assert World.model_validate_json(json.dumps(legacy)).effect_released == ()
    legacy_applied = json.loads(world.model_dump_json())
    del legacy_applied["effect_released"]
    legacy_applied["applied_effects"] = ["e1"]
    try:  # no backfill: applied effects without the released fact are refused
        World.model_validate_json(json.dumps(legacy_applied))
        raise AssertionError("accepted applied_effects without effect_released")
    except ValidationError:
        pass


def run_cross_door_kernel_tests() -> None:
    doors = (Door(id="vault_door", rooms=("hall", "vault"), locked=True, key_id="key"),
             Door(id="garden_door", rooms=("garden", "hall")),
             Door(id="far_door", rooms=("vault", "garden")))
    world = compose_world(make_game_clock(1, 9, 0), ("hall", "vault", "garden"), doors, "hall",
                          items=(Item(id="key", room="hall"),))
    walked = cross_door(world, "garden_door")
    assert walked.player_room == "garden" and world.player_room == "hall"
    # not a Tick: clock and applied_ticks untouched
    assert walked.clock == world.clock and walked.applied_ticks == ()
    for bad, reason in (("nope", WhyDeny.TARGET_NOT_FOUND), ("far_door", WhyDeny.TARGET_NOT_FOUND),
                        ("vault_door", WhyDeny.LOCKED)):
        try:
            cross_door(world, bad)
        except ActionDenied as error:
            assert error.reason is reason
            continue
        raise AssertionError(f"expected {reason.value} for {bad}")
    held = apply_world_change(world, WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key"))
    opened = cross_door(held, "vault_door")
    assert opened.player_room == "vault" and opened.doors[0].locked is False and opened.clock == held.clock
    ended = world.model_copy(update={"run_end": "ENDING"})
    try:
        cross_door(ended, "garden_door")
    except ActionDenied as error:
        assert error.reason is WhyDeny.RUN_ENDED
    else:
        raise AssertionError("expected RUN_ENDED")


def run_run_end_kind_kernel_tests() -> None:
    """Phase 1: World.run_end is closed to ENDING / GAME_OVER / None and survives the JSON round trip."""
    import json
    world = compose_world(make_game_clock(1, 9, 0), rooms=("start",), doors=(), player_room="start")
    assert world.run_end is None
    data = {name: getattr(world, name) for name in World.model_fields}
    for kind in (None, "ENDING", "GAME_OVER"):
        ended = World.model_validate({**data, "run_end": kind})
        assert ended.run_end == kind
        assert World.model_validate_json(ended.model_dump_json()) == ended
        assert World.model_validate(ended.model_dump()) == ended
    for bad in ("MODIFIER", "Ending", "ending", "FOO", ""):
        for build in (lambda: World.model_validate({**data, "run_end": bad}),
                      lambda: World.model_validate_json(json.dumps({**world.model_dump(mode="json"), "run_end": bad}))):
            try:
                build()
                raise AssertionError(f"accepted run_end {bad!r}")
            except ValidationError:
                pass

if __name__ == "__main__":
    run_world_facts_kernel_tests()
    print("World facts kernel tests: OK")
    run_species_reveal_kernel_tests()
    print("Species / hidden / REVEAL kernel tests: OK")
    run_effect_released_kernel_tests()
    print("effect_released kernel tests: OK")
    run_run_end_kind_kernel_tests()
    print("run_end kind kernel tests: OK")
    run_clock_kernel_tests()
    print("Clock kernel tests: OK")
    run_tick_kernel_tests()
    print("Tick application kernel tests: OK")
    run_clock_state_kernel_tests()
    print("Clock state kernel tests: OK")
    run_cross_door_kernel_tests()
    print("Cross door kernel tests: OK")
