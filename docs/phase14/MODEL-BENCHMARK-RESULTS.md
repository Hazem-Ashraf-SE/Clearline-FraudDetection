# Model benchmark results (Phase 14)

**Scope.** Retrospective evidence on an external dataset only. ULB was already inspected in Phase 13, and SENTINEL's authors reported on the same test period. None of this is wallet evidence.

**Reproduce:** `python -m src.phase14.benchmark evaluate --output models/research/phase14-20261121`. It is one-shot: the protocol was hashed in `benchmark-protocol.json` before any test label was read, and the marker is `BENCHMARK_EVALUATION_STARTED`.

## Setup

- **Data:** the local ULB `creditcard.csv`, SHA-256 `76274b69…1a89`. This is identical to SENTINEL's training data.
- **Split:** stable sort by Time, then SENTINEL's own time-ordered rows:
  - train: 170,884 rows;
  - validation: 56,961 rows;
  - test: 56,962 rows, 75 of them fraud.
- **Systems:**
  - **A.** SENTINEL as published, not refitted.
  - **B.** A repository-standard XGBoost retrained by us on A's training rows, with A's 31 features.
  - **C.** The same model on the raw 30 columns.
- **B and C settings:** fixed hyperparameters, Platt calibration on validation, and the decision threshold that minimises 111.58 × FN + 5 × FP on validation (A's own costs).

## Test results

| System | PR-AUC | ROC-AUC | Brier | ECE | Threshold (from validation) | TP / FP / FN | Precision | Recall | FPR | Cost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A. SENTINEL (pretrained) | 0.7896 | 0.9812 | 0.00038 | 0.00011 | 0.0717 | 57 / 18 / 18 | 76.0% | 76.0% | 0.0316% | 2,098 |
| B. Retrained, same features | 0.7968 | 0.9797 | 0.00041 | 0.00015 | 0.1037 | 57 / 13 / 18 | 81.4% | 76.0% | 0.0229% | 2,073 |
| C. Retrained, raw features | **0.8052** | 0.9745 | 0.00040 | 0.00017 | 0.0860 | 57 / 15 / 18 | 79.2% | 76.0% | 0.0264% | 2,083 |

**Recall at A's false-positive rate** (disruption-matched): A 76.0%, B 77.3%, C 76.0%.

**Paired bootstrap** (1,000 resamples of the test rows; 95% intervals):

| Comparison | PR-AUC difference | Recall difference | FPR difference |
| --- | --- | --- | --- |
| A − B | −0.0074 [−0.0221, +0.0074] | 0 [0, 0] | +0.0088 points [−0.0018, +0.0211] |
| A − C | −0.0158 [−0.0346, +0.0021] | 0 [0, 0] | +0.0054 points [−0.0053, +0.0176] |

**By amount** (TP of fraud, FP of legitimate rows, at each system's own threshold):

| Amount band | A | B | C |
| --- | --- | --- | --- |
| ≤ $10 | 36/45, 12/22,417 | 36/45, 10 | 36/45, 11 |
| $10–100 | 11/15, 0/24,651 | 11/15, 0 | 11/15, 0 |
| > $100 | 10/15, 6/9,894 | 10/15, 3 | 10/15, 4 |

## Interpretation

- **The pretrained model is not better than what this repository builds from the same data.**
  - Every PR-AUC interval includes zero.
  - Recall is identical.
  - B and C produce slightly fewer false positives, but not significantly so.
- **Expected given the evidence base.** With 75 test frauds, differences of about 0.02 in PR-AUC can't be resolved.
- **Contamination.** The production model `3c63142a5991` takes different inputs, so it cannot be scored on ULB and there is no production row here. The Phase 13 ULB nominee is not included: its training rows (time quantile up to 0.85) overlap this test period.

## Operations

Measured in `performance.json` and `benchmark.json`:

- load time: 121 ms;
- single row: 0.16 ms (in-place prediction);
- full test batch: 140 ms on CPU, 88 ms on CUDA.
