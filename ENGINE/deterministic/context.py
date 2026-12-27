from __future__ import annotations
from pydantic import BaseModel, ConfigDict, Field, field_serializer
from .World import GameClock, DayPhase, TickStatus, TickApplication, compose_world, make_game_clock
from .GameMaster import GameMode, ActionProposal, read_phase, read_mode, check_phase, apply_elapsed, apply_action
from .persistence import GameState
from .verbs import Verb
from .warn import PlayerWarning, WhyWarn
from .glance import RoomGlance, read_glance
from .continuity import (
    ContinuityTrays,
    ReadOnlyContinuityTrays,
    ReadOnlyTrays,
    empty_trays,
    serialize_trays,
    visible_continuity_trays,
)


## 1. Context Class Model to Narration: time of the day, game mode and warnings
class NarrationContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    clock: GameClock
    phase: DayPhase
    mode: GameMode
    status: TickStatus
    warnings: tuple[PlayerWarning, ...]
    glance: RoomGlance
    continuity: ReadOnlyTrays = Field(default_factory=empty_trays)

    @field_serializer("continuity")
    def _serialize_continuity(self, value: ReadOnlyContinuityTrays) -> ContinuityTrays:
        return serialize_trays(value)


def read_continuity(state: GameState) -> ReadOnlyContinuityTrays:
    """Read-only active continuity trays for the player's current perception boundary."""
    return visible_continuity_trays(state.world, state.continuity)


## 2. Function to compose Context. mode comes from the persisted state (read_mode); the clock
## only moves through WORLD ticks (GameMaster.apply_elapsed), never from a player action.
def build_context(before: GameClock, application: TickApplication, state: GameState) -> NarrationContext:
    after = application.world.clock
    return NarrationContext(
        clock=after,
        phase=read_phase(after),
        mode=read_mode(state),
        status=application.status,
        warnings=check_phase(before, after),
        glance=read_glance(application.world),
        continuity=visible_continuity_trays(application.world, state.continuity),
    )


def run_context_kernel_tests() -> None:
    start = make_game_clock(1, 11, 30)
    world = compose_world(start, rooms=("start",), doors=(), player_room="start")
    state = GameState(world=world)
    first = apply_elapsed(world, 200, "c1")  # 200 real s * 18 = 1 game hour (WORLD tick)
    ctx = build_context(start, first, state)
    assert ctx.clock == make_game_clock(1, 12, 30)
    assert ctx.phase == DayPhase.AFTERNOON
    assert ctx.mode == GameMode.INTERACT
    assert ctx.status == TickStatus.APPLIED
    assert ctx.warnings == (PlayerWarning(reason=WhyWarn.PHASE_CHANGED),)

    assert ctx.glance.room_id == "start"

    calm = make_game_clock(1, 10, 0)
    small = apply_elapsed(compose_world(calm, rooms=("start",), doors=(), player_room="start"), 10, "c2")
    assert build_context(calm, small, state).warnings == ()

    again = apply_elapsed(first.world, 200, "c1")
    dup = build_context(first.world.clock, again, state)
    assert dup.status == TickStatus.DUPLICATE

    # USE / TALK do not advance the clock (an action is not a Tick)
    from .World import Item, Entity
    room = compose_world(calm, rooms=("start",), doors=(), player_room="start",
                         items=(Item(id="lamp", room="start"),), entities=(Entity(id="npc", room="start"),))
    acted = GameState(world=room)
    for proposal in (ActionProposal(verb=Verb.USE, action_id="c3", target_id="lamp"),
                     ActionProposal(verb=Verb.TALK, action_id="c4", target_id="npc")):
        acted = apply_action(acted, proposal).state
    assert acted.world.clock == calm and acted.world.applied_ticks == () and len(acted.actions) == 2

    # unknown persisted mode is rejected
    try:
        build_context(start, first, GameState(world=world, mode="explore"))
        raise AssertionError("unknown mode must be rejected")
    except ValueError:
        pass

    try:
        ctx.mode = GameMode.INTERACT
        raise AssertionError("context must be frozen")
    except ValueError:
        pass

    print("Context kernel OK")

if __name__ == "__main__":
    run_context_kernel_tests()



