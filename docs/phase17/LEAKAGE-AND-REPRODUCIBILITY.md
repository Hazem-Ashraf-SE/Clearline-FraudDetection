# Leakage and reproducibility (Phase 17)

## Causal correctness (tests in `tests/test_phase17.py`)

| Check | Result |
|---|---|
| Future invariance: altering every payment after a cutoff changes no earlier feature | pass |
| Reconstruction: features rebuilt from only the rows observed at decision time equal the full build | pass (4 sampled decision times) |
| In-flight payments: a payment observed after the decision is invisible | pass |
| Labels: adding or removing `outcomes` changes no feature; the feature code never reads truth | pass |
| Missing signals stay NaN (device, recipient age, outside authentication coverage) | pass |
| Schema: column order equals `features.ALL`; all float | pass |
| Training reproducibility: identical predictions on refit; JSON round-trip matches in-memory scores (XGBoost ≤ 1e-6, logistic ≤ 1e-12) | pass |
| Serving isolation: no `phase17` or `sim17` reference in `app/` or the wallet sources | pass |
| Frozen artifacts verify; one-shot evaluation refuses a rerun | pass |
| Shadow adapter: every result `enforced: false`; refuses the hybrid and unknown candidates | pass |

## Shortcuts and artifacts

| Issue | Status |
|---|---|
| Only attackers failed sign-ins (Phase 16 generator) | **fixed in data:** genuine customers mistype before about 4% (1–2 failures) and 0.7% (3–4) of sign-ins |
| New sellers had one buyer each, so fan-in was fraud-only | **fixed in data:** sellers are shared and have 0–3 extra genuine buyers |
| Fraud only in days 35–49, so tenure and count features act as time shortcuts | **controlled:** training and evaluation use the evaluation window only |
| Session age (genuine sessions are batch sign-ins hours earlier) | **excluded** from all candidates. The ablation was inconclusive because performance was already at the ceiling (0.9974 vs 0.9975). |
| Network features counted the sender's own earlier payment (echo) | **fixed before freezing:** network features use other senders only |
| Recipient outbound activity (sim mules and sellers never pay out) | **excluded:** not simulated, so not claimed |
| Mule-reuse assumption | **tested:** stress seeds with reuse = 0 |
| Generator parameters (mule age 1–10 d vs seller 0–3 d; scam 1.5–3× typical) | **cannot be removed.** They make the moderate scam look separable; reported as a parameter artifact in `FAILURE-MODE-ANALYSIS.md`. |
| Retraining production's own features recovers most of the gain (B: 0.978) | **reported:** the gain is mostly fitting this simulator, not new intelligence |

## Protocol and one-shot evidence

**Development (`development.json`)** used seeds 1701–1704 only. These changes were made during development, before freezing:

- the network echo fix;
- the rule baseline;
- hard-subset metrics;
- extra budgets;
- the rule threshold fix.

**Freeze.** `frozen/frozen.json` was written at 2026-11-21T18:04:03Z and records:

- the SHA-256 of every development data file;
- the SHA-256 of the feature, study and generator code;
- model files (XGBoost JSON, logistic JSON, no pickle) with hashes;
- thresholds.

The `FROZEN` marker holds the manifest hash. The Isolation Forest is refitted deterministically and checked against a recorded score digest.

**Evaluation.** `FINAL_EVALUATION_STARTED` was written at 18:05:56Z, before any held-out seed was loaded; `evaluation.json` was written once. The held-out seeds (1711–1713) and stress seeds (1721–1722) were generated beforehand but never read by development code.

**Post-hoc diagnostics.** These use frozen models and thresholds only and selected nothing:

- `failure-modes.json` and `-v2` (development seeds);
- `friction-tiers.json`;
- `coldstart.json`.

**Not done:** no threshold, feature or model was changed after `FINAL_EVALUATION_STARTED`.

## Reproduction

```powershell
node web/sim17.mjs --seed 1701 --customers 150 --mule-reuse 0.5 --out <new folder>
```

```powershell
.\.venv\Scripts\python.exe -m src.phase17.study develop
```

```powershell
.\.venv\Scripts\python.exe -m src.phase17.study verify
```

```powershell
.\.venv\Scripts\python.exe -m src.phase17.failure_modes --out <new file>
```

```powershell
.\.venv\Scripts\python.exe -m src.phase17.coldstart --out <new file>
```

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_phase17.py
```

- Seeds take about 5 minutes each because of real scrypt sign-ins. Set `UV_THREADPOOL_SIZE=6` or `8` when running them.
- Do not rerun `freeze` or `evaluate`: both refuse to overwrite.
