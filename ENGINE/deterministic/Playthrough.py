from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .deny import ActionDenied, WhyDeny
from .World import GameClock, WorldChange, make_game_clock


# Relation: the mold. "A — predicate — B".
class Relation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    subject: str = Field(..., min_length=1)
    predicate: str = Field(..., min_length=1)
    object: str = Field(..., min_length=1)


# Flag: the consolidated fact. Born when a Relation is satisfied and the GameMaster confirms.
class Flag(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    source_action_id: str = Field(..., min_length=1)
    relation_id: str = Field(..., min_length=1)
    consolidated_at_tick: int | None = None


# Modifier: lives only on a character and only as child of a consolidated Flag.
# Never writes facts to World. Perception filter / restriction only.
class Modifier(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    character_id: str = Field(..., min_length=1)
    source_flag_id: str = Field(..., min_length=1)


# ModifierDeclaration: author-declared path. Relation X may generate Modifier Y on character Z.
# Lives outside Playthrough (passed as argument, like Condition/Effect).
class ModifierDeclaration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    relation_id: str = Field(..., min_length=1)
    modifier_id: str = Field(..., min_length=1)
    character_id: str = Field(..., min_length=1)


# TemporalMarker: window or tag for a POV item.
class TemporalMarker(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    valid_from: int | None = None
    valid_until: int | None = None
    tag: str | None = None  # "permanent" | "irrelevant" | None (normal window)


# POVItem: one fact the Player knows, already resolved.
class POVItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    key: str = Field(..., min_length=1)  # "relation:<id>" | "name:<name>" | "room:<room_id>"
    kind: str = Field(..., min_length=1)  # "relation" | "name" | "room"
    marker: TemporalMarker


# PlayerPOV: minimum signal from Player to GameMaster. Pure, already filtered.
class PlayerPOV(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    items: tuple[POVItem, ...] = ()


# TimeAffect: external declaration that a Flag or Modifier alters the window of a POV item.
class TimeAffect(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    source: str = Field(..., min_length=1)  # flag_id or modifier_id
    target: str = Field(..., min_length=1)  # POV item key
    operation: str = Field(..., min_length=1)  # "shorten" | "extend" | "set_permanent" | "set_irrelevant"
    value: int | None = None


# Playthrough: Stage 2 axis. Owns Relations, Flags, and Modifiers (on characters).
class Playthrough(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    relations: tuple[Relation, ...] = ()
    flags: tuple[Flag, ...] = ()
    modifiers: tuple[Modifier, ...] = ()
    permanent_unlocks: tuple[str, ...] = ()
    applied_modifiers: tuple[str, ...] = ()  # ids of MODIFIER Effects already committed (never written to World)


# Condition: minimum condition declared by the Module author.
# Linked to a Relation; met when a Flag consolidating that Relation exists.
class Condition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    required_relation_id: str = Field(..., min_length=1)


# Unlock: own class (not Effect). Trigger is a list of relation_ids + mode.
# Concretizes when the trigger is fulfilled and the run is not GAME_OVER.
class Unlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    relation_ids: tuple[str, ...] = Field(..., min_length=1)
    mode: str = Field(..., pattern="^(AND|OR)$")


# EffectKind: closed set of special Effect kinds. None means a normal Effect.
class EffectKind(str, Enum):
    MODIFIER = "MODIFIER"
    ENDING = "ENDING"
    GAME_OVER = "GAME_OVER"


# RunEndKind: the closed end-of-run subset (ENDING / GAME_OVER). World.run_end uses the same two values.
RunEndKind = Literal[EffectKind.ENDING, EffectKind.GAME_OVER]


# Effect: possible effect declared by the Module author.
# Progress proposes it when the matching Condition is met.
# kind=ENDING or kind=GAME_OVER marks a special end-of-run Effect; kind=MODIFIER marks a Modifier Effect.
class Effect(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    id: str = Field(..., min_length=1)
    required_relation_id: str = Field(..., min_length=1)
    payload: str = Field(..., min_length=1)
    kind: EffectKind | None = None
    changes: tuple[WorldChange, ...] = ()  # typed World fact changes; applied only by GameMaster


# EffectProposal: what Progress emits. Pure observation; never writes.
class EffectProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    effect_id: str = Field(..., min_length=1)
    required_relation_id: str = Field(..., min_length=1)
    payload: str = Field(..., min_length=1)
    kind: EffectKind | None = None
    changes: tuple[WorldChange, ...] = ()


# EffectDecision: GameMaster verdict on a proposal. Carries the reason.
# do_not_narrate is an optional informative signal for the Narrator (Unknown group).
class EffectDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    proposal: EffectProposal
    approved: bool
    reason: str = Field(..., min_length=1)
    do_not_narrate: bool = False


# RunEndResult: result of the separate end-of-run path.
class RunEndResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    kind: RunEndKind
    effect_id: str = Field(..., min_length=1)


def create_flag(
    playthrough: Playthrough,
    source_action_id: str,
    flag_id: str,
    relation_id: str,
    gm_confirmed_plausible: bool,
    consolidated_at_tick: int | None = None,
) -> Flag | None:
    """Return a Flag only when:
    - the Relation exists in this Playthrough,
    - that Relation has not yet been consolidated into a Flag,
    - the GameMaster confirmed it is plausible.
    Otherwise return None. Never creates a pending Flag.
    """
    relation = next((r for r in playthrough.relations if r.id == relation_id), None)
    if relation is None:
        return None
    if any(f.relation_id == relation_id for f in playthrough.flags):
        return None
    if any(f.id == flag_id for f in playthrough.flags):
        return None  # flag_id already taken by another Relation
    if not gm_confirmed_plausible:
        return None
    return Flag(
        id=flag_id,
        source_action_id=source_action_id,
        relation_id=relation_id,
        consolidated_at_tick=consolidated_at_tick,
    )


def consolidate_flag(playthrough: Playthrough, flag: Flag) -> Playthrough:
    """Return a new Playthrough with the Flag added. Idempotent if already present.
    Preserves modifiers and permanent_unlocks. Same id with another Relation raises ValueError.
    Never writes to World.
    """
    existing = next((f for f in playthrough.flags if f.id == flag.id), None)
    if existing is not None:
        if existing.relation_id != flag.relation_id:
            raise ValueError(f"flag id {flag.id} already consolidates relation {existing.relation_id}")
        return playthrough
    return playthrough.model_copy(update={"flags": (*playthrough.flags, flag)})


def available_modifiers(
    playthrough: Playthrough,
    declarations: tuple[ModifierDeclaration, ...],
) -> tuple[Modifier, ...]:
    """Pure. Returns Modifiers that the author declared and whose Relation already has a Flag.
    No Flag → no Modifier. Does not write.
    """
    result: list[Modifier] = []
    for decl in declarations:
        flag = next((f for f in playthrough.flags if f.relation_id == decl.relation_id), None)
        if flag is None:
            continue
        mod = Modifier(
            id=decl.modifier_id,
            character_id=decl.character_id,
            source_flag_id=flag.id,
        )
        # already present?
        if any(m.id == mod.id and m.character_id == mod.character_id for m in playthrough.modifiers):
            continue
        result.append(mod)
    return tuple(result)


def commit_modifier(
    playthrough: Playthrough,
    modifier: Modifier,
    effect_id: str | None = None,
) -> Playthrough:
    """Idempotent commit of a Modifier onto the character. Only writes to Playthrough.
    Never touches World or Cast. Same Modifier on same character does not duplicate.
    effect_id: id of the MODIFIER Effect that produced this Modifier (play_step path). When given, it is
    recorded once in Playthrough.applied_modifiers, so that Effect is never proposed again.
    """
    update: dict[str, tuple] = {}
    if not any(m.id == modifier.id and m.character_id == modifier.character_id for m in playthrough.modifiers):
        update["modifiers"] = (*playthrough.modifiers, modifier)
    if effect_id is not None and effect_id not in playthrough.applied_modifiers:
        update["applied_modifiers"] = (*playthrough.applied_modifiers, effect_id)
    if not update:
        return playthrough
    return playthrough.model_copy(update=update)


def has_flag(playthrough: Playthrough, flag_id: str) -> bool:
    """Pure query: does this Playthrough already hold the given Flag?"""
    return any(f.id == flag_id for f in playthrough.flags)


def flags_from_action(playthrough: Playthrough, source_action_id: str) -> tuple[Flag, ...]:
    """Pure query: Flags consolidated from a given action."""
    return tuple(f for f in playthrough.flags if f.source_action_id == source_action_id)


def Setting(playthrough: Playthrough, clock: GameClock) -> dict:
    """Read-only snapshot of Playthrough + clock for upper layers."""
    return {
        "relations": playthrough.relations,
        "flags": playthrough.flags,
        "clock": clock,
    }


def require_flag(playthrough: Playthrough, required_flag_id: str) -> None:
    """Veto any effect that depends on a Flag that does not exist."""
    if not has_flag(playthrough, required_flag_id):
        raise ActionDenied(WhyDeny.NO_FLAG)


def is_condition_met(playthrough: Playthrough, condition: Condition) -> bool:
    """Pure query: is there a consolidated Flag for this Condition's Relation?"""
    return any(f.relation_id == condition.required_relation_id for f in playthrough.flags)


SPECIAL_END_KINDS = frozenset({EffectKind.ENDING, EffectKind.GAME_OVER})


def propose_effects(
    playthrough: Playthrough,
    conditions: tuple[Condition, ...],
    effects: tuple[Effect, ...],
    applied_effect_ids: tuple[str, ...],
) -> tuple[EffectProposal, ...]:
    """Progress observes consolidated Flags and Module declarations.
    Returns proposals only for met Conditions whose Effect is not yet applied.
    Never writes to Playthrough, World, or Cast.
    """
    proposals: list[EffectProposal] = []
    for effect in effects:
        if effect.kind in SPECIAL_END_KINDS:
            continue
        if effect.id in applied_effect_ids:
            continue
        if effect.kind is EffectKind.MODIFIER and effect.id in playthrough.applied_modifiers:
            continue  # MODIFIER Effects are tracked in Playthrough, never in World
        matching = next(
            (c for c in conditions if c.required_relation_id == effect.required_relation_id),
            None,
        )
        if matching is None:
            continue
        if is_condition_met(playthrough, matching):
            proposals.append(
                EffectProposal(
                    effect_id=effect.id,
                    required_relation_id=effect.required_relation_id,
                    payload=effect.payload,
                    kind=effect.kind,
                    changes=effect.changes,
                )
            )
    return tuple(proposals)


def validate_effect(proposal: EffectProposal, playthrough: Playthrough) -> EffectDecision:
    """GameMaster validation. Approves only when a Flag consolidates the required Relation.
    For kind="MODIFIER", also requires payload "modifier_id:character_id" with non-empty character.
    Same path for any proposal, forced or not. Never writes.
    """
    met = any(f.relation_id == proposal.required_relation_id for f in playthrough.flags)
    if not met:
        return EffectDecision(proposal=proposal, approved=False, reason="no_flag")
    if proposal.kind is EffectKind.MODIFIER:
        parts = proposal.payload.split(":", 1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            return EffectDecision(proposal=proposal, approved=False, reason="bad_modifier_payload")
        # character_id must be non-empty (already checked); target is a character by convention
    return EffectDecision(proposal=proposal, approved=True, reason="flag_consolidated")


def is_known(playthrough: Playthrough, relation_id: str, pov: PlayerPOV) -> bool:
    """Calculated mark (not stored). True only when a Flag consolidates the Relation
    and the fact is present in the PlayerPOV of this tick.
    Presence is checked against relation/name/room keys that build_player_pov emits.
    Never writes. Unknown is the complement.
    """
    if not any(f.relation_id == relation_id for f in playthrough.flags):
        return False
    rel = next((r for r in playthrough.relations if r.id == relation_id), None)
    if rel is None:
        return False
    keys = [f"relation:{relation_id}"]
    if rel.predicate == "APRESENTOU":
        keys.append(f"name:{rel.object}")
    if rel.predicate == "VISITOU":
        keys.append(f"room:{rel.object}")
    return any(i.key in keys for i in pov.items)


def annotate_unknown(
    decision: EffectDecision,
    playthrough: Playthrough,
    pov: PlayerPOV,
) -> EffectDecision:
    """If the Flag exists but the Relation is not in the current POV (Unknown),
    return a new decision with do_not_narrate=True. Otherwise return the original.
    Never vetoes, never creates or deletes a Flag, never writes.
    """
    relation_id = decision.proposal.required_relation_id
    if any(f.relation_id == relation_id for f in playthrough.flags) and not is_known(
        playthrough, relation_id, pov
    ):
        return EffectDecision(
            proposal=decision.proposal,
            approved=decision.approved,
            reason=decision.reason,
            do_not_narrate=True,
        )
    return decision


def annotate_defined_else(
    decision: EffectDecision,
    playthrough: Playthrough,
    pov: PlayerPOV,
    defined_effect_ids: frozenset[str],
) -> EffectDecision:
    """Else of Defined: if the Effect belongs to the Defined category,
    its Flag is consolidated, and the fact is still not present in the POV
    (resolved but not observed), attach do_not_narrate=True.
    Never vetoes, never creates or deletes a Flag, never writes,
    does not turn the Flag into Unknown.
    """
    effect_id = decision.proposal.effect_id
    if effect_id not in defined_effect_ids:
        return decision
    relation_id = decision.proposal.required_relation_id
    if any(f.relation_id == relation_id for f in playthrough.flags) and not is_known(
        playthrough, relation_id, pov
    ):
        return EffectDecision(
            proposal=decision.proposal,
            approved=decision.approved,
            reason=decision.reason,
            do_not_narrate=True,
        )
    return decision


def annotate_behind_shield(
    decision: EffectDecision,
    playthrough: Playthrough,
    pov: PlayerPOV,
    behind_shield_ids: frozenset[str],
) -> EffectDecision:
    """Blind shot / behind the shield: Flag can be Known (Defined).
    If the Effect is in the behind-shield set, its Flag is consolidated,
    and the result has not yet become noticeable in the POV, attach do_not_narrate=True.
    Does not alter the Known/Unknown status of the Flag. Never vetoes, never writes.
    """
    effect_id = decision.proposal.effect_id
    if effect_id not in behind_shield_ids:
        return decision
    relation_id = decision.proposal.required_relation_id
    if any(f.relation_id == relation_id for f in playthrough.flags) and not is_known(
        playthrough, relation_id, pov
    ):
        return EffectDecision(
            proposal=decision.proposal,
            approved=decision.approved,
            reason=decision.reason,
            do_not_narrate=True,
        )
    return decision


def is_trigger_fulfilled(playthrough: Playthrough, unlock: Unlock) -> bool:
    """Pure observation. True when the Unlock trigger is consolidated.
    AND: every relation_id has a Flag. OR: at least one has a Flag.
    Never writes. Modes are not mixed.
    """
    known = {r.id for r in playthrough.relations}
    if any(rid not in known for rid in unlock.relation_ids):
        return False  # a trigger naming a Relation this Playthrough does not have never fires
    flagged = {f.relation_id for f in playthrough.flags}
    if unlock.mode == "AND":
        return all(rid in flagged for rid in unlock.relation_ids)
    # OR
    return any(rid in flagged for rid in unlock.relation_ids)


def concretize_unlock(
    playthrough: Playthrough,
    unlock: Unlock,
    run_end_kind: str | None,
) -> Playthrough:
    """If the trigger is fulfilled and the current run is not GAME_OVER,
    and the unlock is not yet permanent, return a new Playthrough with the id added.
    Previous permanent unlocks are preserved. Idempotent. Never writes to World.
    Ending is not part of the trigger.
    """
    if run_end_kind == "GAME_OVER":
        return playthrough
    if unlock.id in playthrough.permanent_unlocks:
        return playthrough
    if not is_trigger_fulfilled(playthrough, unlock):
        return playthrough
    return playthrough.model_copy(update={"permanent_unlocks": (*playthrough.permanent_unlocks, unlock.id)})


def evaluate_run_end(
    playthrough: Playthrough,
    effects: tuple[Effect, ...],
    applied_effect_ids: tuple[str, ...],
) -> RunEndResult | None:
    """Separate end-of-run path. Does not call propose/validate/commit.
    Returns a result only when a special-kind Effect exists, its Flag is consolidated,
    and it has not yet been applied as an end. Otherwise returns None.
    """
    for effect in effects:
        if effect.kind not in SPECIAL_END_KINDS:
            continue
        if effect.id in applied_effect_ids:
            continue
        if any(f.relation_id == effect.required_relation_id for f in playthrough.flags):
            return RunEndResult(kind=effect.kind, effect_id=effect.id)
    return None


def build_player_pov(
    playthrough: Playthrough,
    current_tick: int,
    time_affects: tuple[TimeAffect, ...] = (),
) -> PlayerPOV:
    """Pure total reconstruction of the Player's minimum POV from consolidated Flags.
    Conventions:
      - room: Relation.predicate == "VISITOU" and object is the room_id
      - name: Relation.predicate == "APRESENTOU" and object is the introduced name
      - relation: any Flag whose Relation involves the Player (subject or object == "Jogador")
    Applies TimeAffects after base assembly (source must exist as Flag or Modifier).
    Filters by current_tick: normal-window items with valid_until <= current_tick are dropped.
    permanent / irrelevant stay. Expired items leave. Never writes.
    """
    items: dict[str, POVItem] = {}

    def _marker_from_flag(flag: Flag) -> TemporalMarker:
        if flag.consolidated_at_tick is None:
            return TemporalMarker(valid_from=None, tag="irrelevant")
        return TemporalMarker(valid_from=flag.consolidated_at_tick)

    for flag in playthrough.flags:
        rel = next((r for r in playthrough.relations if r.id == flag.relation_id), None)
        if rel is None:
            continue
        marker = _marker_from_flag(flag)
        # known relations involving the Player
        if rel.subject == "Jogador" or rel.object == "Jogador":
            key = f"relation:{rel.id}"
            items[key] = POVItem(key=key, kind="relation", marker=marker)
        # introduced names
        if rel.predicate == "APRESENTOU":
            key = f"name:{rel.object}"
            items[key] = POVItem(key=key, kind="name", marker=marker)
        # visited rooms
        if rel.predicate == "VISITOU":
            key = f"room:{rel.object}"
            items[key] = POVItem(key=key, kind="room", marker=marker)

    # apply TimeAffects (only if source exists)
    for affect in time_affects:
        source_ok = any(f.id == affect.source for f in playthrough.flags) or any(
            m.id == affect.source for m in playthrough.modifiers
        )
        if not source_ok:
            continue
        item = items.get(affect.target)
        if item is None:
            continue
        m = item.marker
        if affect.operation == "shorten" and affect.value is not None:
            # tighten: the window ends at value, or earlier if it already did
            until = affect.value if m.valid_until is None else min(m.valid_until, affect.value)
            new_marker = TemporalMarker(valid_from=m.valid_from, valid_until=until, tag=m.tag)
        elif affect.operation == "extend" and affect.value is not None:
            # widen: add value ticks to a bounded window; an open window stays open
            if m.valid_until is None:
                continue
            new_marker = TemporalMarker(
                valid_from=m.valid_from, valid_until=m.valid_until + affect.value, tag=m.tag
            )
        elif affect.operation == "set_permanent":
            new_marker = TemporalMarker(valid_from=m.valid_from, valid_until=None, tag="permanent")
        elif affect.operation == "set_irrelevant":
            new_marker = TemporalMarker(valid_from=m.valid_from, valid_until=None, tag="irrelevant")
        else:
            continue
        items[affect.target] = POVItem(key=item.key, kind=item.kind, marker=new_marker)

    # filter by current clock
    kept: list[POVItem] = []
    for item in items.values():
        tag = item.marker.tag
        if tag in ("permanent", "irrelevant"):
            kept.append(item)
            continue
        until = item.marker.valid_until
        if until is not None and current_tick > until:
            continue  # expired
        kept.append(item)

    return PlayerPOV(items=tuple(sorted(kept, key=lambda i: i.key)))


def run_playthrough_kernel_tests() -> None:
    rel = Relation(id="r1", subject="Fulano", predicate="PISOU", object="ratoeira")
    pt = Playthrough(relations=(rel,))

    # matches open Relation + GM confirms → Flag
    flag = create_flag(pt, "act1", "flag_pisou", "r1", gm_confirmed_plausible=True)
    assert flag is not None
    assert flag.relation_id == "r1"

    # Relation does not exist → None
    assert create_flag(pt, "act2", "x", "r99", True) is None

    # GM refuses → None
    assert create_flag(pt, "act3", "y", "r1", False) is None

    # consolidate
    pt2 = consolidate_flag(pt, flag)
    assert has_flag(pt2, "flag_pisou") is True

    # already consolidated → None
    assert create_flag(pt2, "act4", "z", "r1", True) is None

    # idempotent consolidate
    pt3 = consolidate_flag(pt2, flag)
    assert pt3.flags == pt2.flags

    # veto without Flag
    try:
        require_flag(pt, "flag_pisou")
        raise AssertionError("should have vetoed")
    except ActionDenied as e:
        assert e.reason is WhyDeny.NO_FLAG

    require_flag(pt2, "flag_pisou")

    # flags_from_action
    assert flags_from_action(pt2, "act1") == (flag,)
    assert flags_from_action(pt2, "act99") == ()

    # Setting
    clock = make_game_clock(1, 9, 0)
    s = Setting(pt2, clock)
    assert s["flags"] == (flag,)
    assert s["relations"] == (rel,)
    assert s["clock"] == clock

    # replay
    again = create_flag(pt, "act1", "flag_pisou", "r1", True)
    assert again == flag

    # --- RECOEF minimal acceptance ---
    # Module: 1 Relation + 1 Condition + 1 Effect
    cond = Condition(id="c1", required_relation_id="r1")
    eff = Effect(id="e1", required_relation_id="r1", payload="ratoeira_ativada")
    conditions = (cond,)
    effects = (eff,)

    # 1. without Flag: propose empty; forced Proposal goes through GameMaster and is vetoed
    proposals_none = propose_effects(pt, conditions, effects, ())
    assert proposals_none == ()

    forced = EffectProposal(effect_id="e1", required_relation_id="r1", payload="ratoeira_ativada")
    decision_veto = validate_effect(forced, pt)
    assert decision_veto.approved is False
    assert decision_veto.reason == "no_flag"
    # Playthrough unchanged
    assert pt.flags == ()
    assert pt.relations == (rel,)

    # 2. consolidate Flag → propose → validate approves → commit
    from .GameMaster import commit_approved_effect
    from .Cast import Cast
    from .World import compose_world

    pt_with_flag = consolidate_flag(pt, flag)
    proposals = propose_effects(pt_with_flag, conditions, effects, ())
    assert len(proposals) == 1
    assert proposals[0].effect_id == "e1"

    decision_ok = validate_effect(proposals[0], pt_with_flag)
    assert decision_ok.approved is True
    assert decision_ok.reason == "flag_consolidated"

    world0 = compose_world(make_game_clock(1, 9, 0), rooms=("start",), doors=(), player_room="start")
    cast0 = Cast()
    world1, cast1 = commit_approved_effect(world0, cast0, decision_ok)
    assert "e1" in world1.applied_effects
    assert "e1" in cast1.notifications
    # Playthrough unchanged by the effect
    assert pt_with_flag.flags == (flag,)
    assert pt_with_flag.relations == (rel,)

    # 3. replay: same state → same proposals; no new Flag or Relation; commit is no-op
    proposals_again = propose_effects(pt_with_flag, conditions, effects, world1.applied_effects)
    assert proposals_again == ()
    world2, cast2 = commit_approved_effect(world1, cast1, decision_ok)
    assert world2.applied_effects == world1.applied_effects
    assert cast2.notifications == cast1.notifications
    assert pt_with_flag.flags == (flag,)
    assert pt_with_flag.relations == (rel,)

    # 4. forced no-flag path already checked; also confirm commit is no-op on veto
    world_veto, cast_veto = commit_approved_effect(world0, cast0, decision_veto)
    assert world_veto.applied_effects == world0.applied_effects
    assert cast_veto.notifications == cast0.notifications
    assert pt.flags == ()
    assert pt.relations == (rel,)

    # determinism: two independent runs from same initial produce same World/Cast
    world_a, cast_a = commit_approved_effect(world0, cast0, decision_ok)
    world_b, cast_b = commit_approved_effect(world0, cast0, decision_ok)
    assert world_a.applied_effects == world_b.applied_effects
    assert cast_a.notifications == cast_b.notifications

    # --- Incremento 3: optional ENDING / GAME_OVER ---
    from .GameMaster import record_run_end

    # Case 2: Module without special Effect → no end
    no_end = evaluate_run_end(pt_with_flag, effects, world1.applied_effects)
    assert no_end is None

    # Case 1: Module with special Effect + Condition met → end result
    ending_eff = Effect(
        id="end1",
        required_relation_id="r1",
        payload="run_ends",
        kind=EffectKind.ENDING,
    )
    effects_with_end = (eff, ending_eff)
    end_result = evaluate_run_end(pt_with_flag, effects_with_end, world1.applied_effects)
    assert end_result is not None
    assert end_result.kind == "ENDING"
    assert end_result.effect_id == "end1"

    # Normal Effects still proposed (not aborted by end path)
    normal_proposals = propose_effects(pt_with_flag, conditions, effects_with_end, world1.applied_effects)
    assert normal_proposals == ()  # e1 already applied; end is not proposed by normal path

    # Fresh world for end recording
    world_end0 = compose_world(make_game_clock(1, 9, 0), rooms=("start",), doors=(), player_room="start")
    # First commit a normal effect, then record end
    world_norm, _ = commit_approved_effect(world_end0, Cast(), decision_ok)
    assert "e1" in world_norm.applied_effects
    world_ended = record_run_end(world_norm, end_result)
    assert world_ended.run_end == "ENDING"
    assert "end1" in world_ended.applied_effects

    # Replay: re-evaluate after recorded → None (already applied as end); World unchanged
    end_again = evaluate_run_end(pt_with_flag, effects_with_end, world_ended.applied_effects)
    assert end_again is None
    world_ended2 = record_run_end(world_ended, end_result)
    assert world_ended2.run_end == world_ended.run_end
    assert world_ended2.applied_effects == world_ended.applied_effects

    # Both cases coexist; normal cycle still works independently
    assert evaluate_run_end(pt_with_flag, effects, ()) is None
    assert evaluate_run_end(pt, effects_with_end, ()) is None  # no Flag → no end

    # --- Incremento 4: Modifier + POV mínimo ---
    # 1. Modifier does not appear without Flag (declaration path)
    decl = ModifierDeclaration(relation_id="r1", modifier_id="envenenado", character_id="Jogador")
    assert available_modifiers(pt, (decl,)) == ()
    # with Flag
    mods = available_modifiers(pt_with_flag, (decl,))
    assert len(mods) == 1
    assert mods[0].id == "envenenado"
    assert mods[0].character_id == "Jogador"
    assert mods[0].source_flag_id == flag.id

    # 2. Effect path: kind=MODIFIER, payload "modifier_id:character_id"
    mod_eff = Effect(
        id="mod_e1",
        required_relation_id="r1",
        payload="envenenado:Jogador",
        kind=EffectKind.MODIFIER,
    )
    # no Flag → not proposed
    assert propose_effects(pt, (cond,), (mod_eff,), ()) == ()
    # with Flag → proposed
    mod_proposals = propose_effects(pt_with_flag, (cond,), (mod_eff,), ())
    assert len(mod_proposals) == 1
    assert mod_proposals[0].kind == "MODIFIER"
    decision_mod = validate_effect(mod_proposals[0], pt_with_flag)
    assert decision_mod.approved is True
    # bad payload vetoed
    bad = EffectProposal(effect_id="x", required_relation_id="r1", payload="onlyone", kind=EffectKind.MODIFIER)
    assert validate_effect(bad, pt_with_flag).approved is False

    # commit_modifier idempotent, only Playthrough
    pt_mod = commit_modifier(pt_with_flag, mods[0])
    assert len(pt_mod.modifiers) == 1
    pt_mod2 = commit_modifier(pt_mod, mods[0])
    assert pt_mod2.modifiers == pt_mod.modifiers
    assert pt_mod2 is pt_mod or pt_mod2.modifiers == pt_mod.modifiers

    # 3. POV: Relation Jogador VISITOU porão, Flag at tick 5
    rel_visit = Relation(id="rv", subject="Jogador", predicate="VISITOU", object="porão")
    pt_visit0 = Playthrough(relations=(rel_visit,))
    flag_visit = create_flag(pt_visit0, "act_v", "flag_visit", "rv", True, consolidated_at_tick=5)
    assert flag_visit is not None
    pt_visit = consolidate_flag(pt_visit0, flag_visit)
    pov5 = build_player_pov(pt_visit, current_tick=5)
    assert any(i.key == "room:porão" and i.kind == "room" for i in pov5.items)

    # 4. Modifier envenenado + TimeAffect sets valid_until = tick+2 (=7)
    # source can be the modifier id after commit
    pt_visit_mod = commit_modifier(pt_visit, Modifier(id="envenenado", character_id="Jogador", source_flag_id=flag_visit.id))
    affect = TimeAffect(source="envenenado", target="room:porão", operation="shorten", value=7)
    pov7 = build_player_pov(pt_visit_mod, current_tick=7, time_affects=(affect,))
    assert any(i.key == "room:porão" for i in pov7.items)  # still present at 7? until=7, current>=7 drops
    # Spec: at tick 8 the item disappears. until=7 → at 8 gone.
    pov8 = build_player_pov(pt_visit_mod, current_tick=8, time_affects=(affect,))
    assert not any(i.key == "room:porão" for i in pov8.items)

    # 5. permanent stays
    affect_perm = TimeAffect(source="envenenado", target="room:porão", operation="set_permanent")
    pov_perm = build_player_pov(pt_visit_mod, current_tick=100, time_affects=(affect_perm,))
    assert any(i.key == "room:porão" and i.marker.tag == "permanent" for i in pov_perm.items)

    # Nothing wrote to World (no World touched in these pure calls)

    # Unknown group (calculated mark, boolean signal only)
    # Flag exists but relation does not enter POV → Unknown + do_not_narrate
    rel_hidden = Relation(id="rh", subject="Fulano", predicate="PISOU", object="ratoeira")
    pt_hidden0 = Playthrough(relations=(rel_hidden,))
    flag_hidden = create_flag(pt_hidden0, "ah", "fh", "rh", True, consolidated_at_tick=1)
    assert flag_hidden is not None
    pt_hidden = consolidate_flag(pt_hidden0, flag_hidden)
    pov_empty = build_player_pov(pt_hidden, current_tick=1)
    assert is_known(pt_hidden, "rh", pov_empty) is False
    prop_hidden = EffectProposal(effect_id="eh", required_relation_id="rh", payload="x")
    dec_hidden = validate_effect(prop_hidden, pt_hidden)
    ann_hidden = annotate_unknown(dec_hidden, pt_hidden, pov_empty)
    assert ann_hidden.approved is True
    assert ann_hidden.do_not_narrate is True

    # Same Flag, relation enters and stays in POV → Known, no signal
    rel_known = Relation(id="rk", subject="Jogador", predicate="VISITOU", object="sala")
    pt_known0 = Playthrough(relations=(rel_known,))
    flag_known = create_flag(pt_known0, "ak", "fk", "rk", True, consolidated_at_tick=2)
    assert flag_known is not None
    pt_known = consolidate_flag(pt_known0, flag_known)
    pov_known = build_player_pov(pt_known, current_tick=2)
    assert is_known(pt_known, "rk", pov_known) is True
    prop_known = EffectProposal(effect_id="ek", required_relation_id="rk", payload="y")
    dec_known = validate_effect(prop_known, pt_known)
    ann_known = annotate_unknown(dec_known, pt_known, pov_known)
    assert ann_known.approved is True
    assert ann_known.do_not_narrate is False

    # Defined else: Effect in Defined category, consolidated, not yet in POV → signal
    # after it becomes present in POV → signal gone
    rel_def = Relation(id="rd", subject="Jogador", predicate="VISITOU", object="quarto")
    pt_def0 = Playthrough(relations=(rel_def,))
    flag_def = create_flag(pt_def0, "ad", "fd", "rd", True, consolidated_at_tick=3)
    assert flag_def is not None
    pt_def = consolidate_flag(pt_def0, flag_def)
    defined_ids = frozenset({"ed"})
    # not yet noticed (force empty POV by using a relation that does not enter, or expired)
    # here we use a non-Player relation for the "not noticed" case
    rel_def_hidden = Relation(id="rdh", subject="Fulano", predicate="PISOU", object="x")
    pt_defh0 = Playthrough(relations=(rel_def_hidden,))
    flag_defh = create_flag(pt_defh0, "adh", "fdh", "rdh", True, consolidated_at_tick=3)
    pt_defh = consolidate_flag(pt_defh0, flag_defh)
    pov_defh = build_player_pov(pt_defh, current_tick=3)
    prop_defh = EffectProposal(effect_id="ed", required_relation_id="rdh", payload="z")
    dec_defh = validate_effect(prop_defh, pt_defh)
    ann_defh = annotate_defined_else(dec_defh, pt_defh, pov_defh, defined_ids)
    assert ann_defh.approved is True
    assert ann_defh.do_not_narrate is True
    # after noticed (Player relation that enters POV)
    pov_def = build_player_pov(pt_def, current_tick=3)
    prop_def = EffectProposal(effect_id="ed", required_relation_id="rd", payload="z")
    dec_def = validate_effect(prop_def, pt_def)
    ann_def = annotate_defined_else(dec_def, pt_def, pov_def, defined_ids)
    assert ann_def.approved is True
    assert ann_def.do_not_narrate is False

    # Behind shield vs Unknown Flag separation
    # Trap: Flag Known + Effect behind shield → signal only on Effect; after noticed, signal gone
    rel_trap = Relation(id="rt", subject="Jogador", predicate="VISITOU", object="armadilha")
    pt_trap0 = Playthrough(relations=(rel_trap,))
    flag_trap = create_flag(pt_trap0, "at", "ft", "rt", True, consolidated_at_tick=4)
    pt_trap = consolidate_flag(pt_trap0, flag_trap)
    pov_trap = build_player_pov(pt_trap, current_tick=4)
    assert is_known(pt_trap, "rt", pov_trap) is True  # Flag is Known
    prop_trap = EffectProposal(effect_id="letal", required_relation_id="rt", payload="more_lethal")
    dec_trap = validate_effect(prop_trap, pt_trap)
    behind = frozenset({"letal"})
    # before noticed: use a POV where the result is not yet present (simulate by checking not known on a hidden view)
    # For the "not yet" case we force a POV without the item by using an earlier tick or empty
    pov_before = PlayerPOV(items=())  # not yet noticed
    ann_before = annotate_behind_shield(dec_trap, pt_trap, pov_before, behind)
    assert ann_before.approved is True
    assert ann_before.do_not_narrate is True
    # after noticed
    ann_after = annotate_behind_shield(dec_trap, pt_trap, pov_trap, behind)
    assert ann_after.approved is True
    assert ann_after.do_not_narrate is False

    # Poison: Flag Unknown + perceptible Effect → Flag keeps signal, Effect can be narrated
    rel_pois = Relation(id="rp", subject="Fulano", predicate="PISOU", object="veneno")
    pt_pois0 = Playthrough(relations=(rel_pois,))
    flag_pois = create_flag(pt_pois0, "ap", "fp", "rp", True, consolidated_at_tick=5)
    pt_pois = consolidate_flag(pt_pois0, flag_pois)
    pov_pois = build_player_pov(pt_pois, current_tick=5)
    assert is_known(pt_pois, "rp", pov_pois) is False  # Flag is Unknown
    prop_pois = EffectProposal(effect_id="mal", required_relation_id="rp", payload="sick")
    dec_pois = validate_effect(prop_pois, pt_pois)
    ann_flag = annotate_unknown(dec_pois, pt_pois, pov_pois)
    assert ann_flag.do_not_narrate is True  # Flag case
    # Effect itself not behind shield → no extra signal from behind_shield
    ann_effect = annotate_behind_shield(dec_pois, pt_pois, pov_pois, frozenset())
    assert ann_effect.do_not_narrate is False  # can be narrated

    # Unlock trigger: AND / OR, free quantity, GAME_OVER blocks this run
    rel_a = Relation(id="ra", subject="Jogador", predicate="FEZ", object="A")
    rel_b = Relation(id="rb", subject="Jogador", predicate="FEZ", object="B")
    pt0 = Playthrough(relations=(rel_a, rel_b))

    # AND of 2: only when both consolidate
    unlock_and = Unlock(id="u_and", relation_ids=("ra", "rb"), mode="AND")
    assert is_trigger_fulfilled(pt0, unlock_and) is False
    flag_a = create_flag(pt0, "aa", "fa", "ra", True)
    pt_a = consolidate_flag(pt0, flag_a)
    assert is_trigger_fulfilled(pt_a, unlock_and) is False
    flag_b = create_flag(pt_a, "ab", "fb", "rb", True)
    pt_ab = consolidate_flag(pt_a, flag_b)
    assert is_trigger_fulfilled(pt_ab, unlock_and) is True
    pt_and_ok = concretize_unlock(pt_ab, unlock_and, None)
    assert "u_and" in pt_and_ok.permanent_unlocks
    # GAME_OVER blocks
    pt_and_blocked = concretize_unlock(pt_ab, unlock_and, "GAME_OVER")
    assert "u_and" not in pt_and_blocked.permanent_unlocks

    # OR of 2: on the first
    unlock_or = Unlock(id="u_or", relation_ids=("ra", "rb"), mode="OR")
    assert is_trigger_fulfilled(pt_a, unlock_or) is True
    pt_or = concretize_unlock(pt_a, unlock_or, None)
    assert "u_or" in pt_or.permanent_unlocks

    # N=1 works in both modes
    unlock_one_and = Unlock(id="u1a", relation_ids=("ra",), mode="AND")
    unlock_one_or = Unlock(id="u1o", relation_ids=("ra",), mode="OR")
    assert is_trigger_fulfilled(pt_a, unlock_one_and) is True
    assert is_trigger_fulfilled(pt_a, unlock_one_or) is True
    pt_one = concretize_unlock(pt_a, unlock_one_and, None)
    assert "u1a" in pt_one.permanent_unlocks

    # Previous permanent survives GAME_OVER
    pt_survives = concretize_unlock(pt_one, unlock_or, "GAME_OVER")
    assert "u1a" in pt_survives.permanent_unlocks
    assert "u_or" not in pt_survives.permanent_unlocks

    # Replay identical
    pt_replay = concretize_unlock(pt_ab, unlock_and, None)
    assert pt_replay.permanent_unlocks == pt_and_ok.permanent_unlocks

    # --- Vertical slice fixes ---
    ra = Relation(id="ra", subject="Jogador", predicate="VISITOU", object="cellar")
    rb = Relation(id="rb", subject="Jogador", predicate="APRESENTOU", object="Raquel")
    q = Playthrough(relations=(ra, rb))
    q = consolidate_flag(q, create_flag(q, "a1", "fa", "ra", True, 1))
    q = concretize_unlock(q, Unlock(id="u1", relation_ids=("ra",), mode="OR"), None)
    # permanent_unlocks survive the next consolidation and a Modifier commit
    assert consolidate_flag(q, create_flag(q, "a2", "fb", "rb", True, 2)).permanent_unlocks == ("u1",)
    assert commit_modifier(q, Modifier(id="poison", character_id="Jogador", source_flag_id="fa")).permanent_unlocks == ("u1",)
    # duplicate flag_id with another Relation is refused, not silently dropped
    assert create_flag(q, "a3", "fa", "rb", True) is None
    try:
        consolidate_flag(q, Flag(id="fa", source_action_id="a3", relation_id="rb"))
        raise AssertionError("expected refusal")
    except ValueError:
        pass
    assert consolidate_flag(q, q.flags[0]) is q  # same id + same Relation stays idempotent
    # shorten tightens, extend widens; they differ
    shorten = TimeAffect(source="fa", target="room:cellar", operation="shorten", value=4)
    extend = TimeAffect(source="fa", target="room:cellar", operation="extend", value=3)
    keys = lambda pov: [i.key for i in pov.items]
    assert "room:cellar" in keys(build_player_pov(q, 4, (shorten,)))
    assert "room:cellar" not in keys(build_player_pov(q, 5, (shorten,)))
    assert "room:cellar" in keys(build_player_pov(q, 7, (shorten, extend)))  # 4 + 3
    assert "room:cellar" not in keys(build_player_pov(q, 8, (shorten, extend)))
    assert "room:cellar" in keys(build_player_pov(q, 99, (extend,)))  # open window stays open
    tighter = TimeAffect(source="fa", target="room:cellar", operation="shorten", value=9)
    assert "room:cellar" not in keys(build_player_pov(q, 5, (shorten, tighter)))  # never loosens
    # an Unlock naming a Relation that does not exist never fires
    ghost = Unlock(id="ug", relation_ids=("ghost",), mode="OR")
    assert is_trigger_fulfilled(q, ghost) is False
    assert concretize_unlock(q, ghost, None) is q
    # Effect carries typed changes through the proposal
    from .World import WorldChange, WorldOp
    eff = Effect(id="ex", required_relation_id="ra", payload="open",
                 changes=(WorldChange(op=WorldOp.UNLOCK_DOOR, target_id="d1"),))
    prop = propose_effects(q, (Condition(id="cx", required_relation_id="ra"),), (eff,), ())
    assert prop[0].changes == eff.changes

    # --- Phase 1 closure (2026-12-19) ---
    from pydantic import ValidationError
    # closed EffectKind: members accepted (and from JSON); typos / unknown / bare strings rejected in Python mode
    for k in EffectKind:
        assert Effect(id="ek", required_relation_id="ra", payload="x", kind=k).kind is k
        assert EffectProposal(effect_id="ek", required_relation_id="ra", payload="x", kind=k).kind is k
        assert Effect.model_validate_json(
            '{"id":"ek","required_relation_id":"ra","payload":"x","kind":"' + k.value + '"}').kind is k
    assert Effect(id="ek", required_relation_id="ra", payload="x").kind is None
    for bad_kind in ("Ending", "FOO", "ENDING", "MODIFIER", "modifier", ""):
        for model, data in ((Effect, dict(id="ek", required_relation_id="ra", payload="x")),
                            (EffectProposal, dict(effect_id="ek", required_relation_id="ra", payload="x"))):
            try:
                model(**data, kind=bad_kind)
                raise AssertionError(f"accepted kind {bad_kind!r} on {model.__name__}")
            except ValidationError:
                pass
    for bad_kind in ("Ending", "FOO", "modifier"):
        try:
            Effect.model_validate_json('{"id":"ek","required_relation_id":"ra","payload":"x","kind":"' + bad_kind + '"}')
            raise AssertionError(f"accepted JSON kind {bad_kind!r}")
        except ValidationError:
            pass
    # RunEndResult.kind: ENDING / GAME_OVER only (strings accepted, stored as EffectKind); MODIFIER rejected
    assert RunEndResult(kind="ENDING", effect_id="e").kind is EffectKind.ENDING
    assert RunEndResult(kind=EffectKind.GAME_OVER, effect_id="e").kind is EffectKind.GAME_OVER
    for bad_kind in (EffectKind.MODIFIER, "MODIFIER", "Ending", None):
        try:
            RunEndResult(kind=bad_kind, effect_id="e")
            raise AssertionError(f"accepted RunEndResult kind {bad_kind!r}")
        except ValidationError:
            pass
    assert SPECIAL_END_KINDS == frozenset({EffectKind.ENDING, EffectKind.GAME_OVER})

    # Relation.unlocked_by removed (B(1)): absent from fields, rejected by extra="forbid"
    assert "unlocked_by" not in Relation.model_fields
    try:
        Relation(id="ru", subject="a", predicate="b", object="c", unlocked_by="u1")
        raise AssertionError("accepted Relation.unlocked_by")
    except ValidationError:
        pass

    # MODIFIER proposed once only: after commit_modifier(..., effect_id) it is not proposed again
    assert Playthrough().applied_modifiers == ()
    once = propose_effects(pt_with_flag, (cond,), (mod_eff,), ())
    assert [x.effect_id for x in once] == ["mod_e1"]
    pt_applied = commit_modifier(
        pt_with_flag,
        Modifier(id="envenenado", character_id="Jogador", source_flag_id=flag.id),
        "mod_e1",
    )
    assert pt_applied.applied_modifiers == ("mod_e1",) and len(pt_applied.modifiers) == 1
    assert propose_effects(pt_applied, (cond,), (mod_eff,), ()) == ()
    # idempotent: same commit again changes nothing
    assert commit_modifier(pt_applied, pt_applied.modifiers[0], "mod_e1") is pt_applied
    # declaration path (no effect_id) never records an applied MODIFIER Effect
    assert commit_modifier(pt_with_flag, mods[0]).applied_modifiers == ()
    # a normal Effect is unaffected by applied_modifiers
    assert [x.effect_id for x in propose_effects(pt_applied, conditions, effects, ())] == ["e1"]
    # applied_modifiers survives save/load JSON (persistence path)
    assert Playthrough.model_validate_json(pt_applied.model_dump_json()) == pt_applied
    assert Playthrough.model_validate(pt_applied.model_dump()) == pt_applied
    legacy = pt_applied.model_dump(mode="json")
    del legacy["applied_modifiers"]
    assert Playthrough.model_validate_json(__import__("json").dumps(legacy)).applied_modifiers == ()

    print("Playthrough / Flag kernel OK")
    print("Playthrough Phase 1 kernel OK")




if __name__ == "__main__":
    run_playthrough_kernel_tests()
