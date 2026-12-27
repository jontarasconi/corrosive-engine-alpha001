"""Isolated initialization checks using the frozen Heist JSON fixture."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from alpha001.ENGINE.deterministic import (
    TickApplication, TickStatus, bootstrap, load_module_file, load_state,
)
from alpha001.ENGINE.deterministic.context import build_context
from alpha001.ENGINE.deterministic.persistence import (
    SaveError, SaveSlot, WhySaveFail, save_paths,
)
from alpha001.ENGINE.soft import SessionInitializationError, SoftSession

HEIST = Path(__file__).resolve().parents[2] / "modules/heist/heist.module.json"
SOFT = "alpha001.ENGINE.soft.session"
PERSISTENCE = "alpha001.ENGINE.deterministic.persistence"


class SoftSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data_dir = self.root / "saves"
        self.data_dir.mkdir()
        self.slot = SaveSlot(player_id="player", playthrough_id="heist")

    def initialize(self, path: str | Path = HEIST) -> SoftSession:
        return SoftSession.new(path, self.slot, self.data_dir)

    def assert_failure(
        self, error: SessionInitializationError, stage: str, status: str,
        cause: type[Exception],
    ) -> None:
        self.assertEqual(error.stage, stage)
        self.assertEqual(error.persistence_status, status)
        self.assertIsInstance(error.__cause__, cause)

    def test_heist_initial_state_and_persistence(self) -> None:
        module = load_module_file(HEIST)
        initial = bootstrap(module)
        session = self.initialize()
        self.assertEqual(session._module, module)
        self.assertEqual(session._state, initial)
        self.assertEqual(session._slot, self.slot)
        self.assertEqual(session._data_dir, self.data_dir)
        self.assertEqual(session._state.world.player_room, "street")
        self.assertEqual(load_state(self.slot, self.data_dir), initial)
        snapshot, log = save_paths(self.slot, self.data_dir)
        self.assertTrue(snapshot.is_file())
        self.assertEqual(log.read_bytes(), b"")
        self.assertEqual(session._state.world.clock, module.clock)
        self.assertEqual(session._state.world.applied_ticks, ())
        self.assertEqual(session._state.actions, ())
        self.assertEqual(session.opening_context.clock, module.clock)
        self.assertEqual(session.opening_context.warnings, ())
        self.assertEqual(session.opening_context.glance.room_id, "street")
        self.assertNotIn("note", session.opening_context.glance.items)
        self.assertNotIn("guard", session.opening_context.glance.entities)
        self.assertNotIn("_module", repr(session))
        self.assertNotIn("_state", repr(session))

    def test_canonical_context_call(self) -> None:
        with patch(f"{SOFT}.build_context", wraps=build_context) as build:
            session = self.initialize()
        state = session._state
        application = TickApplication(status=TickStatus.APPLIED, world=state.world)
        build.assert_called_once_with(state.world.clock, application, state)
        self.assertEqual(session.opening_context, build_context(state.world.clock, application, state))

    def test_hidden_subjects_and_read_only_continuity(self) -> None:
        # The unmodified Heist starts with no continuity or hidden local entity.
        # A temporary declarative test variant exercises those boundaries.
        raw = json.loads(HEIST.read_text(encoding="utf-8"))
        for item in raw["items"]:
            if item["id"] in ("note", "lamp"):
                item["room"] = "street"
        raw["entities"][0].update(room="street", hidden=True)
        raw["continuity"] = {
            "street": {
                "light": {"value": "dim", "scope": "scene", "context": "street"},
                "remote": {"value": "offstage", "scope": "scene", "context": "office"},
            },
            "lamp": {"material": {"value": "brass", "scope": "run"}},
            "note": {"mark": {"value": "secret", "scope": "run"}},
            "guard": {"coat": {"value": "black", "scope": "run"}},
            "office": {"light": {"value": "bright", "scope": "run"}},
        }
        path = self.root / "perception-test.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        session = self.initialize(path)
        ctx = session.opening_context
        self.assertEqual(ctx.glance.items, ("lamp",))
        self.assertEqual(ctx.glance.entities, ())
        self.assertEqual(set(ctx.continuity), {"street", "lamp"})
        self.assertEqual(set(ctx.continuity["street"]), {"light"})
        self.assertEqual(ctx.continuity["lamp"]["material"]["value"], "brass")
        self.assertEqual(ctx.continuity["street"]["light"]["value"], "dim")
        self.assertEqual(load_state(self.slot, self.data_dir), session._state)
        self.assertIn("guard", session._state.continuity)
        self.assertIn("note", session._state.continuity)
        self.assertNotIn("locked", ctx.glance.exits[0].model_dump())
        self.assertNotIn("key_id", ctx.glance.exits[0].model_dump())
        with self.assertRaises(TypeError):
            ctx.continuity["other"] = {}  # type: ignore[index]
        with self.assertRaises(TypeError):
            ctx.continuity["street"]["other"] = {}  # type: ignore[index]
        with self.assertRaises(TypeError):
            ctx.continuity["street"]["light"]["value"] = "bright"  # type: ignore[index]
        with self.assertRaises(ValidationError):
            ctx.glance.room_id = "office"
        with self.assertRaises(ValidationError):
            ctx.clock = ctx.clock

    def test_missing_module(self) -> None:
        with self.assertRaises(SessionInitializationError) as raised:
            self.initialize(self.root / "absent.json")
        self.assert_failure(raised.exception, "module_file", "not_started", FileNotFoundError)
        self.assertEqual(list(self.data_dir.iterdir()), [])

    def test_inaccessible_module(self) -> None:
        error = PermissionError("read denied")
        with patch(f"{SOFT}.load_module_file", side_effect=error):
            with self.assertRaises(SessionInitializationError) as raised:
                self.initialize()
        self.assert_failure(raised.exception, "module_file", "not_started", PermissionError)
        self.assertIs(raised.exception.__cause__, error)
        self.assertEqual(list(self.data_dir.iterdir()), [])

    def test_invalid_json_and_module(self) -> None:
        for raw in (b"{", b"{}", b'\xef\xbb\xbf{}', b'{"id": "a", "id": "b"}', b'\xff'):
            with self.subTest(raw=raw):
                path = self.root / "invalid.json"
                path.write_bytes(raw)
                with self.assertRaises(SessionInitializationError) as raised:
                    self.initialize(path)
                self.assert_failure(raised.exception, "module_validation", "not_started", ValueError)
                self.assertEqual(list(self.data_dir.iterdir()), [])

    def test_invalid_slot_rejected_by_kernel_type(self) -> None:
        with self.assertRaises(ValidationError):
            SaveSlot(player_id="bad_id", playthrough_id="heist")
        self.assertEqual(list(self.data_dir.iterdir()), [])

    def test_bootstrap_failure(self) -> None:
        error = RuntimeError("bootstrap failure")
        with patch(f"{SOFT}.bootstrap", side_effect=error):
            with self.assertRaises(SessionInitializationError) as raised:
                self.initialize()
        self.assert_failure(raised.exception, "bootstrap", "not_started", RuntimeError)
        self.assertIs(raised.exception.__cause__, error)
        self.assertEqual(list(self.data_dir.iterdir()), [])

    def test_existing_slot_unchanged(self) -> None:
        first = self.initialize()
        before = {p.name: p.read_bytes() for p in self.data_dir.iterdir()}
        with patch(f"{SOFT}.new_game") as persist:
            with self.assertRaises(SessionInitializationError) as raised:
                self.initialize()
            persist.assert_not_called()
        self.assert_failure(raised.exception, "slot_conflict", "not_started", FileExistsError)
        self.assertEqual({p.name: p.read_bytes() for p in self.data_dir.iterdir()}, before)
        self.assertEqual(load_state(self.slot, self.data_dir), first._state)

    def test_orphan_log_and_temporary_snapshot_unchanged(self) -> None:
        snapshot, log = save_paths(self.slot, self.data_dir)
        for artifact in (log, snapshot.with_name(snapshot.name + ".tmp")):
            with self.subTest(artifact=artifact.name):
                artifact.write_bytes(b"existing data")
                with self.assertRaises(SessionInitializationError) as raised:
                    self.initialize()
                self.assert_failure(raised.exception, "slot_conflict", "not_started", FileExistsError)
                self.assertEqual(artifact.read_bytes(), b"existing data")
                self.assertFalse(snapshot.exists())
                artifact.unlink()

    def test_dangling_save_symlink_rejected(self) -> None:
        snapshot, _ = save_paths(self.slot, self.data_dir)
        target = self.root / "missing-target"
        snapshot.symlink_to(target)
        with self.assertRaises(SessionInitializationError) as raised:
            self.initialize()
        self.assert_failure(raised.exception, "slot_conflict", "not_started", FileExistsError)
        self.assertTrue(snapshot.is_symlink())
        self.assertFalse(target.exists())

    def test_kernel_slot_conflict_preserves_reason(self) -> None:
        error = SaveError(WhySaveFail.SLOT_EXISTS)
        with patch(f"{SOFT}.new_game", side_effect=error):
            with self.assertRaises(SessionInitializationError) as raised:
                self.initialize()
        self.assert_failure(raised.exception, "slot_conflict", "not_started", SaveError)
        self.assertIs(raised.exception.__cause__, error)
        self.assertIs(error.reason, WhySaveFail.SLOT_EXISTS)

    def test_missing_persistence_directory(self) -> None:
        self.data_dir.rmdir()
        with self.assertRaises(SessionInitializationError) as raised:
            self.initialize()
        self.assert_failure(raised.exception, "persistence", "uncertain", FileNotFoundError)
        self.assertFalse(self.data_dir.exists())

    def test_partial_persistence_failure_leaves_artifacts(self) -> None:
        error = OSError("snapshot write failed")
        with patch(f"{PERSISTENCE}.write_snapshot", side_effect=error):
            with self.assertRaises(SessionInitializationError) as raised:
                self.initialize()
        self.assert_failure(raised.exception, "persistence", "uncertain", OSError)
        self.assertIs(raised.exception.__cause__, error)
        snapshot, log = save_paths(self.slot, self.data_dir)
        self.assertFalse(snapshot.exists())
        self.assertTrue(log.exists())
        with self.assertRaises(SessionInitializationError) as conflict:
            self.initialize()
        self.assertEqual(conflict.exception.stage, "slot_conflict")

    def test_readback_failure_reports_initialized_persistence(self) -> None:
        error = SaveError(WhySaveFail.WORLD_MISMATCH)
        with patch(f"{SOFT}.load_state", side_effect=error):
            with self.assertRaises(SessionInitializationError) as raised:
                self.initialize()
        self.assert_failure(raised.exception, "persistence_verification", "initialized", SaveError)
        self.assertIs(raised.exception.__cause__, error)
        self.assertEqual(load_state(self.slot, self.data_dir), bootstrap(load_module_file(HEIST)))

    def test_readback_mismatch_rejected(self) -> None:
        with patch(f"{SOFT}.load_state", return_value=object()):
            with patch(f"{SOFT}.build_context") as build:
                with self.assertRaises(SessionInitializationError) as raised:
                    self.initialize()
                build.assert_not_called()
        self.assert_failure(raised.exception, "persistence_verification", "initialized", ValueError)
        self.assertEqual(load_state(self.slot, self.data_dir), bootstrap(load_module_file(HEIST)))

    def test_context_failure_preserves_initialized_state(self) -> None:
        error = RuntimeError("context unavailable")
        with patch(f"{SOFT}.build_context", side_effect=error):
            with self.assertRaises(SessionInitializationError) as raised:
                self.initialize()
        self.assert_failure(raised.exception, "opening_context", "initialized", RuntimeError)
        self.assertIs(raised.exception.__cause__, error)
        stored = load_state(self.slot, self.data_dir)
        self.assertEqual(stored, bootstrap(load_module_file(HEIST)))
        self.assertEqual(stored.actions, ())
        self.assertEqual(stored.world.applied_ticks, ())
        with self.assertRaises(SessionInitializationError) as conflict:
            self.initialize()
        self.assertEqual(conflict.exception.stage, "slot_conflict")


if __name__ == "__main__":
    unittest.main()
