# Model comparison (Phase 17)

> **Simulation evidence only.** No real wallet outcome data exists, so the **real-wallet superiority gate remains blocked**. Every number here describes how the candidates fit the Phase 17 simulator, not real-world performance.

**Evidence:**

- `models/research/phase17-20261121/evaluation.json`: one-shot. `FINAL_EVALUATION_STARTED` was written at 2026-11-21T18:05:56Z, after freezing at 18:04:03Z.
- `development.json`
- `frozen/frozen.json`

## Protocol

**Data:** `web/sim17.mjs`, which drives the unmodified ledger under production wallet-policy-2.

| Role | Seeds | Size | Mule reuse |
|---|---|---|---|
| Development | 1701–1704 | 5,546 evaluation-window payments, 557 fraud | 0.5 |
| Held-out final | 1711–1713 | 4,137 payments, 415 fraud | 0.5 |
| Assumption stress | 1721–1722 | 2,589 payments, 278 fraud | 0 |

Only evaluation-window payments (days 35–49) are used. Fraud occurs only there, so including the history window would let tenure and count features act as a time shortcut.

**Inputs.** Features come from the contract extract alone (`src/phase17/features.py`). Labels come from `truth.json`, for training targets and scoring only.

**Fixed hyperparameters, no tuning:**

- XGBoost: depth 3, 300 trees, learning rate 0.05, subsample 0.8, λ = 5;
- logistic regression: C = 0.5, median imputation plus missing-value indicators, standardized.

**Thresholds.** Each candidate's threshold matches production's own legitimate-disruption rate on development data: 1.78%, taken from out-of-fold leave-one-seed-out scores. Thresholds at 0.25%, 0.5% and 1% are also frozen.

**Intervals.** 95% intervals come from a 1,000-replicate cluster bootstrap over sender wallets, with differences paired against production (A).

## Candidates

| ID | Inputs | Algorithm |
|---|---|---|
| A | frozen production `3c63142a5991` plus wallet-policy-2, as actually decided by the ledger | — |
| B | the same 22 production features, freshly fitted | XGBoost |
| C | behavioral, single wallet (16) | XGBoost |
| D1 | behavioral + relationship, single wallet (21) | XGBoost |
| D | D1 + recipient network, processor-wide (27) | XGBoost |
| E | D + temporal (33) | XGBoost |
| E-LR | same as E | regularized logistic regression |
| F | E + Isolation Forest score | XGBoost |
| R | rule: first payment to an account under 30 days old | rule |

LightGBM and CatBoost were not used. They are not installed in the serving environment, and AGENTS.md forbids new dependencies without a recorded decision. XGBoost and logistic regression bracket the model families, and nothing here suggests a different booster would change the conclusions.

## Held-out final (seeds 1711–1713)

At each candidate's frozen threshold:

| | PR-AUC [95% CI] | Recall [CI] | Legit disruption [CI] | Fraud value stopped | Missed | Recall − A [CI] |
|---|---|---|---|---|---|---|
| A production | 0.834 [0.790, 0.872] | 0.769 [0.700, 0.829] | 1.75% [1.4, 2.2] | 98.1% | 96 | — |
| B production features, refit | 0.978 [0.967, 0.986] | 0.978 | 1.72% | 99.9% | 9 | +0.15 to +0.27 |
| C behavioral | 0.971 [0.958, 0.981] | 0.930 | 1.53% | 96.8% | 29 | +0.10 to +0.23 |
| D1 single wallet | 0.992 [0.988, 0.996] | 0.998 | 1.72% | 99.8% | 1 | +0.17 to +0.30 |
| D + network | 0.999 [0.998, 1.000] | 1.000 | 1.69% | 100% | 0 | +0.17 to +0.30 |
| E + temporal | 0.999 [0.998, 1.000] | 1.000 | 1.75% | 100% | 0 | +0.17 to +0.30 |
| E-LR | 0.998 [0.997, 0.999] | 1.000 | 2.15% | 100% | 0 | +0.17 to +0.30 |
| F hybrid | 0.999 [0.997, 1.000] | 1.000 | 1.72% | 100% | 0 | +0.17 to +0.30 |
| R rule | 0.504 [0.445, 0.561] | 0.586 | 1.75% | 73.1% | 172 | −0.24 to −0.12 |

**Disruption against A.** No candidate's change in legitimate disruption is distinguishable from zero. Every paired interval spans 0, except E-LR, whose interval is −0.1 to +0.9 percentage points.

**Recall at tighter frozen budgets:**

| Candidate | 0.25% budget | 0.5% budget | 1% budget |
|---|---|---|---|
| B | 0.781 | 0.827 | 0.913 |
| C | 0.858 | 0.882 | 0.906 |
| D1 | 0.887 | 0.937 | 0.978 |
| D | 0.976 | 0.993 | 1.000 |
| E | 0.973 | 0.998 | 1.000 |

**Calibration** (in-simulation): Brier 0.0025–0.012 and expected calibration error (ECE) 0.003–0.007 for every fitted candidate. A's score is a policy blend, not a probability.

**Stability within the window:** PR-AUC differs by at most 0.012 between the first and second week, for production and every candidate.

## Per scenario on the held-out seeds (share flagged)

| Scenario | n | A | B | C | D1 | D | E |
|---|---|---|---|---|---|---|---|
| F_app_scam_moderate | 24 | 0.00 | 0.83 | 0.00 | 1.00 | 1.00 | 1.00 |
| F_seasoned_mule | 72 | 0.00 | 0.93 | 1.00 | 1.00 | 1.00 | 1.00 |
| F_session_hijack (familiar device) | 24 | 1.00 | 1.00 | 0.96 | 0.96 | 1.00 | 1.00 |
| Other fraud (5 scenarios) | 295 | 1.00 | 1.00 | 0.87–1.00 | 1.00 | 1.00 | 1.00 |
| L_large_known_recipient | 24 | **0.92** | 0.04 | 0.88 | **0.00** | 0.04 | 0.04 |
| L_new_seller | 24 | 1.00 | 0.96 | 0.83 | 1.00 | 0.96 | 1.00 |
| L_seller_repeat_buyer | 41 | **0.00** | 0.32 | 0.00 | **0.54** | 0.56 | 0.61 |
| L_password_reset | 24 | 0.58 | 0.58 | 0.08 | 0.33 | 0.17 | 0.17 |
| L_new_phone | 24 | 0.00 | 0.04 | 0.29 | 0.04 | 0.00 | 0.00 |
| L_gift_new_recipient | 24 | 0.12 | 0.08 | 0.04 | 0.08 | 0.00 | 0.00 |
| routine (3,441) | — | 0.00 | ≤0.01 | 0.00 | ≤0.01 | ≤0.01 | ≤0.01 |

## Assumption stress: no mule reuse (seeds 1721–1722)

| | PR-AUC | Recall | Legit disruption | Moderate scam flagged |
|---|---|---|---|---|
| A | 0.821 | 0.770 | 1.95% | 0.00 |
| C | 0.971 | 0.935 | 1.69% | 0.06 |
| D1 | 0.991 | 0.996 | 1.69% | 0.94 |
| D | 0.998 | 1.000 | 2.12% | 1.00 |
| E | 0.999 | 1.000 | 2.12% | 1.00 |

Removing mule reuse barely changes anything. The network features were therefore not what caught the moderate scams; see `FAILURE-MODE-ANALYSIS.md` for what did.

## Robustness: a signal missing at inference (held-out seeds)

| Masked signal | C | D1 | E (XGBoost) | E-LR |
|---|---|---|---|---|
| none | 0.930 / 1.53% | 0.998 / 1.72% | 1.000 / 1.75% | 1.000 / 2.15% |
| recipient age | — | 0.880 / 0.32% | 0.998 / 0.86% | 0.998 / 1.56% |
| device | **0.566** / 0.75% | 0.937 / 1.40% | 1.000 / **11.8%** | 0.961 / 1.10% |
| authentication events | 0.904 / 1.02% | 0.995 / 1.69% | 1.000 / 1.69% | **0.814** / 0.00% |
| network (single-wallet deployment) | — | — | 1.000 / **22.6%** | 1.000 / 3.44% |

Each cell is recall / legitimate disruption.

**The XGBoost models fail open on friction.** When the device or network signal they were trained on disappears, legitimate disruption multiplies 7–13×. A model trained with processor-wide features must not run where only one wallet's data exists.

## Cost

**Single-row scoring:**

| Candidate | p50 | Model size |
|---|---|---|
| XGBoost (B–E) | 0.49–0.64 ms | 0.26–0.31 MB JSON |
| E-LR | 0.17 ms | 3 KB |
| Rule | 0.06 ms | — |
| **F hybrid** | **12.2 ms** (scikit-learn Isolation Forest) | — |

**Feature construction:** 0.52 ms per payment when built in batch from an extract. Online cost depends on indexed history lookups, which were not built here.

**Memory:** peak process RSS was 153 MB before loading and 318 MB after loading and scoring all candidates over 3 seeds. Most of that is the pandas data, not the models.

## What the numbers do and do not show

1. **Refitting alone explains most of the gain.** B uses production's own 22 features and goes from 0.834 to 0.978 PR-AUC. Most of the apparent gain comes from fitting this simulator's distribution, not from new intelligence. The other candidates add 0.01–0.02 PR-AUC over B.
2. **D, E and F are indistinguishable from each other.** Their PR-AUC intervals overlap almost entirely. Temporal features and the anomaly score add nothing measurable (see the ablations in `TEMPORAL-INTELLIGENCE.md`).
3. **Every result is conditional on the mature-history window.** Applied to all weeks, every candidate flags 56–96% of legitimate payments in week 0, where production flags 1.9% (`coldstart.json`). See `CUSTOMER-FRICTION-ANALYSIS.md`.
