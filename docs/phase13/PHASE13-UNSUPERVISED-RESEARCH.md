# Phase13 unsupervised research

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Executed baselines and assumptions

IsolationForest100 trees/256 samples, novelty LOF20-neighbors (fit cap5,000), RBF OneClassSVM nu=.01 (cap2,000), robust median/MAD log-deviation, and a32–8–32 reconstruction autoencoder (cap20,000, chronological internal stopping) fit unlabeled training observations only. The unlabeled sample may contain fraud; it is not falsely called clean normal data. An empirical training-score CDF prevents using final quantiles for normalization. Separately labeled calibration/threshold partitions make the deployed comparison semi-supervised at calibration/policy level, though base fitting is unsupervised. No hidden label was converted to legitimate.

PU methods were not fitted: Elliptic unknown nodes have selectively observed AML labels, with no SCAR/selection-propensity evidence. Labelled illicit nodes plus arbitrary unknowns do not justify risk estimates. No reliable real-wallet unlabeled stream is present.

## ulb

| Detector | Final calibrated AP | Recall | FPR | New TP vs nominee | Additional FP | Lost TP |
| --- | --- | --- | --- | --- | --- | --- |
| isolation_forest | 0.0227 | 0.00% | 0.00% | 0 | 0 | 38 |
| local_outlier | 0.3568 | 36.54% | 0.02% | 1 | 8 | 20 |
| one_class_svm | 0.1700 | 0.00% | 0.01% | 0 | 3 | 38 |
| robust_mad | 0.0440 | 0.00% | 0.01% | 0 | 3 | 38 |
| autoencoder | 0.0419 | 0.00% | 0.00% | 0 | 0 | 38 |

## elliptic

| Detector | Final calibrated AP | Recall | FPR | New TP vs nominee | Additional FP | Lost TP |
| --- | --- | --- | --- | --- | --- | --- |
| isolation_forest | 0.5424 | 0.31% | 0.00% | 2 | 0 | 95 |
| local_outlier | 0.4086 | 0.00% | 0.02% | 0 | 2 | 95 |
| one_class_svm | 0.1701 | 0.00% | 0.16% | 0 | 17 | 95 |
| robust_mad | 0.3181 | 0.00% | 0.00% | 0 | 0 | 95 |
| autoencoder | 0.1582 | 0.31% | 0.02% | 2 | 2 | 95 |

## baf

| Detector | Final calibrated AP | Recall | FPR | New TP vs nominee | Additional FP | Lost TP |
| --- | --- | --- | --- | --- | --- | --- |
| isolation_forest | 0.0229 | 0.00% | 0.04% | 0 | 8 | 15 |
| local_outlier | 0.0143 | 0.00% | 0.00% | 0 | 0 | 15 |
| one_class_svm | 0.0252 | 0.77% | 0.29% | 2 | 55 | 15 |
| robust_mad | 0.0144 | 0.00% | 0.01% | 0 | 1 | 15 |
| autoencoder | 0.0217 | 0.38% | 0.02% | 1 | 4 | 15 |

## paysim

| Detector | Final calibrated AP | Recall | FPR | New TP vs nominee | Additional FP | Lost TP |
| --- | --- | --- | --- | --- | --- | --- |
| isolation_forest | 0.1268 | 0.00% | 0.00% | 0 | 0 | 9 |
| local_outlier | 0.2902 | 0.00% | 0.00% | 0 | 0 | 9 |
| one_class_svm | 0.2132 | 4.17% | 0.13% | 0 | 3 | 7 |
| robust_mad | 0.2087 | 4.17% | 0.03% | 1 | 1 | 8 |
| autoencoder | 0.3578 | 25.00% | 0.06% | 3 | 2 | 0 |

## aml_small

| Detector | Final calibrated AP | Recall | FPR | New TP vs nominee | Additional FP | Lost TP |
| --- | --- | --- | --- | --- | --- | --- |
| isolation_forest | 0.0038 | 0.00% | 0.01% | 0 | 2 | 0 |
| local_outlier | 0.0044 | 0.00% | 0.01% | 0 | 5 | 0 |
| one_class_svm | 0.0067 | 0.00% | 0.01% | 0 | 2 | 0 |
| robust_mad | 0.0040 | 0.00% | 0.02% | 0 | 8 | 0 |
| autoencoder | 0.0056 | 0.00% | 0.01% | 0 | 4 | 0 |

## Interpretation

Compare confirmed new capture and added legitimate friction, not anomaly magnitude. Platt fitting can reverse a negatively associated anomaly ranking; reported AP belongs to the calibrated score, with slope preserved in frozen.json. A future study should require independently confirmed emerging fraud and paired equal-friction gains before adding an anomaly component. This phase does not justify retaining a25% anomaly blend as a scientific optimum or removing the active one without policy review. Resource caps differ by detector and constrain claims of algorithm superiority.

## Best anomaly approach and rejection decision

No universally best anomaly method or wallet-compatible anomaly improvement is established. Observed final AP leaders differ: ULB novelty LOF.3568; Elliptic IF.5424; BAF OneClassSVM.0252; PaySim autoencoder.3578; IBM OneClassSVM.0067. These are descriptive inspected outcomes, not preselected future nominees. PaySim autoencoder alerts12/48 positives and2/3131 negatives versus supervised9/48 and3/3131. Its paired recall-gain interval still includes zero, and this two-feature simulator does not validate a neural wallet detector. ULB LOF finds one positive missed by XGB but adds8 new false alerts and loses20 XGB-captured positives. Preserve individual disagreement evidence; reject automatic anomaly fusion or replacement.
