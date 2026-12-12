# Handoff

Newest first; keep at most three entries.

## 2026-12-11 · Antigravity · Dataset consolidation & standard workspace cleanup
- **Done:** At the owner's request (Standard cleanup + dataset consolidation), moved the two active raw datasets to `data/datasets/paysim/PS_20174392719_1491204439457_log.csv` (470.67 MB) and `data/datasets/tabformer/card_transaction.v1.csv` (2,245.55 MB), and updated `src/realdata/build.py`, `.gitignore`, and `src/phase15/repo_check.py`.
- **Removed (~5.53 GB freed):** `data/external/` (redundant PaySim/TabFormer archives & old processed parquets plus non-PaySim/TabFormer datasets: BAF, Elliptic, AML, ULB, Handbook, Zenodo, Sentinel), `data/backups/`, old synthetic CSV/parquet files (`data/transactions.csv`, `data/users.csv`, `data/feature_table.parquet`), `.streamlit/`, `security-reports/`, `models/candidate/`, and all historical `models/research/` phase directories (`phase3-*`–`phase17-*`, superseded dev runs, `remediation-20261121`, `wallet-audit-20261121`).
- **Preserved:** Production bundle `models/` (`e4ce910fa0f5`), rollback archive `models/archive/3c63142a5991/`, `models/ci-candidate/`, `models/research/realdata-20261122/`, live databases (`data/clearline.db*`, `data/gateway.db`), and all 65 locked files in `configs/protected-files.lock.json`.
- **Validation this session:** `python -m src.phase15.repo_check` passed (362 files checked, 0 problems); core non-HTTP Node wallet tests passed (16/16 across `model-metrics.test.js`, `policy.test.js`, `concurrency16.test.js`). Note: `.venv` points to a different Windows user profile (`C:\Users\asus\...`) and system Python 3.12 lacks `pytest`; Node tests referencing the removed Phase 11 challenger file (`models/research/phase11-20261121/...`) now fail with `ENOENT` as expected after removing historical phase artifacts.
- **Next:** T-029 detection-regression decision remains open; Agent: none. Recreate `.venv` on the current Windows profile if running Python tests or FastAPI locally.

## 2026-11-22 · Codex · Dashboard metric correction (T-029 subtask)
- **Done:** Owner explicitly chose “Fix the dashboard first.” Extracted the existing model dashboard into `web/model-dashboard.jsx`, added safe calculation/formatting helpers and 5 regression tests. Undefined precision is N/A; zero blocks have an explicit notice; accuracy is contextualized against the block-nothing baseline. Model ranking and per-dataset results are separate from block outcomes. No hold-capture values are invented from block-only counts.
- **Validation this session:** Node 54/54; Vite production build; actual component render checks for current/rollback/missing metadata; UI import wiring checked. Browser visual verification could not proceed: computer-use refused the Brave window because it could not verify the active URL. No browser input was performed.
- **Delivery:** `dist/` rebuilt; refresh the existing wallet browser to load the corrected UI. No backend restart required for this frontend change. Active model data still comes from the running server.
- **Integrity:** `repo_check` checked 356 files with 0 problems. Baseline comparison found exactly 5 intended changed files and 3 new dashboard/helper/test files; all other baseline source files were unchanged.
- **Preserved:** Serving/archived models, frozen inference/policies, model exports, source data, finished studies, ledger/server and production database. No retraining, evaluation rerun, commit or push. SHA-256 baseline used for tracked/untracked source verification.
- **Next:** Dashboard subtask DONE; Agent: none. T-029's separately documented detection regression remains open. The dashboard correction does not improve the model's actual 0% block recall. T-012/T-013 and T-006 dependencies are unchanged.

## 2026-11-22 · Claude Code · PaySim + IBM TabFormer serving model (T-029, D-033)
- **Done:**
  - Code: `src/realdata/` (build, train, promote, wallet_compare).
  - Promotion: bundle `e4ce910fa0f5` is production; the old bundle and its wallet export are archived byte for byte in `models/archive/3c63142a5991/`.
  - Registry:
    - production `e4ce910fa0f5` / `dsi-0c37ca6cf9bb7b69`;
    - rollback `3c63142a5991` / `dsi-da96871511b9fd3a`;
    - wallet identities recomputed.
  - Protected lock re-locked for the new version.
  - Tests:
    - version pins read the registry;
    - Phase 11/12 replays use the archived export (`tests/archived_inputs.py`);
    - exact exercise scores per model version (`web/wallet.test.js`);
    - `app/lab.py` accepts a bundle with no single-currency cost.
  - Docs: AGENTS.md production rule, README (overfitting check, known regression, rollback), D-033, TASKS, STATE.
- **Evidence:** `models/research/realdata-20261122/`. Never rerun it. `training-report.json` discloses that run 1's test results were seen before run 2 was trained.
- **Tests this session:**
  - Python, serving bundle: 312 passed, 2 failed. The two failures are `test_api::test_velocity_burst_escalates` and `test_api::test_omar_flow_and_customer_verification`: a real regression, deliberately not loosened.
  - Python under `models/ci-candidate` and `models/research/phase3-frozen/candidate`: 314/314 each, so the two failures come from the new model's behaviour, not from code.
  - Node 49/49; Vite build passed (scratch output folder, `dist/` untouched).
  - `repo_check` 353 files, 0 problems.
  - Frozen-study checks: Phase 13 sources and datasets unchanged; Phase 17 `FROZEN_ARTIFACTS_OK`; remediation `REMEDIATION_FROZEN_OK`.
- **Next:**
  1. The owner decides on the regression: keep, add a velocity rule, retrain hybrid, or roll back. Then change those two tests only to match that decision.
     - A rollback is `python -m src.realdata.promote --rollback models/archive/3c63142a5991`, then `python -m src.phase15.repo_check --write-lock`, then a restart.
  2. Restart the wallet and the API (`start-all.bat`) so they load the new model.
  3. Regenerate `docs/Clearline-Project-Report.pdf` if wanted.
  - No commit or push. Agent: none.
