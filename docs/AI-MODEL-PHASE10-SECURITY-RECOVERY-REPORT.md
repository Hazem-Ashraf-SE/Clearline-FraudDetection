# AI model Phase 10: security recovery, decisioning and operational resilience

## Final deployment status: **EXPERIMENTAL** (production unchanged)

All results are **simulation and synthetic evidence only**. None of them is real-world performance. The serving model `3c63142a5991` (DSI `dsi-da96871511b9fd3a`) still authorizes every payment. No blocking rule was activated, no threshold changed, and nothing was promoted.

## 1. Executive summary

**The "security regression" was mostly a measurement artefact of the serving model.**

- **What production actually does.** Production blocks slow constant-amount card testing (376/542 on the fresh final) because its XGBoost score treats *every* stream of tiny repeated card-not-present (CNP) payments as fraud. It blocks legitimate look-alikes at nearly the same rate: arcade 330/487, in-app 239/431 and parking meters 140/337.
- **Controlled proof.** On a controlled "twin" simulation, legitimate and fraudulent streams are drawn from one generator and differ only in their label. Production blocked 59.2% of the fraud-labelled rows and 58.7% of the legitimate-labelled rows.
- **Why.** The production training cohort contains 716 tiny-repeat CNP rows. All 716 are fraud and none is legitimate, so the model learned a shortcut, not a discriminating pattern.
- **Allowed fraud.** On slow constant-amount testing the challengers allow *less* fraud than production: 82 attempts against 165. They review the rest instead of blocking it.

**What Phase 10 changed** (guard `guard-6.0`, decision system D-P10, DSI `dsi-2972bdfbc4363743`). It adds three layers to the unchanged Phase 9 system:

- **Merchant micro-purchase relationship relief (R5).** At a merchant where the wallet has made tiny purchases more than 24 hours earlier, a block becomes a review. In-app and digital purchases with a micro-purchase history: false blocks fell from 110 to 9.
- **Worst-case handling of a missing payee age.** Fraud allowed with no payee ages fell from 3,170 (Phase 9) to 2,722.
- **Recovery for the isolated shadow service.** A watchdog, `init`, a JSON checkpoint and duplicate suppression across restarts, all verified in a real Compose run with every recovery check passed.

**What it did not achieve:**

- **Slow card testing.** It is not blocked more often: 3/542 against production's 376.
  - The S11 rule that would have blocked it failed the predeclared friction limit in development: +279 fraud blocks for +113 legitimate blocks.
  - With current signals, slow constant-amount testing cannot be told apart from arcade, parking-meter or in-app purchases.
- **Habit-merchant abuse.** The adversarial final-only type F_HABIT_MERCHANT_ABUSE went from 122 blocks to 2. The 120 attempts R5 stopped blocking were reviewed instead (fraud allowed unchanged at 136).
- **Missing payee age.** The worst-case policy raises the legitimate block rate by 4.6 percentage points.

**Gates.** The candidate **fails G2, G3, G6 and G11**, so it is not shadow-ready for promotion. The next requirements are in §16.

## 2. Safety and protected artifacts

- **Pre-implementation snapshot.** The SHA-256 of all 304 project files was recorded in `models/research/phase10-20261119/pre-implementation-hashes.json` before any change. The post-implementation comparison is in §14.
- **Where new work lives.** All new code is in `src/phase10/`, plus `tests/test_phase10.py` and `deploy/validate_shadow_recovery.py`.
- **Changed deployment files.** The only pre-existing files changed are in the opt-in Compose `shadow` profile:
  - `docker-compose.yml`, shadow service only:
    - four challengers;
    - `init: true`;
    - a `shadow-state` volume;
    - `FRAUD_SHADOW_STATE_DIR`;
    - `FRAUD_SHADOW_STALL_SECONDS`.
  - `Dockerfile.shadow`: the Phase 9 and 10 bundles, a `/state` directory, and the CMD switched to `src.phase10.service:app`.
  - `.dockerignore`: the new bundle paths.
- **Serving path untouched.** The `api` service, `app/` and all `src/` modules of earlier phases are byte-identical.
- **Identical serving behaviour.** Serving responses were identical with the shadow profile on and off: 120/120 in the real Compose run (§11).

## 3. Verified Phase 9 baseline (reproduction)

`python -m src.phase10.diagnose` re-ran the Phase 9 final seeds (audit only). Output: `baseline-audit.json`.

| Set | System | Types identical | Fraud allowed (ours / reported) |
| --- | --- | --- | --- |
| Fresh simulation | Production | 38/38 | 3,489 / 3,489 |
| Fresh simulation | D-P8 | 38/38 | 1,421 / 1,421 |
| Fresh simulation | D-P9 | 38/38 | 1,421 / 1,421 |
| Without recipient age | Production | 38/38 | 3,489 / 3,489 |
| Without recipient age | D-P8 | 38/38 | 1,481 / 1,481 |
| Without recipient age | D-P9 | 38/38 | 1,481 / 1,481 |

There are no discrepancies. All historical observations in the Phase 10 brief were reproduced:

- slow constant-amount testing 377/521 (production) against 5/521 (challengers);
- in-app false blocks rising from 3 to 79;
- +60 fraud allowed without recipient age.

## 4. Root causes

Analyses use the *diagnosis* half of a fresh development simulation (wallet groups 0–2; output `root-cause.json`). None of it uses selection or final data.

### 4.1 Slow constant-amount card testing (production 377/521 against challengers 5/521)

| Candidate explanation | Evidence | Verdict |
| --- | --- | --- |
| Production rules | Replacing the rules component with its median on ordinary history leaves 398 of 398 slow-constant blocks | **Not the cause** |
| Isolation Forest | Neutralised, 353 of 398 blocks remain | Minor |
| Supervised XGBoost score | Neutralised, **0 of 398** blocks remain | **Necessary mechanism** |
| Feature contributions (SHAP, `pred_contribs`) | Top contributors for slow-constant *and* arcade *and* digital purchases: `time_since_prev_txn_min` (+4.3 / +4.1 / +3.7 log-odds), `txns_last_1h` (+1.9 / +1.7 / +1.3) | Same features drive fraud and look-alikes |
| Training-data shortcut | Production training cohort: **716 tiny-repeat CNP rows, all CARD_TESTING, 0 legitimate** | **Root cause**: the model never saw a legitimate micro-repeat |
| Controlled twins (one generator, label by parity) | Production 2,836/4,790 fraud rows against 2,802/4,775 legitimate rows blocked; best single-feature AUC 0.51 | Production does **not discriminate** |
| Separability, slow-constant vs arcade | Best feature `time_since_prev_txn_min`, AUC 0.83: arcade is *faster* (gaps 20–60 s) | A gap-length artefact; attackers choose timing |
| Separability with shared timing profiles | F_SLOW_ADAPTIVE vs L_ARCADE_ADAPTIVE: best AUC 0.57 | No usable separation |
| Thresholds and calibration | Production blends at a block threshold of 0.455; the challengers' main model is the Phase 5 model with its own threshold of 0.85 | The challengers do not over-confidently block tiny streams |
| Challenger rule path (Phase 9) | Slow-constant: S10R review 215, score review floor 187, R1 review 68, allow 83 | Reviews, not blocks |
| Temporal leakage, calendar shortcut | Context-only AUCs: hour 0.51, weekday 0.51, late-night 0.49. Moving every episode to noon changed fraud blocks by +19 (production) and −5 (Phase 9) | No calendar shortcut, except F_MIXED_SEQUENCE, which is hour-dependent by design |

**Smallest defensible mechanism.** Production's advantage is "block any sustained tiny CNP stream above the wallet's baseline". Phase 10 implemented exactly that as S11 (`seq_cnp_tiny_30m >= K` with velocity above the matured baseline). It is the smallest rule that reproduces production's behaviour without copying its decisions. Its transferable value is limited: at K=4 it adds 279 fraud blocks *and* 113 legitimate blocks, with fraud allowed only 6 lower. No S11 variant met the friction limit, so S11 is not in the candidate. Copying production's blocks (rejected alternative, §6) is worse.

### 4.2 Legitimate in-app false blocks (Phase 9: 3 → 79)

- **In-app purchases.** Of Phase 9's 105 in-app false blocks on the diagnosis half, **100 came from the re-admitted Phase 7 S8/S8B rules**. Profile:
  - amounts $0.99–4.99;
  - gaps 0.5–1.8 minutes;
  - always at a known merchant;
  - median main risk 0.78.
- **Arcade purchases.** Their false blocks come from the Phase 8 S10 cadence rule, not from S8.
- **What separates them.** No current feature separates first-time in-app bursts from known-merchant card testing; the best feature reaches AUC 0.78, and that is the 2-minute cadence, which attackers control.
- **A transferable signal.** When it exists, a prior *matured* micro-purchase relationship with the merchant does separate them. Version 5 adds it as `seq_micro_relationship`: admitted tiny purchases older than 24 hours, so an attack burst cannot create it for itself.

### 4.3 Missing recipient age (+60 fraud allowed)

- **Features affected.** `is_recent_recipient`, `seq_recipient_age` and `seq_young_new_payees_60m`.
- **The guard is not the cause.** It already treats an unknown payee as young.
- **The defect.** The 22-feature contract sets `is_recent_recipient = 0` when the age is missing, so **absence looks like an established payee to the main model**. Scoring missing-age transfers as if the payee were recent restores a median of +0.166 main risk on fraud transfers.
- **Effect on the diagnosis half.** Phase 8/9 allowed 78 more frauds: escalation 50, single large new payee 8, micro-probe 8, fan-out 7 and slow drip 5. Production allowed only 1 more, because it rarely blocks those types anyway.
- **Version 3 encoding.** It also encoded "unknown" and "not a transfer" with the same −1; v5 adds `seq_recipient_age_known` (1 / 0 / −1).

## 5. Implemented improvements (`src/phase10/`)

| Module | Content |
| --- | --- |
| `sequence.py` | v5 features: `seq_cnp_tiny_30m`, `seq_tiny_same_target_30m`, `seq_micro_relationship`, `seq_recipient_age_known` (causal; prefix-invariance tested) |
| `data.py` | Point-in-time replay (v4 columns proven identical to Phase 8/9); signal classes (recipient age and device: critical; merchant: important; IP: optional; recipient country: contextual); `withhold()` for degradation tests |
| `policy.py` | `guard-6.0` = Phase 9 decision plus switchable layers: missing-age policy (sensitivity or worst case), S11, R6 known-merchant review, R5 micro relationship. Scalar `decide` and vectorized `Layers` (parity tested: 0 mismatches) |
| `simulation.py` | 9 new development types (including shared timing profiles for fraud *and* look-alikes) and 5 final-only types |
| `diagnose.py` | Reproduction, component necessity, SHAP, separability, controlled twins, training look-alikes, rule paths, false-block profiles, missing-age path, calendar shortcut audit |
| `study.py` | Predeclared selection, gates G1–G11, one-shot final evaluation, bundle export |
| `identity.py` | DSI for generation 10; older bundles keep exactly their Phase 9 DSIs (tested) |
| `service.py` | N-challenger isolated shadow service (P7, P8, P9, P10) with recovery controls (§11) |
| `validate.py` | Validation-readiness evidence, including the hash comparison and final gates |

Missing-signal policy (tested):

- **Payee age missing** (critical): the decision is computed with the model scored as if the payee were recent, and as given. "Worst case" takes the more severe decision; "sensitivity" reviews only when the two decisions differ.
- **Merchant missing:** same-merchant counts and the micro relationship become 0, so no relief is possible. S11 and S10 still work without merchant identity.
- **Device unknown:** the attempt is treated as an unfamiliar device. Familiar-context relief is never granted.

## 6. Rejected alternatives (all evaluated on the same data)

| Alternative | Final fresh simulation: fraud blocked / reviewed / allowed, legitimate blocked / reviewed | Reason rejected |
| --- | --- | --- |
| Union with production blocks | 5,943 / 1,368 / 2,968; **2,313** / 1,249 | Copies production's false positives: legitimate blocks 2.8× D-P10 |
| Union with production on tiny CNP only | 5,772 / 1,525 / 2,982; 1,944 / 1,494 | Legitimate blocks 2.4× D-P10 |
| Production-disagreement review (dev v1 choice) | Development: legitimate reviews 1,939 → 5,543 for 44 fewer frauds allowed | Uses REVIEW as an escape hatch (§7) |
| S11 sustained tiny CNP (K = 3, 4, 5) | Development, K=4: +279 fraud blocks, +113 legitimate blocks, −6 fraud allowed | Fails the legitimate-block limit |
| R6 known-merchant review | Development: −161 fraud blocks for −52 legitimate blocks | Higher hypothetical cost; weakens known-merchant blocking |
| New model or deep-learning architecture | — | No development evidence of need; the limitation is in the signals, not model capacity (twin AUC 0.5) |

## 7. Development iteration history

1. **Exploration** on separate seeds (`EXPL`), not used for selection: component decomposition and the missing-age path.
2. **Dev v1** (`phase10-20261119-dev-v1-superseded/`), **superseded before any final data existed**. It chose `production_disagreement_review`, which nearly tripled legitimate reviews. Its missing-age options tied because no selection row lacked a payee age.
3. **Dev v2** (frozen). Eligibility added the G8 friction limits (legitimate blocks ≤ Phase 9; legitimate reviews ≤ 1.1 × Phase 9) and a selection-half copy with every payee age withheld. 13 of 99 variants were eligible. Failures: legitimate blocks 74, legitimate reviews 48, suite 1 (several per variant possible).

Partitions:

- **Training:** none; no model was trained or re-calibrated.
- **Diagnosis:** wallet groups 0–2 of development seed 150011.
- **Selection:** groups 3–4, plus the earlier synthetic, Handbook and TabFormer validation splits.
- **Final:** new seeds, TabFormer customer group 7 (never used before), 5 final-only types and new stress seeds. Selection never saw final data.

## 8. Frozen candidate (D-P10)

| Item | Value |
| --- | --- |
| Name | `missing_age=worst_case \| sustained_tiny=0 \| micro_relationship=2 \| known_merchant_review=0.0 \| production_disagreement_review=False` |
| Base | D-P9 (`guard-5.0`: Phase 8 guard + Phase 7 S8/S8B), Phase 5 main model, Phase 6 specialist, Phase 8 thresholds, all unchanged |
| Guard | `guard-6.0` |
| DSI | `dsi-2972bdfbc4363743` (manifest `72e3c98d7415`, shared with D-P7, D-P8 and D-P9) |
| Development cost (hypothetical cost10 per 1,000) | 455.37 against Phase 9 508.86 |
| Bundle | `models/research/phase10-20261119/candidate/` (`phase10_guard.json`, `phase10_specialist.joblib`) |

## 9. Final evaluation (one run, marker `FINAL_EVALUATION_STARTED`)

### 9.1 Fresh simulation

18,630 episode attempts from 4,200 wallets: 10,279 fraud and 8,351 legitimate.

| System | Fraud blocked | Fraud reviewed | Fraud allowed | Legitimate blocked | Legitimate reviewed | Block precision | Block recall | Intercept recall | False blocks per 10k legitimate | Intervention rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Production | 4,759 | 18 | 5,502 | 1,833 | 15 | .722 | .463 | .465 | 2,195 | .356 |
| D-P7 | 4,080 | 3,087 | 3,112 | 812 | 2,462 | — | — | — | — | — |
| D-P8 | 3,901 | 3,285 | 3,093 | 732 | 2,618 | — | — | — | — | — |
| D-P9 | 4,370 | 2,816 | 3,093 | 919 | 2,431 | .826 | .425 | .699 | 1,101 | .566 |
| **D-P10** | **4,250** | **2,936** | **3,093** | **818** | **2,532** | **.839** | **.413** | **.699** | **980** | **.566** |

**D-P10 against D-P9.**

- **The change:** 101 fewer false blocks, the same fraud allowed, and 120 fraud attempts moved from block to review.
- **Customer-cluster bootstrap** (95% interval, 4,200 clusters):
  - block recall −1.6 to −0.8 points;
  - false blocks per 10k −155 to −84.
- **Ranking:** PR-AUC and ROC-AUC are identical to D-P9 (same scores): PR-AUC .764 and ROC-AUC .730, against production's .718 and .660.

**History rows of the same wallets** (257,522 legitimate attempts): false blocks per 10k were 226.8 for production and 2.0 for D-P9 and D-P10.

### 9.2 Other final sets

The fraud and legitimate columns read blocked / reviewed / allowed.

| Set | System | Fraud | Legitimate | False blocks per 10k |
| --- | --- | --- | --- | --- |
| Synthetic fresh (39,144 rows; 691 fraud) | Production | 599 / 1 / 91 | 34 / 44 / — | 8.8 |
| Synthetic fresh | D-P10 | 574 / 82 / 35 | 14 / 138 / — | 3.6 |
| Synthetic, amount ×1.6 | Production | 566 / 1 / 124 | 46 / 45 / — | 12.0 |
| Synthetic, amount ×1.6 | D-P10 | 571 / 61 / 59 | 27 / 187 / — | 7.0 |
| TabFormer group 7 (206,132 rows; 257 fraud) | Production | 5 / 0 / 252 | 437 / 10 / — | 21.2 |
| TabFormer group 7 | D-P10 | 0 / 7 / 250 | 2 / 811 / — | 0.1 |
| Historic suite (original) | Production | 150 / 0 / 150 | 49 / 4 / — | — |
| Historic suite (original) | D-P10 | 150 / 0 / 150 | 0 / 75 / — | — |
| Fresh stress variants | Production | 169 / 2 / 129 | 41 / 1 / — | — |
| Fresh stress variants | D-P10 | 294 / 6 / 0 | 0 / 67 / — | — |
| Handbook (previously observed) | Production | 5 / 0 / 201 | 9 / 5 / — | — |
| Handbook (previously observed) | D-P10 | 26 / 28 / 152 | 0 / 13 / — | — |

- **TabFormer remains essentially undetected by every system.** Phase 4–9 reports explain why; this is not a Phase 10 change.
- **The 150 allowed in the original historic suite** are the two familiar-session families. Every system has always allowed them (Phase 7 report).

**Decision stability under ±1% amount jitter** (rows whose action changed, out of 18,630): production 17, D-P8 62, D-P10 96, D-P7 127, D-P9 151.

**Calibration.** D-P10 uses the D-P8/D-P9 probabilities unchanged, so Brier score and calibration error are those reported in Phase 8 §9 (mis-calibrated under shift). No re-calibration was done.

## 10. Per-scenario comparison (fresh simulation)

Cells read blocked / reviewed / allowed, followed by the number of rows. **Bold** marks final-only types.

| Type | Production | D-P9 | D-P10 | Rows |
| --- | --- | --- | --- | --- |
| F_CARD_TEST_SLOW | 406 / 1 / 161 | 263 / 223 / 82 | 263 / 223 / 82 | 568 |
| F_CARD_TEST_SLOW_CONSTANT | 376 / 1 / 165 | 3 / 457 / 82 | 3 / 457 / 82 | 542 |
| F_SLOW_ADAPTIVE | 324 / 1 / 214 | 37 / 328 / 174 | 37 / 328 / 174 | 539 |
| F_LOW_FREQUENCY_TEST | 5 / 1 / 368 | 0 / 8 / 366 | 0 / 8 / 366 | 374 |
| **F_SLOW_CONSTANT_LONG** | 129 / 1 / 358 | 0 / 115 / 373 | 0 / 115 / 373 | 488 |
| F_CARD_TEST_KNOWN_MERCHANT | 402 / 0 / 159 | 294 / 181 / 86 | 294 / 181 / 86 | 561 |
| F_CNP_TEST_CONSTANT | 462 / 1 / 152 | 335 / 196 / 84 | 335 / 196 / 84 | 615 |
| **F_HABIT_MERCHANT_ABUSE** | 319 / 0 / 191 | 122 / 252 / 136 | **2 / 372 / 136** | 510 |
| F_NEW_MERCHANT_BURST | 269 / 0 / 182 | 325 / 43 / 83 | 325 / 43 / 83 | 451 |
| F_ORDINARY_AMOUNT_CNP | 0 / 0 / 229 | 0 / 1 / 228 | 0 / 1 / 228 | 229 |
| **F_ORDINARY_KNOWN_MERCHANT** | 1 / 0 / 238 | 0 / 2 / 237 | 0 / 2 / 237 | 239 |
| F_ESCALATION | 63 / 1 / 251 | 130 / 48 / 137 | 130 / 48 / 137 | 315 |
| L_INAPP_MICRO | 239 / 1 / 191 | 105 / 206 / 120 | 105 / 206 / 120 | 431 |
| **L_INAPP_HABITUAL** | 199 / 2 / 195 | 94 / 187 / 115 | **6 / 275 / 115** | 396 |
| L_DIGITAL_HABIT | 188 / 0 / 205 | 16 / 272 / 105 | **3 / 285 / 105** | 393 |
| L_ARCADE_TOKENS | 330 / 1 / 156 | 106 / 289 / 92 | 106 / 289 / 92 | 487 |
| L_ARCADE_ADAPTIVE | 263 / 0 / 195 | 49 / 262 / 147 | 49 / 262 / 147 | 458 |
| **L_PARKING_METER** | 140 / 2 / 195 | 0 / 165 / 172 | 0 / 165 / 172 | 337 |
| L_DONATION_BURST | 34 / 1 / 305 | 34 / 230 / 76 | 34 / 230 / 76 | 340 |
| L_WEEKLY_DONATION | 0 / 0 / 238 | 0 / 10 / 228 | 0 / 10 / 228 | 238 |
| L_SUBSCRIPTIONS / L_RECURRING_MONTHLY / L_WALLET_REPEAT | 0 / 0 / all | 0 / 0 / all | 0 / 0 / all | 214 / 202 / 244 |
| L_MERCHANT_RETRY | 4 / 0 / 236 | 0 / 15 / 225 | 0 / 15 / 225 | 240 |
| L_SMALL_REPEAT | 134 / 2 / 875 | 11 / 138 / 862 | 11 / 138 / 862 | 1,011 |

**No system detects** ordinary-amount CNP fraud or low-frequency testing (4–20 minutes apart). Both are new development types; both need issuer or authorization signals.

Wilson 95% intervals for every per-type rate are in `evaluation.json` (`block_rate_ci95`, `intercept_rate_ci95`).

## 11. Shadow recovery evidence (real Compose run)

Evidence: `recovery-validation.json`, from `deploy/validate_shadow_recovery.py`. It ran 4 challengers (P7, P8, P9, P10) behind the serving API with event copy enabled.

| Check | Result |
| --- | --- |
| Serving responses with shadow on and off | **Identical (120/120)** |
| Each challenger processed every event; DSIs in the container | 120 each; `dsi-b8f0daf9025d99df`, `dsi-d3624817da1b7ebe`, `dsi-c7803bc360cd4b39`, `dsi-2972bdfbc4363743` (match the registry) |
| Crash (SIGKILL of the service process; `init` is PID 1) | Restarted by policy (restart count 1); ready in **7.4 s** |
| Counters after the crash | Restored from the checkpoint (received 170 = 170 before) |
| 50 events re-sent after the crash | **All 50 counted as duplicates**, none re-scored |
| Graceful exit (SIGTERM) | Restarted (count 2); ready in 7.5 s |
| Stalled worker (fault hook, via a validation-only override file) | Watchdog exit 70 → restarted; ready in **6.5 s**; `watchdog_exits` 1 |
| Queue overflow (1-slot queue) | HTTP 429; serving p95 202 ms, 0 errors |
| `docker kill` | **Not restarted** (exit 137, restart count 0): Docker treats it as an operator stop. `compose up -d shadow` recovered in 7.7 s |
| Serving errors during crash, overflow and kill | **0** |
| Isolation | No published port; host connection to 8100 refused; non-root (10001); read-only root filesystem; 1 CPU; 768 MiB; 128 PIDs |
| Shutdown | 1.9 s, return code 0 |

**Recovery semantics:**

- **Recovered automatically:** process crash, process exit, stalled or repeatedly dying worker (in-process revival, then watchdog exit), and container OOM kill (restart policy, shown in Phase 9).
- **Needs an operator or orchestrator:** `docker kill` / `docker stop` (manual-stop semantics), daemon restarts with an explicitly stopped container, and repeated crash loops. Docker never restarts an *unhealthy* container by itself; the in-process watchdog covers the stall case.
- **Not restored after a restart:** per-wallet sequence state. This is by design; persisting it is the most sensitive data and would require deserialization. Affected wallets are counted (`cold_state_wallets`).
- **Lost on a hard crash:** up to 5 s of counters (`CHECKPOINT_SECONDS`).
- **Events not delivered:** dropped at the serving transport during outages (`dropped_send_failure` 60) and never retried; this is unchanged Phase 8 design.

**First recovery run.** It is kept as `recovery-validation-run1-validator-defects.json`. It failed 4 checks because of two defects *in the validator*, not in the service:

- its PID probe matched its own command line, so the SIGKILL never reached the service;
- the fault hook variable was not forwarded by Compose.

Both were fixed, and the rerun passed all 13 checks.

## 12. Deployment and latency benchmarks (Docker Desktop on a laptop; indicative only)

| Measure | Value |
| --- | --- |
| Serving p50 / p95, shadow off | 99.9 / 119.1 ms |
| Serving p50 / p95, shadow on (4 challengers) | 77.7 / 88.1 ms (no measurable overhead; differences are run-to-run noise) |
| Challenger scoring latency p50 / p95 / p99 | P7 12.0 / 17.6 / 54.8 ms; P8 11.6 / 16.9 / 24.5 ms; P9 11.5 / 17.4 / 60.9 ms; P10 11.5 / 17.7 / 62.5 ms |
| Delivery lag p50 / p95 / p99 | 49 / 155 / 256 ms |
| Shadow memory with 4 challengers | 142 MiB of 768 MiB (18.5%) |
| Start to ready | 5.1 s |
| Recovery (crash / exit / watchdog / operator) | 7.4 / 7.5 / 6.5 / 7.7 s |
| Throughput (single worker, 4 challengers scored in sequence) | about 22 events/s (4 × 11.5 ms median per event); not load-tested beyond the overflow test. Higher volume needs a challenger per worker or process |

## 13. Gate results (predeclared in `src/phase10/study.py` before the final run)

| Gate | Result | Evidence |
| --- | --- | --- |
| G1 critical security | **PASS** | Original suites 75/75 + 75/75 and 0 false blocks; fresh combined-signal takeover 150/150; fresh unauthorized repeat 144 ≥ Phase 9 |
| G2 slow card testing | **FAIL** | Slow-constant 3 blocks against production's 376 (allowed 82 against 165). Long slow-constant: 0 against 129, and allowed 373 against 358 |
| G3 known-merchant | **FAIL** | F_HABIT_MERCHANT_ABUSE 2 blocks against Phase 9's 122 (allowed unchanged at 136); the other known-merchant types are unchanged |
| G4 legitimate micro-payments | **PASS** | Total micro false blocks 269 against Phase 9's 370, and at most the serving model's count for every type |
| G5 recurring legitimate | **PASS** | Unchanged from Phase 9 |
| G6 missing-signal resilience | **FAIL** | Fraud allowed falls without payee age (2,722 against 3,093 with complete data), but the legitimate block rate rises by 4.6 points (limit 2) |
| G7 no fraud-type regression | **PASS** | |
| G8 customer friction | **PASS** | Legitimate block rate 9.8% against 11.0% (Phase 9); review rate 30.3% against 29.1% (limit 32.0%); synthetic false blocks per 10k 3.6 against 8.8 |
| G9 operational resilience | **PASS** | §11 (13/13 checks) |
| G10 experimental integrity | **PASS** | Lock, sources, marker and DSI (`validation-evidence.json`) |
| G11 real-world readiness | **FAIL** | No authorized wallet data, no mature labels, no independent review |

G1, G4 and G7 measure only per-type blocks; fraud reviewed and allowed are reported in §9–10. Every type that changed is in §10.

### Missing-signal analysis

Fresh simulation, D-P10 (D-P9 in parentheses).

| Signals withheld | Fraud blocked / reviewed / allowed | Legitimate block rate | Legitimate review rate |
| --- | --- | --- | --- |
| None | 4,250 / 2,936 / 3,093 (3,093) | 9.8% (11.0%) | 30.3% |
| Payee age (all transfers) | 4,989 / 2,568 / **2,722 (3,170)** | 14.4% (13.8%) | 29.8% |
| Merchant (all) | 3,779 / 3,317 / 3,183 (3,183) | 11.7% (11.7%) | 30.1% |
| Device, 20% unknown | 4,508 / 2,919 / 2,852 (2,852) | 11.8% (12.7%) | 30.4% |
| Age + merchant + 20% device | 4,614 / 3,138 / **2,527 (3,022)** | 17.7% (15.7%) | 30.3% |

**Missing merchant.** With merchant identity removed, the micro-relationship relief cannot apply, so D-P10 equals D-P9; no silent relief is granted.

**Ablation on the no-age set:** without the missing-age layer, fraud allowed returns to 3,170.

The worst-case policy is safe for security but costly in friction. A real deployment must make payee age a required field for transfers, or calibrate a missing-age prior on real data (§16).

## 14. Tests and verification

**Test matrix: INCOMPLETE (not yet a pass).** The 13-configuration run (`models/research/phase10-20261119/test-matrix.log`) recorded only three configurations before stopping:

| Configuration | Result |
| --- | --- |
| Serving | 178 passed |
| `models/candidate` | 178 passed |
| `models/ci-candidate` | **1 failed**, 177 passed (failure not yet diagnosed) |
| Phase 3 bundle | The runner crashed because pytest produced no output (exit code 4 = usage error) |

The remaining configurations did not run. `tests/test_phase10.py` (17 tests) passed on its own:

- v4 equality and the v5 contract;
- prefix causality;
- micro-relationship maturity and the missingness encoding;
- guard precedence;
- missing-age policies;
- scalar–vectorized parity;
- missing-signal degradation;
- fresh partitions;
- DSI continuity;
- the service checkpoint, duplicates, dead letters, bounded queue, watchdog, deterministic replay and serving isolation.

The full matrix must be rerun and the `ci-candidate` failure explained before any claim about the full suite.

**Validation tooling.** `python -m src.phase10.validate` writes `validation-evidence.json`:

- 5 bundles verified;
- 8 phase locks are expected to match (rerun `python -m src.phase10.validate` after the test matrix);
- datasets verified;
- final gates as in §13;
- `independent_review: PENDING`.

**Hash comparison** against the 304-file snapshot:

- **Changed:** only the opt-in shadow deployment files (`docker-compose.yml`, `Dockerfile.shadow`, `.dockerignore`) and the shared documentation and governance files.
- **Byte-identical:** all model artifacts, earlier research results and reports, `app/` and every earlier `src/` module.

**A unit-test pass is not fraud-quality validation**; the fraud-quality evidence is §9–13.

## 15. Model risk management alignment (proportionate; not a compliance claim)

**References:**

- **Federal Reserve SR 26-2** (17 April 2026, with the OCC and FDIC). It supersedes SR 11-7 and SR 21-8 and is aimed mainly at organizations with more than $30 billion in assets. I verified the letter's date, its scope and what it replaces on federalreserve.gov. Its attachment (SR 26-2a1) could not be text-extracted in this environment, so its detailed expectations are **not verified here**.
- **PRA SS1/23, the NIST AI RMF and PCI DSS v4.0.1:** as reviewed in `docs/research/GLOBAL-BANKING-FRAUD-BENCHMARK.md` (not re-verified in Phase 10).
- **Central Bank of Egypt requirements:** remain **unverified**; a legal review is needed.

**Implemented:**

- inventory and DSI registration;
- intended use and limitations (§16);
- data lineage (seeds, fingerprints, partitions);
- validation evidence package;
- change record (dev v1 superseded with its reason);
- monitoring counters, including cold-state, dead-letter and watchdog counters;
- rollback (unset `FRAUD_SHADOW_URL`; the shadow never affects serving);
- incident escalation (§16).

**Independent validation: PENDING.** No reviewer outside development has examined this work.

## 16. Real-data limitations, risks and next requirements

1. **Slow, low-frequency and ordinary-amount card testing.** Twins prove that current signals cannot separate these attacks from legitimate micro-repeats.
   - **Minimum additional signal:** issuer response or decline codes and authorization outcomes per attempt. Card testing produces declines; arcade and in-app purchases are approved.
   - **Also needed:** the merchant category code.
   - These must come from an authorized processor feed; they must not be fabricated.
2. **R5 adversarial cost.** A fraudster at a habitual merchant is reviewed instead of blocked (120 attempts). Before R5 could be trusted, device and session security evidence must show that it is the owner's session.
3. **Payee age.** Make it mandatory for transfers in the data contract, with a supply SLA, or calibrate missingness on real data. The worst-case policy costs 4.6 points of legitimate blocks.
4. **Other evidence gaps:**
   - one generator family for development and final data;
   - hypothetical costs (cost10 floor of $25 per allowed attempt, with sensitivity at $10/$50 in `evaluation.json`);
   - no protected attributes for fairness;
   - Docker Desktop latency only.
5. **Incident escalation:**
   - watchdog exits or crash loops more than 3 per hour: page the shadow owner;
   - any serving error correlated with the shadow: disable event copy immediately;
   - DSI mismatch at start: refuse to serve shadow, and investigate.

   Owners are still **to be assigned** (inventory).

## 17. Reproduction

```powershell
.\.venv\Scripts\python.exe -m src.phase10.diagnose --output models/research/phase10-replication
.\.venv\Scripts\python.exe -m src.phase10.study develop  --output models/research/phase10-replication
.\.venv\Scripts\python.exe -m src.phase10.study evaluate --output models/research/phase10-replication
.\.venv\Scripts\python.exe deploy/validate_shadow_recovery.py --evidence recovery-validation.json
.\.venv\Scripts\python.exe -m src.phase10.validate --out validation-evidence.json
```

## 18. Recommendation

**EXPERIMENTAL.** Keep production unchanged.

**Why D-P10 does not qualify:** it fails G2 (slow card testing), G3 (habit-merchant abuse against R5), G6 (friction cost of missing-signal safety) and G11 (real-world readiness).

**What D-P10 does deliver:**

- 11% fewer false blocks than D-P9 with equal fraud allowed;
- explicit, tested handling of missing critical signals;
- a recovery-verified four-challenger shadow platform.

**What is not ready:** none of these makes the candidate ready to shadow for promotion while its known security trade-offs are unresolved.

**Next engineering and data requirement:** an authorized processor feed with authorization outcomes and decline codes per attempt, plus mature labels, run in the four-challenger shadow under an orchestrator (task T-013).


---

# Part B: Clearline wallet production-safety audit (2026-11-21)

Scope: the Node.js wallet (`web/`) that scores customer transfers with the frozen model `3c63142a5991`. All evidence is **synthetic or local**. Nothing here is real-world performance.

## B.1 Verdict: **READY FOR CONTROLLED SHADOW EVALUATION**

**Engineering prerequisites met:**

- **Parity.** The Node scorer matches the Python reference exactly on identical inputs.
- **Failure handling.** Scoring and policy failures fail closed.
- **Money correctness.** Money is conserved; every held payment has an audited release or reject path.

**Not ready for live decisions on real money, for three reasons:**

1. The frozen model alone intercepts only about 15% of the synthetic fraud scenarios.
2. The wallet-policy limits are provisional and uncalibrated.
3. There is no real outcome data.

The next step is to replay or mirror real, authorized wallet traffic with labels, without acting on the decisions (§B.9).

## B.2 Baseline (before any change)

- **No Git:** the folder is not a Git repository, so no commit could be recorded.
- **Hashes:** 121 files under `models/`, `web/`, `src/`, `app/` and `tests/`, in `models/research/wallet-audit-20261121/baseline-hashes.json`.
- **DSIs**, unchanged:
  - production `dsi-da96871511b9fd3a`;
  - P7 `dsi-b8f0daf9025d99df`;
  - P8 `dsi-d3624817da1b7ebe`;
  - P9 `dsi-c7803bc360cd4b39`;
  - P10 `dsi-2972bdfbc4363743`.
- **Model export:** `web/serving-model.json` SHA-256 `83777fd7…184d`, matching `web/serving-model.sha256`.
- **Database backup:** a consistent copy of the live wallet database (`VACUUM INTO`, read-only) in `data/backups/clearline-before-wallet-audit-20261121.db`. The live database was never written.

## B.3 Confirmed findings (severity order)

| # | Severity | Finding | Evidence | Resolution |
| --- | --- | --- | --- | --- |
| 1 | Critical | The model alone misses domestic takeover. A $5,000 transfer from a new device to a 2-day-old account scored 0.38 (block line 0.455). | App scorer probe; scenario suite: the model intercepts 15.1% of fraud cases (seed 202) | `wallet-policy-2` holds these for review (§B.5) |
| 2 | Critical | Cold start: a first transfer is its own baseline (`amount_over_user_avg` = 1). A $500 first transfer to a new recipient scored 0.18. | Live ledger (read-only); identical rule in `src/features.py` (`average = mean if n else amount`) | W1, W2. The model semantics are unchanged (frozen). |
| 3 | High | Probe bypass: an approved $1 payment made a mule "known" minutes later, so v1 skipped every rule. | `policy.test.js` probe test: v1 allows, v2 holds | v2 trusts a recipient only after an approved payment at least 24 hours old |
| 4 | High | Fabricated location: every sign-in and transfer was recorded as Egypt (`'EG'` hardcoded). | `ledger.js` (`createAccess`, `transfer`) | Recorded as unknown. An unknown country is never treated as a new country, and the UI shows "Not observed". |
| 5 | High | No authentication telemetry: failed sign-ins and password resets were not recorded or used. | `login()` stored nothing | `auth_failures` and `credential_events` tables, plus rules W6 and W7. Activation is not counted as a reset. |
| 6 | High | A held payment had no release or reject path. The customer was told "while it is reviewed", but no review outcome existed. | `ledger.js` and `ui.jsx` before the change | `resolveHold`: release re-checks the balance and the sign-in in one transaction; reject is final; both are one-way and audited. A payment the customer reported cannot be released. |
| 7 | Medium | Policy v1 hard-blocked legitimate customers through uncalibrated rules. | Seed 202: v1 blocked 109/400 legitimate "device upgrade, bigger payment" cases | v2 policy rules only hold; only the model or a locked session blocks |
| 8 | Medium | W2 fired on zero or insufficient balances, creating cases for impossible payments. | Tests | v2: the balance must be positive and cover the transfer |
| 9 | Medium | W5 held every 3-way split bill (300/300 on the design seed). | Scenario suite | v2: at least $150 sent to new recipients within the hour |
| 10 | Info | The review band 0.45–0.455 is effectively unused: 0.1% of model scores. | Scenario suite, both seeds | Frozen thresholds kept. In practice, holds now come from the policy, as documented. |
| 11 | Info | The earlier Python matrix failures did not reproduce. | 180/180 under the serving, `ci-candidate` and Phase 3 bundles | Classified as environment load: they recurred neither in isolation nor in sequence, and the only concurrent process was the Docker run. |

**Checked and not defective:**

- **Payments in one SQLite transaction.** Scoring, policy, settlement and recording happen in one `BEGIN IMMEDIATE` transaction, and the debit is a conditional update (`balance >= amount`). There is no TOCTOU gap and no negative balance.
- **Concurrency and idempotency.** Two connections competing for one balance conserve money (test). Idempotency keys are required, and reusing a key with different details returns 409.
- **No bypass route.** The only customer payment route is `/api/transfers`. Administrator credits are deliberate, unscored and audited. The risk exercise runs in a rolled-back savepoint.
- **Currency.** The wallet is USD-only (integer cents, `readAmount`); the policy assumes USD.
- **Recipients and device.** Recipient identifiers are normalized, and payments to oneself are refused. The recipient age comes from the wallet's own creation time. The device is a server-issued random cookie. It is not a hardware fingerprint and can be copied together with the session cookie.

## B.4 Decision-precedence contract (as implemented in `ledger.transfer` → `authorize`)

The steps run in this order:

1. **Authentication and authorization.** A valid session cookie is required; customer routes need the customer role and administrator routes the admin role. Cross-site writes are refused.
2. **Session validity.** The session must be unexpired and not locked. A locked session gives BLOCK before scoring, whatever the model says.
3. **Input validation.** The amount must be at most 2 decimals and above 0; the recipient must exist and not be the sender; the idempotency key is checked.
4. **Integrity.** Steps 4–8 run in one exclusive SQLite transaction.
5. **Model.** The frozen model gives a score and ALLOW, FLAG or BLOCK. Takeover overrides block and lock the session.
6. **Wallet policy** (`wallet-policy-2`). It can only raise ALLOW to HOLD; it never lowers, and never touches the score.
7. **Holds.** A HOLD moves no money and opens a case.
8. **Execution.** An ALLOW settles with a conditional debit, or ends as INSUFFICIENT_FUNDS. The decision record stores the model decision, the policy rules, the final decision and the telemetry.

**Severity order:** ALLOW < HOLD < BLOCK.

**Meanings:**

- **BLOCK** is final for that attempt. The customer may start a new transfer, which is scored again.
- **HOLD** is reversible only by an administrator. Release settles now, after re-checks; reject is final.

**Failure policy:** any exception in steps 5–8 rolls back the whole transaction, so nothing is recorded and no money moves (tested). If the model export checksum fails, the server refuses to start.

## B.5 `wallet-policy-2` (provisional limits; not banking standards; never calibrated on real outcomes)

All rules apply only to a recipient without an approved payment at least 24 hours old, and only HOLD:

- **W1:** fewer than 3 trusted payments and more than $250.
- **W2:** at least 80% of a positive balance that covers the transfer, and at least $200.
- **W3:** at least 5 times the usual amount and at least $200. W3B is the same case with a new device or a recipient account under 7 days old.
- **W4:** a new device sending at least 3 times the usual amount and at least $100.
- **W5:** at least 3 new recipients and $150 within an hour.
- **W6:** at least 3 failed sign-ins in the hour before the session.
- **W7:** a password reset in the last 24 hours. W6 and W7 apply from $50.

**Rollback:** `CLEARLINE_POLICY=wallet-policy-1`. The model decision and score are always preserved.

## B.6 Scenario comparison (synthetic; held-out seed 202; 400 cases per scenario)

`models/research/wallet-audit-20261121/scenarios-eval-seed202.json`. Design iterations used seed 101 only. Labels are generator assumptions. Cells read Allow / Hold / Block.

| Scenario | Model alone | Model + v1 | Model + v2 |
| --- | --- | --- | --- |
| Legit: new wallet, small first payment | 400 / 0 / 0 | 400 / 0 / 0 | 400 / 0 / 0 |
| Legit: new wallet, rent $250–1,500 | 400 / 0 / 0 | 0 / 400 / 0 | 0 / 400 / 0 |
| Legit: known recipient, normal amount | 400 / 0 / 0 | 400 / 0 / 0 | 400 / 0 / 0 |
| Legit: new recipient, normal amount | 400 / 0 / 0 | 400 / 0 / 0 | 400 / 0 / 0 |
| Legit: big purchase, new recipient | 390 / 0 / 10 | 12 / 378 / 10 | 12 / 378 / 10 |
| Legit: device upgrade | 400 / 0 / 0 | 400 / 0 / 0 | 400 / 0 / 0 |
| Legit: device upgrade, larger payment | 400 / 0 / 0 | 14 / 277 / **109** | 14 / 386 / **0** |
| Legit: dormant account returns | 400 / 0 / 0 | 400 / 0 / 0 | 400 / 0 / 0 |
| Legit: full balance to family (known) | 274 / 3 / **123** | 271 / 6 / 123 | 271 / 6 / 123 |
| Legit: split bill with 3 friends | 400 / 0 / 0 | 0 / 400 / 0 | 400 / 0 / 0 |
| Fraud: domestic takeover, new device, drain | 298 / 0 / 102 | 1 / 50 / 349 | 1 / 297 / 102 |
| Fraud: stolen phone, drain | 304 / 0 / 96 | 11 / 220 / 169 | 11 / 293 / 96 |
| Fraud: failed sign-ins then takeover | 400 / 0 / 0 | 75 / 148 / 177 | 0 / 400 / 0 |
| Fraud: password reset then takeover | 400 / 0 / 0 | 218 / 146 / 36 | 0 / 400 / 0 |
| Fraud: mule fan-out | 364 / 0 / 36 | 0 / 364 / 36 | 35 / 329 / 36 |
| Fraud: $1 probe then large | 195 / 7 / 198 | 195 / 7 / 198 | 18 / 184 / 198 |
| Fraud: spike after long history | 361 / 0 / 39 | 13 / 37 / 350 | 13 / 348 / 39 |
| Fraud: new account cash-out | 400 / 0 / 0 | 0 / 400 / 0 | 0 / 400 / 0 |
| Fraud: dormant account takeover | 336 / 1 / 63 | 8 / 76 / 316 | 8 / 329 / 63 |

**Aggregates.** These are averages over the scenario mix, not over any real population of customers.

| System | Fraud intercepted | Fraud value intercepted | Legitimate held | Legitimate blocked | Legitimate value disrupted |
| --- | --- | --- | --- | --- | --- |
| Model alone | 15.1% | 23.8% | 0.1% | 3.3% | 15.7% |
| Model + v1 | 85.5% | 93.4% | 36.5% | 6.0% | 67.0% |
| Model + v2 | 97.6% | 99.6% | 29.3% | 3.3% | 66.6% |

**What this shows:**

- **The trade-off is explicit.** v2 turns almost every fraud scenario into a reversible hold. It also holds legitimate look-alikes that current signals cannot separate: new-wallet rent, big purchases, and a device upgrade with a bigger payment.
- **Model false positives remain.** The model blocks 123/400 legitimate full-balance transfers to family. The policy cannot undo this, by contract.
- **Review band.** Only 0.1% of model scores fall in the 0.45–0.455 review band.

## B.7 Parity and tests (run in this session)

**Node and Python parity** (`tests/test_web_parity.py`, using `web/parity-cli.mjs`):

- **Scores:** 600 random vectors against the production bundle. The maximum discrepancy is 0 for risk, XGBoost, Isolation Forest and rules, with 0 decision mismatches.
- **Features:** 960 attempts over random histories. The maximum discrepancy is 2.3e-13.

| Command | Result |
| --- | --- |
| `npm test` | **21 passed, 0 failed, 0 skipped**: policy (W1–W7, boundaries, combinations, missing telemetry, probe, v1/v2), payments (duplicates, two connections, fail closed, hold lifecycle, reported and locked, insufficient funds, telemetry, rollback policy, HTTP authorization), admin, Omar exact decisions |
| `pytest -q` (serving bundle) | **180 passed** |
| `FRAUD_MODEL_DIR=models/ci-candidate pytest -q` | **180 passed** |
| `FRAUD_MODEL_DIR=models/research/phase3-frozen/candidate pytest -q` | **180 passed** |
| Browser (throwaway database on port 8502, since deleted) | Command center, decision path (model ALLOW, then W1 hold, final HOLD, country "Not observed"), release with confirmation, rules card |

**Hash comparison after the change** (`post-change-hash-diff.json`):

- **Changed** (all in `web/`): `ledger.js`, `policy.js`, `policy.test.js`, `risk.js`, `server.js`, `ui.jsx`, `wallet.css`.
- **Unchanged:** every model artifact, the model export and checksum, and all `src/` and `app/` files.

## B.8 Deployment (needs the owner's action)

1. Stop the running wallet on port 8501 and start it again with `npm start` (`dist/` is already rebuilt).
2. On start, new tables are created additively (`auth_failures`, `credential_events`, `payment_reviews`). Nothing is dropped or rewritten. A backup is in `data/backups/`.
3. The default policy is `wallet-policy-2`. To roll back, set `CLEARLINE_POLICY=wallet-policy-1` and restart. `/health` reports the active policy.
4. Existing held payments can be released or rejected under **Investigations**. Older sign-ins keep their recorded "EG"; new ones are recorded as unknown.

## B.9 Remaining risks and real-data requirements

**Remaining risks:**

- The policy limits are uncalibrated, and the legitimate hold workload is unknown for real customers.
- The model blocks some legitimate full-balance transfers to known recipients.
- The device cookie is not a hardware fingerprint; there is no MFA or step-up channel, and no IP geolocation.
- The model was trained only on synthetic data, and its "probability" is calibrated on synthetic data only.
- No independent validation has taken place.

**Minimum data to validate and calibrate**, from an authorized wallet:

- at least 3–6 months of transfers with sender and recipient pseudonymous IDs, amounts, timestamps, device and session identifiers, sign-in telemetry (failures, resets, MFA results if added) and observed geolocation;
- mature outcome labels (confirmed fraud, chargebacks, customer disputes, investigation results), with label dates;
- the outcomes of every hold (released or rejected);
- enough confirmed takeovers per typology to estimate recall with confidence intervals.

**Process:** run the model and both policies in shadow on that data, without acting. Choose limits by measured fraud value against legitimate holds. Then commission independent validation before any restricted pilot.
