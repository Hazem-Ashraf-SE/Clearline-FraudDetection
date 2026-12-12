# Phase 16 final report: wallet fraud simulation, shadow validation and production hardening

**Date:** 2026-11-21. **Agent:** Claude Code. **Task:** T-025. **Decision:** D-030.

**Specification.** No separate Phase 16 specification was found in the repository or the session history. This phase follows the nine priorities in the user's Phase 16 request.

**Evidence:** `models/research/phase16-20261121/`:

- `sim-1601`, `sim-1602`, `sim-1603`: summary, extract, truth, ingestion and label maturity;
- `aggregate.json`;
- `gateway-stress.json`;
- `hash-diff-vs-phase15-baseline.json`.

**Detailed reports:**

- `WALLET-SIMULATION-RESULTS.md`
- `STRESS-AND-CONCURRENCY.md`
- `DATA-QUALITY-AND-LABELS.md`

## What was built (all new files; no existing file changed in Phase 16)

| Component | Purpose |
|---|---|
| `web/sim16.mjs` | Seeded wallet simulation that drives the unmodified ledger through its public functions under a simulated clock. Covers 8 fraud and 7 legitimate edge-case scenarios plus routine customers. Runs production, no-shadow and rollback variants. Includes the feature-availability audit and the export to the Phase 15 contract. |
| `web/concurrency16.test.js` (+ worker) | Multi-connection ledger idempotency, conflict, conservation and drain-race tests |
| `web/sim16.test.js` | Plan determinism, non-enforcement and feature-availability tests, plus metric definitions |
| `src/phase16/gateway_stress.py` | Real-server duplicate, conflict, ordering, malformed and 32-thread load tests on both inference paths |
| `src/phase16/labels.py` | Label maturity and unknown outcomes against hidden truth, using the Phase 15 ingestion |
| `src/phase16/aggregate.py` | Combines the seeds into one evidence file |
| `tests/test_phase16.py` | Python tests: gateway semantics on both paths, label honesty, simulation invariants |

**Kept unchanged:**

- no model was trained;
- the production model `3c63142a5991`, policies, thresholds and W1;
- the fast-inference flag stays off;
- the user's live wallet (port 8501) and `data/clearline.db` were not touched.

## Results in brief (simulation evidence only)

| Priority | Result |
|---|---|
| Realistic wallet simulation | 3 seeds × 80 customers × 49 days; about 2,200 scored payments per seed; real sign-ins, resets, holds and balances |
| Fraud and legitimate scenarios | Policy 2 stopped 54 of 70 fraud payments per seed (77.1%); 8 of 32 campaigns moved money (1.3–1.9% of fraud value). Legitimate disruption 0.46–0.91%. |
| Concurrency, ordering, idempotency | Wallet: all invariants hold across 4 connections. Gateway: duplicate, conflict and ordering checks pass on both paths. |
| Non-enforcing shadow | 0 decisions changed in 6,720 payments; 0 shadow failures. The challenger shows no fraud gain at 1.5–2.5× the disruption. W1-selective: same interception, less disruption. |
| Interception and disruption | Policy 2 beats rollback policy 1 (60.0%, 12 campaigns with loss) for about +0.1 percentage points of disruption |
| Stress | Fast path 82 req/s against 48 req/s reference at 32 threads, with no fast-evaluator failures. **Both paths shed load with 503 (SQLite lock timeout) at 32 threads.** |
| Data quality, maturity, availability | 0 feature mismatches in 6,720 payments; 0 rows quarantined; unreported fraud never labelled legitimate; the naive evaluation bias is quantified |
| Security and regression | See "Validation" |

## What the fraud detection system can do (demonstrated in this phase)

1. **Stop large, sudden drains.** It declines transfers far above the wallet's usual amount, from about 10–15× upward, whatever the channel. This alone stopped every takeover, reset-takeover, session-hijack and large-scam drain in the simulation.
2. **Hold takeovers that keep amounts low,** when the attacker's sign-in follows failed attempts (policy 2's W6). It held 30 of 36 such payments, where rollback policy 1 approved all 36.
3. **Catch mule fan-out** (several new recipients in an hour) and large new-device transfers (W4, W5, W3B).
4. **Handle duplicates and concurrent requests correctly.** Duplicates settle once; reused references with different content are refused; concurrent drains cannot overdraw; money is conserved; out-of-order gateway submissions are refused.
5. **Fail closed.** Scoring failures, database lock timeouts and frozen sessions never approve a payment.
6. **Use only decision-time information.** Every stored feature is reproducible from earlier data.
7. **Run challengers safely in shadow.** Shadow scoring never changed a decision.
8. **Score fast.** About 0.2 ms per payment in the wallet, and 0.43 ms on the gateway's fast path, which is opt-in.
9. **Ingest authorized data honestly.** Unknown outcomes stay unknown.

## What it still cannot do

1. **Recognise fraud that looks normal:**
   - an authorized-push scam at 1.5–3× the usual amount, on the victim's own device: **0 of 12 stopped**;
   - a takeover paying a seasoned mule (older than 7 days) at normal amounts: **0 of 36 stopped**.

   No current signal separates these from genuine payments.
2. **Tell large genuine payments from large fraud.** Rent or tuition to a long-standing contact was declined 10 of 12 times. A purchase from a newly opened seller was stopped 12 of 12 times.
3. **Detect account takeover from the sign-in itself.** Country is never observed, so the model's takeover pattern and session lock never fired. Detection relies on the amount, failed attempts and the recent-reset rule.
4. **Learn or adapt.** The model is frozen and trained on synthetic data. Thresholds and policy limits are provisional and not fitted to real outcomes.
5. **Scale one gateway process past roughly 8–32 concurrent clients.** SQLite's single writer causes 503s and multi-second tail latency at 32.
6. **Measure itself on real data.** Real outcome labels, reporting rates and prevalence are unavailable.

## Measured weaknesses (ranked by consequence)

| # | Weakness | Evidence | Consequence |
|---|---|---|---|
| 1 | Normal-looking fraud passes (moderate scam, seasoned mule) | 48 of 48 simulated payments approved | Losses from the most realistic scam types |
| 2 | Large legitimate payments declined, not held | 21 of 24 large-known or new-seller payments declined; the model's 8× → 15× cliff verified directly | Customer harm. A decline cannot be released by an analyst; a hold can. |
| 3 | No sign-in context (country, IP reputation) | 0 takeover locks in all runs | Takeovers detected only by amount or authentication-history rules |
| 4 | Gateway capacity | 39 (reference) and 4 (fast) 503s at 32 threads; p99 5.7–7.5 s | Retries and timeouts at peak; the fast path helps but does not fix it |
| 5 | Cold-start friction (W1) | 14 routine holds in the first payments | Friction for new customers. The W1-selective candidate removed it in simulation. |
| 6 | Label scarcity | 34–51% of simulated fraud never confirmed; naive disruption overstated 2–4× | Real evaluation will be biased unless follow-up is designed in |

## Evidence required before any real-world pilot

1. **Authorization.** A data-sharing agreement and authorization reference for real wallet or processor data (T-012 and T-013), with privacy review. Ingestion through `src.fraud_detection.data.ingest` only.
2. **Shadow-only pilot on real traffic.** Policy 2 stays enforcing; the challenger and W1-selective run as shadow only. Run it for at least the 60-day label-maturity window plus enough volume for confidence intervals on interception and disruption.
3. **Measured label process:**
   - reporting rates;
   - time to report;
   - follow-up on a sample of stopped payments, to estimate how many were truly fraud;
   - a sample of approved payments, to estimate missed fraud.
4. **Real prevalence and per-segment baselines.** Measure the share of large legitimate payments (rent, tuition, purchases from new sellers) to size the harm from weakness 2.
5. **New signals for normal-looking fraud.** These include:
   - recipient-side mule indicators (inbound fan-in, cash-out speed);
   - payee confirmation or name check;
   - scam-warning interaction;
   - sign-in context.

   Each needs lawful availability at decision time.
6. **A capacity plan for the gateway:**
   - a server database, or a single-writer queue;
   - a load test at expected peak, with zero 5xx;
   - an explicit decision on enabling `FRAUD_FAST_INFERENCE`.
7. **Independent review.** A non-developer validation and a legal and compliance review (CBE, consumer protection), per Phase 9 and 10 gates G1–G11.
8. **Customer recourse.** A defined process for declined legitimate payments: holds instead of declines for some cases, and analyst release. This is a policy decision that needs approval and evidence, and was not changed here.

## Validation (executed in this session)

| Check | Result |
|---|---|
| Python, full suite, serving bundle | **287 passed** (281 earlier + 6 new) |
| Python, full suite, `models/ci-candidate` | **287 passed** |
| Python, full suite, `phase3-frozen/candidate` | **287 passed** |
| Node wallet suite (`npm test`) | **45/45** (40 earlier + 5 new) |
| Vite build | passed |
| Phase 13 `verify` | `FROZEN_INPUTS_OK` |
| Repository gate (`src.phase15.repo_check`): secrets, paths, model identity, 65-file protected lock, flag off | 0 problems, 304 files |
| Wallet identities in every run | policy 2 `dsi-wallet-b2c18f74b717e350`, rollback policy 1 `dsi-wallet-a169563749b7caa9` (protected values) |
| Hash diff against the Phase 15 baseline | No existing file changed in Phase 16; all changes listed date from Phase 15. No pinned file, bundle or research evidence changed. |
| Gateway stress | duplicate, conflict, ordering and malformed checks passed on both paths; 32-thread load **failed** its no-503 criterion (see Stress) |

**Failure found and fixed during validation.** The first full run had 3 failures per bundle (284/287). The cause was a summary key clash in `web/sim16.mjs`: the shadow-monitor counters were overwritten by the counterfactual block, so the evidence test could not find `failures`.

- The simulator now writes `shadowMonitor` separately.
- The existing seed evidence was not rewritten. The test derives zero shadow failures from the counterfactual's full coverage.
- The re-run above passed 287/287 under each bundle.

## Limitations of this phase

- Every scenario parameter, reporting rate and delay is an assumption. The identical per-seed fraud rates show that outcomes come from scenario design, not sampling.
- Shadow counterfactuals ignore downstream effects (an attacker stopping after a hold, a customer retrying).
- The gateway stress ran on one laptop with one worker. Absolute latencies are not production capacity figures.
- Ledger concurrency used worker threads in one process. Separate processes on one file are covered by the existing `payments.test.js`.
