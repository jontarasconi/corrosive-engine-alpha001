# CORROSIVE ENGINE · Alpha 001
## Journal 001-B — Headless Heist orchestration

**SOFT PIPELINE · 2026-12-27 · Planning approved · New-session initialization accepted · Resume pending**

Deliver a headless session that can complete both Heist routes through public kernel calls, survive a save and resume, and produce confirmed turn evidence for later narration. The acceptance reference is direct kernel execution with equivalent inputs.

## Decision log

- [x] 001-A closed. The owner confirmed equivalent engine sources in two independently maintained repositories. Use the owner's [pinned revision](https://github.com/jontarasconi/corrosive-engine-alpha001/commit/65f5e118b2ddfd59f0ffe60056525d55b21763e7) at tag `engine-freeze-2026-12-30`. The previous team's archive resolves to `122acbe8c698f5f9d95229e4cf185d85a35c3849`. Record which checkout is used for each run.
- [x] Owner approved all eight 001-B defaults below.
- [x] Register the stage plan and acceptance criteria in this journal.

| Area | Approved default |
|---|---|
| Concurrency | One active writer per save slot |
| Time | Explicit external WORLD ticks only. No automatic ticks in Heist |
| Submission | One action per request |
| Identity | Orchestrator-generated action IDs |
| Persistence | Existing deterministic persistence is authoritative |
| Supplementary Soft storage | Deferred. Retain live presentation evidence in memory |
| Terminal state | Preserve final state and reject further gameplay |
| Dependencies | Existing Python and Pydantic environment. Historical baseline used Python 3.13.5 and Pydantic 2.14.4 |

Keep `ENGINE/deterministic/` frozen. All project artifacts use English. Interface names and file paths below are proposals pending contract review.

## Implementation register

### B01 — Review contracts and finalize interfaces

- [ ] Consult the verified integration map, Soft Pipeline brief, frozen public exports, execution, persistence, context, snapshot schema and Heist fixtures. Record the checkout and any material discrepancies.
- [ ] Confirm identifier constraints, duplicate and conflict semantics, write boundaries, save collisions, module compatibility and recovery after uncertain writes. Limit SaveSlot rules to save identifiers.
- [ ] Define how the single-writer assumption is enforced or documented. Specify request identity across live retries and its limits after restart.
- [ ] Finalize SoftSession.new, resume, opening_context and submit. Define SoftTurnResult fields for submission and action IDs, proposal, execution status, optional StepResult, denial reason, context and terminal outcome. Keep terminal outcome separate from execution status.

### B02 — Session lifecycle

- [ ] Add ENGINE/soft/__init__.py, session.py and results.py. Use only documented public kernel interfaces.
- [ ] Load heist.module.json, validate the slot, bootstrap and initialize with new_game. Retain GameState because new_game returns World. Protect existing saves against accidental replacement.
- [ ] Resume with load_state and the matching module. Restore terminal status and current context without bootstrapping, replaying effects or advancing time.
- [ ] Build the initial read-only view before input using build_context and a synthetic APPLIED TickApplication over the current world. Preserve visible scene and run continuity.

### B03 — Execute one turn

- [ ] Accept one typed request. Allocate unique identities for distinct requests, even when wording repeats. Preserve the original identity for retries. Prevent ID reuse after resume.
- [ ] Construct ActionProposal with verb, action_id, target_id and on_id. Support move, search, talk and use. Exclude effect operations and direct state edits.
- [ ] Capture the prior clock and invoke GameMaster.play_step once for a new action. On APPLIED retain result.state and build_context from the prior clock, returned status and resulting world. Never persist the same action twice.
- [ ] Return a structured internal result. Keep raw state, flags and decisions out of future prompts. Preserve confirmed evidence for repeated presentation without further execution.
- [ ] Recognize ENDING and GAME_OVER. Allow final-state inspection and prevent subsequent gameplay.

### B04 — Failure and recovery

- [ ] Separate invalid input, ActionDenied via error.reason, DUPLICATE, CONFLICT and technical errors. Do not substitute another action or disclose hidden prerequisites.
- [ ] Reconcile duplicates without repeating effects. Reject conflicts without overwriting records. Do not treat a duplicate as a fresh observable event.
- [ ] On uncertain persistence, suspend submissions, reload authoritative state and reconcile the original identity. If unresolved, report a technical failure and keep gameplay paused.
- [ ] Preserve confirmed state if context preparation or presentation fails. Retry only the failed read or presentation step. Never repeat actions, effects, ticks or records.

## Verification register

Each checkbox requires recorded evidence. Use isolated temporary saves and scripted typed inputs.

| Proposed test file under tests/soft/ | Coverage |
|---|---|
| test_session.py | B05 |
| test_execution.py | B06 |
| test_recovery.py | B07 |
| test_heist.py | B08 |

### B05 — Session checks

- [ ] Verify new game, valid and invalid slots, save collision handling, single-writer policy and initial context before input.
- [ ] Verify resume restores current location, visible continuity, clock and terminal status. Check that hidden content remains absent from the public view until authorized revelation.

### B06 — Execution checks

- [ ] Exercise all four verbs and an interaction without an effect. Compare each post-action context with direct construction from confirmed state.
- [ ] Reject malformed input before execution. Verify a kernel denial preserves both live and reloaded state and allows a later valid action.
- [ ] Test repeated identity, conflicting payload, intentionally repeated action and fresh identity after resume. Compare action, effect and tick records.
- [ ] Verify terminal handling and refusal of further gameplay with unchanged final saves.

### B07 — Recovery checks

- [ ] Simulate persistence failure before and after a possible write. Verify safe reconciliation or a paused session without false success.
- [ ] Simulate a failed context read and repeated presentation attempts after confirmation. Count play_step calls and confirm exactly one committed action.
- [ ] Validate saved snapshots against docs/snapshot.schema.json and verify deterministic replay.

### B08 — Heist parity and release

- [ ] Complete SCRIPT_FLOOR and SCRIPT_ITEM through Soft and directly through the kernel with equivalent identities. Compare confirmed outcomes and final state.
- [ ] Interrupt after h04, discard the session, resume and finish. Compare with an uninterrupted run.
- [ ] Check the reference ending against the fixture below. Run the new suite and all 16 published verification modules. Record commands, versions, pass counts and failures separately.
- [ ] Confirm zero changes under ENGINE/deterministic/. Document the Soft API, ownership, recovery guarantees and limitations in docs/SOFT_SESSION.md. Update this journal with evidence and remaining issues.

**Heist fixture expectations** — 10 actions, final room alley, inventory vault_key and jewels, ENDING, permanent unlock u_clean_job, day 1 at 22:30:00 and zero applied WORLD ticks. These are expected values from the supplied demo. No Soft turn-execution results have been recorded; the initialization checkpoint below records local verification.

## Follow-up scope

| Stage | Work carried forward |
|---|---|
| 001-C | Authorized projections, POV at action count, perception annotations, hidden/REVEAL, do_not_narrate and continuity filtering |
| 001-D | Scripted intent parsing, target resolution and clarification |
| 001-E | Scripted narration, independent claim review, four veto categories, bounded regeneration and exhaustion handling |
| 001-F | Interactive terminal and player-facing feedback |
| 001-G | Live provider integration and human playtesting |

Keep provider choice, game language, narrative freedom, dialogue semantics, durable presentation recovery and natural-language continuity authoring open for their respective stages.

## Delivery history

### 2026-12-27 — Planning checkpoint

- **Baseline** — 65f5e118b2ddfd59f0ffe60056525d55b21763e7.
- **Decision** — Proceed with the approved headless defaults.
- **Affected file** — journal_001B.md only.
- **Checks** — Scope and acceptance checklist reviewed against the session plan. The historical 16/16 result belongs to the frozen baseline. No implementation or test run in this checkpoint.
- **Next action** — B01. Verify the exact public contracts and finalize the session and result interfaces.

For each subsequent checkpoint, append date, revision, decision, changed files, checks and results, open issues and next action. Mark tasks complete only when supported by the entry.


### 2026-12-27 — SoftSession 001: new-session initialization

**Specialization:** SOFT PIPELINE. Scope limited to `SoftSession.new()`.

**Baseline and environment**

- Owner-pinned revision: `65f5e118b2ddfd59f0ffe60056525d55b21763e7`, tag `engine-freeze-2026-12-30`.
- Executed source: supplied `corrosive-alpha001-freeze-2026-12-30.tar.gz` checkout, HEAD and tag commit `122acbe8c698f5f9d95229e4cf185d85a35c3849`. The owner previously confirmed source equivalence between repositories. The pinned owner commit is absent from the archive; direct GitHub retrieval was unavailable. The standalone bundle clone failed because its history is incomplete. The tar archive provided the working checkout.
- Executed runtime: Python `3.13.5`, Pydantic `2.13.5`. Installation of the required `pydantic==2.14.4` failed because the package could not be retrieved in this environment. `requirements.txt` was not changed.
- Status: implementation complete for the requested slice; local verification passed; exact pinned revision and dependency verification remain open. No release claim is made.

**Decisions and rationale**

- Keep the bootstrapped `GameState`, not the `World` returned by `new_game`. Retain the Module, state, slot and data directory in internal fields. `opening_context` is the only intended presentation input; internal fields are omitted from the generated session representation. Python field privacy is a convention, not a security sandbox.
- Require an existing host-managed `data_dir` and a validated `SaveSlot`. Keep the approved one-writer-per-slot policy; the host is responsible for serialization. No directory creation, lock protocol, retries, recovery or deletion were added.
- Protect existing snapshot, orphan log and fixed temporary snapshot paths before `new_game`. Use the source-verified public `save_paths` helper, although it is not separately enumerated in `docs/ENGINE_CONTRACT.md`; the `.tmp` suffix is an observed frozen writer detail. `lstat` rejects existing entries including dangling symbolic links. This is a read-only preflight, not a duplicate persistence implementation. It does not protect against concurrent writers that violate the host policy. Recheck these two filename dependencies against the owner-pinned source before release.
- Use `load_state` after `new_game` to verify equality with the initial state before building context. This adds one read-only acceptance gate to the requested sequence. Construct the opening context through the canonical synthetic `TickApplication(status=APPLIED, world=state.world)` with the unchanged clock. No action or tick is applied.
- Expose a host-facing `SessionInitializationError` with stage, persistence status and chained cause. `not_started` means this initialization did not write; `uncertain` means a write may have occurred; `initialized` means `new_game` returned, not necessarily that readback or context construction succeeded. Never automatically remove files or claim rollback. Context construction failure leaves the save intact.
- Heist remains unchanged. A temporary JSON variant in the tests exercises a local hidden item, local hidden entity, visible scene/run continuity, remote subjects and nested immutability; no new Lore Module is delivered.

**Affected files**

- `ENGINE/soft/__init__.py` (new): exports `SoftSession` and `SessionInitializationError`.
- `ENGINE/soft/session.py` (new): initialization only.
- `tests/soft/test_session.py` (new): 17 isolated standard-library unittest cases.
- `journal_001B.md` (updated): prior planning retained and this checkpoint appended.
- No tracked frozen source, documentation, schema, fixture or dependency declaration was changed.

**Executed checks (archive revision / available runtime)**

- `python -m unittest -v alpha001.tests.soft.test_session`: 17/17 passed. Includes the real Heist JSON load, initial persisted-state parity, canonical context arguments, same-room hidden subjects, continuity and nested read-only views, no actions/ticks, missing/inaccessible/invalid input, invalid SaveSlot, bootstrap failure, snapshot/log/temp/symlink conflicts, kernel collision cause, missing directory, partial write, readback failure/mismatch, and context failure.
- All 16 modules from `docs/RUNNING.md`: 16/16 passed, including both deterministic Heist demo routes. The demo runs are kernel regressions, not Soft turn execution.
- Direct Heist opening: room `street`, day 1 `22:30:00`, phase `evening`, mode `interact`, exit `front_door` to `lobby`, empty visible items/entities/continuity/warnings, 0 actions, 0 ticks, reload equality `True`.
- `git diff --exit-code HEAD --`: exit 0 before copying the delivery files; all previously tracked checkout files unchanged. Only the new Soft package and test directory were untracked.

**Implementation register delta**

- B01: initialization signatures and error boundaries verified against the archive; owner revision confirmation and later interfaces remain open.
- B02: new-session initialization and opening context implemented; resume and results module not implemented.
- B05: new-session checks passed locally; pinned environment verification and resume checks remain open.
- B07: initialization-specific partial persistence and context failures exercised; turn recovery remains open.
- B08: local frozen regression suite passed; full Soft Heist execution and release gate remain open.
- Existing broad stage checkboxes remain pending where they include later scope or mandatory verification still outstanding.

**Next action:** apply the four delivered files to the owner-pinned checkout and run the new suite and all 16 published modules using Python `3.13.5` and `pydantic==2.14.4`. Confirm the `save_paths` and temporary snapshot naming behavior. Only after successful pinned verification close the initialization acceptance gate; do not implement the next feature in this delivery.


### 2026-12-27 — Owner-pinned initialization acceptance

**Specialization:** SOFT PIPELINE.

**Decision:** Accept the `SoftSession.new()` implementation slice. This closes the initialization acceptance gate, not the entire 001-B stage or the broader B01 contract-review checklist.

**Owner-reported verification**

- Checkout HEAD: `65f5e118b2ddfd59f0ffe60056525d55b21763e7`.
- Runtime: Python `3.13.5`, Pydantic `2.14.4`, isolated uv-managed virtual environment on Arch Linux.
- All 16 published deterministic verification modules passed before and after integration.
- `python -m unittest -v alpha001.tests.soft.test_session`: passed. The delivered suite contains 17 tests; the owner reported success without supplying the complete test transcript or count.
- `git diff --exit-code 65f5e118b2ddfd59f0ffe60056525d55b21763e7 -- ENGINE/deterministic/ modules/heist/ docs/ requirements.txt`: reported successful.
- Working tree inspection: reported successful; exact output not supplied.

The pinned runtime and revision verification blockers from the preceding checkpoint are resolved by the owner's reported results. The save-path and temporary-file behavior were exercised by the delivered tests; a separate owner-source inspection was not reported. No independent rerun on the owner's machine was performed.

**Affected files:** `ENGINE/soft/__init__.py`, `ENGINE/soft/session.py`, `tests/soft/test_session.py`, `journal_001B.md`. No new implementation changes in this acceptance checkpoint. The journal records the previously delivered implementation and the owner's verification.

**Remaining scope:** resume, result interfaces, action submission, turn recovery, Soft Heist parity and release checks. Existing single-writer and uncertain-persistence limitations remain. The broad implementation-register checkboxes remain open where they include unfinished work.

**Commit:** proposed message `feat(soft): initialize new sessions through frozen kernel`. Commit hash pending owner execution.

**Next action:** commit the accepted slice and journal; then review the proposed `SoftSession.resume()` scope before implementation.
