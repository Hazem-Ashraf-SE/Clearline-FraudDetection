# Phase 1 · Baseline technical audit

The review covered the FastAPI authorization flow, SQLite schema, training and inference, synthetic generator, Streamlit dashboard, simulators, tests, CI, and container setup.

## Verified baseline

- All 14 existing tests passed on Windows with Python 3.11. The live demo through the HTTP routes independently reproduced a 0.9988 supervised probability, 0.9993 blended risk, and a 0.455 block threshold.
- The probability comes from the XGBoost raw margin and the stored logistic calibration. On the 50,295-row chronological synthetic holdout, calibration improved Brier score from 0.001947 to 0.001454 and log loss from 0.006587 to 0.004844. The 813 predictions at or above 90% averaged 99.18% confidence, and 99.75% of those labels were fraud. These measures describe the simulator.
- The signed TreeSHAP contributions and base margin reconstructed the raw model margin to within 0.0000086 on 100 holdout rows. SHAP explains XGBoost. Rule messages explain policy signals and hard blocks.
- Payment approval, debit, behavioral update, freeze, and event recording share a SQLite write transaction. The existing rollback, duplicate retry, and restart tests cover important financial invariants.
- A sequential local TestClient sample of 80 scoring calls measured 20.17 ms median and 21.09 ms p95. This establishes a local baseline. Concurrency, dependencies, and infrastructure differ in a deployed system.

## Findings and priorities

| Priority | Finding | Corrective action |
| --- | --- | --- |
| High | An inbox write failure aborts the block record and session freeze with the payment transaction. | Commit the pending alert with the decision, then deliver it independently with retries. |
| High | The shared gateway key can read analyst records. Analyst writes, session revocation, and request throttling are missing. | Introduce an analyst credential, scoped account access, controlled actions, and rate limits. Keep compatibility for the existing event reader in local mode. |
| High | Missing or incompatible model artifacts prevent startup and hide model readiness from operators. | Serve degraded health and decline to authorize unscored requests with a retryable response. |
| High | The local SQLite runtime is 3.45.1 and the application enables WAL. SQLite documents a rare concurrent WAL reset defect fixed in newer releases. | Use SQLite rollback journaling for the local wallet, with short read snapshots and a serialized writer. [SQLite WAL documentation](https://www.sqlite.org/wal.html#the_wal_reset_bug) |
| Medium | Historical replay uses eventual fraud labels to decide which past transactions enter the trusted profile. The chronological holdout shares all 4,000 users with training. Synthetic patterns are highly separable. | Replay using point-in-time trust fields, measure future holdout quality and behavior for infrequent users, and retain the result as synthetic evaluation. |
| Medium | No failed authentication signal reaches the decision engine. Login novelty is scored only when a payment arrives, and customer security activity is hidden. | Capture timestamped authentication events and apply causal, session-linked risk signals. |
| Medium | The wallet view shows balance and payment notifications only. The analyst view lacks profiles, case history, and auditable actions. | Add owner-scoped transaction and security views, plus analyst investigation and revocation workflows. |
| Medium | The API image runs as root. Docker Desktop did not expose a running engine during the baseline audit. | Add a non-root container, isolated writable state, and explicit setup checks. |

The synchronous authorization call fits the demonstrated workflow. A durable SQLite outbox addresses the immediate retry requirement without introducing a broker, distributed consumer coordination, or a second source of financial state.
