# Project state

## 2026-12-18 Phase 6 Final One-Shot Test & Production Promotion checkpoint (Antigravity)

Serving model upgraded to `f651db789b87` (API DSI `dsi-952e071e8bf7a0ff`, Model DSI `dsi-0be8e2dd6fced6d0`, Wallet policy 2 `dsi-wallet-7da9b55e0c0cc480`, rollback `ca515ee0c88c` archived intact in `models/archive/ca515ee0c88c/` alongside `e4ce910fa0f5` and `3c63142a5991`). Locked in the Phases 1–5 **Balanced** candidate: strong temporal recency-weighted XGBoost `C_str_recency` (`d3_reg`, 81 trees, `max_depth=3`, `min_child_weight=25`, `reg_lambda=50`, `reg_alpha=5`, `gamma=1`) + `platt_unified` calibration on `cal` + existing 22-feature `iso_ms4096_mf08` (100 trees, active advisory anomaly telemetry) + predictive weights `(1.00, 0.00, 0.00)` + thresholds `FLAG >= 0.1793`, `BLOCK >= 0.8000` (all hard security overrides `takeover_pattern`, `hold_first_low_value_attempt`, `api-safeguards-1`, `wallet-policy-2` W1–W7 100% preserved). One-shot holdout test (1,683,215 rows, 3,625 fraud): Overall PR-AUC `0.1138 → 0.3300` (**2.90×**; score PR-AUC `0.0979 → 0.3300`, **3.37×**), ROC-AUC `0.8546 → 0.9013`, Log-Loss `0.01200 → 0.00953`; TabFormer PR-AUC `0.0304 → 0.3171` (**10.43×**), ROC-AUC `0.7910 → 0.8398`; PaySim PR-AUC `0.3731 → 0.3487`, Log-Loss `0.16285 → 0.13673`; Auto-Block `109 → 223 TP / 16 → 75 FP` (`74.83%` prec, `0.0045%` FPR); Hold Band `37 → 1,089 TP / 68 → 1,251 FP` (`46.54%` prec, `0.0745%` FPR); Total Stopped `146 → 1,312 TP` (`4.03% → 36.19%` recall, `49.73%` prec, `0.0789%` FPR). Updated `src/risk_engine.py`, `web/risk.js`, `web/serving-model.json` + `.sha256`, `web/model-dashboard.jsx`, `configs/model-registry.json`, `configs/protected-files.lock.json`, `web/wallet.test.js`, `Clearline.ipynb`, and rebuilt `dist/`.

## 2026-12-12 Best-fit XGBoost + Isolation Forest & runnable app checkpoint (Antigravity)

Serving model upgraded to `ca515ee0c88c` (API DSI `dsi-6b0135641c61858a`, Model DSI `dsi-a171756877e59389`, Wallet policy 2 `dsi-wallet-6b77bb4f209b9bcb`, rollback `e4ce910fa0f5` archived in `models/archive/e4ce910fa0f5/` alongside `3c63142a5991`). Trained on PaySim + IBM TabFormer (`models/research/realdata-20261212` → `models/research/realdata-20261212-bestfit`): regularized `depth4_reg` XGBoost (119 trees, `max_delta_step=1`, L1/L2/gamma, `min_child_weight=25`) + unsupervised `iso_ms4096_mf08` Isolation Forest (100 trees, `max_samples=4096`, `max_features=0.8`). Holdout test (1.68M rows): XGBoost PaySim PR-AUC `0.3731` / ROC-AUC `0.8238`, ALL ROC-AUC `0.8546` (aligned with validation `0.8425–0.8524`); Isolation Forest ALL PR-AUC `0.0320` (3.14× prior `0.0102`), TabFormer PR-AUC `0.0230` (7.67× prior `0.0030`); 55/25/20 blend achieves `0.3806` PR-AUC on PaySim and `0.0393` on TabFormer (beating both individual models) with `block_threshold = 0.51` (**109 TP / 16 FP, 87.2% precision, 0.00095% false block rate** vs 0 blocks before). `.venv` recreated on Python 3.12, DB/dataset paths updated to `data/datasets/`, `dist/` rebuilt, `start-all.bat` live-verified (`127.0.0.1:8000` and `127.0.0.1:8501` both HTTP 200), parity/realdata 44/44, serving policy 13/13, and Node wallet tests 32/32 passed.

## 2026-12-11 Workspace & dataset cleanup checkpoint (Antigravity)

Standard cleanup and dataset consolidation completed at the owner's request (~5.53 GB freed). Only the two active raw datasets remain under `data/datasets/`: `data/datasets/paysim/PS_20174392719_1491204439457_log.csv` (470.67 MB) and `data/datasets/tabformer/card_transaction.v1.csv` (2,245.55 MB). Updated `src/realdata/build.py`, `.gitignore`, and `src/phase15/repo_check.py`. Removed `data/external/`, `data/backups/`, old synthetic CSV/parquet files, `.streamlit/`, `security-reports/`, `models/candidate/`, and historical `models/research/` phase directories (`phase3-*`–`phase17-*`, superseded dev runs, `remediation-20261121`, `wallet-audit-20261121`). Preserved `models/`, `models/archive/3c63142a5991/`, `models/ci-candidate/`, `models/research/realdata-20261122/`, live SQLite databases, and all locked files (`python -m src.phase15.repo_check`: 362 files, 0 problems).

## 2026-11-22 Dashboard checkpoint (Codex, T-029 subtask)

Dashboard subtask DONE; Agent: none. The owner requested the dashboard first. `web/model-dashboard.jsx` now shows undefined block precision as N/A, an explicit zero-block notice, block accuracy beside the block-nothing baseline, and separate ranking/per-dataset metrics. `web/model-metrics.js` handles zero denominators and missing/inconsistent counts. Node 54/54 (5 new tests), Vite production build and current/rollback/missing-data render checks passed. `dist/` was rebuilt for browser refresh. Visual verification was blocked by the computer-use URL-confidence check before browser input. Serving artifacts, thresholds, rules, ledger, server and saved evaluations are unchanged. The separate T-029 detection-regression decision remains open.

Dashboard verification addendum: `repo_check` checked 356 files with 0 problems; source baseline hashes confirmed exactly 5 intended changes and 3 new dashboard/helper/test files.

## 2026-11-22 Real-data model checkpoint (Claude Code, T-029, D-033)

The serving model is now `e4ce910fa0f5`, trained on PaySim + IBM TabFormer through `src/realdata/`, replacing `3c63142a5991` at the owner's request.
- **Identities:** API DSI `dsi-0c37ca6cf9bb7b69`. Wallet policy 2 `dsi-wallet-5b0155dda4958d50`, policy 1 `dsi-wallet-e89b7b5d76f2f1c1`, challenger `dsi-wallet-challenger-1a3c389f4317ccf4`.
- **Rollback:** `python -m src.realdata.promote --rollback models/archive/3c63142a5991`, then `python -m src.phase15.repo_check --write-lock`, then restart. It restores `dsi-da96871511b9fd3a`, verified on a copy.
- **Fit:** train, validation and test agree, so the model is not overfit. Its power is modest and it never auto-blocks by score.
- **Open regression:** a card-testing burst is now approved, and the Omar takeover is blocked by rule only. Two API tests fail until the owner decides (T-029).
- **Wallet simulation** (seed 1841, simulation only): fraud stopped 78.1% before and after; legitimate disruption 1.32% → 1.10%; all stops are now holds.
- **Not yet in effect:** the running wallet and API keep the old model in memory until restarted with `start-all.bat`.
- **Outdated:** `docs/Clearline-Project-Report.pdf` still describes the old model and generated data.

## 2026-11-22 README checkpoint (Codex)

T-028 DONE; Agent: none. README.md now summarizes the full current project, including PaySim + IBM TabFormer and XGBoost + Isolation Forest. The registry, serving metrics and decision policy identify bundle `e4ce910fa0f5`, with `3c63142a5991` archived for rollback. This was already present when this documentation session began; older model statements below are historical. No model, policy, application or data files changed in this session. Validation: 34 local README links, fenced blocks, saved counts/metrics, feature count and Node model metadata passed; `repo_check` checked 353 files with 0 problems. Full regression suites were not rerun for this documentation-only change. Existing T-012/T-013 and T-006 dependencies remain; no new implementation task is claimed.

_Last checkpoint: 2026-11-21, Claude Code. Remediation (T-027, D-032):

- Gateway FIFO write gate: 0 database-busy failures under 32-way load. Rollback: `FRAUD_DB_WRITE_GATE=0`.
- G1 gated is the shadow candidate (simulation: recall 0.774 → 0.927, disruption 1.26% → 1.16%). Phase 17 D1 withdrawn.
- No production model, policy, W1 or flag change.
- Report: `docs/FRAUD-DETECTION-REMEDIATION-REPORT.md`._

- **Project:** Real-Time Fraud and Account-Takeover Detection for a simulated USD wallet (university Project 4).
- **Interactive wallet:** React, Node.js 24.4+, SQLite `data/clearline.db`, checksum-verified export of the frozen XGBoost and Isolation Forest trees plus behavioral rules. The administrator and six funded customer wallets can sign in. The user received the credentials outside the repository. On 2026-11-22, at the user's request, the "Shadow monitor" admin tab was removed from the interface (`web/ui.jsx`, `web/shadow-dashboard.jsx` deleted, page styles in `web/wallet.css`). The backend endpoint `/api/analyst/shadow` and the optional, default-off challenger (`CLEARLINE_CHALLENGER=shadow`) are unchanged, so wallet identities and tests are unaffected. Also on 2026-11-22, at the user's request:
  - **What is recorded:** sign-in location from the browser (with the customer's permission) as country, nearest city, accuracy in metres and IP address, in the new table `signin_locations`.
  - **Code:** `web/geo.js`, an offline lookup on Natural Earth public-domain data in `web/geo/`; wired through `web/server.js`, `web/ledger.js` and `web/ui.jsx`.
  - **Privacy:** exact coordinates are never stored.
  - **Decisions:** record and display only. `signins.country` stays '' and scoring is unchanged (`web/signin-location.test.js`).
  - **MAC address:** not collected; browsers never expose it.
  - **New wallet identities:** `ledger.js` and `server.js` changed, so policy 2 is now `dsi-wallet-2a39a2338c8e62bd` and policy 1 is `dsi-wallet-f4656e921cb729be`. Older evidence keeps the old IDs.
- **Reference stack:** Python 3.11 venv, FastAPI, SQLite, XGBoost + Isolation Forest + rules, Docker. See `docs/architecture.md`.
- **Version control:** local Git on `main` since 2026-11-21. **No commits and no remote**; a first commit needs the owner's permission (T-006). `python -m src.phase15.repo_check` gates secrets, paths, model identity and the 65-file protected lock (`configs/protected-files.lock.json`).
- **Reference serving (since 2026-11-22):** `models/` manifest `e4ce910fa0f5`, **DSI `dsi-0c37ca6cf9bb7b69`** (PaySim + IBM TabFormer). Rollback: `models/archive/3c63142a5991`, DSI `dsi-da96871511b9fd3a`. The Node demo scores its separate ledger using the matching checksum-verified export.
- **Decision systems** (registry: `docs/governance/DECISION-SYSTEM-REGISTRY.md`):

| System | DSI | Role |
| --- | --- | --- |
| D-P7 | `dsi-b8f0daf9025d99df` | Dual-shadow challenger 1 |
| D-P8 | `dsi-d3624817da1b7ebe` | Dual-shadow challenger 2 |
| D-P9 (`guard-5.0`) | `dsi-c7803bc360cd4b39` | Experimental; fails G1, G3, G5, G6 |
| D-P10 (`guard-6.0`) | `dsi-2972bdfbc4363743` | Experimental in the four-challenger shadow service |

The 2026-11-21 verification recomputed the serving and challenger identities. The two focused Omar and TreeSHAP tests passed. A disposable Omar replay ended at $1,897 after the hold, block and session freeze. The historical training CSV was inspected without modification.

## Verified functionality (2026-11-19)
- All earlier functionality.
- **Dual-challenger isolated shadow service** (`src/phase9/dual_service.py`), **exercised in the real Compose `shadow` profile with fault injection** (`deploy/validate_shadow_compose.py`, evidence `models/research/phase9-20261119/compose-validation.json`). Serving had zero errors under every fault.
- Event transport uses standard-library HTTP and is off by default.
- Decision System Identity (`src/phase9/identity.py`), data contract v2 with label states (`src/phase9/data_contract.py`), validation tooling (`src/phase9/validate.py`).

## Phase 9 outcome (`docs/AI-MODEL-PHASE9-INSTITUTIONAL-VALIDATION-REPORT.md`)
- **Recommendation: SHADOW-VALIDATION-PENDING.** D-P9 is EXPERIMENTAL.
- **Root cause of the Phase 8 trade-off:** rule replacement. Removing Phase 7's S8/S8B dropped slow card testing to 0 blocks.
- **D-P9 on fresh data:** slow card testing 2 → 239; known-merchant 213 → 292. But in-app false blocks 3 → 79; slow-constant card testing 5/521 for every challenger (production 377); missing recipient age lets 60 more frauds through.
- **Infrastructure defects found and fixed by the real deployment run:** the shadow image could not build (`useradd shadow`); the service never became ready (dependency mismatch).

## Active task
T-029 IN PROGRESS, awaiting the owner's decision on the card-testing regression; Agent: none. T-027 and T-028 are DONE.

- **Open user decisions:**
  - fast-flag activation;
  - the first Git commit (T-006);
  - multi-worker storage (PostgreSQL or a single writer);
  - policy alternatives P1/P2 (hold or step-up instead of decline);
  - a G1 shadow on authorized data.
- **Data dependency:** T-012 / T-013, real wallet data with outcomes.

## Test status

Current Phase13 evidence: full Python233 passed each under `models`, `models/ci-candidate`, `models/research/phase3-frozen/candidate` (79 library/fixture warnings each), Node40 passed, Vite build passed. New Phase13 focused22 passed. Five nominee refits max prediction difference1.26e-14 on TRAIN probes; native artifact tamper/round-trip tests cover14 families. One-shot guards, true account-group folds, train-only transforms, source/schema/financial/shadow/parity tests pass. Seventy isolated Windows resource probes,10 reports/links/figures and all raw/processed/frozen/model/runtime hashes verified. Browser NOT_APPLICABLE (no UI source change), no live process/payment/DB operation. All480 baseline files accounted for:476 unchanged;4 intended shared workflow docs changed. `verification.json` all_checks_passed=true. The following summaries are historical.

Historical Phase12 evidence: `models/research/phase12-20261121/`; full report `docs/AI-MODEL-PHASE12-GENERALIZATION-REPORT.md`. Fresh baseline Node 36/36 and focused Python 25/25 passed; final Node 40/40 and Python 211/211 under serving, ci-candidate and Phase 3 passed (one installed-library deprecation warning). Phase12 8/8 includes actual frozen-candidate parity and refusal of further development. Build, adapter fixture and fresh disposable admin check passed. The following older summaries remain historical.

Historical T-020 evidence: `models/research/phase11-readiness-20261121/` and Phase 11 report section 14. Baseline Python 185/185 ×3 and Node 25/25 were confirmed before expansion; final Python 203/203 ×3 and Node 36/36 passed. Challenger parity max 7.01e-8, no threshold flips. Monitor, feature occlusion, W1 comparisons, point-in-time/maturity/FX pipeline, gates and disposable browser checks are implemented. The gate evaluator never authorizes promotion. Existing historical test summaries below remain historical.

2026-11-21 (T-016): 3 Node regression tests and 178 reference Python tests passed. Chromium exercised separate customer and administrator sessions, password setup, both wallet balances, live SHAP, the isolated exercise, 390 px layouts, and logout. Model output compared on 128 generated feature vectors with eight signed TreeSHAP comparisons. The masked terminal administrator setup was verified with a temporary database.

Historical Phase 9 matrix:
161 tests; **1,932/1,932 passed** across 10 bundles + 2 in-process shadow configurations. Validation tooling: `checks_passed: true`, `independent_review: PENDING`.

## Next action
Authorized wallet feed (data contract v2: issuer codes, authorization outcome, MCC, recipient age, device risk) → dual shadow on mirrored traffic under an orchestrator with health-based restart → mature labels → independent validation → CBE legal review.
