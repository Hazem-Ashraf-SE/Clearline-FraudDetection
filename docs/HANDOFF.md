# Handoff

Newest first; keep at most three entries.

## 2026-12-18 · Antigravity · Phase 6 Final One-Shot Test & Production Promotion (`f651db789b87`)
- **Done:**
  - Executed the one-shot untouched `test` evaluation (`src/realdata/phase6_final_test.py`) for the frozen Phases 1–5 **Balanced** candidate (`C_str_recency` `d3_reg` 81 trees + `platt_unified` + existing 22-feature `iso_ms4096_mf08` advisory anomaly model + predictive weights `100/0/0` + `FLAG >= 0.1793`, `BLOCK >= 0.8000`) with all hard security overrides (`takeover_pattern`, `hold_first_low_value_attempt`, `api-safeguards-1`, `wallet-policy-2` W1–W7) 100% intact.
  - Archived previous baseline `ca515ee0c88c` intact under `models/archive/ca515ee0c88c/` and promoted `f651db789b87` (CPU-tagged XGBoost booster for bit-for-bit Python ↔ Node.js float parity) into `models/`.
  - Updated `src/risk_engine.py` and `web/risk.js` identically (`WEIGHTS = (1.00, 0.00, 0.00)`, `FLAG_THRESHOLD = 0.1793`, `BLOCK_THRESHOLD = 0.8000`), regenerated `web/serving-model.json` (2.51 MB) and `web/serving-model.sha256` via `web/export_model.py`.
  - Extended `web/model-dashboard.jsx` with Train/Val/Policy/Test generalization table, Auto-Block vs. Hold-Band vs. Total Stopped table, Platt calibration metrics, dynamic ensemble weights & thresholds, validation threshold sweep summary, and evaluation timestamp.
  - Registered `f651db789b87` in `configs/model-registry.json` (API DSI `dsi-952e071e8bf7a0ff`, Model DSI `dsi-0be8e2dd6fced6d0`, Wallet policy 2 `dsi-wallet-7da9b55e0c0cc480`, rollback `ca515ee0c88c`), re-locked `configs/protected-files.lock.json` (64 files), updated `web/wallet.test.js`, appended Phase 6 cell to `Clearline.ipynb`, and rebuilt `dist/`.
- **One-Shot Holdout Results (1,683,215 test rows, 3,625 fraud vs `ca515ee0c88c`):**
  - Overall PR-AUC `0.1138 → 0.3300` (**2.90×**; score PR-AUC `0.0979 → 0.3300`, **3.37×**), ROC-AUC `0.8546 → 0.9013`, Log-Loss `0.01200 → 0.00953`.
  - TabFormer PR-AUC `0.0304 → 0.3171` (**10.43×**), ROC-AUC `0.7910 → 0.8398`, Log-Loss `0.00800 → 0.00615`; PaySim PR-AUC `0.3731 → 0.3487`, ROC-AUC `0.8238 → 0.8190`, Log-Loss `0.16285 → 0.13673`.
  - Auto-Block (`>= 0.8000`): `109 → 223 TP`, `16 → 75 FP` (`74.83%` prec, `0.0045%` FPR); Hold Band (`0.1793–0.8000`): `37 → 1,089 TP`, `68 → 1,251 FP` (`46.54%` prec, `0.0745%` FPR); Total Stopped: `146 → 1,312 TP` (`4.03% → 36.19%` recall, **9.0×** fraud caught, `49.73%` prec, `0.0789%` FPR).
- **Next:** Sync changes to GitHub manually (`git add` / `commit` / `push`), optionally run the appended Phase 6 cell on Colab, and launch `start-all.bat` for local use. Agent: none.

## 2026-12-12 · Antigravity · Best-fit XGBoost + Isolation Forest & runnable start-all.bat
- **Done:**
  - Recreated Python 3.12 `.venv` inside `d:\Fraud\Clearline-FraudDetection\.venv` (`xgboost 3.4.1`, `pyarrow 19.0.1`, `pytest 9.2.0` + system site packages) and fixed `web/export_model.py` for XGBoost 3.x bracketed `base_score`.
  - Updated application paths to match `data/datasets/`: `src/realdata/build.py` (`PaySIM` & `IBM-TabFormer`), `app/main.py` (`data/datasets/gateway.db`), `web/server.js` & `web/manage-accounts.js` (`data/datasets/clearline.db`), and `start-all.bat` (`npm.cmd`, `node web/server.js`).
  - Upgraded `src/realdata/train.py` with best-fit regularization (`max_delta_step=1`, L1/L2, `gamma`, `min_child_weight=25..50`, `save_best=True`, explicit train–tune gap penalty) and unsupervised Isolation Forest grid tuning (`max_samples=1024..4096`, `max_features=0.7..0.8`, legit p99 drift penalty) plus lossless `joblib(..., compress=3)`.
  - Built fresh PaySim + IBM TabFormer feature tables in `models/research/realdata-20261212/` and trained `models/research/realdata-20261212-bestfit/`.
  - Promoted best-fit bundle `ca515ee0c88c` (XGBoost `depth4_reg` 119 trees + Isolation Forest `iso_ms4096_mf08` 100 trees, `block_threshold = 0.51`, `xgb_model.joblib` 0.05 MB, `iso_forest.joblib` 1.94 MB, `web/serving-model.json` 2.45 MB); archived `e4ce910fa0f5` to `models/archive/e4ce910fa0f5/`.
  - Updated `configs/model-registry.json` (API DSI `dsi-6b0135641c61858a`, Wallet policy 2 `dsi-wallet-6b77bb4f209b9bcb`), `configs/protected-files.lock.json` (64 files), `web/wallet.test.js`, `.gitignore`, and rebuilt `dist/`.
- **Best-Fit Holdout Results (1,683,215 test rows vs old `e4ce910fa0f5`):**
  - XGBoost generalization: Train→Tune→Policy→Test ALL ROC `0.9130 → 0.8524 → 0.8425 → 0.8546`, PaySim PR `0.2042 → 0.2644 → 0.2565 → 0.3731` (vs old `0.3163`), PaySim ROC `0.8238` (vs `0.7917`).
  - Isolation Forest: Test ALL PR `0.0320` (3.14× old `0.0102`), TabFormer PR `0.0230` (7.67× old `0.0030`), TabFormer ROC `0.7318` (vs `0.6748`), PaySim ROC `0.8168` (vs `0.8004`).
  - Blended 55/25/20 ensemble beats both models individually on PaySim (`0.3806 PR / 0.8328 ROC`) and TabFormer (`0.0393 PR`); auto-blocks at `0.51` achieve **109 TP / 16 FP (87.2% precision, 94.8% PaySim precision, 0.00095% false block rate)** vs 0 blocks previously.
- **Validation this session:** Python parity & realdata tests 44/44 passed; `tests/test_serving_policy.py` 13/13 passed; Clearline Wallet Node HTTP + unit tests 32/32 passed; Vite production build passed; live end-to-end startup & HTTP 200 health probe verified on both `http://127.0.0.1:8000/health` (`model_loaded: true, tracked_users: 6`) and `http://127.0.0.1:8501/health` (`model: ca515ee0c88c`).
- **Next:** Run `start-all.bat` to launch both servers and open Clearline Wallet in your browser. Agent: none.

## 2026-12-11 · Antigravity · Dataset consolidation & standard workspace cleanup
- **Done:** At the owner's request (Standard cleanup + dataset consolidation), moved the two active raw datasets to `data/datasets/paysim/PS_20174392719_1491204439457_log.csv` (470.67 MB) and `data/datasets/tabformer/card_transaction.v1.csv` (2,245.55 MB), and updated `src/realdata/build.py`, `.gitignore`, and `src/phase15/repo_check.py`.
- **Removed (~5.53 GB freed):** `data/external/` (redundant PaySim/TabFormer archives & old processed parquets plus non-PaySim/TabFormer datasets: BAF, Elliptic, AML, ULB, Handbook, Zenodo, Sentinel), `data/backups/`, old synthetic CSV/parquet files (`data/transactions.csv`, `data/users.csv`, `data/feature_table.parquet`), `.streamlit/`, `security-reports/`, `models/candidate/`, and all historical `models/research/` phase directories (`phase3-*`–`phase17-*`, superseded dev runs, `remediation-20261121`, `wallet-audit-20261121`).
- **Preserved:** Production bundle `models/` (`e4ce910fa0f5`), rollback archive `models/archive/3c63142a5991/`, `models/ci-candidate/`, `models/research/realdata-20261122/`, live databases (`data/clearline.db*`, `data/gateway.db`), and all 65 locked files in `configs/protected-files.lock.json`.
- **Validation this session:** `python -m src.phase15.repo_check` passed (362 files checked, 0 problems); core non-HTTP Node wallet tests passed (16/16 across `model-metrics.test.js`, `policy.test.js`, `concurrency16.test.js`). Note: `.venv` points to a different Windows user profile (`C:\Users\asus\...`) and system Python 3.12 lacks `pytest`; Node tests referencing the removed Phase 11 challenger file (`models/research/phase11-20261121/...`) now fail with `ENOENT` as expected after removing historical phase artifacts.
- **Next:** T-029 detection-regression decision remains open; Agent: none. Recreate `.venv` on the current Windows profile if running Python tests or FastAPI locally.
