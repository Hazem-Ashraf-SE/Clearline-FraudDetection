# Phase13 overfitting and leakage audit

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Implemented boundaries

The frozen protocol hashes every scoring source, exact data-quality manifests, dependency versions and fixed selection rules. Development discards partition4 before fitting/scoring. Data preparation reads raw labels for required QA, so the seal is a code-enforced model-selection boundary under the same developer, not a blinded external custodian. Final marker is created exclusively before final scoring; reruns fail. Once scored, all public final partitions are inspected and cannot be reused as fresh untouched evidence. Phase11/12 final labels are never used for Phase13 selection.

Train/tune/calibration/policy/final remain chronological; time ties stay in one partition. ULB and IBM cuts are feature-only sampled-time quantiles55/65/75/85%; Elliptic steps≤25/26–30/31–34/35–39/40–49; BAF months0–3/4/5/6/7; PaySim steps≤400/401–500/501–560/561–620/621–743. Numeric transforms, constant selection and categories fit only training. No final-derived label resampling, PCA fitting, feature remapping or threshold choice occurs.

| Dataset | Full raw exact duplicates | Sampled raw duplicates removed | Cross-partition identical model vectors | Remaining limitation |
| --- | --- | --- | --- | --- |
| ulb | 1081 | 1081 | 0 | 492 raw positives; no entity-disjoint test, no wallet auth/balances or causal PCA audit |
| elliptic | 0 | 0 | 0 | selective labels; all edges same timestep; anonymous local-feature observation times unknown; no monetary field mapping |
| baf | 0 | 0 | 0 | 6 x1M synthetic applications, DP/generative provenance does not make rows real observed; no wallet feature equivalence |
| paysim | 0 | 0 | 218 | publisher explicitly excludes all four balance fields for detection because fraud cancellation contaminates them; no device/auth/recipient creation time |
| aml_small | 9 | 0 | 23447 | post-transaction values, multiple currencies without authentic FX, no wallet session or intent; cannot infer USD loss |

Raw identical records are deduplicated. Repeated limited-feature vectors in PaySim/IBM remain real ambiguity: identical amount/type does not mean identical transaction. Removing them would distort prevalence and cherry-pick an easier task. ULB PCA preprocessing scope is unverified even after exact duplicate removal. BAF -1 sentinels retain publisher encoding rather than inventing missing semantics. Elliptic local features themselves lack complete observed-at provenance; excluding aggregates does not establish real-time causality.

## Development controls actually executed

### ulb

| Prefix fraction | Rows | Train AP | Later tune AP |
| --- | --- | --- | --- |
| 0.25 | 20000 | 0.8999 | 0.6681 |
| 0.5 | 40000 | 0.8995 | 0.7204 |
| 1.0 | 80000 | 0.8649 | 0.7277 |

Three label-shuffle tune APs: 0.01189, 0.00262, 0.00096; tune prevalence 0.00063. Family ablations: amount→0.7212, first_pca→0.7148. See diagnostics.json for fold time boundaries and genuine account overlap.

### elliptic

| Prefix fraction | Rows | Train AP | Later tune AP |
| --- | --- | --- | --- |
| 0.25 | 6050 | 0.9993 | 0.2787 |
| 0.5 | 12100 | 0.9933 | 0.7218 |
| 1.0 | 24200 | 0.9885 | 0.9718 |

Three label-shuffle tune APs: 0.21756, 0.18122, 0.16238; tune prevalence 0.22810. Family ablations: first_local→0.9702, last_local→0.9677. See diagnostics.json for fold time boundaries and genuine account overlap.

### baf

| Prefix fraction | Rows | Train AP | Later tune AP |
| --- | --- | --- | --- |
| 0.25 | 20000 | 0.2741 | 0.1188 |
| 0.5 | 40000 | 0.1830 | 0.1341 |
| 1.0 | 80000 | 0.1632 | 0.1444 |

Three label-shuffle tune APs: 0.01345, 0.01224, 0.00791; tune prevalence 0.01045. Family ablations: age_address→0.1430, velocity→0.1451, credit→0.1277. See diagnostics.json for fold time boundaries and genuine account overlap.

### paysim

| Prefix fraction | Rows | Train AP | Later tune AP |
| --- | --- | --- | --- |
| 0.25 | 20000 | 0.2440 | 0.0873 |
| 0.5 | 40000 | 0.2845 | 0.1755 |
| 1.0 | 80000 | 0.4073 | 0.3599 |

Three label-shuffle tune APs: 0.00447, 0.00483, 0.00243; tune prevalence 0.00327. Family ablations: amount→0.0118, type→0.0407. See diagnostics.json for fold time boundaries and genuine account overlap.

### aml_small

| Prefix fraction | Rows | Train AP | Later tune AP |
| --- | --- | --- | --- |
| 0.25 | 20000 | 1.0000 | 0.0012 |
| 0.5 | 40000 | 1.0000 | 0.0471 |
| 1.0 | 80000 | 0.0872 | 0.0324 |

Three label-shuffle tune APs: 0.00245, 0.00298, 0.00572; tune prevalence 0.00106. Family ablations: amount→0.0117, currency→0.0200. See diagnostics.json for fold time boundaries and genuine account overlap.

![Learning curves](../../models/research/phase13-20261121/figures/learning-curves.png)

## Shift, uncertainty and failures

Per-feature standardized train-to-final mean differences and missingness are recorded in each final-results.json; these diagnostics are descriptive and never feed retuning. Final confidence intervals resample12 chronological blocks150times. They reflect public temporal sample variability, not issuer/customer/label-selection uncertainty; no multiple-comparison correction or fully independent replication. Small positive counts make0 observed FPs weak evidence.

Attempt1 failed while serializing an XGBoost NaN missing-value sentinel, before final scoring. Its protocol, original source snapshot and partial artifacts are preserved; v2 uses tagged JSON sentinels and fresh studies-v2 directories. No old final was rerun. IBM's CSV recovery preserves the download/parser failure separately. Full reproducibility checks validate source/data/model hashes and portable prediction parity; not a promise of zero overfitting. Cross-dataset label/schema pooling is rejected rather than claiming invalid independent transfer.

## Refit reproducibility and residual risks

All five frozen nominees were independently refitted on the identical allowed training rows into fresh reproducibility directories. Prediction differences on512 training probes were0 for XGB/CatBoost and at most1.26e-14 for RF. No final observation was rescored. Refit weights/configuration are saved. Finite labels and narrow feature sets can still cause severe variance: IBM prefix RF train AP1.0 at20k/40k but later tune AP.0012/.0471; the80k train/tune gap remains. The three shuffles are controls, not a formal guarantee of no leakage.

Two additional safety tests confirm consumed final markers and tampered frozen files fail before final data is read, and serving paths do not import Phase13. The final research-only suite has22 cases. Source identities and final arrays are unchanged by uncertainty/resource reporting.
