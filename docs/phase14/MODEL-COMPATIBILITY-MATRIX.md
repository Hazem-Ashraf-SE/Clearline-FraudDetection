# Model compatibility matrix (Phase 14)

A model can only be used where every input it needs can be produced at decision time from data the system actually observes. Missing causal features are never fabricated or substituted.

## What the wallet can supply at decision time

- Amount, timestamp and Cairo hour.
- The sender's earlier attempts and trusted payments.
- Device cookie novelty.
- Recipient identity, account age and relationship history.
- Balance.
- Failed sign-ins before the session, password-reset age and session age.
- Sign-in country: **not observed** (recorded as unknown).

## Feature availability by model

| Required input | Production `3c63142a5991` | Phase 11 shadow | A. ApexFi | B. IBM LSTM/GRU | C. SENTINEL | D. NVIDIA |
| --- | --- | --- | --- | --- | --- | --- |
| Wallet features (22 authorization features) | ✅ same features | ✅ | — | — | — | — |
| Wallet relationship, balance and authentication features | — | ✅ | — | — | — | — |
| IEEE-CIS V1–V339, card/email/device aggregates | — | — | ❌ not producible | — | — | — |
| Card MCC, merchant, zip, chip, error codes, 7-transaction card sequence | — | — | — | ❌ no card network data | — | ❌ |
| ULB V1–V28 (PCA of unknown original features) | — | — | — | — | ❌ the projection is unknown, so it can't be computed | — |
| User–merchant graph tensors | — | — | — | — | — | ❌ no merchants in wallet transfers |
| **Can score wallet transfers** | **Yes** | **Yes (shadow)** | **No** | **No** | **No** | **No** |

## Evidence categories (never interchangeable)

| Category | Production | SENTINEL | A / B / D |
| --- | --- | --- | --- |
| A. Publisher benchmark | Phase 3 synthetic holdout | ULB test PR-AUC 0.790 (publisher's own result) | Publisher claims only (A); none (B, D) |
| B. This repository's compatible held-out data | Phases 4–13 | **Reproduced exactly** on its own time-ordered ULB test period (TP 57, FP 18, FN 18), plus a matched comparison (MODEL-BENCHMARK-RESULTS.md) | Not run: incompatible inputs, unauthorized data or unsafe artifacts |
| C. Genuine wallet transactions | **None exists for any model** (T-012/T-013) | Impossible: inputs not producible | Impossible |
| D. Production eligibility | Governed reference | **Not eligible** | Not eligible |
