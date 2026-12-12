# Fraud detection remediation report

**Date:** 2026-11-21. **Agent:** Claude Code. **Task:** T-027. **Decision:** D-032.

**Evidence:** `models/research/remediation-20261121/`.

> **Simulation results are labelled as such throughout.** No authorized real-wallet outcome data exists, so no result here establishes real-world effectiveness.

**Production is unchanged:**

- model `3c63142a5991` / `dsi-da96871511b9fd3a`;
- wallet-policy-2 (`dsi-wallet-b2c18f74b717e350`) and rollback policy 1;
- W1 and thresholds;
- the fast-inference flag stays off.

The only serving-code change is the gateway write gate (problem 7). It changes no decision and can be switched off.

## Status of the 12 problems

| # | Problem | Status |
|---|---|---|
| 1 | Normal-looking fraud passes | **IMPROVED BUT NOT RESOLVED.** Seasoned-mule takeovers are now detectable. Moderate scams are partly detected, and are indistinguishable when they mimic purchases. |
| 2 | Large genuine transfers rejected | **IMPROVED BUT NOT RESOLVED.** Root cause traced; non-enforcing alternatives quantified. Any policy change requires authorization. |
| 3 | Cold-start failure | **FIXED AND VERIFIED** (research and shadow scope): history-maturity eligibility plus retraining with short-history customers |
| 4 | Merchant false positives | **IMPROVED BUT NOT RESOLVED.** Repeat-buyer friction fixed; first purchases from new sellers remain indistinguishable; new-merchant friction regresses slightly. |
| 5 | Sign-in and takeover context | **FIXED AND VERIFIED** for available signals (propagation and causality tested; duplicate events fixed). Absent signals: **REQUIRES AUTHORIZATION.** |
| 6 | Beneficiary-change intelligence | **REPRODUCED — BLOCKED.** No beneficiary-detail events exist in the wallet. |
| 7 | SQLite contention | **FIXED AND VERIFIED** (single process): 0 database-busy failures, p99 cut 6.7–9.2×. Trade-off: reference-path throughput −21%. |
| 8 | Fast inference disabled | **FIXED AND VERIFIED** (parity and safety re-verified). Activation: **REQUIRES AUTHORIZATION.** |
| 9 | Simulator overfitting | **IMPROVED BUT NOT RESOLVED.** Independent variants built; the Phase 17 candidate was shown to overfit; real-world gap remains. |
| 10 | No real-wallet validation | **REQUIRES AUTHORIZATION.** The read-only procedure is implemented and tested; synthetic data cannot close the gate. |
| 11 | Independent validation | **REQUIRES AUTHORIZATION.** Model cards, monitoring and evidence list are prepared below; human approvals pending. |
| 12 | Preservation and reproducibility | **FIXED AND VERIFIED.** Git state, ignore rules, secrets gate and protected hashes verified. No commit was made (requires authorization). |

## Problem 7: SQLite contention under concurrency

**Reproduced.** The gate was switched off and the Phase 16 profile run again (32 threads, 3,200 valid and 320 malformed requests): 42 (reference path) and 7 (fast path) `503 Database temporarily unavailable`, with p99 6.3–8.0 s and a maximum of 12.6 s.

**Root cause.** `/score` runs the profile read, ordering guard, scoring, SHAP and writes in one `BEGIN IMMEDIATE` transaction. That is required for atomicity and the ordering check. The 32 waiters each poll SQLite's busy handler independently. That polling is not FIFO, so some requests starve past the 10 s busy timeout. The fast path shortens transactions but cannot fix the unfair queueing.

**Fix.** `app/storage.py` adds `WriteGate`:

- in-process FIFO admission for write transactions: waiters queue on an event instead of polling;
- the gate covers only the transaction, not opening the connection;
- the same timeout and the same 503 when it expires;
- the SQLite busy timeout still covers other processes;
- rollback: `FRAUD_DB_WRITE_GATE=0`.

It does not change transactions, ordering checks, idempotency or any decision.

**Results** (isolated disposable gateways; files `gateway-stress-before-gate-off.json` and `gateway-stress-after-gate-on-v2.json`):

| Path | 503 before → after | p99 before → after | max before → after | Throughput before → after |
|---|---|---|---|---|
| Reference | 42 → **0** | 7.95 s → **1.18 s** | 12.65 s → 1.33 s | 44.7 → 35.2 req/s |
| Fast | 7 → **0** | 6.29 s → **0.68 s** | 12.57 s → 0.79 s | 86.0 → 95.5 req/s |

In both configurations, every check passed on both paths:

- duplicate storm: 48 identical requests produce one stored event and identical answers;
- conflicting reuse: one winner, the rest 409;
- ordering: 200, 409, 200;
- malformed requests: 422.

**The cost.** The median rises (reference 21 ms → 991 ms, fast 12 ms → 353 ms), because 32 closed-loop clients now wait their turn instead of some starving. Reference-path throughput falls 21%, most plausibly because each flagged payment's alert-delivery write (0.2 s budget) now queues fairly. On timeout an alert stays in the outbox for retry; it is never lost.

**Remaining limit.** The gate is per process. Several gateway workers would still contend through SQLite. A server database (PostgreSQL) or a single writer process would be needed. It was not implemented: no driver is installed, no server exists, and adding a dependency needs a recorded decision. Live-database migration was not attempted.

**Tests:** `tests/test_remediation_storage.py`:

- FIFO admission order;
- timeout fails like a locked database and leaves no residue;
- 32 threads × 320 read-modify-write transactions with no lost update;
- the gate can be disabled.

The API suites also pass with the gate off.

## Problem 8: fast inference

Re-verified on current code (`fast-inference-recheck.json`, 5,000 rows):

- reference p50 9.20 ms, fast scorer 0.40 ms;
- **0 decision and 0 full-result mismatches**.

`tests/test_phase15.py` passes under all three bundles. It covers:

- parity;
- boundary recheck;
- non-finite input raising the same error;
- evaluator fallback;
- start-up failure returning 503;
- full API response parity;
- 80-way concurrency;
- the analyst-only telemetry endpoint.

The flag remains default-off, and `repo_check` fails if any deployment file enables it. With the write gate, the fast path now also has the best tail latency under load (above).

## Problem 3: cold start

**Root cause.** Phase 17 candidates were trained only on customers with at least 5 weeks of observed history, so any short history looked anomalous.

**Fix:**

- `src/remediation/eligibility.py`:
  - **NEW:** no observed approved payment.
  - **SPARSE:** some history, but below the rule.
  - **MATURE:** at least *N* observed approved payments, spanning at least *D* days, with the key history features present (count, span and completeness, not days alone).
  - Ineligible payments keep the production decision.
- *N* and *D* were chosen on development data: the most permissive rule under which the candidate flags no more genuine payments than production on the same payments. G1's rule is 8 payments over 7 days.
- New candidates were retrained on a fresh simulator variant in which about 35% of customers join mid-period (`web/sim-remediation.mjs`).

**Results** (untouched realistic seeds 1811–1813, 8,347 payments, all weeks):

| Candidate | Legit flagged: NEW tier (ungated) | SPARSE | MATURE | Eligible share |
|---|---|---|---|---|
| Phase 17 D1 (frozen) | 59.5% (all tiers 24.4%) | 36.3% | 13.0% | no rule qualifies, so 0% eligible |
| **G1** (retrained) | 6.2% | 1.4% | 0.9% | 57.5% (42.5% fall back to production) |
| G3 (logistic) | 1.1% | 3.6% | 0.8% | 75.2% |

**With gating, new and sparse customers see exactly production's behaviour.** Their disruption equals production's: 3.6% for new, 1.2% for sparse.

## Problems 1, 4, 9: fraud intelligence on untouched data (simulation)

**Protocol:**

1. Fresh development seeds 1801–1804; untouched test seeds 1811–1813.
2. Independent variants:
   - **seller-heavy** (1821–1822): 60 extra merchants, 3–15 genuine buyers each;
   - **overlap-adversarial** (1831–1832): moderate scams re-parameterized to look like genuine purchases.
3. Fixed hyperparameters. Thresholds matched to production's disruption on development data. Freeze at 19:30:20Z, then a one-shot evaluation (`FINAL_EVALUATION_STARTED`).

**Candidates:**

| ID | Inputs | Algorithm |
|---|---|---|
| G1 | single-wallet behavioral + relationship + history span | XGBoost |
| G2 | G1 without recipient account age | XGBoost |
| G3 | G1 features | logistic regression |
| B | production's 22 features, refit | XGBoost |
| R | rule: first payment to a young account | rule |
| D1 | Phase 17 frozen candidate, unchanged | — |

### Untouched realistic seeds (411 fraud, 7,936 genuine)

Gated means the candidate decides only for mature histories; production decides otherwise.

| System | PR-AUC (window) | Fraud recall | Genuine disruption (all weeks) | Fraud value stopped |
|---|---|---|---|---|
| A production | 0.811 | 0.774 | 1.26% | 97.8% |
| **G1 gated** | 0.955 [0.934, 0.968] | **0.927** | **1.16%** | 99.2% |
| G3 gated | 0.960 [0.943, 0.974] | 0.939 | 1.13% | 99.3% |
| B gated (refit) | 0.934 [0.913, 0.953] | 0.905 | 1.26% | 99.0% |
| G2 gated (no recipient age) | 0.957 | 0.920 | 1.32% | 99.0% |
| D1 ungated | 0.881 | 1.000 | **24.4%** | 100% |
| R rule (ungated) | 0.213 | 0.594 | 10.2% | 74.9% |

**G1 gated against production (paired cluster bootstrap):**

- recall +9.6 to +21.5 points;
- disruption −0.8 to −0.1 points.

This is the only result in the project's history that improves both at once on held-out data. It is still simulation.

### Variants

| Variant | Production recall / disruption | G1 gated | G3 gated |
|---|---|---|---|
| Seller-heavy | 0.767 / 1.31% | 0.941 / 1.48% (disruption change −0.2 to +0.8 pt) | 0.937 / 1.70% (**+0.2 to +1.4 pt**, a regression) |
| Overlap-adversarial | 0.772 / 1.39% | 0.888 / 1.41% | 0.922 / 1.23% |

### By failure mode

Share flagged on the realistic seeds; seller-heavy and overlap in brackets.

| Scenario | Production | G1 gated | Verdict |
|---|---|---|---|
| Seasoned-mule takeover | 0.04 (0.00 / 0.00) | **0.82** (0.91 / 0.64) | distinguishable: device first seen minutes ago + never-paid recipient |
| Moderate scam | 0.08 (0.12 / 0.00) | 0.38 (0.38 / **0.12**) | **largely indistinguishable.** It collapses when the scam mimics a purchase. |
| Large rent or tuition to a known contact | 1.00 (0.93 / 0.93) | **0.26** (0.13 / 0.43) | relationship history separates it |
| First purchase, new seller | 1.00 (1.00 / 1.00) | 1.00 (0.94 / 1.00) | **indistinguishable** without merchant metadata |
| Repeat purchase, new merchant | 0.02 (0.00 / 0.01) | 0.03 (0.04 / 0.03) | near production |
| Password reset, then pay | 0.61 (0.62 / 0.80) | 0.39 (0.38 / 0.33) | improved |
| Other fraud (6 scenarios) | 0.90–1.00 | 0.90–1.00 | unchanged |

### What the evidence does and does not show

1. **G1 beats refitting the old feature set,** but modestly. Its PR-AUC interval [0.934, 0.968] overlaps B's [0.913, 0.953], and its recall is 0.927 against 0.905. Most of the gain is single-wallet relationship and device signals.
2. **Phase 17's D1 does not survive a population shift.** It flags 24–29% of genuine payments on every new variant. That candidate is **withdrawn from shadow eligibility.**
3. **Removing recipient age (G2) backfires:** about 20% of new customers' genuine payments are flagged ungated.
4. **Logistic G3** has the best overall numbers on the realistic seeds but regresses on the seller-heavy mix.
5. **Calibration** (expected calibration error in the evaluation window) is recorded per candidate in `evaluation.json`.

## Problem 2: large genuine transfers (root cause and non-enforcing alternatives)

**Decision-path trace** (`false-rejection-trace.json`, untouched seeds). Of 100 genuine payments stopped:

- **All 40 declines come from the model alone** (BLOCK with no wallet rule): 21 large payments to known contacts, 18 first purchases from new sellers, 1 split bill. This is the amount cliff (Phase 16: 8× gives ALLOW at 0.22, 15× gives BLOCK at 0.80).
- **All 60 holds come from wallet rules:** W1 cold start 23, W7 recent reset 18, W6 failed sign-ins 11, W3B 5, W5 fan-out 2, W3 1.

**Decision simulator** (`src/remediation/policy_sim.py`, non-enforcing). Outcome assumptions, all unverified:

- step-up stops a takeover attacker without the second factor;
- step-up does not stop an authorized-push scam, where the victim passes;
- step-up does not stop a hijack on the victim's own device.

| Policy (realistic untouched seeds) | Fraud stopped | Fraud value lost | Genuine declined | Held | Step-up | Any friction |
|---|---|---|---|---|---|---|
| P0 production | 77.4% | 2.2% | 0.50% | 0.76% | — | 1.26% |
| P1 hold, not decline, model-only BLOCKs to established recipients in a clean sign-in context | 77.4% | 2.2% | **0.39%** | 0.87% | — | 1.26% |
| P2 as P1, with step-up instead of hold | 77.4% | 2.2% | 0.39% | 0.76% | 0.11% | 1.26% |
| P3 production + G1-gated holds | **92.7%** | 0.8% | 0.50% | 1.06% | — | 1.56% |
| P4 P1 + G1-gated holds | 92.7% | 0.8% | 0.39% | 1.17% | — | 1.56% |
| P5 P2 + G1-gated step-up | 91.0% | 1.1% | 0.39% | 0.76% | 0.42% | 1.56% |

In this simulator, **P1 and P2 convert about 22% of genuine declines into recoverable holds or step-ups with no loss of fraud interception.** They never convert a rule-based decline, never act on an unknown device, a failed sign-in or a recent reset, and never produce ALLOW (tested).

**None is enabled.** They need:

- risk-owner approval;
- a customer recourse process;
- validation against real fraud outcomes, in particular that fraud to *established* payees (invoice redirection) is rare.

## Problem 5: sign-in and takeover context

**Audit:**

- **Wallet:** the ledger's `authContext` already propagates failed sign-ins in the hour before session start (W6), recent password resets (W7) and session age from its own tables. Device and IP reach features (`is_new_device`, `is_new_ip`). End-to-end propagation is tested in `web/payments.test.js`.
- **Sign-in country:** **not observed** (the wallet records ''), so production's takeover pattern cannot fire. It is not fabricated.

**Defect found and fixed in the research path.** A contract extract can repeat or reorder authentication events, and the Phase 17 engine counted a repeated failure twice. `src/remediation/data.py` (`canonical_auth_events`) deduplicates exact repeats, keeping the earliest observation, and orders them.

**Tests:**

- duplicated and reordered events are counted once (without canonicalization the count inflates);
- events observed after the payment are not used;
- missing coverage gives NaN;
- with no device signal, the eligibility gate falls back to production. G1's recall then equals production's, 0.774, with no friction increase.

**Not available without authorization:** sign-in country, IP reputation, device attestation.

**A finding from the realistic simulator.** W6 now produces genuine holds (11 on the untouched seeds) because genuine customers mistype passwords. Phase 16 could not see this, because only attackers failed sign-ins.

## Problem 6: beneficiary changes

**Audit.** Wallet recipients are internal wallet accounts identified by an immutable username. There is no beneficiary bank account, payee name or payment-details record, and no event when a payee's details change.

`wallet-extract-v3` has no such field either. A point-in-time beneficiary-change feature **cannot be built without inventing events**, so none was built.

**Required from outside this wallet:**

- payee-detail change events (a new event type in the wallet, if bank payees are added);
- confirmation of payee from the payment scheme;
- a processor or bank view of the recipient account.

## Problem 10: real-wallet validation readiness

**Procedure:** `src/remediation/real_eval.py`. It reads the extract only and:

1. validates and ingests it through the Phase 15 pipeline (quarantine, manifest, retention);
2. assigns point-in-time label states (unknown stays unknown, immature rows are excluded);
3. reports coverage, then metrics on confirmed labels only, for any decision source.

**Gate states:**

- `BLOCKED_NOT_AUTHORIZED_REAL_DATA`: any non-`authorized_real` provenance. **Synthetic data cannot close the gate.**
- `BLOCKED_INSUFFICIENT_MATURE_LABELS`: fewer than 30 confirmed fraud or legitimate labels.
- `EVIDENCE_COLLECTED_PENDING_INDEPENDENT_REVIEW`: there is no automatic pass.

All three are tested.

**Field mapping:** `src/fraud_detection/data/contract.json` and `docs/phase17/FEATURE-AVAILABILITY-AUDIT.md`.

## Problem 11: model cards and validation requirements

### Card: production `3c63142a5991` + wallet-policy-2

| Field | Content |
|---|---|
| Intended use | Real-time scoring of wallet transfers in the demo wallet and the reference gateway |
| Training data | Repository synthetic data (Phase 3), not wallet outcomes |
| Strengths (simulated) | Large sudden drains; takeovers with failed sign-ins or resets (W6, W7); fan-out (W5) |
| Measured weaknesses (simulated) | Model-only declines of large genuine payments; seasoned-mule takeovers 0–4%; moderate scams under 12%; first purchases from new sellers stopped |
| Rollback | wallet-policy-1 (`CLEARLINE_POLICY`) |

### Card: G1, single-wallet candidate, research and shadow only

| Field | Content |
|---|---|
| Inputs | 22 single-wallet point-in-time features (`features.BEHAVIORAL + RELATIONSHIP + hist_span_days`) from the contract extract |
| Artifact | XGBoost JSON in `models/research/remediation-20261121/frozen/` (hash-verified, no pickle) |
| Eligibility | ≥8 observed approved payments spanning ≥7 days, with key features present; otherwise production decides |
| Intended use | Non-enforcing shadow comparison only |
| Not intended for | Enforcement; customers with short histories; processor-wide data; merchants without metadata |
| Dataset compatibility | Phase 15 contract `wallet-extract-v3` with device IDs, authentication events and coverage, recipient creation time, and authorization outcomes |
| Known limitations | Moderate scams; first purchases from new sellers; new-merchant friction up to +3.7 points (seller-heavy); reverts to production without device data |

### Monitoring requirements (for any shadow run)

- **Disruption and recall by segment:** history tier, recipient kind, relationship, size, and new vs existing customer.
- **Eligibility share** and the share of payments falling back to production.
- **Missing rates** per feature.
- **Production and shadow agreement.**
- **Latency and failure counters.**
- **Label maturity and coverage** (from `real_eval`).

### Rollback and incident response

- **Shadow:** stop the shadow job. Nothing enforces, so nothing needs reverting.
- **Write gate:** `FRAUD_DB_WRITE_GATE=0`.
- **Fast inference:** unset `FRAUD_FAST_INFERENCE` (see `docs/phase15/ROLLBACK-PLAN.md`).
- **Wallet policy:** wallet-policy-1.

### Pending approvals (none granted)

- independent model validation by a non-developer;
- risk owner (any hold, step-up or decline change);
- privacy (any new sign-in or device signal);
- legal and compliance (CBE, consumer protection);
- customer-impact review.

## Problem 12: preservation and reproducibility

| Check | Result |
|---|---|
| Git | Local `main`, **no commits, no remote**; nothing committed or pushed |
| `.gitignore` | Research evidence (`models/research/`), databases, backups, private data and keys are ignored (`git check-ignore` verified); new source and tests are trackable |
| Secrets and paths gate | `src.phase15.repo_check`: 0 problems in 332 files |
| Protected hashes | The 65-file lock is unchanged |
| Hash diff since the start of this task | 3 files changed, all intended: `app/storage.py`, `src/phase16/gateway_stress.py` (additive `--write-gate` option), `tests/conftest.py` |
| Cleanup | Only caches under protected research and data roots exist (git-ignored); no safe deletion warranted; nothing deleted |

## Tests executed (this task)

| Suite | Result |
|---|---|
| Python, full suite: serving, `ci-candidate`, `phase3-frozen` | **314 passed** each (298 earlier + 16 new) |
| API, fast-inference and hardening suites with `FRAUD_DB_WRITE_GATE=0` | 31 passed |
| Node wallet suite (concurrency, duplicates, drain race, rollback policy, shadow tamper) | 45/45 |
| Vite build | passed |
| Phase 13 verify, Phase 17 verify, remediation verify | `FROZEN_INPUTS_OK`, `FROZEN_ARTIFACTS_OK`, `REMEDIATION_FROZEN_OK` |
| Gateway stress, before and after (two runs after) | as above |
| Fast-inference re-check | 0 mismatches |

**Existing tests covering the requested end-to-end cases:**

- artifact corruption: `test_manifest_failure_precedes_deserialization`, plus the challenger and Sentinel tamper tests;
- shadow isolation: `tests/test_shadow.py`, `web/shadow-monitor.test.js`;
- out-of-order and duplicate requests: `tests/test_api.py` and the stress harness;
- rollback: `web/payments.test.js`.

## Reproduction

```powershell
node web/sim-remediation.mjs --seed 1801 --variant realistic --out <new folder>
```

```powershell
.\.venv\Scripts\python.exe -m src.remediation.study verify
```

```powershell
.\.venv\Scripts\python.exe -m src.phase16.gateway_stress --write-gate off --out <new file>
```

```powershell
.\.venv\Scripts\python.exe -m src.phase16.gateway_stress --write-gate on --out <new file>
```

```powershell
.\.venv\Scripts\python.exe -m src.phase15.claim_check --rows 5000 --out <new file>
```

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_remediation.py tests/test_remediation_storage.py
```

- The variant seeds take about 5 minutes each; use `UV_THREADPOOL_SIZE=6`.
- `study freeze` and `study evaluate` are one-shot and refuse a rerun.

## Readiness verdict

- **Production replacement: no.** No real outcomes exist and no approvals are in place.
- **Controlled shadow testing: G1 (gated) is ready**, as a non-enforcing shadow on authorized real traffic with the monitoring above. It is the first candidate that improved fraud recall without increasing overall disruption on untouched, independently varied simulated data.
  - Phase 17 D1 is withdrawn.
  - G3 is a comparator with a known seller-heavy regression.
- **Engineering:**
  - the write gate is ready for staging validation;
  - the fast path is ready for an approval decision.
