# Phase 17 final report: fraud intelligence, behavioral learning and model improvement

**Date:** 2026-11-21. **Agent:** Claude Code. **Task:** T-026. **Decision:** D-031.

**Evidence:** `models/research/phase17-20261121/`.

> **Simulation evidence only.** No genuine wallet outcome data exists. **The real-wallet superiority gate remains blocked.** No candidate is described here as smarter because a synthetic score rose.

## Decision

- **Production:** keep it unchanged (`3c63142a5991`, wallet-policy-2, W1, thresholds, fast flag off). No candidate replaces or modifies it.
- **Shadow:** offer **D1 (single-wallet behavioral + relationship, XGBoost)** as the primary candidate, with **C** and **E-LR** as comparators. Shadow use needs a history-maturity gate and real data (T-012/T-013).
- **Most defensible architecture:** a gradient-boosted model on point-in-time, single-wallet behavioral and relationship features. It needs a history gate, and production stays as the fallback. Network features belong only to a deployment that genuinely sees the network.

## What was built (all new files; no existing file changed)

| Component | Purpose |
|---|---|
| `web/sim17.mjs` | Research data generator on the Phase 16 simulator and the unmodified ledger. Fixes two generator shortcuts (genuine failed sign-ins, shared sellers) and makes mule reuse an explicit parameter. Outputs: contract extract, truth and production decisions, separate. |
| `src/phase17/features.py` | Point-in-time feature engine: 16 behavioral, 5 relationship, 6 network and 6 temporal features, plus 1 excluded shortcut |
| `src/phase17/study.py` | develop → freeze → one-shot evaluate → verify; JSON models with no pickle |
| `src/phase17/failure_modes.py`, `friction.py`, `coldstart.py` | separability analysis, decision tiers, history-maturity check |
| `src/phase17/shadow.py` | non-enforcing, hash-verified shadow adapter |
| `tests/test_phase17.py` | 11 tests: causality, missing signals, schema, reproducibility, artifact integrity, isolation, scenario coverage, shadow non-enforcement |

**Data:**

- development seeds 1701–1704: 5,546 evaluation-window payments, 557 fraud;
- held-out seeds 1711–1713: 4,137 payments, 415 fraud;
- stress seeds 1721–1722, with no mule reuse.

## Results (held-out seeds, matched to production's legitimate disruption of 1.75%)

| | PR-AUC [95% CI] | Recall | Large known flagged | Seasoned mule | Moderate scam | Disruption, sellers 10× | Week-0 disruption |
|---|---|---|---|---|---|---|---|
| A production | 0.834 [0.790, 0.872] | 0.769 | 92% | 0% | 0% | 6.5% | 1.9% |
| B production features refit | 0.978 | 0.978 | 4% | 93% | 83% | 9.0% | — |
| C behavioral | 0.971 | 0.930 | 88% | 100% | 0% | **5.5%** | 75% |
| **D1 single wallet** | 0.992 | 0.998 | **0%** | **100%** | 100%* | 11.1% | 56% |
| E full (with network and temporal) | 0.999 | 1.000 | 4% | 100% | 100%* | 11.8% | 96% |

\* The moderate-scam detection is a generator-parameter artifact (see below).

## Success criteria, answered

**Which important fraud cases remain undetectable:**

- Moderate authorized-push scams against genuine new merchants, from one wallet's data. Every separation the simulator shows comes from parameters I chose.
- Takeovers on a familiar device at normal amounts to recipients the victim already pays (not simulated, because no visible signal exists).
- Invoice redirection to established payees, because payee-detail changes are not recorded.

**Which new decision-time signals provide measurable value:**

| Signal | Effect | Real-world basis |
|---|---|---|
| Relationship history (`rel_n_prior`, `new_recipients_24h`) | large-known false declines 92% → 0% | plausible |
| Device age and novelty after a sign-in (`device_age_hours`, `new_device_signin_minutes`) | seasoned-mule takeovers 0% → 100% | plausible |
| Recipient account age | strong in the simulator | double-edged: it also flags genuine new merchants |

**Does behavioral intelligence improve research performance?** Yes in the simulator: C reaches 0.971 PR-AUC against 0.834. But B shows that refitting the existing features gets 0.978, so most of the gain is fitting this simulator. Behavioral features add genuine value on takeovers only.

**Do recipient relationships improve detection?** Single-wallet relationship features fix the largest friction failure. Processor-wide network features show no independent value once mule reuse is removed, and they make the model brittle when missing.

**Does temporal analysis add value?** Not beyond behavioral and relationship features. The ablation is identical, and the Isolation Forest hybrid costs 12 ms with no gain. The temporal effect that matters is **history maturity** (cold start), which disqualifies every candidate from use without a gate.

**Does legitimate-customer disruption decrease?** Overall disruption is unchanged at a matched budget (paired intervals span 0), and friction **moves**:

- **D1:** large known payments 92% → 0%; seller repeat buyers 0% → 54%.
- **Seller-heavy population:** D1 is worse than production (11.1% vs 6.5%); only C is lower (5.5%).
- **Cold start:** every candidate is far worse.

**Which architecture is most defensible?** Single-wallet gradient boosting (D1) with a history gate, plus production as the fallback. Logistic regression (E-LR) is the most robust when a signal is missing.

**Which models suit non-enforcing shadow evaluation?** D1 (primary), C and E-LR. Not F, R, or network models without network visibility.

**What still prevents production replacement:**

- no real outcomes;
- the cold-start failure;
- friction moved onto merchants;
- brittleness when a signal is missing;
- no independent validation or legal review.

See `PRODUCTION-ELIGIBILITY.md`.

## Validation (executed in this session)

| Check | Result |
|---|---|
| Python, full suite: serving, `ci-candidate`, `phase3-frozen` | **298 passed** each (287 earlier + 11 new) |
| Node wallet suite | 45/45 |
| Vite build | passed |
| Phase 13 verify | `FROZEN_INPUTS_OK` |
| Phase 17 frozen artifacts | `FROZEN_ARTIFACTS_OK` |
| Repository gate (secrets, paths, model identity, 65-file protected lock, flag off) | 0 problems, 321 files |
| Wallet identity in every generated seed | `dsi-wallet-b2c18f74b717e350` (production policy 2) |
| Hash diff against the Phase 15 baseline | Phase 17 changed no existing file; listed changes date from Phases 15 and 16 |

## Findings that changed this report during the work

1. **Unrealistic first scores.** The first development run scored about 0.997 PR-AUC. Investigation found a within-attack echo in the network features (fixed before freezing), and that the gain largely reflects the simulator's population mix.
2. **A trivial rule baseline and a hard-subset metric** were added before freezing, to test whether the models beat a simple rule and whether they could tell mules from new sellers.
3. **The cold-start failure** was found after evaluation, with frozen models, when the shadow adapter flagged 17% of a full extract.

## Reports

- `FAILURE-MODE-ANALYSIS.md`
- `BEHAVIORAL-INTELLIGENCE.md`
- `RECIPIENT-RELATIONSHIP-INTELLIGENCE.md`
- `TEMPORAL-INTELLIGENCE.md`
- `MODEL-COMPARISON.md`
- `CUSTOMER-FRICTION-ANALYSIS.md`
- `FEATURE-AVAILABILITY-AUDIT.md`
- `LEAKAGE-AND-REPRODUCIBILITY.md`
- `PRODUCTION-ELIGIBILITY.md`

## Next steps

1. Obtain authorized wallet data with outcomes (T-012/T-013), and the merchant, sign-in and payee signals listed in `FEATURE-AVAILABILITY-AUDIT.md`.
2. Rebuild candidates with short-history customers in training and a history-maturity gate.
3. Run the D1/C/E-LR shadow on real traffic, reporting by history maturity and recipient type.
4. Send the friction recommendations (hold rather than decline for established relationships; step-up for new-device takeovers) to independent risk and customer-impact review.
