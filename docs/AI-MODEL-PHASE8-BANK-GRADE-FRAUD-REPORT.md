# AI model Phase 8: bank-grade fraud architecture

**Verdict, 19 November 2026: not institution-ready.**

- **Production** stays on `3c63142a5991`, unchanged.
- **Phase 7** (decision system D-P7) stays the primary shadow candidate.
- **Phase 8** (D-P8, guard `guard-4.0`, decision-system ID `d0fd69746b53`) is **EXPERIMENTAL, run as a challenger in the new isolated shadow service**.
- It **must not** be deployed actively: it fails the critical per-type security gate against production, and there is no real wallet data.

**What Phase 8 adds that is verified:**

- An **isolated, out-of-process shadow-scoring architecture**: about +0.3–0.8 ms p50 on serving, no measurable p95 change, and no serving impact when the service is down.
- Pseudonymised event contracts, label-quality and drift controls, and a governance pack.
- On fresh data: **constant-amount card testing blocked 6 → 288 of 572**; **in-app micro-purchase false blocks 92 → 8 of 399**; **donation false blocks 113 → 67 of 335**.

**It also introduces regressions**, reported in §10: slow card testing (245 → 6 blocked) and legitimate $1 arcade-token false blocks (1 → 96).

All model results are synthetic or simulated. Research evidence is in [GLOBAL-BANKING-FRAUD-BENCHMARK.md](research/GLOBAL-BANKING-FRAUD-BENCHMARK.md) and governance in [MODEL-CARD-PHASE8.md](governance/MODEL-CARD-PHASE8.md). Data: [development](../models/research/phase8-20261119/development.json) · [final evaluation](../models/research/phase8-20261119/evaluation.json) · [operational benchmark](../models/research/phase8-20261119/operational-benchmark.json) · [superseded development v1](../models/research/phase8-20261119-dev-v1-superseded/).

## 1. Research summary

Primary sources were verified for:

- **J.P. Morgan:** ML plus rules scoring pre-authorization with a NOT_EVALUATED state; the Account Confidence Score for beneficiaries (14 May 2025).
- **HSBC:** monitoring and case management as separate pillars; AML is its own workflow.
- **DBS:** a customer-intent toggle (7 May 2025).
- **Visa:** a dedicated enumeration and card-testing detector (VAAI).
- **Mastercard:** Decision Intelligence Pro relationship scoring in under 50 ms (1 Feb 2024; vendor-reported results).
- **Citi:** customer-outlier detection (secondary source).
- **Swift:** Payment Controls Service in blocking or non-blocking mode on pseudonymised data.
- **Frameworks:** SR 26-2 (17 Apr 2026), PRA SS1/23 (current 23 Apr 2026), BIS digital fraud (28 May 2025), NIST AI RMF 1.0.

No primary source was found for Bank of America or Standard Chartered; Barclays and Santander have commentary only. **No proprietary algorithm is claimed.** The Mastercard product page returned HTTP 403, so its press release was used instead.

## 2. Banking capability gap assessment

**Rubric:**

| Level | Meaning |
| --- | --- |
| 4 | Implemented and verified by tests and fresh evaluation |
| 3 | Partially implemented, verified |
| 2 | Available but unvalidated (code exists; no real-data or fresh-data evidence) |
| 1 | Missing but feasible |
| 0 | Blocked by unavailable data |
| N/A | Not applicable |

Scores describe this repository, not compliance with any regulation.

| # | Domain | Score | Evidence or blocker |
| --- | --- | ---: | --- |
| 1 | Real-time transaction monitoring | 4 | Synchronous `/score` before debit; latency measured |
| 2 | Customer behaviour profiling | 3 | `UserState` and sequence v4 (admitted-only means, matured baselines); no session or behavioural biometrics |
| 3 | Velocity detection | 4 | Matured baseline (Phase 7 defect fix), S3/S4/S10; tests |
| 4 | Account-takeover protection | 3 | Takeover override, S5, session freeze; real authentication telemetry missing |
| 5 | Card-testing protection | 3 | S10 cadence detector; slow and look-alike cases unsolved (§10) |
| 6 | Recipient and merchant risk | 2 | Beneficiary age and exposure; no merchant category, biller registry or known-fraud lists (0 for those signals) |
| 7 | Device and session risk | 2 | Device and IP novelty and verification in the contract; no device-risk intelligence |
| 8 | Relationship and graph analytics | 2 | Causal prototype (`graph.py`) with tests; **the data has no usable relationships** (§5) |
| 9 | Model-based detection | 3 | XGBoost + Isolation Forest + specialist, evaluated out of domain; no real labels |
| 10 | Deterministic security controls | 4 | Versioned guard (`guard-4.0`), parity-tested, explainable |
| 11 | Decision orchestration | 3 | ALLOW/REVIEW/BLOCK with overrides and caps; cost sensitivity only, no business costs |
| 12 | Step-up authentication | 1 | Interface reserved (`STEP_UP_AUTHENTICATION`); no verification channel exists |
| 13 | Fraud investigations | 3 | Existing analyst monitor, cases and customer verification (`/analyst/investigations`) |
| 14 | Case management | 2 | Status and decision exist; no queues, SLAs or assignment |
| 15 | Audit and model governance | 3 | Locks, manifests, model card, audit records; independent validation not done |
| 16 | Operational resilience | 3 | Fail-closed scoring; shadow isolation and failure tests; no high-availability deployment |
| 17 | Data quality and label maturity | 2 | Integrity validator and label rules (`governance.py`); **no real outcomes** (0 for data) |
| 18 | Monitoring and improvement | 2 | PSI, shadow metrics; thresholds not calibrated on live traffic |

## 3. Target architecture (implemented parts in bold)

```text
Payment API (production, unchanged decision)
 ├─ A  **Transaction integrity**: pydantic schemas, idempotent transaction IDs, out-of-order rejection (409),
 │      **v1 shadow event contract with validation** (src/phase8/events.py)
 ├─ B  **Behavioural profile** (UserState; admitted-only learning; matured baselines)
 ├─ E  Production model 3c63142a5991 → serving decision → ledger
 └─ **Bounded event copy** (app/shadow_transport.py: non-blocking queue, batching, 0.5 s timeout, drop-and-count)
        │ pseudonymised identifiers (HMAC), schema v1
        ▼
**Isolated shadow service** (src/phase8/shadow_service.py, separate process or container; CPU/memory/PID limits)
 ├─ A  validation, dedupe by event_id, event-time order enforcement, 429 backpressure
 ├─ C  **Sequence intelligence v4** (enumeration cadence, beneficiary exposure, spikes)
 ├─ D  relationship features: prototype only, not wired (no data)
 ├─ E  candidate models (M-P5, M-SPEC6)
 ├─ F/G **guard-4.0**: rules + model orchestration → ALLOW / REVIEW / BLOCK (STEP_UP reserved)
 ├─ H  audit records without identity or amount; analyst-only metrics; replay CLI
 └─ I  **label maturity and resolution, PSI drift, promotion-verdict mapping** (src/phase8/governance.py)
```

**AML is out of scope:** it is a separate compliance workflow, and nothing here screens for money laundering or sanctions.

## 4. Fraud typology matrix

| Type | Defining behaviour | Signals needed | Available here | Reliably detectable? | Components | False-positive risk | Evaluation scenario | Missing |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Unauthorized payment | A payment the owner didn't make | Device, session, behaviour | Partial | Partly | Models, S9 | Holiday spending | F_TRUSTED_*, Handbook | Real telemetry, labels |
| Account takeover | New device, location and authentication changes, then cash-out | Login and authentication events | Yes (contract) | Yes when signals present | Takeover override, S5, S3 | New-phone users | Combined-signal variants (150/150) | Real authentication logs |
| Card testing | Rapid tiny CNP attempts | Cadence, amounts, decline codes | Partial (no declines) | Fast: yes. Slow: no | S10, S10R | Arcade and in-app micro-purchases | F_CNP_TEST_CONSTANT, _SLOW, L_ARCADE | **Issuer decline codes**, merchant category |
| Credential compromise | Valid login, abnormal use | Authentication strength, behaviour | Partial | Weak | Specialist, S9 | — | F_TRUSTED_GRADUAL | Authentication method data |
| APP scam / social engineering | The owner is tricked into paying | Scam reports, payee intelligence, coaching signals | No | **No** | — | — | None (not simulable credibly) | Scam reports, payee network |
| Mule activity | Fan-in and fan-out through accounts | Cross-wallet flows | No usable data | No | Graph prototype | Popular payees | Graph fixtures only | Real wallet-to-wallet graph |
| Fraudulent recipient networks | Linked payees | Shared identifiers | No | No | Prototype | — | Fixtures | Same |
| Instrument abuse | Stolen card details | Card or network data | No | No | — | — | — | PAN-level data (PCI scope) |
| Automated attacks | Scripted bursts | Velocity, cadence | Yes | Partly | S10, S3 | Retries | Card-testing variants | Bot signals |
| Legitimate look-alikes | Donations, retries, micro-purchases, holidays | Context | Yes | Mixed | S2 tiers, R1–R4, S10 | — | L_DONATION, L_INAPP, L_ARCADE, L_HOLIDAY | Merchant category, biller registry |

## 5. Implemented changes (P0–P4)

| Priority | Change | File(s) |
| --- | --- | --- |
| P0 | **S10 cadence-aware enumeration**: tiny CNP, ≥3 earlier tiny CNP attempts within 2 minutes and ≥3 within 10 minutes, velocity ≥2 above the matured baseline. It **replaces S8/S8B and does not depend on amount variation**. **S10R** reviews slower bursts. S10B (model-corroborated) was implemented and searched but switched off by development. | `src/phase8/decision.py`, `sequence.py` (`seq_cnp_tiny_2m`) |
| P1 | **Tiered fan-out:** S2 blocks when young, unknown, high-exposure or unfamiliar. An allow tier for negligible exposure was searched; development **did not select it** (`ALLOW_EXPOSURE=0`). **R4:** model-only blocks of ≤0.25× transfers to established new payees become REVIEW. | `decision.py` |
| P1 | Optional 7-day spike memory (`seq_spikes_7d`); development selected 72 hours. | `sequence.py`, `decision.py` |
| P2 | Relationship prototype: fan-in, payee first-seen age, device sharing, shared counterparties. **Not used.** The synthetic data routes legitimate transfers to 8 IDs shared by about 1,331 senders each, and fraud recipients have 1 sender; simulated recipients are all unique. | `src/phase8/graph.py` |
| P3 | **Isolated shadow service and transport:** v1 events, HMAC pseudonymisation, validation, dedupe, ordering, bounded queue with 429 backpressure, analyst-only metrics, replay CLI, Compose profile with resource limits, separate Dockerfile. The API image still builds and imports (Docker 29.1.3, verified). | `src/phase8/events.py`, `shadow_service.py`, `app/shadow_transport.py`, `app/main.py`, `docker-compose.yml`, `Dockerfile.shadow`, `Dockerfile`, `.dockerignore` |
| P4 | Label maturity (60 days), source ranking, analyst-only conclusions stay **provisional** unless a second reviewer confirms; conflict detection; PSI; promotion-verdict mapping; model inventory and card. | `src/phase8/governance.py`, `docs/governance/MODEL-CARD-PHASE8.md` |
| P5 | Not attempted: graph neural networks and deep sequence models. The data does not justify them (§2, domain 8). | — |

**Defects found during Phase 8 development** (all fixed before final data existed):

- The allow tier and R4 originally excluded wallets with "unknown probes". Earlier small donations *are* probes, so neither tier could ever apply after the first donation.
- The transport's top-level `httpx` import, and the event module missing from `.dockerignore`, would have **broken the production image**.
- The manifest version does not distinguish decision systems that share models (governance §1).

## 6. Methodology

- **Development:** Phase 3 synthetic validation window; Handbook development customers; TabFormer groups 1–2; new simulation seed 81049 (3,800 wallets) including Phase 7's former final-only types.
- **Grid** (predeclared): main threshold {.75, .8, .85} × specialist {.7, .8, .9} × review floor {0, .05} × cadence {2, 3} × allow exposure {0, .25} × spike window {72h, 7d}.
  - v2 added S10B risk {off, .8, .7} and fixed the spike window to v1's choice.
  - 144 trials (v1) and 216 (v2).
- **Gates:** Phase 7's six gates, with Phase 7 as a reference for fraud allowed and review friction. Objective: Phase 7's friction-aware cost.
- **Final, fresh, evaluated once:**
  - synthetic seed 1300853: 39,121 rows, 738 fraud;
  - its amount ×1.6 shift;
  - **TabFormer group 5**: 186 customers, 2019, 204,570 rows, 247 fraud;
  - simulation seed 115249: 2,600 wallets, 11,729 episode rows, 6,512 fraud, **6 new types**;
  - stress seed 20300303.
- **Previously observed:** the original stress suite and Handbook test customers.

## 7. Development history

| Run | Change | Development outcome |
| --- | --- | --- |
| v1 (superseded) | Guard v4 without S10B | Chosen: cadence 3, no allow tier, 72h, thresholds .85/.8/0. Constant-amount card testing 1 → 121; in-app false blocks 30 → 0; known-merchant card testing **regressed** 87 → 70. G1 and G5 failed; **0/144 trials passed G1**. |
| v2 (frozen) | Added S10B (risk-corroborated slow enumeration) to the grid | Same selection, with **S10B off** (it did not improve the objective under the same gate failures). G1 and G5 still fail. |

I stopped iterating after v2 and froze; further tuning on the same validation data would overfit it.

## 8. Final results (fresh, single run; blocked / reviewed per scenario)

| Scenario (simulation) | Rows | Production | Phase 4 | Phase 6 | Phase 7 | **Phase 8** |
| --- | ---: | --- | --- | --- | --- | --- |
| **F_CNP_TEST_CONSTANT** | 572 | 433/0 | 401/54 | 11/470 | 6/485 | **288/203** |
| F_CARD_TEST_KNOWN_MERCHANT | 534 | **396/0** | 363/56 | 10/425 | 242/200 | 204/238 |
| **F_CARD_TEST_SLOW** (new) | 527 | **380/0** | 300/82 | 6/439 | 245/207 | **6/446** |
| F_CARD_TEST / _FAMILIAR | 674 / 746 | 601 / 612 | 562 / 581 | 645 / 661 | 645 / 654 | 645 / 654 |
| F_DONATION_MIMIC (new) | 345 | 88/0 | 2/19 | 246/47 | 56/237 | 8/285 |
| F_FANOUT_ESTABLISHED_SMALL | 298 | 17/1 | 0/2 | 191/35 | 49/177 | 15/211 |
| F_TRUSTED_GRADUAL (new) | 237 | 9/0 | 5/62 | 61/50 | 89/22 | 89/22 |
| F_FANOUT / F_SLOW_DRIP / F_FANOUT_ESTABLISHED | 262 / 254 / 303 | 7 / 2 / 4 | 5 / 0 / 1 | 154 / 111 / 198 | 154 / 111 / 198 | 154 / 111 / 198 |
| **L_INAPP_MICRO** | 399 | 214/2 | 136/89 | 0/269 | 92/179 | **8/282** |
| **L_ARCADE_TOKENS** (new look-alike) | 446 | 301/0 | 267/56 | 2/353 | **1**/363 | 96/268 |
| **L_DONATION_BURST** | 335 | 31/2 | 2/18 | 249/17 | 113/153 | **67/199** |
| L_CHARITY_DRIVE (new) | 307 | 1/0 | 1/7 | 201/27 | 187/41 | 175/53 |
| L_HOLIDAY_SPEND (new look-alike) | 224 | 3/0 | 2/39 | 38/44 | 63/19 | 63/19 |
| L_NEW_ESTABLISHED_BILLERS | 252 | 6/1 | 2/10 | 152/23 | 152/23 | 152/23 |
| L_SMALL_REPEAT / L_RETRY | 950 / 214 | 108 / 8 | 29 / 4 | 3 / 0 | 3 / 0 | 3 / 0 |

**Aggregate results** (TP / FP = blocks only; Review = fraud / legitimate reviewed; Allowed = fraud / legitimate allowed; friction is legitimate blocked or reviewed):

| Set | Model | TP / FP | Review | Allowed | Block recall | Intercept | False blocks /10k | Legitimate reviews /10k | Friction |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Simulation (11,729; 6,512 fraud) | Production | 3,232 / 901 | 6 / 19 | 3,274 / 4,297 | 49.6% | 49.7% | 1,727 | 36 | 17.6% |
| | Phase 7 | **3,411** / 684 | 1,788 / 1,399 | 1,313 / 3,134 | **52.4%** | 79.8% | 1,311 | 2,682 | 39.9% |
| | **Phase 8** | 3,332 / **635** | 1,868 / 1,468 | **1,312** / 3,114 | 51.2% | 79.9% | **1,217** | 2,814 | 40.3% |
| Synthetic (39,121; 738) | Production | 651 / 22 | 0 / 40 | 87 / 38,321 | 88.2% | 88.2% | 5.7 | 10.4 | 0.16% |
| | Phase 7 = **Phase 8** | 641 / 17 | 74 / 116 | 23 / 38,250 | 86.9% | 96.9% | 4.4 | 30.2 | 0.35% |
| TabFormer fresh (204,570; 247) | Production | 6 / 417 | 0 / 11 | 241 / 203,895 | 2.4% | 2.4% | 20.4 | 0.5 | 0.21% |
| | Phase 7 = **Phase 8** | 0 / **1** | 9 / 816 | 238 / 203,506 | 0% | 3.6% | **0.05** | 39.9 | 0.40% |
| Handbook (previously observed) | Phase 4 | **42** / 0 | 59 / 10 | 105 | 20.4% | 49.0% | 0 | 1.0 | 0.01% |
| | Phase 7 = **Phase 8** | 26 / 0 | 28 / 13 | 152 | 12.6% | 26.2% | 0 | 1.4 | 0.01% |

The three security suites are unchanged: **75/75, 75/75, 150/150**; fresh variants 296 blocked, 4 reviewed, 0 allowed.

**Paired customer-cluster bootstrap, Phase 8 minus Phase 7, simulation:**

- block recall −2.7 to +0.6 pp (no significant change);
- false blocks −181 to 0 per 10k (borderline improvement);
- synthetic and TabFormer: identical decisions.

**Ablations on final data, simulation:**

- Removing S10: TP 3,332 → 2,842 and FP 635 → 521, so S10 adds 490 fraud blocks and 114 false blocks (arcade tokens).
- S10B: zero effect (it is off).

**Calibration:** synthetic main probability Brier .00174 / ECE .0018; specialist .00217 / .00285. These are unchanged models; see Phase 7 §13 for behaviour under shift.

## 9. Operational and infrastructure results

| Measure | Result |
| --- | --- |
| Serving `/score` p50 / p95 / p99, transport off (two runs) | 19.2 / 21.5 / 24.4 ms and 18.7 / 21.4 / 26.0 ms |
| Transport on, isolated service running (two runs) | 19.5 / 21.2 / 23.8 ms and 19.6 / 21.6 / 22.6 ms |
| Transport on, **service stopped** | 19.0 / 21.0 / 23.5 ms. 160 of 200 events counted as send failures (12 still queued at run end); 0 serving errors |
| Shadow service scoring latency p50 / p95 / p99 | 6.4 / 7.3 / 8.6 ms |
| Queue lag (receive → scored) p50 / p95 / p99 | 6.5 / 7.9 / 34.9 ms |
| Deduplication | The second run reused transaction IDs; its 300 events were rejected as duplicates |
| Inline Phase 7 shadow, for comparison | +9.5 to +16.6 ms p50 over off |

Benchmark host: Windows development laptop, single process, TestClient; numbers are noisy.

- **Not measured:** CPU usage per process, worker recovery after a crash (the worker is a daemon thread; recovery requires a supervisor such as Compose restart, which is configurable but not tested), and container resource limits (the Compose profile was not run).

## 10. Acceptance gates

| Gate | Result | Evidence |
| --- | --- | --- |
| Security (no critical per-type regression against production) | **FAIL** | Known-merchant 204 vs 396; slow 6 vs 380; constant 288 vs 433 |
| Card testing (improve constant and known-merchant on fresh data) | **PARTIAL** | Constant +282 over Phase 7; known-merchant −38; slow −239 |
| Legitimate payments (micro-purchases, donations) | PASS (with new collateral) | In-app 92 → 8; donations 113 → 67; **arcade 1 → 96** |
| Customer friction | **FAIL (mild)** | Simulated legitimate reviews 1,399 → 1,468 |
| Trusted session | Not improved | Handbook 26 (unchanged); the 7-day window was not selected |
| Generalization | PARTIAL | Holds on shift and TabFormer; fails new look-alike and slow variants |
| Governance | PASS (developer level) | Locks, manifests, model card, all trials recorded; **no independent validation** |
| Infrastructure | **PASS** | Isolation and identical-response tests, overhead measurement, failure test, image build |
| Real data | **FAIL** | No authorised wallet data or mature labels |
| Regulatory | **GAP** | Egyptian CBE rules likely apply; the current rulebook and the 2026 anti-fraud circular were not reviewed. PCI DSS is not in scope today. |

`governance.promotion_verdict()` returns **EXPERIMENTAL** for these results, because the security gate is critical.

## 11. Signal readiness and data contract (next stage)

Ranked by expected utility and feasibility:

1. **Authorisation outcomes and issuer decline codes.** These separate card testing from look-alikes such as arcade tokens; this is a P0 need.
2. **Merchant category code and merchant ID** (a real one, not simulated).
3. **Customer-confirmed fraud and disputes, plus chargebacks** with dates, for 60-day-mature labels.
4. **Recipient account age and verified-payee history** for all transfers.
5. Device and session risk from the authentication service.
6. Analyst decisions with a second-review flag.
7. Lawful shared intelligence (consortium data) only under legal agreement; not assumed.

**Data contract:** extend `src/phase8/events.py` schema v1 to v2 with optional `auth_outcome`, `decline_code`, `mcc`, `dispute_id`. Keep HMAC pseudonymisation, 60-day label maturity and customer-disjoint, time-ordered splits, with a DPIA before collection. No real customer data was fabricated.

## 12. Tests

| Configuration | Result |
| --- | --- |
| Serving, `models/candidate`, `models/ci-candidate`, Phase 3, 4, 5, 6, 7, 8 bundles | **9 × 151 passed** |
| Serving + Phase 6 in-process shadow; serving + Phase 7 in-process shadow | **2 × 151 passed** |
| **Total** | **1,661 passed, 0 failed** |

The 20 new tests:

- **`tests/test_phase8.py` (13):** constant-amount enumeration blocks at a known merchant; retries, card-present repeats and short runs are exempt; slow runs are reviewed; fan-out tiers; the R4 cap and young-payee block; the 7-day spike option; step-up is reserved; scalar–vectorized parity on two constant sets; label-blind replay and exact stress rebuild; corroborated slow enumeration.
- **`tests/test_phase8_infra.py` (7):** pseudonymisation and malformed-event rejection; the isolated service's dedupe, event-time order, authentication and identity-free metrics; 429 backpressure; the transport never blocks and counts drops; serving responses identical with a dead shadow service; causal graph features; label maturity, conflicts, PSI and promotion verdicts.

## 13. Reproduction

```powershell
$env:OMP_NUM_THREADS = '6'
.\.venv\Scripts\python.exe -m src.phase8.study develop --output models/research/phase8-replication
.\.venv\Scripts\python.exe -m src.phase8.study evaluate --output models/research/phase8-replication
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
# Isolated shadow (separate terminal; keys are placeholders, choose your own)
$env:FRAUD_SHADOW_BUNDLE='models/research/phase8-20261119/candidate'; $env:FRAUD_SHADOW_INGEST_KEY='<ingest key>'; $env:FRAUD_SHADOW_ANALYST_KEY='<analyst key>'; .\.venv\Scripts\python.exe -m uvicorn src.phase8.shadow_service:app --port 8100 --workers 1
# API with event copy enabled
$env:FRAUD_SHADOW_URL='http://127.0.0.1:8100'; $env:FRAUD_SHADOW_PSEUDONYM_KEY='<32+ chars>'; $env:FRAUD_SHADOW_INGEST_KEY='<ingest key>'
```

This needs the Phase 4 and Phase 5 external data. Development takes about 9 minutes on a cold cache and about 3 minutes warm; evaluation about 3 minutes.

**Artifacts:**

- Phase 8 bundle: manifest `72e3c98d7415` (models shared with Phase 7); guard `4feb4f9b…`; specialist `88cd0d5c…`; decision-system ID **`d0fd69746b53`**.
- The serving bundle and the Phase 3–7 directories are byte-identical, and all six study source locks verify.

## 14. Remaining limitations

- **Slow card testing** (above 50 s between attempts) and **constant-$1 legitimate purchases** cannot be separated by cadence alone. Decline codes or merchant category are required.
- Known-merchant card testing is still below production's block rate; production blocks more fraud *and* far more legitimate micro-payments (214/399 in-app).
- Established new billers (152/252 blocked) and charity drives (175/307 blocked) are indistinguishable from fan-out to aged mule accounts without a payee registry.
- No real data, outcome labels, analyst workflow metrics or independent validation.
- The 2026 CBE anti-fraud circular was not reviewed.

## 15. Institutional-readiness verdict and evidence required

**Verdict: NOT READY for active deployment.** D-P8 is an **experimental challenger for the isolated shadow service**, and D-P7 remains the primary shadow candidate. Production `3c63142a5991` remains the only authorizing model.

Required for further promotion:

1. An authorised, consented wallet data feed with authorisation outcomes, decline codes, MCC and recipient age; at least one business cycle.
2. 60-day-mature confirmed outcomes with label-source provenance.
3. Shadow operation of D-P7 and D-P8 via the isolated service on mirrored traffic, with disagreement and outcome analysis.
4. A fresh evaluation in which every critical fraud type is at or above production's block rate and legitimate friction does not rise.
5. Independent validation by a party outside development.
6. A legal review of the current CBE rulebook and fraud circular.
7. Named model owners, an incident runbook, and an approval record.
