# Phase13 deep-learning research

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Feasibility and execution

| Architecture | Data/compute check | Executed? | Decision |
| --- | --- | --- | --- |
| MLP64–32 | native tabular features, up to40k rows per neural fit, CPU2threads, train-only scaling | Yes, all5 datasets, 2 weighting choices x2 folds | Compare with bounded boosting; no universal winner claim |
| Reconstruction autoencoder32–8–32 | unlabeled training cap20k, bottleneck8, chronological reconstruction stopping | Yes, all5 datasets | Anomaly evidence only, not fraud probability before separate calibration |
| TabNet | larger tuning space, sparse feature attention, new torch stack absent | No | Not established better than executed baselines; postpone until stable compatible data/equal compute |
| FT-Transformer / tabular ResNet | legitimate tabular alternatives, more tuning/dependencies/RAM | No | Bounded CPU study had about3.4GB free RAM; no fair extensive comparison available |
| Foundation tabular model | weights/license/runtime/input context must be verified; no schema transfer established | No | Do not download unneeded opaque weights or claim transfer from PCA/AML to wallet |
| LSTM/GRU/temporal Transformer | ULB/BAF no identity; PaySim senders mostly unique; IBM full raw histories exist but sampled histories incomplete | No | Future IBM simulator study feasible after causal history pipeline; real wallet histories/labels required for wallet claims |
| GraphSAGE/full GNN | Elliptic203769nodes/234355edges; all same timestep, unknown edge observed-at; IBM virtual graph | No | Offline graph study feasible, causal authorization graph unverified; do not use future neighborhood aggregates |

| Dataset | MLP AP | Preselected tree/linear nominee | Nominee AP | MLP warm batch ms/row |
| --- | --- | --- | --- | --- |
| ulb | 0.7491 | xgboost | 0.7048 | 0.00081 |
| elliptic | 0.1997 | catboost | 0.6359 | 0.00066 |
| baf | 0.1480 | catboost | 0.1970 | 0.00053 |
| paysim | 0.3529 | random_forest | 0.2669 | 0.00211 |
| aml_small | 0.0112 | random_forest | 0.0389 | 0.00057 |

MLP stopping uses an internal chronological training tail, not random validation or calibration/policy/final labels. Sparse positives and shift can make stopping noisy. Neural training caps differ from80k tree caps, so these results do not refute deep learning generally. CPU scoring latency is batch amortization, not gateway p95 or single-transfer latency. No GPU or torch was installed; serving dependencies are unchanged.

Primary methods: [TabNet](https://arxiv.org/abs/1908.07442), [FT-Transformer and ResNet](https://arxiv.org/abs/2106.11959), [GraphSAGE](https://arxiv.org/abs/1706.02216). Their published capabilities are hypotheses for an appropriate future dataset, not this phase's unexecuted experiments.

## Foundation-model source check

The current [PriorLabs TabPFN publisher repository](https://github.com/PriorLabs/TabPFN) recommends GPU use, limits CPU feasibility to moderate samples, downloads a checkpoint on first fitting and distinguishes source-code from weight licenses. No installation/checkpoint download/hosted upload was performed. That compute/license/input-context review supports deferral here; no performance claim about an unexecuted foundation model is made. Version-specific model sizes and licensing must be rechecked before a future trial.
