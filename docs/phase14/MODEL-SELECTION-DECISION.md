# Model selection decision (Phase 14, D-028)

## Decision: **keep the production model `3c63142a5991` (`dsi-da96871511b9fd3a`). No replacement.**

**Why:**

1. **No pretrained candidate can score wallet transfers.** Each needs inputs that are specific to its dataset and that the wallet cannot produce (MODEL-COMPATIBILITY-MATRIX.md). Using one would require fabricating features, which is forbidden.
2. **The one safely verifiable candidate showed no advantage.** On SENTINEL's own home dataset and test period, a model this repository trains from the same data is statistically indistinguishable from it, with point estimates slightly better (MODEL-BENCHMARK-RESULTS.md).
3. **No genuine wallet data with mature outcomes exists**, so no model can show a wallet improvement (T-012/T-013).
4. **The other candidates were rejected:**
   - A ships pickle artifacts and needs IEEE-CIS inputs.
   - B is missing its encoders, is unmaintained and was trained on the local TabFormer data.
   - D has no weights and needs a GPU with at least 32 GB.

**Registered status** (`configs/model-registry.json`): SENTINEL `candidate-offline`. It can be compared offline on ULB-schema data only.

## Acceptance criteria any future replacement must meet

All of the following, in this order:

1. Every input can be produced at decision time from observed wallet data, with explicit missingness.
2. Safe native format; SHA-256 recorded; license allows the use.
3. Better than production at equal or lower legitimate disruption on **genuine, matured wallet outcomes**. Chronological, entity-disjoint tests; paired 95% intervals that exclude zero; calibration measured.
4. Latency at or below production's in the same runtime; no new failure that could approve a payment.
5. A non-enforcing shadow on real traffic, with the comparison reviewed.
6. Independent validation and written risk, operations and legal approval.

## Promotion procedure (only after all criteria pass)

1. Add the model to `configs/model-registry.json` as `candidate-shadow`, run the shadow, and archive the evidence.
2. In one reviewed change, set the new entry to `production` and the old one to `rollback`. The registry refuses two production entries.
3. Serving reads the production entry. Record the new DSI in `docs/governance/DECISION-SYSTEM-REGISTRY.md`.

## Rollback

Set the previous entry back to `production` and restart.

The current production bundle is never modified (AGENTS.md), so it always remains available as the rollback target. Nothing in Phase 14 changed live decisions, W1, enforcement or the existing rollback policy (`dsi-wallet-a169563749b7caa9`).
