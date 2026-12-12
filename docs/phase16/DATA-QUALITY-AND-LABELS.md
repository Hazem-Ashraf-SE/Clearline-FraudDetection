# Data quality, label maturity and decision-time features (Phase 16)

> **Simulation evidence only.** Reporting rates and delays are assumptions written into the simulator, not measurements.

## Decision-time feature availability

For every payment the wallet scored, `featureAudit` in `web/sim16.mjs` rebuilt the full feature vector. It used only rows inserted **before** that payment and the recipient's creation time, then compared the result with the vector the ledger stored at decision time.

| Seed | Payments checked | Mismatches |
|---|---|---|
| 1601 | 2,267 | 0 |
| 1602 | 2,223 | 0 |
| 1603 | 2,230 | 0 |

No feature used information that did not exist when the decision was made. The ledger holds no outcome labels, so labels cannot leak into features.

**Signals the wallet never observes:**

- sign-in country: always unknown, so the model's takeover pattern never fires (0 session locks in all runs);
- merchant category;
- issuer codes.

The Phase 11 shadow lists these per payment as `missingFeatures`.

## Export to the Phase 15 contract

Each seed's production run was exported to `extract.json` (contract `wallet-extract-v3`, `synthetic_fixture`) with HMAC-pseudonymous IDs:

- point-in-time balances;
- recipient creation and session start, each with its observation time;
- authentication events (failures, resets, successes) and coverage.

The labels went to a separate `truth.json`. The Phase 15 ingestion quarantined **0** rows in every seed.

**Assumed outcome process:**

- 75% of approved fraud and 50% of stopped fraud is eventually reported, after about 6 days (log-normal, 1.6–22 days);
- 70% of held legitimate payments are confirmed by the customer within about 2 days;
- other legitimate payments are never confirmed;
- observation delays: 80% under 2 s, about 15% up to 1 minute, about 5% 5–30 minutes.

## Label states versus the hidden truth (`label-maturity.json` per seed)

| Seed | Evaluated | True fraud | Confirmed fraud | Fraud never confirmed | Fraud labelled legitimate | Share of payments with a label |
|---|---|---|---|---|---|---|
| 1601 | +30 d / +120 d | 70 | 46 | 24 | **0** | 2.4% |
| 1602 | +30 d / +120 d | 70 | 39 | 31 | **0** | 1.9% |
| 1603 | +30 d / +120 d | 70 | 34 | 36 | **0** | 1.8% |

**How unconfirmed fraud is labelled:**

- at +30 days it is `insufficiently_mature` (60-day wallet maturity);
- at +120 days it is `unresolved`;
- it is never `confirmed_legitimate`.

## How much a naive evaluation would mislead

Wallet-policy-2 decisions are the same in every row. Only the labelling differs. Values are per seed, as 1601 / 1602 / 1603.

| Labelling | Fraud interception | Legitimate disruption |
|---|---|---|
| Generator truth | 77.1 / 77.1 / 77.1% | 0.91 / 0.46 / 0.65% |
| Naive: everything unconfirmed counts as legitimate | 71.7 / 64.1 / 70.6% | 1.85 / 1.79 / 2.00% |
| Confirmed labels only | 71.7 / 64.1 / 70.6% (34–46 frauds) | meaningless: 100%, from only 3–8 legitimate labels, all held payments |

**What this means:**

- **Interception:** the naive view understates it. Missed fraud is the fraud victims report most, while blocked attempts are often never confirmed.
- **Disruption:** the naive view overstates it two- to fourfold, because blocked but unreported fraud is counted as friction on good customers.
- **Confirmed labels only:** this cannot measure customer disruption at all, because legitimate payments are almost never confirmed.

**Before any real evaluation, two things are needed:**

- the share of stopped payments that were later confirmed, by follow-up;
- a measured reporting rate.
