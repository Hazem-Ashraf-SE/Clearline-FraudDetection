# Final modernization report (Phase 14)

## Verdict

**Keep the production model `3c63142a5991`. No replacement.** Production readiness of the wallet is unchanged: *ready for controlled shadow evaluation* (Phase 10–13), not for a pilot or production.

Why there is no replacement:

- **No public pretrained fraud model can score wallet transfers.** Every candidate needs inputs specific to its own dataset: IEEE-CIS V-columns, ULB PCA components, card MCC/merchant sequences, or user–merchant graphs. Fabricating those inputs is not acceptable.
- **The one safely verifiable candidate (SENTINEL) showed no advantage.** On its own dataset and test period it is statistically indistinguishable from a model this repository trains from the same data:
  - PR-AUC 0.790, against 0.797 and 0.805;
  - recall 76% for all three;
  - every 95% interval for the differences includes zero.

## What was delivered

1. **Research.** Four named candidates and further searches, all read from their sources (PRETRAINED-MODEL-RESEARCH.md, MODEL-COMPATIBILITY-MATRIX.md).
2. **Safe acquisition.** SENTINEL's JSON-only artifacts, pinned to a commit and hash-verified. Pickle and other code-bearing artifacts were refused.
3. **Isolated integration.** The `src/fraud_detection/` package:
   - contracts with domain checks and fail-closed validation;
   - a hash-verified registry (`configs/model-registry.json`) that requires exactly one production model;
   - an inference service, plus production and SENTINEL adapters.
4. **A fair, one-shot benchmark** (MODEL-BENCHMARK-RESULTS.md):
   - the publisher's result was reproduced exactly first;
   - a matched comparison followed, with paired intervals.
5. **Measured performance work** (PERFORMANCE-BENCHMARK.md):
   - production single transaction **9.5 → 0.42 ms** with identical decisions;
   - batch **105 → 49,600 rows/s**;
   - SENTINEL single row **4.4 → 0.16 ms**;
   - GPU useful only for large offline batches (1.6×).
6. **Found and fixed:** a float32 precision bug in my own first vectorized path, caught by a parity test.
7. **Cleanup** (PROJECT-CLEANUP-REPORT.md):
   - 2.83 MB of regenerable caches and an orphaned `dashboard/` removed, from a hashed plan;
   - a stale launch entry fixed;
   - everything else classified, protected evidence untouched.
8. **Tests and verification** (SECURITY-VALIDATION.md):
   - Python **242/242** under three bundles; Node **40/40**; build passes;
   - Phase 13 verifier `FROZEN_INPUTS_OK`;
   - no pre-existing protected file changed.

## Commands

**Install** (existing environment; no new dependencies were added):

```powershell
py -3.11 -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```powershell
npm ci
```

**Verify and benchmark:**

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_phase14.py
```

```powershell
.\.venv\Scripts\python.exe -m src.phase14.performance --out models/research/phase14-20261121/performance-rerun.json
```

```powershell
.\.venv\Scripts\python.exe -m src.phase14.inventory compare --before models/research/phase14-20261121/baseline-hashes.json --out diff.json
```

The benchmark itself is one-shot. Do not rerun `src.phase14.benchmark evaluate`.

**Run the system** (unchanged):

```powershell
npm run build
```

```powershell
npm start
```

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1
```

## Migration and rollback

**Nothing live changed, so no migration or rollback is needed today.**

For any future replacement: follow the acceptance criteria, promotion steps and rollback in MODEL-SELECTION-DECISION.md. The current bundle remains the rollback target, because production files are never modified.

**Optional, needs your approval:** switch the FastAPI gateway to `ProductionAdapter.predict_fast` for about 20× lower latency, with identical decisions. Revert by restoring the import.

## Remaining risks and blockers

- **No genuine wallet outcomes.** No model can show a real wallet improvement (T-012/T-013).
- **Small benchmark.** 75 test frauds cannot resolve differences of about 0.02 in PR-AUC.
- **Hardware.** The RTX 4050 has 6 GB, which is below the NVIDIA blueprint's 32 GB requirement.
- **Unavailable data.** IEEE-CIS access is still not authorized (T-005).
- **No version control.** No Git repository exists (T-006); changes are tracked by hash manifests.
