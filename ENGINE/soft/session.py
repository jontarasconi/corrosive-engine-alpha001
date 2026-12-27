"""Initialize a new session through the frozen deterministic kernel."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from alpha001.ENGINE.deterministic import (
    GameState,
    Module,
    TickApplication,
    TickStatus,
    bootstrap,
    load_module_file,
    load_state,
)
from alpha001.ENGINE.deterministic.context import NarrationContext, build_context
from alpha001.ENGINE.deterministic.persistence import (
    SaveError,
    SaveSlot,
    WhySaveFail,
    new_game,
    save_paths,
)

InitializationStage = Literal[
    "module_file", "module_validation", "bootstrap", "slot_conflict",
    "persistence", "persistence_verification", "opening_context",
]
PersistenceStatus = Literal["not_started", "uncertain", "initialized"]


class SessionInitializationError(Exception):
    """Host-facing failure; initialized means new_game returned successfully."""

    def __init__(
        self, stage: InitializationStage, persistence_status: PersistenceStatus,
    ) -> None:
        self.stage: InitializationStage = stage
        self.persistence_status: PersistenceStatus = persistence_status
        super().__init__(
            f"Session initialization failed at {stage}; "
            f"persistence status: {persistence_status}."
        )


@dataclass(frozen=True, slots=True)
class SoftSession:
    """Use new() to initialize; only opening_context is presentation input.

    The host must serialize all writers for a slot. Kernel state and Module
    contents remain internal to the orchestration layer.
    """

    _module: Module = field(repr=False)
    _state: GameState = field(repr=False)
    _slot: SaveSlot = field(repr=False)
    _data_dir: Path = field(repr=False)
    opening_context: NarrationContext

    @classmethod
    def new(
        cls, module_path: str | Path, slot: SaveSlot, data_dir: Path,
    ) -> SoftSession:
        """Initialize an unused slot in an existing persistence directory."""
        try:
            module = load_module_file(module_path)
        except OSError as error:
            raise SessionInitializationError("module_file", "not_started") from error
        except Exception as error:
            raise SessionInitializationError("module_validation", "not_started") from error

        try:
            state = bootstrap(module)
        except Exception as error:
            raise SessionInitializationError("bootstrap", "not_started") from error

        try:
            snapshot, log = save_paths(slot, data_dir)
            # The frozen writer uses a fixed sibling .tmp path for its snapshot.
            temporary = snapshot.with_name(snapshot.name + ".tmp")
            for path in (snapshot, log, temporary):
                try:
                    path.lstat()
                except FileNotFoundError:
                    continue
                raise FileExistsError(f"Save artifact already exists: {path}")
        except FileExistsError as error:
            raise SessionInitializationError("slot_conflict", "not_started") from error
        except Exception as error:
            raise SessionInitializationError("persistence", "not_started") from error

        try:
            new_game(
                slot, state.world, data_dir, state.playthrough, state.cast,
                state.mode, state.continuity,
            )
        except SaveError as error:
            if error.reason is WhySaveFail.SLOT_EXISTS:
                raise SessionInitializationError("slot_conflict", "not_started") from error
            raise SessionInitializationError("persistence", "uncertain") from error
        except Exception as error:
            raise SessionInitializationError("persistence", "uncertain") from error

        try:
            if load_state(slot, data_dir) != state:
                raise ValueError("Persisted initial state differs from bootstrap state.")
        except Exception as error:
            raise SessionInitializationError("persistence_verification", "initialized") from error

        try:
            opening = build_context(
                state.world.clock,
                TickApplication(status=TickStatus.APPLIED, world=state.world),
                state,
            )
        except Exception as error:
            raise SessionInitializationError("opening_context", "initialized") from error

        return cls(
            _module=module, _state=state, _slot=slot, _data_dir=data_dir,
            opening_context=opening,
        )
