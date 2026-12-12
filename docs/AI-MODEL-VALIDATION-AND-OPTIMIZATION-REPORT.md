# AI model validation and optimization

**Decision on 19 November 2026 (Cairo). Keep the bundled model serving.** The frozen research candidate detected 693 of 706 frauds in a new 39,140-transaction synthetic evaluation cohort. The bundled policy detected 626. The research candidate also declined 75 of 75 legitimate repeated-small-payment stress cases, compared with 49 for the current policy. Both missed half the unauthorized cases in the designed stress suite. The candidate remains available for offline and isolated staging evaluation.

[Development evidence](../models/research/phase3-frozen/development.json) · [Independent evaluation evidence](../models/research/phase3-frozen/evaluation.json) · [Frozen experiment record](../models/research/phase3-frozen/frozen.json) · [Historical rescore](../models/research/phase3-frozen/historical-rescore.json) · [Candidate manifest](../models/research/phase3-frozen/candidate/artifact_hashes.json)

![Independent synthetic precision–recall and ROC curves, chronological learning curves, and probability calibration](images/ai-model-quality.png)

## 1. Model and decision inventory

| Component | What it learns or does | Evidence and key limitations |
| --- | --- | --- |
| Bundled XGBoost, version `3c63142a5991` | Supervised binary ranking on 22 numeric behavioral inputs. The saved estimator has 400 rounds, depth 5, learning rate .05, row and column sampling .85, and positive class weight 58.47. | Historical synthetic evaluation and independent rescoring below. Strong amount and timing effects track generator design. |
| Bundled Isolation Forest | Estimates unusual behavior from legitimate fit examples using the same 22 features, 300 trees, seed 42 and contamination .02. | Raw anomaly estimates and percentiles are anomaly measures. Known legitimate fit labels help select training rows. |
| Full and CI-sized historical candidates | Existing XGBoost and Isolation Forest bundles with 23 inputs, including failed-authentication count. | Manifest versions `0793dccfbc62` and `95e5c0f30d41`. Their recorded evaluation and settings stay in their original bundle files. Both were used for regression. |
| Platt-style calibration and anomaly normalization | Logistic calibration learns a margin-to-probability mapping. Anomaly normalization uses legitimate-score percentiles. | Poor calibration under shift is possible. The hybrid score combines inputs with different meanings. |
| Rule engine and payment policy | Deterministic amounts, prior-history ratios, time and velocity, beneficiary, device, country and authentication checks. Hard takeover overrides precede forced holds and thresholds. | The serving mix is 55% calibrated XGBoost, 25% normalized anomaly, and 20% rule score. The bundled block threshold is .455, the review floor is .45, and session restrictions are enforced separately before scoring. Rules have no statistical training. |
| Behavioral state and TreeSHAP | `UserState` tracks preceding attempts and trusted spending history. TreeSHAP decomposes XGBoost's raw margin. | Live history learns only from approved, verified and eligible events. Signed SHAP contributions explain the tree score. Rule reasons, session denials and available balance are separate decision inputs. |
| Benchmark and comparison tools | Logistic regression, random forest, histogram gradient boosting, XGBoost, Isolation Forest, a prevalence baseline and deterministic rules. | The existing analyst laboratory is read-only. This report and figure are the read-only model-quality view. The research command writes files under a new output directory and does not connect to the ledger. |
| Data and artifact pipeline | Seeded synthetic generator, legacy chronological trainer, offline research replay, feature order, policy/calibration JSON and SHA-256 manifests. | Load only trusted local joblib bundles. A manifest detects change against its known digest and does not establish provenance by itself. |

## 2. Data provenance and quality

The historical CSV contains **251,474 transactions from 4,000 synthetic customers**. It has 247,000 legitimate rows and 4,474 fraud rows (1.779%). Fraud labels are generator annotations. Its SHA-256 is `8f597ad6b99dc4fe3cfe4ba2631c1e3ece0c7878601671b65cb08a4b2928c7b7`. UTC timestamps span 1 January to 8 May 2025. There were 86,754 rows in January, 78,638 in February, 85,986 in March, 95 in April and one in May. The long, sparse tail reflects simulated episodes extending beyond the ordinary generation window. Customer activity ranged from 35 to 93 rows, with median 63 and p99 84.

No transaction ID duplicates, non-finite/non-positive amounts, or fraud-label/type disagreements were found. There were 41 duplicate observations after dropping IDs and outcome fields, 175 same-customer timestamp ties, and 347 adjacent same-customer attempts within two seconds, including ties. Missing recipient IDs affected 155,076 rows and missing recipient countries affected 152,062 rows. The legacy CSV has 16 columns and does not contain either authentication field. Amounts ranged from $0.50 to $8,951.53, with a $748.54 p99. Each generated device has one encoded IP.

| Historical type | Rows | Median amount |
| --- | ---: | ---: |
| Legitimate | 247,000 | $81.44 |
| Card testing | 1,756 | $1.80 |
| Account takeover | 646 | $624.25 |
| Mule fanout | 1,266 | $900.23 |
| Merchant collusion | 806 | $999.00 |

The new development generator (seed 427153) emitted 105,721 rows, including 2,189 frauds. Its raw verification rate was 26.21% on generated takeover rows and 96.95% on legitimate rows. Original mean failed-auth counts were 2.29 and 0.15, and original location-change rates were 23.65% and 0.17%. These differences partly reflect construction of the generator. The raw cohort fingerprint is `1318383a1147acf23c29b199c7ffbca3f784c398bdba08d95134ec71832770ec`.

## 3. Leakage and prediction-time feature contract

The generator explicitly conditions some identity and location telemetry on the injected fraud type. The independent research replay replaces reported verification and failed-authentication counts with fixed-seed draws from distributions shared across fraud labels and conditioned only on observed country context. It omits the generated rapid-location flag and derived IP address because the source lacks an independent timestamped login stream and the synthetic IP duplicates the device encoding. These changes apply during research only. They preserve historical files and the live feature contract. Fraud type, fraud outcome, investigation results and raw IDs are outside the model matrix. Transaction IDs provide a fixed ordering within same-time buckets. Every event in a timestamp bucket gets features before that bucket updates history.

| Input or feature | Availability and source |
| --- | --- |
| `amount` | Current authorization request amount. |
| `hour`, `day_of_week`, `is_weekend`, `is_late_night` | Current timestamp in the wallet timezone live. Research corpus replay uses UTC because historical wallet timezones are absent. Designed stress cases use Cairo local time. |
| `time_since_prev_txn_min` | Time since the most recent preceding attempt. |
| `txns_last_10min`, `txns_last_1h`, `txns_last_24h` | Counts of preceding attempts in bounded windows. |
| `user_avg_amount`, `amount_over_user_avg`, `amount_zscore` | Previously admitted spending history and current amount, with an explicit cold start when history is absent. |
| `is_new_device`, `is_new_country`, `is_channel_switch`, `is_unusual_hour` | Current context compared to preceding admitted profile values. |
| `is_new_recipient`, `is_new_overseas_recipient`, `is_recent_recipient` | Current beneficiary metadata and preceding known recipients. Synthetic availability and recipient distribution still vary by fraud type. |
| `is_new_ip`, `recent_location_change` | Network novelty and recorded login context live. Neutral in cohort replay. Included in designed robustness fixtures where specified. |
| `recent_small_purchase` | Whether a preceding small card attempt occurred in the trailing window. |
| `failed_auth_15m`, plus rule-only `session_verified` | Recorded gateway identity context live, with linked failures suppressed on verified sessions. Label-blind country-conditioned telemetry in research replay. |

Replay uses one fixed, label-blind rule gate to approximate accepted history for every benchmark. Live state depends on the model decision and recorded session, so the cohort is a controlled fixed-history comparison. It does not measure long-run feedback under either deployed policy. Generated amount, timing, geography and beneficiary patterns remain synthetic shortcuts. Automated tests demonstrate prefix invariance, label and original-context invariance, same-timestamp isolation, split integrity and parity between offline rule actions and live policy.

## 4. Protocol and overfitting diagnostics

The first two forward folds fit against earlier timestamps and use the next period for selection. About one eighth of customers were reserved by stable ID hash and excluded from fit, calibration and tuning. No timestamp bucket crosses a split boundary. Fit uses 57,630 rows and 1,220 frauds. Calibration uses the next 7,451 rows and 100 frauds. Policy validation uses the following 8,376 rows and 196 frauds. The subsequent periods and held-out customer group are diagnostics.

| Development window | Rows | Fraud | Reference XGB AP | Optimized XGB AP | Optimized Isolation AP |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fit | 57,630 | 1,220 | .9855 | .9982 | .8754 |
| Calibration | 7,451 | 100 | .9664 | .9901 | .8234 |
| Policy validation | 8,376 | 196 | .9915 | .9973 | .9155 |
| Out-of-time 1 | 6,457 | 105 | .9858 | .9921 | .8537 |
| Out-of-time 2 | 6,441 | 101 | .9782 | .9864 | .8684 |
| Out-of-time 3 | 6,461 | 159 | .9782 | .9934 | .7822 |
| Reserved customers | 2,843 | 117 | .9897 | .9952 | .9384 |

Reserved test customers had zero overlap with fit customers. Their earlier events warm their profiles. Optimized XGBoost's AP gap on fit versus policy validation was .00086, but its gap versus the second out-of-time window was .01179. On first 25%, 50% and 100% chronological fit slices, its validation AP was .9773, .9927 and .9973 on the fixed 8,376 policy-validation rows. Isolation Forest's corresponding AP was .9265, .9198 and .9155, showing that more fit data did not improve this measure on that window. Across seeds 17, 42 and 71 with fixed hyperparameters and data, XGBoost AP ranged .99735–.99776 and Isolation Forest AP ranged .90298–.91705.

The historical model card records AP .99227 for a 50,295-row holdout. Replaying the currently available CSV and feature builder yielded .99397 on 150,884 historical fit rows (2,537 frauds), .98507 on 50,295 historical validation rows (955 frauds), and .98340 on 50,295 late rows (982 frauds). Isolation Forest raw AP was .76097, .78362 and .72653 on those splits. This older tape was already available during development and the exact historical build lineage was unavailable. The two historical holdout measurements are separately labeled.

## 5. Optimization and frozen evaluation

Six XGBoost configurations varied depth, minimum child weight, learning rate, round cap, row/feature subsampling, gamma, L1/L2 penalties and positive class-weight factor. Early stopping used 25 rounds of patience in each forward fold, preserving only the best trees. Mean fold AP by trial was .991554, .992369, .992272, .987723, .990499 and .990901. The winning refit used depth 3, minimum child weight 5, learning rate .07, 257 rounds based on the 217/298 fold results, .90 row/column sampling, gamma 0, L1 .15, L2 5 and 0.4 times the class ratio. Search differences among the leading trials were small. A larger search could overfit the limited temporal folds. [XGBoost prediction and early-stop API](https://xgboost.readthedocs.io/en/stable/python/python_api.html).

Four Isolation Forest settings varied tree count, samples, features and contamination. The mean forward AP was .7971 (100 trees, 256 samples, all features, automatic contamination), .7971 (same trees with contamination .02), .8576 (160 trees, 512 samples, 80% features, automatic), and .8555 (200 trees, 1,024 samples, all features, .015). The first two have the same raw ranking because the contamination setting changes the decision offset. Ranking uses raw anomaly scores. Percentile normalization is fitted on legitimate development-fit rows for the hybrid only. [Isolation Forest scoring API](https://scikit-learn.org/1.6/modules/generated/sklearn.ensemble.IsolationForest.html).

The frozen record covers the fitted estimators, source hashes, development report, reference version and decision settings. The CLI records an exclusive marker before generating the independent cohort. No final labels or final scores were used for selection. This is a different seed, calendar and customer population from the development cohort, generated using the same family of transaction templates. The final generator emitted 46,307 rows (seed 93289). The first 7,167 rows provide a 14-day profile warm-up. The **39,140 evaluated rows** span 15 January to 2 May 2026, with **706 frauds**, **38,434 legitimate transactions**, and **1,100 customers**. Raw cohort SHA-256 is `a4509bdff1a74b5df0a668a8aad07b441b04a2652f774526423b7e2e1c8bff6f`.

## 6. Independent benchmark and decision trade-offs

Every row below uses the same 39,140 independent evaluation transactions. AP is scikit-learn average precision. The serving policy uses its original .455 block threshold. Comparative decision thresholds were set using the 8,376-row policy window, minimizing an $8 charge per false block plus missed fraud amount under a 0.5% legitimate-block constraint where feasible. Holds enter alert volume and count as unresolved for the block-loss proxy. This proxy excludes recoveries, investigation costs and real customer loss. [Average precision definition](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.average_precision_score.html).

| Model or policy | AP | ROC-AUC | Precision | Block recall | FPR | F1 | F2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Constant prevalence | .0180 | .5000 | — | 0.00% | 0.000% | .000 | .000 |
| Rules | .5259 | .8949 | 73.33% | 29.60% | 0.198% | .422 | .336 |
| Logistic regression | .9379 | .9983 | 81.43% | 88.81% | 0.372% | .850 | .872 |
| Random forest | .9960 | .9999 | 83.20% | 99.58% | 0.369% | .907 | .958 |
| Histogram gradient boosting | .9964 | .9999 | 87.99% | 99.58% | 0.250% | .934 | .970 |
| Bundled XGBoost alone | .9828 | .9997 | 79.56% | 98.16% | 0.463% | .879 | .938 |
| Optimized XGBoost alone | .9964 | .9999 | 86.59% | 99.72% | 0.284% | .927 | .968 |
| Bundled Isolation Forest | .8095 | .9929 | 68.54% | 81.16% | 0.684% | .743 | .783 |
| Optimized Isolation Forest | .8426 | .9940 | 72.44% | 81.16% | 0.567% | .766 | .793 |
| Bundled hybrid | .9643 | .9985 | 93.15% | 88.67% | 0.120% | .909 | .895 |
| Optimized hybrid | .9907 | .9998 | 93.15% | 98.16% | 0.133% | .956 | .971 |
| Optimized XGBoost + rules | .9929 | .9999 | 94.67% | 98.16% | 0.101% | .964 | .974 |

The separate logistic, random forest and histogram-gradient baselines use the same fit and calibration windows. Logistic scaling is fitted on training rows. Random forest uses 130 trees, depth 12 and minimum leaf size 8. Histogram gradient boosting uses 150 iterations and 15 maximum leaves. LightGBM and CatBoost were outside the bounded comparison. The tested histogram-gradient baseline already covers a second boosting family and nearly matches optimized XGBoost at this precision.

| Policy | Threshold | TP / FP / FN / TN | FNR | Fraud amount blocked | Alerts per 1,000 | Cost proxy |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| Bundled hybrid | .455 | 626 / 46 / 80 / 38,388 | 11.33% | 78.91% | 18.68 | $134,689.28 |
| Optimized hybrid | .495 | 693 / 51 / 13 / 38,383 | 1.84% | 99.40% | 20.82 | $4,199.42 |
| Optimized XGBoost + rules | .480 | 693 / 39 / 13 / 38,395 | 1.84% | 99.26% | 20.24 | $5,007.84 |

On policy validation, block recall and FPR were 90.82% / .086% at .455, 96.43% / .122% at .495, and 95.41% / .049% at .480, respectively. On the independent ranking curves, precision at 80% recall and recall at a 0.5% FPR were 98.45% / 94.90% for the bundled hybrid and 98.89% / 99.29% for the optimized hybrid. These describe empirical curves. The live-style decisions in the table use the frozen thresholds. Calibration improved candidate Brier score from .002335 to .000991 and original XGBoost from .002352 to .002241. The complete confusion, calibration and threshold evidence for all twelve score families is in the machine-readable artifacts.

Isolation Forest improved anomaly ranking over the original forest. The fixed optimized hybrid and XGBoost-plus-rules scored identical block recall. Dropping the anomaly component reduced false blocks from 51 to 39 but classified a more costly set of missed examples and weakened the stress outcomes for one cohort. XGBoost alone had higher recall with 109 false blocks. The trade-off supports keeping Isolation Forest in the serving demonstration while collecting better evidence for its incremental value. The ablation weights were predeclared as 75% supervised and 25% rules.

## 7. Statistical uncertainty and shift

The paired 95% percentile intervals use 200 bootstrap draws over the 1,100 independent evaluation customers. Each resampled customer contributes all of their transactions, and both policies use the same draw. The estimated optimized-minus-reference AP interval was **+.0152 to +.0435**. Recall difference was **+6.21 to +13.74 percentage points**. FPR difference was **−.052 to +.063 percentage points**. The interval for change in proxy cost per 1,000 was **−$5,452 to −$1,976**. These sample intervals are conditional on the generator, replay and observed cohort. They do not account for all temporal shocks, generator uncertainty or transfer to real fraud.

| Final month | Rows / fraud | Bundled recall | Optimized recall |
| --- | --- | ---: | ---: |
| January | 8,697 / 144 | 87.50% | 97.92% |
| February | 14,549 / 271 | 88.19% | 98.89% |
| March | 15,878 / 275 | 93.82% | 98.55% |
| April | 15 / 15 | 20.00% | 86.67% |
| May | 1 / 1 | 0.00% | 0.00% |

The April and May rows are fraud-only artifacts of the generator's episode tail. FPR and general population performance cannot be inferred there. The offline diagnostic uses validation-decile PSI with smoothing. Compared with the policy window, PSI was .0619 for optimized probability and .00222 for bundled probability. PSI was .00301 for amount and .00399 for the amount/history ratio. Some discrete-variable bins collapse and have limited resolution. Monthly Brier and distribution summaries are available in the evidence. Live drift thresholds, calibration monitoring against mature labels and staleness alarms remain unvalidated. Candidate training date and data versions are recorded in the frozen study. No live monitoring service was added.

## 8. Designed stress suite

The suite has eight isolated, synthetic scenario groups with 75 transactions each. It applies fixed seeded jitter and serves as a stress test without a representative class prevalence. The score policies are frozen and evaluated read-only.

| Scenario | Label | Bundled blocks / holds | Optimized blocks / holds | XGB + rules blocks / holds |
| --- | --- | --- | --- | --- |
| Unfamiliar replacement device | Legitimate | 0 / 0 | 0 / 0 | 0 / 0 |
| Scheduled high-value payment | Legitimate | 0 / 0 | 0 / 0 | 0 / 0 |
| Repeated small purchases | Legitimate | 49 / 4 | 75 / 0 | 75 / 0 |
| Long-term spend shift | Legitimate | 0 / 0 | 0 / 0 | 0 / 0 |
| Familiar session purchase | Unauthorized | 0 / 0 | 0 / 0 | 0 / 0 |
| Gradual spend shift | Unauthorized | 0 / 0 | 0 / 0 | 0 / 0 |
| Combined moderate signals | Unauthorized | 75 / 0 | 75 / 0 | 75 / 0 |
| Repeated ordinary amount | Unauthorized | 75 / 0 | 75 / 0 | 10 / 33 |

The spending-shift pair intentionally shares the same observable features. An outcome distinction requires a signal outside those features. Across the 300 unauthorized cases, both hybrids blocked 150. Across the 300 legitimate cases, the bundled policy falsely blocked 49 and the candidate falsely blocked 75. This stress regression is a reason to keep the research bundle out of the serving path.

## 9. Explainability, resource use and bundle integrity

On 400 evenly spaced independent evaluation rows, TreeSHAP shapes were 400×23 and 400×24, each including the base margin. Maximum reconstruction errors were 0.00001049 and 0.00000668. Base values were constant, .48747 and −.88940. Repeated scoring of the same example returned identical amounts, scores and explanation details. Both sets had finite contributions in the feature order specified by their manifests. Amount and elapsed time ranked first and second in both by mean absolute contribution. The candidate also used device novelty and spending ratio heavily. The learned importance of amount remains consistent with a shortcut risk because simulated fraud values differ markedly from legitimate values.

| Bundle | Warm one-row p50 / p95 with explanations | Python-traced peak for one score | Two serialized model files |
| --- | ---: | ---: | ---: |
| Bundled | 24.21 / 34.72 ms | 22,309 bytes | 4,194,285 bytes |
| Optimized | 14.11 / 22.19 ms | 22,189 bytes | 3,127,052 bytes |

Each timing uses 60 sequential rows on the Windows development host, with warmed models and the full inference and SHAP function. It excludes HTTP, ledger access and UI. Tracemalloc measures Python allocations and excludes native model allocations. Serialized bytes give an artifact footprint. These figures do not establish a throughput or memory SLA.

The original XGBoost and Isolation Forest hashes are `06175f9bcad7580329fce5373774838b81b947c9e7b86643a8923cbc64c723ea` and `d02ca308077139c5521f1307203ea344f5ff6f1e361d00e1f743855f25c636e1`. The new research version is `036592913ee4`. Its XGBoost hash is `18c30bb4e0fcf29983af9bc0f89debfa8d5bef778dadc0cc3ad8a9c849792ee4` and its Isolation Forest hash is `d4241064bb6cb5759b6fa253f5766746290e4c390d9d8cb0c47ae3e704ffa5e4`. The manifest records every artifact hash. Model directories and scoring settings for the three existing bundles were preserved.

## 10. Defensive validation and regression

| Configuration | Baseline | Final |
| --- | ---: | ---: |
| Bundled reference | 65 passed | 71 passed in 35.10 s |
| Existing full candidate | 65 passed | 71 passed in 17.12 s |
| Existing CI-sized candidate | 65 passed | 71 passed in 15.21 s |
| Existing configurations total | 195 passed | **213 passed, 0 failed** |
| New research candidate, separate run | — | **71 passed, 0 failed** |

The suite covered wallet ownership, authorization and idempotency, holds, declines, outbox and recovery, strict credential handling, inference faults and read-only analysis. New checks generated 60 valid cent amounts, 60 corresponding sub-cent amounts and five invalid boundaries. A four-worker local test allowed one session registration, rejected duplicates, preserved revocation on repeated registration, and kept the same session identifier independent in another wallet. These are bounded defensive checks.

Docker Engine 29.1.3 rebuilt the reduced serving image, reached health, and ran the bundled Omar workflow. The incident began at $1,900 after the seeded history. The $5 purchase was held, the $1,200 transfer was declined, the overseas session stayed frozen, and the legitimate $3 morning payment moved the balance to $1,897. An isolated restart switched from the research bundle back to reference version `3c63142a5991`, kept the previously staged wallet balance, and ran a second reference scenario. The original default ledger and model files were preserved.

Chromium and Firefox passed the browser workflows at 1440, 768 and 390 px, including analyst access, the wallet and both labs. Chromium also passed credential rotation and API interruption handling. A normal browser load showed Streamlit's loopback `/_stcore/stream` WebSocket and an `_streamlit_xsrf` cookie marked SameSite=Lax with Secure and HttpOnly unset on local HTTP. Configured CORS and XSRF checks were enabled. Wallet credentials are independent of the XSRF cookie. Wallet tokens remain opaque and hashed at rest, with no expiry or rotation endpoint. Session revocation denies new payments. The local demo keeps that contract. Public deployment would require TLS, an authenticated token lifecycle and a transport review.

| Check | Current result |
| --- | --- |
| Semgrep | 58 application and configuration targets, 192 applicable Community rules, zero findings. |
| Gitleaks | Redacted working-tree run, zero findings. Project Git history was unavailable in this checkout. |
| Trivy 0.76.2 | Rebuilt Debian 13.7 image, 218 advisory rows with 43 High, 102 Medium, 66 Low, seven Unknown and zero Critical. The 18 November 2026 19:07 UTC advisory snapshot lists no fixed version in this release. The configured Debian repositories offered no package upgrades for the already-hardened image. Python, image config and secret scans reported zero findings. |
| OWASP ZAP passive | Bounded packaged baseline on an isolated internal Docker network. 62 checks passed and zero alerts were reported in that baseline. |
| CI | Workflow YAML and a local 8,103-row training smoke passed. Hosted GitHub Actions did not run because this local workspace lacks Git metadata and a configured checkout target. |

Active attack scanning, adversarial WebSocket testing and production token rotation were outside the executed verification. Previous authenticated passive findings on inline documentation styles remain tracked. Full Debian component details and their limitations remain in the earlier security evidence. [Security follow-up](hardening-verification.md).

## 11. Changed files, reproduction and promotion

| Files | Change |
| --- | --- |
| `src/research_data.py` | Causal and timestamp-batched offline replay, cohort provenance and designed stress cases. |
| `src/model_evaluation.py`, `src/validate_models.py` | Fixed-policy scoring, reproducible model search, separate development/final stages, uncertainty, drift, explainability, artifacts and figure. |
| `src/train.py`, `.gitignore` | Protect the bundled serving path from legacy training writes. Keep generated research data and local candidate artifacts out of source tracking by default. |
| `Dockerfile` | Allow-list the serving modules so offline research and training code stay out of the API image. |
| `tests/test_model_validation.py` | Defensive checks for leakage, timestamps, policy parity, non-overwrite, money schema and concurrent session lifecycle. |
| `docs/AI-MODEL-VALIDATION-AND-OPTIMIZATION-REPORT.md`, `docs/images/ai-model-quality.png`, `docs/ml-pipeline.md` | Findings, figures and reproducible run instructions. |

With the existing Python environment, select a fresh experiment directory and execute each stage once. The source and artifact checks require the same study code and trusted local bundles.

```powershell
$env:OMP_NUM_THREADS = '3'
$env:OPENBLAS_NUM_THREADS = '3'
.\.venv\Scripts\python.exe -m src.validate_models develop --output models/research/phase3-replication
.\.venv\Scripts\python.exe -m src.validate_models evaluate --output models/research/phase3-replication
```

The measured run used NumPy 1.26.4, pandas 2.2.3, scikit-learn 1.6.1, XGBoost 2.1.4, joblib 1.4.2 and Matplotlib 3.9.0. The fitted bundle and frozen comparator snapshot are separate. Replication with the same independent seed is a reproducibility check. Any further training or threshold changes require a new independent seed or dataset for the next promotion decision.

Keep the reference live and preserve its exact manifest. The candidate needs explicit promotion approval after a realistically mixed independent dataset, adequate rare-legitimate behavior, financial and explanation compatibility, and rehearsed rollback. A staging comparison can use a disposable ledger and a process-local `FRAUD_MODEL_DIR`. Returning that setting to the original path and restarting restores the prior model. The existing analyst lab can use a trusted local research candidate through `FRAUD_LAB_FULL_MODEL_DIR` for read-only comparison.
