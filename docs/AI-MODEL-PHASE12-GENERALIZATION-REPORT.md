# Phase 12 — Generalization recovery and independent validation

Date: 2026-11-21. Task T-021; decision D-026. All fraud-quality measurements below are **synthetic**. Developer verification is not independent external validation.

**Overfitting verdict: OVERFITTING OR LEAKAGE EVIDENCE FOUND.** The supported finding is synthetic generator overfitting/shortcut learning and calibration instability. Direct target or future-label leakage has not been established; absence of all leakage or overfitting is not claimed.

**Readiness verdict: READY FOR CONTROLLED SHADOW EVALUATION.** This applies to the existing supervised Phase 11 demo/staging infrastructure only. The new Phase 12 nominee is **OFFLINE_RESEARCH_ONLY**, rejected during selection and failing both final improvement gates. No replacement, live integration, pilot or production promotion is justified.

Evidence root: `models/research/phase12-20261121/`. No production model, wallet policy, financial operation, previous phase source or archived experiment was changed. W1 remains active; existing shadow remains disabled by default.

## A. Handoff verification

Read the actual handoff, state, tasks, decisions, architecture, Phase 9/10 reports, complete Phase 11 report, governance inventory/registry, source modules and recorded evidence. The reposted Phase 11 request did not trigger another Phase 11 study. Phase 12 began from the completed T-020 checkpoint.

Confirmed that Phase 11 already provided the shadow monitor/admin tab, W1 comparison candidates, independent-generator challenge, causal real-data adapter, non-promoting gates, checksum-checked export, parity tools and financial regression tests. These were reused and preserved. No Git repository exists; a new session-start SHA-256 inventory is `baseline-sha256.json`.

Fresh baseline execution:

- `npm test`: **36 passed, 0 failed/skipped**, `baseline-node.txt`.
- `python -m pytest -q -s -p no:cacheprovider tests/test_phase11.py tests/test_phase11_readiness.py tests/test_web_parity.py`: **25 passed**, `baseline-focused.txt`.
- `python -m src.phase10.validate --skip-tests --out models/research/phase12-20261121/reference-identities.json`: reference artifact/lock checks passed; existing Phase 10 experimental quality gates remain failed and independent review remains PENDING.

Recomputed identities, matching the handoff exactly:

| System | Identity |
| --- | --- |
| Reference production, model `3c63142a5991` | `dsi-da96871511b9fd3a` |
| Node wallet, active wallet-policy-2 | `dsi-wallet-b2c18f74b717e350` |
| Node wallet, wallet-policy-1 rollback | `dsi-wallet-a169563749b7caa9` |
| Phase 11 shadow `phase11-7d3aea78656a` | `dsi-wallet-challenger-708f3ec07d0bc414` |
| New Phase 12 offline nominee | `dsi-phase12-6c2f692cc286aa00` |
| Node validation runtime supplement for nominee | `dsi-phase12-node-1e725de289157d30` |

The Phase 12 manifest identity covers its model JSON, selected columns, calibration/threshold, locked source and Python scoring dependency versions. The separate Node validation identity includes Node/V8 runtime versions. Both are evidence identities, not authorization. Node version was 24.12.0. Full versions and hashes are in `identities.json`, `study/protocol.json`, `study/candidate/manifest.json` and `study/frozen.json`.

## B. Root-cause analysis

New diagnostics on the **already inspected** Phase 11 training/validation/challenge rows are in `phase11-diagnostics.json`. These are exploratory checks; no old final is relabelled as untouched and no old one-shot evaluation was rerun. Diagnostic XGBoost refits are new learning-curve/shuffle experiments, not modifications of the frozen model.

| Frozen Phase 11 cohort | PR-AUC | Brier | ECE, fixed-width bins |
| --- | ---: | ---: | ---: |
| Training, 14,400 rows | .99758 | .01774 | .02037 |
| Original validation, 9,600 rows | .98840 | .03590 | .00717 |
| Inspected independent challenge, 3,500 rows | .74709 | .33119 | .32066 |

The original final's approximately 97.4% interception and the inspected challenge's 62.45% interception arise from different populations and cannot be interpreted as a paired statistical decline. The same-dataset comparisons below separately compare every incumbent on identical rows.

### Observations

1. **Strong generator-dependent separation.** Original training recipient-age medians are **1,374 days for legitimate rows versus 21 days for fraud**. Device-known-days medians are approximately 45 days versus -1. Amount/average medians are 1.25 versus 4.797. These are recipe-level correlations, not independently verified fraud indicators.
2. **Substantial distribution shift.** Train-quantile PSI diagnostics rank dormancy 7.89, device tenure 6.58, recipient age 4.00, session age 3.78, log balance 2.98 and amount/average 2.65. Sparse bins and deterministic fixtures can inflate PSI; these values diagnose different synthetic populations, not approved drift alerts.
3. **More same-generator data did not resolve transfer.** At 3,600 / 7,200 / 14,400 training rows, validation PR-AUC is .98266 / .98669 / .98831 while inspected-challenge PR-AUC is .77395 / .76317 / .74765. Fractions are nested deterministic row samples. The diagnostic output also scores the entire original training pool, so its curve column is not a fitted-subset training score. The frozen-model train/validation gap above is the valid full-fit gap.
4. **Feature dependence was already measured.** Phase 11 age-family permutation lowered challenge PR-AUC to approximately .6938; exposure-family permutation to .6420; 2,000-day recipient substitution reduced interception to 50.5%. These inspected results were reused rather than rerunning their one-shot study. Permutation can create impossible combinations and does not prove causality.
5. **Identifiability limits are exact within the fixture.** There are **1,000 feature vectors shared by opposing labels**, involving 2,000 of 3,500 rows. Any deterministic classifier of those features must make at least 1,000 classification errors on that finite fixture. The labels differ in unobserved intent/ownership, not available evidence. This is not a population Bayes-error estimate.
6. **Histories encode assumptions.** The old simulator explicitly marks attack setup payments `learn: 1`, uses compact recipe-based histories and samples balances without replaying funding. An approved/verified attack precursor may legitimately have been trusted at that time; final labels must not retrospectively change history. Nevertheless, blanket synthetic trust and simplified balance/history generation are sources of simulator dependence.

### Supported explanations

The model fits the revised simulator's age, exposure, familiarity and typology assumptions extremely well. The challenge removes or changes several shortcuts, includes look-alikes and supplies contradictory-label twins. Calibration learned on a fraud-heavy synthetic mixture transfers poorly. Increasing capacity or same-family sample size cannot recover unobserved intent. The original validation was also involved in model selection/calibration, making its calibration statistics an optimistic development diagnostic.

### Unresolved hypotheses

The fraction attributable to classic finite-sample overfitting, recipe selection, synthetic trust assignment and real data availability cannot be identified causally from these files. No real customer records, event lineage or mature outcomes are available. Cross-environment differences in scenario mix and label prevalence remain confounded. Source review and diagnostics support generator overfitting, not a universal statement that every useful feature is spurious.

## C. Overfitting, leakage and statistical diagnostics

| Required diagnostic | Execution and result |
| --- | --- |
| Learning curves / train-validation-generalization gaps | Original-model diagnostic curves above. New candidate group-subsampled curves are flat near .8005–.8007 on train/selection, while the separate-generator final falls to .62534; capacity-fit gap alone does not explain transfer failure |
| Label-shuffling controls | Original architecture fits shuffled training labels at AP .883–.888 but true-label validation AP .388–.426, near prevalence .4167. New candidate controls yield selection AP .510–.526 at prevalence .5. This demonstrates memorization capacity/chance-level transfer under controls; it does not exclude every leakage path |
| Exact/near duplicates | Zero exact original train/validation vector overlaps. Train-only signed-log scaling and RMS standardized nearest-neighbor distance ≤.1 finds 962/9,600 near rows, 936 with matching labels. This arbitrary declared diagnostic radius is not proof of shared customers or illicit copying |
| Group contamination | Historical feature-only exports omit actual wallet/recipient IDs and event times, so customer-disjoint or chronological independence cannot be verified. Shared symbolic simulator payees do not mean literal IDs are model inputs. In the new row-split control, 298 customer groups overlap; AP .75290 versus group-disjoint AP .80049. Contamination did not inflate this particular control; opposite-label twins can make random row splitting pessimistic too |
| Target leakage | Labels, scenario names, group identifiers, source provenance and recipient identifiers are excluded from numeric vectors. Unknown labels are rejected by the new metric utility. No direct target column was found. Recipe-induced correlations are still synthetic shortcuts |
| Temporal / historical availability | New feature adapter excludes future, equal-time and not-yet-observed history. Features never read final labels. Tests exercise prefix invariance and partial authentication availability. Old seed partitions are not temporal partitions; old feature-only rows cannot reconstruct complete lineage |
| Grouped feature permutation | Five joint-column permutations per family on selection; donor row shared within a family. Results in `study/development.json`. Dependency diagnostics only; rows can be off-manifold |
| Retrained feature-family ablation | Controlled model refits excluding age, exposure, auth, device or relationship columns, scored on selection only; results below |
| Calibration / prevalence / thresholds | Brier, reliability bins, ECE, weighted prevalence scenarios .1%/1%/5%/50%, and a fixed .05–.95 threshold grid are recorded. Final threshold curves are post-freeze diagnostics only; no threshold was changed after exposure |
| Confidence intervals | 300 customer-cluster percentile bootstraps with fixed seeds, plus paired candidate-minus-Phase11 differences. Clusters preserve all counterfactual rows for a customer. Intervals quantify synthetic-sampling variability, not real fraud generalization or uncertainty in generator assumptions |
| Independent-generator and temporal evaluation | 2,700 future/group-disjoint A rows and 3,520 future/group-disjoint B rows; B has separate PRNG, renewal histories, skewed amounts, more missing telemetry and final-only types. No model fit or threshold selection reads final labels |

The inspected challenge's frozen-model 95% cluster interval is **62.35–62.50% interception**, **33.13–33.33% legitimate disruption**, and **.7420–.7536 PR-AUC**. These narrow intervals reflect strongly structured synthetic cases and do not validate the original simulator assumptions.

### New protocol and provenance

`study/protocol.json` was written before dataset generation and model selection; all source hashes were frozen then. Final files were generated and hashed before development. Development loads only train, selection and calibration files. A single exclusive `FINAL_EVALUATION_STARTED` marker precedes final label access. Further development on this run is refused. The experiment registry records preparation, model freeze/rejection, then final evaluation.

| Partition | Rows / customer clusters | Synthetic event period | Dataset SHA-256 prefix |
| --- | --- | --- | --- |
| Train A | 5,400 / 300 | January 2025 | `006b814765ea452a` |
| Selection A | 2,160 / 120 | September 2025 | `566854877cd61a71` |
| Calibration A | 2,160 / 120 | May 2026 | `355a84e2e9240284` |
| Sealed final A | 2,700 / 150 | January 2027 | `bc68d6d28737c03a` |
| Sealed independent final B | 3,520 / 220 | April 2027 | `32415e27754003de` |

Dates are invented experimental coordinates, including future dates, not real transactions. There is zero customer or recipient overlap across these partitions, and final event times follow all development times. Feature-only IDs remain outside the model. Histories obey opening balance minus historical debits equals current balance; unverified probe trust is explicit and shared by fraud/legitimate look-alikes. This arithmetic check is not a full economic model, continuous ledger replay or evidence of realistic spending.

Both generators were written by the same developer after reading prior weaknesses. B is code-independent of A but shares the feature contract, conceptual typologies and deliberate intent twins. A's unseen customers and dates still share a generator. The final sets were sealed from selection access, not encrypted or controlled by an independent custodian. These limitations prevent any claim of external validation.

## D. Fraud typologies and identifiability

The three historical 0/250 groups remain unresolved. On independent B, Phase 11 and the Phase 12 score-only nominee each intercept **0/220** social-engineering, small aged-mule and familiar-recipient-compromise cases. Reviewing uncertain rows changes those counts only by imposing the same intervention on matched legitimate payments.

Every B row group below has 220 examples. For fraud rows, the percentage is recall; for legitimate rows, it is the disruption rate (held or blocked). Full A and B tables, counts, holds/blocks and value rates are retained in `study/evaluation.json`.

| Scenario (F = fraud recall; L = legitimate disruption) | Phase11 | Phase12 score only | Phase12 abstain = hold |
| --- | ---: | ---: | ---: |
| F_corroborated_drain | 100.00% | 100.00% | 100.00% |
| F_familiar_compromise | 0.00% | 0.00% | 50.00% |
| F_familiar_drain | 96.82% | 95.00% | 100.00% |
| F_large_same_context | 83.64% | 1.36% | 97.27% |
| F_reset_takeover | 85.45% | 0.00% | 100.00% |
| F_small_aged_mule | 0.00% | 0.00% | 100.00% |
| F_social_engineering | 0.00% | 0.00% | 50.00% |
| F_unseen_low_and_slow | 0.00% | 0.00% | 22.27% |
| L_device_upgrade | 0.00% | 0.00% | 22.27% |
| L_full_balance_family | 96.82% | 95.00% | 100.00% |
| L_known_normal | 0.00% | 0.00% | 50.00% |
| L_ordinary | 0.00% | 0.00% | 50.00% |
| L_recovery | 85.45% | 0.00% | 100.00% |
| L_small_aged_recipient | 0.00% | 0.00% | 100.00% |
| L_spending_change | 83.64% | 1.36% | 97.27% |
| L_unseen_holiday_purchase | 77.73% | 0.00% | 100.00% |

Paired legitimate/fraud vectors are exactly equal for ordinary payments, aged small transfers, known recipients, recovery, large spending changes and full-balance familiar transfers. In final A, 900 opposing-label vectors impose at least 900/2,700 classification errors; in B, 1,320 impose at least 1,320/3,520. Raising recalls by indiscriminate review does not distinguish fraud.

Additional signals/controls to acquire and validate independently, not manufacture:

- Social engineering: recipient scam reports, authenticated beneficiary ownership/verification, independently collected scam-warning/customer-intent responses and an approved customer-protection intervention trial. User confirmation alone is not proof that coercion/scam intent is absent.
- Aged mules/familiar compromises: authorized recipient ownership-change and account-security events, cross-wallet flow/network evidence, verified destination changes and investigation outcomes. Account age or a prior payment does not establish current ownership.
- Recovery: complete recovery-event provenance, server-verified device/session binding, independently verified MFA or step-up results, recovery-channel change events and validated cooldown/notification controls. These signals do not exist here; no MFA evidence was invented or live recovery control relaxed.
- Spending changes: sufficiently long causal spending/funding histories, consented verification and coarse customer segments. The reduced holds of score-only Phase 12 accompany missed identical fraud; they are not a safe customer-relief result.

## E. Candidate comparison and final results

Root evidence justified a controlled isolated comparison, not an assumption that retraining would succeed. New features reuse the frozen 32-column contract and add six explicit measurement/history indicators. Missing failed-auth/reset/device measurements remain -1 with separate availability; a session-age observation cannot fabricate zero failures or a known absence of resets. No new personal data or dependencies were added.

Fixed approaches: regularized logistic regression, logistic without age, a small logistic baseline, shallow regularized XGBoost, and XGBoost without age. Architecture selection maximizes worst A-environment selection PR-AUC; ties prefer the predeclared simpler order. Selected architecture: depth 3, 150 trees, minimum child weight 20, lambda 10; full features. Platt fitting uses only the separate calibration partition. Threshold grid and eligibility were fixed in advance.

| Approach | Selection PR-AUC |
| --- | ---: |
| Logistic full | .76060 |
| Logistic without age | .76086 |
| Simple logistic baseline | .76001 |
| XGBoost full | .80059 |
| XGBoost without age | .80058 |

Age removal made essentially no difference on the new balanced-age development data. That does not authorize removing it from the frozen Phase 11 model. Retrained chosen-architecture ablation APs: exposure .79061; authentication .80059; device .80059; relationships .80060. Correlated proxies and deliberately ambiguous recipes prevent causal feature-value claims. The logistic alternatives were compared on selection, not retroactively fitted to exposed final data.

No threshold satisfied all selection limits: each environment required recall ≥ Phase11 minus 2 percentage points, fraud-value interception ≥ Phase11 minus 3 points, no greater legitimate disruption, review share ≤ Phase11 plus 2 points, and preserved model HOLD/BLOCK. The predeclared fallback froze a **rejected diagnostic nominee**, threshold **.70**, with no approval. Uncertain p in [.35,.65] or missing measurement/history flags are explicit abstentions. Conservative comparisons count them as holds; score-only results are shown separately.

### Future/customer-disjoint final A, 2,700 rows

| System | Recall | Precision | Legitimate held | Legitimate blocked | Review share | Fraud value caught | Legitimate value disrupted | PR-AUC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen production model | 32.44% | 70.99% | 0.00% | 13.26% | 0.04% | 66.77% | 70.92% | — |
| Live wallet-policy-2 | 64.37% | 59.00% | 31.48% | 13.26% | 31.74% | 97.98% | 92.01% | — |
| Phase11 | 64.67% | 62.67% | 25.26% | 13.26% | 28.78% | 97.59% | 84.97% | 0.71587 |
| Phase12 score only | 44.15% | 76.80% | 0.07% | 13.26% | 5.93% | 92.77% | 70.94% | 0.80061 |
| Phase12 abstention counted as hold | 98.37% | 58.12% | 57.63% | 13.26% | 61.81% | 99.89% | 91.47% | 0.80061 |

### Independent-generator final B, 3,520 rows

| System | Recall | Precision | Legitimate held | Legitimate blocked | Review share | Fraud value caught | Legitimate value disrupted | PR-AUC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen production model | 23.58% | 66.51% | 0.00% | 11.88% | 0.00% | 85.33% | 69.92% | — |
| Live wallet-policy-2 | 45.23% | 56.82% | 22.50% | 11.88% | 22.07% | 96.18% | 88.33% | — |
| Phase11 | 45.74% | 51.57% | 31.08% | 11.88% | 26.62% | 94.29% | 89.08% | 0.58899 |
| Phase12 score only | 24.55% | 67.08% | 0.17% | 11.88% | 0.57% | 85.58% | 70.15% | 0.62534 |
| Phase12 abstention counted as hold | 77.44% | 50.00% | 65.57% | 11.88% | 59.72% | 98.49% | 97.41% | 0.62534 |

The candidate's conservative intervention adds **31.45–37.33 percentage points of legitimate disruption** versus Phase 11 on B (95% paired customer-cluster interval), alongside +29.17–34.26 points recall. Both final improvement gates fail. Raw score-only B recall loses approximately 21.19 points versus Phase 11 despite reduced disruption. This is a trade-off, not a reliable gain.

Calibration is more plausible in A (candidate Brier .16891, ECE .01535) but deteriorates in B (Brier .30428, ECE .17446). Candidate PR-AUC shifts from .80061 to .62534, versus Phase11 .71587 to .58899 on the same two sets. These are still synthetic rankings; they do not justify model replacement.

At a hypothetical **0.1% fraud prevalence**, holding class-conditional behavior fixed, B interception precision is approximately **0.106% for Phase 11**, **0.204% for score-only Phase 12**, and **0.100% for conservative Phase 12**. The latter queues about **65.56% of all payments** for review. This is importance-weight sensitivity, not a forecast: actual concept and class-conditional distributions can also shift. No real fraud prevalence or financial losses were inferred.

The nominee remains `OFFLINE_RESEARCH_ONLY`. Frozen comparison sources, model/calibration, threshold and evidence will not be changed after final exposure. New hypotheses require a new protocol and untouched final evidence.

## F. Customer disruption and uncertainty

Final B score-only legitimate holds are **0.17%**, with **11.88% inherited model blocks**. Including abstentions raises holds to **65.57%**, total legitimate disruption to **77.44%**, and legitimate value disrupted to **97.41%**. Phase11 holds 31.08%, retains the same 11.88% blocks, and disrupts 89.09% of legitimate value in this fixture. Even apparently low hold rates do not fix the frozen production model's expensive familiar-transfer false blocks.

Abstention rates are 68.30% in A and 72.53% in B. Missing information was not labelled fraud or safety. The explicit insufficiency output and conservative accounting demonstrate why deploying an automatic missingness-to-review rule would overwhelm review operations. Neither that rule nor the score-only policy was connected to the wallet.

W1's prior archived marginal result remains **387 legitimate holds / 2 fraud interceptions**. Its disabled/selective candidates remain comparison-only. Removal needs authorized mature real labels, independent cold-start/adversarial cohorts, per-type fraud-value and false-positive confidence bounds, measurement of hold outcomes/review capacity, explicit risk acceptance and rollback testing. This phase did not rerun the old final, remove W1 or change active limits.

## G. Engineering verification

### Changes

- New Python only: `src/phase12/{__init__,audit,metrics,models,study}.py`.
- New research Node only: `web/features12.js`, `web/sim12-development.js`, `web/sim12-independent.js`, `web/phase12-data.mjs`, `web/phase12-candidate.js`, `web/phase12-parity.mjs`.
- New tests/tools: `tests/test_phase12.py`, `web/phase12.test.js`, `tests/preview_phase12.mjs`.
- Documentation: this single Phase 12 report plus DECISIONS, HANDOFF, STATE, TASKS and the existing decision-system registry. New evidence/figures under the Phase 12 research directory.
- No pre-existing source, test, model, export, policy, Phase 11 adapter/gate or archived evidence was changed. No dependency, production database or running production process was changed. Build output was rebuilt from the unchanged frontend.

Model artifacts are JSON/native-tree data, not new pickle/joblib objects. Both Python and offline Node loaders check candidate bytes against their manifest. Research feature schema and vector values are checked. The offline scorer is absent from wallet/server/policy imports and accepted live policy flags. Tests ensure model BLOCK/HOLD survive comparison, unknown labels cannot become negatives, future/unobserved history cannot alter features, and checksum tampering is refused. The selected feature/scoring source hashes remain sealed.

### Executed commands and evidence

Research commands, all from the repository root with `.\.venv\Scripts\python.exe`:

```powershell
.\.venv\Scripts\python.exe -m src.phase12.audit --out models/research/phase12-20261121
.\.venv\Scripts\python.exe -m src.phase12.study prepare --out models/research/phase12-20261121/study
.\.venv\Scripts\python.exe -m src.phase12.study develop --out models/research/phase12-20261121/study
.\.venv\Scripts\python.exe -m src.phase12.study evaluate --out models/research/phase12-20261121/study
```

These are the commands executed for this run, **not instructions to rerun sealed phases**. Prepare/develop/evaluate refuse existing checkpoints. Exact outputs are `diagnostics-execution.txt`, `prepare-execution.txt`, `develop-execution.txt`, `evaluate-execution.txt`; full trial/metric/registry artifacts are in `study/`.

| Verification | Exact execution result / evidence |
| --- | --- |
| Full Node regression: `npm test` | **40 passed, 0 failed, 0 skipped**, `node-final.txt` (36 existing + 4 new research tests) |
| Serving: `FRAUD_MODEL_DIR=models`; `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | **211 passed, 1 warning in 65.43s (0:01:05)**, `final-models.txt` |
| CI candidate: `FRAUD_MODEL_DIR=models/ci-candidate`; `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | **211 passed, 1 warning in 88.00s (0:01:27)**, `final-models-ci-candidate.txt` |
| Phase 3: `FRAUD_MODEL_DIR=models/research/phase3-frozen/candidate`; `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | **211 passed, 1 warning in 135.37s (0:02:15)**, `final-models-research-phase3-frozen-candidate.txt` |
| New focused Phase12 tests | **8 passed, 1 deprecation warning**, `phase12-tests.txt`; original fixed source remained sealed |
| Existing Phase11/adapter/production parity baseline | **25 passed**, `baseline-focused.txt`; production max score gap 0 and 0/600 decision mismatches; feature gap 2.2737e-13; Phase11 probability gap 7.01e-8, 0/1,500 threshold flips |
| Actual Phase12 frozen export parity | Maximum Python/Node probability difference **1.64194e-7**, **0/1,500** threshold flips; tests also compare trained native models against exported logistic and nontrivial tree models |
| Frontend: `npm run build` | **Vite build passed**, `build.txt` |
| Browser/admin | Fresh disposable database, current identities/original FLAG/current DECLINED displayed, no console errors; `browser-verification.json` |
| Real-data adapter | Existing synthetic fixture completed without touching a wallet DB; `real-adapter-regression-fixture.json` and `real-adapter-execution.txt` |
| Frozen/source integrity | No pre-existing model, research, source or test hashes changed; Phase12 protocol/data/model source locks match; `integrity-verification.json` |

Regression coverage includes production/model and Phase11 parity, SHA/source locks, payment idempotency, multi-connection balance conservation, fail-closed scoring/policy, admin authorization, hold release/rejection, session revocation, shadow non-enforcement/failure isolation, real-data maturity/FX/unknown-label/point-in-time cases, and deployment gates. The concurrency regression exercises two connections; this phase did not establish bank-scale simultaneous load or operational isolation.

The existing offline real-data adapter was executed on its explicitly synthetic fixture, writing **only a new Phase 12 output**, `real-adapter-regression-fixture.json`. Unknown and immature records stay out of metrics. No adapter replacement or real label fabrication occurred.

Fresh browser check on `browser-fixture.db`: administrator shadow tab rendered, Phase11 identity and both model/policy decisions remained visible, original FLAG accompanied current DECLINED after synthetic rejection, W1 candidate off, no console errors. Phase12 was not loaded. HTTP tests cover unauthenticated/customer/admin access. No new frontend was introduced; the prior 390 px check is historical, not a new responsive-layout result. Disposable preview stopped afterward.

### Integrity and figures

`integrity-verification.json` compares every pre-existing source/model/research file with the session baseline. `file-changes.json` records source hashes and changed/new paths. Original Phase11 final/challenge markers and bytes remain unchanged. New protocol/frozen/data hashes verify, and the one-shot marker exists. The registry retains the rejected outcome rather than replacing it with an easier experiment.

`generalization-diagnostics.png` and `.svg` visualize frozen-model generator dependence and the new B recall/disruption trade-off. They are static figures derived from recorded JSON, not new measurements.

## H. Requirements for safe real-data shadow validation

Reuse the unchanged Phase 9 contract and Phase 11 offline adapter/monitor. Obtain an authorized minimized feed with:

1. Pseudonymous customer/device/recipient IDs with upstream HMAC custody, actual event/observation times, decision-time balances, approved/declined outcomes and their known-at times, currency and causal FX quotes, recipient creation/ownership provenance and complete historical coverage.
2. Complete authentication/session and recovery provenance, with availability windows; real MFA/device attestation only if actually implemented. Newly added research coverage flags require genuine collection evidence, not assumed completeness.
3. Confirmed fraud, dispute/investigation results, actual hold release/reject results and outcome known-at times. Empirically assess maturity by payment type; unreported/unknown outcomes never become legitimate labels.
4. Independent time/customer/recipient holdouts reflecting real prevalence, cohorts, recovery, salary/spending changes, aged/familiar destinations and adversarial adaptation; sufficient confirmed cases and cluster-aware intervals.
5. Named model/operations/privacy owners, approved retention/access/incident runbooks, isolated mirrored transport with drop/lag/failure accounting, integrity/rollback drills, review staffing and operational latency measurement.

No authorized wallet feed or external reviewer was available. Existing simulated/public benchmark data do not supply these wallet signals and were not mapped into invented telemetry. Kaggle authorization/license dependencies remain blocked; no mirrors or credential files were accessed.

The existing Phase11 flags remain `CLEARLINE_CHALLENGER=shadow` and `CLEARLINE_W1_CANDIDATE=off|disabled|selective`; both are opt-in comparisons, not promotion. Only use approved synthetic demo/staging copies during acceptance. `/health` must identify the existing Phase11 challenger and policy-2. Roll back by unsetting shadow/W1 flags and restarting that approved demo/staging process; retain history, do not replay/release/reject real payments. Phase12 has no enablement flag and needs no rollback because it was never integrated.

## I. Remaining limitations and deployment assessment

`src/phase11/gates.py` remains unchanged. New scoped evidence in `deployment-gates-assessment.json` passes developer engineering conditions for the existing controlled demo shadow, while restricted pilot/production fail on missing real data, mature population, measured duration/latency/drift/workload, threshold approval, independent validation and accountable risk/operational sign-offs. Numerical gates remain proposed criteria, not banking requirements or approvals.

Additional blockers: unidentifiable intent/ownership, inherited production false blocks, cookie-only device identity, no verified step-up channel, unsupported missingness assumptions, highly synthetic balanced mixtures, calibration drift, shared developer assumptions across generators, finite synthetic clusters, no protected-group fairness evidence, no operational real-traffic or orchestrator validation in this session. Statistical intervals do not cover uncertainty in data-generating assumptions. Future temporal samples here are generated counterfactual episodes, not an observed customer time series.

The new candidate is specifically **rejected**, even for selection-equivalent claims of improvement: its low-friction scoring misses more fraud; its conservative uncertainty handling harms customers. No accepted production threshold, automatic model promotion, active policy change or financial action follows from this report.

Methodological references are the primary scikit-learn guidance on [keeping preprocessing/model choices separate from tests](https://scikit-learn.org/stable/common_pitfalls.html) and [calibration on independent data and reliability diagnostics](https://scikit-learn.org/stable/modules/calibration.html). These support the protocol design; they do not validate this data or model. No regulatory compliance claim is made.

## J. Final readiness verdict

**READY FOR CONTROLLED SHADOW EVALUATION.** Scope: existing Phase11 infrastructure in supervised synthetic demo/staging, with no enforcement. The Phase12 research nominee remains offline and rejected. Restricted pilot and production require new real-world evidence and approvals. Production model `3c63142a5991`, active wallet-policy-2, W1, customer balances and financial decision paths remain unchanged.
