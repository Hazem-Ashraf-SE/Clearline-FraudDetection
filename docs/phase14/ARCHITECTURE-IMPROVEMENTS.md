# Architecture improvements (Phase 14)

## Starting point (verified)

Four runtimes share one frozen model:

| Runtime | Entry point | Role |
| --- | --- | --- |
| FastAPI gateway | `app/main.py` | Python reference scoring through `src/risk_engine.py` and `src/features.py` |
| Clearline wallet | `web/server.js`, `web/ledger.js` | Node scoring from the checksummed export `web/serving-model.json`; `policy.js` (wallet-policy-2); `challenger.js` (Phase 11 shadow) |
| Isolated shadow service | `src/phase10/service.py` | Four research challengers, optional Docker profile |
| Research | `src/phase4_study.py` … `src/phase13/` | One-shot studies; sources hash-pinned by their frozen locks |

The Python/Node duplication is deliberate: the wallet has no Python runtime. Parity is proven (maximum difference 0 over 600 vectors; `tests/test_web_parity.py`).

## What was added (new, isolated, not imported by serving)

```text
src/fraud_detection/
  contracts.py        FeatureSchema (domain + inputs, fail-closed validation), ModelOutput, ModelAdapter protocol
  registry.py         configs/model-registry.json: exactly one production entry, hash-verified loading
  inference.py        InferenceService: batch/single, latency window, every failure -> InferenceError (never ALLOW)
  anomaly.py          FastIsolationForest: exact array evaluation of the fitted forest (63x faster per row)
  adapters/
    production.py     Wraps the frozen bundle; predict = reference path, predict_batch / predict_fast = exact fast paths
    sentinel.py       External pretrained model; JSON-only, double hash check, refuses wallet inputs, REVIEW-only
configs/model-registry.json   Status, domain, path, hashes, provenance, licence of every model
src/phase14/          inventory (hash snapshots), benchmark (one-shot), performance, cleanup (plan/execute)
tests/test_phase14.py 9 tests
```

**Design rules enforced in code:**

- A model may only score inputs in its own domain.
- Missing or non-finite values are errors, never filled in.
- A scoring failure has no decision.
- An unvalidated candidate can only recommend REVIEW.
- There is exactly one production entry, verified against the manifest on disk.
- Calibrated probabilities are labelled as such; the production 0–1 risk blend is labelled "not a probability".

## Mapping to the target layout in the brief

| Brief | Where it lives now |
| --- | --- |
| `core/`, `contracts/` | `src/fraud_detection/contracts.py` |
| `models/adapters`, `models/pretrained`, `models/registry` | `src/fraud_detection/adapters/`, `data/external/phase14-*/raw/` (third-party, git-ignored), `configs/model-registry.json` + `registry.py` |
| `inference/`, `calibration/` | `inference.py`; calibration stays inside each adapter, which states its method |
| `anomaly_detection/` | `anomaly.py` |
| `risk_policy/` | Unchanged: `web/policy.js` (live wallet) and `src/risk_engine.py` (gateway) |
| `shadow/`, `serving/`, `security/` | Unchanged: `web/challenger.js`, `src/phase10/service.py`, `app/` |
| `evaluation/`, `monitoring/` | `src/phase14/benchmark.py`, `performance.py`; the existing phase validators |
| `models/production`, `candidates`, `rollback` | Recorded as registry *status*, not as file moves |
| `configs/` | `configs/model-registry.json` |

## Deliberately not done

| Change | Why not |
| --- | --- |
| Moving existing modules into the new tree | `src/features.py`, `src/risk_engine.py`, `src/phase*` and the wallet inputs are hash-pinned by the frozen locks of Phases 3–13. Moving or editing them breaks reproducibility (AGENTS.md). The new layer wraps them instead. |
| Routing the gateway or wallet through the registry | That changes the serving path, and needs approval plus a full shadow comparison. The registry is ready for that step. |
| Moving `models/` into `production/` and `rollback/` folders | Every hash manifest, validator and DSI refers to the current paths. |
