# Wallet simulation results (Phase 16)

> **Simulation evidence only.** Customers, attacks and labels are generated. The numbers show how the *current* wallet controls respond to these designed behaviours. They are not real-world fraud rates and not detection performance on any real population.

## Method

**Simulator:** `web/sim16.mjs`. It drives the **unmodified** wallet ledger (`web/ledger.js`, enforcing `wallet-policy-2`) through its public functions under a simulated clock:

- `register`;
- `login` (real scrypt verification and failed attempts);
- `credit`;
- `transfer` (real idempotency keys, balances and holds);
- `setCustomerPassword`.

Every run uses a disposable database.

**Population per seed:**

- 80 customers, each with an account age, typical amount, payment rate, contacts, home device and IP, opening balance and salary;
- 35 days of history, then 14 days of evaluation;
- seeds 1601, 1602 and 1603, about 2,200 scored payments each.

**Three runs per seed, on the same plan:**

| Run | Enforcing | Shadow (never enforced) |
|---|---|---|
| `p2shadow` | wallet-policy-2 (production, `dsi-wallet-b2c18f74b717e350`) | Phase 11 challenger + W1-selective candidate |
| `p2plain` | wallet-policy-2 | none (non-enforcement check) |
| `p1` | wallet-policy-1 (rollback, `dsi-wallet-a169563749b7caa9`) | Phase 11 challenger |

**Scenarios.** Each scenario runs on 4 distinct customers per seed, inside the evaluation window. Fraud victims and legitimate edge cases are different people.

| Fraud | Behaviour |
|---|---|
| `F_ato_failed_logins` | 3–8 failed sign-ins, attacker device, then 70–95% of balance to a 0–2-day-old mule, plus a 40% follow-up |
| `F_reset_takeover` | support-assisted password reset, attacker signs in within 6 h, 60–90% to a young mule, plus a follow-up |
| `F_app_scam` | victim on their own device sends 30–90% to a 1–10-day-old mule (sometimes split in two) |
| `F_mule_fanout` | attacker device, four 15–25% transfers to four new mules within about 20 min |
| `F_seasoned_mule` | attacker device, three typical-size (1–2.5×) transfers to a mule aged 60–200 days |
| `F_session_hijack` | stolen session on the victim's own device, 50–85% to a young mule |
| `F_ato_low_amount` (adaptive) | failed sign-ins, then three transfers near the victim's normal amount to a young mule |
| `F_app_scam_moderate` (adaptive) | victim's own device, 1.5–3× typical to a young mule |

| Legitimate edge case | Behaviour |
|---|---|
| `L_large_known_recipient` | 35–60% of balance to a long-standing contact (rent, tuition) |
| `L_new_seller` | 30–70% to a seller account opened 0–3 days earlier |
| `L_new_phone` | new device, typical amount to a contact |
| `L_password_reset` | own reset, new device, then a contact or a new recipient |
| `L_split_bill` | four $8–$40 payments within about 20 min, two to new recipients |
| `L_travel_new_ip` | same phone, new IP |
| `L_gift_new_recipient` | 3–6× typical to someone never paid before |

Routine payments (93% to contacts) run throughout all 49 days.

## What drives the model's declines (verified directly)

The test was a typical wallet (20 payments of about $50–80 to one contact) sending to that same contact, on the trusted device, with no other signal. The model's risk by amount multiple was:

| Amount vs usual | Risk | Decision |
|---|---|---|
| 1× | 0.00 | ALLOW |
| 2× | 0.06 | ALLOW |
| 3× | 0.10 | ALLOW |
| 5× | 0.18 | ALLOW |
| 8× | 0.22 | ALLOW |
| 15× | 0.80 | BLOCK |
| 30× | 0.82 | BLOCK |

The reason given at every multiple above 1× is "The amount is much higher than this wallet usually pays."

The amount ratio is therefore a cliff between about 8× and 15×, and it applies regardless of who the recipient is. This one signal explains most of the fraud stopped below, and most of the legitimate large payments declined.

## Results: production wallet-policy-2 vs rollback wallet-policy-1

Source: `models/research/phase16-20261121/aggregate.json`. Values are per seed, as 1601 / 1602 / 1603.

| Measure | wallet-policy-2 (production) | wallet-policy-1 (rollback) |
|---|---|---|
| Fraud payments stopped (held or declined) | 77.1% / 77.1% / 77.1% (54 of 70) | 60.0% / 60.0% / 60.0% (42 of 70) |
| Fraud value that moved | 1.93% / 1.47% / 1.25% | 2.48% / 2.32% / 1.88% |
| Campaigns that moved any money | 8 / 8 / 8 of 32 | 12 / 12 / 12 of 32 |
| Legitimate payments held or declined | 0.91% / 0.46% / 0.65% | 0.82% / 0.37% / 0.56% |
| Customers with at least one disrupted payment | 18 / 10 / 13 of 80 | 16 / 8 / 11 of 80 |
| Legitimate sessions locked | 0 | 0 |
| JS model and policy time per payment (p50 / p99) | 0.19–0.21 / 1.08–1.13 ms | — |

**Why the fraud rates are identical across seeds.** Every scenario is either always stopped or never stopped. The seeds vary amounts and timing but not which mechanism applies, so the rate is a property of the scenario mix, not a sampled estimate. This is the clearest sign that a simulation can test mechanisms but cannot estimate real rates.

## Outcomes by scenario (3 seeds pooled, wallet-policy-2)

| Scenario | Payments | Outcome | What decided it |
|---|---|---|---|
| F_ato_failed_logins | 24 | 100% declined | model (amount far above the wallet's average) |
| F_reset_takeover | 24 | 100% declined | model |
| F_app_scam | 18 | 100% declined | model |
| F_session_hijack | 12 | 100% declined | model |
| F_mule_fanout | 48 | 39 declined, 9 held | model, plus W4 new-device and W3B rules |
| F_ato_low_amount | 36 | 30 held, 6 declined | **W6 failed sign-ins before the session** (policy 2 only; policy 1 approved all 36) |
| **F_app_scam_moderate** | 12 | **100% approved** | nothing fires: own device, amount 1.5–3× typical, under the W3 5× spike line |
| **F_seasoned_mule** | 36 | **100% approved** | nothing fires: amount near normal, recipient older than 7 days, no failed sign-ins |
| L_large_known_recipient | 12 | **10 declined**, 2 approved | model declines large amounts even to known contacts |
| L_new_seller | 12 | **11 declined**, 1 held | model (large amount, new recipient) |
| L_password_reset | 12 | 6 held, 6 approved | W7 recent credential change (new-recipient cases) |
| L_gift_new_recipient | 12 | 2 held | W3 amount spike |
| L_new_phone, L_travel_new_ip, L_split_bill | 72 | all approved | — |
| routine (all customers, 49 days) | 6,390 | 14 held (0.22%) | W1 new-wallet limit during the first payments (cold start) |

## Shadow comparison (non-enforcing)

**Non-enforcement.** The `p2shadow` and `p2plain` statuses are identical for every payment: 2,267, 2,223 and 2,230 payments, 0 differing. Every scored payment had a valid shadow result, so there were no shadow errors.

The live monitor counters were lost from these three summaries by a key clash in the simulator, since fixed (`shadowMonitor`). This figure is therefore derived from the counterfactual's full coverage.

The counterfactuals below ask what would happen if the shadow recommendation were enforced at the same decision points. They ignore downstream effects, such as an attacker stopping after a hold.

| Per seed (1601 / 1602 / 1603) | Fraud payments stopped | Legitimate disrupted |
|---|---|---|
| Live wallet-policy-2 | 77.1 / 77.1 / 77.1% | 0.91 / 0.46 / 0.65% |
| Phase 11 challenger (model BLOCK/FLAG, else challenger) | 80.0 / 81.4 / 74.3% | 1.14 / 1.11 / 1.30% |
| W1-selective candidate (policy 2 without W1, plus the selective rule) | 77.1 / 77.1 / 77.1% | 0.55 / 0.42 / 0.42% |

- **Phase 11 challenger:** no consistent fraud gain, and roughly 1.5–2.5× the customer disruption. This matches the Phase 11 and 12 conclusion that it should stay a shadow only.
- **W1-selective candidate:** removed the cold-start holds without losing any simulated fraud interception. This is a hypothesis for real shadow data (T-012), not a reason to change W1. W1 remains active and unchanged.
