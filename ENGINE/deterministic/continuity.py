"""Descriptive continuity JSON trays: lore-free, outside the per-turn Pydantic hot-path.

Established descriptive facts on rooms, items, entities, player ("self"), or Cast members
live as lightweight JSON-serializable trays with explicit durability scope ("scene" or "run").
Validation runs on declaration, transition, scene advance, Module bootstrap, and snapshot load.
"""
from __future__ import annotations

from enum import Enum
from types import MappingProxyType
from typing import Annotated, Any, Mapping

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from .World import PLAYER_SELF_ID, World

ContinuityEntry = dict[str, str]
ContinuityTrays = dict[str, dict[str, ContinuityEntry]]
ReadOnlyContinuityTrays = Mapping[str, Mapping[str, Mapping[str, str]]]

_ALLOWED_ENTRY_KEYS = frozenset({"value", "scope", "context"})
_VALID_SCOPES = frozenset({"scene", "run"})


class ContinuityScope(str, Enum):
    SCENE = "scene"
    RUN = "run"


class ContinuityStatus(str, Enum):
    APPLIED = "applied"
    UNCHANGED = "unchanged"
    REJECTED = "rejected"


class WhyContinuityDeny(str, Enum):
    RUN_ENDED = "run_ended"
    CONTRADICTION = "contradiction"
    FACT_NOT_FOUND = "fact_not_found"
    FROM_VALUE_MISMATCH = "from_value_mismatch"
    SCOPE_DOWNGRADE = "scope_downgrade"
    INVALID_FACT = "invalid_fact"


class ContinuityDeclaration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    subject_id: str = Field(..., min_length=1)
    key: str = Field(..., min_length=1)
    value: str = Field(..., min_length=1)
    scope: ContinuityScope = ContinuityScope.SCENE
    context: str | None = None


class ContinuityTransition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    subject_id: str = Field(..., min_length=1)
    key: str = Field(..., min_length=1)
    from_value: str = Field(..., min_length=1)
    to_value: str = Field(..., min_length=1)
    scope: ContinuityScope | None = None
    context: str | None = None
    reason: str | None = None


class ContinuityDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    status: ContinuityStatus
    reason: WhyContinuityDeny | None = None
    subject_id: str | None = None
    key: str | None = None
    detail: str = ""


def _non_empty(text: str) -> bool:
    return isinstance(text, str) and bool(text.strip())


def _make_entry(value: str, scope: str, context: str | None = None) -> ContinuityEntry:
    entry: ContinuityEntry = {"scope": scope, "value": value}
    if context is not None:
        entry = {"context": context, "scope": scope, "value": value}
    return entry


def validate_trays(trays: Mapping[str, Any]) -> ContinuityTrays:
    """Validate raw JSON continuity trays and return a canonicalized copy.

    Called at Module bootstrap/load and snapshot load, never on normal action turns.
    """
    if not isinstance(trays, Mapping):
        raise ValueError("continuity trays must be a mapping")
    canonical: ContinuityTrays = {}
    for subject_id in sorted(trays.keys()):
        if not _non_empty(subject_id):
            raise ValueError("continuity subject_id must be a non-empty string")
        facts = trays[subject_id]
        if not isinstance(facts, Mapping):
            raise ValueError(f"continuity facts for {subject_id!r} must be a mapping")
        if not facts:
            continue
        subject_bucket: dict[str, ContinuityEntry] = {}
        for key in sorted(facts.keys()):
            if not _non_empty(key):
                raise ValueError(f"continuity key on {subject_id!r} must be a non-empty string")
            entry = facts[key]
            if not isinstance(entry, Mapping):
                raise ValueError(f"continuity entry {subject_id!r}.{key!r} must be a mapping")
            extra_keys = set(entry.keys()) - _ALLOWED_ENTRY_KEYS
            if extra_keys:
                raise ValueError(f"continuity entry {subject_id!r}.{key!r} has unknown keys: {sorted(extra_keys)}")
            value = entry.get("value")
            scope = entry.get("scope")
            if not _non_empty(value):
                raise ValueError(f"continuity entry {subject_id!r}.{key!r} requires non-empty value")
            if not isinstance(scope, str) or scope not in _VALID_SCOPES:
                raise ValueError(f"continuity entry {subject_id!r}.{key!r} has invalid scope {scope!r}")
            context = entry.get("context")
            if "context" in entry:
                if not _non_empty(context):
                    raise ValueError(f"continuity entry {subject_id!r}.{key!r} context must be non-empty string")
            else:
                context = None
            subject_bucket[key] = _make_entry(value, scope, context)
        if subject_bucket:
            canonical[subject_id] = subject_bucket
    return canonical


def canonicalize_trays(trays: Mapping[str, Mapping[str, Mapping[str, str]]]) -> ContinuityTrays:
    """Return a fresh, key-sorted JSON-compatible copy of continuity trays."""
    out: ContinuityTrays = {}
    for subject_id in sorted(trays.keys()):
        facts = trays[subject_id]
        if not facts:
            continue
        out[subject_id] = {
            key: {ek: str(ev) for ek, ev in sorted(facts[key].items())}
            for key in sorted(facts.keys())
        }
    return out


def freeze_trays(trays: Mapping[str, Mapping[str, Mapping[str, str]]]) -> ReadOnlyContinuityTrays:
    """Wrap continuity trays in a deep read-only MappingProxyType view."""
    return MappingProxyType({
        subject_id: MappingProxyType({
            key: MappingProxyType({ek: str(ev) for ek, ev in sorted(facts[key].items())})
            for key in sorted(facts.keys())
        })
        for subject_id, facts in sorted(trays.items())
        if facts
    })


def empty_trays() -> ReadOnlyContinuityTrays:
    return MappingProxyType({})


def serialize_trays(trays: Mapping[str, Mapping[str, Mapping[str, str]]]) -> ContinuityTrays:
    """Convert read-only or mutable continuity trays into deterministic plain JSON dicts."""
    return canonicalize_trays(trays)


ReadOnlyTrays = Annotated[Mapping[str, Mapping[str, Mapping[str, str]]], AfterValidator(freeze_trays)]


def declare_fact(
    trays: ContinuityTrays,
    proposal: ContinuityDeclaration,
) -> tuple[ContinuityTrays, ContinuityDecision]:
    """Pure validator for declaring an established descriptive fact.

    - New (subject_id, key): APPLIED.
    - Exact same (value, scope, context): UNCHANGED (idempotent no-op).
    - Existing fact with different value/context/scope: REJECTED (CONTRADICTION or SCOPE_DOWNGRADE).
    """
    if (
        not _non_empty(proposal.subject_id)
        or not _non_empty(proposal.key)
        or not _non_empty(proposal.value)
        or (proposal.context is not None and not _non_empty(proposal.context))
    ):
        return trays, ContinuityDecision(
            status=ContinuityStatus.REJECTED,
            reason=WhyContinuityDeny.INVALID_FACT,
            subject_id=proposal.subject_id,
            key=proposal.key,
            detail="blank field in continuity declaration",
        )

    existing = trays.get(proposal.subject_id, {}).get(proposal.key)
    proposed_entry = _make_entry(proposal.value, proposal.scope.value, proposal.context)

    if existing is not None:
        if existing == proposed_entry:
            return trays, ContinuityDecision(
                status=ContinuityStatus.UNCHANGED,
                subject_id=proposal.subject_id,
                key=proposal.key,
            )
        if (
            existing.get("scope") == ContinuityScope.RUN.value
            and proposal.scope is ContinuityScope.SCENE
            and existing.get("value") == proposal.value
        ):
            return trays, ContinuityDecision(
                status=ContinuityStatus.REJECTED,
                reason=WhyContinuityDeny.SCOPE_DOWNGRADE,
                subject_id=proposal.subject_id,
                key=proposal.key,
                detail="cannot downgrade run-scoped fact to scene",
            )
        return trays, ContinuityDecision(
            status=ContinuityStatus.REJECTED,
            reason=WhyContinuityDeny.CONTRADICTION,
            subject_id=proposal.subject_id,
            key=proposal.key,
            detail=f"existing={existing.get('value')!r} proposed={proposal.value!r}",
        )

    updated: ContinuityTrays = canonicalize_trays(trays)
    bucket = dict(updated.get(proposal.subject_id, {}))
    bucket[proposal.key] = proposed_entry
    updated[proposal.subject_id] = bucket
    return canonicalize_trays(updated), ContinuityDecision(
        status=ContinuityStatus.APPLIED,
        subject_id=proposal.subject_id,
        key=proposal.key,
    )


def transition_fact(
    trays: ContinuityTrays,
    proposal: ContinuityTransition,
) -> tuple[ContinuityTrays, ContinuityDecision]:
    """Pure validator for transitioning an existing descriptive fact.

    Requires explicit from_value matching the current value. Blocks silent overwrites
    and refuses downgrading a run-scoped fact to scene-scoped.
    """
    if (
        not _non_empty(proposal.subject_id)
        or not _non_empty(proposal.key)
        or not _non_empty(proposal.from_value)
        or not _non_empty(proposal.to_value)
        or (proposal.context is not None and not _non_empty(proposal.context))
    ):
        return trays, ContinuityDecision(
            status=ContinuityStatus.REJECTED,
            reason=WhyContinuityDeny.INVALID_FACT,
            subject_id=proposal.subject_id,
            key=proposal.key,
            detail="blank field in continuity transition",
        )

    existing = trays.get(proposal.subject_id, {}).get(proposal.key)
    if existing is None:
        return trays, ContinuityDecision(
            status=ContinuityStatus.REJECTED,
            reason=WhyContinuityDeny.FACT_NOT_FOUND,
            subject_id=proposal.subject_id,
            key=proposal.key,
            detail="cannot transition undeclared continuity fact",
        )

    if existing.get("value") != proposal.from_value:
        return trays, ContinuityDecision(
            status=ContinuityStatus.REJECTED,
            reason=WhyContinuityDeny.FROM_VALUE_MISMATCH,
            subject_id=proposal.subject_id,
            key=proposal.key,
            detail=f"current={existing.get('value')!r} expected={proposal.from_value!r}",
        )

    next_scope = proposal.scope.value if proposal.scope is not None else existing["scope"]
    if existing.get("scope") == ContinuityScope.RUN.value and next_scope == ContinuityScope.SCENE.value:
        return trays, ContinuityDecision(
            status=ContinuityStatus.REJECTED,
            reason=WhyContinuityDeny.SCOPE_DOWNGRADE,
            subject_id=proposal.subject_id,
            key=proposal.key,
            detail="cannot downgrade run-scoped fact to scene",
        )

    next_context = proposal.context if proposal.context is not None else existing.get("context")
    next_entry = _make_entry(proposal.to_value, next_scope, next_context)
    if next_entry == existing:
        return trays, ContinuityDecision(
            status=ContinuityStatus.UNCHANGED,
            subject_id=proposal.subject_id,
            key=proposal.key,
        )

    updated: ContinuityTrays = canonicalize_trays(trays)
    bucket = dict(updated[proposal.subject_id])
    bucket[proposal.key] = next_entry
    updated[proposal.subject_id] = bucket
    return canonicalize_trays(updated), ContinuityDecision(
        status=ContinuityStatus.APPLIED,
        subject_id=proposal.subject_id,
        key=proposal.key,
        detail=proposal.reason or "",
    )


def advance_scene_continuity(
    trays: ContinuityTrays,
    context: str | None = None,
    subject_ids: tuple[str, ...] | None = None,
) -> tuple[ContinuityTrays, ContinuityDecision]:
    """Pure scene/context advance: clears matching scene-scoped facts, strictly preserves run-scoped facts."""
    if context is not None and not _non_empty(context):
        return trays, ContinuityDecision(
            status=ContinuityStatus.REJECTED,
            reason=WhyContinuityDeny.INVALID_FACT,
            detail="blank context in scene advance",
        )

    subject_filter = set(subject_ids) if subject_ids is not None else None
    updated: ContinuityTrays = {}
    cleared = 0

    for subject_id in sorted(trays.keys()):
        facts = trays[subject_id]
        kept: dict[str, ContinuityEntry] = {}
        for key in sorted(facts.keys()):
            entry = facts[key]
            in_scope = entry.get("scope") == ContinuityScope.SCENE.value
            subject_match = subject_filter is None or subject_id in subject_filter
            context_match = context is None or entry.get("context") == context
            if in_scope and subject_match and context_match:
                cleared += 1
            else:
                kept[key] = dict(entry)
        if kept:
            updated[subject_id] = kept

    if cleared == 0:
        return trays, ContinuityDecision(status=ContinuityStatus.UNCHANGED, detail="cleared=0")
    return canonicalize_trays(updated), ContinuityDecision(
        status=ContinuityStatus.APPLIED,
        detail=f"cleared={cleared}",
    )


def visible_continuity_trays(world: World, trays: ContinuityTrays) -> ReadOnlyContinuityTrays:
    """Filter continuity trays through the perception boundary and return a deep read-only view.

    - Current room, adjacent doors, held items, visible items/entities in the current room,
      and player ("self") are visible.
    - Hidden items/entities and rooms/doors/items/entities outside the current room are omitted.
    - Non-spatial subjects (e.g. Cast/global subjects not bound to a room) expose run-scoped facts
      and scene-scoped facts not pinned to a different room.
    """
    if not trays:
        return empty_trays()

    room = world.player_room
    all_rooms = set(world.rooms)
    all_doors = {d.id for d in world.doors}
    all_items = {i.id for i in world.items}
    all_entities = {e.id for e in world.entities}
    world_subjects = all_rooms | all_doors | all_items | all_entities

    visible_subjects = {room, PLAYER_SELF_ID}
    visible_subjects.update(d.id for d in world.doors if room in d.rooms)
    visible_subjects.update(world.inventory)
    visible_subjects.update(i.id for i in world.items if i.room == room and not i.hidden)
    visible_subjects.update(e.id for e in world.entities if e.room == room and not e.hidden)

    filtered: ContinuityTrays = {}
    for subject_id in sorted(trays.keys()):
        if subject_id in world_subjects and subject_id not in visible_subjects:
            continue
        facts = trays[subject_id]
        visible_facts: dict[str, ContinuityEntry] = {}
        for key in sorted(facts.keys()):
            entry = facts[key]
            entry_ctx = entry.get("context")
            if (
                entry.get("scope") == ContinuityScope.SCENE.value
                and entry_ctx in all_rooms
                and entry_ctx != room
            ):
                continue
            visible_facts[key] = dict(entry)
        if visible_facts:
            filtered[subject_id] = visible_facts

    return freeze_trays(filtered)


def run_continuity_kernel_tests() -> None:
    import tempfile
    from pathlib import Path

    from .continuity import (
        ContinuityDeclaration as CDecl,
        ContinuityScope as CScope,
        ContinuityStatus as CStatus,
        ContinuityTransition as CTrans,
        WhyContinuityDeny as CDeny,
    )
    from .Module import Module, bootstrap
    from .Playthrough import EffectKind, RunEndResult
    from .World import (
        Entity,
        EntitySpecies,
        Item,
        WorldChange,
        WorldOp,
        apply_world_change,
        compose_world,
        make_game_clock,
    )
    from .context import build_context
    from .door import Door
    from .GameMaster import (
        apply_continuity_declaration,
        apply_continuity_transition,
        apply_elapsed,
        apply_scene_advance,
        record_continuity_declaration,
        record_continuity_transition,
        record_run_end,
        record_scene_advance,
    )
    from .persistence import GameState, SaveSlot, load_state, new_game, state_fingerprint

    clock = make_game_clock(1, 21, 0)
    world = compose_world(
        clock,
        rooms=("lobby", "office"),
        doors=(Door(id="office_door", rooms=("lobby", "office")),),
        player_room="lobby",
        items=(
            Item(id="revolver"),
            Item(id="note", room="lobby", hidden=True),
            Item(id="lamp", room="office"),
        ),
        inventory=("revolver",),
        entities=(
            Entity(id="guard", room="lobby", species=EntitySpecies.PERSON),
            Entity(id="informant", room="lobby", species=EntitySpecies.PERSON, hidden=True),
        ),
    )
    state = GameState(world=world)

    # 1. Initial declarations + idempotency + immutability
    d_bandana = CDecl(
        subject_id="self", key="bandana_color", value="crimson", scope=CScope.SCENE, context="lobby"
    )
    r1 = apply_continuity_declaration(state, d_bandana)
    assert r1.decision.status is CStatus.APPLIED
    assert state.continuity == {}  # caller state never mutated
    assert r1.state.continuity["self"]["bandana_color"] == {
        "context": "lobby",
        "scope": "scene",
        "value": "crimson",
    }

    r1_dup = apply_continuity_declaration(r1.state, d_bandana)
    assert r1_dup.decision.status is CStatus.UNCHANGED
    assert r1_dup.state == r1.state

    # 2. Block silent contradictions (bandana color, wound flank, weapon caliber, NPC stance)
    r_bad_bandana = apply_continuity_declaration(
        r1.state,
        CDecl(subject_id="self", key="bandana_color", value="navy", scope=CScope.SCENE, context="lobby"),
    )
    assert r_bad_bandana.decision.status is CStatus.REJECTED
    assert r_bad_bandana.decision.reason is CDeny.CONTRADICTION
    assert r_bad_bandana.state == r1.state

    s = r1.state
    for decl in (
        CDecl(subject_id="guard", key="stance", value="leaning_by_desk", scope=CScope.SCENE, context="lobby"),
        CDecl(subject_id="guard", key="wound_flank", value="left_rib", scope=CScope.RUN),
        CDecl(subject_id="revolver", key="caliber", value=".38", scope=CScope.RUN),
        CDecl(subject_id="note", key="ink_color", value="sepia", scope=CScope.RUN),
        CDecl(subject_id="informant", key="attire", value="grey_coat", scope=CScope.SCENE, context="lobby"),
        CDecl(subject_id="lamp", key="shade", value="green_glass", scope=CScope.RUN),
    ):
        res = apply_continuity_declaration(s, decl)
        assert res.decision.status is CStatus.APPLIED
        s = res.state

    for bad in (
        CDecl(subject_id="guard", key="wound_flank", value="right_rib", scope=CScope.RUN),
        CDecl(subject_id="revolver", key="caliber", value="9mm", scope=CScope.RUN),
        CDecl(subject_id="guard", key="stance", value="seated", scope=CScope.SCENE, context="lobby"),
    ):
        rej = apply_continuity_declaration(s, bad)
        assert rej.decision.status is CStatus.REJECTED
        assert rej.decision.reason is CDeny.CONTRADICTION
        assert rej.state == s

    # 3. Validated transitions: matching from_value vs mismatch vs missing vs scope downgrade
    bad_from = apply_continuity_transition(
        s,
        CTrans(subject_id="guard", key="stance", from_value="seated", to_value="standing"),
    )
    assert bad_from.decision.status is CStatus.REJECTED
    assert bad_from.decision.reason is CDeny.FROM_VALUE_MISMATCH
    assert bad_from.state == s

    missing = apply_continuity_transition(
        s,
        CTrans(subject_id="guard", key="hat", from_value="none", to_value="cap"),
    )
    assert missing.decision.status is CStatus.REJECTED
    assert missing.decision.reason is CDeny.FACT_NOT_FOUND

    downgrade = apply_continuity_transition(
        s,
        CTrans(
            subject_id="guard", key="wound_flank", from_value="left_rib", to_value="left_rib_bandaged",
            scope=CScope.SCENE,
        ),
    )
    assert downgrade.decision.status is CStatus.REJECTED
    assert downgrade.decision.reason is CDeny.SCOPE_DOWNGRADE

    ok_tr = apply_continuity_transition(
        s,
        CTrans(
            subject_id="guard", key="stance", from_value="leaning_by_desk", to_value="blocking_door",
            reason="alerted",
        ),
    )
    assert ok_tr.decision.status is CStatus.APPLIED
    assert ok_tr.state.continuity["guard"]["stance"]["value"] == "blocking_door"
    assert s.continuity["guard"]["stance"]["value"] == "leaning_by_desk"  # immutable
    s = ok_tr.state

    # 4. Perception boundary in NarrationContext (hidden note/informant & other-room lamp MUST NOT leak)
    tick_app = apply_elapsed(s.world, 10, "t1")
    ctx_before = build_context(clock, tick_app, s)
    assert "self" in ctx_before.continuity
    assert "revolver" in ctx_before.continuity
    assert "guard" in ctx_before.continuity
    assert ctx_before.continuity["guard"]["stance"]["value"] == "blocking_door"
    assert "note" not in ctx_before.continuity
    assert "informant" not in ctx_before.continuity
    assert "lamp" not in ctx_before.continuity

    # Read-only enforcement on NarrationContext.continuity
    ro_view: Any = ctx_before.continuity
    try:
        ro_view["self"] = {}
        raise AssertionError("top-level continuity must be read-only")
    except TypeError:
        pass
    try:
        ro_view["guard"]["stance"]["value"] = "mutated"
        raise AssertionError("nested continuity entry must be read-only")
    except TypeError:
        pass

    # After REVEAL of hidden item and hidden entity, their continuity facts appear
    w_revealed = apply_world_change(s.world, WorldChange(op=WorldOp.REVEAL, target_id="note"))
    w_revealed = apply_world_change(w_revealed, WorldChange(op=WorldOp.REVEAL, target_id="informant"))
    s_revealed = s.model_copy(update={"world": w_revealed})
    ctx_after = build_context(clock, apply_elapsed(w_revealed, 10, "t2"), s_revealed)
    assert ctx_after.continuity["note"]["ink_color"]["value"] == "sepia"
    assert ctx_after.continuity["informant"]["attire"]["value"] == "grey_coat"
    assert "lamp" not in ctx_after.continuity  # still in another room

    # 5. Scene advance clears scene-scoped facts, strictly preserves run-scoped facts
    adv = apply_scene_advance(s_revealed, context="lobby")
    assert adv.decision.status is CStatus.APPLIED
    assert "bandana_color" not in adv.state.continuity.get("self", {})
    assert "stance" not in adv.state.continuity.get("guard", {})
    assert "informant" not in adv.state.continuity  # empty subject pruned
    assert adv.state.continuity["guard"]["wound_flank"]["value"] == "left_rib"
    assert adv.state.continuity["revolver"]["caliber"]["value"] == ".38"
    assert adv.state.continuity["note"]["ink_color"]["value"] == "sepia"

    # Second advance is UNCHANGED
    adv2 = apply_scene_advance(adv.state, context="lobby")
    assert adv2.decision.status is CStatus.UNCHANGED

    # 6. run_end blocks continuity mutations
    ended_world = record_run_end(adv.state.world, RunEndResult(kind=EffectKind.ENDING, effect_id="e_end"))
    ended_state = adv.state.model_copy(update={"world": ended_world})
    for blocked in (
        apply_continuity_declaration(ended_state, d_bandana),
        apply_continuity_transition(
            ended_state,
            CTrans(subject_id="revolver", key="caliber", from_value=".38", to_value=".45"),
        ),
        apply_scene_advance(ended_state),
    ):
        assert blocked.decision.status is CStatus.REJECTED
        assert blocked.decision.reason is CDeny.RUN_ENDED
        assert blocked.state == ended_state

    # 7. Module initial continuity + snapshot round-trip + replay determinism
    mod = Module(
        id="cmod",
        title="Continuity Test",
        clock=clock,
        rooms=("lobby", "office"),
        doors=(Door(id="office_door", rooms=("lobby", "office")),),
        player_room="lobby",
        items=(Item(id="revolver"),),
        inventory=("revolver",),
        entities=(Entity(id="guard", room="lobby"),),
        continuity={
            "revolver": {"caliber": {"value": ".38", "scope": "run"}},
            "guard": {"stance": {"value": "by_door", "scope": "scene", "context": "lobby"}},
        },
    )
    boot_a = bootstrap(mod)
    boot_b = bootstrap(mod)
    assert boot_a == boot_b
    assert state_fingerprint(boot_a) == state_fingerprint(boot_b)

    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        slot = SaveSlot(player_id="jon", playthrough_id="cont-run")
        new_game(slot, boot_a.world, data_dir, boot_a.playthrough, boot_a.cast, boot_a.mode, boot_a.continuity)
        loaded = load_state(slot, data_dir)
        assert loaded == boot_a
        assert loaded.continuity["revolver"]["caliber"]["value"] == ".38"

        p1 = record_continuity_declaration(
            slot, loaded,
            CDecl(subject_id="self", key="coat", value="trench", scope=CScope.SCENE, context="lobby"),
            data_dir,
        )
        assert p1.decision.status is CStatus.APPLIED
        p2 = record_continuity_transition(
            slot, p1.state,
            CTrans(subject_id="guard", key="stance", from_value="by_door", to_value="patrolling"),
            data_dir,
        )
        assert p2.decision.status is CStatus.APPLIED
        p3 = record_scene_advance(slot, p2.state, data_dir, context="lobby")
        assert p3.decision.status is CStatus.APPLIED
        reloaded = load_state(slot, data_dir)
        assert reloaded == p3.state
        assert reloaded.continuity == {"revolver": {"caliber": {"scope": "run", "value": ".38"}}}

        # Replay determinism on a second slot
        slot2 = SaveSlot(player_id="jon", playthrough_id="cont-run-2")
        new_game(slot2, boot_b.world, data_dir, boot_b.playthrough, boot_b.cast, boot_b.mode, boot_b.continuity)
        q1 = record_continuity_declaration(
            slot2, load_state(slot2, data_dir),
            CDecl(subject_id="self", key="coat", value="trench", scope=CScope.SCENE, context="lobby"),
            data_dir,
        )
        q2 = record_continuity_transition(
            slot2, q1.state,
            CTrans(subject_id="guard", key="stance", from_value="by_door", to_value="patrolling"),
            data_dir,
        )
        q3 = record_scene_advance(slot2, q2.state, data_dir, context="lobby")
        assert state_fingerprint(load_state(slot2, data_dir)) == state_fingerprint(reloaded)

    # 8. Backward-compatible snapshot JSON without "continuity" key + invalid Module continuity rejected
    import json
    from pydantic import ValidationError
    from .persistence import Snapshot, read_snapshot, write_snapshot

    with tempfile.TemporaryDirectory() as tmp2:
        snap_path = Path(tmp2) / "legacy_snapshot.json"
        bare_state = GameState(world=world)
        raw_snap = json.loads(Snapshot(state_id=state_fingerprint(bare_state), state=bare_state).model_dump_json())
        del raw_snap["state"]["continuity"]
        # Re-hash with canonical GameState (which defaults continuity to {})
        snap_path.write_text(json.dumps(raw_snap), encoding="utf-8")
        legacy_loaded = read_snapshot(snap_path)
        assert legacy_loaded.continuity == {}

    try:
        Module(
            id="bad_cmod",
            title="Bad Continuity",
            clock=clock,
            rooms=("lobby",),
            doors=(),
            player_room="lobby",
            continuity={"lobby": {"lighting": {"value": "dim", "scope": "invalid_scope"}}},
        )
        raise AssertionError("invalid continuity scope on Module must be rejected")
    except ValidationError:
        pass

    print("Continuity kernel OK")


if __name__ == "__main__":
    run_continuity_kernel_tests()
