# System architecture

Clearline uses React and the Node.js gateway under `web/`. Customers and administrators have separate authorizations. The Node gateway derives transfer ownership from an expiring session cookie and transfers balance in integer cents after scoring with the checksum-verified export of the frozen trees. Passwords are salted and hashed with scrypt. The risk exercise uses the same authorization code inside an isolated SQLite savepoint and rolls back its rows. The architecture and research paths below describe the reference API unless they explicitly name the Node wallet. [OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)

```mermaid
flowchart LR
    GW[Simulated payment gateway] -->|Login and failed authentication events| API[FastAPI]
    GW -->|Synchronous score and authorize| API
    API -->|Features from prior activity| MODEL[XGBoost, Isolation Forest and policy]
    MODEL -->|Decision and TreeSHAP| API
    API -->|One financial transaction| DB[(SQLite wallet and event log)]
    DB -->|Committed pending alert| WORKER[Notification delivery worker]
    WORKER -->|Idempotent inbox delivery| DB
    OWNER[Customer wallet] -->|Token, payment and verified session reference| API
    ANALYST[Analyst command center] -->|Scoped filters and audited case actions| API
    DEMO[Simulation Lab and Guided Omar] -->|Synthetic program inputs| GW
    ANALYST -->|Read-only synthetic comparison| LAB[Explainability Lab]
    LAB -->|Selected hash-checked bundle| MODEL
    API -->|Payment status| GW
```

FastAPI serves the reference payment gateway. The API looks up replayed requests and session status before inference. For a new, eligible attempt, it computes features, runs both models, applies the decision policy, and calculates signed TreeSHAP contributions. SQLite commits the debit or decline, event context, profile, freeze, and required alert queue entry together. The gateway receives an authorization result only after that commit.

The owner payment adapter derives device, country, IP, and verification from a recorded session and calls the same ledger transaction. The what-if route constructs isolated in-memory features without opening a wallet writer. It selects from configured local model bundles and returns their version fingerprints.

The notification worker flushes queued alerts periodically and the score route attempts delivery after commit for immediate feedback. The worker can resume after a restart. Inbox insertion and outbox removal share their own SQLite transaction. A delivery outage leaves the block and freeze effective. An analyst investigation updates case status without changing the ledger.

## Why SQLite and synchronous scoring

The caller needs the decision before it can proceed. A broker on the authorization path would add another failure boundary and require ordering and idempotency across services. The reference app uses SQLite for consistent state, direct HTTP for decisions, and a durable outbox for retry. The baseline sequential local p95 was 21.09 ms. See [verification](verification.md) for the follow-up measurements and their limits.

SQLite serializes writes, so the current model fits a single-machine university demonstration. If multiple service instances or sustained write throughput become requirements, move the wallet ledger and outbox to a transactional shared database and benchmark contention. Introduce Kafka or Redis Streams for independently scaled consumers only when the system needs that delivery model. [SQLite journaling documentation](https://www.sqlite.org/wal.html)

## Repository map and commands (agent reference)

Observed on 2026-11-19. Unknown details are marked as such.

| Path | Role |
| --- | --- |
| `app/` | FastAPI service. `main.py` holds routes and model loading (`FRAUD_MODEL_DIR`); `storage.py` the SQLite ledger and outbox; `schemas.py` request models (money as `Decimal`, 2 dp); `security.py` and `credentials.py` API-key auth and limits; `lab.py` the read-only what-if lab; `monitor.py` and `activity.py` the analyst and customer views; `migrations.py` the schema version. |
| `src/` | `features.py` (causal `UserState`, 22/23-feature contract), `risk_engine.py` (hybrid blend .55/.25/.20, rules, BLOCK/FLAG/ALLOW policy), `model_artifacts.py` (SHA-256 manifest before joblib load), `train.py` (legacy trainer; refuses the serving path), plus research modules `validate_models.py` (Phase 3), `phase4_study.py` and `external_data.py` (Phase 4). |
| `web/` | React customer and analyst screens, Node.js gateway, transfer ledger, frozen-model inference and regression tests. |
| `streaming/` | Omar demo (`omar_demo.py`), simulator and lab replays. |
| `data/` | `generate_dataset.py` synthetic generator; `external/` third-party datasets (git-ignored). |
| `models/` | Serving bundle (`3c63142a5991`); `candidate/`, `ci-candidate/`, `research/phase3-frozen/`, `research/phase4-20261119/` (all preserved). |
| `tests/` | pytest suite (`test_*.py`); `browser_workflow.py` and `benchmark_gateway.py` are manual tools, not collected. |

- **Reference stack:** Python 3.11.9 (venv; CI uses 3.12), FastAPI 0.165, XGBoost 2.1.4, scikit-learn 1.6.1, pandas 2.2.3, SQLite. Docker image built from an allow-listed `Dockerfile`.
- **Decision flow:** gateway `/score` or owner payment → session and replay checks → `UserState` features → XGBoost (Platt-calibrated) + Isolation Forest (percentile-normalized) + rules → takeover override → forced hold → BLOCK at ≥ the threshold, FLAG (review/hold) at ≥ .45 or on risky authentication, otherwise ALLOW → one SQLite transaction (debit or decline, profile, alert outbox).
- **Tests:** `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`. Set `FRAUD_MODEL_DIR` to run the suite under another bundle.
- **Unknown:** production deployment target, real traffic volumes, and the remote Git repository (no `.git` in this folder).
