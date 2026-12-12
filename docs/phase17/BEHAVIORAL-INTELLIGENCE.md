# Behavioral intelligence (Phase 17)

**Module:** `src/phase17/features.py`. It is a research-only, point-in-time feature engine over the Phase 15 contract extract.

**Production is untouched:** the production feature contract (`src/features.py`, `web/risk.js`) was not modified, and no serving module imports Phase 17 (this is tested).

## Causal rules, enforced in code and tests

- A prior payment counts only if its `event_time` is before the decision **and** its `observed_at` is at or before the decision. A payment still in flight is invisible (`test_a_payment_not_yet_observed_is_invisible`).
- A prior payment's authorization outcome counts only after its `authorization_known_at`.
- Authentication events count only after their `observed_at`. Outside a wallet's declared `auth_coverage`, authentication features are missing (NaN), never zero.
- `outcomes` and `truth.json` are never read. Adding or removing outcomes changes no feature (tested).
- Missing stays missing (NaN). XGBoost routes missing values natively; the logistic model imputes the median and adds explicit missing-value indicators.

**Checks:**

- **Future invariance:** altering every payment after a cutoff changes no feature before it.
- **Reconstruction:** for sampled payments, features rebuilt from *only* the rows observed at decision time equal the full build exactly.

## Features (16, all from one wallet's own data)

| Feature | Meaning |
|---|---|
| `log_amount` | log(1 + amount in dollars) |
| `balance_share` | amount ÷ balance before the payment (capped at 5) |
| `hist_n_approved` | log count of prior approved payments |
| `amt_vs_median` | log amount minus the median of prior approved log amounts |
| `amt_robust_z` | the same, divided by MAD × 1.4826 + 0.1 |
| `amt_pct_rank` | share of prior approved amounts below this one |
| `amt_vs_max` | log amount minus the largest prior log amount |
| `hour_dev` | circular distance from the median local hour of past payments |
| `log_min_since_last` | log minutes since the last observed attempt |
| `device_known` | device used in a prior approved payment |
| `device_age_hours` | hours since the device was first seen, in a sign-in or a payment |
| `failed_auth_1h`, `failed_auth_24h` | failed sign-ins observed in the window |
| `reset_hours` | hours since an observed password reset (capped at 720) |
| `new_device_signin_minutes` | minutes since a sign-in from a never-before-seen device |
| `tenure_days` | account tenure |

## Results (candidate C, behavioral only, XGBoost)

**Held-out seeds:** PR-AUC 0.971 [0.958, 0.981], recall 0.930 at 1.53% legitimate disruption. Production: 0.834 and 0.769 at 1.75%.

**What behavioral intelligence adds that production lacks:**

- **Seasoned-mule takeover:** 0% → 100% caught, from device age and novelty after a takeover sign-in.
- **Familiar-device and own-device scams:** no help. Moderate scam: 0%.
- **Large payments to known contacts:** no help. Still 88% flagged, because without relationship features a large amount still looks anomalous.
- **Friction trade-off:** C flags 29% of genuine new-phone payments, where production flags 0%.

**Lowest friction under a seller-heavy mix.** If new-seller payments were ten times more common, C's legitimate disruption would be 5.5%, against production's 6.5% and D1/E's 11–12%. C is the only candidate that does not trade large-known friction for seller friction.

## Ablation (development, E minus the behavioral group)

| Measure | E | E minus behavioral |
|---|---|---|
| PR-AUC | 0.9975 | 0.9916 |
| Recall at a 0.25% budget | 0.964 | 0.883 |
| Hard-subset disruption | 0.71 | 0.79 |

Behavioral features carry real weight, mostly through device age and novelty and balance share.

## Robustness (held-out seeds)

| Missing signal | Recall | Legit disruption |
|---|---|---|
| none | 0.930 | 1.53% |
| device | **0.566** | 0.75% |
| authentication events | 0.904 | 1.02% |

C depends on device continuity. Any deployment needs device identifiers that persist reliably (app-instance ID, platform attestation).

## Cold start: the most important limitation

C was trained on customers with at least 5 weeks of observed history. On the held-out seeds, the share of legitimate payments it flags falls as history accumulates:

| Week | C | Production |
|---|---|---|
| 0 | **75.0%** | 1.9% |
| 1 | 56.4% | 0.2% |
| 2 | 48.9% | 0.1% |
| 3 | 12.1% | 0.1% |
| 4 | 1.0% | 0.1% |

Behavioral baselines need history. **Any use requires a history-maturity gate:** score only wallets with enough observed history, and fall back to production otherwise. The model needs training data that includes short-history customers.
