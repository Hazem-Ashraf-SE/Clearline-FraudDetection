# Rollback plan (Phase 15)

## What can be rolled back

The only behavioural switch added in Phase 15 is `FRAUD_FAST_INFERENCE`, and it is off by default. The model bundle, policy, thresholds, W1 and the wallet policies were not modified, so they need no rollback. `configs/protected-files.lock.json` and `python -m src.phase15.repo_check` prove this on every run.

## Activation (requires explicit written approval, not done in Phase 15)

1. Confirm the identities: `python -m src.phase10.validate` reports `dsi-da96871511b9fd3a`, and `repo_check` passes.
2. Run the parity suite on the target host: `python -m pytest -q tests/test_phase15.py`.
3. Start with `FRAUD_FAST_INFERENCE=1`. Check that the start-up log reads `Fraud inference path: fast` and that `GET /analyst/inference` reports `"path": "fast"`.
4. Watch `fast_failures` (expected 0) and `boundary_rechecks` (expected about 1 in 20,000). Decision rates should equal the previous period's within normal variation.

## Rollback (any time, no data migration)

1. Unset the variable (or set any value other than `1`) and restart the gateway:
   ```powershell
   Remove-Item Env:FRAUD_FAST_INFERENCE; .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1
   ```
2. Check that the start-up log reads `Fraud inference path: reference` and that `/analyst/inference` reports `"path": "reference"`.
3. Decisions are identical on both paths, so no stored decision needs re-scoring and no database change is needed.

## Rollback triggers

- `fast_failures` > 0 on more than a handful of requests;
- any 5xx rate increase;
- any decision-rate shift;
- any parity test failure after a dependency upgrade (numpy, scikit-learn, xgboost).

A scikit-learn upgrade changes the fitted forest's internals. Re-run `tests/test_phase15.py` and the benchmark before enabling the flag on a new library version.

## Code rollback

To remove the feature entirely:

- delete the 4-line block in `load_models` and the `if` branch in `model_details` in `app/main.py`;
- delete the `/analyst/inference` route;
- restore the Phase 14 assertion in `tests/test_phase14.py`.

No other module depends on it.
