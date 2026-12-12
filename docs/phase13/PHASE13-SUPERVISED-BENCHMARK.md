# Phase13 supervised benchmark

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Executed protocol

Five native-schema datasets, eight requested supervised algorithms plus an MLP, two fixed weighting settings, two expanding-time inner folds. Training cap80,000 and inner-fold cap30,000; natural-prevalence samples retain all classes without validation resampling. Preprocessing vocabulary, median/scale, clipping and constant mask fit only allowed training rows. Original entity identifiers reserve customer/recipient stress groups; recurrent-account inner CV excludes validation origin groups. No group IDs are invented for ULB/BAF. Model family selection uses mean inner-CV PR-AUC; tune is diagnostic, calibration and policy are separate. ULB is retrospective, not new independent real validation.

Complexity is fixed and regularized: LR C=.2; tree depth6/minleaf20; RF/ET60 trees depth10/minleaf10; XGB100 depth3; LGB100 leaves15/depth5; CatBoost120 depth4; HGB100 depth4. Two trials per family compare natural loss with class-balanced/cost-sensitive loss. The MLP also compares train-only balanced resampling; resampling is confined to its chronological inner-training subset. No SMOTE. Fixed boosting iterations avoid random validation early stopping; MLP/AE have chronological internal early stopping. This is a bounded pilot, not exhaustive hyperparameter optimization or equal wall-clock compute.

| Dataset | Train n/positive | Pre-final nominee | CV AP | Final n/positive | Nominee final AP | 95% block interval |
| --- | --- | --- | --- | --- | --- | --- |
| ulb | 80000/172 | xgboost | 0.6939 | 42557/52 | 0.7048 | [0.5255921682239261, 0.8362102302489607] |
| elliptic | 24200/2337 | catboost | 0.9798 | 11184/636 | 0.6359 | [0.3438268830051574, 0.8085195012584149] |
| baf | 80000/803 | catboost | 0.1066 | 19368/260 | 0.1970 | [0.14954338999195985, 0.25828679464871973] |
| paysim | 80000/65 | random_forest | 0.0596 | 3179/48 | 0.2669 | [0.09270375732752081, 0.44460071465502893] |
| aml_small | 80000/35 | random_forest | 0.0206 | 34264/67 | 0.0389 | [0.01303743035655969, 0.08208775949307552] |

## ulb: identical final observations

| Algorithm | CV AP chosen configuration | Final AP | ROC AUC | Recall | FPR | Precision | Brier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| logistic | 0.5570 | 0.5600 | 0.9607 | 67.31% | 0.12% | 39.77% | 0.00078 |
| decision_tree | 0.5678 | 0.5266 | 0.8293 | 65.38% | 0.08% | 50.00% | 0.00074 |
| random_forest | 0.6200 | 0.7203 | 0.9674 | 73.08% | 0.05% | 63.33% | 0.00049 |
| extra_trees | 0.6060 | 0.7535 | 0.9849 | 75.00% | 0.06% | 59.09% | 0.00044 |
| xgboost | 0.6939 | 0.7048 | 0.9747 | 73.08% | 0.07% | 55.88% | 0.00046 |
| lightgbm | 0.6923 | 0.7459 | 0.9702 | 75.00% | 0.04% | 67.24% | 0.00041 |
| catboost | 0.6836 | 0.7151 | 0.9788 | 75.00% | 0.06% | 60.00% | 0.00046 |
| hist_gradient | 0.6853 | 0.7326 | 0.9709 | 75.00% | 0.05% | 62.90% | 0.00044 |
| mlp | 0.5979 | 0.7491 | 0.9249 | 75.00% | 0.02% | 81.25% | 0.00038 |

## elliptic: identical final observations

| Algorithm | CV AP chosen configuration | Final AP | ROC AUC | Recall | FPR | Precision | Brier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| logistic | 0.6150 | 0.1157 | 0.7561 | 0.00% | 0.00% | 0.00% | 0.09242 |
| decision_tree | 0.9044 | 0.3406 | 0.7946 | 0.00% | 0.00% | 0.00% | 0.04834 |
| random_forest | 0.9718 | 0.6433 | 0.8206 | 6.29% | 0.00% | 100.00% | 0.03147 |
| extra_trees | 0.9337 | 0.6308 | 0.8346 | 0.00% | 0.00% | 0.00% | 0.02958 |
| xgboost | 0.9668 | 0.6478 | 0.8451 | 27.04% | 0.00% | 100.00% | 0.03528 |
| lightgbm | 0.9762 | 0.6257 | 0.8665 | 12.74% | 0.02% | 97.59% | 0.04143 |
| catboost | 0.9798 | 0.6359 | 0.8723 | 14.94% | 0.01% | 98.96% | 0.05880 |
| hist_gradient | 0.9711 | 0.6277 | 0.8655 | 5.82% | 0.00% | 100.00% | 0.04080 |
| mlp | 0.7248 | 0.1997 | 0.7980 | 0.00% | 1.69% | 0.00% | 0.08233 |

## baf: identical final observations

| Algorithm | CV AP chosen configuration | Final AP | ROC AUC | Recall | FPR | Precision | Brier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| logistic | 0.0876 | 0.2048 | 0.8852 | 4.62% | 0.01% | 85.71% | 0.01204 |
| decision_tree | 0.0400 | 0.0989 | 0.8149 | 3.85% | 0.12% | 30.30% | 0.01260 |
| random_forest | 0.0960 | 0.1114 | 0.8432 | 0.77% | 0.02% | 33.33% | 0.01259 |
| extra_trees | 0.0983 | 0.1747 | 0.8634 | 5.77% | 0.10% | 42.86% | 0.01213 |
| xgboost | 0.0992 | 0.1812 | 0.8877 | 6.54% | 0.07% | 54.84% | 0.01206 |
| lightgbm | 0.1020 | 0.1860 | 0.8919 | 5.38% | 0.08% | 46.67% | 0.01207 |
| catboost | 0.1066 | 0.1970 | 0.8930 | 5.77% | 0.08% | 50.00% | 0.01193 |
| hist_gradient | 0.0998 | 0.1838 | 0.8927 | 5.00% | 0.07% | 50.00% | 0.01207 |
| mlp | 0.0765 | 0.1480 | 0.8388 | 3.08% | 0.04% | 53.33% | 0.01252 |

## paysim: identical final observations

| Algorithm | CV AP chosen configuration | Final AP | ROC AUC | Recall | FPR | Precision | Brier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| logistic | 0.0513 | 0.1772 | 0.8868 | 0.00% | 0.00% | 0.00% | 0.01444 |
| decision_tree | 0.0227 | 0.1115 | 0.7329 | 0.00% | 0.00% | 0.00% | 0.01439 |
| random_forest | 0.0596 | 0.2669 | 0.8545 | 18.75% | 0.10% | 75.00% | 0.01241 |
| extra_trees | 0.0456 | 0.3511 | 0.8992 | 22.92% | 0.16% | 68.75% | 0.01222 |
| xgboost | 0.0297 | 0.2847 | 0.9140 | 0.00% | 0.00% | 0.00% | 0.01369 |
| lightgbm | 0.0297 | 0.3342 | 0.8972 | 0.00% | 0.00% | 0.00% | 0.01168 |
| catboost | 0.0301 | 0.3454 | 0.9085 | 0.00% | 0.00% | 0.00% | 0.01218 |
| hist_gradient | 0.0295 | 0.3556 | 0.8922 | 0.00% | 0.00% | 0.00% | 0.01192 |
| mlp | 0.0654 | 0.3529 | 0.8789 | 16.67% | 0.10% | 72.73% | 0.01198 |

## aml_small: identical final observations

| Algorithm | CV AP chosen configuration | Final AP | ROC AUC | Recall | FPR | Precision | Brier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| logistic | 0.0052 | 0.0099 | 0.8405 | 0.00% | 0.00% | 0.00% | 0.00195 |
| decision_tree | 0.0049 | 0.0203 | 0.8292 | 0.00% | 0.01% | 0.00% | 0.00194 |
| random_forest | 0.0206 | 0.0389 | 0.9024 | 0.00% | 0.00% | 0.00% | 0.00195 |
| extra_trees | 0.0041 | 0.0203 | 0.8830 | 0.00% | 0.00% | 0.00% | 0.00195 |
| xgboost | 0.0055 | 0.0582 | 0.8831 | 0.00% | 0.01% | 0.00% | 0.00192 |
| lightgbm | 0.0061 | 0.0554 | 0.9246 | 0.00% | 0.00% | 0.00% | 0.00191 |
| catboost | 0.0105 | 0.1089 | 0.9312 | 0.00% | 0.00% | 0.00% | 0.00190 |
| hist_gradient | 0.0061 | 0.0556 | 0.9221 | 0.00% | 0.00% | 0.00% | 0.00191 |
| mlp | 0.0029 | 0.0112 | 0.9006 | 0.00% | 0.11% | 0.00% | 0.00194 |

![Average precision](../../models/research/phase13-20261121/figures/average-precision.png)

Detailed F1/F2/FNR, confusion counts, cost assumptions, fixed-budget ranking diagnostics and warm batch latency are in `model-comparison.csv` and each `final-results.json`. Final-label-derived budget curves are explicitly descriptive oracles, never frozen deployment thresholds. Native artifacts, per-fit configuration, schema, seeds and timings exist for every CV/final/learning/shuffle/ablation fit. See `artifact-registry.json`.

## Measured resource overhead

All14 standalone families per dataset (70 isolated child processes) were profiled on256 TRAIN observations only. No final scoring was repeated.

| Dataset/nominee | Process peak working set MiB | Load/score working-set delta MiB | Warm batch ms/row |
| --- | --- | --- | --- |
| ulb/xgboost | 435.06 | 118.91 | 0.00135 |
| elliptic/catboost | 303.86 | 2.89 | 0.00330 |
| baf/catboost | 337.71 | 3.05 | 0.00293 |
| paysim/random_forest | 286.84 | 0.29 | 0.03873 |
| aml_small/random_forest | 281.78 | 0.32 | 0.04278 |

Working-set/commit deltas include lazy native-library initialization and allocator/cache effects; peak includes imports and data-probe preparation, not only model weights. XGB load overhead here includes about119MiB resident increase; these are process measurements, not an end-to-end gateway SLO. Full per-family resident/commit/peak/latency values are in `resource-profiles.json`; artifact storage sizes and fit timings remain separately recorded. PR-AUC in this phase means sklearn average precision, not trapezoidal interpolation.
