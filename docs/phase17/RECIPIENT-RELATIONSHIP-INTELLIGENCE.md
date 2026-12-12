# Recipient relationship intelligence (Phase 17)

The recipient-side features fall into two groups that need **different data access**, and they are reported separately throughout.

## Group 1: relationship features (one wallet's own data, available today)

| Feature | Meaning |
|---|---|
| `rel_n_prior` | log count of prior approved payments from this wallet to this recipient |
| `rel_age_days` | days since this wallet's first observed attempt to this recipient (NaN if never) |
| `rel_amt_ratio` | log amount minus the median of prior approved amounts to this recipient |
| `recipient_age_days` | recipient account age, used only if `recipient_observed_at` is at or before the decision |
| `new_recipients_24h` | distinct first-time recipients in the last 24 h, the current one included |

## Group 2: network features (processor-wide view of the recipient, other senders only)

| Feature | Meaning |
|---|---|
| `rcpt_senders_7d`, `rcpt_senders_30d` | distinct *other* wallets that paid this recipient |
| `rcpt_new_rel_share_30d` | share of the recipient's inbound payments that were first-time relationships |
| `rcpt_in_24h` | inbound payments in the last 24 h |
| `rcpt_declined_30d` | inbound payments to this recipient that were declined, known by now |
| `rcpt_new_device_share_30d` | share of inbound payments sent from a device unknown to its sender |

**Graph scope.** This is a lightweight one-hop graph (sender → recipient ← other senders). No GNN was built: one-hop features already saturate the simulator, and the real-data requirements (a processor-wide payment graph with timestamps) are unavailable. A deeper architecture would have no evidence to stand on.

## Defects found and fixed before freezing

**Within-attack echo.** The first version counted the *current sender's own* earlier payments in the network features. An attacker's second payment to a mule then "saw" the first, restating velocity as network intelligence.

The fix excludes the sender's own wallet from every network feature. That information belongs to the relationship group.

**Recipient outbound activity was deliberately excluded.** In the simulator, mules and sellers never send money, so "recipient makes no payments" would be a pure generator artifact. Real mules do cash out quickly, but that behaviour isn't simulated, so no feature claims to measure it.

## Results

### Relationship features fix the biggest friction failure

| | Production (A) | Behavioral C | + relationship D1 |
|---|---|---|---|
| Large rent or tuition to a known contact, flagged (held out) | 92% | 88% | **0%** |

The driver is `rel_n_prior` (and no new recipients today). This is the clearest defensible finding of Phase 17. It uses data the wallet already holds, and the reasoning holds outside the simulator: a large payment to someone paid many times before is a different risk from one to a stranger.

### Relationship features also raise new-seller friction

- **Repeat buyers at sellers:** D1 flags 54% (production 0%, C 0%).
- **Hard subset** (first payments to accounts under 30 days old): disruption is C 0.31, D1 0.71, E 0.75.

Removing the relationship group from E lowers hard-subset disruption from 0.71 to 0.44 (development). `recipient_age_days` is the main cause, because both mules and new sellers are young.

### Network features look strong but rest on two assumptions

In the full model E, `rcpt_new_device_share_30d` is the largest single contributor by gain. Its value depends on two simulator assumptions:

1. attackers always pay from a new device;
2. mules are reused across victims.

**Removing mule reuse (stress seeds 1721–1722) barely changed results:** E recall stayed at 1.000 and disruption went from 1.75% to 2.12%. The same detections were available from relationship features plus the generator's recipient-age parameters, so the network features **cannot be shown to add independent value** here. D over D1 adds 0.007 PR-AUC on the held-out seeds.

**Deployment risk.** A model trained with network features and run where they are missing (single-wallet deployment) disrupts **22.6%** of legitimate payments (E, XGBoost). Network features may be used only by a processor that genuinely has the network view, and only with a model trained for that view.

### `rcpt_declined_30d` couples the candidate to production

It feeds production's own past declines back in as a feature. It contributed little here, but it would make a challenger partly a copy of the incumbent, so it should be dropped in any real shadow.

## Signals needed from outside this wallet

| Signal | Who holds it | Value |
|---|---|---|
| Recipient cash-out speed (withdrawals or transfers after inbound) | processor or bank | core mule indicator; absent |
| Confirmation of payee (name match) | payment scheme | separates scams from genuine new payees |
| Consortium mule and fraud lists | industry | identifies seasoned mules |
| Merchant onboarding and KYB status, MCC | processor | separates sellers from mules |
