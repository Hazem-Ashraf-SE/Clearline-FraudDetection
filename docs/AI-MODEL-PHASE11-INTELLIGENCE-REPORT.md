# AI model Phase 11: fraud intelligence and false-positive reduction

## Verdict

**Completion audit, 2026-11-21 (Codex): READY FOR CONTROLLED SHADOW EVALUATION only, in a supervised demo/staging environment. Not ready for restricted pilot or production.** The new fixed-model synthetic challenge reaches **62.45% interception and PR-AUC 0.747**, far below the archived 94–98% interception. The earlier figures describe that simulator, not general fraud performance. See section 14 for current execution evidence, implementation, gates and rollback. No real-world validation or independent external sign-off exists.

The Phase 11 challenger is a **SHADOW CANDIDATE ONLY**: not validated, not promoted, and not enforced.

**All numbers are synthetic.** Labels come from how the simulator generated each case. Nothing here shows real-world performance or validates the challenger for real banking traffic.

**Nothing live changed.** The production model `3c63142a5991`, the live policy `wallet-policy-2` and every frozen artifact are unchanged.

**What the evidence shows.** On five fresh final sets, never used for any choice, the challenger improves the trade-off between detection and disruption over wallet-policy-2:

- it intercepts more fraud;
- it holds about 40% fewer legitimate payments;
- it never blocks more legitimate payments, because its only authority is to hold.

**Where it is worse.** It holds more legitimate payments in two typologies it never saw: holiday spending and loan repayment. It also loses about 3.5 points of interception against mules that use aged accounts.

## 1. Reproduction of Phase 10 (`node web/scenarios.mjs --seed 202 --cases 400`)

Reproduced exactly:

- model alone intercepts **15.1%**;
- model with wallet-policy-2 intercepts **97.6%**;
- legitimate payments held **29.3%**;
- legitimate payments blocked **3.3%**.

The Phase 10 suite used one generator and no train/test split, so these numbers are scenario averages, not validated rates.

## 2. Why the frozen model intercepts only about 15%

| Finding | Evidence | Kind |
| --- | --- | --- |
| Takeover was learned only from foreign sign-ins | Training CSV: 646 of 646 `ACCOUNT_TAKEOVER` rows had a country different from home | Training data |
| The model depends on generator burst artifacts | Total-gain share: `time_since_prev_txn_min` 45%, `amount` 29%, `txns_last_1h` 8% | Training data and model |
| Cold start | The first transfer's average is its own amount (`src/features.py`, identical in Node) | Feature design |
| Signals it never received | Balance share, recipient-relationship maturity, failed sign-ins, password resets, session age, new-recipient exposure, dormancy | Feature schema |
| The wallet cannot produce its takeover signals | No sign-in country is observed (now recorded as unknown), no location change, every session is "verified" | Integration |
| Calibration | Production supervised probability on the Phase 11 final sets: Brier 0.40, ECE 0.39 | Model |
| Weighting | On validation, the 55/25/20 blend reached PR-AUC 0.670; the Isolation Forest alone 0.688; 40/40/20 0.682. No weighting of the frozen components exceeds about 0.69 | Model |
| Node/Python parity is not the cause | Maximum score discrepancy 0 over 600 vectors; features 2.3e-13 over 960 attempts | (ruled out) |

**What the model lacks is information, not capacity.** It needs to know:

- whether the sender ever paid this recipient, and how long ago;
- how much of the balance is moving, and to how many new recipients within the hour;
- whether the session follows failed sign-ins or a password reset;
- how long the device has been known;
- how old the recipient's account is.

## 3. Phase 11 challenger (isolated; `web/features11.js`, `web/sim11.js`, `src/phase11/`)

**Features** (32, `FEATURES_11`):

- 13 of the frozen model's features;
- balance share and log balance;
- trusted-payment count and a cold-start flag;
- amount relative to the wallet's largest payment;
- recipient maturity, prior payments to the recipient, and minutes since the first payment to them;
- recipient age, with an explicit "known" flag;
- how long the device has been known, and dormancy;
- new recipients and new-recipient exposure within the hour;
- authentication telemetry: an availability flag, failed sign-ins before the session, hours since a password reset, and session age.

Missing values are explicit (−1 plus an availability flag) and are never imputed as safe. The same JavaScript function produces training rows and shadow scores, so features cannot diverge between training and serving.

**Data** (simulator v3; seeds are disjoint and fixed):

| Split | Seed | Size |
| --- | --- | --- |
| Train | 11001 | 14,400 rows |
| Validation | 11002 | 9,600 rows, split by row hash into a calibration half and a selection half |
| Final, base | 11101, 11102, 11103 | 11,200 rows each |
| Final, distribution-shifted | 11201 | 11,200 rows |
| Final, adversarial (every mule is an aged account) | 11301 | 11,200 rows |

The simulator covers 14 legitimate and 10 fraud typologies in development. Four more appear only in the final sets: slow split drain, same-device steady theft, loan repayment and holiday spending. Fraud and legitimate cases share the time-of-day, session-age and background failure/reset distributions, and their recipient ages overlap.

**Development history:**

- **v1 superseded.** Validation PR-AUC was 0.999998 because recipient age and session length were disjoint between classes.
- **v2 superseded.** The hold threshold sat on the grid edge, and the aged-mule final set did not exist yet.
- **v3** reproduced v2 exactly and was frozen.

No final data existed during any of these iterations.

**Selection** (predeclared in `src/phase11/study.py`):

- **Model:** XGBoost with depth 5, 400 trees and minimum child weight 1. Its PR-AUC on the calibration half was 0.989, against logistic regression 0.962 and Isolation Forest blends 0.982–0.987. Platt calibration was applied.
- **Authority:** hold only. A production BLOCK is never lowered.
- **Hold threshold:** 0.05, an interior point of a grid from 0.01 to 0.95.
- **Rule safety net:** none of the W rules was selected; "none" beat "W6+W7" and "all of v2" on hypothetical cost.
- **Hypothetical costs:** legitimate hold $5, legitimate block $30, fraud allowed at its amount, fraud held at 10% of its amount.

## 4. Final evaluation (one run; marker `FINAL_EVALUATION_STARTED`)

### Mean over the three base seeds (± standard deviation)

| Metric | Production model | Model + v1 | Model + v2 (live) | **Phase 11 (hold-only)** |
| --- | --- | --- | --- | --- |
| Fraud intercepted (recall) | 15.8% | 64.8% | 75.8% | **97.4% ± 0.04** |
| Intercept precision | 55.2% | 53.1% | 58.2% | **72.6%** |
| False-positive rate (legitimate held or blocked) | 9.6% | 42.9% | 40.8% | **27.7%** |
| Legitimate held | 0.1% | 31.7% | 31.3% | **18.1% ± 0.6** |
| Legitimate blocked | 9.6% | 11.2% | 9.6% | 9.6% (production blocks only) |
| Fraud value intercepted | 26.9% | 85.8% | 92.3% | **99.4%** |
| Legitimate value disrupted | 28.8% | 67.8% | 69.8% | **52.3%** |
| Share of all payments held | 0.2% | 33.2% | 43.7% | 45.4% |
| PR-AUC of the score | 0.575 | — | — | **0.947** |
| Hypothetical cost per 1,000 payments | $466,826 | $119,990 | $93,234 | **$52,350** |

Counts on seed 11101 (4,800 fraud and 6,400 legitimate rows):
| System | Legitimate held | Legitimate blocked | Fraud allowed |
| --- | --- | --- | --- |
| wallet-policy-2 | 2,016 | 614 | 1,151 |
| Phase 11 | 1,118 | 614 | 125 |

**Review workload.** The challenger holds 898 fewer legitimate payments but more fraud payments, so the total review queue is about the same size (45% of rows in this fraud-heavy synthetic mix). Real review volume depends on the real fraud rate, which is far lower than in this simulation.

### Shift and adversarial tests

| Set | System | Fraud intercepted | Legitimate held | Fraud value intercepted | PR-AUC |
| --- | --- | --- | --- | --- | --- |
| Shifted (amounts, histories, telemetry rates) | v2 | 78.9% | 32.8% | 92.5% | — |
| Shifted | **Phase 11** | **98.1%** | **17.0%** | 99.6% | 0.950 |
| Aged mules only (adversarial) | v2 | 76.5% | 31.3% | 92.3% | — |
| Aged mules only | **Phase 11** | **94.0%** | **17.5%** | 98.4% | **0.907** (down from 0.947) |

### Calibration (base seeds)

| Score | Brier | ECE |
| --- | --- | --- |
| Challenger | 0.084 | 0.055 |
| Production supervised probability | 0.400 | 0.389 |

### Where the challenger is worse (seed 11101, against v2)

- **Legitimate holiday spending** (final-only): 100 held against 39.
- **Legitimate loan repayment** (final-only): 258 held against 220.
- **Split bills:** 27 held against 0.
- **Normal payments to a new payee:** 25 held against 12.
- **Device upgrades:** 11 held against 5.
- **Password-reset takeovers:** 3 allowed against 0.
- **Aged mules:** same-device steady theft drops from 329 to 242 intercepted, and slow split drain from 352 to 289.

### Where it is better

- **New-wallet rent:** 1 held against 400.
- **Password resets, normal payments:** 20 held against 158.
- **Login typos, normal payments:** 8 held against 163.
- **Suppliers:** 122 held against 237.
- **Bigger payments after a device upgrade:** 241 held against 364.
- **Big purchases:** 271 held against 364.
- **Final-only fraud:**
  - same-device steady theft: 329 intercepted against 20;
  - slow split drain: 352 intercepted against 46.

### Inherently ambiguous with the current signals

- big purchases and bigger payments after a device upgrade, against takeover spikes;
- paying several suppliers, against mule fan-out;
- full-balance transfers to family, which the production model itself blocks 41% of the time; neither system can lower that block.

## 5. wallet-policy-2 rule review (final seed 11101; marginal effect = removing only that rule)

| Rule | Fires on fraud | Fires on legitimate | Unique fraud intercepts | Unique legitimate holds | Telemetry needed | Recommendation (not applied) |
| --- | --- | --- | --- | --- | --- | --- |
| W1 new-wallet limit | 412 | 416 | **2** | **387** | No | **Remove**: almost no marginal security |
| W2 balance drain | 1,270 | 220 | 114 | 37 | No | Keep |
| W3 amount spike | 598 | 557 | 250 | 402 | No | Modify: low precision |
| W3B spike with new device or young recipient | 695 | 107 | 56 | 16 | No | Keep: the most precise rule |
| W4 new device, large amount | 1,121 | 358 | 223 | 228 | No | Keep or tighten |
| W5 fan-out | 169 | 271 | 161 | 254 | No | Modify: suppliers are look-alikes |
| W6 failed sign-ins | 541 | 279 | 122 | 198 | Yes | Keep, gated on telemetry |
| W7 password reset | 405 | 162 | 247 | 147 | Yes | Keep |

Rule overlap counts are in `evaluation.json` (`rule_ablation`). The added latency is negligible: all rules together run in under 0.1 ms (below). Any change would be a new versioned `wallet-policy-3`. Nothing was changed.

## 6. Adaptive decision architecture

| Action | Status |
| --- | --- |
| Allow | Supported |
| Temporary hold, then administrator release or reject | Supported (Phase 10) |
| Block | Supported: only by the frozen model or a locked sign-in |
| Manual review queue | Supported (priority queue and cases) |
| Additional customer verification (OTP or step-up) | **Not supported.** The wallet has no verified second-factor channel, so nothing was implemented. With such a channel, the challenger's middle band (for example p from 0.05 to 0.5) would be the natural step-up candidate instead of a hold. This is a proposal that would need its own validation. |

## 7. Latency and integration

**Latency** (`node web/latency-bench.mjs`, one core, history of 40):

| Configuration | p50 | p95 | p99 |
| --- | --- | --- | --- |
| Model + policy | 0.093 ms | 0.195 ms | 0.344 ms |
| With the Phase 11 shadow | 0.166 ms | 0.311 ms | 0.534 ms |

**Integration:**

- **Shadow.** `CLEARLINE_CHALLENGER=shadow` records `risk.challenger` (probability, recommendation, `enforced: false`) next to every decision. It is **off by default**.
- **Failure isolation.** A failure of the challenger is recorded and never affects the payment (tested).
- **Export.** `models/research/phase11-20261121/challenger/challenger-model.json` is checksummed, version `phase11-7d3aea78656a`, and its feature schema is checked on load.
- **Parity.** Python and Node probabilities differ by at most 7.0e-8, with 0 of 1,500 hold decisions flipping.

## 8. Phase 10 compared with Phase 11 (Phase 11 final sets)

| Dimension | Phase 10 (model + wallet-policy-2, live) | Phase 11 (challenger, shadow) |
| --- | --- | --- |
| Fraud detection | 75.8% intercepted, 92.3% of fraud value | 97.4%, 99.4% |
| False positives | 40.8% of legitimate payments held or blocked | 27.7% |
| Legitimate holds | 31.3% | 18.1% (worse on two unseen typologies) |
| Legitimate blocks | 9.6% (production model) | 9.6% (unchanged by design) |
| Decision latency, p50 | 0.093 ms | 0.166 ms |
| Review workload | 43.7% of payments held | 45.4%: fewer legitimate, more fraud |
| Payment integrity | Phase 10 guarantees | Unchanged: shadow only, tested |
| Calibration | Production probability: Brier 0.40 | Brier 0.084 (synthetic only) |
| Missing data | Rules skip silently when telemetry is absent | Explicit missing flags; W6/W7-like signals only when telemetry exists |

## 9. Real-wallet data integration plan

This plan builds on the Phase 9 data contract (`src/phase9/data_contract.py`, `label_state`).

**Inputs, from an authorized processor or wallet feed only:**

- pseudonymous wallet, device and recipient IDs, using HMAC as in the Phase 8 event contract;
- amounts in cents and currency;
- event timestamps;
- payment outcomes;
- recipient account creation dates;
- authentication events: failures, successes, resets and MFA results, if MFA is added;
- session start and end;
- confirmed fraud reports, chargebacks and dispute outcomes, each with **the date the outcome became known**.

**Point in time:**

- Features may only use events earlier than the scored payment.
- A label may be joined only after its maturity window (assumed 60 days for wallets in Phase 9).
- An unreported payment is **unlabelled, never "legitimate"**.

**Minimization:** no names, phone numbers or addresses. IP address only as a novelty flag. Recipient data limited to the ID and the account age.

**Access and retention:**

- research access through role-scoped read-only extracts;
- raw events kept for a bounded window (for example 13 months);
- deletion requests propagate;
- every extract is logged.

**Minimum before calibration:**

- 3–6 months of transfers with mature labels;
- enough confirmed takeovers per typology for recall confidence intervals;
- the outcomes of every hold;
- legal and privacy review, including Central Bank of Egypt requirements, which remain unverified.

## 10. Original study tests (prior session; current reruns in section 14)

| Command | Result |
| --- | --- |
| `npm test` | **25 passed, 0 failed, 0 skipped**: Phase 10 payment security and policy, plus the challenger shadow, which never changes decisions, isolates its own failures, makes missing telemetry explicit and refuses a tampered export |
| `pytest -q` (serving bundle) | **185 passed** |
| `FRAUD_MODEL_DIR=models/ci-candidate pytest -q` | **185 passed** |
| `FRAUD_MODEL_DIR=models/research/phase3-frozen/candidate pytest -q` | **185 passed** |
| New Python tests | `tests/test_phase11.py` (4: disjoint seeds, final-only isolation, one-shot marker and lock, hold-only authority, byte-identical regeneration) and `tests/test_web_parity.py` (challenger parity) |
| Browser | A shadow line in the decision path ("would allow", p 0.000), next to the live W1 hold; no console errors |
| Hash diff against the Phase 10 baseline | Model artifacts, model export and all `src/` and `app/` files unchanged |

## 11. Files

| Area | Files |
| --- | --- |
| New, Node | `web/features11.js`, `web/sim11.js`, `web/sim11-export.mjs`, `web/challenger.js`, `web/challenger.test.js`, `web/latency-bench.mjs` |
| New, Python | `src/phase11/study.py`, `src/phase11/export.py`, `tests/test_phase11.py` |
| Changed | `web/ledger.js` (optional shadow), `web/server.js` (`CLEARLINE_CHALLENGER`, `/health`), `web/ui.jsx` and `web/wallet.css` (shadow note), `web/parity-cli.mjs`, `tests/test_web_parity.py` |
| Evidence | `models/research/phase11-20261121/`, plus the superseded development runs v1 and v2 |

## 12. Deployment and rollback

**Live behaviour is unchanged.** No restart is needed for Phase 11.

**Optional shadow:**

1. Start the wallet with `CLEARLINE_CHALLENGER=shadow`.
2. Check that `/health` shows `challenger: shadow:phase11-7d3aea78656a`.

**Rollback:** unset the variable and restart.

**Promotion requires all of these:**

1. Mature real labels.
2. A shadow comparison on real traffic.
3. Hold thresholds recalibrated on real outcomes.
4. Independent validation.
5. A written approval.

## 13. Remaining risks

- **Synthetic labels.** The simulator encodes assumptions such as "mules are often young accounts" and "takeovers come with drains". The challenger learned these assumptions, and the aged-mule test shows its dependence on them.
- **Probability calibration** was measured on synthetic data only.
- **Look-alikes still need holds.** There is no step-up channel to replace a hold with a verification.
- **Legitimate blocks** remain at 9.6% from the frozen production model.
- **Device identity** is a cookie.
- **No independent validation** has taken place.

## 14. Completion audit and implemented readiness work — 2026-11-21

### 14.1 Scope, evidence and confirmed work

T-020 was reopened and completed for engineering that is safe without real data. No model fitting, calibration, threshold selection, final-evaluation rerun, live-policy change, production-database operation, deployment or payment execution was performed. W1 remains active. The challenger remains disabled by default and never enforces a recommendation.

All new evidence is under `models/research/phase11-readiness-20261121/`. The original `phase11-20261121/` directory, its one-shot marker and every other pre-existing model/research byte were compared with a session-start SHA-256 inventory and remain unchanged. The Phase 3–11 source locks are covered by the regression suite. `integrity-verification.json` records the comparison. There is still no Git repository, commit or diff.

Archived `evaluation.json` and its existing rows confirm the reported 97.4% base interception, 98.1% shifted interception, approximately 94.0% aged-mule interception, and lower aggregate legitimate holds than wallet-policy-2. They were inspected, not rerun, and cannot be used for further unbiased model selection. A compact transcription is in `archived-findings-verification.json`.

The reference production identity was recomputed with `python -m src.phase10.validate --skip-tests --out <new evidence file>`: **`dsi-da96871511b9fd3a`**, manifest `3c63142a5991`; checks passed and external independent review remains PENDING. Its older Phase 10 challenger still fails G2, G3, G6 and G11; nothing here overrides that result.

The Node wallet has a separate identity covering exported trees, scoring/feature sources, selected policy, ledger/session adapter, authentication source and Node version. On Node 24.12.0 at completion:

| System | Identity |
| --- | --- |
| Node wallet, wallet-policy-2 | `dsi-wallet-b2c18f74b717e350` |
| Node wallet, wallet-policy-1 rollback | `dsi-wallet-a169563749b7caa9` |
| Phase 11 Node shadow | `dsi-wallet-challenger-708f3ec07d0bc414` |

These Node identities supplement the reference DSI; they are not interchangeable. Source/runtime changes change them. `/health` now exposes both current Node identities and the challenger status. Historical records without a recorded DSI explicitly show `legacy_unrecorded`.

### 14.2 New independent-generator challenge and exploratory ablation

`web/audit11-data.mjs` does not import the development simulator. It creates 3,500 new synthetic rows (250 per scenario) with a new PRNG/seed, later dates, different histories, aged mule recipients, new legitimate recipients, spending changes, missing telemetry, password recovery, compromised familiar recipients and previously unseen social engineering.

Before generation, `src/phase11/audit.py` exclusively wrote `audit-plan.json`, including feature groups, seed, fixed threshold, source hashes and the frozen native-model hash. It then wrote `AUDIT_EVALUATION_STARTED` once. Audit sources still match that plan; the audit was not rerun. The scorer and threshold remained unchanged. New rows were never used to choose architecture, features, calibration or thresholds.

This is **independent of the training generator**, but developer-authored after reading the old findings. It is a targeted synthetic challenge, not external independent validation, an unbiased population sample, or evidence of real-world accuracy. The deliberately fraud-heavy mix has 2,000 fraud and 1,500 legitimate rows. Some paired rows have exactly the same observable features but opposite labels to expose missing intent/ownership information; these pairs are not estimates of their prevalence.

| System on the same new challenge | Fraud intercepted | Precision of interception | Legitimate held/blocked | Review share | Fraud value intercepted |
| --- | --- | --- | --- | --- | --- |
| Frozen model | 9.95% | 100.00% | 0.00% | 0.03% | 44.78% |
| Live wallet-policy-2 | 50.00% | 57.14% | 50.00% | 44.34% | 86.52% |
| W1 disabled candidate | 50.00% | 66.67% | 33.33% | 37.20% | 86.52% |
| Selective W1 candidate | 50.00% | 66.67% | 33.33% | 37.20% | 86.52% |
| Challenger, preserving model HOLD/BLOCK | **62.45%** | **71.45%** | **33.27%** | **44.29%** | **91.67%** |

The challenger has PR-AUC **0.74709**, Brier **0.33119**. No legitimate blocks occur in this particular challenge; that does not negate the original simulator's roughly 9.6% legitimate model blocks. Test mixtures differ, so comparisons across generators are descriptive, not controlled estimates of improvement.

Findings:

- **Recipient age:** 35.48% of the original model's training gain is assigned to recipient age. Development generation gives mule and legitimate recipients different age distributions despite overlap. Across five fixed grouped permutations, age permutation reduces new-challenge PR-AUC from .7471 to mean **.6938**. Setting every recipient age to 2,000 days lowers interception to **50.5%**. This is material dependency, not proof that recipient age alone explains everything.
- **Exposure:** grouped permutation of balance/exposure/fan-out features lowers mean PR-AUC to **.6420** and interception to **55.05%**. Other grouped permutations (authentication, relationships, devices) and all individual feature diagnostics are retained in `independent-audit/audit-results.json`. Permutation/occlusion can create unrealistic feature combinations; these are fixed-model sensitivity analyses, not retrained ablation candidates or deployment choices.
- **Synthetic leakage and correlations:** scenario names, labels and profile names are not included in the model vector. Exact train/validation feature-vector overlap is zero. These checks do not establish absence of all leakage. The simulator makes attack setup transfers `learn: 1`, simplifies balance/history relationships and labels fraud by generation recipe. The model can learn those recipes. Superseded v1's near-perfect PR-AUC already resulted from disjoint age/session distributions; v3 still contains useful class shortcuts.
- **Temporal separation:** seed-disjoint simulated cases are not a chronological customer holdout. Original train/validation/final dates overlap. No explicit future outcome is fed into the frozen features, but the original experiment does not establish deployment-time generalization or new-customer independence. The new pipeline enforces both event-time and observation-time constraints.
- **Password reset:** the archived final has three allowed reset takeovers versus zero under v2. The new aged-recipient reset pairs intercept 100% of takeovers but also disrupt 100% of identical legitimate recovery payments. It does not resolve customer protection after password recovery.
- **Unseen fraud:** ordinary-looking social engineering, small aged-mule theft and compromised known-recipient payments are each **0/250 intercepted** in the new challenge. Both systems lack the evidence needed to distinguish the matched legitimate payments.
- **Legitimate spending changes:** 249/250 salary-change large payments are held by the challenger; v2 holds 250/250. Better rent handling does not establish safe handling of changing customer behavior.
- **Missing telemetry:** masking authentication raises legitimate disruption from 33.27% to **49.13%**. Masking authentication and recipient age together raises it to **65.40%**, while recall rises to 86.95% through more holds. Missing input is not evidence of fraud, and apparent recall improvement can conceal severe customer disruption. Device identity remains a cookie, and verified second-factor evidence is absent.

The native Python model and Node scorer agree on the challenge within **5.86e-7**, including Node's six-decimal recording. The separate unrounded validation parity test is more precise (below).

### 14.3 W1 ablation and rollback-safe candidates

Reading the existing final seed 11101 rows reproduces W1's marginal counts exactly: **387 uniquely held legitimate payments and 2 uniquely intercepted fraud payments**. This is exploratory reuse of inspected final labels, not fresh validation. It does not justify a live removal.

`web/policy-candidate.js` implements two explicit, never-enforced versions:

- `wallet-policy-3-w1-disabled-candidate`: remove only W1; retain other v2 rules and model HOLD/BLOCK.
- `wallet-policy-3-w1-selective-candidate`: retain W1 only with a new device, a young/unknown recipient and at least 50% balance exposure, in addition to its existing cold-start/amount trigger. These are predeclared experimental constants, not validated limits.

`CLEARLINE_W1_CANDIDATE=disabled|selective` records the selected comparison when challenger shadow is enabled. Default is `off`. Neither version is in the live `POLICIES` allow-list. The monitor marks this experiment unavailable when wallet-policy-1 is active, rather than reconstructing v1's stronger rules incorrectly. The two candidates coincide on this challenge; broader distinguishing evidence is required. Rollback is flag removal and restart, without editing policy or replaying payments.

### 14.4 Implemented shadow comparison monitor

Each eligible scored payment stores a minimized comparison inside its existing `risk.challenger` audit metadata: production/model and challenger identities, model risk and decision, live policy/decision/rules, probability, raw and effective challenger recommendations, missing inputs, timestamp, live-scoring and shadow latency, scoring failure code, optional W1 candidate and `enforced: false`. The monitor adds the opaque transaction reference and **current actual payment outcome** by reading the payment row. Later administrator release/rejection therefore changes the outcome displayed, without rewriting the original recommendation or adding a financial entry.

No customer names, wallet identifiers, addresses, devices, passwords, free-text notes or exception messages are copied into monitor records. Country absence is flagged without storing a location. Locked sessions are ineligible; credits, duplicate request replays and rolled-back exercises do not create new evaluations. Failures, invalid results and scorer identity mismatches are recorded without deciding the payment. Challenger load failure leaves the serving wallet available and exposes `shadow:unavailable`, not a successful challenger load.

Administrator-only `GET /api/analyst/shadow` and the **Shadow monitor** tab show total/successful/failed evaluations; raw agreement/disagreement and effective agreement; all three requested mismatch counts; model/challenger score histograms; missing rates; scoring and monitor failures; p50/p95/p99 latency; identities; and the latest 100 references/outcomes. A model BLOCK is preserved in the effective recommendation even when raw challenger output is ALLOW. Failures are excluded from agreement denominators. Legacy missing metadata is explicitly unknown. Historical records remain visible after disabling the shadow.

**Agreement does not establish correctness. Payment outcomes are not fraud labels.** Both statements appear in the UI. Live latency is the existing scoring interval, not whole HTTP/ledger latency; shadow latency includes monitoring/scoring. Counters for unexpected monitor exceptions are process-local; per-payment failure records persist. Aggregation scans the local database and is intended for the current demonstration volume, not a bank-scale analytics service. Inline shadow shares process resources and does not provide hard CPU isolation.

Synthetic CPU benchmark, 3,000 iterations with 40 history entries, Node 24.12.0: live p50/p95/p99 **.070/.115/.184 ms**; live plus monitor **.136/.214/.313 ms**. This excludes network, database contention and queueing and is not an operational SLA.

### 14.5 Real-data pipeline implemented and tested with synthetic fixtures

`src/phase11/real_validation.py` reads a minimized authorized JSON extract and invokes `web/real-validation.mjs` offline. The Node adapter uses the exact frozen feature code and hash-checked challenger, never opens a wallet database, and never calls a payment endpoint. Reports retain the input hash, adapter source hashes, scoring identities, split configuration, missing counts, label states, exclusions and cohort metrics.

- Provenance must be `synthetic_fixture` or `authorized_real`; the latter requires an authorization reference. This is an operator attestation, not proof of legal authorization. Inputs use pre-pseudonymized 16–64-character hex identifiers; upstream HMAC key custody is outside this tool. Unknown fields are rejected. A hex string alone cannot guarantee de-identification.
- Historical behavior uses strictly earlier events observed before the payment. Equal-time and future events are excluded. Prior authorization outcomes affect trusted history only after they were known; final fraud labels never rewrite historical features. Current authorization outcomes, issuer codes and labels never enter current-event model features.
- Authentication failures, session age, password resets and recipient creation dates are filtered by availability time. Missing coverage is explicit. An hour of authentication coverage cannot establish absence of a reset over 30 days; partial reset coverage yields the existing `-1` sentinel.
- Phase 9 `label_state` is reused. Both classes require 60-day wallet maturity and a confirmed non-conflicting outcome. Unknown, pending, conflicting and immature outcomes never become legitimate negatives. Training labels must be known by the split cutoff; test labels by the declared `as_of`.
- Training events precede a default 60-day embargo; test events follow the cutoff. Delayed events are reported and excluded from scoring rather than reconstructed using later information. This strict adapter expects decision-time snapshots; an operational feed must retain their original observation times and actual pre-decision balances.
- Money is integer hundredths of the source currency; non-USD rows require a positive Decimal FX rate with causal effective/known timestamps. Native minor units must be adapted to that contract upstream. Both historical amounts and current balances use causal rates. Missing/future quotes are rejected, not fabricated.
- Coarse consumer/business/unknown and currency cohorts are reported separately. Empty denominators remain null. Missing-data counts are separate from label eligibility. Output creation is exclusive, preventing accidental overwrite of an inspected report.

Executable fixture and results: `real-contract-synthetic-fixture.json`, `real-pipeline-verified-fixture-results.json`, `pipeline-final-execution.txt`. Four invented payments yield one mature training fraud and one mature test legitimate example; two are excluded. These are software fixtures, not performance estimates. No authorized real feed was available, so real validation remains blocked on T-013/T-012. Large-volume ingestion, clustered confidence intervals, empirical label-maturity calibration, upstream identity/FX guarantees, independent review and operational approval remain necessary.

Example offline execution (always choose a fresh output path):

```powershell
.\.venv\Scripts\python.exe -m src.phase11.real_validation `
  --input models/research/phase11-readiness-20261121/real-contract-synthetic-fixture.json `
  --out models/research/phase11-readiness-20261121/operator-fixture-run.json `
  --cutoff 2026-07-01T00:00:00Z --as-of 2026-11-01T00:00:00Z
```

### 14.6 Objective deployment gates and assessment

Executable, non-promoting criteria are in `src/phase11/gates.py`; `deployment-gates-assessment.json` records this session's assessment. Missing/invalid evidence fails closed. Every result has `promotion_authorized: false`, including a hypothetical complete set of passing evidence.

| Transition | Candidate criteria |
| --- | --- |
| Offline engineering → controlled shadow | Verified identities/frozen hashes; zero regression failures, parity decision flips, fixture temporal leaks or unknown-as-legitimate labels; default-off, non-enforcing shadow; payment integrity, failure isolation and admin access tests pass; zero observed critical incidents in the scoped test environment |
| Controlled shadow → restricted pilot | Authorized real feed; independent and risk sign-offs; approved thresholds; ≥30 days shadow, ≥100,000 mature test payments, ≥200 confirmed frauds; recall ≥90%, recall 95% CI lower bound ≥85%, precision ≥20%; FPR and legitimate disruption ≤1%; review share ≤2% with staffed capacity and no backlog beyond SLA; fraud value intercepted ≥95%; decision latency p95 ≤50 ms / p99 ≤100 ms; scoring failures ≤0.1%; required telemetry missing ≤1%; score PSI ≤.20; critical-cohort recall deterioration ≤5 percentage points; zero critical security incidents or payment/ledger integrity violations; successful rollback drill |
| Restricted pilot → production | All earlier criteria sustained; ≥90 pilot days and ≥1,000,000 mature pilot payments; production risk, legal/privacy and operational-owner sign-offs; incident-response drill passed |

These are **proposed measurement thresholds**, not calibrated business limits or approved risk appetite. Definitions, sampling confidence/cluster structure, review SLA, typology/cohort coverage, drift reference, pilot exposure cap, consent and stopping rules require real-world validation and operational risk approval. The prototype cannot establish their adequacy. Any financial-integrity violation, critical incident, revoked approval or loss of telemetry beyond the approved limit must stop a future pilot under its approved runbook; this implementation does not create an enforcing pilot.

**Assessment:** offline engineering and controlled-shadow safety criteria pass on local synthetic tests. Restricted pilot and production fail: no real mature population, external sign-off, approved thresholds or operational duration evidence. The model's synthetic stress failures are additional reasons to withhold promotion. No automated promotion path was added.

### 14.7 Exact tests executed in this completion session

| Check | Execution evidence and result |
| --- | --- |
| Original Node regression | `node-baseline.txt`: **25 passed, 0 failed/skipped** |
| Baseline Python, serving | `baseline-models.txt`: **185 passed, 67.10 s** |
| Baseline Python, ci-candidate | `baseline-models-ci-candidate.txt`: **185 passed, 65.71 s** |
| Baseline Python, Phase 3 | `baseline-models-research-phase3-frozen-candidate.txt`: **185 passed, 63.26 s** |
| Expanded Node regression | `node-final.txt`: **36 passed, 0 failed/skipped** |
| Expanded Python, serving | `final-models.txt`: **203 passed, 68.46 s** |
| Expanded Python, ci-candidate | `final-models-ci-candidate.txt`: **203 passed, 66.83 s** |
| Expanded Python, Phase 3 | `final-models-research-phase3-frozen-candidate.txt`: **203 passed, 66.16 s** |
| Focused Phase 11/pipeline/parity | `final-focused-python.txt`: **25 passed** (18 readiness + 4 original Phase 11 + 3 parity) |
| Latest monitor-specific rerun | `monitor-tests.txt`: **11 passed**; includes rollback-policy candidate isolation |
| Explicit parity output | `parity-final.txt`: **3 passed**; production scores/components max gap **0**, **0/600** decision mismatches; features max gap **2.2737e-13** over 960 attempts; challenger raw probability max gap **7.0100e-8**, **0/1,500** threshold flips |
| Payment integrity and isolation | Included in Node regression: conservation, insufficient funds, replay, fail-closed serving, holds/release/reject, locked/reported sessions, shadow on/off equality, throwing/invalid/mismatched shadow scorers, monitor exceptions, legacy metadata and real byte-tamper rejection. Python full suites include `test_shadow.py` and `test_phase8_infra.py` |
| Browser/admin | Disposable fixture database; admin tab and current outcome verified; default desktop and 390 px layouts; table overflow contained; no console errors; endpoint 401 anonymous/403 customer/200 admin tested. `browser-verification.json`. Browser logout was attempted but completion was not observed; HTTP logout regression passed. Fixture server stopped afterward |
| Build | `build.txt`: **Vite build passed** |
| Source/artifact integrity | `integrity-verification.json` and Phase 10 validator: protected changes **[]**, original final marker unchanged, new audit plan sources match |

The three full matrices preceded final additive identity/metadata refinements; subsequent focused Python and Node tests cover those paths. Early monitor test assumptions were corrected to respect the existing velocity model and the existing 401 rejection of revoked sessions; financial behavior was not weakened to make tests pass. No Docker/deployment or real-traffic validation was performed in this session.

### 14.8 Code changes

| Area | Files |
| --- | --- |
| New shadow monitor/UI and W1 experiment | `web/shadow-monitor.js`, `web/shadow-dashboard.jsx`, `web/shadow-monitor.test.js`, `web/policy-candidate.js` |
| New audit | `web/audit11-data.mjs`, `src/phase11/audit.py` |
| New offline adapter/gates | `web/real-validation.mjs`, `src/phase11/real_validation.py`, `src/phase11/gates.py`, `tests/test_phase11_readiness.py` |
| New disposable validation tools | `tests/preview_phase11.mjs`, `tests/benchmark_phase11_monitor.mjs` |
| Changed operational files | `web/challenger.js` (identity and vector-length checks), `web/ledger.js` (audit metadata and read-only monitor), `web/server.js` (safe shadow load, identities and staff endpoint), `web/ui.jsx`, `web/wallet.css`, `web/wallet.test.js`; rebuilt `dist/` |
| Documentation/evidence | This existing Phase 11 report, `DECISIONS.md`, `STATE.md`, `TASKS.md`, `HANDOFF.md`, decision-system registry; new evidence directory above |

No new dependency was added. Frozen model, export, policy and study sources were not edited.

### 14.9 Safe enablement and rollback

Keep the existing wallet process/database unchanged during acceptance. Use an explicitly separate demo/staging database with synthetic accounts and no real money. In a new PowerShell session, from the repository root:

```powershell
$env:CLEARLINE_DB = 'data/phase11-controlled-shadow-demo.db'
$env:CLEARLINE_PORT = '8502'
$env:CLEARLINE_CHALLENGER = 'shadow'
$env:CLEARLINE_W1_CANDIDATE = 'off'   # optional read-only comparison: disabled or selective
npm start
```

Provision only fixture accounts into that separate database with the existing account-management tool. `/health` must show `shadow:phase11-7d3aea78656a` and a non-null challenger identity, with policy `wallet-policy-2`. `shadow:unavailable` means shadow loading failed; the live service being healthy does not validate the challenger. Sign into the admin UI and open **Shadow monitor**. Inspect failures, missing telemetry and disagreement using synthetic transfers; do not interpret disagreement as accuracy or execute real payments.

For an approved future mirrored real feed, first satisfy authorization/privacy, observation-time contract, transport isolation, retention and operator ownership requirements. No real feed, deployment or review capacity is available here.

Rollback: stop the demo/staging process, remove `CLEARLINE_CHALLENGER` and `CLEARLINE_W1_CANDIDATE`, and restart against the same approved demo/staging database. `/health` must show challenger `off`. Historical comparisons remain readable; no tables, records, holds or ledger entries are removed/released/replayed. Removing only the W1 flag disables that comparison. The active wallet-policy-2 and production model remain unchanged throughout. No production change is approved by this report.
