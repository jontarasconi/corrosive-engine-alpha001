from __future__ import annotations
from pathlib import Path 
from typing import Final
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field
import tempfile

from .verbs import Verb, TargetKind
from .World import DayPhase, GameClock, World, Tick, TickApplication, TickStatus, compose_world, make_game_clock, apply_world_change, veto_world_change, cross_door, make_world_tick, EntitySpecies, PLAYER_SELF_ID, WALL_TARGET_IDS
from .warn import PlayerWarning, WhyWarn
from .persistence import SaveSlot, SaveError, WhySaveFail, GameState, ActionRecord, new_game, load_game, load_state, record_tick, record_state, record_action
from .door import Door
from .deny import ActionDenied, WhyDeny
from .Cast import Cast, notify_cast
from .Playthrough import (
    EffectKind, EffectDecision, RunEndResult, PlayerPOV, POVItem, Modifier,
    create_flag, consolidate_flag, propose_effects, validate_effect, commit_modifier,
    available_modifiers, concretize_unlock, evaluate_run_end,
)
from .Module import Module, RelationTrigger, bootstrap, matching_triggers, trigger_flag_id
from .continuity import (
    ContinuityDeclaration,
    ContinuityDecision,
    ContinuityScope,
    ContinuityStatus,
    ContinuityTransition,
    WhyContinuityDeny,
    advance_scene_continuity,
    declare_fact,
    transition_fact,
)



# 1. GameMode: current game mode. Single Owner :::: GameMaster.py. One Mode.
class GameMode(str, Enum):
    INTERACT = "interact"


# 1.1 Mode contract: which verbs a Mode allows and what each verb may target
class VerbContract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    verb: Verb
    target: TargetKind
    on: TargetKind | None = None  # what ActionProposal.on_id may name; None -> on_id must be None


class ModeContract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    mode: GameMode
    verbs: tuple[VerbContract, ...]


INTERACT: Final[ModeContract] = ModeContract(mode=GameMode.INTERACT, verbs=(
    VerbContract(verb=Verb.MOVE, target=TargetKind.DOOR),               # door of the current room
    VerbContract(verb=Verb.SEARCH, target=TargetKind.SEARCH_TARGET),    # required: room id (floor), door/item/entity of the room, wall/walls
    VerbContract(verb=Verb.TALK, target=TargetKind.ENTITY),             # visible entity in the current room, required
    VerbContract(verb=Verb.USE, target=TargetKind.ITEM_ROOM_OR_HELD,    # visible room item (no on_id) or held item
                 on=TargetKind.USE_ON),                                 # held item only: self, door of the room, person/creature in the room
))
MODE_CONTRACTS: Final[dict[GameMode, ModeContract]] = {GameMode.INTERACT: INTERACT}


def target_kind(verb: Verb, mode: GameMode = GameMode.INTERACT) -> TargetKind | None:
    """TargetKind of a verb in a Mode, or None if the verb does not belong to the Mode."""
    return next((c.target for c in MODE_CONTRACTS[mode].verbs if c.verb is verb), None)


def on_kind(verb: Verb, mode: GameMode = GameMode.INTERACT) -> TargetKind | None:
    """TargetKind of on_id for a verb in a Mode, or None if the verb takes no on_id."""
    return next((c.on for c in MODE_CONTRACTS[mode].verbs if c.verb is verb), None)


# 1.2 ActionProposal: structured player action proposed to the GameMaster. Not a Tick; no time cost.
class ActionProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    verb: Verb
    action_id: str = Field(..., min_length=1)
    target_id: str | None = None
    on_id: str | None = None  # USE of a held item only: self, door of the room, or entity in the room


# 1.3 ActionApplication: status + resulting GameState (mirror of World.TickApplication)
class ActionApplication(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    status: TickStatus
    state: GameState


def is_new_plausible_action(existed_in_initial_world: bool, gm_verdict: bool) -> bool:
    """True only when the action did not exist in the initial World and the GameMaster confirmed it is plausible."""
    return (not existed_in_initial_world) and gm_verdict

# 3. read_phase: clock read  -> phase of day
def read_phase(clock: GameClock) -> DayPhase:
    if 6 <= clock.hour < 12:
        return DayPhase.MORNING
    if 12 <= clock.hour < 18:
        return DayPhase.AFTERNOON
    if 18 <= clock.hour < 24:
        return DayPhase.EVENING
    return DayPhase.NIGHT

## 3.1 read_mode: current GameMode from the persisted state. Unknown string -> ValueError.
def read_mode(state: GameState) -> GameMode:
    return GameMode(state.mode)


## 4. validate_action: pure. Why this action cannot apply, or None. Never writes, never moves the clock.
def validate_action(state: GameState, proposal: ActionProposal) -> WhyDeny | None:
    world = state.world
    if world.run_end is not None:
        return WhyDeny.RUN_ENDED
    mode = read_mode(state)
    kind = target_kind(proposal.verb, mode)
    if kind is None:
        return WhyDeny.TARGET_NOT_FOUND  # verb not in Mode (unreachable while INTERACT holds every Verb)
    target, on, room = proposal.target_id, proposal.on_id, world.player_room
    if target is None:
        return WhyDeny.TARGET_NOT_FOUND  # every INTERACT verb requires a target
    if on is not None and on_kind(proposal.verb, mode) is None:
        return WhyDeny.TARGET_NOT_FOUND  # on_id only for USE
    if kind is TargetKind.DOOR:
        try:
            cross_door(world, target)  # pure probe: TARGET_NOT_FOUND / LOCKED
        except ActionDenied as error:
            return error.reason
        return None
    room_doors = {d.id for d in world.doors if room in d.rooms}
    room_items = {i.id for i in world.items if i.room == room}                      # hidden included
    visible_items = {i.id for i in world.items if i.room == room and not i.hidden}
    room_entities = {e.id for e in world.entities if e.room == room}                # hidden included
    visible_entities = {e.id for e in world.entities if e.room == room and not e.hidden}
    if kind is TargetKind.SEARCH_TARGET:
        ok = (target == room or target in WALL_TARGET_IDS or target in room_doors
              or target in room_items or target in room_entities)
    elif kind is TargetKind.ENTITY:
        ok = target in visible_entities  # a hidden entity is not a TALK target (glance and TALK agree)
    elif kind is TargetKind.ITEM_ROOM_OR_HELD:
        if target in world.inventory:
            ok = on is None or _use_on_fits(world, on)
        else:
            ok = target in visible_items and on is None  # room item: no on_id
    else:
        ok = False  # no other TargetKind is a primary target in INTERACT
    return None if ok else WhyDeny.TARGET_NOT_FOUND


def _use_on_fits(world: World, on_id: str) -> bool:
    """TargetKind.USE_ON: the player (self), a door of the current room, or a visible person/creature in it."""
    room = world.player_room
    if on_id == PLAYER_SELF_ID:
        return True
    if any(d.id == on_id and room in d.rooms for d in world.doors):
        return True
    return any(e.id == on_id and e.room == room and not e.hidden
               and e.species in (EntitySpecies.PERSON, EntitySpecies.CREATURE) for e in world.entities)


def _trigger_fits(state: GameState, trigger: RelationTrigger) -> bool:
    """Pure. A matched trigger's declared target_id / on_id re-checked against the current World with the
    validate_action rules for its verb (room lists, hidden, WALL aliases, USE on_id via _use_on_fits).
    Undeclared fields are not checked. Never writes."""
    if trigger.target_id is None:
        if trigger.on_id is None:
            return True
        return on_kind(trigger.verb, read_mode(state)) is not None and _use_on_fits(state.world, trigger.on_id)
    probe = ActionProposal(verb=trigger.verb, action_id=f"trigger:{trigger.relation_id}",
                           target_id=trigger.target_id, on_id=trigger.on_id)
    return validate_action(state, probe) is None


## 4.1 apply_action: pure. RUN_ENDED -> idempotency by action_id -> validate -> apply. No Tick, no clock.
def apply_action(state: GameState, proposal: ActionProposal) -> ActionApplication:
    if state.world.run_end is not None:
        raise ActionDenied(WhyDeny.RUN_ENDED)
    record = ActionRecord(action_id=proposal.action_id, verb=proposal.verb, target_id=proposal.target_id,
                          on_id=proposal.on_id)
    for applied in state.actions:
        if applied.action_id != record.action_id:
            continue
        status = TickStatus.DUPLICATE if applied == record else TickStatus.CONFLICT
        return ActionApplication(status=status, state=state)
    why = validate_action(state, proposal)
    if why is not None:
        raise ActionDenied(why)
    world = cross_door(state.world, proposal.target_id) if proposal.verb is Verb.MOVE and proposal.target_id is not None else state.world
    return ActionApplication(status=TickStatus.APPLIED,
                             state=state.model_copy(update={"world": world, "actions": (*state.actions, record)}))


## 4.2 apply_elapsed: the only play-loop path that applies a Tick. Elapsed real seconds (int >= 1,
## measured by the caller; never read here) * world.time_scale -> WORLD Tick -> World.apply_tick.
def apply_elapsed(world: World, real_seconds: int, tick_id: str) -> TickApplication:
    return world.apply_tick(make_world_tick(real_seconds, tick_id, world.time_scale))  # RUN_ENDED / DUPLICATE / CONFLICT


def record_elapsed(slot: SaveSlot, world: World, real_seconds: int, tick_id: str, data_dir: Path) -> TickApplication:
    """apply_elapsed + existing record_tick autosave. world must be the stored World of the slot."""
    application = apply_elapsed(world, real_seconds, tick_id)
    record_tick(slot, make_world_tick(real_seconds, tick_id, world.time_scale), application, data_dir)
    return application


## 5.1 check_phase: clock before + after -> warnings (never raises)
def check_phase(before: GameClock, after: GameClock) -> tuple[PlayerWarning, ...]:
    if read_phase(before) != read_phase(after):
        return (PlayerWarning(reason=WhyWarn.PHASE_CHANGED),)
    return ()

## 6. TurnResult: 
class TurnResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    
    status: TickStatus
    state: GameState
    warnings: tuple[PlayerWarning, ...]

## 7. run_turn(slot, state, proposal, data_dir) -> TurnResult: apply one action and autosave it.
## An action is not a Tick: the clock does not move, so no phase warning comes from an action.
def run_turn(slot: SaveSlot, state: GameState, proposal: ActionProposal, data_dir: Path) -> TurnResult:
    application = apply_action(state, proposal)  # raises RUN_ENDED / TARGET_NOT_FOUND / LOCKED before any write
    if application.status is not TickStatus.APPLIED:
        return TurnResult(status=application.status, state=state, warnings=())
    record_action(slot, application.state.actions[-1], application.state, data_dir)
    warnings = check_phase(state.world.clock, application.state.world.clock)
    return TurnResult(status=application.status, state=application.state, warnings=warnings)


def commit_approved_effect(
    world: World,
    cast: Cast,
    decision: EffectDecision,
) -> tuple[World, Cast]:
    """Only the GameMaster writes to World and Cast, and only after validation.
    Applies the Effect's typed WorldChanges in order (raises ActionDenied if one is illegal).
    Idempotent: if the effect is already applied, returns the same state. Pure: see commit_effect to save.
    effect_released (DISPARAR) is written first, then applied_effects grows: applied_effects ⊆ effect_released.
    If a change raises, nothing is returned, so the caller's World stays unchanged.
    """
    if not decision.approved:
        return world, cast
    effect_id = decision.proposal.effect_id
    if effect_id in world.applied_effects:
        return world, cast
    new_world = _release_effect(world, effect_id)
    for change in decision.proposal.changes:
        new_world = apply_world_change(new_world, change)
    new_world = World.model_validate({**_world_fields(new_world),
                                      "applied_effects": (*new_world.applied_effects, effect_id)})
    new_cast = notify_cast(cast, effect_id)
    return new_world, new_cast


def _world_fields(world: World) -> dict[str, object]:
    return {name: getattr(world, name) for name in World.model_fields}


def _release_effect(world: World, effect_id: str) -> World:
    """DISPARAR: record that the GameMaster enabled this Effect. Idempotent. Pure."""
    if effect_id in world.effect_released:
        return world
    return World.model_validate({**_world_fields(world), "effect_released": (*world.effect_released, effect_id)})


def record_run_end(world: World, result: RunEndResult) -> World:
    """Minimal registration of an already-evaluated end. Idempotent.
    Does not interfere with normal effect commits.
    """
    if world.run_end is not None:
        return world
    if result.effect_id in world.applied_effects:
        return world
    released = _release_effect(world, result.effect_id)  # DISPARAR first, then applied_effects + run_end
    return World.model_validate({
        **_world_fields(released),
        "applied_effects": (*released.applied_effects, result.effect_id),
        "run_end": result.kind,
    })


def veto_effect_changes(world: World, decision: EffectDecision) -> EffectDecision:
    """GameMaster World veto, the Effect analog of validate_action. Pure; never raises.
    An approved Effect whose changes do not fit the World is refused with the WhyDeny of veto_world_change
    (WALL cases are TARGET_NOT_FOUND); reason carries that WhyDeny value (EffectDecision.reason is str)."""
    if not decision.approved:
        return decision
    probe = world
    for change in decision.proposal.changes:
        why = veto_world_change(probe, change)
        if why is not None:
            return EffectDecision(proposal=decision.proposal, approved=False, reason=why.value)
        probe = apply_world_change(probe, change)
    return decision


## 7.1 Persisted GameMaster writes: commit in memory, then save the whole GameState
def commit_effect(slot: SaveSlot, state: GameState, decision: EffectDecision, data_dir: Path) -> GameState:
    world, cast = commit_approved_effect(state.world, state.cast, decision)
    if world is state.world and cast is state.cast:
        return state
    return record_state(slot, state.model_copy(update={"world": world, "cast": cast}), data_dir)


def end_run(slot: SaveSlot, state: GameState, result: RunEndResult, data_dir: Path) -> GameState:
    """Register ENDING / GAME_OVER and save. The slot stays loadable; end_game is the explicit wipe."""
    world = record_run_end(state.world, result)
    if world is state.world:
        return state
    return record_state(slot, state.model_copy(update={"world": world}), data_dir)


## 7.2 StepResult + play_step: one structured action through the whole circuit
class StepResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    status: TickStatus
    state: GameState
    warnings: tuple[PlayerWarning, ...] = ()
    new_flags: tuple[str, ...] = ()
    decisions: tuple[EffectDecision, ...] = ()
    run_end: RunEndResult | None = None


def play_step(
    slot: SaveSlot,
    state: GameState,
    module: Module,
    proposal: ActionProposal,
    data_dir: Path,
) -> StepResult:
    """Action (MOVE uses cross_door; no Tick, no clock) -> Flags (declared triggers) -> Progress proposes
    -> GameMaster validates and vetoes -> commit World/Cast -> Modifiers -> Unlocks -> optional run end
    -> save GameState. Deterministic: same state + same action = same result.
    """
    turn = run_turn(slot, state, proposal, data_dir)  # raises RUN_ENDED / ActionDenied
    if turn.status is not TickStatus.APPLIED:
        return StepResult(status=turn.status, state=state)
    world, pt, cast = turn.state.world, turn.state.playthrough, turn.state.cast
    action_no = len(turn.state.actions)  # action count, NOT len(world.applied_ticks)

    new_flags: list[str] = []
    for trigger in matching_triggers(module, proposal.verb, proposal.target_id, world, pt, proposal.on_id):
        if not _trigger_fits(turn.state, trigger):
            continue  # declared target/on_id does not fit the current World: no flag (action stays applied)
        flag = create_flag(pt, proposal.action_id, trigger_flag_id(trigger.relation_id), trigger.relation_id, True, action_no)
        if flag is not None:
            pt = consolidate_flag(pt, flag)
            new_flags.append(flag.id)

    decisions: list[EffectDecision] = []
    for proposal in propose_effects(pt, module.conditions, module.effects, world.applied_effects):
        decision = veto_effect_changes(world, validate_effect(proposal, pt))
        decisions.append(decision)
        if not decision.approved:
            continue
        if proposal.kind is EffectKind.MODIFIER:
            modifier_id, character_id = proposal.payload.split(":", 1)
            flag_id = next(f.id for f in pt.flags if f.relation_id == proposal.required_relation_id)
            # MODIFIER tracking lives in Playthrough.applied_modifiers, never in World
            pt = commit_modifier(pt, Modifier(id=modifier_id, character_id=character_id, source_flag_id=flag_id),
                                 proposal.effect_id)
            continue
        world, cast = commit_approved_effect(world, cast, decision)

    for modifier in available_modifiers(pt, module.modifier_declarations):
        pt = commit_modifier(pt, modifier)

    end = evaluate_run_end(pt, module.effects, world.applied_effects)
    if end is not None:
        world = record_run_end(world, end)
    for unlock in module.unlocks:
        pt = concretize_unlock(pt, unlock, world.run_end)

    saved = turn.state.model_copy(update={"world": world, "playthrough": pt, "cast": cast})
    if saved != turn.state:
        record_state(slot, saved, data_dir)
    return StepResult(
        status=turn.status, state=saved, warnings=turn.warnings,
        new_flags=tuple(new_flags), decisions=tuple(decisions), run_end=end,
    )


## 7.3 Descriptive Continuity JSON Trays (Golden Loop: Soft proposes, GameMaster validates and commits)
class ContinuityResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    state: GameState
    decision: ContinuityDecision


def apply_continuity_declaration(state: GameState, proposal: ContinuityDeclaration) -> ContinuityResult:
    """Pure validator/committer for declaring a descriptive continuity fact on GameState."""
    if state.world.run_end is not None:
        return ContinuityResult(
            state=state,
            decision=ContinuityDecision(
                status=ContinuityStatus.REJECTED,
                reason=WhyContinuityDeny.RUN_ENDED,
                subject_id=proposal.subject_id,
                key=proposal.key,
            ),
        )
    new_trays, decision = declare_fact(state.continuity, proposal)
    if decision.status is ContinuityStatus.APPLIED:
        return ContinuityResult(state=state.model_copy(update={"continuity": new_trays}), decision=decision)
    return ContinuityResult(state=state, decision=decision)


def apply_continuity_transition(state: GameState, proposal: ContinuityTransition) -> ContinuityResult:
    """Pure validator/committer for transitioning an existing descriptive continuity fact."""
    if state.world.run_end is not None:
        return ContinuityResult(
            state=state,
            decision=ContinuityDecision(
                status=ContinuityStatus.REJECTED,
                reason=WhyContinuityDeny.RUN_ENDED,
                subject_id=proposal.subject_id,
                key=proposal.key,
            ),
        )
    new_trays, decision = transition_fact(state.continuity, proposal)
    if decision.status is ContinuityStatus.APPLIED:
        return ContinuityResult(state=state.model_copy(update={"continuity": new_trays}), decision=decision)
    return ContinuityResult(state=state, decision=decision)


def apply_scene_advance(
    state: GameState,
    context: str | None = None,
    subject_ids: tuple[str, ...] | None = None,
) -> ContinuityResult:
    """Pure scene/context advance: expires matching scene-scoped facts while keeping run-scoped facts."""
    if state.world.run_end is not None:
        return ContinuityResult(
            state=state,
            decision=ContinuityDecision(
                status=ContinuityStatus.REJECTED,
                reason=WhyContinuityDeny.RUN_ENDED,
            ),
        )
    new_trays, decision = advance_scene_continuity(state.continuity, context=context, subject_ids=subject_ids)
    if decision.status is ContinuityStatus.APPLIED:
        return ContinuityResult(state=state.model_copy(update={"continuity": new_trays}), decision=decision)
    return ContinuityResult(state=state, decision=decision)


def record_continuity_declaration(
    slot: SaveSlot,
    state: GameState,
    proposal: ContinuityDeclaration,
    data_dir: Path,
) -> ContinuityResult:
    """Validate a continuity declaration and persist the updated GameState if applied."""
    result = apply_continuity_declaration(state, proposal)
    if result.decision.status is ContinuityStatus.APPLIED:
        record_state(slot, result.state, data_dir)
    return result


def record_continuity_transition(
    slot: SaveSlot,
    state: GameState,
    proposal: ContinuityTransition,
    data_dir: Path,
) -> ContinuityResult:
    """Validate a continuity transition and persist the updated GameState if applied."""
    result = apply_continuity_transition(state, proposal)
    if result.decision.status is ContinuityStatus.APPLIED:
        record_state(slot, result.state, data_dir)
    return result


def record_scene_advance(
    slot: SaveSlot,
    state: GameState,
    data_dir: Path,
    context: str | None = None,
    subject_ids: tuple[str, ...] | None = None,
) -> ContinuityResult:
    """Advance scene continuity and persist the updated GameState if any scene facts cleared."""
    result = apply_scene_advance(state, context=context, subject_ids=subject_ids)
    if result.decision.status is ContinuityStatus.APPLIED:
        record_state(slot, result.state, data_dir)
    return result

# 8. Tests
def veto_unknown_name(pov: PlayerPOV, name: str) -> bool:
    """True if the Player has never been introduced to this name. Pure."""
    return not any(i.kind == "name" and i.key == f"name:{name}" for i in pov.items)


def veto_unvisited_room(pov: PlayerPOV, room_id: str) -> bool:
    """True if the Player has never visited this room. Pure."""
    return not any(i.kind == "room" and i.key == f"room:{room_id}" for i in pov.items)


def veto_treat_as_permanent(pov: PlayerPOV, item_key: str) -> bool:
    """True if the item is known but its marker is not permanent (still in a window or irrelevant).
    GameMaster uses this to veto narration that treats a windowed fact as permanent.
    Pure. Zero write to World.
    """
    item = next((i for i in pov.items if i.key == item_key), None)
    if item is None:
        return True  # unknown → veto
    return item.marker.tag != "permanent"


def veto_gross_causality(pov: PlayerPOV, known_relation_id: str, claimed_before: bool) -> bool:
    """Minimal gross inversion check. If the Player knows the relation and the claim
    inverts a known order, veto. For this increment: if relation is known and claim
    says it happened before the Player's knowledge window, veto.
    Pure.
    """
    item = next((i for i in pov.items if i.key == f"relation:{known_relation_id}"), None)
    if item is None:
        return False  # Player does not know it → not a known-causality inversion
    # If the item has a valid_from and the claim asserts it was true before that, veto
    if claimed_before and item.marker.valid_from is not None:
        return True
    return False


def run_game_master_kernel_tests() -> None:
    from .World import Item, Entity
    # Mode: one Mode, read from the persisted state; unknown string rejected
    assert len(GameMode) == 1 and GameMode.INTERACT.value == "interact"
    base = compose_world(make_game_clock(1, 11, 30), rooms=("start",), doors=(), player_room="start")
    assert read_mode(GameState(world=base)) is GameMode.INTERACT
    for unknown in ("explore", "", "INTERACT"):
        try:
            read_mode(GameState(world=base, mode=unknown))
            raise AssertionError(f"accepted mode {unknown!r}")
        except ValueError:
            pass
    # contract: every Verb exactly once, closed TargetKind per verb
    assert [c.verb for c in INTERACT.verbs] == [Verb.MOVE, Verb.SEARCH, Verb.TALK, Verb.USE]
    assert len(INTERACT.verbs) == len(Verb) == 4 and set(c.verb for c in INTERACT.verbs) == set(Verb)
    assert {v: target_kind(v) for v in Verb} == {
        Verb.MOVE: TargetKind.DOOR, Verb.SEARCH: TargetKind.SEARCH_TARGET, Verb.TALK: TargetKind.ENTITY,
        Verb.USE: TargetKind.ITEM_ROOM_OR_HELD}
    assert {v: on_kind(v) for v in Verb} == {Verb.MOVE: None, Verb.SEARCH: None, Verb.TALK: None, Verb.USE: TargetKind.USE_ON}
    assert ActionProposal(verb=Verb.USE, action_id="a").on_id is None
    for bad in ({"verb": Verb.TALK, "action_id": ""}, {"verb": "talk", "action_id": "a"},
                {"verb": Verb.USE, "action_id": "a", "on_id": 3},
                {"verb": Verb.TALK, "action_id": "a", "extra": 1}, {"verb": Verb.TALK}):
        try:
            ActionProposal(**bad)  # type: ignore[arg-type]
            raise AssertionError(f"accepted {bad}")
        except ValueError:
            pass

    # phase borders
    for hour, phase in ((5, DayPhase.NIGHT), (6, DayPhase.MORNING),
                        (11, DayPhase.MORNING), (12, DayPhase.AFTERNOON),
                        (17, DayPhase.AFTERNOON), (18, DayPhase.EVENING),
                        (23, DayPhase.EVENING), (0, DayPhase.NIGHT)):
        assert read_phase(make_game_clock(1, hour, 0)) == phase, f"phase at {hour}h"

    # time is only the WORLD clock: apply_elapsed scales real seconds by world.time_scale
    one = apply_elapsed(base, 1, "w0")  # 1 real s * 18 = 18 game s
    assert one.status is TickStatus.APPLIED and one.world.clock == make_game_clock(1, 11, 30, 18)
    assert one.world.applied_ticks[-1].amount == 18 and base.time_scale == 18
    hour_later = apply_elapsed(base, 200, "w1")  # 200 real s * 18 = 3600 game s
    assert hour_later.world.clock == make_game_clock(1, 12, 30)
    assert check_phase(base.clock, hour_later.world.clock) == (PlayerWarning(reason=WhyWarn.PHASE_CHANGED),)
    assert check_phase(base.clock, one.world.clock) == ()
    assert apply_elapsed(hour_later.world, 200, "w1").status is TickStatus.DUPLICATE
    assert apply_elapsed(hour_later.world, 201, "w1").status is TickStatus.CONFLICT
    fast = base.model_copy(update={"time_scale": 60})
    assert apply_elapsed(fast, 1, "w2").world.clock == make_game_clock(1, 11, 31)
    for bad_real in (0, -1, True):
        try:
            apply_elapsed(base, bad_real, "w3")  # type: ignore[arg-type]
            raise AssertionError(f"accepted real_seconds {bad_real!r}")
        except ValueError:
            pass
    try:
        apply_elapsed(base.model_copy(update={"run_end": "ENDING"}), 1, "w4")
        raise AssertionError("expected RUN_ENDED")
    except ActionDenied as error:
        assert error.reason is WhyDeny.RUN_ENDED

    # apply_action: INTERACT target checks; no Tick, no clock
    doors = (
        Door(id="cellar_door", rooms=("hall", "cellar"), locked=True, key_id="old key"),
        Door(id="garden_door", rooms=("garden", "hall")),
        Door(id="back_door", rooms=("cellar", "garden")),
    )
    from .World import ItemSpecies
    house = compose_world(make_game_clock(1, 10, 0), rooms=("hall", "cellar", "garden"), doors=doors, player_room="hall",
                          items=(Item(id="lamp", room="hall"), Item(id="coin"), Item(id="rose", room="garden"),
                                 Item(id="crumb", room="hall", hidden=True),
                                 Item(id="chest", room="hall", species=ItemSpecies.FURNITURE)),
                          inventory=("coin",),
                          entities=(Entity(id="npc", room="hall"), Entity(id="cat", room="garden"),
                                    Entity(id="mouse", room="hall", species=EntitySpecies.CREATURE),
                                    Entity(id="statue", room="hall", species=EntitySpecies.FURNITURE),
                                    Entity(id="spy", room="hall", hidden=True)))
    hs = GameState(world=house)
    for i, (verb, target, on) in enumerate((
        (Verb.SEARCH, "hall", None),            # floor = current room id
        (Verb.SEARCH, "wall", None),            # wall/walls always valid, no WALL item declared
        (Verb.SEARCH, "walls", None),
        (Verb.SEARCH, "garden_door", None),     # door of the room
        (Verb.SEARCH, "cellar_door", None),     # locked door of the room is still searchable
        (Verb.SEARCH, "lamp", None),            # item in the room
        (Verb.SEARCH, "chest", None),           # furniture item
        (Verb.SEARCH, "crumb", None),           # hidden item: searchable by id even though glance hides it
        (Verb.SEARCH, "npc", None),             # entity in the room
        (Verb.TALK, "npc", None),
        (Verb.TALK, "mouse", None),
        (Verb.USE, "lamp", None),               # visible room item, no on_id
        (Verb.USE, "coin", None),               # held item, on_id optional
        (Verb.USE, "coin", "self"),
        (Verb.USE, "coin", "npc"),              # person in the room
        (Verb.USE, "coin", "mouse"),            # creature in the room
        (Verb.USE, "coin", "cellar_door"),      # door of the room
        (Verb.MOVE, "garden_door", None),
    )):
        proposal = ActionProposal(verb=verb, action_id=f"v{i}", target_id=target, on_id=on)
        assert validate_action(hs, proposal) is None, (verb, target, on)
        app = apply_action(hs, proposal)
        # action does not advance the clock and is not a Tick
        assert app.status is TickStatus.APPLIED and app.state.world.clock == house.clock
        assert app.state.world.applied_ticks == () and app.state.actions == (
            ActionRecord(action_id=f"v{i}", verb=verb, target_id=target, on_id=on),)
        assert apply_action(hs, proposal) == app  # deterministic
        assert app.state.world.player_room == ("garden" if verb is Verb.MOVE else "hall")
        if verb is not Verb.MOVE:
            assert app.state.world == house  # only MOVE changes the World (cross_door)
    # bad targets: denied before any write
    for verb, target, on, reason in (
        (Verb.SEARCH, None, None, WhyDeny.TARGET_NOT_FOUND),          # SEARCH target always required
        (Verb.SEARCH, "garden", None, WhyDeny.TARGET_NOT_FOUND),      # another room is not the floor
        (Verb.SEARCH, "rose", None, WhyDeny.TARGET_NOT_FOUND),        # item in another room
        (Verb.SEARCH, "coin", None, WhyDeny.TARGET_NOT_FOUND),        # held item is not in the room
        (Verb.SEARCH, "cat", None, WhyDeny.TARGET_NOT_FOUND),         # entity in another room
        (Verb.SEARCH, "back_door", None, WhyDeny.TARGET_NOT_FOUND),   # door of another room
        (Verb.SEARCH, "ghost", None, WhyDeny.TARGET_NOT_FOUND),
        (Verb.SEARCH, "self", None, WhyDeny.TARGET_NOT_FOUND),
        (Verb.SEARCH, "wall", "npc", WhyDeny.TARGET_NOT_FOUND),       # on_id only for USE
        (Verb.TALK, None, None, WhyDeny.TARGET_NOT_FOUND),            # TALK target required
        (Verb.TALK, "lamp", None, WhyDeny.TARGET_NOT_FOUND),          # item is not an entity
        (Verb.TALK, "cat", None, WhyDeny.TARGET_NOT_FOUND),           # entity in another room
        (Verb.TALK, "spy", None, WhyDeny.TARGET_NOT_FOUND),           # hidden entity: not a TALK target
        (Verb.TALK, "npc", "self", WhyDeny.TARGET_NOT_FOUND),         # on_id only for USE
        (Verb.USE, None, None, WhyDeny.TARGET_NOT_FOUND),
        (Verb.USE, "lamp", "npc", WhyDeny.TARGET_NOT_FOUND),          # room item: on_id must be None
        (Verb.USE, "lamp", "self", WhyDeny.TARGET_NOT_FOUND),
        (Verb.USE, "crumb", None, WhyDeny.TARGET_NOT_FOUND),          # hidden room item is not a USE target
        (Verb.USE, "rose", None, WhyDeny.TARGET_NOT_FOUND),           # item in another room
        (Verb.USE, "npc", None, WhyDeny.TARGET_NOT_FOUND),            # entity is not an item
        (Verb.USE, "garden_door", None, WhyDeny.TARGET_NOT_FOUND),    # door is not an item
        (Verb.USE, "ghost", None, WhyDeny.TARGET_NOT_FOUND),
        (Verb.USE, "coin", "ghost", WhyDeny.TARGET_NOT_FOUND),        # unknown on_id
        (Verb.USE, "coin", "cat", WhyDeny.TARGET_NOT_FOUND),          # entity in another room
        (Verb.USE, "coin", "back_door", WhyDeny.TARGET_NOT_FOUND),    # door of another room
        (Verb.USE, "coin", "statue", WhyDeny.TARGET_NOT_FOUND),       # furniture entity: not person/creature
        (Verb.USE, "coin", "spy", WhyDeny.TARGET_NOT_FOUND),          # hidden entity
        (Verb.USE, "coin", "lamp", WhyDeny.TARGET_NOT_FOUND),         # item is not a USE_ON target
        (Verb.USE, "coin", "hall", WhyDeny.TARGET_NOT_FOUND),         # room is not a USE_ON target
        (Verb.MOVE, None, None, WhyDeny.TARGET_NOT_FOUND),
        (Verb.MOVE, "back_door", None, WhyDeny.TARGET_NOT_FOUND),     # door not in this room
        (Verb.MOVE, "nope", None, WhyDeny.TARGET_NOT_FOUND),
        (Verb.MOVE, "garden_door", "self", WhyDeny.TARGET_NOT_FOUND), # on_id only for USE
        (Verb.MOVE, "cellar_door", None, WhyDeny.LOCKED),
    ):
        proposal = ActionProposal(verb=verb, action_id="bad", target_id=target, on_id=on)
        assert validate_action(hs, proposal) is reason, (verb, target, on)
        try:
            apply_action(hs, proposal)
            raise AssertionError(f"expected {reason.value} for {verb.value} {target}")
        except ActionDenied as error:
            assert error.reason is reason
    # _trigger_fits: a matched trigger's declared target/on_id re-checked with the validate_action rules
    for fits, verb, target, on in (
        (True, Verb.SEARCH, "hall", None), (True, Verb.SEARCH, "wall", None), (True, Verb.SEARCH, "walls", None),
        (True, Verb.SEARCH, "cellar_door", None), (True, Verb.SEARCH, "chest", None),
        (True, Verb.SEARCH, "crumb", None), (True, Verb.SEARCH, "spy", None),     # hidden: SEARCH target stays
        (True, Verb.TALK, "npc", None), (True, Verb.TALK, "mouse", None),
        (True, Verb.USE, "lamp", None), (True, Verb.USE, "coin", "npc"), (True, Verb.USE, "coin", "cellar_door"),
        (True, Verb.USE, None, "mouse"), (True, Verb.USE, None, "self"), (True, Verb.MOVE, "garden_door", None),
        (True, Verb.TALK, None, None),                                          # nothing declared: nothing to check
        (False, Verb.SEARCH, "garden", None), (False, Verb.SEARCH, "rose", None), (False, Verb.SEARCH, "coin", None),
        (False, Verb.TALK, "spy", None), (False, Verb.TALK, "cat", None), (False, Verb.TALK, "lamp", None),
        (False, Verb.USE, "crumb", None), (False, Verb.USE, "rose", None), (False, Verb.USE, "lamp", "npc"),
        (False, Verb.USE, "coin", "statue"), (False, Verb.USE, "coin", "spy"), (False, Verb.USE, "coin", "cat"),
        (False, Verb.USE, None, "statue"), (False, Verb.USE, None, "back_door"),
        (False, Verb.MOVE, "back_door", None), (False, Verb.MOVE, "cellar_door", None),  # other room / LOCKED
        (False, Verb.TALK, "npc", "self"),                                       # on_id only for USE
    ):
        from .Module import RelationTrigger as _Trigger
        trig = _Trigger(relation_id="r", verb=verb, target_id=target, on_id=on)
        assert _trigger_fits(hs, trig) is fits, (verb, target, on)
        assert _trigger_fits(hs, trig) is fits and hs.world == house  # pure
    # idempotency by action_id: same payload DUPLICATE, different payload CONFLICT; never applied_ticks
    talk = ActionProposal(verb=Verb.TALK, action_id="a1", target_id="npc")
    s1 = apply_action(hs, talk).state
    dup = apply_action(s1, talk)
    assert dup.status is TickStatus.DUPLICATE and dup.state is s1
    for clash in (ActionProposal(verb=Verb.SEARCH, action_id="a1", target_id="npc"),
                  ActionProposal(verb=Verb.USE, action_id="a1", target_id="lamp"),
                  ActionProposal(verb=Verb.TALK, action_id="a1", target_id="mouse")):
        conflict = apply_action(s1, clash)
        assert conflict.status is TickStatus.CONFLICT and conflict.state is s1
    assert s1.actions == (ActionRecord(action_id="a1", verb=Verb.TALK, target_id="npc"),) and s1.world.applied_ticks == ()
    # idempotency covers on_id: same full payload DUPLICATE; other on_id (or none) CONFLICT
    use_self = ActionProposal(verb=Verb.USE, action_id="u1", target_id="coin", on_id="self")
    su = apply_action(hs, use_self).state
    assert su.actions[-1] == ActionRecord(action_id="u1", verb=Verb.USE, target_id="coin", on_id="self")
    assert apply_action(su, use_self).status is TickStatus.DUPLICATE
    for clash in (ActionProposal(verb=Verb.USE, action_id="u1", target_id="coin", on_id="npc"),
                  ActionProposal(verb=Verb.USE, action_id="u1", target_id="coin")):
        conflict = apply_action(su, clash)
        assert conflict.status is TickStatus.CONFLICT and conflict.state is su
    # RUN_ENDED first, for every verb, even a replayed id
    ended_state = s1.model_copy(update={"world": s1.world.model_copy(update={"run_end": "ENDING"})})
    for proposal in (talk, ActionProposal(verb=Verb.SEARCH, action_id="z"),
                     ActionProposal(verb=Verb.MOVE, action_id="z", target_id="garden_door")):
        assert validate_action(ended_state, proposal) is WhyDeny.RUN_ENDED
        try:
            apply_action(ended_state, proposal)
            raise AssertionError("expected RUN_ENDED")
        except ActionDenied as error:
            assert error.reason is WhyDeny.RUN_ENDED

    # run_turn: action -> autosave; clock never moves from an action
    with tempfile.TemporaryDirectory() as temp:
        data_dir = Path(temp)
        slot = SaveSlot(player_id="jon", playthrough_id="run")
        new_game(slot, house, data_dir)
        touch = ActionProposal(verb=Verb.USE, action_id="r1", target_id="lamp")
        played = run_turn(slot, hs, touch, data_dir)
        assert played.status is TickStatus.APPLIED and played.warnings == ()
        assert played.state.world.clock == house.clock and played.state.world.applied_ticks == ()
        assert load_state(slot, data_dir) == played.state
        again = run_turn(slot, played.state, touch, data_dir)
        assert again.status is TickStatus.DUPLICATE and again.state == played.state and again.warnings == ()
        clash = run_turn(slot, played.state, ActionProposal(verb=Verb.TALK, action_id="r1", target_id="npc"), data_dir)
        assert clash.status is TickStatus.CONFLICT and clash.state == played.state
        assert load_state(slot, data_dir) == played.state
        ghost = SaveSlot(player_id="ghost", playthrough_id="run")
        try:
            run_turn(ghost, hs, ActionProposal(verb=Verb.TALK, action_id="g1", target_id="npc"), data_dir)
            raise AssertionError("expected slot_not_found")
        except SaveError as error:
            assert error.reason is WhySaveFail.SLOT_NOT_FOUND
        # MOVE: the exit is the object of the verb; goes through cross_door
        walked = run_turn(slot, played.state, ActionProposal(verb=Verb.MOVE, action_id="m1", target_id="garden_door"), data_dir)
        assert walked.state.world.player_room == "garden" and walked.state.world.clock == house.clock
        assert load_state(slot, data_dir) == walked.state
        back = run_turn(slot, walked.state, ActionProposal(verb=Verb.MOVE, action_id="m2", target_id="garden_door"), data_dir)
        assert back.state.world.player_room == "hall"
        for verb, target, reason in ((Verb.MOVE, "cellar_door", WhyDeny.LOCKED),
                                     (Verb.MOVE, "back_door", WhyDeny.TARGET_NOT_FOUND),
                                     (Verb.TALK, "garden_door", WhyDeny.TARGET_NOT_FOUND)):
            try:
                run_turn(slot, back.state, ActionProposal(verb=verb, action_id="m3", target_id=target), data_dir)
                raise AssertionError(f"expected {reason.value}")
            except ActionDenied as error:
                assert error.reason is reason
        assert load_state(slot, data_dir) == back.state
        # elapsed real time is the only clock path; actions keep working after it
        timed = record_elapsed(slot, back.state.world, 1, "e1", data_dir)
        assert timed.world.clock == make_game_clock(1, 10, 0, 18)
        state_t = back.state.model_copy(update={"world": timed.world})
        assert load_state(slot, data_dir) == state_t
        assert record_elapsed(slot, timed.world, 1, "e1", data_dir).status is TickStatus.DUPLICATE
        after = run_turn(slot, state_t, ActionProposal(verb=Verb.SEARCH, action_id="s1", target_id="hall"), data_dir)
        assert after.state.world.clock == make_game_clock(1, 10, 0, 18)
        assert len(after.state.actions) == 4 and len(after.state.world.applied_ticks) == 1  # r1 m1 m2 s1 + one WORLD tick
        assert load_state(slot, data_dir) == after.state

    # --- Incremento 4: POV vetoes (pure, no World write) ---
    from .Playthrough import (
        build_player_pov,
        Playthrough,
        Relation,
        create_flag,
        consolidate_flag,
        TimeAffect,
        Modifier,
        commit_modifier,
    )
    rel_v = Relation(id="rv", subject="Jogador", predicate="VISITOU", object="porão")
    pt0 = Playthrough(relations=(rel_v,))
    fv = create_flag(pt0, "av", "fv", "rv", True, consolidated_at_tick=5)
    pt1 = consolidate_flag(pt0, fv)
    pt2 = commit_modifier(pt1, Modifier(id="envenenado", character_id="Jogador", source_flag_id=fv.id))
    affect = TimeAffect(source="envenenado", target="room:porão", operation="shorten", value=7)
    pov = build_player_pov(pt2, current_tick=6, time_affects=(affect,))
    # room is known and in window → treating as permanent is vetoed
    assert veto_treat_as_permanent(pov, "room:porão") is True
    # unknown room vetoed
    assert veto_unvisited_room(pov, "sótão") is True
    # known room not vetoed as unvisited
    assert veto_unvisited_room(pov, "porão") is False
    # at tick 8 room gone → unvisited
    pov_gone = build_player_pov(pt2, current_tick=8, time_affects=(affect,))
    assert veto_unvisited_room(pov_gone, "porão") is True

    # --- Vertical slice: the Stage 1 + Stage 2 circuit holds ---
    from .World import Item, WorldChange, WorldOp
    from .Playthrough import Condition, Effect, Unlock, propose_effects as _propose
    from .Cast import Cast as _Cast
    with tempfile.TemporaryDirectory() as temp:
        data_dir = Path(temp)
        slot = SaveSlot(player_id="jon", playthrough_id="slice")
        doors = (Door(id="d1", rooms=("hall", "cellar"), locked=True, key_id="key"),)
        world0 = compose_world(make_game_clock(1, 9, 0), ("hall", "cellar"), doors, "hall",
                               items=(Item(id="key", room="hall"),))
        rel = Relation(id="ra", subject="Jogador", predicate="ENCONTROU", object="key")
        pt = Playthrough(relations=(rel,))
        new_game(slot, world0, data_dir, pt)
        t1 = run_turn(slot, GameState(world=world0, playthrough=pt), ActionProposal(verb=Verb.SEARCH, action_id="t1", target_id="hall"), data_dir)
        pt = consolidate_flag(pt, create_flag(pt, "t1", "fa", "ra", True, 1))
        state = record_state(slot, t1.state.model_copy(update={"playthrough": pt, "cast": _Cast()}), data_dir)
        effect = Effect(id="e1", required_relation_id="ra", payload="take key",
                        changes=(WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key"),))
        decision = validate_effect(_propose(pt, (Condition(id="c1", required_relation_id="ra"),), (effect,), ())[0], pt)
        state = commit_effect(slot, state, decision, data_dir)
        assert state.world.inventory == ("key",) and state.cast.notifications == ("e1",)
        assert commit_effect(slot, state, decision, data_dir) == state  # idempotent
        # bug 1: the next turn after a committed Effect no longer raises world_mismatch
        t2 = run_turn(slot, state, ActionProposal(verb=Verb.MOVE, action_id="t2", target_id="d1"), data_dir)
        assert t2.status is TickStatus.APPLIED and t2.state.world.player_room == "cellar"
        assert t2.state.world.doors[0].locked is False  # the key opened it and it stays open
        # bug 2: Playthrough and Cast survive save/load
        loaded = load_state(slot, data_dir)
        assert loaded.world == t2.state.world and loaded.playthrough == pt and loaded.cast == state.cast
        # illegal change is vetoed by the GameMaster, never committed
        bad = Effect(id="e2", required_relation_id="ra", payload="x",
                     changes=(WorldChange(op=WorldOp.REMOVE_INVENTORY, target_id="ghost"),))
        bad_dec = validate_effect(_propose(pt, (Condition(id="c1", required_relation_id="ra"),), (bad,), ())[0], pt)
        assert veto_effect_changes(loaded.world, bad_dec).approved is False
        assert veto_effect_changes(loaded.world, bad_dec).reason == WhyDeny.TARGET_NOT_FOUND.value
        # bug 4: after ENDING the run refuses turns, consumes no time, slot stays loadable
        ended = end_run(slot, loaded, RunEndResult(kind="ENDING", effect_id="end1"), data_dir)
        assert ended.world.run_end == "ENDING"
        for verb, target in ((Verb.MOVE, "d1"), (Verb.TALK, None)):
            try:
                run_turn(slot, ended, ActionProposal(verb=verb, action_id="t3", target_id=target), data_dir)
                raise AssertionError("expected RUN_ENDED")
            except ActionDenied as error:
                assert error.reason is WhyDeny.RUN_ENDED
        assert load_state(slot, data_dir) == ended
        assert end_run(slot, ended, RunEndResult(kind="ENDING", effect_id="end1"), data_dir) == ended
        # a fresh save of an ended World also refuses (old 4b case)
        other = SaveSlot(player_id="jon", playthrough_id="slice2")
        new_game(other, ended.world, data_dir)
        try:
            run_turn(other, GameState(world=ended.world), ActionProposal(verb=Verb.TALK, action_id="t9"), data_dir)
            raise AssertionError("expected RUN_ENDED")
        except ActionDenied as error:
            assert error.reason is WhyDeny.RUN_ENDED

    run_use_search_kernel_tests()
    print("GameMaster kernel OK")


def run_use_search_kernel_tests() -> None:
    """Minimal World: held USE + on_id, SEARCH without target, SEARCH wall/walls through play_step."""
    from .World import Item, Entity, WorldChange, WorldOp
    from .Playthrough import Relation, Condition, Effect
    from .Module import RelationTrigger
    doors = (Door(id="d", rooms=("cell", "yard")),)
    world = compose_world(make_game_clock(2, 8, 0), ("cell", "yard"), doors, "cell",
                          items=(Item(id="rag"), Item(id="stone", room="cell")), inventory=("rag",),
                          entities=(Entity(id="rat", room="cell", species=EntitySpecies.CREATURE),))
    st = GameState(world=world)
    for i, on in enumerate(("self", "rat", "d")):
        app = apply_action(st, ActionProposal(verb=Verb.USE, action_id=f"m{i}", target_id="rag", on_id=on))
        assert app.status is TickStatus.APPLIED and app.state.world == world  # trigger-less: World unchanged
        assert app.state.actions[-1].on_id == on
    for proposal in (ActionProposal(verb=Verb.USE, action_id="mx", target_id="rag", on_id="ghost"),
                     ActionProposal(verb=Verb.SEARCH, action_id="sx")):
        assert validate_action(st, proposal) is WhyDeny.TARGET_NOT_FOUND
        try:
            apply_action(st, proposal)
            raise AssertionError(f"expected TARGET_NOT_FOUND for {proposal}")
        except ActionDenied as error:
            assert error.reason is WhyDeny.TARGET_NOT_FOUND

    base = dict(id="m", title="Test", clock=make_game_clock(2, 8, 0), rooms=("cell", "yard"), doors=doors,
                player_room="cell", items=(Item(id="rag"), Item(id="stone", room="cell")), inventory=("rag",),
                entities=(Entity(id="rat", room="cell", species=EntitySpecies.CREATURE),))
    with tempfile.TemporaryDirectory() as temp:
        data_dir = Path(temp)
        # no wall item declared, no trigger: APPLIED, no flags, no Effect, World unchanged
        bare = Module(**base)
        slot = SaveSlot(player_id="jon", playthrough_id="bare")
        s0 = bootstrap(bare)
        new_game(slot, s0.world, data_dir, s0.playthrough, s0.cast, s0.mode)
        cur = s0
        for i, alias in enumerate(("wall", "walls")):
            step = play_step(slot, cur, bare, ActionProposal(verb=Verb.SEARCH, action_id=f"w{i}", target_id=alias), data_dir)
            assert step.status is TickStatus.APPLIED and step.new_flags == () and step.decisions == ()
            assert step.state.world == s0.world and step.state.playthrough == s0.playthrough
            cur = step.state
        assert len(cur.actions) == 2 and load_state(slot, data_dir) == cur
        # a wall trigger matches either alias; on_id flows to matching_triggers
        walled = Module(**base,
                        relations=(Relation(id="rw", subject="Jogador", predicate="ACHOU", object="crack"),
                                   Relation(id="ru", subject="Jogador", predicate="USOU", object="rag")),
                        conditions=(Condition(id="cw", required_relation_id="rw"),),
                        effects=(Effect(id="ew", required_relation_id="rw", payload="a crack in the wall",
                                        changes=(WorldChange(op=WorldOp.MOVE_ITEM, target_id="stone", room="yard"),)),),
                        triggers=(RelationTrigger(relation_id="rw", verb=Verb.SEARCH, room="cell", target_id="wall"),
                                  RelationTrigger(relation_id="ru", verb=Verb.USE, target_id="rag", on_id="rat")))
        for i, alias in enumerate(("walls", "wall")):
            wslot = SaveSlot(player_id="jon", playthrough_id=f"walled{i}")
            ws = bootstrap(walled)
            new_game(wslot, ws.world, data_dir, ws.playthrough, ws.cast, ws.mode)
            step = play_step(wslot, ws, walled, ActionProposal(verb=Verb.SEARCH, action_id="w1", target_id=alias), data_dir)
            assert step.new_flags == ("flag:rw",) and [d.approved for d in step.decisions] == [True]
            assert next(i for i in step.state.world.items if i.id == "stone").room == "yard"
            self_use = play_step(wslot, step.state, walled,
                                 ActionProposal(verb=Verb.USE, action_id="u1", target_id="rag", on_id="self"), data_dir)
            assert self_use.new_flags == ()  # trigger declares on_id=rat
            rat_use = play_step(wslot, self_use.state, walled,
                                ActionProposal(verb=Verb.USE, action_id="u2", target_id="rag", on_id="rat"), data_dir)
            assert rat_use.new_flags == ("flag:ru",)
            assert rat_use.state.world.clock == ws.world.clock and rat_use.state.world.applied_ticks == ()
        # WALL veto through the GameMaster: an Effect that would hold a WALL or put a second WALL in a room
        # is refused with WhyDeny.TARGET_NOT_FOUND; play_step does not raise and the World is unchanged.
        from .World import ItemSpecies
        walls = (Item(id="cell_wall", room="cell", species=ItemSpecies.WALL),
                 Item(id="yard_wall", room="yard", species=ItemSpecies.WALL))
        bad_walls = Module(**{**base, "items": (*base["items"], *walls)},
                           relations=(Relation(id="rw", subject="Jogador", predicate="ACHOU", object="crack"),),
                           conditions=(Condition(id="cw", required_relation_id="rw"),),
                           effects=(Effect(id="e_hold_wall", required_relation_id="rw", payload="x",
                                           changes=(WorldChange(op=WorldOp.ADD_INVENTORY, target_id="cell_wall"),)),
                                    Effect(id="e_second_wall", required_relation_id="rw", payload="y",
                                           changes=(WorldChange(op=WorldOp.MOVE_ITEM, target_id="yard_wall", room="cell"),))),
                           triggers=(RelationTrigger(relation_id="rw", verb=Verb.SEARCH, room="cell", target_id="wall"),))
        bslot = SaveSlot(player_id="jon", playthrough_id="badwalls")
        bs = bootstrap(bad_walls)
        new_game(bslot, bs.world, data_dir, bs.playthrough, bs.cast, bs.mode)
        vetoed = play_step(bslot, bs, bad_walls, ActionProposal(verb=Verb.SEARCH, action_id="b1", target_id="walls"), data_dir)
        assert vetoed.status is TickStatus.APPLIED and vetoed.new_flags == ("flag:rw",)
        assert [(d.proposal.effect_id, d.approved, d.reason) for d in vetoed.decisions] == [
            ("e_hold_wall", False, WhyDeny.TARGET_NOT_FOUND.value), ("e_second_wall", False, WhyDeny.TARGET_NOT_FOUND.value)]
        assert vetoed.state.world == bs.world and vetoed.state.world.inventory == ("rag",)
        assert vetoed.state.world.effect_released == () and vetoed.state.world.applied_effects == ()
        assert load_state(bslot, data_dir) == vetoed.state
        # a matched trigger whose declared target no longer fits the current World is skipped: no flag,
        # no Effect, effect_released not written; the applied action is unchanged. matching_triggers only
        # passes triggers equal to an already-validated proposal, so the probe injects the mismatch.
        stray = Module(**{**base, "items": (*base["items"], Item(id="pebble", room="yard"))},
                       relations=(Relation(id="rx", subject="Jogador", predicate="ACHOU", object="pebble"),),
                       conditions=(Condition(id="cx", required_relation_id="rx"),),
                       effects=(Effect(id="ex", required_relation_id="rx", payload="pebble pocketed",
                                       changes=(WorldChange(op=WorldOp.ADD_INVENTORY, target_id="pebble"),)),),
                       triggers=(RelationTrigger(relation_id="rx", verb=Verb.SEARCH, target_id="pebble"),))
        xslot = SaveSlot(player_id="jon", playthrough_id="stray")
        xs = bootstrap(stray)
        new_game(xslot, xs.world, data_dir, xs.playthrough, xs.cast, xs.mode)
        scope = globals()
        real_matching = scope["matching_triggers"]
        scope["matching_triggers"] = lambda module, *args, **kwargs: module.triggers  # pebble lies in the yard
        try:
            skipped = play_step(xslot, xs, stray, ActionProposal(verb=Verb.SEARCH, action_id="x1", target_id="stone"),
                                data_dir)
        finally:
            scope["matching_triggers"] = real_matching
        assert skipped.status is TickStatus.APPLIED and skipped.new_flags == () and skipped.decisions == ()
        assert skipped.state.world == xs.world and skipped.state.playthrough == xs.playthrough
        assert skipped.state.world.effect_released == () and skipped.state.world.applied_effects == ()
        assert skipped.state.actions == (ActionRecord(action_id="x1", verb=Verb.SEARCH, target_id="stone"),)
        assert load_state(xslot, data_dir) == skipped.state
        # control: once the trigger fits (player in the yard), the real path raises the flag and the Effect
        yard = play_step(xslot, skipped.state, stray, ActionProposal(verb=Verb.MOVE, action_id="x2", target_id="d"), data_dir)
        found = play_step(xslot, yard.state, stray, ActionProposal(verb=Verb.SEARCH, action_id="x3", target_id="pebble"),
                          data_dir)
        assert found.new_flags == ("flag:rx",) and [d.approved for d in found.decisions] == [True]
        assert found.state.world.effect_released == found.state.world.applied_effects == ("ex",)
        assert found.state.world.clock == xs.world.clock and found.state.world.applied_ticks == ()
    print("GameMaster USE/SEARCH minimal-world kernel OK")
    run_effect_released_kernel_tests()


def run_effect_released_kernel_tests() -> None:
    """DISPARAR: effect_released is written before applied_effects; applied_effects ⊆ effect_released."""
    from .World import Item, ItemSpecies, WorldChange, WorldOp
    from .Playthrough import EffectProposal
    world = compose_world(make_game_clock(1, 9, 0), ("hall", "yard"), (), "hall",
                          items=(Item(id="key", room="hall"), Item(id="hall_wall", room="hall", species=ItemSpecies.WALL)))

    def decide(effect_id: str, approved: bool, *changes: WorldChange) -> EffectDecision:
        return EffectDecision(proposal=EffectProposal(effect_id=effect_id, required_relation_id="r", payload="p",
                                                      changes=changes),
                              approved=approved, reason="flag_consolidated" if approved else "no_flag")

    take = decide("e_take", True, WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key"))
    w1, c1 = commit_approved_effect(world, Cast(), take)
    assert w1.effect_released == ("e_take",) and w1.applied_effects == ("e_take",) and w1.inventory == ("key",)
    assert c1.notifications == ("e_take",)
    assert commit_approved_effect(w1, c1, take) == (w1, c1)  # idempotent: neither tuple grows
    # unapproved: recorded in neither tuple
    refused = decide("e_no", False, WorldChange(op=WorldOp.ADD_INVENTORY, target_id="key"))
    assert commit_approved_effect(world, Cast(), refused) == (world, Cast())
    # illegal change (WALL into inventory): veto refuses; a direct commit raises and returns nothing
    illegal = decide("e_wall", True, WorldChange(op=WorldOp.ADD_INVENTORY, target_id="hall_wall"))
    vetoed = veto_effect_changes(world, illegal)
    assert vetoed.approved is False and vetoed.reason == WhyDeny.TARGET_NOT_FOUND.value
    assert veto_effect_changes(world, illegal) == vetoed  # pure, deterministic, never raises
    for change in (WorldChange(op=WorldOp.REMOVE_INVENTORY, target_id="key"),          # not held
                   WorldChange(op=WorldOp.MOVE_ITEM, target_id="key", room="moon"),     # unknown room
                   WorldChange(op=WorldOp.REVEAL, target_id="ghost")):                  # unknown fact
        refused_change = veto_effect_changes(world, decide("e_bad", True, change))
        assert refused_change.approved is False and refused_change.reason == WhyDeny.TARGET_NOT_FOUND.value
    ended_world = world.model_copy(update={"run_end": "ENDING"})
    assert veto_effect_changes(ended_world, take).reason == WhyDeny.RUN_ENDED.value
    assert veto_effect_changes(world, take) is take and veto_effect_changes(world, refused) is refused
    assert commit_approved_effect(world, Cast(), vetoed) == (world, Cast())
    try:
        commit_approved_effect(world, Cast(), illegal)
        raise AssertionError("expected ActionDenied")
    except ActionDenied as error:
        assert error.reason is WhyDeny.TARGET_NOT_FOUND
    assert world.effect_released == () and world.applied_effects == () and world.inventory == ()
    # released ahead of applied (e.g. a retry after a failed write): commit completes without duplicating
    pre = _release_effect(world, "e_take")
    assert _release_effect(pre, "e_take") is pre
    w2, _ = commit_approved_effect(pre, Cast(), take)
    assert w2.effect_released == ("e_take",) and w2.applied_effects == ("e_take",)
    # record_run_end: released first, then applied_effects + run_end; idempotent
    ended = record_run_end(w1, RunEndResult(kind="ENDING", effect_id="e_end"))
    assert ended.run_end == "ENDING"
    assert ended.effect_released == ("e_take", "e_end") and ended.applied_effects == ("e_take", "e_end")
    assert record_run_end(ended, RunEndResult(kind="ENDING", effect_id="e_end")) is ended
    over = record_run_end(world, RunEndResult(kind="GAME_OVER", effect_id="e_dead"))
    assert over.run_end == "GAME_OVER" and over.effect_released == over.applied_effects == ("e_dead",)
    # the invariant holds on every World the GameMaster wrote
    for w in (w1, w2, ended, over):
        assert set(w.applied_effects) <= set(w.effect_released)
        assert World.model_validate_json(w.model_dump_json()) == w
    assert ended.clock == world.clock and ended.applied_ticks == ()
    print("GameMaster effect_released kernel OK")
    run_modifier_once_kernel_tests()


def run_modifier_once_kernel_tests() -> None:
    """Phase 1: a MODIFIER Effect is proposed/decided once across steps; tracked in Playthrough.applied_modifiers,
    never in World.effect_released / World.applied_effects."""
    from .Playthrough import Relation, Condition, Effect, EffectKind, Modifier
    from .Module import RelationTrigger
    mod = Module(
        id="m", title="Test", clock=make_game_clock(1, 9, 0), rooms=("a", "b"),
        doors=(Door(id="ab", rooms=("a", "b")),), player_room="a",
        relations=(Relation(id="rb", subject="Jogador", predicate="VISITOU", object="b"),),
        conditions=(Condition(id="cb", required_relation_id="rb"),),
        effects=(Effect(id="e_mod", required_relation_id="rb", payload="nervous:Jogador", kind=EffectKind.MODIFIER),),
        triggers=(RelationTrigger(relation_id="rb", verb=Verb.MOVE, room="b"),),
    )
    with tempfile.TemporaryDirectory() as temp:
        data_dir = Path(temp)
        slot = SaveSlot(player_id="jon", playthrough_id="modonce")
        s0 = bootstrap(mod)
        new_game(slot, s0.world, data_dir, s0.playthrough, s0.cast, s0.mode)
        first = play_step(slot, s0, mod, ActionProposal(verb=Verb.MOVE, action_id="m1", target_id="ab"), data_dir)
        assert first.new_flags == ("flag:rb",)
        assert [(d.proposal.effect_id, d.approved) for d in first.decisions] == [("e_mod", True)]
        pt1 = first.state.playthrough
        assert pt1.applied_modifiers == ("e_mod",)
        assert pt1.modifiers == (Modifier(id="nervous", character_id="Jogador", source_flag_id="flag:rb"),)
        assert first.state.world.effect_released == () and first.state.world.applied_effects == ()
        assert first.state.cast.notifications == ()
        assert load_state(slot, data_dir) == first.state  # applied_modifiers persisted
        cur = load_state(slot, data_dir)
        for i, (room, action) in enumerate((("a", "m2"), ("b", "m3"), ("a", "m4"))):
            step = play_step(slot, cur, mod, ActionProposal(verb=Verb.MOVE, action_id=action, target_id="ab"), data_dir)
            assert step.status is TickStatus.APPLIED and step.state.world.player_room == room
            assert step.decisions == () and step.new_flags == ()
            assert step.state.playthrough.applied_modifiers == ("e_mod",)
            assert step.state.playthrough.modifiers == pt1.modifiers
            assert step.state.world.effect_released == () and step.state.world.applied_effects == ()
            cur = step.state
        assert load_state(slot, data_dir) == cur
        # determinism: same replay gives the same final state
        slot2 = SaveSlot(player_id="jon", playthrough_id="modonce2")
        new_game(slot2, s0.world, data_dir, s0.playthrough, s0.cast, s0.mode)
        again = s0
        for action in ("m1", "m2", "m3", "m4"):
            again = play_step(slot2, again, mod, ActionProposal(verb=Verb.MOVE, action_id=action, target_id="ab"), data_dir).state
        assert again == cur
    print("GameMaster MODIFIER-once kernel OK")

if __name__ == "__main__":
    run_game_master_kernel_tests()
