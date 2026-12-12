# Shared agent instructions (canonical)

This file is the single source of shared rules for every AI coding agent working here: Claude Code, OpenAI Codex, and Google Antigravity / Gemini. `CLAUDE.md` and `GEMINI.md` only point back to it. The agents do not share conversation history; **the repository is the only shared memory.**

## Workflow: READ → VERIFY → CONTINUE → TEST → CHECKPOINT → HANDOFF

1. **READ** at session start, in this order: `docs/HANDOFF.md` (top entry), `docs/STATE.md`, `docs/TASKS.md` (find the IN PROGRESS / BLOCKED task). Then read `docs/architecture.md` and `docs/DECISIONS.md` only when relevant.
2. **VERIFY**: run `git status` when the folder is a Git repository. (Since 2026-11-21 a local repository exists on `main` with **no commits and no remote**, so `git status` shows everything as untracked. Until a first commit exists, compare file hashes or timestamps and never assume a clean tree.) Confirm that claims in the docs match the code before relying on them. Source code wins over documentation.
3. **CONTINUE** the active task from its recorded next action. Do not restart, re-scaffold or rewrite working components. Make minimal, targeted changes.
4. **TEST**: run the relevant tests (see the commands below). Never record a test as passed unless it ran and passed in this session.
5. **CHECKPOINT** after each meaningful step (feature or subtask done, interface change, significant fix, decision, test cycle, blocker, pause). Update `docs/TASKS.md` and `docs/STATE.md`; update `docs/HANDOFF.md` when the continuation point moves; add to `docs/DECISIONS.md` for architectural choices.
6. **HANDOFF**: before ending, write a new top entry in `docs/HANDOFF.md` (keep at most 3 entries). It must let the next agent continue with no prior conversation. **Every session ends with the repository in a recoverable, documented state.**

## Preventing duplicate and conflicting work

- Before starting, check `docs/TASKS.md` for an existing task. Reuse its ID rather than creating a duplicate. Set the `Agent` field when you take a task, and clear it when you hand off.
- If a task shows another agent as active with a recent handoff, do not edit the same files. Pick other work or ask the user.
- Preserve uncommitted and user changes. Never reset, delete, reformat or overwrite files you did not intend to change. If two agents changed the same file, stop and describe the conflict before continuing.
- Prefer separate branches or worktrees for truly parallel work, once the project is under Git.
- **Never commit, push, merge, force-reset or publish without explicit user permission.**

## Project rules

- **The serving model bundle in `models/` (version `e4ce910fa0f5`, trained on PaySim + IBM TabFormer) is production. Never modify, retrain into, or replace it unless the owner explicitly asks; replacement and rollback go only through `src/realdata/promote.py`.** The previous bundle `3c63142a5991` was replaced at the owner's request on 2026-11-22 and is archived byte for byte in `models/archive/3c63142a5991/` for rollback (D-033); never modify `models/archive/`. Research goes in a fresh directory under `models/research/<phase>-<date>/`. Never alter or re-run finished research directories: an evaluation marked `FINAL_EVALUATION_STARTED` is one-shot.
- Historical study modules (`src/validate_models.py`, `src/research_data.py`, `src/model_evaluation.py`, `src/phase4_study.py`, `src/external_data.py`, `src/phase5/*.py`, `src/phase6/*.py`, `src/phase7/*.py`, `src/phase8/*.py`, `src/phase9/*.py`, `src/phase10/*.py` (except `diagnose.py` and the operational `service.py` and `validate.py`), `src/phase11/study.py` and the Phase 11 inputs it locks (`web/risk.js`, `web/policy.js`, `web/features11.js`, `web/sim11.js`, `web/sim11-export.mjs`), `src/features.py`, `src/risk_engine.py`, `src/synthetic.py`, `data/generate_dataset.py`, `app/schemas.py`) are pinned by SHA-256 in the frozen locks of Phases 3–11. Changing them breaks their reproducibility checks. Put new research code in new modules.
- No threshold, rule or model choice may use final-test labels. Freeze first, then evaluate once.
- Do not present synthetic or simulated results as real-world performance.
- Load joblib bundles only through the hash-checked loader (`src/model_artifacts.load_artifacts`) and only from trusted local paths. Never unpickle downloaded files except through the allow-listed loader in `src/external_data.py`.
- Code style follows the existing code: Python 3.11/3.12, small functions, no new dependencies without a recorded decision, money as `Decimal` cents at the API boundary, and comments only where the reasoning is not obvious.
- Shadow mode (`FRAUD_SHADOW_GUARD_DIR`, or `FRAUD_SHADOW_URL` for the isolated service) must never change a serving decision; `tests/test_shadow.py` and `tests/test_phase8_infra.py` guard this.
- Register every model in `configs/model-registry.json` (exactly one `production` entry; see `docs/phase14/MODEL-SELECTION-DECISION.md`). Never load external pickle or joblib weights; Phase 14's benchmark (`src/phase14/benchmark.py`) is one-shot.
- Identify decision systems by DSI (`python -m src.phase10.validate`); a manifest version is not enough.
- Do not add Markdown reports beyond what the user requests. Per-phase research results belong in a single `docs/AI-MODEL-PHASE<N>-*-REPORT.md`.

## Security and credentials

- Never print, log, commit or copy secrets, API keys, `.env` files, `secrets/`, wallet tokens or Kaggle credentials. Tests use fixture keys only.
- External datasets live in `data/external/` (git-ignored, third-party licenses). Do not redistribute them, and do not bypass any authentication or license gate.

## Commands (Windows PowerShell, from the repository root)

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider                     # full suite
$env:FRAUD_MODEL_DIR = 'models/research/phase4-20261119/study/candidate'; .\.venv\Scripts\python.exe -m pytest -q; Remove-Item Env:FRAUD_MODEL_DIR   # suite under a research bundle
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1      # API
npm ci; npm run build; npm start                                                # JS wallet + gateway
npm test                                                                       # JS wallet regression suite
.\.venv\Scripts\python.exe -m src.phase15.repo_check                             # secrets, forbidden paths, model identity, protected-file lock
```

See `docs/architecture.md` for components and `docs/ml-pipeline.md` for training.
