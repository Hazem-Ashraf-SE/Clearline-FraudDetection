# Production eligibility (Phase 17)

## Verdict

**No Phase 17 candidate is eligible to replace or change production.** The production model `3c63142a5991`, wallet-policy-2, W1, thresholds and the default-off fast-inference flag remain as they are.

## Gates

| Gate | Status | Why |
|---|---|---|
| Real-wallet superiority | **BLOCKED** | No genuine wallet outcome data exists. All evidence is simulated. |
| Leakage-free features | passed in simulation | causal tests, future invariance and reconstruction |
| Gain not explained by fitting the simulator | **FAILED** | refitting production's own features (B) reproduces most of the gain |
| Failure-mode gains are real-world signals | partial | yes for large-known relationships and seasoned-mule takeovers; no for moderate scams (parameter artifact) |
| No friction increase in a realistic population | **FAILED** for D1, D and E; passes only for C | seller-heavy reweighting: 11–12% against production's 6.5% |
| Cold start | **FAILED** for all | 56–96% of legitimate payments flagged in week 0 |
| Robustness to a missing signal | **FAILED** for D and E (XGBoost) | 11.8% disruption without device data, 22.6% without network data |
| Latency, size and reproducibility | passed, except F | 0.5–0.6 ms per row; JSON artifacts; hash-verified; F takes 12 ms per row |
| Independent validation and legal review | not started | Phase 9/10 G1–G11 |

## Shadow suitability (non-enforcing only, after the conditions below)

| Candidate | Shadow? | Conditions |
|---|---|---|
| **D1, single-wallet XGBoost** | **yes, primary** | Uses only data this wallet holds. It fixes the large-known friction and catches seasoned-mule takeovers. Score only wallets with at least 4 weeks of observed history, report by history maturity, and drop nothing from logging. |
| **C, behavioral XGBoost** | yes, comparator | Lowest friction under a seller-heavy mix. Requires device IDs that persist reliably. |
| **E-LR, logistic** | yes, interpretable comparator | Degrades least when a signal is missing. Drop `rcpt_declined_30d`; use network features only with processor visibility. |
| D, E (XGBoost with network features) | only at a processor with a network view | brittle without network features (22.6% disruption) |
| F hybrid | **no** | no gain, 12 ms per row |
| B, production features refit | diagnostic only | shows how much is distribution fit |
| R rule | no | worse than production |

**The adapter:** `src/phase17/shadow.py` (`Phase17Shadow`):

- consumes the Phase 15 contract extract;
- loads hash-verified frozen artifacts;
- returns `enforced: false` recommendations;
- has no payment, ledger, database or network access.

Live integration with the Node wallet's shadow monitor would need a JavaScript port of the feature engine and model. It was not built, because no candidate has evidence that would justify the porting cost yet.

## Evidence required before any candidate could be considered for production

1. Authorized real wallet or processor data, ingested through `src.fraud_detection.data.ingest`, covering at least the 60-day maturity window, with measured reporting rates (T-012, T-013).
2. Training that includes short-history customers, plus a documented history-maturity gate.
3. A shadow run against production, evaluated by:
   - history maturity;
   - recipient type (person vs merchant);
   - device availability;
   - per-scenario outcomes confirmed by follow-up.
4. A real merchant mix: either merchant identification (KYB/MCC), or proof that new-merchant friction does not rise.
5. Matched-budget superiority with intervals on real held-out data, frozen before evaluation.
6. Independent validation by a non-developer; legal and compliance review; customer-impact review of any hold, decline or verify change.
7. A rollback plan identical in form to Phase 15's: a flag, default off.
