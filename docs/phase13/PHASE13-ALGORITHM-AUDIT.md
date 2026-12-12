# Phase13 algorithm and architecture audit

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Active versus experimental

| Component | Observed use | Verdict |
| --- | --- | --- |
| Production frozen XGBoost | Reference serving model3c63142a5991; Node frozen tree export | Retain as governed baseline, not proven best real-wallet algorithm |
| Production Isolation Forest | Percentile-normalized score in .55 supervised/.25 anomaly/.20 rules blend | Active heuristic contribution; independent real fraud value unproven |
| Rules, takeover overrides, thresholds, W1–W7 | Live authorization/holds, ledger atomicity, replay/session checks | Operational safeguards; calibrated probability interpretation does not apply to a raw weighted sum |
| Phase3–10 models/guards | Offline experiments or isolated, optional shadow service | Not approved serving replacements; distinct DSIs |
| Phase11 XGBoost32-feature challenger | Opt-in non-enforcing shadow, default off | Synthetic final performance failed to transfer reliably; no promotion |
| Phase12 explicit-missingness shallow models | Offline only, nominee rejected | No integration/promotion; frozen one-shot evidence preserved |
| Phase13 8 supervised, MLP, 5 anomaly families, ensembles | New external native schemas, CLI research only | Not imported by wallet/API and cannot score32-feature wallet vectors |
| GNN/sequence/tabular foundation/TabNet/FTTransformer/ResNet | No active serving implementation | Investigated feasibility, not trained or benchmarked here |

## Ten architecture questions

### 1. Is XGBoost the correct primary algorithm?

It is a reasonable bounded tabular baseline, not a conclusion established by synthetic accuracy. This phase compares eight families on identical native-schema temporal observations; the per-domain nominee is selected by development PR-AUC. Wallet superiority still needs mature real-wallet labels and causal telemetry.

### 2. Useful behavior or synthetic shortcuts?

Both can fit training signals; historical evidence specifically establishes shortcut risk. Phase11 training/validation/challenge AP .9976/.9884/.7471 and fresh cross-generator failures contrast with old97.4% simulator capture. Recipient age alone accounted for35.48% feature gain; old challenge contains1,000 contradictory feature vectors among3,500 rows. Phase12 independentB raw recall24.55%, disruption12.05%; abstention-as-review77.44% for both. These are simulated findings, not real losses.

### 3. Does anomaly detection add independent value?

The production IF saturates on unfamiliar legitimate activity; a 25% blend weight is not empirical evidence of independent capture. Phase13 reports new TP, extra FP and lost TP against the selected supervised score at frozen budgets. Unusual is not automatically fraudulent; reject unproven complexity.

### 4. Would deep learning help?

A trainable MLP and reconstruction autoencoder are executed here. Additional architectures need equal tuning/compute and stable data contracts. Published tabular benchmarks support comparing trees and neural methods rather than assuming either universally wins.

### 5. Are sequences justified?

ULB/BAF have no persistent identities. PaySim sampled senders almost never repeat. IBM has repeated real-in-simulator account identifiers, but sparse sampled rows are incomplete history and laundering differs from unauthorized transfer. Sequence research is feasible on the full immutable simulator stream, not established for current wallet deployment.

### 6. Is graph learning feasible?

Elliptic provides a genuine transaction graph and IBM supplies virtual account relations. All234,355 Elliptic edges are within a coarse time step, so decision-time edge availability is unverified. Offline transductive GNN research is feasible, but would not establish causal pre-authorization risk; no GNN is trained or claimed tested.

### 7. Are32 features sufficient and causal?

They describe observed amounts/history and partial security context, not intent, recipient ownership or recovery proof. Causal use requires a prior-only ledger, balance observed before authorization, recipient creation time and telemetry observed-at times. External datasets cannot supply this contract.

### 8. Which features are unreliable?

Age/cold-start/newness proxies learn simulator shortcuts. Amount/log_amount/ratios, count windows and knownness flags are correlated. Phase11's auth_telemetry flag is coarse: a partially populated auth object can default missing failed attempts to0 or reset age to720; Phase12 studies explicit availability. Defaults are not observed security proof. Trusted learn history can create feedback selection; feature availability must be measured rather than presumed.

### 9. Is calibration stable across prevalence?

No. Platt calibration from a simulator is not transportable without measurement. A weighted hybrid of probabilities, anomaly ranks and heuristics is not itself a calibrated fraud probability. Phase13 uses independent calibration/policy partitions and reports Brier/ECE, reliability bins and prior sensitivity; prior correction assumes stable class-conditional behavior and cannot fix covariate/concept drift.

### 10. Is the hybrid statistically and operationally sound?

The separation of model observation, policy and transactional ledger is sound; hash verification, non-enforcing shadow and atomic financial invariants are valuable. The fixed blend and synthetic policy gains lack mature real-world optimization/validation. Keep financial policy stable; future research should prefer a calibrated supervised baseline and add anomaly/security evidence only if matched-friction value survives independent validation.

## Inspection scope and reproducibility

Forensic inventory hashes and parses115 project source files and inventories the ten Phase3–12 reports, with direct inspection of serving, training, features, shadow, adapters and failed-study evidence. Third-party vendor/runtime/raw data are not represented as application source. Source wins over narrative; prior reports are historical evidence, not tests executed now. The inventory is reproducible evidence of file coverage, not a claim that every line is correct. Existing source/report SHA baselines are compared at completion.

Research context: [tree-versus-neural benchmark](https://arxiv.org/abs/2207.08815) and [FT-Transformer/ResNet comparison](https://arxiv.org/abs/2106.11959). These motivate fair baselines; they do not establish performance for this wallet.

## Historical evidence links

Frozen findings are traceable to the [Phase11 report, including independent-readiness supplement](../AI-MODEL-PHASE11-INTELLIGENCE-REPORT.md), [Phase12 generalization report](../AI-MODEL-PHASE12-GENERALIZATION-REPORT.md), [architecture](../architecture.md) and source files `src/risk_engine.py`, `src/train.py`, `web/risk.js`, `web/features11.js`, `web/policy.js`, `web/challenger.js`, `web/shadow-monitor.js` and `web/ledger.js`. Phase13 forensic-inventory.json records SHA-256 coverage of prior source/report evidence. Existing production/policy DSIs are independently rederived in the new phase evidence.
