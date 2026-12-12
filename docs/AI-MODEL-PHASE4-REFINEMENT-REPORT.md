# AI model Phase 4 refinement: external data and generalization

**Decision, 19 November 2026: keep the bundled model `3c63142a5991` serving. The Phase 4 candidate `8c5ee1a55585` stays experimental.** External data improved one important weakness. On held-out Handbook customers in a later time window, the candidate blocked 42 of 206 in-contract frauds with **zero** false blocks, against 5/9 for the serving model and 9/65 for Phase 3. It also had the fewest synthetic false blocks of the three bundles. But it lost 75 of 75 blocks in one unauthorized stress scenario, recalled less than the Phase 3 candidate on both independent synthetic cohorts, and doubled to quadrupled the review holds. It did not fix the legitimate repeated-small-payment false blocks.

Machine-readable evidence (not separate reports): [development](../models/research/phase4-20261119/study/development.json) · [frozen lock](../models/research/phase4-20261119/study/frozen.json) · [final evaluation](../models/research/phase4-20261119/study/evaluation.json) · [ULB benchmark](../models/research/phase4-20261119/ulb-benchmark.json) · [superseded development run](../models/research/phase4-20261119/study-v1-superseded/development.json) · [candidate manifest](../models/research/phase4-20261119/study/candidate/artifact_hashes.json)

## 1. Starting state and Phase 3 baseline

Phase 3 ([report](AI-MODEL-VALIDATION-AND-OPTIMIZATION-REPORT.md)) left a bundled hybrid. It weights calibrated XGBoost .55, normalized Isolation Forest .25 and rules .20, and blocks at .455 over 22 features. Phase 3 also froze a research candidate `036592913ee4`: 23 features, blocking at .495. On the 39,140-row independent synthetic cohort, the candidate blocked 693 of 706 frauds with 51 false blocks; the bundle blocked 626 with 46. Both were trained and tested only on the project's own generator. Phase 3 listed six weaknesses, and Phase 4 targets them:

1. Legitimate repeated small payments were blocked: 49/75 by the bundle, 75/75 by Phase 3.
2. Fraud within a familiar, trusted session was missed (0/75).
3. A gradual spending shift was missed (0/75).
4. The models depended on generator-specific fraud shortcuts.
5. Calibration and thresholds might be unstable under distribution shift.
6. Generalization to unfamiliar customers and distributions was unknown.

## 2. External dataset research (verified sources)

Kaggle's public metadata API answered without authentication, and licenses below come from it. Every Kaggle download endpoint redirected to sign-in, and no Kaggle credentials exist in this environment. **Nothing was downloaded from Kaggle, and no Kaggle mirror was used.**

| Dataset | Publisher / provenance | Nature | Access verified here | License (as published) | Size / labels |
| --- | --- | --- | --- | --- | --- |
| [IEEE-CIS Fraud Detection](https://www.kaggle.com/competitions/ieee-fraud-detection/data) | Vesta Corp. via IEEE-CIS Kaggle competition | Real, anonymized card-not-present transactions plus identity tables | Competition data needs a Kaggle login and acceptance of the competition rules. The rules page could not be retrieved without a browser session. | Competition rules (use limited to rule terms; not reviewed) | Publisher-reported around 590k labelled train transactions. Not verified here. |
| [ULB Credit Card Fraud](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud), mirrored as [OpenML 1597](https://www.openml.org/d/1597) | Dal Pozzolo, Caelen, Bontempi (ULB MLG / Worldline) | Real European card transactions, September 2013, PCA-transformed | **Downloaded from OpenML**. MD5 `178bcf9b…add` matches OpenML. | Kaggle: Open Database License, contents DbCL. OpenML: "Public". | 284,807 rows, 492 fraud (0.1727%), 48 h |
| [PaySim](https://www.kaggle.com/datasets/ealaxi/paysim1) | Lopez-Rojas et al.; simulator calibrated on one African mobile-money operator | Synthetic mobile money | Kaggle login required | CC BY-SA 4.0 | 493.5 MB; about 6.36M rows (secondary sources) |
| [Fraud Detection Handbook data](https://github.com/Fraud-Detection-Handbook/simulated-data-raw) ([generator docs](https://fraud-detection-handbook.github.io/fraud-detection-handbook/Chapter_3_GettingStarted/SimulatedDataset.html)) | Le Borgne, Siblini, Lebichot, Bontempi (ULB MLG) | Simulated, chronological card payments with customer and terminal IDs | **Downloaded from the official GitHub repository** | The raw-data repo states no license. The handbook states GPL-3.0 for code and CC BY-SA 4.0 for prose. | 1,754,155 rows, 14,681 fraud (0.837%), 183 days |
| [Bank Account Fraud (Feedzai)](https://github.com/feedzai/bank-account-fraud), [Kaggle](https://www.kaggle.com/datasets/sgpjesus/bank-account-fraud-dataset-neurips-2022) | Feedzai, NeurIPS 2022 | Privacy-preserving synthetic account-opening applications | Kaggle login required | CC BY-NC-SA 4.0 (data); code Apache-2.0, commercial use by contact | 1.36 GB, six variants |
| [Sparkov card transactions](https://www.kaggle.com/datasets/kartik2112/fraud-detection) (alternative found) | Generated with the Sparkov tool by B. Harris | Synthetic card transactions with card holder, merchant, category, time and location | Kaggle login required | CC0 | 501.6 MB |
| [Amazon Fraud Dataset Benchmark](https://github.com/amazon-science/fraud-dataset-benchmark) (alternative found) | Amazon Science | Loader and benchmark over existing datasets, using the Kaggle API | Kaggle credentials required for most members | Per member dataset | — |

## 3. Suitability and licensing decisions

| Dataset | Decision | Reason |
| --- | --- | --- |
| Fraud Detection Handbook | **Selected:** supervised augmentation (part of it), external validation, out-of-distribution test | Directly downloadable from its publisher. Chronological and customer-level, with amount and time behaviour that maps exactly onto 13 of the 23 contract inputs. Its fraud occurs without device, country or authentication signals, which matches weakness 2. Used locally for research only. Raw and processed copies are git-ignored and not redistributed, because the data repository carries no explicit license. |
| ULB credit card | **Selected:** separate benchmark only | Real data, permissively licensed and downloadable from OpenML. The V1–V28 PCA components have no meaning in wallet terms and there is no customer ID, so the data cannot enter the wallet feature contract. It tests the modelling method (XGBoost, Isolation Forest, calibration, threshold transfer) on real fraud. |
| IEEE-CIS | Rejected (access) | Needs an authenticated Kaggle account and acceptance of competition rules, neither available. It would be the best real-data test of repeated small card payments. |
| PaySim | Rejected (access and fit) | Kaggle authentication required. Most origin accounts appear only once, so per-customer history features cannot be built. Balance columns are known to leak the outcome, because fraudulent transfers are annulled. |
| BAF | Rejected (domain and license) | Account-opening applications are not payment authorizations. The non-commercial license also limits reuse in this project. |
| Sparkov | Not used (access); recommended next | CC0 and customer-level with merchant and location. Would need authorized Kaggle access. |

Quality checks performed on the downloaded data:

* **Handbook:** zero duplicate IDs and zero duplicate observations; labels and scenarios agree. 42 rows have a zero amount and were dropped as not authorizable. **No legitimate amount exceeds 219.98**, because scenario 1 labels every amount above 220 as fraud. 40,055 same-customer gaps are ten minutes or shorter, but no legitimate customer makes five or more attempts within ten minutes. 4,990 of the 5,000 customers transact.
* **ULB:** zero missing values; 1,081 exact duplicate rows (32 fraud rows sit in duplicate groups, none with conflicting labels); 1,825 zero amounts. Duplicates were removed, keeping the earliest copy. Rows with identical features were never allowed to cross partitions, which removed 63 more rows.

## 4. Data preparation and feature compatibility

`src/external_data.py` reads the 183 daily Handbook pickles with an **allow-listed unpickler**. A static scan of the files found eight container classes, and only those load. Any other reference aborts decoding, so a downloaded pickle cannot run code. The adapter writes customer, UTC timestamp and amount into the project's raw replay schema. Each customer gets one constant familiar device and country, the channel is `CARD_PRESENT` (terminal card payments), and there are no recipient, IP or location events. Terminal IDs are kept only as an unused merchant field. The unchanged Phase 3 `replay()` then rebuilds all 23 inputs causally. Velocity, elapsed time, hour, history averages, ratio and z-score are observed. Device, country, IP, recipient and location features take the same "familiar" values a trusted live session produces. Authentication telemetry uses the same label-blind domestic draws as the synthetic cohorts. **No missing identity signal was invented, and no PCA component was mapped onto a wallet feature.** The inference feature contract (`AUTH_FEATURE_ORDER`) is unchanged.

| Handbook partition (customer hash and date) | Rows | Fraud | Customers |
| --- | ---: | ---: | ---: |
| Fit, 1 Apr–30 Jun 2018, development customers | 655,867 | 1,592 (scenario 3 only) | 3,757 |
| Calibration, July 2018 | 222,810 | 601 | 3,734 |
| Policy validation, 1–20 Aug 2018 | 143,984 | 367 | 3,716 |
| **Final test, 21 Aug–30 Sep 2018, held-out customers only** | 96,238 | 798 (scenario 1: 50, scenario 2: 542, scenario 3: 206) | 1,223 |

About a quarter of customers (by SHA-256 of the customer ID) are held out. Their events before 21 August only warm their profiles. Fit customers and test customers do not overlap (0). **Scenario 1** (amount above 220) is a deterministic labelling artifact. Learning it would teach "high amount means fraud" and hurt legitimate high-value payments. **Scenario 2** (every payment at a compromised terminal) cannot be learned without a terminal feature, which the contract lacks. Neither is used as a training target. Both are kept in the test set and reported.

## 5. Training and optimization changes

`src/phase4_study.py` reuses the Phase 3 winning hyperparameters without a new search: XGBoost depth 3, 257 rounds, learning rate .07, with class weighting .4 times the weighted class ratio; Isolation Forest 160 trees, 512 samples. It also keeps the Platt calibration and the hybrid blend. Three things change:

* Synthetic-development fit rows and Handbook fit rows are combined. A domain weight α scales the total Handbook weight relative to the synthetic weight.
* Calibration is fitted with domain-balanced weights.
* The block threshold is chosen jointly over both validation domains.

The selection had two development iterations, and both happened **before any final data was generated**:

* **v1 (superseded):** α was chosen by mean validation AP, which picked α = 1. The threshold had to stay within a 0.5% false-block budget in each domain, which picked .45. Synthetic validation false blocks rose to 35, against 7 for the serving model and 10 for Phase 3. An ablation showed the cause was the mixed-domain anomaly normalization combined with the low threshold. The v1 record is kept unchanged.
* **v2 (frozen):** the rule became a stated non-regression requirement. **In each validation domain the candidate's false-block rate may not exceed the lowest rate of the existing bundles**: .0856% synthetic and .0028% Handbook. The 0.5% budget still applies. Six combinations were scored: α ∈ {.25, .5, 1} × an Isolation Forest fitted on mixed or synthetic-only legitimate rows. Among the feasible ones, the lowest mean per-1,000 proxy cost won: **α = .5, synthetic-only forest, threshold .71** (mean $442 per 1,000). The other five ranged from $819 to $1,126.

| Development window | Serving model TP / FP | Phase 3 TP / FP | Phase 4 TP / FP |
| --- | --- | --- | --- |
| Synthetic policy validation (196 fraud) | 178 / 7 | 189 / 10 | 181 / 7 |
| Synthetic out-of-time (365 fraud) | 319 / 25 | 346 / 22 | 320 / 17 |
| Synthetic reserved customers (117 fraud) | 104 / 6 | 115 / 5 | 109 / 2 |
| Handbook validation, all scenarios (1,265 fraud) | 2 / 4 | 12 / 111 | 56 / 0 |

Across seeds 17, 42 and 71, XGBoost validation AP ranged .9889–.9900 (synthetic) and .8186–.8217 (Handbook).

## 6. False-positive results

| Independent set | Serving model false blocks | Phase 3 | Phase 4 |
| --- | ---: | ---: | ---: |
| New synthetic cohort (38,321 legitimate) | 28 | 37 | **21** |
| Phase 3 synthetic cohort (38,434 legitimate) | 46 | 51 | **14** |
| Handbook held-out customers (95,440 legitimate) | 9 | 65 | **0** |
| Stress: legitimate repeated small (75) | 49 | 75 | 75 |
| Stress: other legitimate scenarios (225) | 0 | 0 | 0 |

The higher threshold moves suspicious cases into review rather than blocking them. Legitimate and fraudulent holds rose to 188, against 47 (serving) and 55 (Phase 3), on the new synthetic cohort. That is 21.6 alerts per 1,000, against 17.9 and 19.7. Holds are friction and analyst work, not free.

**Weakness 1 is not fixed.** None of the accessible external data contains legitimate bursts of five or more payments in ten minutes, so no model trained here could learn that such bursts are legitimate. The candidate still blocks 75 of 75. The study made no stress-specific changes.

## 7. Fraud-recall results

| Independent set | Serving recall | Phase 3 recall | Phase 4 recall |
| --- | ---: | ---: | ---: |
| New synthetic cohort (708 fraud) | 88.14% | **95.76%** | 89.69% |
| Phase 3 synthetic cohort (706 fraud) | 88.67% | **98.16%** | 92.92% |
| Handbook test, in-contract (206 fraud, all scenario 3) | 2.43% | 4.37% | **20.39%** (another 59 held) |
| Handbook test, all scenarios (798 fraud) | 0.63% | 1.13% | **5.26%** |
| Stress, unauthorized (300) | 50.0% | 50.0% | **25.0%** |

The Handbook gain addresses weakness 2. The candidate detects inflated spending by a familiar customer, on a familiar device, in a verified session, at five times the usual amount. The existing models almost entirely missed this. **Scenarios 1 and 2 were blocked by no model (0/50, 0/542).** Weakness 3 (the gradual shift stress pair) remains 0/75 for every model, as designed, because the shift is observationally identical to its legitimate twin.

## 8. Independent evaluation

Before scoring, the frozen state, development record and every source hash were verified. An exclusive `FINAL_EVALUATION_STARTED` marker was then written, and the final data was scored once. The new synthetic cohort uses seed 731177 and starts on 1 September 2026; Phase 3 never saw it. It has 46,289 generated rows (SHA-256 `34361fb5…a79051`). After a 14-day warm-up, it gives 39,029 evaluated rows, 708 frauds and 1,100 customers.

| Set and model | AP | ROC-AUC | Precision | Recall | FPR | F1 | F2 | TP / FP / FN | Fraud amount blocked | Cost proxy |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| New synthetic, serving model | .9708 | .9976 | 95.71% | 88.14% | .073% | .918 | .896 | 624 / 28 / 84 | 83.8% | $108,835 |
| New synthetic, Phase 3 | **.9809** | .9986 | 94.83% | **95.76%** | .097% | **.953** | **.956** | 678 / 37 / 30 | **98.4%** | **$10,800** |
| New synthetic, Phase 4 | .9777 | .9986 | **96.80%** | 89.69% | **.055%** | .931 | .910 | 635 / 21 / 73 | 91.7% | $56,095 |
| Phase 3 cohort, serving model | .9643 | .9985 | 93.15% | 88.67% | .120% | .909 | .895 | 626 / 46 / 80 | 78.9% | $134,689 |
| Phase 3 cohort, Phase 3 | .9907 | .9998 | 93.15% | **98.16%** | .133% | **.956** | **.971** | 693 / 51 / 13 | **99.4%** | **$4,199** |
| Phase 3 cohort, Phase 4 | .9907 | .9998 | **97.91%** | 92.92% | **.036%** | .953 | .939 | 656 / 14 / 50 | 93.5% | $41,585 |
| Handbook in-contract, serving model | .1249 | .8722 | 35.71% | 2.43% | .009% | .045 | .030 | 5 / 9 / 201 | 10.1% | $61,143 |
| Handbook in-contract, Phase 3 | .0735 | .8638 | 12.16% | 4.37% | .068% | .064 | .050 | 9 / 65 / 197 | 13.7% | $59,141 |
| Handbook in-contract, Phase 4 | **.6468** | **.9174** | **100%** | **20.39%** | **0%** | **.339** | **.242** | 42 / 0 / 164 | **44.6%** | **$37,629** |

The Phase 3 cohort counts as a secondary test: the Phase 4 candidate never saw it, but Phase 3 used it for its own decision. The cost proxy is $8 per false block plus the amount of fraud not blocked. It ignores recoveries, review cost and customer impact.

Paired customer-cluster bootstrap, 200 draws, 95% intervals for Phase 4 minus comparator:

| Set | vs. serving: recall | vs. serving: FPR | vs. Phase 3: recall | vs. Phase 3: FPR | vs. Phase 3: cost per 1,000 |
| --- | --- | --- | --- | --- | --- |
| New synthetic | −1.2 to +4.2 pp | −.050 to +.013 pp | **−8.9 to −4.0 pp** | −.071 to −.016 pp | **+$619 to +$1,837** |
| Handbook in-contract | +9.1 to +26.0 pp | −.015 to −.004 pp | +8.6 to +22.9 pp | −.092 to −.048 pp | −$393 to −$88 |

Against Phase 3 on synthetic data the trade is significant: fewer false blocks, lower recall and higher cost. Against the serving model on the new synthetic cohort, the recall and false-block differences are not significant, but the cost interval (−$2,891 to −$199 per 1,000) favours Phase 4.

## 9. Generalization and distribution shift

* **Zero-shot transfer of the existing models.** On held-out Handbook customers, Phase 3's XGBoost had probability AP .0325, and the serving model's had .0871. Both fall below what a ranking with ROC-AUC near .86 suggests. Phase 3's 65 false blocks show that its synthetic shortcuts misfire on another population, and its higher synthetic AP did not carry over. This is weakness 4, now measured.
* **With external data.** Phase 4 XGBoost reached probability AP .8020 on unseen Handbook customers in a later window, while keeping synthetic AP at .9851 (Phase 3: .9926). The external domain improved by a large margin; the original domain lost a little.
* **Real-data methodology check (ULB).** The fit window covers 0–33.4 h and the test window 40.3–48.0 h. The same XGBoost configuration had test AP .784 against validation AP .839, which shows a time-shift drop even within two days. See §12.
* **Not tested.** Real wallet traffic, real authentication telemetry, other currencies, merchant mixes and feedback effects of the decisions themselves.

## 10. Calibration and decision thresholds

| XGBoost probability | New synthetic Brier / ECE | Handbook in-contract Brier / ECE |
| --- | --- | --- |
| Serving model | .00229 / .00252 | .00209 / .00177 |
| Phase 3 | **.00114 / .00022** | .00254 / .00137 |
| Phase 4 | .00188 / .00123 | **.00098 / .00070** |

ECE uses ten equal-frequency bins. Calibration improves where training data exists and does not transfer to other domains automatically. For a deployment, Platt calibration should be refitted on mature labels from that population.

Threshold sensitivity of the frozen Phase 4 hybrid is shown below. It is descriptive only: the thresholds were not tuned on these labels.

| Threshold | .45 | .55 | .65 | .71 (frozen) / .70 | .80 |
| --- | --- | --- | --- | --- | --- |
| New synthetic recall / FPR | 96.3% / .308% | 95.3% / .167% | 92.1% / .084% | 90.7% / .060% (at .70) | 58.6% / .008% |
| Handbook in-contract recall / FPR | 49.0% / .005% | 34.5% / .002% | 25.2% / 0% | 21.8% / 0% (at .70) | 9.2% / 0% |

The strict false-positive ceiling caused most of the lost recall. At .45, the same model would beat Phase 3 on recall in both domains, at roughly three times the serving model's synthetic false blocks. Whoever approves a deployment has to choose this trade-off by policy, using labels from the target population. It cannot be taken from these synthetic curves.

## 11. Stress suite (designed, synthetic, frozen policies, not tuned)

| Scenario | Label | Serving blocks / holds | Phase 3 | Phase 4 |
| --- | --- | --- | --- | --- |
| Unfamiliar replacement device | Legitimate | 0 / 0 | 0 / 0 | 0 / 0 |
| Scheduled high-value payment | Legitimate | 0 / 0 | 0 / 0 | 0 / 0 |
| Repeated small purchases | Legitimate | 49 / 4 | 75 / 0 | 75 / 0 |
| Long-term spend shift | Legitimate | 0 / 0 | 0 / 0 | 0 / 0 |
| Familiar session purchase | Unauthorized | 0 / 0 | 0 / 0 | 0 / 0 |
| Gradual spend shift | Unauthorized | 0 / 0 | 0 / 0 | 0 / 0 |
| Combined moderate signals | Unauthorized | 75 / 0 | 75 / 0 | 75 / 0 |
| **Repeated ordinary amount** | Unauthorized | 75 / 0 | 75 / 0 | **0 / 0 (regression)** |

The higher threshold drops the "repeated ordinary amount to a new beneficiary" cases below the block line, and they are not held either. **This security regression alone rules out promotion.**

## 12. Benchmark comparison on real data (ULB, separate feature space)

The model families and the threshold method are the same, but the features are ULB's own: V1–V28, Amount and hour of day. The partitions are chronological: fit 170,235 rows (342 fraud), calibration 28,360 (24), validation 28,370 (33) and test 56,698 (74). Thresholds were chosen on validation only.

| Model | Test AP | ROC-AUC | Precision | Recall | FPR | TP / FP / FN | Brier | Precision at 80% recall |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| XGBoost (seed 42) | .7846 | .9779 | 92.86% | 70.27% | .007% | 52 / 4 / 22 | .00042 | 36.4% |
| XGBoost seeds 17 / 71 (AP) | .7882 / .7831 | .9790 / .9762 | — | 66.2% / 70.3% | — | 49 / 3 / 25 and 52 / 4 / 22 | .00042 / .00043 | — |
| Logistic regression | .7463 | **.9834** | 97.96% | 64.86% | .002% | 48 / 1 / 26 | .00045 | 50.9% |
| Isolation Forest | .0423 | .9601 | 0% | 0% | .002% | 0 / 1 / 74 | — | 2.9% |
| XGBoost + Isolation Forest (.55/.25, rescaled) | .7669 | .9693 | 88.33% | 71.62% | .012% | 53 / 7 / 21 | — | 4.5% |

The real-data findings support three Phase 3 suspicions:

* **ROC-AUC does not predict false-positive cost.** Isolation Forest has ROC-AUC .960 but AP .042, and at its chosen threshold it catches nothing.
* **Adding the anomaly score lowered AP** from .785 to .767 and raised false blocks from 4 to 7 for one extra catch.
* **Logistic regression ranks best by ROC-AUC but worst by AP** among the supervised models.

The incremental value of the Isolation Forest component remains unproven, both here and in Phase 3.

## 13. Regression and security testing

| Model bundle (`FRAUD_MODEL_DIR`) | Result |
| --- | --- |
| Bundled serving model `3c63142a5991` | 76 passed |
| Existing full candidate | 76 passed |
| Existing CI-sized candidate | 76 passed |
| Phase 3 research candidate `036592913ee4` | 76 passed |
| Phase 4 research candidate `8c5ee1a55585` | 76 passed |
| **Total** | **380 passed, 0 failed** |

The baseline before Phase 4 was 71 passed. Five tests were added:

* the external pickle loader cannot resolve arbitrary callables;
* the Handbook adapter's features do not depend on labels and it invents no identity signal;
* Handbook partitions are disjoint by customer and time;
* the joint threshold respects the per-domain ceiling;
* exact-cent ledger reconciliation (§14).

TreeSHAP on 400 final rows reconstructs the margin with a maximum error of 5.7×10⁻⁶, and repeated scoring is deterministic. Warm one-row scoring with explanations took 10.7 ms at the median and 14.5 ms at p95 (60 rows, Windows development host). The serialized models total 3.08 MB. Docker, ZAP, Trivy and browser runs were not repeated: no serving code, dependency or image file changed, and the Dockerfile copies only serving modules, so the new research code is not in the image.

## 14. Financial integrity

Run under every bundle, the suite covers:

* the Omar workflow ($5 probe held, $1,200 transfer declined, balance $1,900, then $1,897 after the legitimate $3 payment);
* duplicate-debit and idempotency races;
* holds and declines, outbox recovery and money-schema boundaries;
* the new reconciliation test: 120 random gateway payments from $0.50 to $250.00, each replayed. After every step the balance equals the opening balance minus approved amounts, in exact Decimal cents. Replays never debit twice and the balance never goes negative.

The test passed for all five bundles. Model changes alter only which payments are approved; they did not affect ledger correctness.

## 15. Changed source files

| File | Change |
| --- | --- |
| `src/external_data.py` (new) | Source registry, allow-listed Handbook pickle loader, wallet-schema adapter, ULB ARFF loader with checksum, audits. |
| `src/phase4_study.py` (new) | `develop` / `evaluate` / `ulb` stages: domain-weighted fit, non-regression threshold selection, frozen lock and one-time marker, evaluation, bundle export. |
| `tests/test_external_data.py`, `tests/test_ledger_reconciliation.py` (new) | Defensive checks listed in §13 and §14. |
| `.gitignore` | Ignore `data/external/` (third-party data). |
| `docs/AI-MODEL-PHASE4-REFINEMENT-REPORT.md` (new) | This report. |

No change was made to `src/features.py`, `src/risk_engine.py`, the app, the Dockerfile, the Phase 3 study modules (their source lock still verifies) or any existing model or report. A checksum comparison of all 72 pre-existing files under `models/` and `docs/` found every one byte-identical after the work.

## 16. Model versions and artifact hashes

| Bundle | Version | XGBoost SHA-256 | Isolation Forest SHA-256 |
| --- | --- | --- | --- |
| Serving (unchanged) | `3c63142a5991` | `06175f9bcad7580329fce5373774838b81b947c9e7b86643a8923cbc64c723ea` | `d02ca308077139c5521f1307203ea344f5ff6f1e361d00e1f743855f25c636e1` |
| Phase 3 research (unchanged) | `036592913ee4` | `18c30bb4e0fcf29983af9bc0f89debfa8d5bef778dadc0cc3ad8a9c849792ee4` | `d4241064bb6cb5759b6fa253f5766746290e4c390d9d8cb0c47ae3e704ffa5e4` |
| **Phase 4 research** | `8c5ee1a55585` | `101b33527c8ca15759290923dae43b8ce275c61615bbef058fb1eaf0faa7e902` | `af8bf10fb1ce7d81b4c045909c330b8f5e9320487d7a0f852d72ec3f694ae7d2` |

The Phase 4 policy is threshold .71 with Platt slope 1.1598 and intercept −2.6446; anomaly p50 is .4258 and p99 .5962. Its manifest SHA-256 is `65ea7a38e87eb102fae367ed76cd81e60cc4be9589b6c34b005ac9b42e3b59a8`.

Data fingerprints:

* Handbook raw files: combined SHA-256 `b7b9ad8d4069399828c6f0c856bb295539d5739527e0940fc2544da6391ac4f6` (183 files).
* Handbook repository archive: SHA-256 `df98cb4bc0f4de333ce65ef912bc45c6ea912fcb3c596210725d82d23ae155db`.
* Adapted Handbook frame: SHA-256 `9a610494e2e66658de3bfeb5141ce839608917e3dd3e76daf68b4fa4f2e46acb` (1,754,113 rows).
* ULB ARFF: MD5 `178bcf9bb1f31a3dfe12d0e577884add`, SHA-256 `fdaf12730dc1fc426f318b71349f24f5c5fd00aa1152940be7e7509ae3d89d2a`.

## 17. Reproduction

The run used NumPy 1.26.4, pandas 2.2.3, scikit-learn 1.6.1, XGBoost 2.1.4 and joblib 1.4.2. Download each source into its own directory, then run each stage once into a **new** output directory. `evaluate` refuses to run twice, or after any source or frozen-state change.

```powershell
New-Item -ItemType Directory -Force data/external/raw/handbook, data/external/raw/ulb-openml
curl.exe -sSL -o data/external/raw/handbook/repo.tar.gz https://codeload.github.com/Fraud-Detection-Handbook/simulated-data-raw/tar.gz/refs/heads/main
tar -xzf data/external/raw/handbook/repo.tar.gz -C data/external/raw/handbook
curl.exe -sSL -o data/external/raw/ulb-openml/creditcard.arff https://openml.org/data/v1/download/1673544/creditcard.arff
$env:OMP_NUM_THREADS = '6'
.\.venv\Scripts\python.exe -m src.phase4_study ulb --output models/research/phase4-replication
.\.venv\Scripts\python.exe -m src.phase4_study develop --output models/research/phase4-replication/study
.\.venv\Scripts\python.exe -m src.phase4_study evaluate --output models/research/phase4-replication/study
$env:FRAUD_MODEL_DIR = 'models/research/phase4-replication/study/candidate'; .\.venv\Scripts\python.exe -m pytest -q
Remove-Item Env:FRAUD_MODEL_DIR
```

In the measured run, `develop` took 1 min 44 s and `evaluate` 1 min 17 s, using six threads, about 316 MB of external data on disk and a Handbook replay cache under `data/external/processed`. Any further changes to training or thresholds need new final data: a new synthetic seed and Handbook customers or windows not used here.

## 18. Remaining limitations

* **No real wallet or payment-authorization data.** The Handbook data is simulated, and ULB is real but anonymized and incompatible with the contract. Real-world performance is not established.
* **The data that matters most was inaccessible.** IEEE-CIS, Sparkov and PaySim need authenticated Kaggle access, which was not available. Weakness 1 (legitimate repeated small payments) is unsolved because no accessible data contains legitimate high-velocity behaviour.
* Handbook scenario-2 fraud (compromised terminals) cannot be detected without a terminal or merchant-risk feature. That would change the feature contract and was out of scope.
* The candidate trades synthetic recall for fewer false blocks, holds more payments, and regresses on one unauthorized stress scenario.
* Isolation Forest still adds no proven value. On ULB it lowered AP.
* The 0.5% budget, the $8 false-block cost and the non-regression ceiling are policy assumptions, not measured business costs.
* Bootstrap intervals depend on the generators and replay and ignore uncertainty in the generators themselves.
* The selection rule was revised once during development (v1 → v2), before any final data existed. Both records are kept.

## 19. Recommendation

**Keep the Phase 4 candidate experimental. Do not move it to staging yet.** It is the first candidate with measured generalization to a population it did not train on: Handbook held-out customers, where it raised AP from .07–.12 to .65 with zero false blocks. Its approach (domain-weighted external behaviour, a synthetic-domain anomaly detector, a non-regression threshold ceiling) is worth keeping. Three conditions should be met before staging:

1. Remove the stress regression on repeated-ordinary-amount fraud without relaxing the false-block ceiling. A threshold change alone cannot do this, as the curves in §10 show; it needs better features or data.
2. Obtain authorized access to IEEE-CIS or Sparkov, or to consented production labels, to cover legitimate high-velocity behaviour and real card fraud.
3. Re-run the full pipeline against fresh final data and a disposable-ledger staging rehearsal with rollback.

The serving model remains `3c63142a5991`, unchanged and verified by hash.
