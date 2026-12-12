# Phase13 final technical report

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Evidence-based outcome

Executed canonical acquisition and validation, five isolated external benchmarks, eight requested supervised algorithms, MLP, five anomaly methods, OOF stacking/simple averaging/fixed IF fusion, train-only preprocessing, separate calibration/policy, chronological account stress, learning/shuffle/ablation/shift diagnostics, native hash-checked artifacts and one-shot final evaluations. Public datasets support algorithm research; none supplies the full causal wallet contract. A universal highest synthetic score is not the selection objective.

| Dataset | Provenance | Pre-final nominee | Final AP | Recall | Legitimate FPR |
| --- | --- | --- | --- | --- | --- |
| ulb | REAL_DERIVED | xgboost | 0.7048 | 73.08% | 0.07% |
| elliptic | REAL_DERIVED | catboost | 0.6359 | 14.94% | 0.01% |
| baf | SYNTHETIC | catboost | 0.1970 | 5.77% | 0.08% |
| paysim | SIMULATED | random_forest | 0.2669 | 18.75% | 0.10% |
| aml_small | SIMULATED | random_forest | 0.0389 | 0.00% | 0.00% |

No Phase13 wallet-compatible candidate is established. Existing production remains unchanged and retained as the governed baseline, not certified real-world optimal. The strongest defensible external nominees are domain-specific and were frozen before final; observed final ordering cannot authorize a new winner. Preserve all negative/zero-capture outcomes rather than relaxing the disruption gate. MLP/AE were tested; TabNet/FTTransformer/ResNet/foundation/sequence/GNN were investigated but not executed, with explicit data/causality/compute reasons.

## Reproducible workspace

- Code: `src/phase13/{acquire,data,models,metrics,study,report}.py`; tests: `tests/test_phase13.py`. No serving import or financial endpoint.
- Raw data: `data/external/phase13-20261121/raw/`, canonical source and consolidated validated manifests; processed Parquet manifests at `processed/`. Restricted data and artifacts remain local.
- Protocol: `models/research/phase13-20261121/protocol-v2.json`; model/source/data/config/seed/calibration/threshold identities in `studies-v2/<dataset>/frozen.json`. Each final marker is exclusive.
- Experiments: portable primitive NPZ/JSON or native UBJ/TXT/CBM; no downloaded pickle or new joblib loads. `artifact-registry.json` and `complete-artifact-index.json` cover301 saved model fits including CV, full models, anomalies, stackers, controls and five reproducibility refits. Fusion/mean are frozen compositions.
- Metrics: `model-comparison.csv`, raw final-predictions.npz and per-study final-results.json, diagnostics/search/parity files, three figures. This static report set serves as the research comparison view; no new online dashboard/integration is needed.

Commands (PowerShell from repository root):

```powershell
# Read-only verification; safe on completed studies
.\.venv\Scripts\python.exe -m src.phase13.study verify
.\.venv\Scripts\python.exe -m pytest tests/test_phase13.py -q -p no:cacheprovider
# Training/evaluation require a NEW versioned root/protocol; do not rerun these finished directories.
# Original executed order: data preparation -> preflight -> freeze -> develop each dataset -> evaluate each once -> report.
```

Optional pinned LightGBM4.6.0/CatBoost1.2.8/six1.17.0 wheels live only under the new research runtime; serving requirements/venv unchanged. Existing NumPy1.26.4/pandas2.2.3/scikit-learn1.6.1/XGBoost2.1.4/SciPy1.17.1 remain in use. Attempt1 serialization failure and IBM format recovery are preserved, not hidden. See D-027.

## Validation

### Python regressions

Final full suite:233 passed under each of `models`, `models/ci-candidate`, and `models/research/phase3-frozen/candidate` (79.78s,70.29s,65.86s). Each log reports79 library/test-fixture warnings (SciPy deprecation, matplotlib parsing deprecations, Windows physical-core discovery, small-fixture batch/max-sample clipping and LightGBM feature-name warnings); no failures. Existing financial invariants, shadow isolation and cross-runtime parity are included. New Phase13 focused suite:22 passed.

### Node regressions

40 passed,0 failed/cancelled/skipped. No Node source change. Logs: `final-node.txt`.

### Reproducibility, leakage and provenance

Five nominee refits on identical TRAIN rows reproduced512 training probes with maximum difference1.26e-14. Portable artifact round-trip and tamper tests cover all14 standalone families. Chronological account folds, train-only preprocessing, schema exclusion, tie-safe policy points, one-shot final guards and serving-import isolation pass. Per-source/processed/weight/frozen hashes are checked by `src.phase13.validate`; results are in verification.json. Seventy isolated resource probes use training observations only. Raw final scoring is not repeated for refits/profiles/paired uncertainty.

### Model identities and protected archives

Fresh Phase10 identity/lock validator passed. Node policy2 `dsi-wallet-b2c18f74b717e350`, rollback policy1 `dsi-wallet-a169563749b7caa9`, and Phase11 shadow `dsi-wallet-challenger-708f3ec07d0bc414` are unchanged. Reference production remains `dsi-da96871511b9fd3a` /3c63142a5991. Final session baseline comparison covers480 pre-existing files; only the four shared workflow docs are permitted changes. Research runtime versions and installed-file hashes are in protocol-v2.json and research-runtime-sha256.json; serving dependencies unchanged.

### Build and browser applicability

Vite build passed (1574 modules,2.35s). Three comparison figures were rendered and visually inspected; learning-curve axis labels were corrected. Browser checks are not applicable because this phase changes no UI, serving route or wallet behavior. No browser session, production DB/payment or live process was used. This is explicit applicability, not an unexecuted browser PASS.

### Read-only completion check

For a later read-only check, run `.\.venv\Scripts\python.exe -m src.phase13.validate --out models/research/phase13-20261121/verification-UNIQUE.json` with a fresh filename (the evidence writer is intentionally exclusive). `verification.json` consolidates the actual protected-file/manifest/model/report checks; no trained/evaluated research directory should be rerun. All completed public final partitions are now inspected, so future model development needs fresh data and a new versioned protocol. Independent human/operational/risk validation remains pending.

## Remaining gates and next architecture

Obtain a lawfully authorized wallet/processor feed with mature confirmed outcomes and decision-time balance/FX/history/device/session/recipient creation/intent/ownership evidence. Measure missingness and label delay. Treat unknown labels as unknown. Preserve existing transactional risk controls and independent approval requirements; use the established Phase9/11 feed contract and non-enforcing shadow. Train a fresh regularized boosted/linear baseline on this compatible feed, calibrate at measured prevalence, and compare anomaly/security additions under equal customer friction. Only then consider a new sequential or causal graph protocol with untouched final periods and independent review.

IEEE-CIS still needs competition authorization; Handbook raw-data rights need clarification. Public external card/AML/application labels cannot close T-012/T-013 real-wallet validation. No automatic policy/W1/model change, publication, commit, live restart or payment is authorized or performed in this phase.

## Requested report index

- [DATASET-RESEARCH](PHASE13-DATASET-RESEARCH.md)
- [DATASET-COMPATIBILITY](PHASE13-DATASET-COMPATIBILITY.md)
- [ALGORITHM-AUDIT](PHASE13-ALGORITHM-AUDIT.md)
- [SUPERVISED-BENCHMARK](PHASE13-SUPERVISED-BENCHMARK.md)
- [UNSUPERVISED-RESEARCH](PHASE13-UNSUPERVISED-RESEARCH.md)
- [DEEP-LEARNING-RESEARCH](PHASE13-DEEP-LEARNING-RESEARCH.md)
- [OVERFITTING-AND-LEAKAGE-AUDIT](PHASE13-OVERFITTING-AND-LEAKAGE-AUDIT.md)
- [MODEL-COMPARISON](PHASE13-MODEL-COMPARISON.md)
- [CUSTOMER-IMPACT](PHASE13-CUSTOMER-IMPACT.md)

## Architecture recommendation

Keep production XGBoost/policy unchanged. For the next compatible-data study, compare calibrated regularized boosting against a linear baseline; measure feature availability and mature fraud outcomes before adding model complexity. No universally superior supervised or anomaly family emerged. Deep MLP is a useful executed baseline; sequence and graph deployment need genuine complete histories and causal relationship times. OOF stacking/autoencoder show isolated retrospective/simulated signals but no robust strictly positive capture gain at nonincreased friction across the paired95% intervals. No Phase13 external winner is a wallet-compatible or approved production model.
