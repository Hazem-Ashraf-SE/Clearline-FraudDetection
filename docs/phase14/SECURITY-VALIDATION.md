# Security validation (Phase 14)

## External artifacts

**SENTINEL:**

- **Pinned to Hub commit** `1365659cb2b48109f2912f0e2da6f1a614c702d8` and downloaded into `data/external/phase14-20261121/raw/sentinel/` (git-ignored, third-party).
- **What was downloaded:** JSON and Markdown files only (`xgb_model.json`, `preprocess.json`, `calibrator.json`, `metadata.json`, `metrics.json`, `reference_stats.json`, `README.md`, `NOTICE.md`), 499 kB in total.
- **What was not:** none of its repository code and no pickle. None exists in the model repository.
- **SHA-256 recorded at download** in `SHA256SUMS`.
- **Hashes checked again on every load.** The model hash also matches the publisher's own `metadata.json` (`45be4757…6da6ab`).
- **The training-data hash matches the local ULB file** (`76274b69…`).

**ApexFi:** its `.pkl` and `.pt` files would execute code when loaded. **They were not downloaded.** IBM ONNX and the NVIDIA containers were not downloaded either (see the research report).

**No credentials were used or read.**

## Checks enforced in code (tests in `tests/test_phase14.py`)

| Control | Test |
| --- | --- |
| Tampered SENTINEL file (1 byte appended) is refused | `test_sentinel_artifacts_are_verified_and_tampering_is_refused` |
| No pickle, joblib, `.pt` or `.py` in the downloaded model folder | same test |
| A model refuses inputs from another domain (SENTINEL cannot score wallet features) | `test_sentinel_refuses_wallet_inputs_and_only_recommends_review` |
| Unvalidated candidate only recommends REVIEW, never BLOCK | same test |
| Missing, NaN, Inf, `None` and text inputs are rejected, never imputed | `test_schema_refuses_foreign_domains_missing_and_non_finite_inputs` |
| Any scoring failure raises `InferenceError`; there is no fail-open path | `test_inference_service_fails_closed_and_never_returns_a_decision_on_error` |
| Exactly one production model; manifest verified against disk | `test_registry_has_one_verified_production_model_and_refuses_ambiguity` |
| Fast paths are identical to the serving reference (risk and decisions) | `test_production_adapter_paths_are_identical_to_the_serving_reference` |
| The new layer is not imported by the gateway or the wallet | `test_new_layer_is_not_imported_by_serving_or_the_wallet` |
| The benchmark is one-shot, with its protocol written before evaluation | `test_benchmark_was_one_shot_with_a_protocol_written_first` |
| Publisher's test result reproduced exactly (TP 57, FP 18, FN 18) | `test_sentinel_reproduces_the_publisher_test_confusion_exactly` |

## Unchanged

All Phase 10 payment-security tests (duplicates, concurrency, fail-closed scoring, the hold lifecycle, authorization) still pass in the Node suite. No financial path, policy, W1, enforcement or rollback identity was changed.

## Test results (run in this session)

| Command | Result |
| --- | --- |
| `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` (serving `models/`) | **242 passed**, 0 failed, 0 skipped; 79 library warnings |
| Same with `FRAUD_MODEL_DIR=models/ci-candidate` | **242 passed** |
| Same with `FRAUD_MODEL_DIR=models/research/phase3-frozen/candidate` | **242 passed** |
| `npm test` | **40 passed**, 0 failed, 0 skipped |
| `npm run build` | Built |
| `python -m src.phase13.study verify` (read-only) | `FROZEN_INPUTS_OK` |
| Baseline before changes | Node 40/40; Python 233/233 (serving) |

**Not run:** browser checks. No UI file changed, so nothing in the browser could differ.

## Hash comparison

Command: `python -m src.phase14.inventory compare --before models/research/phase14-20261121/baseline-hashes.json`.

- **Pre-existing files:** 2,312 compared. **None changed or removed** except `.claude/launch.json` (the stale dashboard entry).
- **Two `src/` files flagged:** these are this phase's new adapters, edited after the snapshot was taken (the in-place prediction and float64 fixes).
- **Added:** 20 files (new code, tests, reports, evidence).
- **Caches:** the 130 deleted cache files were outside the snapshot by design. They are listed with hashes in `cleanup-plan.json`.

## Benchmark provenance note

After the one-shot benchmark ran, the SENTINEL adapter was switched from `DMatrix` to in-place prediction for speed. `benchmark-protocol.json` records the hashes of the earlier version that produced `benchmark.json`. Margins from the two paths are identical on all 56,962 test rows (maximum difference 0.0, `performance.json`), and the publisher's confusion counts still reproduce (test above).
