# Phase13 model comparison and selection

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Separate identities and claims

| Category | Decision |
| --- | --- |
| BEST_EXTERNAL_BENCHMARK_MODEL | Per-dataset pre-final CV nominee only; table below. Different fraud definitions prevent a scientifically meaningful universal winner. |
| BEST_WALLET_COMPATIBLE_CANDIDATE | None established by Phase13. External schemas cannot support the32-feature wallet contract; Phase12 nominee remains rejected. |
| APPROVED_PRODUCTION_MODEL | Existing frozen3c63142a5991 / dsi-da96871511b9fd3a remains the governed serving model. No public-data result authorizes promotion. |

| Dataset | Pre-final nominee | Immutable external study identity | Final AP | Use |
| --- | --- | --- | --- | --- |
| ulb | xgboost | external-phase13-5b6b78849e43df56 | 0.7048 | REAL_DERIVED |
| elliptic | catboost | external-phase13-6fe346e9580f9434 | 0.6359 | REAL_DERIVED |
| baf | catboost | external-phase13-8d45381d8f19fba7 | 0.1970 | SYNTHETIC |
| paysim | random_forest | external-phase13-326a47b939018854 | 0.2669 | SIMULATED |
| aml_small | random_forest | external-phase13-950156bb829cad53 | 0.0389 | SIMULATED |

## Hybrid and stacking comparisons

Top2 CV model probabilities are averaged; top3 feed an L2 logistic meta-model trained exclusively on chronological OOF predictions. Calibration/policy/final observations never train the stacker. IsolationForest fusion weights.10/.25 are fixed comparisons, separately calibrated. No wallet W1/business rule is transplanted into incompatible card/AML/application schemas. Each component is separately measured.

### ulb

| Component | AP | Recall | FPR | TP gained/lost vs nominee | FP added/removed | Equal-or-lower FPR? |
| --- | --- | --- | --- | --- | --- | --- |
| xgboost | 0.7048 | 73.08% | 0.07% | 0/0 | 0/0 | True |
| simple_mean | 0.7442 | 75.00% | 0.08% | 1/0 | 6/1 | False |
| stacking | 0.7432 | 75.00% | 0.03% | 1/0 | 1/18 | True |
| fusion_0.1 | 0.7025 | 73.08% | 0.07% | 0/0 | 0/0 | True |
| fusion_0.25 | 0.7014 | 73.08% | 0.07% | 0/0 | 0/2 | True |

### elliptic

| Component | AP | Recall | FPR | TP gained/lost vs nominee | FP added/removed | Equal-or-lower FPR? |
| --- | --- | --- | --- | --- | --- | --- |
| catboost | 0.6359 | 14.94% | 0.01% | 0/0 | 0/0 | True |
| simple_mean | 0.6348 | 13.21% | 0.00% | 9/20 | 0/1 | True |
| stacking | 0.6558 | 12.26% | 0.00% | 31/48 | 0/1 | True |
| fusion_0.1 | 0.6030 | 13.99% | 0.06% | 7/13 | 5/0 | False |
| fusion_0.25 | 0.4467 | 0.00% | 0.02% | 0/95 | 2/1 | False |

### baf

| Component | AP | Recall | FPR | TP gained/lost vs nominee | FP added/removed | Equal-or-lower FPR? |
| --- | --- | --- | --- | --- | --- | --- |
| catboost | 0.1970 | 5.77% | 0.08% | 0/0 | 0/0 | True |
| simple_mean | 0.1981 | 4.62% | 0.07% | 2/5 | 5/6 | True |
| stacking | 0.1987 | 5.38% | 0.07% | 1/2 | 4/5 | True |
| fusion_0.1 | 0.2021 | 3.85% | 0.04% | 1/6 | 1/9 | True |
| fusion_0.25 | 0.1876 | 3.08% | 0.05% | 1/8 | 8/13 | True |

### paysim

| Component | AP | Recall | FPR | TP gained/lost vs nominee | FP added/removed | Equal-or-lower FPR? |
| --- | --- | --- | --- | --- | --- | --- |
| random_forest | 0.2669 | 18.75% | 0.10% | 0/0 | 0/0 | True |
| simple_mean | 0.2719 | 20.83% | 0.16% | 1/0 | 2/0 | False |
| stacking | 0.2720 | 20.83% | 0.16% | 1/0 | 2/0 | False |
| fusion_0.1 | 0.2841 | 18.75% | 0.13% | 0/0 | 1/0 | False |
| fusion_0.25 | 0.3141 | 20.83% | 0.16% | 1/0 | 2/0 | False |

### aml_small

| Component | AP | Recall | FPR | TP gained/lost vs nominee | FP added/removed | Equal-or-lower FPR? |
| --- | --- | --- | --- | --- | --- | --- |
| random_forest | 0.0389 | 0.00% | 0.00% | 0/0 | 0/0 | True |
| simple_mean | 0.0573 | 0.00% | 0.00% | 0/0 | 0/0 | True |
| stacking | 0.0477 | 1.49% | 0.01% | 1/0 | 5/0 | False |
| fusion_0.1 | 0.0434 | 0.00% | 0.00% | 0/0 | 0/0 | True |
| fusion_0.25 | 0.0468 | 0.00% | 0.00% | 0/0 | 0/0 | True |

## Selection verdict

Retain XGBoost as a reasonable supervised baseline in future wallet research, with LightGBM/CatBoost/HGB and a simpler linear baseline as challengers selected on mature compatible development data. No model is promoted by the highest inspected final AP. Reject automatic anomaly fusion, synthetic shortcut claims, opaque schema transfer and added architecture complexity without repeatable matched-friction benefit. A descriptive hybrid gain here is a hypothesis for fresh validation, not approval or general real-world value. Full raw score arrays, confusion counts, threshold points, artifact sizes, dependency versions and experiment manifests are retained locally.

## Paired uncertainty and strongest candidates

| Dataset | Stack recall delta95% interval | Stack FPR delta95% interval | Robust positive capture with no higher FPR? |
| --- | --- | --- | --- |
| ulb | [0.0, 0.06157525510204082] | [-0.000611571919734441, -0.00013468359990950968] | False |
| elliptic | [-0.05274889470201868, 0.010157209530827813] | [-0.000281667110643808, 0.0] | False |
| baf | [-0.015631872779563526, 0.007926403352806706] | [-0.0003140839169145555, 0.00020921815907168505] | False |
| paysim | [0.0, 0.05866365777080065] | [0.0, 0.0015916218320109307] | False |
| aml_small | [0.0, 0.025763656633221853] | [5.8478850751871625e-05, 0.00024235516756018194] | False |

None of the tested hybrid/anomaly comparisons establishes strictly positive capture improvement with a nonpositive FPR change throughout the descriptive95% paired time-block intervals. This is not proof of no possible benefit. ULB stacking is a promising retrospective friction signal:39/52 fraud alerts with13 false alerts, versus the preselected XGB38/52 with30; no new independent wallet evidence. Do not select a new model using these inspected final results. Full paired uncertainty is in `paired-comparisons.json`.

The strongest pre-final real-derived external nominees remain ULB XGBoost (AP.7048, retrospective) and Elliptic CatBoost (AP.6359, illicit-Bitcoin target, not wallet transfer fraud). A shared single best algorithm is not established. CatBoost/XGBoost/LightGBM/HGB remain reasonable competitors for a future compatible feed, alongside a regularized linear baseline.
