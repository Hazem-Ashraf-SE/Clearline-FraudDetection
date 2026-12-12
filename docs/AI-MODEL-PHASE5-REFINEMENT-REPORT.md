# AI model Phase 5 refinement: sequence guard and burst handling

**Recommendation, 19 November 2026: Experimental. Keep the serving model `3c63142a5991` live.** The Phase 5 candidate is `903eb57c4af8`, the retrained XGBoost and Isolation Forest plus a new sequence-aware decision guard. It fixes the Phase 4 security regression and removes false blocks on both burst stress suites:

| Stress result | Phase 5 | Earlier bundles |
| --- | --- | --- |
| Original unauthorized repeated ordinary-amount payments blocked | **75/75** | Phase 4: 0/75 |
| Fresh unseen unauthorized variants blocked | **149/150** | — |
| Original legitimate repeated small payments: blocked / reviewed | **0** / 75 | 49–75 blocked |
| Fresh unseen legitimate variants: blocked / reviewed | **0** / 117 | 14–48 blocked |

Three mandatory gates still fail:

- **Phase 4's Handbook strength is lost:** 5 frauds blocked against 42.
- **Synthetic false blocks are not below the best existing bundle:** 22 against Phase 4's 21. The difference is not significant.
- **New collateral appears in unseen simulated legitimate scenarios.** For example, 132 of 454 "small purchases, then a new payee" payments are blocked.

Every simulated result is simulation evidence, not real-world fraud reduction.

Evidence (machine-readable): [development](../models/research/phase5-20261119/development.json) · [frozen lock](../models/research/phase5-20261119/frozen.json) · [final evaluation](../models/research/phase5-20261119/evaluation.json) · [superseded dev v1](../models/research/phase5-20261119-dev-v1-superseded/) · [candidate manifest](../models/research/phase5-20261119/candidate/artifact_hashes.json)

## 1. Starting point and root causes (measured)

| Bundle | Version | Role |
| --- | --- | --- |
| Serving | `3c63142a5991` | Production, 22 features. Unchanged. |
| Phase 3 | `036592913ee4` | Experimental, 23 features. |
| Phase 4 | `8c5ee1a55585` | Experimental, 23 features, threshold .71. |

I decomposed the scores of the original 75-case stress fixtures under every bundle (§13 of the Phase 4 report describes the fixtures).

**Unauthorized repeated ordinary-amount payments: 0/75 in Phase 4.** The fixture is three $5 card-not-present probes about a minute apart, then a $47–$63 UPI transfer to a new domestic payee from a familiar, verified device.

- No rule covers "probes, then new payee": the rule score was **0.00** in every bundle.
- The older models caught the pattern only incidentally, through their XGBoost probability: serving .46–.64, Phase 3 .57–.71.
- Training on Handbook data taught Phase 4 that ordinary amounts in a familiar context are legitimate, dropping its probability to **.15–.21**. With the anomaly score saturated, the hybrid reached .33–.37, below Phase 4's .71 block threshold and below even the .45 review floor.
- **Root cause:** detection depended on an unguarded model probability, with no security rule behind it.

**Legitimate repeated small payments: 49–75/75 blocked.** The fixture is seven prior attempts in about 2 minutes, then an $8 card payment to a known payee from the familiar device.

- The normalized anomaly score is **saturated at 1.00** for every bundle. A burst of 7 is outside the legitimate training data, so this alone adds a constant .25.
- The velocity rule adds .07.
- XGBoost reads small, rapid repeats as card testing: serving .17–.32, Phase 3 .91–.99, Phase 4 .72–.80.
- **Root cause:** no legitimate burst existed in any training data (Phase 4 found none in the accessible datasets), so nothing marks this pattern as legitimate.

## 2. What was implemented

All of it is in a separate experimental package. No serving file or hash-pinned Phase 3/4 study module changed.

| Component | File | Behaviour |
| --- | --- | --- |
| Causal sequence features (14) | `src/phase5/sequence.py` | Per wallet: new target, same-target and distinct-target counts in 10 min, small probes to other targets, new (transfer) payees in 60 min, amount CV and escalation, near-duplicates within 2 min, demonstrated velocity baseline and excess over it, device continuity, admitted history size. The target is `recipient_id` for transfers and `merchant_id` for card payments; both fields already exist in the API schemas. Learned state updates only on admitted payments. |
| Decision guard | `src/phase5/decision.py` | See the table below. Calibrated probability, hybrid risk and rule signals stay distinct. `audit_record()` logs the action, rule IDs, scores, threshold and version, with no amounts or identifiers. |
| Burst simulation and stress rebuild | `src/phase5/simulation.py` | Labelled wallet simulation: 5 legitimate and 4 fraud development scenarios, plus 8 scenario types that appear **only in final data**. Development and final data use different seeds, customers, merchant pools and widened ranges. The original stress fixtures are rebuilt as explicit event sequences; their 23 features **equal `shift_cases()` exactly** (tested). A fresh stress-variation generator is included. |
| TabFormer adapter | `src/phase5/tabformer.py` | Maps IBM TabFormer card histories into the replay schema using only observed fields (§3). |
| Study | `src/phase5/study.py` | Sequence replay (identical 23 features to the Phase 3 replay, tested), seven-variant development with predeclared gates, freeze, one-time final evaluation, bundle export with `phase5_guard.json`. |
| Tests | `tests/test_phase5.py` (16 tests) | Listed in §10. |

Decision guard, in precedence order (first match wins):

| Step | Condition | Action |
| --- | --- | --- |
| F1 | Missing or non-finite input | REVIEW |
| — | Existing account-takeover override | BLOCK |
| S1 | Transfer to a new payee after ≥2 small probes to other targets within 10 minutes, amount ≥ $20 | BLOCK |
| S2 | Third or later new transfer payee within 60 minutes | BLOCK |
| S3 | Velocity ≥4 above the wallet's own baseline, in an unfamiliar or unverified context | BLOCK |
| — | Existing first-low-value hold after a location change | REVIEW |
| R1 | Score ≥ threshold, but familiar verified context, known target, ≥3 admitted payments, amount ≤ the usual average, escalation ≤ 2× | REVIEW instead of BLOCK; ALLOW only within the wallet's demonstrated velocity baseline and below .98 probability |
| — | Score ≥ threshold (otherwise) | BLOCK |
| S4 | Velocity ≥4 above baseline in a familiar context | REVIEW |
| — | Score ≥ .45, or risky authentication | REVIEW |
| — | Otherwise | ALLOW |

The rule constants are threat-model choices fixed before development and never fitted to any dataset. Familiar devices and verified sessions are never trusted on their own: S1, S2 and the score path still apply to them.

## 3. Datasets and limitations

| Source | Status | Use |
| --- | --- | --- |
| IBM TabFormer, [github.com/IBM/TabFormer](https://github.com/IBM/TabFormer) | **New.** Git LFS `transactions.tgz`, 278,576,638 bytes, SHA-256 `e9f589a0958f40d60f81b1a2e8428db86e00c05755caf44fb055827976c0efa2` (matches the LFS object). Apache-2.0 repository licence. **Synthetic** (IBM multi-agent generator). | 2016–2019 slice: 6,877,837 rows, 1,610 customers, 8,412 fraud, 109,069 issuer-error attempts. 337,112 refunds and zero amounts excluded. It contains **419,849 legitimate same-customer gaps of 10 minutes or less**, the repeated legitimate behaviour that earlier data lacked. Mapped from observed fields only: minute timestamp, amount, merchant as target, online use as card-not-present. Merchant city and state are not a login country, so no device or country signal was derived. Customers split by hash: development 25%, final 12.5%, unused 62.5%. |
| Fraud Detection Handbook (Phase 4) | Reused | Development customers for training and validation. Its Phase 4 test customers are **already observed**, so they are reported only as a secondary check. |
| Phase 3 synthetic generator | Reused | Development cohort, plus a new final cohort (seed 880211) never generated before. |
| Burst simulation (`simulation.py`) | New, explicit assumptions | Development: 2,700 wallets (seed 51013). Final: 2,550 wallets (seed 77141) with unseen types. **Simulation evidence only.** |
| ULB (Phase 4) | Unchanged | It is the only real dataset, but it cannot enter the wallet feature contract (PCA features, no customer ID). No new run. |
| IEEE-CIS, PaySim, Sparkov, Feedzai BAF | Not accessed | Kaggle authentication is still unavailable (no `kaggle.json`, no environment variables); task T-005. No mirrors used. |

**No dataset here is real wallet traffic.** Session, device, IP and failed-authentication signals are never observed in any external dataset, and were not invented. The replay uses the same label-blind draws as in Phases 3 and 4.

## 4. Validation protocol and leakage controls

- **Development partitions.** Synthetic development uses the Phase 3 chronological fit, calibration and validation windows, with reserved customers excluded. Handbook uses Phase 4's customer-hash and date windows. TabFormer development customers: fit before 2018, calibration 2018 H1, validation 2018 H2. Simulation: wallet-hash 3/1/1 for fit, calibration and validation.
- **Features ignore labels.** Labels never enter features. Flipping every simulation label leaves all 37 features identical, and so does truncating the future (tested). Sequence learning uses the same label-blind admission gate as the Phase 3 replay.
- **Fresh final data, disjoint from development.** A new synthetic cohort; 202 TabFormer customers in 2019 (warmed by their own earlier history only); a new simulation with new customers, merchants, ranges and 8 unseen scenario types; and a new stress-variation seed.
- **Previously seen sets are labelled as such:** the original 600 stress fixtures and the Handbook Phase 4 test customers.
- **Freeze, then evaluate once.** Development froze the variant, weights, threshold and rule constants with source hashes. `evaluate` verified them, wrote `FINAL_EVALUATION_STARTED` and ran once.
- **One development iteration, before any final data existed.** Dev v1 fixed the Handbook weight at .5 and every variant failed the Handbook gate. Dev v2 added a Handbook weight of 1.0. That only helped unguarded variants at low thresholds, which broke the false-block gate, so the selection did not change. Both records are kept.

## 5. Candidate comparison and selection (development only)

Predeclared priority:

- **G0, compatibility:** the model uses the existing 23-feature contract. It is a hard requirement.
- **G1, security:** for every simulated fraud type, at least as many blocks as the serving model, and a total at least the best existing bundle's.
- **G2, false blocks:** synthetic, Handbook and TabFormer false-block rates at or below the lowest existing bundle's.
- **G3, Handbook:** recall at least Phase 4's.
- **G4, synthetic:** recall at least the serving model's.

Ties break on fewer legitimate-episode blocks, then mean per-1,000 cost, then simplicity.

| Variant (development validation) | Threshold | G1 | G2 | G3 | G4 | Legit-episode blocks | Mean cost per 1,000 |
| --- | ---: | --- | --- | --- | --- | ---: | ---: |
| A: Phase 4 model + guard | .85 | ✗ | ✓ | ✗ | ✗ | 7 | $2,422 |
| **B: retrained 23-feature + guard (w .25, Handbook .5), selected** | **.66** | ✓ | ✓ | ✗ | ✓ | 23 | $496 |
| B0: same model, existing decision logic | .625 | ✓ | ✗ | ✗ | ✓ | 46 | $480 |
| D: 37-feature sequence model + guard (not contract-compatible) | .73 | ✓ | ✓ | ✗ | ✓ | 15 | $909 |
| B, w .5 / Handbook 1.0 and other ablations | .64–.665 | ✓ | ✓ | ✗ | ✓/✗ | 23–29 | $651–$1,299 |
| B0, Handbook 1.0 | .48–.495 | ✓ | ✗ | **✓** | ✓ | 89–91 | $365–$379 |

The retrained model mixes synthetic data (weight 1), Handbook (.5), TabFormer (.25) and simulation (.25). Calibration is Platt with domain-balanced weights. Isolation Forest is fitted on synthetic legitimate rows. The Phase 4 XGBoost and Isolation Forest hyperparameters are kept, so there was no new search. **Comparing B0 with B isolates the guard's contribution.** D (sequence features inside the model) ranks better in some places but cannot be served by the existing app without changing its feature contract, so G0 excluded it.

## 6. Security regression results (final)

| Unauthorized cases | Serving | Phase 3 | Phase 4 | **Phase 5** |
| --- | --- | --- | --- | --- |
| Original repeated ordinary amount (75, known fixture) | 75 / 0 | 75 / 0 | 0 / 0 | **75 / 0** |
| Original combined moderate signals (75) | 75 / 0 | 75 / 0 | 75 / 0 | **72 / 3 (3 reviewed, none allowed)** |
| Original familiar-session and gradual-shift (150) | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| **Fresh unauthorized variants (150)** | 140 / 2 | 137 / 1 | 45 / 61 | **149 / 1** |
| Fresh sim: fan-out to new payees (548) | 22 | 119 | 12 | **277** (+87 reviewed) |
| Fresh sim: slow drip, unseen (545) | 1 | 7 | 1 | **245** (+3) |
| Fresh sim: micro-probe, unseen (836) | 506 | 578 | 201 | **677** (+52) |
| Fresh sim: probe then transfer (850) | 422 | **610** | 246 | 396 (+132) |
| Fresh sim: known-payee abuse, unseen (595) | 176 | 172 | **177** | 134 (+128) |
| Fresh sim: card testing, familiar device, unseen (1,494) | 1,218 | **1,334** | 1,146 | 1,294 (+43) |

Each cell is blocked / reviewed. The fixture regression is fixed and the fix holds for fresh variants (149/150; the one miss was reviewed, not allowed).

Two security regressions are new:

- 3 of the original 75 combined-signal cases moved from block to review.
- On fresh simulation, Phase 5 blocks fewer probe-then-transfer and known-payee-abuse attempts than the best existing bundle. The 60-minute S2 window does catch most slow-drip fan-out, which no existing bundle caught.

Familiar-session fraud and gradual spend shifts remain undetected by every bundle. They look identical to legitimate behaviour in the available features.

## 7. Legitimate repeated-payment results (final)

| Legitimate cases | Serving | Phase 3 | Phase 4 | **Phase 5** |
| --- | --- | --- | --- | --- |
| Original repeated small (75, known fixture) | 49 / 4 | 75 / 0 | 75 / 0 | **0 / 75** |
| **Fresh legitimate repeat variants (150)** | 34 / 0 | 48 / 1 | 14 / 26 | **0 / 117** |
| Fresh sim: small repeats (1,955) | 204 / 8 | 493 / 14 | 94 / 306 | **1 / 182** |
| Fresh sim: habitual high-frequency burst, unseen (211) | 25 / 1 | 50 / 6 | 17 / 79 | **0 / 1** |
| Fresh sim: overnight subscription batch, unseen (637) | 109 / 6 | 191 / 5 | 39 / 86 | **2 / 111** |
| Fresh sim: merchant retry (447) | 7 / 1 | 8 / 1 | 2 / 10 | **0 / 2** |
| Fresh sim: small purchases then new payee, unseen (454) | 85 / 1 | 131 / 11 | **7 / 24** | 132 / 109 |
| Fresh sim: split bill incl. new friend, unseen (450) | 3 / 0 | 20 / 11 | **0 / 8** | 106 / 67 |
| Fresh sim: test transfer then send (300) | 13 / 0 | 9 / 3 | **0 / 24** | 23 / 43 |
| Fresh sim: ordinary history rows (158,148) | 3,728 / 235 | 14,140 / 75 | 2,833 / 5,638 | **28 / 177** |

Each cell is blocked / reviewed.

- **False blocks on legitimate repeated small payments fell to zero on both stress suites** and nearly zero on every simulated repeat type. The cost: those payments now **go to review**. That is 75/75 of the original fixture and 117/150 of the fresh variants, mostly through S4 velocity review.
- **The problem is not "solved".** Review load replaces blocking, and S1 and S2 cause new false blocks when people pay new payees right after small purchases or in a group. Both are realistic patterns.
- The large drop on ordinary simulated history (3,728 → 28) is partly in-distribution: the candidate trained on development simulation from the same generator. It is not evidence of real-world generalization.

## 8. Overall performance (final, fresh sets)

Treatment of reviews: **block metrics** count only BLOCK as positive, so a review counts as "not blocked". **Intercept recall** counts BLOCK or REVIEW. The false-block rate and false blocks per 10k count only blocks. Review rate is all reviews over all payments.

| Set (rows; fraud) | Model | TP / FP / FN / TN | Reviewed (fraud / legit) | Block precision | Block recall | Intercept | FPR | False blocks /10k legit | F1 | AP | ROC-AUC | Review rate |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Synthetic fresh (39,140; 672) | Serving | 587 / 32 / 85 / 38,436 | 0 / 48 | 94.8% | 87.4% | 87.4% | .083% | 8.3 | .909 | .960 | .9975 | .12% |
| | Phase 3 | 651 / 49 / 21 / 38,419 | 2 / 53 | 93.0% | **96.9%** | 97.2% | .127% | 12.7 | **.949** | **.983** | .9988 | .14% |
| | Phase 4 | 602 / **21** / 70 / 38,447 | 52 / 139 | **96.6%** | 89.6% | 97.3% | **.055%** | **5.5** | .930 | .981 | .9995 | .49% |
| | **Phase 5** | 607 / 22 / 65 / 38,446 | 48 / 129 | 96.5% | 90.3% | **97.5%** | .057% | 5.7 | .933 | .979 | .9988 | .45% |
| TabFormer fresh customers, 2019 (196,021; 273) | Serving | 5 / 393 / 268 / 195,355 | 0 / 10 | 1.3% | 1.8% | 1.8% | .201% | 20.1 | .015 | .0027 | .548 | .01% |
| | Phase 3 | 10 / 1,702 / 263 / 194,046 | 1 / 187 | 0.6% | 3.7% | 4.0% | .869% | 87.0 | .010 | .0022 | .562 | .10% |
| | Phase 4 | 13 / 1,316 / 260 / 194,432 | 12 / 3,681 | 1.0% | 4.8% | 9.2% | .672% | 67.2 | .016 | .0025 | .563 | 1.88% |
| | **Phase 5** | 3 / **153** / 270 / 195,595 | 7 / 592 | 1.9% | 1.1% | 3.7% | **.078%** | **7.8** | .014 | .0028 | .566 | .31% |
| Simulation fresh episodes (12,546; 6,991) | Serving | 3,856 / 473 / 3,135 / 5,082 | 15 / 18 | 89.1% | 55.2% | 55.4% | 8.5% | 851 | .681 | .831 | .744 | .3% |
| | **Phase 5** | **4,629** / 290 / 2,362 / 5,265 | 642 / 580 | 94.1% | **66.2%** | **75.4%** | 5.2% | 522 | **.777** | **.877** | **.808** | 9.7% |
| Synthetic amount ×1.6 shift (39,140; 672) | Serving | 562 / 45 / 110 / 38,423 | 2 / 47 | 92.6% | 83.6% | 83.9% | .117% | 11.7 | .879 | .942 | .9964 | .13% |
| | Phase 4 | 607 / **36** / 65 / 38,432 | 45 / 162 | 94.4% | 90.3% | 97.0% | **.094%** | 9.4 | .923 | .969 | .9991 | .53% |
| | **Phase 5** | 592 / 54 / 80 / 38,414 | 45 / 157 | 91.6% | 88.1% | 94.8% | .140% | 14.0 | .898 | .954 | .9983 | .52% |
| Handbook (previously observed; 95,646; 206) | Phase 4 | **42** / 0 / 164 / 95,440 | 59 / 10 | 100% | **20.4%** | **49.0%** | 0% | 0 | .339 | **.647** | .917 | .07% |
| | **Phase 5** | 5 / 0 / 201 / 95,440 | 18 / 13 | 100% | 2.4% | 11.2% | 0% | 0 | .047 | .339 | .890 | .03% |

Additional rows for the simulation set: Phase 3 blocked 4,433 frauds and 971 legitimate payments; Phase 4 blocked 3,229 and 195. AP and ROC-AUC rank the hybrid risk score. No model detects TabFormer fraud within the wallet contract: AP is about .003, near the 0.14% prevalence, because its fraud depends on merchant and geography signals the contract lacks. Phase 5 still cuts TabFormer false blocks by 61–91% against the other bundles. Under the amount shift, Phase 5's false blocks rose more than those of the serving model or Phase 4: a robustness weakness.

Paired customer-cluster bootstrap, 200 draws, 95% intervals for Phase 5 minus comparator:

| Set | vs. serving: block recall | vs. serving: false blocks /10k | vs. best comparator |
| --- | --- | --- | --- |
| Synthetic fresh (1,100 customers) | −0.2 to +6.3 pp | −5.7 to +0.5 | vs. Phase 3: recall −8.9 to −4.4 pp, false blocks −11.1 to −4.4; vs. Phase 4: recall −1.4 to +2.5 pp, false blocks −2.1 to +2.6 |
| TabFormer 2019 (202 customers) | −1.7 to 0.0 pp | **−14.9 to −9.8** | vs. Phase 4: false blocks −69.1 to −50.7 |
| Simulation fresh (2,550 wallets) | **+9.9 to +12.2 pp** | **−466 to −188** | vs. Phase 4: recall +18.5 to +21.5 pp, false blocks +61 to +289 |
| Amount shift (1,100 customers) | +1.1 to +8.0 pp | −2.1 to +6.4 | vs. Phase 4: false blocks +1.3 to +8.0 (worse) |

## 9. Calibration and operational cost

| XGBoost probability | Synthetic fresh: Brier / ECE | TabFormer 2019: Brier / ECE | Simulation fresh: Brier / ECE |
| --- | --- | --- | --- |
| Serving | .00251 / .00246 | .00257 / .00313 | .261 / .241 |
| Phase 3 | **.00118 / .00060** | .00761 / .01093 | .255 / .232 |
| Phase 4 | .00182 / .00163 | .01850 / .03564 | .264 / .224 |
| Phase 5 | .00186 / .00222 | .00280 / .00593 | **.186 / .144** |

ECE uses ten equal-frequency bins. Calibration remains poor on the burst-heavy simulation for every model, so no probability should be read as a burst fraud rate. The guard bases decisions on deterministic rules and the hybrid risk ranking, not on raw probability, except for the .98 relief ceiling. Missing or non-finite inputs fall back to REVIEW (tested). No business costs were invented; the $8 false-block proxy is inherited and is only a sensitivity reference.

Operational measurements on the Windows development host:

- **Per event** (sequence features, one-row XGBoost and Isolation Forest scoring, rules, guard): 14.1 ms at the median and 14.5 ms at p95. Dominated by single-row model prediction.
- **Memory:** guard plus sequence state peaks at 1,760 bytes of Python allocation per decision; sequence state is bounded to 60 minutes of attempts per wallet.
- **Batch throughput:** 41,457 rows per second.
- **Bundle size:** the serialized models total about 3.1 MB.

## 10. Test-suite results

| Bundle (`FRAUD_MODEL_DIR`) | Result |
| --- | --- |
| Serving `3c63142a5991` | 92 passed |
| `models/candidate` | 92 passed |
| `models/ci-candidate` | 92 passed |
| Phase 3 `036592913ee4` | 92 passed |
| Phase 4 `8c5ee1a55585` | 92 passed |
| Phase 5 `903eb57c4af8` | 92 passed |
| **Total** | **552 passed, 0 failed** |

The baseline was 76 tests. The 16 new tests in `tests/test_phase5.py` cover:

- exact reproduction of the original stress features;
- causal, label-blind sequence features, and identical training and serving features;
- unlearned attempts not affecting the learned state;
- probe-then-new-payee blocked across amounts from $25 to $2,000 and on new or familiar devices;
- trusted-session fan-out blocked;
- familiar known-target repeats reviewed or allowed, never score-blocked, while the same payments from an unfamiliar device are blocked;
- REVIEW fallback for NaN, None and inf;
- scalar–vectorized decision parity on 1,000+ mixed rows at three thresholds;
- deterministic simulation and development-unseen final types;
- disjoint customer partitions;
- TabFormer mapping of observed fields only;
- audit records without customer data;
- p95 per-event latency under 5 ms for the guard and sequence logic;
- a large-scale replay.

The suite also covers ledger reconciliation, Omar balances, hash-checked loading, safe pickle loading and historical bundle compatibility.

## 11. Production readiness

| Requirement | Status |
| --- | --- |
| Serving model and active identifier unchanged | ✓ All 72 pre-Phase 4 model and report files are byte-identical. Phase 3 and Phase 4 research directories are untouched and their source locks verify. |
| Versioned, reproducible, hash-checked artifacts | ✓ Manifest plus `phase5_guard.json`; frozen state and source lock. |
| Contract and API compatible model | ✓ The 23-feature bundle loads in the existing app (suite passes). |
| Guard active in the app | ✗ **Not integrated.** The app does not compute sequence features. The suite under the Phase 5 bundle runs the retrained model with the *existing* decision logic. |
| Safe deserialization | ✓ Only trusted local joblib behind manifests. External pickles go through the allow-list loader. TabFormer is CSV. |
| All mandatory gates | ✗ Handbook strength, synthetic false-block non-regression, unseen-scenario collateral and the combined-signal stress case fail. |

**Shadow-mode plan (not executed).**

1. Compute `SequenceState` from the persisted event log inside the scoring transaction.
2. Run the guard alongside the serving decision and log only `audit_record()` output.
3. Compare actions on mature labels for at least one full business cycle.
4. Enable blocking only after the failed gates are re-tested on fresh data.

Rollback is simply not enabling it, or removing `FRAUD_MODEL_DIR`.

## 12. Changes

| File | Change |
| --- | --- |
| `src/phase5/__init__.py`, `sequence.py`, `decision.py`, `simulation.py`, `tabformer.py`, `study.py` | New Phase 5 pipeline (above). |
| `tests/test_phase5.py` | 16 new tests. |
| `models/research/phase5-20261119/` | Frozen state, development and evaluation evidence, candidate bundle `903eb57c4af8`: XGBoost `ae1b09ab…d2d9`, Isolation Forest `fb94692c…4686`, manifest `6b1fba84…96d`, guard `d8f6d0cb…a284aa`. |
| `models/research/phase5-20261119-dev-v1-superseded/` | Development v1 record. |
| `data/external/raw/tabformer/`, `data/external/processed/phase5_*.parquet` | Git-ignored external data and caches, about 2.9 GB in total. Re-download as in §13. |
| `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.gemini/settings.json`, `docs/STATE.md`, `HANDOFF.md`, `TASKS.md`, `DECISIONS.md`, `docs/architecture.md` (appended section) | Multi-agent memory system. |

The fresh-data fingerprints are: synthetic `debab9d8…72bd9`, simulation `1cc27cb3…96049`.

## 13. Reproduction

```powershell
New-Item -ItemType Directory -Force data/external/raw/tabformer
curl.exe -sSL -o data/external/raw/tabformer/transactions.tgz https://media.githubusercontent.com/media/IBM/TabFormer/main/data/credit_card/transactions.tgz
tar -xzf data/external/raw/tabformer/transactions.tgz -C data/external/raw/tabformer
# Handbook data as in the Phase 4 report, section 17
$env:OMP_NUM_THREADS = '6'
.\.venv\Scripts\python.exe -m src.phase5.study develop --output models/research/phase5-replication
.\.venv\Scripts\python.exe -m src.phase5.study evaluate --output models/research/phase5-replication
$env:FRAUD_MODEL_DIR = 'models/research/phase5-replication/candidate'; .\.venv\Scripts\python.exe -m pytest -q; Remove-Item Env:FRAUD_MODEL_DIR
```

The first `develop` run builds the caches in about 13 minutes; later runs take about 5 minutes. `evaluate` takes about 5 minutes. The run used NumPy 1.26.4, pandas 2.2.3, scikit-learn 1.6.1 and XGBoost 2.1.4. Replicating into the same seeds reproduces the measurement. A new promotion decision needs new seeds and new TabFormer customers or years.

## 14. Remaining limitations

- No real wallet data and no real authentication telemetry; TabFormer and the simulation are synthetic. Kaggle-hosted real data is still unavailable (T-005).
- The Handbook trusted-session strength from Phase 4 is lost: 5 frauds blocked against 42. No tested weighting kept it without breaking the false-block ceiling.
- The guard turns burst false blocks into reviews (review rate up to 0.45% on synthetic data and 9.7% on simulated episodes). S1 and S2 block some legitimate new-payee payments after small purchases or in group payments.
- Familiar-session fraud and gradual spend shifts remain undetectable with the available features.
- Robustness under an amount shift is weaker than Phase 4's.
- Rule constants are reasoned, not learned or validated on real data. Simulated improvements partly reflect the shared generator between development and final data.

## 15. Final recommendation

**Experimental.** Phase 5 shows that a deterministic, sequence-aware guard can restore the protection Phase 4 lost and stop blocking legitimate repeated payments in the same evaluation, which no earlier bundle did. Several conditions remain open: Handbook strength, false-block non-regression, unseen-scenario collateral and app integration of the guard. The candidate should not run in shadow mode until the guard is integrated, and should not go to staging until those gates pass on fresh data. The serving model `3c63142a5991` remains in production.
