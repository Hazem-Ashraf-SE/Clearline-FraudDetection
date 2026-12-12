# Fast inference integration (Phase 15)

## What changed

The FastAPI gateway can score with the Phase 14 array-evaluated IsolationForest instead of sklearn's per-call `score_samples`. The production bundle, the blend, the policy, the thresholds and the SHAP explanation are unchanged. Only how one sub-score is computed differs.

| Item | Where |
|---|---|
| Scorer | `src/fraud_detection/fast_scoring.py` (`FastScorer`) |
| Flag | `FRAUD_FAST_INFERENCE=1`. Anything else, including unset, keeps the reference path. |
| Wiring | `app/main.py` `load_models` (construction) and `model_details` (scoring call) |
| Observability | `GET /analyst/inference` (analyst key only, `Cache-Control: no-store`) |
| Container | `.dockerignore` now ships `src/fraud_detection/` so the flag works in the image |
| Tests | `tests/test_phase15.py` (7 tests); `tests/test_phase14.py` allows exactly this one import |

**The flag is off by default.** No compose file, Dockerfile, devcontainer or CI workflow sets it, and `python -m src.phase15.repo_check` fails the build if one does. Turning it on in a live financial environment needs explicit approval (see `ROLLBACK-PLAN.md`).

## How the scorer stays exact

`FastScorer.score` reproduces `src.risk_engine.score_transaction` step for step. It reuses the same imported functions (`fraud_probability`, `normalize_anomaly_score`, `rule_heuristic_score`, `blend`, `select_decision`, the takeover and authentication rules). Only the IsolationForest raw score comes from the array evaluator. Measured difference from sklearn: at most 3.3e-16 (Phase 14).

**Boundary guard.** If the blended risk lands within 1e-9 of any value where a decision or a displayed number could change, the scorer recomputes the anomaly score with sklearn and uses that result. The guarded values are:

- the block threshold;
- the 0.45 flag floor;
- the nearest 4th-decimal rounding edge.

A floating-point difference can therefore never flip a decision or a rounded risk. Across 20,000 random vectors the guard fired once.

## Failure semantics

| Situation | Reference path | Fast path |
|---|---|---|
| Non-finite feature | `ValueError`, then HTTP 503, no approval | Same `ValueError`, same 503 |
| Array evaluator raises at runtime | n/a | Falls back to sklearn `score_samples` (the identical reference control), counted in `fast_failures`. This is the same control, not a weaker one. |
| Scorer cannot be built at start-up | n/a | `load_models` raises, `model_ready=False`, `/score` returns 503 (fail closed) |
| Model bundle hash mismatch | 503 | 503 (loader unchanged) |

No path approves a payment when inference fails. The fallback uses the same evaluator production already runs, so it cannot weaken a control.

## Logging and data handling

Start-up logs one line, `Fraud inference path: fast|reference`. Errors log the exception type only. `/analyst/inference` returns these fields:

- path;
- model version;
- counters (`scored`, `boundary_rechecks`, `fast_failures`);
- latency quantiles.

It never returns transaction content, identifiers or features.

## Enable or disable locally

```powershell
$env:FRAUD_FAST_INFERENCE = '1'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1
```

```powershell
Remove-Item Env:FRAUD_FAST_INFERENCE; .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1
```

The flag is read once at start-up, so a change takes effect on restart.
