# Advanced platform guide and feature inventory

The inventory below records the historical Streamlit workspace and reference API. For the current React wallet, start with [Windows installation](clean-install.md) and the [demo checklist](final-demo-checklist.md). Accounts, identities, authorizations, and balances in this project are synthetic USD demonstrations.

| Workspace | What is implemented |
| --- | --- |
| Customer wallet | Available balance, opening credit and outgoing totals, pending attempts, transaction history, beneficiary and customer-safe details, reporting, login activity, device recognition, and session states. |
| Send money | A recorded verified session, a saved or typed beneficiary, amount, and payment type. The owner API uses the shared scoring and ledger transaction. A result remains visible until the customer starts another payment. |
| Command Center | Persisted KPIs, review and block trends, masked device context, model and hybrid scores, date and amount filters, search, pagination, and page-level risk and factor charts. |
| Investigations | Case selection, previous suspicious attempts, current trusted amount range, login timing, six case states, customer response, signed TreeSHAP, policy reasons, notes, audit timeline, and revocation. |
| Simulation Lab | Ten presets, editable synthetic history, controlled network and device inputs, gateway replay, comparison of runs, before and after balances, and an event timeline. |
| Explainability Lab | Select reference, full, or CI bundle. Compare two in-memory synthetic inputs and inspect probability, anomaly, rules, hybrid risk, signed positive and negative contributions, and the decision. |
| Model Evaluation | Stored synthetic holdout statistics, calibration, estimated cost, and a separate confusion matrix for each bundle. |
| Guided Omar | Nine pauseable stages using the same payloads and APIs as the reference runner. One-click and CLI modes remain available. |

The two model inputs use trusted historical amounts and preceding synthetic attempts supplied by the experiment. Their dependent features are calculated separately in event order. A sandbox comparison does not create gateway events or debit a wallet. A live lab replay uses actual gateway results for its prior attempts. This difference matters if a prior gateway attempt freezes a session before the target payment.

## Use the Simulation Lab

1. Open **Analyst monitor → Simulation Lab**.
2. Select a scenario. Edit amount, type, beneficiary, device familiarity, country, documentation-range IP, date, and time as needed. Recent $5 attempts, historical amounts, and linked failed authentications are bounded inputs.
3. Click **Run synthetic scenario**. The runner enrolls an isolated wallet, submits every synthetic event to the gateway, and measures the wallet balance immediately before and after the target.
4. Compare runs by wallet ID. Use **Load this wallet in the customer view** for payment and audit evidence.
5. **Clear lab workspace** requires confirmation and clears the displayed comparisons. Persisted synthetic records remain available to the analyst and their owner. A destructive ledger reset is deferred.

## Select model bundles

The reference bundle ships with the project. Train candidates using the commands below, then restart the API so its model cache reads the new manifests.

```powershell
.\.venv\Scripts\python.exe data/generate_dataset.py --out .venv/full-lab.csv --users-out .venv/full-lab-users.csv
.\.venv\Scripts\python.exe -m src.train --transactions .venv/full-lab.csv --features-out models/candidate/features.parquet --model-dir models/candidate
.\.venv\Scripts\python.exe data/generate_dataset.py --n-users 300 --n-transactions 8000 --fraud-rate 0.02 --out .venv/ci-lab.csv --users-out .venv/ci-lab-users.csv
.\.venv\Scripts\python.exe -m src.train --transactions .venv/ci-lab.csv --features-out models/ci-candidate/features.parquet --model-dir models/ci-candidate
```

Use `FRAUD_LAB_FULL_MODEL_DIR` and `FRAUD_LAB_CI_MODEL_DIR` for trusted alternative directories. Model selection in the lab leaves the live gateway model alone. The default container packages the reference bundle. For older trusted model folders, regenerate the manifest or use the explicit operator-only `FRAUD_ALLOW_LEGACY_MODELS=1` compatibility setting. Retraining is preferred for normal use.

| Synthetic automated-block evaluation | Reference | Full candidate | CI-sized candidate |
| --- | ---: | ---: | ---: |
| Holdout rows | 50,295 | 50,295 | 1,621 |
| Blocked fraud / legitimate blocks | 935 / 56 | 937 / 60 | 29 / 1 |
| Unblocked fraud / legitimate outside block | 47 / 49,257 | 45 / 49,253 | 6 / 1,585 |
| Policy precision / recall | 94.35% / 95.21% | 93.98% / 95.42% | 96.67% / 82.86% |
| Policy F1 | 0.94780 | 0.94694 | 0.89231 |
| Policy false-positive / false-negative rates | 0.114% / 4.786% | 0.122% / 4.582% | 0.063% / 17.143% |
| Supervised average precision (PR summary) | 0.992270 | 0.992157 | 0.980938 |
| ROC-AUC | 0.999834 | 0.999828 | 0.999532 |
| Calibrated Brier score | 0.001454 | 0.001354 | 0.002880 |
| Estimated cost | $34,211.04 | $31,747.19 | $2,841.26 |

The CI-sized test uses a different holdout, so its absolute cost has a different sample basis. The lower modeled cost for the full candidate comes with four more legitimate blocks. The reference therefore remains the default. Model facts and evidence are expanded in the [ML pipeline](ml-pipeline.md).

All ten presets were exercised with the reference bundle. Rapid attempts, the $5-then-transfer sequence, the linked failed-login sequence, and the takeover preset were declined. The standalone high-value, device/location and new-beneficiary presets were approved in this run. These outcomes show how the model and policy evaluate combinations of signals.

## Limits and future requirements

- Opening credit is the only simulated incoming source. Pending review is a status and leaves available funds unchanged. Analyst case changes do not release, capture, or reverse money.
- Near-real-time monitoring uses polling with a single SQLite writer. The [verification report](advanced-verification.md) records observed concurrent contention. Existing risk features remain the reference input. Login-to-payment duration and earlier held or blocked attempts are displayed as analyst evidence.
- Wallet auto-refresh is optional while editing. Mobile layouts stack controls and place payment alerts before balance cards. Wide analyst tables remain scrollable. A formal accessibility certification was outside this exercise.
- A financial deployment would need payment settlement, a trusted identity and revocation integration, managed credentials and TLS, privacy governance, independent model evaluation, and supported throughput and recovery objectives.
