# Phase13 customer impact

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Frozen operating points

Each model maximizes policy-partition recall subject to BOTH FPR≤.1% and alert fraction≤1%, with ties indivisible; no feasible point alerts nothing. These constraints apply to selection data and may fail after shift. All outputs are research alerts, never actual blocks/holds. False-positive burden concerns legitimate transactions; fraud recall concerns confirmed positive transactions. Neither measures the number of real people harmed.

| Dataset/nominee | Fraud TP/FN | Legitimate FP/TN | Recall | FPR | Alert rate | Cost/1000 FP1 FN100 | Fraud value ratio | Legitimate value ratio |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ulb/xgboost | 38/14 | 30/42475 | 73.08% | 0.07% | 0.16% | 33.60 | 0.6146302084008766 | 0.009509645916466513 |
| elliptic/catboost | 95/541 | 1/10547 | 14.94% | 0.01% | 0.86% | 4837.36 | None | None |
| baf/catboost | 15/245 | 15/19093 | 5.77% | 0.08% | 0.15% | 1265.75 | None | None |
| paysim/random_forest | 9/39 | 3/3128 | 18.75% | 0.10% | 0.38% | 1227.74 | 0.38758856247508 | 0.01620426298733439 |
| aml_small/random_forest | 0/67 | 0/34197 | 0.00% | 0.00% | 0.00% | 195.54 | None | None |

ULB value ratios use authentic dataset Amount, with no claim of actual prevented loss; PaySim values are simulated native currency. IBM value totals are unavailable because currencies cannot be added without authentic FX. BAF intended credit/balance is not transferred fraud value, and Elliptic anonymous attributes are not decoded monetary amounts. Cost uses abstract FP=1/FN=100; chargebacks, recovery, intent, reviewer cost and customer lifetime cost are unknown.

| Dataset | Final prevalence | Brier | ECE10 | At prevalence.1%: precision same TPR/FPR | At prevalence1%: precision same TPR/FPR |
| --- | --- | --- | --- | --- | --- |
| ulb | 0.12% | 0.00046 | 0.00020 | 50.89% | 91.27% |
| elliptic | 5.69% | 0.05880 | 0.07331 | 61.20% | 94.09% |
| baf | 1.34% | 0.01193 | 0.00404 | 6.85% | 42.61% |
| paysim | 1.51% | 0.01241 | 0.00873 | 16.38% | 66.41% |
| aml_small | 0.20% | 0.00195 | 0.00073 | 0.00% | 0.00% |

Sensitivity calculations assume stable class-conditional rates, not validated transportability. Full probability calibration requires fresh prevalence and drift assessment; Platt fitting alone does not solve unknown label selection or concept change. Customer/recipient-disjoint stress results exist only for actual simulator identifiers in PaySim/IBM and are recorded per model in final-results.json. Resampling time blocks does not quantify all customer-level uncertainty.

![Customer impact and calibration](../../models/research/phase13-20261121/figures/customer-impact.png)

CPU timings are warm256-row batch amortized scoring plus separately recorded cold final-load/transform/scoring seconds. Artifact bytes are a storage/complexity measure. Separate70-process Windows working-set/commit/peak probes are in resource-profiles.json, using only TRAIN observations. End-to-end gateway latency, financial losses, reviewer capacity, real customer unfairness and deployment memory require an authorized real shadow feed. No numerical prevention or customer-safety guarantee is made.

## Customer-level disruption and prevalence sensitivity

| Simulator | Unique legitimate senders | Unique legitimate senders alerted | Fraction |
| --- | --- | --- | --- |
| paysim | 3131 | 3 | 0.10% |
| aml_small | 27427 | 0 | 0.00% |

ULB/BAF/Elliptic do not have authentic customer identities, so customer-level disruption is unmeasurable there. These counts concern simulator senders only, not actual people. `customer-disruption.json` records all models. `prevalence-sensitivity.json` additionally evaluates class-reweighted AP/Brier at.1/.5/1/5% and hypothetical prior-odds correction using calibration prevalence; it is explicit label-shift sensitivity, not observed generalization or new model selection. Constant calibration-prior Brier baselines are preserved. No hypothetical correction changes frozen scores/thresholds.
