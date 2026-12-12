# Clearline · Real-Time Fraud and Account-Takeover Detection

Clearline is a university fintech project that detects suspicious payments before money moves between simulated USD wallets. It combines **XGBoost**, **Isolation Forest**, and behavioral rules to approve, hold, or block transactions, with explanations for customers and administrators.

The current serving models use **PaySim** and **IBM TabFormer**. PaySim contains simulated mobile-money transactions; IBM TabFormer supplies synthetic card transactions. These datasets support development and evaluation, but do not establish performance on real customer payments.

## Team

| Name | Student ID |
| --- | --- |
| Hazem Ashraf | 230104892 |
| Andrew Moris | 230103785 |
| Mobarak Yehia | 230104617 |
| Omar Ahmed | 230105336 |

## Project overview

The system addresses fraudulent transfers, suspicious payment bursts, unfamiliar devices and recipients, and account-takeover sequences. Its main interface is a React wallet backed by a Node.js gateway and SQLite. A separate Python FastAPI service provides the reference scoring API, payment simulation, and research integration.

| Area | Implemented functionality |
| --- | --- |
| Customer wallet | Registration, sign-in, balance, recipients, transfers, payment history, security alerts, and customer reports |
| Fraud detection | Supervised fraud scoring, anomaly detection, behavioral rules, and an additional wallet transfer policy |
| Administrator console | Overview, filtered payment queue, customer profiles, model scores, signed SHAP factors, case management, CSV export, and audit history |
| Payment protection | Scoring before settlement, idempotent retries, atomic balance updates, held-payment controls, and suspicious-session locking |
| Demonstration | An isolated account-takeover exercise and a read-only comparison of normal and suspicious payment contexts |
| Research and governance | Chronological evaluation, saved training evidence, model hashes, model registry, decision-system identities, and optional non-enforcing shadow challengers |

Balances are internal application balances. The project does not move money through a bank or payment processor.

## Architecture and technology

```mermaid
flowchart TD
    UI[React customer and administrator interface] --> NODE[Node.js wallet gateway]
    NODE --> FEATURES[Prior activity and payment features]
    FEATURES --> HYBRID[XGBoost + Isolation Forest + behavioral rules]
    HYBRID --> POLICY[Wallet transfer policy]
    POLICY --> LEDGER[(SQLite wallet ledger)]
    LEDGER --> UI
    HYBRID --> EXPLAIN[Model scores, reasons and TreeSHAP]
    EXPLAIN --> UI

    CLIENT[Reference gateway and CLI clients] --> API[Python FastAPI service]
    API --> PYMODEL[Python feature builder and hybrid scoring]
    PYMODEL --> APIDB[(Separate SQLite reference ledger)]
    APIDB --> OUTBOX[Durable notification outbox and inbox]
    API -. optional event copies .-> SHADOW[Isolated shadow challengers]
```

The Node wallet evaluates a checksum-verified JSON export of the trained trees directly in JavaScript. It does not call FastAPI for each transfer. The two applications use separate ledgers and authentication systems.

| Component | Technology / location |
| --- | --- |
| Frontend | React 19, Vite 7, Lucide icons; `web/ui.jsx` |
| Wallet gateway | Node.js 24.4+, built-in SQLite, JavaScript ES modules; `web/server.js`, `web/ledger.js` |
| Wallet inference | Exported XGBoost and Isolation Forest trees; `web/risk.js`, `web/serving-model.json` |
| Reference API | Python 3.11/3.12, FastAPI, Uvicorn, Pydantic; `app/` |
| Machine learning | XGBoost 2.1.4, scikit-learn 1.6.1, NumPy, pandas; `src/` |
| Storage | `data/clearline.db` for the wallet; `data/gateway.db` for the reference API |
| Testing and packaging | Node test runner, pytest, Vite build, Docker Compose, GitHub Actions workflow |

Python dependencies are pinned in [requirements.txt](requirements.txt), [requirements-core.txt](requirements-core.txt), and [requirements-api.txt](requirements-api.txt). JavaScript dependencies and commands are defined in [package.json](package.json).

## Datasets and data preparation

The current training pipeline is implemented in [src/realdata/build.py](src/realdata/build.py) and [src/realdata/train.py](src/realdata/train.py).

| Dataset | Contents | Use in this project |
| --- | --- | --- |
| **PaySim** | Simulated mobile-money activity, including transaction type, amount, sender, destination, time step, and fraud label | `TRANSFER` and `CASH_OUT` examples train and evaluate the models; other eligible payment types contribute history during feature preparation |
| **IBM TabFormer** | Synthetic card transactions with customer, time, amount, card channel, merchant, location information, and fraud label | Customer transaction sequences provide card-payment examples and historical behavioral features |

IBM TabFormer is the dataset source here; the serving algorithms are XGBoost and Isolation Forest, rather than a TabFormer transformer model. Earlier research also examined other datasets and algorithms; those experiments are separate from this serving bundle.

Data is adapted into the same 22-feature contract used for serving. Features are computed from the available prior activity without using fraud labels to construct customer history. Preparation excludes nonpositive payments and TabFormer refunds; PaySim `CASH_IN` deposits are not scored. PaySim balance fields are not used by this adapter.

Some wallet security signals do not exist in these datasets. Device identity, IP familiarity, and rapid sign-in location changes are neutralized. Recipient age is approximated by time since first observation, not verified account creation. TabFormer merchant geography is a proxy for country; missing online geography defaults to US. PaySim time steps are mapped to a fixed calendar anchor because the source provides hours rather than real dates. These assumptions limit transfer to live wallet behavior.

### Chronological training and evaluation

| Dataset | History warm-up | Training | Validation | Final test |
| --- | --- | --- | --- | --- |
| PaySim | Steps 1–168 | Steps 169–480 | Steps 481–600 | Steps 601–743 |
| IBM TabFormer | 2014 | 2015–2017 | 2018 | 2019 |

| Combined prepared split | Transactions | Fraud labels |
| --- | ---: | ---: |
| Training | 6,669,468 | 10,321 |
| Validation | 1,728,539 | 3,679 |
| Final test | 1,683,215 | 3,625 |

These counts describe the selected prepared examples, not the full original dataset sizes. Raw third-party data stays under the git-ignored `data/external/` directory, subject to its source licenses and access requirements. The application runs with the bundled models; downloading datasets or retraining is not required for setup.

## Machine learning and decision logic

### XGBoost: supervised fraud scoring

XGBoost learns from labeled legitimate and fraudulent transactions. The current trainer compares tree depths 3, 4, 6, and 8, uses class weighting, and applies early stopping on the mean validation average precision across both datasets. It selects the simplest configuration within 0.005 of the best validation score, then refits with the selected number of trees. The saved serving model has **five trees with maximum depth six**.

A logistic (Platt) calibration fitted on validation margins converts the XGBoost output into a fraud probability. Model selection and calibration use validation data; final-test results are reported separately.

### Isolation Forest: anomaly scoring

Isolation Forest models unusual behavior using legitimate training payments. The current model contains **300 trees**, fitted on up to one million legitimate training examples. Its anomaly output is scaled using the 50th and 99th percentiles from a legitimate training sample and clipped to the range 0–1. This is an anomaly score, not a calibrated probability of fraud.

### Features and hybrid score

The 22 serving features cover payment amount; local hour, day, weekend and late-night timing; time since the previous attempt; counts over 10 minutes, one hour and 24 hours; historical average, amount ratio and z-score; device, country, channel, recipient and IP novelty; recipient age; recent location change; and a preceding small purchase. The ordered list is in [models/feature_order.json](models/feature_order.json). Additional authentication context can influence rules without being part of this model vector.

```text
Hybrid risk = 0.55 × calibrated XGBoost probability
            + 0.25 × normalized Isolation Forest anomaly score
            + 0.20 × behavioral rule score
```

Rules consider payment velocity, unusual amounts, new overseas recipients, unfamiliar devices or IPs, rapid location changes, linked failed authentication, and small purchases preceding large transfers.

| Decision | Meaning | Financial effect |
| --- | --- | --- |
| `ALLOW` | Payment may proceed if other checks pass | Approved wallet transfers debit the sender and credit the recipient atomically |
| `FLAG` | Hold for review | No settlement while held |
| `BLOCK` | Decline the attempt | No settlement; a takeover match can also lock the implicated session |

The hybrid hold threshold is **0.45**. The current score-based block threshold is **1.0**, the fallback because no searched validation threshold met the requirement of at least 80% block precision with at least 20 blocks. Explicit takeover rules and locked-session checks can still block payments independently of that threshold.

Actual wallet transfers also pass through **`wallet-policy-2`**, which can raise a decision to a hold for new-wallet exposure, balance drain, unusual amount spikes, new-device transfers, new-recipient fan-out, failed sign-ins, or recent password changes. It never lowers an existing decision or changes the model score. Its limits are provisional design choices that still require calibration on authorized wallet outcomes. See [web/policy.js](web/policy.js).

### Explainability

Administrators can inspect the supervised score, anomaly score, rule contribution, final decision, policy reasons, and timing. Signed TreeSHAP values explain the XGBoost raw margin: positive contributions raise that margin and negative contributions reduce it. They do not explain the complete hybrid score or the additional wallet policy.

The **Compare** tool evaluates two fixed synthetic contexts at the entered amount without making payments. It uses base hybrid scoring and does not apply the additional transfer-policy layer, so its result can differ from an actual wallet transfer.

## Current model and recorded evaluation

As observed on **2026-11-22**, [configs/model-registry.json](configs/model-registry.json) identifies **`e4ce910fa0f5`** as the serving bundle in `models/`. The previous bundle, `3c63142a5991`, is retained in `models/archive/3c63142a5991/` for rollback. Historical reports and charts may describe that earlier model.

The following are saved results from the PaySim/TabFormer final test, not a new evaluation run or evidence of real-world performance. The report calls average precision `pr_auc`.

| Test population | Rows | Fraud labels | XGBoost average precision | XGBoost ROC-AUC |
| --- | ---: | ---: | ---: | ---: |
| PaySim | 43,542 | 1,592 | 0.3163 | 0.7917 |
| IBM TabFormer | 1,639,673 | 2,033 | 0.0839 | 0.8061 |
| Combined | 1,683,215 | 3,625 | 0.1512 | 0.8550 |

Combined Isolation Forest average precision is **0.0102**, and combined hybrid-risk average precision is **0.0695**. The blend therefore does not outperform XGBoost alone on this pooled ranking metric. At the saved thresholds, **7.86% of fraud examples were held or blocked**, **0.0274% of legitimate examples were held or blocked**, and **no examples were automatically blocked by score**. Most fraud examples remained below the hold threshold. These offline results exclude the additional wallet transfer policy and cannot measure missing account-security signals.

The XGBoost Brier score is **0.001958**. Fraud prevalence in the combined test is approximately **0.2154%**, so accuracy alone would be misleading. Per-dataset results matter because prevalence, feature availability, and payment behavior differ between the two sources.

**Overfitting check.** XGBoost average precision on train, validation and test is 0.207 / 0.252 / 0.316 for PaySim and 0.086 / 0.089 / 0.084 for TabFormer, so the model performs about the same on data it never saw. The previous generated-data model scored 0.992 on its own synthetic holdout but 0.020 on this test split.

**Known regression (2026-11-22, awaiting the owner's decision).** PaySim and TabFormer record no device, IP or session data and no labelled card-testing bursts, so the current model cannot recognise those patterns by itself. The reference API now approves six $1.50 card-not-present payments in six seconds (risk 0.35; the previous model blocked this at 0.88). The Omar takeover transfer is still blocked and the session frozen, but by the takeover rule alone (supervised score 0.04, previously 0.999). `tests/test_api.py::test_velocity_burst_escalates` and `test_omar_flow_and_customer_verification` fail on purpose until a remedy is chosen. In the full wallet simulation (seed 1841, simulation only) the share of fraud stopped stayed at 78.1%, but every stop is now a hold for review rather than a decline.

Compact metrics are in [models/metrics.json](models/metrics.json), with thresholds in [models/decision_policy.json](models/decision_policy.json). The full local training evidence is stored at `models/research/realdata-20261122/training-report.json`; research outputs are git-ignored and may not be present in a fresh checkout.

## Installation and running

### Prerequisites

- **Node.js 24.4 or newer** and npm for the interactive wallet.
- **Python 3.11 or 3.12** for the reference API, Python tests, and research tools.
- **Docker with Compose**, optionally, for the containerized reference API.

Run the following commands in PowerShell from the repository root.

### Interactive wallet

```powershell
npm ci
npm run build
npm run admin:setup
npm run accounts:provision
npm start
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501). The administrator setup command prompts for a password in an interactive terminal; rerunning it rotates administrator sessions. Sign in as `admin`, then use **Accounts → Set password** for the customer accounts you want to demonstrate. No shared passwords are stored in this README.

The provision command creates these demonstration wallets with initial balances; existing balances can change through use:

| Username | Initial balance |
| --- | ---: |
| `omar` | $1,900.00 |
| `hazem` | $425.50 |
| `andrew` | $680.25 |
| `mobarak` | $315.75 |
| `nour` | $960.00 |
| `mariam` | $240.40 |

Customers can also register with a zero opening balance. Administrators can credit wallets, with a separate recorded ledger entry. Use separate browser profiles for customer and administrator sessions. To send money, sign in as a customer and enter another customer's username under **Send money**.

For frontend development, keep the Node gateway running and run `npm run dev` in another terminal. Vite proxies `/api` requests to the gateway on port 8501.

### Reference API

The reference API is independent of the wallet and uses its own database.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers --no-access-log
```

Open [interactive API documentation](http://127.0.0.1:8000/docs). In a second terminal, the reference demonstration is available with:

```powershell
.\.venv\Scripts\python.exe -m streaming.omar_demo
```

After completing both setups, Windows users can run `start-all.bat` to start the wallet and reference API in separate windows and open the wallet. The launcher skips services already listening on their ports. Closing each service window stops that service.

For the Docker route, follow [docs/docker.md](docs/docker.md). Compose packages the reference API, uses a named volume for its database, and includes an optional isolated shadow profile; it does not package the React wallet as the same service.

## Payment lifecycle and demonstration

A customer transfer follows this sequence:

1. Authenticate the session, identify its wallet, and validate the recipient and amount.
2. Check the request identifier and session state before attempting a new payment.
3. Build features from preceding activity, run both models and behavioral rules, then apply the wallet policy.
4. Commit the decision, financial changes when approved, and associated evidence together.
5. Show payment status and explanations; expose alerts and review actions when applicable.

Duplicate requests replay the recorded result; conflicting reuse of a request identifier is rejected. Insufficient funds prevent settlement even when fraud checks allow a payment. Monetary values use integer cents in the Node ledger and `Decimal` validation at the reference API boundary. Case-status updates are separate from financial settlement; the Node wallet has explicit audited hold-release/cancel actions with eligibility checks.

The administrator's **Risk exercise** demonstrates Omar's account-takeover sequence: a trusted Cairo login, an unfamiliar overseas session, a $5 probe, a $1,200 transfer, a retry from the locked session, and a later $3 purchase from a trusted session. The Node exercise uses an isolated SQLite savepoint and rolls back its records. It illustrates policy behavior using synthetic inputs; its scores depend on the selected bundle.

## API summary and configuration

| Application | Important routes | Access |
| --- | --- | --- |
| Node wallet | `/api/auth/register`, `/api/auth/login`, `/api/auth/logout` | Account authentication |
| Node wallet | `/api/wallet`, `/api/recipients`, `/api/transfers` | Customer session |
| Node administration | `/api/analyst`, `/api/analyst/overview`, `/api/analyst/accounts`, `/api/compare`, `/api/scenario` | Administrator session |
| Reference API | `POST /wallets`, `POST /wallets/{user_id}/logins`, `POST /score` | Gateway access |
| Reference API | `GET /wallets/{user_id}`, `POST /wallets/{user_id}/payments` | Owner token |
| Reference API | `GET /events`, `/analyst/*` | Analyst access, subject to documented compatibility mode |
| Health | Node `/health` or `/api/health`; Python `/health` | Readiness and model information |

The reference service uses `X-API-Key`, `X-Analyst-Key`, and `X-Wallet-Token` for its respective roles. See the [API reference](docs/api.md) and [security guide](docs/security.md) for request schemas, authentication modes, credential setup, and error handling. Only a successful response with `payment_status=APPROVED` authorizes a reference payment.

| Variable | Purpose / default behavior |
| --- | --- |
| `CLEARLINE_PORT` | Node gateway port; default `8501` |
| `CLEARLINE_DB` | Node ledger file; default `data/clearline.db` |
| `CLEARLINE_POLICY` | Wallet policy; default `wallet-policy-2` |
| `CLEARLINE_CHALLENGER` | Optional Node challenger; disabled unless set to `shadow` |
| `FRAUD_DB_PATH` | Reference ledger file; default `data/gateway.db` |
| `FRAUD_MODEL_DIR` | Explicit trusted local reference model bundle; default `models/` |
| `FRAUD_API_KEY`, `FRAUD_ANALYST_API_KEY` | Reference gateway and analyst credentials |
| `FRAUD_REQUIRE_AUTH` | Set to `1` to require configured reference service credentials |
| `FRAUD_FAST_INFERENCE` | Optional reference inference fast path; off by default |
| `FRAUD_DB_WRITE_GATE` | Reference FIFO write gate is enabled by default; `0` disables it |
| `FRAUD_SHADOW_GUARD_DIR`, `FRAUD_SHADOW_URL` | Optional reference shadow integrations; off by default |

Changing `FRAUD_MODEL_DIR` does not replace the Node wallet's exported model. Shadow integrations observe events and must never change serving decisions.

## Security, privacy, and operational limits

The wallet uses salted scrypt password hashes, expiring session cookies, server-derived account ownership, role checks, request-origin checks, and audited administrator actions. The reference API supports separate role credentials, request limits, and durable notification delivery through a transactional outbox. Model artifacts are verified against hashes before loading; the Node export has its own checksum.

With browser permission, sign-in location is recorded as country, nearest city, accuracy, and IP address. Exact coordinates are not stored. This location record is currently for display and audit: it does not feed the wallet's scoring country. A browser does not expose the device's MAC address.

The system remains a local demonstration and research platform. SQLite and the reference write gate support a single-process deployment model; multi-instance operation needs a shared transactional storage design. Real operation would also require payment-processor integration, enforceable identity/session controls, external notification delivery, mature authorized fraud labels, and independent validation. Cold starts, missing security signals, recipient-age proxies, and dataset-to-wallet differences remain material limitations.

## Tests and verification

```powershell
# Wallet regression suite
npm test

# Frontend production build
npm run build

# Python regression suite
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider

# Repository secrets, paths, model identity and protected-file integrity
.\.venv\Scripts\python.exe -m src.phase15.repo_check

# Reference decision-system identity and validation tooling
.\.venv\Scripts\python.exe -m src.phase10.validate
```

The suites cover inference parity, explanations, settlement, idempotency, authentication, session locking, review workflows, storage recovery, and shadow isolation. Historical test counts belong to their recorded sessions and bundles; rerun the relevant commands for the current checkout. A model version identifies its artifacts, while a **Decision System Identity (DSI)** also identifies the surrounding decision implementation.

## Repository structure

| Path | Purpose |
| --- | --- |
| `web/` | React interface, Node server, ledger, policies, exported inference, geolocation lookup, simulations, and JavaScript tests |
| `app/` | Reference FastAPI routes, schemas, security, SQLite storage, notifications, and shadow integration |
| `src/realdata/` | Current PaySim/TabFormer preparation, training, comparison, and controlled promotion tooling |
| `src/` | Shared features, risk engine, artifact loader, research phases, and operational validation tools |
| `models/` | Current serving artifacts, feature order, calibration, decision policy, hashes, and metrics |
| `models/archive/` | Archived model bundles retained for rollback |
| `models/research/` | Local research evidence and candidate outputs; git-ignored |
| `configs/` | Model registry and protected-file integrity lock |
| `data/` | Local application data and historical generation tooling; external data and databases are excluded from Git |
| `streaming/` | Reference transaction simulator and scenario replays |
| `tests/` | Python regression tests and supporting verification tools |
| `deploy/` | Deployment and shadow-service verification tools |
| `docs/` | Architecture, API, security, research evidence, and shared project handoff records |
| `.github/workflows/` | CI configuration |

## Research and maintenance

Research outputs must go into a fresh directory under `models/research/`. Do not overwrite serving artifacts, archived bundles, completed studies, or one-shot final evaluations. Final labels must not be used to choose models, thresholds, or rules. Model promotion and rollback require explicit authorization, registry updates, and matching wallet exports. To restore the previous model: run `.\.venv\Scripts\python.exe -m src.realdata.promote --rollback models/archive/3c63142a5991`. Then re-lock the protected files on purpose with `.\.venv\Scripts\python.exe -m src.phase15.repo_check --write-lock`, and restart the wallet and the API. Frozen historical source files and artifact hashes protect reproducibility.

The current training source is `src/realdata/`; older `src/train.py` and generated-data reports describe earlier experiments. Do not rerun the finished `realdata-20261122` study to reproduce setup. New experiments need new output locations and a separately defined evaluation protocol.

The repository's [AGENTS.md](AGENTS.md) defines the shared workflow. Consult [docs/HANDOFF.md](docs/HANDOFF.md), [docs/STATE.md](docs/STATE.md), and [docs/TASKS.md](docs/TASKS.md) before continuing work. Some older narrative documents still name the previous serving model; use current source, verified artifacts, and the registry to establish what this checkout actually serves.

## Further documentation

- [System architecture](docs/architecture.md), [database design](docs/database.md), and [API reference](docs/api.md)
- [Installation guide](docs/clean-install.md), [Docker guide](docs/docker.md), and [troubleshooting](docs/troubleshooting.md)
- [Machine learning pipeline and historical results](docs/ml-pipeline.md), [decision-system registry](docs/governance/DECISION-SYSTEM-REGISTRY.md), and [model-selection governance](docs/phase14/MODEL-SELECTION-DECISION.md)
- [Security guide](docs/security.md), [hardening verification](docs/hardening-verification.md), and [verification report](docs/verification.md)
- [Presentation checklist](docs/final-demo-checklist.md), [demonstration guide](docs/demo-guide.md), and [remediation report](docs/FRAUD-DETECTION-REMEDIATION-REPORT.md)

Based on the original MIT-licensed project by Nishchay Azad. See [LICENSE](LICENSE).
