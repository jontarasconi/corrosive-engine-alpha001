from enum import Enum
from pathlib import Path
import hashlib
import tempfile
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .World import World, Tick, TickStatus, TickApplication, compose_world, make_game_clock
from .Playthrough import Playthrough, Relation, Flag
from .Cast import Cast
from .verbs import Verb
from .continuity import ContinuityTrays, canonicalize_trays, validate_trays


## 0. Classes WhySaveFail, RunEnd, SaveError exception
class WhySaveFail(str, Enum):
    SLOT_EXISTS = "slot_exists"
    SLOT_NOT_FOUND = "slot_not_found"
    WORLD_MISMATCH = "world_mismatch"

class RunEnd(str, Enum):
    DEATH = "death"
    GAME_OVER = "game_over"
    ENDING = "ending"

class SaveError(Exception):
    def __init__(self, reason: WhySaveFail) -> None:
        super().__init__(reason.value)
        self.reason = reason

## 1. Save Slot -> nests player id and playtrough id
class SaveSlot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    
    player_id: str = Field(..., min_length=1, pattern=r"^[A-Za-z0-9-]+$")
    playthrough_id: str = Field(..., min_length=1, pattern=r"^[A-Za-z0-9-]+$")
## 1.05 ActionRecord -> one applied player action (GameMaster INTERACT). NOT a Tick, never in
## World.applied_ticks, never moves the clock. action_id is the idempotency key; payload = (verb, target_id, on_id).
## Shape lives here (GameState needs it; GameMaster imports persistence) and is re-exported by GameMaster.
class ActionRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    action_id: str = Field(..., min_length=1)
    verb: Verb
    target_id: str | None = None
    on_id: str | None = None  # USE of a held item: what it is used on


## 1.1 GameState -> everything a run needs to resume: World facts, Playthrough, Cast, Mode, action log
class GameState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    world: World
    playthrough: Playthrough = Playthrough()
    cast: Cast = Cast()
    mode: str = "interact"  # GameMaster.GameMode value; read only through GameMaster.read_mode
    actions: tuple[ActionRecord, ...] = ()
    continuity: ContinuityTrays = Field(default_factory=dict)


## 1.2 Snapshot -> GameState plus fingerprint of the whole set
class Snapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    state_id: str = Field(..., min_length=1)
    state: GameState

## 2. Save paths -> builds snapshot and log file names
def save_paths(slot: SaveSlot, data_dir: Path) -> tuple[Path, Path]:
    base = f"{slot.player_id}_{slot.playthrough_id}"
    return (data_dir / f"{base}_snapshot.json", data_dir / f"{base}_log.jsonl")

## 3. Write snapshot -> saves current GameState as JSON
def write_snapshot(state: GameState, path: Path) -> None:
    snapshot = Snapshot(state_id=state_fingerprint(state), state=state)
    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_text(snapshot.model_dump_json(), encoding="utf-8")
    temp_path.replace(path)

## 4. Read snapshot -> rebuilds GameState from JSON
def read_snapshot(path: Path) -> GameState:
    try:
        snapshot = Snapshot.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)
    try:
        validate_trays(snapshot.state.continuity)
    except ValueError:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)
    if state_fingerprint(snapshot.state) != snapshot.state_id:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)
    return snapshot.state

## 5. Append event -> adds one applied tick as line in the log
def append_event(tick: Tick, path: Path) -> None:
    with path.open("a", encoding="utf-8") as log:
        log.write(tick.model_dump_json() + "\n")

## 6. Read events -> rebuilds the ticks from log in order
def read_events(path: Path) -> tuple[Tick, ...]:
    if not path.exists():
        return ()
    try:
        return tuple(Tick.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    except ValidationError:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)    

## 7. World fingerprint -> deterministic id built from current World data
def world_fingerprint(world: World) -> str:
    return hashlib.sha256(world.model_dump_json().encode("utf-8")).hexdigest()

## 7.1 State fingerprint -> deterministic id of World + Playthrough + Cast
def state_fingerprint(state: GameState) -> str:
    return hashlib.sha256(state.model_dump_json().encode("utf-8")).hexdigest()

## 8. New Game through SLOT_EXISTS
def new_game(
    slot: SaveSlot,
    world: World,
    data_dir: Path,
    playthrough: Playthrough | None = None,
    cast: Cast | None = None,
    mode: str = "interact",
    continuity: ContinuityTrays | None = None,
) -> World:
    snapshot_path, log_path = save_paths(slot, data_dir)
    if snapshot_path.exists():
        raise SaveError(WhySaveFail.SLOT_EXISTS)
    trays = canonicalize_trays(validate_trays(continuity)) if continuity else {}
    state = GameState(world=world, playthrough=playthrough or Playthrough(), cast=cast or Cast(), mode=mode, continuity=trays)
    log_path.write_text("", encoding="utf-8")
    write_snapshot(state, snapshot_path)
    return world

## 9. Reads snapshot, replays log -> full GameState. SLOT_NOT_FOUND if absent
def load_state(slot: SaveSlot, data_dir: Path) -> GameState:
    snapshot_path, log_path = save_paths(slot, data_dir)
    if not snapshot_path.exists():
        raise SaveError(WhySaveFail.SLOT_NOT_FOUND)
    state = read_snapshot(snapshot_path)
    world = state.world
    for tick in read_events(log_path):
        try:
            application = world.apply_tick(tick)
        except ValueError:  # ActionDenied on replay = the log does not fit this World
            raise SaveError(WhySaveFail.WORLD_MISMATCH)
        if application.status is TickStatus.CONFLICT:
            raise SaveError(WhySaveFail.WORLD_MISMATCH)
        world = application.world
    return state.model_copy(update={"world": world})

## 9.1 World only (Stage 1 contract)
def load_game(slot: SaveSlot, data_dir: Path) -> World:
    return load_state(slot, data_dir).world

## 10. Auto-save function: record_tick
def record_tick(slot: SaveSlot, tick: Tick, application: TickApplication, data_dir: Path, snapshot_every: int = 1) -> bool:
    if snapshot_every < 1:
        raise ValueError("snapshot_every must be >= 1")        
    snapshot_path, log_path = save_paths(slot, data_dir)
    if not snapshot_path.exists():
        raise SaveError(WhySaveFail.SLOT_NOT_FOUND)
    if application.status is not TickStatus.APPLIED:
        return False
    if application.world.applied_ticks[-1] != tick:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)
    stored = load_state(slot, data_dir)
    if stored.world.apply_tick(tick).world != application.world:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)    
    append_event(tick, log_path)
    if len(read_events(log_path)) >= snapshot_every:
        write_snapshot(stored.model_copy(update={"world": application.world}), snapshot_path)
        log_path.write_text("", encoding="utf-8")
    return True

## 10.05 record_action: mirror of record_tick for an ActionRecord, without apply_tick.
## state is the post-action GameState (record appended). An action never moves time.
def record_action(slot: SaveSlot, record: ActionRecord, state: GameState, data_dir: Path) -> bool:
    snapshot_path, log_path = save_paths(slot, data_dir)
    if not snapshot_path.exists():
        raise SaveError(WhySaveFail.SLOT_NOT_FOUND)
    if not state.actions or state.actions[-1] != record:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)
    stored = load_state(slot, data_dir)
    if record in stored.actions:
        return False  # DUPLICATE: already persisted, nothing written
    if any(a.action_id == record.action_id for a in stored.actions):
        raise SaveError(WhySaveFail.WORLD_MISMATCH)  # CONFLICT never reaches the save
    if state.actions != (*stored.actions, record) or state.mode != stored.mode:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)
    if stored.world.applied_ticks != state.world.applied_ticks or stored.world.clock != state.world.clock:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)  # an action never moves the clock
    write_snapshot(state, snapshot_path)
    log_path.write_text("", encoding="utf-8")  # tick log already folded into stored.world
    return True

## 10.1 GameMaster-approved write (Effect, Flag, Modifier, Unlock, run end) -> snapshot
def record_state(slot: SaveSlot, state: GameState, data_dir: Path) -> GameState:
    """Persist a state the GameMaster already approved. The time line must be the stored one:
    same applied ticks and clock (an approved write never moves time). Folds the log in.
    """
    snapshot_path, log_path = save_paths(slot, data_dir)
    stored = load_state(slot, data_dir)
    if stored.world.applied_ticks != state.world.applied_ticks or stored.world.clock != state.world.clock:
        raise SaveError(WhySaveFail.WORLD_MISMATCH)
    write_snapshot(state, snapshot_path)
    log_path.write_text("", encoding="utf-8")
    return state

## 11. Lists saves available
def list_saves(player_id: str, data_dir: Path) -> tuple[SaveSlot, ...]:
    try:
        SaveSlot(player_id=player_id, playthrough_id="probe")
    except ValidationError:
        return ()
    prefix = f"{player_id}_"
    suffix = "_snapshot.json"
    slots = []
    for path in sorted(data_dir.glob(f"{prefix}*{suffix}")):
        try:
            slots.append(SaveSlot(player_id=player_id, playthrough_id=path.name[len(prefix):-len(suffix)]))
        except ValidationError:
            continue
    return tuple(slots)

## 12. Ending game function
def end_game(slot: SaveSlot, reason: RunEnd, data_dir: Path) -> RunEnd:
    snapshot_path, log_path = save_paths(slot, data_dir)
    if not snapshot_path.exists():
        raise SaveError(WhySaveFail.SLOT_NOT_FOUND)
    snapshot_path.unlink()
    log_path.unlink(missing_ok=True)
    return reason

## 13. Persistence kernel tests
def run_persistence_kernel_tests() -> None:
    world = compose_world(make_game_clock(1, 10, 0), ("hall",), (), "hall")
    tick_a = Tick(amount=60 * 60, reason="wait", source_action_id="a1")  # Tick.amount is in seconds
    tick_b = Tick(amount=10 * 60, reason="wait", source_action_id="a2")
    tick_c = Tick(amount=5 * 60, reason="wait", source_action_id="a3")
    jon = SaveSlot(player_id="jon", playthrough_id="run")

    def expect_fail(reason: WhySaveFail, call) -> None:
        try:
            call()
        except SaveError as error:
            assert error.reason is reason
            return
        raise AssertionError(f"expected {reason.value}")

    with tempfile.TemporaryDirectory() as temp:
        data_dir = Path(temp)
        snapshot_path, log_path = save_paths(jon, data_dir)

        # 1. Round trip
        new_game(jon, world, data_dir)
        assert load_game(jon, data_dir) == world

        # 2. SLOT_EXISTS and SLOT_NOT_FOUND
        ghost = SaveSlot(player_id="ghost", playthrough_id="run")
        expect_fail(WhySaveFail.SLOT_EXISTS, lambda: new_game(jon, world, data_dir))
        expect_fail(WhySaveFail.SLOT_NOT_FOUND, lambda: load_game(ghost, data_dir))
        expect_fail(WhySaveFail.SLOT_NOT_FOUND, lambda: record_tick(ghost, tick_a, world.apply_tick(tick_a), data_dir))

        # 3. record_tick APPLIED and DUPLICATE
        applied = world.apply_tick(tick_a)
        assert record_tick(jon, tick_a, applied, data_dir) is True
        duplicate = applied.world.apply_tick(tick_a)
        assert duplicate.status is TickStatus.DUPLICATE
        assert record_tick(jon, tick_a, duplicate, data_dir) is False
        assert load_game(jon, data_dir) == applied.world

        # 4. Wrong world
        expect_fail(WhySaveFail.WORLD_MISMATCH, lambda: record_tick(jon, tick_c, applied.world.apply_tick(tick_b), data_dir))
        other = compose_world(make_game_clock(5, 3, 0), ("cellar",), (), "cellar")
        expect_fail(WhySaveFail.WORLD_MISMATCH, lambda: record_tick(jon, tick_b, other.apply_tick(tick_b), data_dir))
        end_game(jon, RunEnd.DEATH, data_dir)

        # 5. snapshot_every
        new_game(jon, world, data_dir)
        first = world.apply_tick(tick_a)
        record_tick(jon, tick_a, first, data_dir, snapshot_every=1)
        assert log_path.read_text(encoding="utf-8") == ""
        second = first.world.apply_tick(tick_b)
        record_tick(jon, tick_b, second, data_dir, snapshot_every=3)
        assert len(read_events(log_path)) == 1
        third = second.world.apply_tick(tick_c)
        record_tick(jon, tick_c, third, data_dir, snapshot_every=2)
        assert log_path.read_text(encoding="utf-8") == ""
        assert read_snapshot(snapshot_path).world == third.world
        try:
            record_tick(jon, tick_c, third, data_dir, snapshot_every=0)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
        end_game(jon, RunEnd.DEATH, data_dir)

        # 6. Replay and crash recovery
        new_game(jon, world, data_dir)
        step = world.apply_tick(tick_a)
        record_tick(jon, tick_a, step, data_dir, snapshot_every=5)
        step = step.world.apply_tick(tick_b)
        record_tick(jon, tick_b, step, data_dir, snapshot_every=5)
        loaded = load_game(jon, data_dir)
        assert (loaded.clock.hour, loaded.clock.minute) == (11, 10)
        write_snapshot(GameState(world=loaded), snapshot_path)
        assert load_game(jon, data_dir) == loaded

        # 7. Corrupted files
        log_path.write_text('{"amount":60,"rea', encoding="utf-8")
        expect_fail(WhySaveFail.WORLD_MISMATCH, lambda: load_game(jon, data_dir))
        conflict = Tick(amount=99, reason="wait", source_action_id="a1")
        log_path.write_text(conflict.model_dump_json() + "\n", encoding="utf-8")
        expect_fail(WhySaveFail.WORLD_MISMATCH, lambda: load_game(jon, data_dir))
        log_path.write_text("", encoding="utf-8")
        snapshot_path.write_text(snapshot_path.read_text(encoding="utf-8").replace('"hall"', '"vault"'), encoding="utf-8")
        expect_fail(WhySaveFail.WORLD_MISMATCH, lambda: load_game(jon, data_dir))
        snapshot_path.write_text("{", encoding="utf-8")
        expect_fail(WhySaveFail.WORLD_MISMATCH, lambda: load_game(jon, data_dir))
        end_game(jon, RunEnd.DEATH, data_dir)

        # 8. Orphan log
        log_path.write_text(tick_a.model_dump_json() + "\n", encoding="utf-8")
        new_game(jon, world, data_dir)
        assert load_game(jon, data_dir) == world

        # 9. list_saves
        new_game(SaveSlot(player_id="jon", playthrough_id="run2"), world, data_dir)
        new_game(SaveSlot(player_id="jon-x", playthrough_id="run"), world, data_dir)
        (data_dir / "jon_a.b_snapshot.json").write_text("x", encoding="utf-8")
        assert sorted(slot.playthrough_id for slot in list_saves("jon", data_dir)) == ["run", "run2"]
        assert list_saves("*", data_dir) == ()
        assert list_saves("", data_dir) == ()
        assert list_saves("nobody", data_dir) == ()

        # 10. RunEnd deletes the save, same playthrough_id restarts
        for reason in RunEnd:
            assert end_game(jon, reason, data_dir) is reason
            assert not snapshot_path.exists() and not log_path.exists()
            new_game(jon, world, data_dir)

        # 11. Dangerous ids
        for bad in ("../x", "a_b", "", "a/b", "a b"):
            for fields in ({"player_id": bad, "playthrough_id": "run"}, {"player_id": "jon", "playthrough_id": bad}):
                try:
                    SaveSlot(**fields)
                    raise AssertionError(f"accepted {bad!r}")
                except ValidationError:
                    pass

        # 12. Players are isolated
        ana = SaveSlot(player_id="ana", playthrough_id="run")
        new_game(ana, other, data_dir)
        assert load_game(ana, data_dir) == other
        assert load_game(jon, data_dir) == world
        end_game(ana, RunEnd.GAME_OVER, data_dir)
        assert load_game(jon, data_dir) == world

        # 13. end_game without save
        expect_fail(WhySaveFail.SLOT_NOT_FOUND, lambda: end_game(ana, RunEnd.DEATH, data_dir))

        # 14. Load without log
        log_path.unlink()
        assert load_game(jon, data_dir) == world

        # 15. No .tmp left behind
        assert not list(data_dir.glob("*.tmp"))

        # 16. state_id matches and changes
        stored = Snapshot.model_validate_json(snapshot_path.read_text(encoding="utf-8"))
        assert stored.state_id == state_fingerprint(GameState(world=world))
        assert state_fingerprint(GameState(world=world.apply_tick(tick_a).world)) != stored.state_id
        end_game(jon, RunEnd.DEATH, data_dir)

        # 17. Playthrough and Cast survive save/load and the tick log
        rel = Relation(id="r1", subject="Jogador", predicate="VISITOU", object="hall")
        pt = Playthrough(relations=(rel,), flags=(Flag(id="f1", source_action_id="a0", relation_id="r1"),),
                         permanent_unlocks=("u1",))
        cast = Cast(notifications=("e1",))
        new_game(jon, world, data_dir, pt, cast)
        assert load_state(jon, data_dir) == GameState(world=world, playthrough=pt, cast=cast)
        step = world.apply_tick(tick_a)
        record_tick(jon, tick_a, step, data_dir, snapshot_every=1)
        assert load_state(jon, data_dir) == GameState(world=step.world, playthrough=pt, cast=cast)

        # 18. record_state: approved write persists; a write that moves time is refused
        marked = step.world.model_copy(update={"effect_released": ("e1",), "applied_effects": ("e1",)})
        record_state(jon, GameState(world=marked, playthrough=pt, cast=cast), data_dir)
        assert load_game(jon, data_dir) == marked and load_game(jon, data_dir).effect_released == ("e1",)
        follow = marked.apply_tick(tick_b)
        assert record_tick(jon, tick_b, follow, data_dir) is True  # next turn after a commit
        expect_fail(WhySaveFail.WORLD_MISMATCH,
                    lambda: record_state(jon, GameState(world=follow.world.apply_tick(tick_c).world), data_dir))
        expect_fail(WhySaveFail.SLOT_NOT_FOUND, lambda: record_state(ghost, GameState(world=world), data_dir))
        end_game(jon, RunEnd.DEATH, data_dir)

        # 19. mode is persisted (default "interact") and survives save/load
        assert GameState(world=world).mode == "interact" and GameState(world=world).actions == ()
        new_game(jon, world, data_dir)
        assert load_state(jon, data_dir).mode == "interact"

        # 20. record_action: action log persists, no Tick, clock untouched; duplicate is a no-op
        act = ActionRecord(action_id="x1", verb=Verb.SEARCH)
        acted = GameState(world=world, actions=(act,))
        assert record_action(jon, act, acted, data_dir) is True
        loaded_act = load_state(jon, data_dir)
        assert loaded_act == acted and loaded_act.world.applied_ticks == () and loaded_act.world.clock == world.clock
        assert record_action(jon, act, acted, data_dir) is False  # same id + payload
        clash = ActionRecord(action_id="x1", verb=Verb.TALK, target_id="npc")
        expect_fail(WhySaveFail.WORLD_MISMATCH,
                    lambda: record_action(jon, clash, GameState(world=world, actions=(act, clash)), data_dir))
        later = ActionRecord(action_id="x2", verb=Verb.SEARCH)
        expect_fail(WhySaveFail.WORLD_MISMATCH,  # an action that moves time is refused
                    lambda: record_action(jon, later, GameState(world=world.apply_tick(tick_a).world, actions=(act, later)), data_dir))
        expect_fail(WhySaveFail.WORLD_MISMATCH,  # record not last in state
                    lambda: record_action(jon, later, acted, data_dir))
        expect_fail(WhySaveFail.SLOT_NOT_FOUND, lambda: record_action(ghost, act, acted, data_dir))
        assert load_state(jon, data_dir) == acted
        # 20.1 on_id is part of the payload: same id + same on_id DUPLICATE, different on_id CONFLICT
        used = ActionRecord(action_id="u1", verb=Verb.USE, target_id="coin", on_id="self")
        assert used.on_id == "self" and act.on_id is None
        used_state = GameState(world=world, actions=(act, used))
        assert record_action(jon, used, used_state, data_dir) is True
        assert load_state(jon, data_dir) == used_state and load_state(jon, data_dir).actions[-1].on_id == "self"
        assert record_action(jon, used, used_state, data_dir) is False  # same id + full payload
        other_on = ActionRecord(action_id="u1", verb=Verb.USE, target_id="coin", on_id="npc")
        assert other_on != used
        expect_fail(WhySaveFail.WORLD_MISMATCH,
                    lambda: record_action(jon, other_on, GameState(world=world, actions=(act, used, other_on)), data_dir))
        no_on = ActionRecord(action_id="u1", verb=Verb.USE, target_id="coin")
        expect_fail(WhySaveFail.WORLD_MISMATCH,
                    lambda: record_action(jon, no_on, GameState(world=world, actions=(act, used, no_on)), data_dir))
        assert load_state(jon, data_dir) == used_state
        for bad in ({"action_id": "", "verb": Verb.SEARCH}, {"action_id": "a", "verb": "search"},
                    {"action_id": "a", "verb": Verb.USE, "on_id": 1},
                    {"action_id": "a", "verb": Verb.SEARCH, "extra": 1}):
            try:
                ActionRecord(**bad)  # type: ignore[arg-type]
                raise AssertionError(f"accepted {bad}")
            except ValidationError:
                pass

    print("Persistence kernel OK")


if __name__ == "__main__":
    run_persistence_kernel_tests()

