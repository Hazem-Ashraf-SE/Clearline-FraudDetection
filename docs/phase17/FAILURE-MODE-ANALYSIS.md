# Failure-mode analysis (Phase 17)

**Method.** For each Phase 16 failure, the fraud scenario was paired with its closest genuine look-alikes on the **development** seeds. A small, heavily regularized classifier (depth 2, 80 trees) was then cross-validated by seed at three visibility levels:

| Level | Features |
|---|---|
| production-22 | what the wallet computes today |
| single wallet | behavioral + relationship |
| plus network | + processor-wide recipient features and temporal |

Evidence: `failure-modes.json` (v1) and `failure-modes-v2.json`, which adds two strict pairs because v1's comparison rows were too easy.

**Interpreting the AUC.** A high AUC in this simulator does **not** prove a real-world signal exists. It can come from a parameter I chose when writing the generator. Each verdict below says which case applies.

## Separability (pairwise ROC-AUC, leave-one-seed-out)

| Failure | Fraud vs look-alikes | n (fraud / legit) | production-22 | single wallet | plus network |
|---|---|---|---|---|---|
| Moderate scam (own device, 1.5–3× typical) | all new-recipient legitimate payments | 32 / 456 | 0.908 | 0.973 | 0.982 |
| **Strict:** moderate scam | new sellers and their repeat buyers only | 32 / 86 | 0.916 | 0.937 | 0.961 |
| Seasoned-mule takeover | new phone, reset, new-recipient routine, gift | 96 / 434 | 0.973 | 0.999 | 0.999 |
| **Strict:** seasoned mule | genuine reset or new phone | 96 / 64 | 0.973 | 0.993 | 0.993 |
| Familiar-device session hijack | large known, new seller, gift | 32 / 96 | 0.837 | 0.915 | 0.939 |
| Large fraud vs large rent or tuition | large drains vs large known recipient | 205 / 32 | 1.000 | 0.999 | 0.996 |
| Mule vs new seller | four fraud types vs sellers | 205 / 86 | 0.901 | 0.911 | 0.961 |

## Verdicts

### 1. Moderate authorized-push scam vs a genuine new merchant

**Verdict: indistinguishable from one wallet's data in principle.** The simulator's separation is a parameter artifact.

**Visible at decision time:**

- first payment to this recipient;
- the recipient account's age;
- the amount relative to history;
- own device and own session.

**What separates them in the simulator:**

- recipient age: mules are 1–10 days old (median 6.8), sellers 0–3 days (median 2.6);
- network features (rows 1–2 below).

Both are choices I made in `web/sim16.mjs`, not facts about the world. A real mule can be two days old, and a real merchant two weeks.

| Network feature | Mule | Seller |
|---|---|---|
| Share of other senders on unfamiliar devices (`rcpt_new_device_share_30d`) | median 0.83 | 0.00 |
| Share of first-time inbound relationships (`rcpt_new_rel_share_30d`) | 0.5 | 1.0 |

Those network differences exist only because the simulator's attackers always use a new device, and mules are reused.

**Stress check.** With mule reuse turned off, single-wallet D1 still flags 94% of moderate scams, so recipient age (the parameter) was carrying the result.

**Signals that could genuinely help, all needing new collection:**

- payee-name confirmation (confirmation of payee);
- a scam-warning interaction or the customer's stated purpose;
- recipient-side cash-out speed (outbound transfers or withdrawals shortly after inbound), which needs processor visibility;
- consortium mule lists.

### 2. Payment to an established ("seasoned") mule after a takeover

**Verdict: distinguishable with signals the wallet already has.** These signals plausibly exist in reality.

**Signals:**

| Signal | Fraud | Genuine reset or new phone |
|---|---|---|
| Wallet-to-recipient relationship age (`rel_age_days`) | median 0.15 days (just started) | 38 days |
| Recipient's other senders in 30 days | 0 | 4 |
| New recipients in the last 24 h | 1 | 0 |

The sign-in device was first seen minutes before the payment (`device_age_hours`, `new_device_signin_minutes`).

C (behavioral only) catches 100% on the held-out seeds, against production's 0%.

**Residual risk:**

- a genuine customer on a new phone paying a new recipient looks the same; C flags 29% of new-phone payments;
- an attacker who waits on the device for days defeats the device-age signal.

### 3. Takeover on a familiar device (session hijack)

**Verdict: already caught.** Production stops it through the amount, because the hijacker drains 50–85% of the balance.

A familiar-device takeover at a normal amount, to a recipient the victim already pays, would be **indistinguishable**. It was not simulated, because no visible signal could separate it, and simulating it would only restate that.

### 4. Large genuine rent or tuition vs a large fraudulent drain

**Verdict: distinguishable through relationship history, which is available today.**

Production declines these (92% held out) because the model reacts to the amount alone, with a cliff between 8× and 15× (Phase 16). The sender's own history settles them:

- prior approved payments to this recipient (`rel_n_prior`);
- no new recipients today (`new_recipients_24h`).

D1, D and E flag 0–4%.

**Caveat:** fraud *to an established recipient* was not simulated. In reality it occurs as invoice redirection, where a known payee's details change. Fixing a known payee's identity would require detecting account-detail changes, which the wallet does not record.

### 5. Purchases from new legitimate merchants

**Verdict: confused with mules, at every visibility level.**

Every candidate still flags 83–100% of first purchases, and D1 and E also flag 54–61% of repeat buyers, where production flags 0%. See `CUSTOMER-FRICTION-ANALYSIS.md`.

**What is missing:** merchant onboarding status and KYB (know-your-business) verification, and a merchant category code (MCC). None of these is in the wallet today.

## Other failure modes investigated

| Mode | Finding |
|---|---|
| Suspicious recipient behavior | Supported only through inbound features: fan-in, first-time share, declined inbound. Recipient outbound or cash-out behavior is **not observable** in this data (the simulator's mules never withdraw), so it was excluded rather than invented. |
| Changes in transaction timing | `hour_dev`, `interval_z`, `rate_change`: no measurable contribution (temporal ablation). |
| Abnormal relationship activity | `new_recipients_24h` and fan-out are already strong; production's W5 rule covers fan-out. |
| Sign-in context | Country and IP reputation are absent. Device age and novelty, failed sign-ins and resets are available and used. |
