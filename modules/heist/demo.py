"""Heist demo: scripted runs through the deterministic engine, end to end. No LLM."""
from __future__ import annotations

import tempfile
from pathlib import Path

from alpha001.ENGINE.deterministic.verbs import Verb
from alpha001.ENGINE.deterministic.deny import ActionDenied, WhyDeny
from alpha001.ENGINE.deterministic.World import TickApplication, TickStatus
from alpha001.ENGINE.deterministic.persistence import SaveSlot, GameState, new_game, load_state, state_fingerprint
from alpha001.ENGINE.deterministic.Module import Module, bootstrap, dump_module_json, load_module_file
from alpha001.ENGINE.deterministic.context import build_context
from alpha001.ENGINE.deterministic.Playthrough import build_player_pov
from alpha001.ENGINE.deterministic.glance import read_glance
from alpha001.ENGINE.deterministic.GameMaster import ActionProposal, play_step, StepResult
from alpha001.modules.heist.module import HEIST

Step = tuple[str, Verb, str | None, str | None]  # (action_id, verb, target_id, on_id)

# Story steps only. SEARCH the floor (room id) of the office and of the vault.
SCRIPT_FLOOR: tuple[Step, ...] = (
    ("h01", Verb.MOVE, "front_door", None),   # street -> lobby
    ("h01b", Verb.USE, "lamp", None),         # use the lobby lamp (not taken; r_lamp has no Effect)
    ("h02", Verb.TALK, "guard", None),        # distract the guard
    ("h03", Verb.MOVE, "office_door", None),  # lobby -> office
    ("h04", Verb.SEARCH, "office", None),     # search the office floor: the vault key
    ("h05", Verb.MOVE, "office_door", None),  # office -> lobby
    ("h06", Verb.MOVE, "vault_door", None),   # the key opens the vault
    ("h07", Verb.SEARCH, "vault", None),      # search the vault floor: the jewels
    ("h08", Verb.MOVE, "vault_door", None),   # vault -> lobby
    ("h09", Verb.MOVE, "back_door", None),    # escape -> ENDING
)
# Same story, searching the items themselves.
SCRIPT_ITEM: tuple[Step, ...] = tuple(
    (aid, verb, {"h04": "vault_key", "h07": "jewels"}.get(aid, target), on) for aid, verb, target, on in SCRIPT_FLOOR
)
STORY_ACTIONS = len(SCRIPT_FLOOR)  # 10


def _at(script: tuple[Step, ...], action_id: str) -> int:
    """Index of a story step by action_id (positions shift when steps are inserted)."""
    return next(i for i, action in enumerate(script) if action[0] == action_id)


SCRIPTS: tuple[tuple[str, tuple[Step, ...]], ...] = (("floor", SCRIPT_FLOOR), ("item", SCRIPT_ITEM))


HEIST_JSON_PATH = Path(__file__).with_name("heist.module.json")


def start(data_dir: Path, run_id: str = "heist", module: Module = HEIST) -> tuple[SaveSlot, GameState]:
    slot = SaveSlot(player_id="player", playthrough_id=run_id)
    state = bootstrap(module)
    new_game(slot, state.world, data_dir, state.playthrough, state.cast, state.mode, state.continuity)
    return slot, state


def step(slot: SaveSlot, state: GameState, data_dir: Path, action: Step, echo: bool = False,
         module: Module = HEIST) -> StepResult:
    action_id, verb, target_id, on_id = action
    result = play_step(slot, state, module, ActionProposal(verb=verb, action_id=action_id, target_id=target_id, on_id=on_id),
                       data_dir)
    if echo:
        w = result.state.world
        line = f"{action_id} {verb.value:<6} {target_id or '':<12} -> {w.player_room:<7} {w.clock.hour:02d}:{w.clock.minute:02d}"
        extras = [*(f"+{f}" for f in result.new_flags),
                  *(f"{d.proposal.effect_id}:{'ok' if d.approved else d.reason}" for d in result.decisions)]
        if result.run_end is not None:
            extras.append(f"RUN END {result.run_end.kind}")
        print(line, " ".join(extras))
    return result


def play(data_dir: Path, run_id: str = "heist", echo: bool = False,
         script: tuple[Step, ...] = SCRIPT_FLOOR,
         module: Module = HEIST) -> tuple[SaveSlot, tuple[StepResult, ...]]:
    slot, state = start(data_dir, run_id, module=module)
    results: list[StepResult] = []
    for action in script:
        result = step(slot, state, data_dir, action, echo, module=module)
        state = result.state
        results.append(result)
    return slot, tuple(results)


def _denied(slot: SaveSlot, state: GameState, data_dir: Path, action: Step, reason: WhyDeny) -> None:
    try:
        step(slot, state, data_dir, action)
    except ActionDenied as e:
        assert e.reason is reason, (action, e.reason)
        return
    raise AssertionError(f"expected {reason.value} for {action}")


def _assert_ending(final: GameState, actions: int, notifications: tuple[str, ...]) -> None:
    w, pt = final.world, final.playthrough
    # actions are not Ticks: the clock stays at 22:30 (no apply_elapsed in this run)
    assert (w.clock.day, w.clock.hour, w.clock.minute, w.clock.second) == (1, 22, 30, 0)
    assert len(final.actions) == actions and w.applied_ticks == ()
    assert set(w.inventory) == {"vault_key", "jewels"}
    assert w.player_room == "alley" and w.run_end == "ENDING"
    assert pt.permanent_unlocks == ("u_clean_job",)
    assert final.cast.notifications == notifications
    # DISPARAR: every committed Effect and the ENDING were released, then applied (r_lamp has no Effect)
    assert w.applied_effects == (*notifications, "e_escape")
    assert w.effect_released == w.applied_effects
    assert not {"r_lamp", "lamp"} & set(w.effect_released)


def run_heist_kernel_tests() -> None:
    story = ("e_guard_leaves", "e_take_key", "e_take_jewels")
    # r_lamp: USE trigger without on_id and without an Effect; every USE on_id still composes under the
    # PERSON/CREATURE rule (heist declares none)
    r_lamp = next(t for t in HEIST.triggers if t.relation_id == "r_lamp")
    assert r_lamp.verb is Verb.USE and r_lamp.on_id is None
    assert not any(e.required_relation_id == "r_lamp" for e in HEIST.effects)
    assert all(t.on_id is None for t in HEIST.triggers)
    with tempfile.TemporaryDirectory() as temp:
        data_dir = Path(temp)
        # --- street / lobby probes: locked doors, TALK and USE contract; no time is consumed ---
        slot, state = start(data_dir, "probe")
        _denied(slot, state, data_dir, ("p0", Verb.TALK, "guard", None), WhyDeny.TARGET_NOT_FOUND)  # guard not in street
        lobby = step(slot, state, data_dir, ("p1", Verb.MOVE, "front_door", None)).state
        for door in ("vault_door", "back_door"):
            _denied(slot, lobby, data_dir, ("p2", Verb.MOVE, door, None), WhyDeny.LOCKED)
        _denied(slot, lobby, data_dir, ("p3", Verb.TALK, None, None), WhyDeny.TARGET_NOT_FOUND)     # target required
        _denied(slot, lobby, data_dir, ("p3", Verb.TALK, "lamp", None), WhyDeny.TARGET_NOT_FOUND)   # item, not entity
        _denied(slot, lobby, data_dir, ("p3", Verb.SEARCH, None, None), WhyDeny.TARGET_NOT_FOUND)   # SEARCH needs target
        _denied(slot, lobby, data_dir, ("p3", Verb.USE, "lamp", "guard"), WhyDeny.TARGET_NOT_FOUND) # room item + on_id
        assert load_state(slot, data_dir) == lobby
        lamp = step(slot, lobby, data_dir, ("p4", Verb.USE, "lamp", None))
        assert lamp.status is TickStatus.APPLIED and lamp.new_flags == ("flag:r_lamp",) and lamp.decisions == ()
        assert lamp.state.world == lobby.world  # USE does not take items; r_lamp has no Effect
        assert "lamp" in read_glance(lamp.state.world).items

        # --- both full story scripts reach ENDING ---
        finals: dict[str, GameState] = {}
        for name, script in SCRIPTS:
            slot, results = play(data_dir, f"heist-{name}", script=script)
            final = results[-1].state
            assert all(r.status is TickStatus.APPLIED for r in results)
            _assert_ending(final, STORY_ACTIONS, story)
            # effect_released / applied_effects: same effect ids as before; a trigger match alone never releases
            assert final.world.effect_released == final.world.applied_effects == (*story, "e_escape")
            for r in results:
                assert r.state.world.effect_released == r.state.world.applied_effects
                released = r.state.world.effect_released
                assert final.world.effect_released[:len(released)] == released  # grows in order, never rewritten
            assert "e_reveal_note" not in final.world.effect_released and "e_reveal_note" not in final.world.applied_effects
            assert set(final.world.applied_effects) == {"e_guard_leaves", "e_take_key", "e_take_jewels", "e_escape"}
            assert STORY_ACTIONS == 10
            pt = final.playthrough
            assert {f.relation_id for f in pt.flags} == {
                "r_lobby", "r_lamp", "r_distract", "r_key", "r_vault", "r_jewels", "r_escape"}
            # h01b: USE lamp in the lobby raises r_lamp, takes nothing, changes no World fact
            i_lamp = _at(script, "h01b")
            lamp_step = results[i_lamp]
            assert script[i_lamp] == ("h01b", Verb.USE, "lamp", None)
            assert lamp_step.new_flags == ("flag:r_lamp",) and lamp_step.decisions == ()
            assert lamp_step.state.world == results[i_lamp - 1].state.world
            assert "lamp" in read_glance(lamp_step.state.world).items and "lamp" not in final.world.inventory
            assert next(e for e in final.world.entities if e.id == "guard").room == "street"
            assert all(not d.locked for d in final.world.doors if d.id in ("vault_door", "back_door"))
            assert results[-1].run_end is not None and results[-1].run_end.effect_id == "e_escape"
            assert [(m.id, m.character_id) for m in pt.modifiers] == [("suspicious", "guard")]
            # TALK: h02 first time applies, distracts the guard
            i_talk = _at(script, "h02")
            h02 = results[i_talk]
            assert h02.new_flags == ("flag:r_distract",)
            assert [(d.proposal.effect_id, d.approved) for d in h02.decisions] == [("e_guard_leaves", True)]
            # replaying h02 is DUPLICATE
            dup = step(slot, h02.state, data_dir, script[i_talk])
            assert dup.status is TickStatus.DUPLICATE and dup.state == h02.state
            # TALK guard after the guard left the lobby
            _denied(slot, h02.state, data_dir, ("t9", Verb.TALK, "guard", None), WhyDeny.TARGET_NOT_FOUND)
            # Player POV knows the visited rooms
            pov = {i.key for i in build_player_pov(pt, len(final.actions)).items}  # action count, not applied ticks
            assert {"room:lobby", "room:vault"} <= pov
            assert load_state(slot, data_dir) == final
            # after ENDING: refused, no time consumed, slot still loadable
            _denied(slot, final, data_dir, ("h10", Verb.TALK, "guard", None), WhyDeny.RUN_ENDED)
            assert load_state(slot, data_dir) == final
            # replaying an applied MOVE is a no-op
            i_office = _at(script, "h03")
            assert step(slot, results[i_office].state, data_dir, script[i_office]).status is TickStatus.DUPLICATE
            # determinism: an independent run ends in the identical state
            _, again = play(data_dir, f"heist-{name}-b", script=script)
            assert again[-1].state == final
            finals[name] = final
        # the two SEARCH forms reach the same World
        assert finals["floor"].world == finals["item"].world

        # --- office probes after h03, before h04 (both scripts), then the story continues to ENDING ---
        for name, script in SCRIPTS:
            slot, state = start(data_dir, f"office-{name}")
            i_office = _at(script, "h03")
            for action in script[:i_office + 1]:  # through h03: lobby -> office
                state = step(slot, state, data_dir, action).state
            office = state
            assert office.world.player_room == "office"
            g0 = read_glance(office.world)
            assert "note" not in g0.items and "desk" in g0.items and "vault_key" in g0.items
            for action_id, alias in (("w1", "wall"), ("w2", "walls")):
                wall = step(slot, state, data_dir, (action_id, Verb.SEARCH, alias, None))
                assert wall.status is TickStatus.APPLIED and wall.new_flags == () and wall.decisions == ()
                assert wall.state.world == office.world and read_glance(wall.state.world).items == g0.items
                state = wall.state
            desk = step(slot, state, data_dir, ("d1", Verb.SEARCH, "desk", None))
            assert desk.new_flags == ("flag:r_note",)
            assert [(d.proposal.effect_id, d.approved) for d in desk.decisions] == [("e_reveal_note", True)]
            g1 = read_glance(desk.state.world)
            assert "note" in g1.items and "desk" in g1.items and "vault_key" in g1.items
            assert desk.state.world.clock == office.world.clock
            assert desk.state.world.effect_released == desk.state.world.applied_effects == ("e_guard_leaves", "e_reveal_note")
            state = desk.state
            i_key = _at(script, "h04")
            assert i_key == i_office + 1
            key = step(slot, state, data_dir, script[i_key])  # h04 still finds the key
            assert key.new_flags == ("flag:r_key",) and "vault_key" in key.state.world.inventory
            state = key.state
            for action in script[i_key + 1:]:
                state = step(slot, state, data_dir, action).state
            _assert_ending(state, STORY_ACTIONS + 3, ("e_guard_leaves", "e_reveal_note", "e_take_key", "e_take_jewels"))
            assert STORY_ACTIONS + 3 == 13
            assert load_state(slot, data_dir) == state

        # --- Phase 3: declarative heist.module.json round-trip + identical replay proof ---
        heist_json = load_module_file(HEIST_JSON_PATH)
        assert heist_json == HEIST
        assert dump_module_json(heist_json) == dump_module_json(HEIST)
        assert HEIST_JSON_PATH.read_text(encoding="utf-8") == dump_module_json(HEIST)
        for name, script in SCRIPTS:
            py_slot, py_results = play(data_dir, f"heist-py-{name}", script=script, module=HEIST)
            js_slot, js_results = play(data_dir, f"heist-json-{name}", script=script, module=heist_json)
            assert len(js_results) == len(py_results)
            before_clock = bootstrap(HEIST).world.clock
            for py_r, js_r in zip(py_results, js_results):
                assert js_r == py_r
                assert state_fingerprint(js_r.state) == state_fingerprint(py_r.state)
                py_ctx = build_context(before_clock, TickApplication(status=py_r.status, world=py_r.state.world), py_r.state)
                js_ctx = build_context(before_clock, TickApplication(status=js_r.status, world=js_r.state.world), js_r.state)
                assert js_ctx == py_ctx
                before_clock = py_r.state.world.clock
            assert load_state(js_slot, data_dir) == load_state(py_slot, data_dir)
            assert state_fingerprint(js_results[-1].state) == state_fingerprint(finals[name])

    print("Heist kernel OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        for name, script in SCRIPTS:
            print(f"== {HEIST.title} ({name}) ==")
            slot, results = play(Path(temp), f"heist-{name}", echo=True, script=script)
            final = results[-1].state
            print("actions:", len(final.actions), "| inventory:", final.world.inventory,
                  "| unlocks:", final.playthrough.permanent_unlocks, "| run_end:", final.world.run_end)
    run_heist_kernel_tests()
