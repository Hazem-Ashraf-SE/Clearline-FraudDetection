# AI model Phase 9: institutional validation

## Recommendation: **SHADOW-VALIDATION-PENDING**

The dual-challenger shadow platform is built, isolated and **tested in the real Compose deployment with fault injection**. It can run Phase 7 (`dsi-b8f0daf9025d99df`) and Phase 8 (`dsi-d3624817da1b7ebe`) side by side, but it **has not been validated on any real traffic**. There is no authorized wallet data, no mature outcome labels and no independent reviewer.

The new combined candidate D-P9 (`dsi-c7803bc360cd4b39`, `guard-5.0`) **fails mandatory gates G1, G3, G5 and G6** and is **EXPERIMENTAL**. **Production `3c63142a5991` (`dsi-da96871511b9fd3a`) is unchanged and remains the only system that authorizes payments.** No production decision, threshold, rule or transaction was changed.

## 1. Production safety and identity

| Check | Result |
| --- | --- |
| Hashes before and after (238 files under `models/`, `docs/`, `src/`, `app/`, `tests/`) | Snapshot taken before work. All production and historical model artifacts, and all reports from Phases 3–8, are unchanged (§14). |
| Application changes | `app/shadow_transport.py` now uses standard-library HTTP. It is **off unless** `FRAUD_SHADOW_URL` + `FRAUD_SHADOW_PSEUDONYM_KEY` + `FRAUD_SHADOW_INGEST_KEY` are set. Compose passes these as empty by default. |
| Decision System Identity | `src/phase9/identity.py` hashes: every bundle file (models, calibration, policy, feature order, guard JSON, specialist); the feature schema (production, sequence, specialist); guard and sequence-feature source files; thresholds and constants; and scoring dependency versions. It is deterministic: the **container-computed DSIs equal the development-host DSIs**. It is tamper-evident (tested: threshold edit and dependency change). Registry: `docs/governance/DECISION-SYSTEM-REGISTRY.md`. |

## 2. Baseline audit (Phase 8)

All six critical Phase 8 scenarios **reproduced exactly** from their seeds (`baseline-audit.json`):

| Scenario | Rows | Production | Phase 7 | Phase 8 |
| --- | ---: | ---: | ---: | ---: |
| Constant-amount card testing, blocked | 572 | 433 | 6 | 288 |
| Slow card testing, blocked | 527 | 380 | 245 | 6 |
| Known-merchant card testing, blocked | 534 | 396 | 242 | 204 |
| In-app micro-purchases, false blocks | 399 | 214 | 92 | 8 |
| Donations, false blocks | 335 | 31 | 113 | 67 |
| Arcade tokens, false blocks | 446 | 301 | 1 | 96 |

Gaps carried into Phase 9:

- **Security:** card-testing types are below production's block rate.
- **False positives:** arcade-token and donation look-alikes.
- **Infrastructure:** the Phase 8 Compose profile had never been run (it turned out not to build; §5).
- **Governance:** there was no decision-system identity and no independent validation.
- **Data:** synthetic and simulated only.

## 3. Root cause of the Phase 8 trade-off

Root-cause matrix: the first rule on the decision path, from development data (`development.json → root_cause`):

| Scenario | Phase 7 path (top) | Phase 8 path (top) | Root cause | Correctable with existing features? |
| --- | --- | --- | --- | --- |
| Slow card testing (204 rows) | S8 block 54, S8B block 34, review floor 81 | S10R review 72, review floor 78, **0 blocks** | **Rule replacement.** Phase 8 removed S8 and S8B; S10 needs a 2-minute cadence that slow testing doesn't have. | **Yes:** re-admit S8 and S8B |
| Known-merchant (172) | S8 69, S8B 30 | S10 81, S10R 25 | The same removal; S10 covers only the fast part | Partly |
| Constant-amount (146) | Review floor 76, R1 relief review 37 | **S10 block 73** | S8 requires amount variation (CV ≥ .15), so constant amounts evade it | Fixed in Phase 8 (S10) |
| In-app micro (99) | S8B block 9, S8 block 4 | S10R review 21, 0 blocks | S8/S8B **variation-based** rules fire on legitimate varied price points | Trade-off: re-admitting S8/S8B brings the collateral back |
| Arcade tokens (123) | Review floor 71 | S10 block 18 | Constant $1 at 20–60 s is **observationally identical** to constant-amount card testing | **No.** Needs a decline code or MCC |
| Donations (140) | S2 26, specialist 25 | S2 26, specialist 8 | Exposure to established new payees exceeds 1× usual for low-average wallets | Partly; a payee registry is needed |

Ruled out as causes:

- **Calibration and thresholds:** both systems use identical models, thresholds (.85 / .8 / 0) and calibration.
- **Baseline contamination:** fixed in Phase 7 and verified by test.

The trade-off is **rule precedence and coverage**, not model quality.

## 4. Dual-challenger platform

`src/phase9/dual_service.py` (container image `Dockerfile.shadow`):

- Each event is scored by **both challengers from the same event and decision-time context**. Each challenger keeps its own bounded per-wallet LRU state, its DSI, event-order enforcement, and its own failure counter; one challenger failing does not stop the other (tested).
- Duplicates are dropped by `event_id`. The queue is bounded with 429 backpressure.
- If the worker thread dies, it is restarted on the next ingest (tested; counter `worker_restarts`).
- Ingest credentials can expire. `/health` reports liveness; `/ready` reports models loaded and the worker alive, returning the DSIs.
- `/v1/comparison` (analyst key) counts serving × challenger action triples in named categories: all agree; production blocks and both challengers allow; production allows and a challenger blocks; first blocks and second reviews; second blocks and first reviews; other; challenger missing.
- **Agreement statistics only.** Correctness needs mature labels, and none exist.

**Offline disagreement on the fresh simulation** (identical events, `evaluation.json`). Production blocks 3,832 frauds against 3,721 (Phase 7) and 3,573 (Phase 8), but also 865 legitimate payments against 661 and 650. Per-scenario disagreement is in §7.

## 5. Real deployment validation (G7, G8)

`deploy/validate_shadow_compose.py` builds and runs project `fraudp9` with the real `shadow` profile, using synthetic wallets only. Evidence: `compose-validation.json`.

**Defects found and fixed — none had ever surfaced because the profile had never run:**

1. `useradd shadow` collided with Debian's existing `shadow` group, so **the Phase 8 shadow image could never build**.
2. The shadow image installed `xgboost-cpu` without `pandas`, so the DSI dependency lookup failed and **the service never became ready**. All events were dropped, and serving was unaffected.
3. The API image has no `httpx`, so the transport now uses standard-library HTTP.
4. The validator needed UTF-8 handling and volume cleanup.

| Check | Result |
| --- | --- |
| Image build and Compose start | Built (shadow image 275 s); API healthy; shadow `/ready` true |
| Container DSIs | `dsi-b8f0daf9025d99df`, `dsi-d3624817da1b7ebe`, **equal to the registry** |
| Event delivery | 120 / 120 sent, 120 processed by each challenger, 0 drops |
| Comparison | 120 / 120 "all agree" (benign synthetic payments) |
| Shadow scoring latency p50 / p95 / p99 | p7 6.1 / 8.8 / 10.0 ms; p8 6.0 / 8.1 / 10.2 ms |
| Lag (receive → scored) p50 / p95 / p99 | 12.4 / 17.1 / 21.3 ms |
| Serving responses with shadow on vs off | **Identical** (except random alert IDs) |
| Serving latency off / on (Docker Desktop, 120 requests) | p50 45.6 / 54.2 ms; p95 59.0 / 58.0 ms. Noisy: later runs under faults were 39.6–43 ms p50. **No consistent overhead demonstrated, nor excluded.** |
| Network isolation | No published port (`:0`); host connection to 8100 refused |
| Resource limits | 1 CPU, 768 MiB, 128 PIDs, read-only root filesystem, all capabilities dropped, UID 10001, restart `unless-stopped` |
| Secrets in the image | None. Image environment variables: PATH, LANG, GPG_KEY (base image signing key), PYTHON_*. Keys are injected at runtime only (generated per run, never printed). |

**Fault injection.** Serving had **0 errors in every scenario**:

| Fault | Shadow behaviour | Serving `/score` p50 / p95 |
| --- | --- | --- |
| Invalid auth key | 401 | — |
| Invalid schema | Batch 202; event rejected and counted (`invalid_schema_version` = 1) | — |
| Slow consumer (container paused) | Transport times out and drops | 52.0 / 57.6 ms |
| Transport outage (container killed) | Drops counted (141 send failures over the run) | 49.5 / 58.0 ms |
| Restart after kill | **Not restarted by policy** (Docker treats `kill` as a manual stop). **Container auto-recovery is not demonstrated**; in-process worker recovery is tested. | 39.8 / 43.8 ms |
| High CPU in shadow (20 s at its 1-CPU limit) | — | 39.9 / 42.4 ms |
| Memory pressure (1.2 GB allocation, 768 MiB limit) | Allocation fails (exit 1); service contained | 40.3 / 47.2 ms |
| Missing artifact | Refuses to start | — |
| Corrupted artifact | Refuses to start (integrity error) | — |
| Expired credential | 401 | — |
| Full queue (1 slot, 400-event batch) | 429 | — |
| Shutdown | `compose down` exit 0 in 1.9 s | — |

## 6. Data contract, labels and missing signals

- **Contract:** `src/phase9/data_contract.py` lists 17 signals, each scored on security value, availability (contract / partial / absent), privacy, reliability, cost and inference-time availability.
  - Top priorities: issuer response code, authorization outcome, merchant category code, recipient account age, device risk.
  - Schema-v2 validators, a data-quality report (availability, invalid fields, staleness) and freshness rules.
  - Sensitive inputs stay in transport; audit records carry no identity or amount.
- **Labels:** point-in-time label states (confirmed fraud, confirmed legitimate, pending investigation, unresolved, insufficiently mature), computed only from outcomes known at the cut-off.
  - **Unreported is never "legitimate"**; mature unreported events are "unresolved" (tested).
  - Maturity windows of card 120, wallet 60 and bank 90 days are **assumptions** to be replaced by measured investigation timelines.
- **Missing-signal experiment** (fresh simulation, D-P9):

| Condition | Fraud blocked / allowed | Legitimate blocked (of 5,204) |
| --- | --- | --- |
| Intact | 3,910 / 1,421 | 727 (14.0%) |
| Recipient age withheld | 4,244 / **1,481** | 930 (17.9%) |
| Device context withheld for 20% of rows (treated as unfamiliar) | 4,108 / 1,327 | 839 (16.1%) |

The "unknown age = young" policy **does not keep fraud contained**. Recipient age also feeds the main model (`is_recent_recipient`), so withholding it lets 60 more frauds through **and** blocks 203 more legitimate payments. **G5 fails.** Phase 7 and Phase 8 show the same effect (fraud allowed 1,482 and 1,481). The fix needs model-level missing-value handling, which in turn needs real data on how and why the field goes missing.

## 7. Development, ablation and final results

- **No new model was trained.** The variants are guard v4 plus switchable Phase 7 components (`src/phase9/combined.py`). By construction, no component can downgrade a Phase 8 block.
- **Development** (fresh simulation seed 91033 with 4,200 wallets; synthetic, Handbook and TabFormer validation):

| Variant | Per-type block deficit vs production | Deficit types | Cost per 1,000 |
| --- | ---: | ---: | ---: |
| P8 | 246 | 5 | 366.5 |
| P8 + S8 | 180 | 5 | 366.5 |
| **P8 + S8 + S8B (frozen)** | **134** | 5 | 366.8 |
| P8 + S8 + S8B + disagreement review | 134 | 5 | 366.8 |
| P8 + disagreement review | 246 | 5 | 366.5 |

- **Disagreement review adds nothing**: whenever Phase 7 blocks and Phase 8 allows, S8 or S8B already fire.
- **Development history:** v1 selected by *count* of deficit types, which every variant tied at 5, so it chose bare P8 on a 0.3 cost margin. That is recorded in `phase9-20261119-dev-v1-superseded/`. v2 selects by per-type deficit. Both choices were made **before** any final data was generated.

**Final results** (fresh, run once):

- simulation seed 127081: 2,800 wallets, 12,542 episode rows, 7,338 fraud, including 3 new types;
- synthetic seed 1400617;
- TabFormer hash group 6 (194 customers, 2019, 200,683 rows, 308 fraud);
- stress seed 20310404.

Blocked / reviewed per scenario, with the 95% Wilson interval of D-P9's block rate:

| Scenario | Rows | Production | Phase 7 | Phase 8 | **Phase 9** | P9 95% CI |
| --- | ---: | --- | --- | --- | --- | --- |
| F_CARD_TEST_SLOW | 526 | **382**/1 | 239/207 | 2/444 | **239**/207 | .41–.50 |
| F_CARD_TEST_KNOWN_MERCHANT | 550 | **413**/0 | 282/194 | 213/263 | **292**/184 | .49–.57 |
| F_CNP_TEST_CONSTANT | 538 | **403**/0 | 1/459 | 266/194 | 266/194 | .45–.54 |
| **F_CARD_TEST_SLOW_CONSTANT (new)** | 521 | **377**/0 | 5/443 | 5/443 | **5/443** | .00–.02 |
| F_NEW_MERCHANT_BURST (new) | 424 | 262/1 | 292/54 | 272/74 | **293**/53 | .65–.73 |
| F_CARD_TEST / _FAMILIAR | 672 / 737 | 592 / 604 | 647 / 645 | 647 / 646 | 647 / 646 | .95–.97 / .85–.90 |
| F_FANOUT / _ESTABLISHED / F_SLOW_DRIP | 246 / 296 / 247 | 8 / 4 / 2 | 142 / 194 / 105 | same | same | — |
| F_TRUSTED_GRADUAL | 230 | 15 | 102 | 102 | 102 | .38–.51 |
| L_INAPP_MICRO (false blocks) | 372 | 187 | 78 | **3** | 79 | .17–.26 |
| L_ARCADE_TOKENS (false blocks) | 431 | 289 | **4** | 124 | 124 | .25–.33 |
| L_DONATION_BURST (false blocks) | 329 | **29** | 117 | 66 | 66 | .16–.25 |
| L_RECURRING_MONTHLY (new) | 188 | 0 | 0 | 0 | 0 | .00–.02 |
| L_RETRY / L_SMALL_REPEAT | 232 / 990 | 7 / 124 | 0 / 5 | 0 / 5 | 0 / 5 | — |

**Aggregates** (fraud and legitimate each split into blocked / reviewed / allowed):

| Set | System | Fraud B / R / A | Legitimate B / R / A | Fraud block rate | Interception | Legitimate approval | False blocks /10k legitimate | Cost per 1,000 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Simulation | Production | 3,832 / 17 / 3,489 | 865 / 8 / 4,331 | 52.2% | 52.5% | 83.2% | 1,662 | 21,683 |
| | Phase 7 | 3,721 / 2,195 / 1,422 | 661 / 1,380 / 3,163 | 50.7% | 80.6% | 60.8% | 1,270 | **9,367** |
| | Phase 8 | 3,573 / 2,344 / 1,421 | **650** / 1,406 / 3,148 | 48.7% | 80.6% | 60.5% | **1,249** | 9,371 |
| | **Phase 9** | **3,910** / 2,007 / 1,421 | 727 / 1,329 / 3,148 | **53.3%** | 80.6% | 60.5% | 1,397 | 9,405 |
| Synthetic (39,085; 721 fraud) | Production | 653 / 2 / 66 | 36 / 54 | 90.6% | 90.8% | — | 9.4 | 2,982 |
| | Phase 7 = 8 = 9 | 616 / 84 / 21 | 18 / 149 | 85.4% | 97.1% | — | 4.7 | 723 |
| TabFormer (200,683; 308) | Production | 4 / 0 / 304 | 347 / 12 | 1.3% | 1.3% | — | 17.3 | — |
| | Phase 7 = 8 = 9 | 0 / 7 / 301 | 2 / 651 | 0% | 2.3% | — | 0.1 | — |

**Paired customer-cluster bootstrap, Phase 9 minus comparator, simulation:**

- vs Phase 8: block recall **+3.5 to +5.4 pp**; false blocks **+103 to +204 per 10k** legitimate;
- vs Phase 7: recall +1.6 to +3.4 pp; false blocks +54 to +197;
- vs production: recall −0.6 to +3.0 pp; false blocks −440 to −70.

Synthetic and TabFormer decisions are identical across Phases 7–9. The historical security suites hold for all challengers: **75/75, 75/75, 150/150**; fresh variants 297 blocked, 3 reviewed, 0 allowed.

**Calibration:** the models are unchanged, so see Phase 7 §13. Probabilities remain unreliable under shift.

**Costs are hypothetical** ($8 per false block, $1.60 per review, missed fraud amount, plus 10% of reviewed fraud) and do not represent actual losses.

## 8. Predeclared gates (defined in `src/phase9/study.py` before the final run)

| Gate | Result | Evidence |
| --- | --- | --- |
| G1 production security | **FAIL** | Card-testing types below production (slow-constant 5 vs 377, slow 239 vs 382, KM 292 vs 413, constant 266 vs 403). Historical suites hold. |
| G2 card testing vs max(Phase 7, Phase 8) | **PASS** | Slow 239 = 239; KM 292 > 282; constant 266 = 266 |
| G3 legitimate look-alikes vs min(Phase 7, Phase 8) | **FAIL** | In-app 79 vs 3; arcade 124 vs 4; donations 66 = 66 |
| G4 trusted session | Pass, no improvement | Handbook 26 blocked, 0 false blocks (= Phase 8) |
| G5 missing signals | **FAIL** | Recipient age withheld: +60 fraud allowed, +3.9 pp legitimate blocks |
| G6 risk-adjusted decisions | **FAIL** | Cost 9,405 vs 9,367 (P7) and 9,371 (P8) |
| G7 shadow isolation | **PASS** | Identical responses; zero serving errors under every fault; tests |
| G8 deployment reliability | **PASS, with exception** | Real Compose run plus faults; container auto-restart after kill not demonstrated |
| G9 experimental integrity | PASS | Locks, one-shot marker, superseded run recorded, DSIs |
| G10 real-world evidence | **FAIL** | No authorized data, labels or independent review |

## 9. Typology coverage

Exercised in the fresh simulation:

- **Fraud:** account takeover (stress and combined-signal variants), unauthorized rapid transfers, card testing (fast, constant, slow, slow-constant, known-merchant, new-merchant), trusted-session fraud, multi-recipient fraud (fan-out, established, mimic), velocity attacks, and familiar-behaviour fraud.
- **Legitimate look-alikes:** in-app, arcade, donations, split bills, retries, recurring, high-frequency, established billers, holiday spending.

Historical suites are kept as regression tests only.

**Generator caveat:** development and final data share one generator family. Unseen *types* are not unseen *distributions*.

## 10. Operations, governance and validation readiness

- **Analysts:** the existing analyst API (`/analyst/investigations`, wallet profiles, session revocation, shadow summary) is reused. The dual service adds analyst-only aggregates: agreement categories, per-challenger action counts, rule-family counts, failures and lag. **No dashboard can change production thresholds:** the shadow service has no write path to serving.
- **Governance files:**
  - `DECISION-SYSTEM-REGISTRY.md` (new);
  - `INDEPENDENT-VALIDATION-CHECKLIST.md` (new; **status PENDING**);
  - `MODEL-CARD-PHASE8.md` (inventory, extended by the registry).
- **Validation tooling:** `python -m src.phase9.validate` re-derives dataset fingerprints, manifests, DSIs, every phase lock and the final markers, and runs the leakage, parity and isolation tests. It records `independent_review: PENDING`. **This is not independent validation.**
- **Regulatory:**
  - SR 26-2 (17 Apr 2026), PRA SS1/23 (current 23 Apr 2026), NIST AI RMF 1.0 and BIS (28 May 2025) are good-practice references, not binding here.
  - PCI SSC lists DSS **v4.0.1** as current; the wallet stores no card data, so it is out of scope today.
  - **The CBE website rejected automated access**, so the current CBE rulebooks and the 2026 anti-fraud circular **remain unverified**. A legal and compliance review is required.

## 11. Remaining limitations

1. **Constant-amount card testing (fast or slow) and constant-$1 legitimate purchases cannot be told apart** with the available features. Issuer decline codes or MCC are needed. This is the main G1 blocker.
2. Variation-based S8/S8B restore slow card-testing protection but bring back in-app micro-purchase false blocks (3 → 79).
3. Missing recipient age degrades both security and friction (G5).
4. Container auto-recovery after `docker kill` was not demonstrated; production deployment needs an orchestrator with health-based restart.
5. All performance evidence is synthetic or simulated, and Docker Desktop latency measurements are noisy.
6. No independent reviewer, no real data, CBE rules unverified.

## 12. Reproduction

```powershell
$env:OMP_NUM_THREADS = '6'
.\.venv\Scripts\python.exe -m src.phase9.study audit    --output models/research/phase9-replication
.\.venv\Scripts\python.exe -m src.phase9.study develop  --output models/research/phase9-replication
.\.venv\Scripts\python.exe -m src.phase9.study evaluate --output models/research/phase9-replication
.\.venv\Scripts\python.exe deploy/validate_shadow_compose.py --evidence compose-validation.json
.\.venv\Scripts\python.exe -m src.phase9.validate --out validation-evidence.json
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Prerequisites: the Phase 4 and Phase 5 external data, and Docker with Compose v2. Approximate times: development 2 minutes and evaluation 4.5 minutes with warm caches; Compose validation 7 minutes, including the image build.

## 13. Tests

See §14 for the measured counts. New in Phase 9: **`tests/test_phase9.py`** (10 tests):

- combined-guard scalar–vectorized parity on 4 component sets;
- no downgrade of a Phase 8 block;
- DSI determinism and tamper evidence;
- point-in-time labels without leakage or legitimate-by-default;
- data-contract validation, quality report and priorities;
- dual-service identical scoring, failure isolation, worker recovery, duplicate handling and distinct DSIs;
- expired and wrong credentials.

## 14. Verification

| Check | Result |
| --- | --- |
| Test matrix | **161 tests × 12 configurations = 1,932 passed, 0 failed**: serving, `models/candidate`, `models/ci-candidate`, Phase 3–9 bundles, and serving + Phase 6 or Phase 7 in-process shadow |
| Validation tooling | `checks_passed: true` and `independent_review: PENDING`. All four bundles present and verified; DSIs as in the registry; all seven phase locks match with one-shot markers present; Handbook, ULB and TabFormer fingerprints match; 65 leakage, parity, isolation and ledger tests passed |
| Hash comparison | Of the 238 pre-Phase-9 files, only `app/shadow_transport.py` changed (intended standard-library HTTP). All model artifacts, all Phase 3–8 reports and all earlier source files are byte-identical. |

## 15. Verdict and requirements for promotion

**SHADOW-VALIDATION-PENDING.** The platform may be used to shadow D-P7 and D-P8 on authorized mirrored traffic once a deployment owner exists. **D-P9 is EXPERIMENTAL**; do not deploy it actively.

Required before any staging decision:

1. An authorized wallet feed with issuer response codes, authorization outcomes, MCC, recipient age and device risk (data contract v2), plus a DPIA.
2. Mature labels under measured maturity windows.
3. A shadow run on mirrored traffic with comparison against outcomes.
4. A candidate that passes G1 per type against production and G3/G5/G6 on fresh real held-out data.
5. Independent validation outside development.
6. A CBE legal review.
7. An orchestrated deployment with health-based restart, named owners, an incident runbook and an approval record.
