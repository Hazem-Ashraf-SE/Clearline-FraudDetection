# Customer friction analysis (Phase 17)

> **Research only.** The production policy is unchanged. No decline was converted to a hold, no threshold was lowered, and any change needs independent risk and customer-impact review.

## Why production declines large genuine payments

The frozen model reacts to the amount relative to the wallet's history. In Phase 16, risk was 0.22 at 8× the usual amount and a BLOCK at 0.80 by 15×, whoever the recipient. Production has no feature describing the sender's *relationship* with the recipient (`is_new_recipient` is a flag, not a history), so a large rent payment and a large drain look the same to it.

On the held-out seeds, production declined or held 92% of large payments to long-standing contacts. Decline is final: an analyst cannot release a declined payment, only a held one.

## What decision-time signals can and cannot separate

| Case | Separable with today's wallet data? | Evidence |
|---|---|---|
| Large payment to an established recipient | **Yes**, through relationship history | D1 flags 0% (production 92%); pairwise AUC 0.999 against large fraud |
| Unusual transfer to a suspicious recipient | partly: recipient age and first payment | the hard subset stays confused (see below) |
| Large payment with an independently verified beneficiary | **No signal exists.** The wallet has no confirmation-of-payee or beneficiary-verification record. | — |
| New-merchant purchase | **No.** It looks like a mule (young account, all first-time payers). | every candidate flags 83–100% of first purchases |
| High-risk takeover transfer | **Yes**, through device age and novelty plus a first payment | seasoned-mule takeover: production 0%, C and D1 100% |

## Friction redistribution at the same budget (held-out seeds)

| Legitimate segment | Production | C | D1 | E |
|---|---|---|---|---|
| Large known recipient (24) | 92% | 88% | **0%** | 4% |
| New seller, first purchase (24) | 100% | 83% | 100% | 100% |
| Seller repeat buyer (41) | **0%** | 0% | 54% | 61% |
| Password reset, then pay (24) | 58% | 8% | 33% | 17% |
| New phone (24) | 0% | **29%** | 4% | 0% |
| All legitimate | 1.75% | 1.53% | 1.72% | 1.75% |
| **If sellers were 10× more common** | 6.5% | **5.5%** | 11.1% | 11.8% |

At matched overall disruption, the candidates mostly **move** friction rather than remove it:

- **D1 and E:** relieve large known payments and start flagging repeat buyers at new merchants. In a real wallet, where merchants are far more common than in this simulator, they would disrupt more customers than production.
- **C:** the only candidate below production under the seller-heavy mix, but it keeps the large-known friction and adds new-phone friction.

## Decision tiers (research alternative, frozen thresholds, post-hoc)

The tiers are DECLINE at a 0.25% budget, HOLD at 0.5%, VERIFY (step-up) at 1%, and ALLOW otherwise. Evidence: `friction-tiers.json`.

| Segment (held out) | Production | D1 tiers |
|---|---|---|
| Large known recipient (24) | 21 declined, 1 held, 2 approved | 24 allow |
| New seller (24) | 23 declined, 1 held | 4 allow, 11 verify, 5 hold, 4 decline |
| Seller repeat buyer (41) | 41 approved | 32 allow, 7 verify, 2 hold |
| Seasoned-mule takeover (72, fraud) | 72 approved | 69 decline, 3 allow |
| Moderate scam (24, fraud) | 24 approved | 9 decline, 6 hold, 7 verify, 2 allow |

A verify step would cost a genuine merchant customer a few seconds. A decline loses the sale and can push the customer to retry elsewhere.

**Step-up verification cannot stop authorized-push scams,** because the victim passes verification themselves. It helps against takeovers only.

## The cold-start friction risk

Every candidate would flag 56–96% of legitimate payments in the first week of observed history (production 1.9%; see `TEMPORAL-INTELLIGENCE.md`). This is the largest friction risk found in Phase 17.

## Recommendations (for independent risk and customer-impact review, not applied)

1. **Hold rather than decline** large payments to recipients with established approved history. Analyst release then stays possible. This needs real outcome data to confirm that fraud to established recipients (invoice redirection) is rare.
2. **Do not deploy recipient-age-driven scoring** without merchant identification (KYB status or MCC). Otherwise new merchants absorb the friction.
3. **Pilot step-up verification** for new-device takeover patterns only, and measure abandonment.
4. **Require a history-maturity gate** for any behavioral model.
