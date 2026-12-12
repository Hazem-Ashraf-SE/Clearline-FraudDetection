# Feature availability audit (Phase 17)

Every Phase 17 feature is computed from the Phase 15 contract extract (`wallet-extract-v3`), under the causal rules in `BEHAVIORAL-INTELLIGENCE.md`.

## Columns

| Column | Meaning |
|---|---|
| Visibility | **W** = one wallet's own data; **P** = processor-wide (other senders' payments to the same recipient) |
| Today | whether the existing Clearline wallet records the inputs |
| Missing → | how a missing input is represented |

## Feature table

| Feature | Group | Source fields | Visibility | Today | Missing → |
|---|---|---|---|---|---|
| log_amount, balance_share | behavioral | cents, balance_cents | W | yes | never missing |
| hist_n_approved, amt_* | behavioral | prior cents + authorization outcome | W | yes | NaN without history |
| hour_dev | behavioral | prior event_time | W | yes | NaN without history |
| log_min_since_last | behavioral | prior event_time, observed_at | W | yes | NaN without history |
| device_known, device_age_hours | behavioral | device_id, success sign-ins | W | yes | NaN if no device ID |
| failed_auth_1h/24h, reset_hours | behavioral | auth_events (failure, password_reset), auth_coverage | W | yes | NaN outside coverage |
| new_device_signin_minutes | behavioral | auth_events success + device_id | W | yes | NaN outside coverage |
| tenure_days | behavioral | account_tenure_days | W | yes | NaN |
| rel_n_prior, rel_age_days, rel_amt_ratio | relationship | prior payments to this recipient | W | yes | NaN if never paid |
| recipient_age_days | relationship | recipient_created_at + recipient_observed_at | W | yes, for wallet accounts | NaN; production treats it as young (Phase 9 DEGRADATION) |
| new_recipients_24h | relationship | prior recipients | W | yes | 0 or 1 |
| rcpt_senders_7d/30d, rcpt_in_24h | network | other wallets' payments to the recipient | **P** | only for transfers inside this wallet | NaN or 0 |
| rcpt_new_rel_share_30d, rcpt_new_device_share_30d | network | other senders' relationship and device state | **P** | same | NaN |
| rcpt_declined_30d | network | other senders' authorization outcomes | **P** | same (couples to production; drop in shadow) | 0 |
| attempts_10m/1h, interval_z, last_amount_ratio, value_24h_share, rate_change | temporal | the wallet's own attempts | W | yes | NaN without history |
| session_age_minutes | excluded | session_started_at | W | yes | **excluded:** simulator artefact (batch sign-ins) |

**Within a single wallet, "processor-wide" means only transfers between this wallet's own customers.** For payments leaving the wallet (bank transfers, other wallets), recipient-network features need a processor or scheme partner.

## Signals the models need but the wallet does not have (not fabricated)

| Signal | Why it matters | Who could provide it |
|---|---|---|
| Sign-in country and IP reputation | takeover detection; production's takeover pattern never fires without them | the wallet's own login service (lawful, with notice) |
| Confirmation of payee / beneficiary verification | separates scams and invoice redirection from genuine payees | the payment scheme |
| Recipient cash-out speed | the core mule indicator | processor or bank |
| Merchant onboarding status, KYB, MCC | separates sellers from mules | processor |
| Consortium mule and fraud data | seasoned mules | industry schemes |
| Payee-detail changes for existing recipients | invoice redirection to "known" payees | wallet (would need a new event type) |
| Persistent device attestation | reliable device continuity | mobile platform APIs |
| Confirmed outcome labels with known_at | any real training or evaluation | wallet operations (T-012/T-013) |

## Shared with production, not duplicated

Phase 17 reads the production features only to build candidate B. Those values are recorded by the ledger at decision time and exported by `web/sim17.mjs` into `production.json`. They are never recomputed.

The new features live in a separate research module and do not change `src/features.py`, `web/risk.js` or the production contract.
