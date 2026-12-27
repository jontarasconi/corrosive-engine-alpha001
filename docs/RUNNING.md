# Corrosive Engine — Running & Verification Guide

## 1. Environment Setup

Tested on **Python 3.13.5** with pinned `pydantic==2.14.4`.

From the parent folder containing `alpha001/` (e.g. `/workspace`):

```bash
python3 -m venv .venv
.venv/bin/pip install -r alpha001/requirements.txt
```

> Always invoke modules from the **parent directory** of `alpha001/` using `python3 -m alpha001....`.

---

## 2. Run All 16 Verification Modules (14 Deterministic Kernels + Import Check + Heist Demo)

Single reproducible command (exits non-zero on the first failure):

```bash
for m in   alpha001.test_imports   alpha001.ENGINE.deterministic.World   alpha001.ENGINE.deterministic.deny   alpha001.ENGINE.deterministic.text   alpha001.ENGINE.deterministic.verbs   alpha001.ENGINE.deterministic.door   alpha001.ENGINE.deterministic.warn   alpha001.ENGINE.deterministic.glance   alpha001.ENGINE.deterministic.continuity   alpha001.ENGINE.deterministic.Cast   alpha001.ENGINE.deterministic.Playthrough   alpha001.ENGINE.deterministic.persistence   alpha001.ENGINE.deterministic.context   alpha001.ENGINE.deterministic.GameMaster   alpha001.ENGINE.deterministic.Module   alpha001.modules.heist.demo; do
  echo "=== $m ==="
  python3 -W ignore::RuntimeWarning -m "$m" || exit 1
done
```

`alpha001.modules.heist.demo` runs both the Python `HEIST` fixture and `modules/heist/heist.module.json`, verifying canonical JSON round-trip and bit-for-bit identical replay (`StepResult`, `GameState`, `state_fingerprint`, and `NarrationContext`).

---

## 3. Load & Validate a Custom JSON Module from CLI

```bash
python3 -c '
from alpha001.ENGINE.deterministic import load_module_file, bootstrap
mod = load_module_file("alpha001/modules/heist/heist.module.json")
state = bootstrap(mod)
print("OK:", mod.id, "| rooms:", len(state.world.rooms), "| start:", state.world.player_room)
'
```

Replace the file path with your own `.module.json` to validate strict JSON syntax, schema fields, cross-references, and initial continuity trays.

---

## 4. Handoff Kit Contents & Exclusions

**Included in the Alpha 001 Handoff Kit:**
- `requirements.txt` — pinned runtime dependency (`pydantic==2.14.4`)
- `CONSTRAINTS.md` — repository engineering floor
- `docs/PRD.md` — Alpha 001 product requirements & freeze scope
- `docs/ENGINE_CONTRACT.md` — frozen public API surface
- `docs/SOFT_INTEGRATION.md` — ENGINE ↔ Soft Engine integration guide
- `docs/MODULE_AUTHORING.md` — declarative JSON Module authoring guide + minimal example
- `docs/GLOSSARY.md` — Corrosive Engine terminology
- `docs/INVARIANTS.md` — non-negotiable architectural invariants
- `docs/RUNNING.md` — this setup and verification guide
- `docs/module.schema.json` — Draft 2020-12 schema for `Module`
- `docs/snapshot.schema.json` — Draft 2020-12 schema for `Snapshot` / `GameState`
- `modules/heist/heist.module.json` & `modules/heist/demo.py` — neutral reference fixture & replay proof

**Explicitly excluded from the Handoff Kit:**
- `docs/bStorm_001.md` — legacy exploratory brainstorm note kept only for local historical archive; not part of the frozen specification.
- `docs/JOURNAL_*.md` — internal engineering session logs.
