# Final acceptance review

## Initial findings before changes

Scope includes the FastAPI gateway, model artifacts and training, both Streamlit views, SQLite state, simulators, Docker, tests, and presentation documentation. This round began with a static review. Previous test and browser results are historical evidence pending a fresh acceptance run.

| Finding | Initial priority |
| --- | --- |
| Source paths exist for fraud scoring, TreeSHAP, cost tuning, wallet authorization, session freezing and revocation, investigations, migration, and alert retries. A freeze restricts the implicated session. A separate verified session can continue to use the wallet. | Verify end to end |
| Omar's dates, amounts, login metadata, and seeded history are scripted. The demo submits them to the actual API. The service obtains scores from model inference and persisted calibration and policy artifacts. | Independently recompute the displayed values |
| The README's candidate training block immediately runs pytest without selecting the candidate. That invocation silently tests the bundled model. | Medium |
| Repeated demos use new wallet IDs and reuse transaction references within each wallet. Live alert expanders omit the wallet ID, so separate $1,200 decisions can have identical labels. | Medium |
| The baseline holdout metrics and plots describe synthetic data. The clean source contains the metrics and images, while the original feature table is excluded. Current training produces a new auth-aware candidate and does not recreate the original replay. | Document evidence and reproducibility boundary |
| FastAPI uses its default request validation response. A malformed request may echo submitted data in the response's validation details. The effect is limited to the requesting client but warrants a privacy check. | Verify on the isolated application |
| Keyless mode is intentional for the local demo. Compose's loopback host binding does not isolate the application from software already on the host or attached to the container network. | Deployment boundary |

The following acceptance stages use a clean copy, temporary credentials and data, and an isolated Compose project. Existing wallet data and bundled model artifacts are outside the write scope.

## Feature inventory

| Documented capability | Implementation and acceptance evidence |
| --- | --- |
| XGBoost, Isolation Forest, calibration, and cost-sensitive scoring | [Training](../src/train.py) writes the artifacts. The [risk engine](../src/risk_engine.py) runs both estimators and combines their outputs with behavioral rules. The gateway loads the saved policy and validates the manifest and calibration. |
| TreeSHAP and rule explanations | [Gateway scoring](../app/main.py) computes signed TreeSHAP from the booster and accompanies it with the rule explanation. The analyst view renders both. Recomputed contributions plus the base matched the raw margin. |
| Real-time simulated authorization and wallet balance | [Gateway](../app/main.py) returns a synchronous payment outcome. Debit, response, and relevant audit state share the SQLite write transaction. Tests cover approval, review, decline, insufficient funds, duplicate requests, and rollback. |
| Account takeover, session freezing, and revocation | [Features and policy](../src/features.py) and [security activity](../app/activity.py) link login, device, network, beneficiary, and prior payment context. The revoked or frozen session is refused. The verified morning session continues to authorize payments. |
| Customer and analyst workflows | Both [Streamlit views](../dashboard/app.py) call actual API routes. Wallet and analyst routes are independently scoped. Owner reporting, a saved investigation note, and session states correspond to the persisted records. |
| Persistence and alert delivery | [SQLite storage](../app/storage.py) and [migration](../app/migrations.py) preserve wallet state. The outbox commits with the payment outcome. The notification worker retries delivery, which the database failure and restart tests exercise. |
| Simulator, Docker, and API documentation | The [Omar runner](../streaming/omar_demo.py) and [sample stream](../streaming/simulator.py) use HTTP requests. Native OpenAPI exposed all 13 business and health paths listed in the API reference. The container configuration uses a CPU-only image and persistent volume. |

## Fixed inputs and measured outputs

- Omar's dates, amounts, $2,500 opening balance, login attestations, identities, beneficiary, and seeded payment history are scripted inputs. The wallet reference is generated for each run. The $1,900 balance at the blocked payment and $1,897 after coffee follow from the ledger.
- The **99.88%** supervised probability and **99.93%** hybrid risk were independently recomputed from the bundled model margin, logistic calibration, normalized anomaly score, and rule score. The **45.5%** threshold comes from the saved validation policy. These numbers describe the bundled demo transfer. The 94% in the original scenario was illustrative.
- The alert's top four TreeSHAP contributions are time since the previous attempt, new overseas recipient, new device, and recent location change. The amount ratio and unusual local hour are additional policy reasons. Present the two parts of the explanation with those labels.
- The archived 50,295-row synthetic holdout reproduced 935 fraudulent attempts blocked, 56 legitimate attempts blocked, 47 fraudulent attempts outside automated blocking, and modeled costs of $34,211.04 and $155,802.18 under the two threshold policies. The estimate assumes $8 per false block. The clean project includes the historical metrics and figures. The current trainer produces the new candidate, while recreating the historical figures uses the archived feature table.
- The prior verification timing is a small loopback sample. Its sequential p95 was 33.96 ms and its four-client p95 was 347.93 ms. The latter shows contention. Neither number establishes service capacity or a real-world latency target. The reviewed demo workload has no measured requirement for Kafka or another broker.

## Clean installation and regression

Built a fresh Windows Python 3.11 virtual environment without the old environment, a gateway database, or generated features. Installation and `pip check` passed. Ran the documented native API and host dashboard commands and rebuilt both auth-aware candidates from scratch. The Python 3.12 CI workflow was inspected in source. Python 3.12 was outside this local acceptance run.

| Model configuration | Passed | Failed | Skipped | Final run |
| --- | ---: | ---: | ---: | ---: |
| Bundled reference model | 31 | 0 | 0 | 8.75 s |
| Fresh full auth-aware candidate | 31 | 0 | 0 | 8.45 s |
| Fresh CI-sized auth-aware candidate | 31 | 0 | 0 | 7.28 s |

The original 31 tests stayed intact. The acceptance checks also exercised privacy, UI/API/SQLite agreement, and image content independently of pytest. See [clean installation](clean-install.md).

## Repeated Omar scenario and data consistency

Two complete browser runs and one CLI run yielded three distinct wallets, 27 payment events, and three notifications. The first browser wallet was reported and its overseas session revoked. The second run received its own untouched notification and frozen session, and its token could not open the first wallet. The third run left both previous wallets unchanged. SQLite integrity and foreign-key checks passed.

For each browser wallet, status and reference in the owner API matched the analyst feed. The stored transfer response matched the analyst score, signed contributions, notification ID, and freeze. SQLite kept 189,700 cents after coffee. The browser showed $1,897.00, the 2:18 AM local alert, and the same scored decision. The customer report appeared in the analyst view, and a saved analyst note appeared in the investigation audit without appearing in the customer history.

## Docker lifecycle and packaging

On Docker Engine 29.1.3, Compose built the image and reported healthy on a fresh named volume. Checks confirmed the loopback port mapping, UID 10001, and the read-only root filesystem. The Omar flow returned the bundled scores and the expected held, declined, and approved states. Restart, graceful stop/start, and down/up with the same volume preserved the balance and original notification. Another request from the frozen session was still declined. The README's optional sample-stream command also sent test payments successfully.

Image inspection before the fix found the locally generated candidate feature table, candidate weights, and bytecode caches. The final lifecycle test rebuilt with these files still in the workspace, plus synthetic markers in a nested `.env` and a local model-side JSON file. The running container contained only the six bundled model files and the expected source and requirement files. The disposable acceptance stack and volume were removed after verification.

## Privacy and presentation review

- The source scan found no common credential signatures in the reviewed snapshot. Isolated tests confirmed cross-role and cross-wallet denial, no-store headers on private views, and masked IP presentation. The wallet token appears at enrollment and is stored by digest. The CLI omits it from its output. The authentication probe used temporary synthetic credentials. The Python dependency scan reported no known advisories for the resolved requirements.
- The README contains the team names and student IDs supplied for the university submission. Treat the roster as submission material when sharing the source outside the university.
- Acceptance fixed the validation body echo. HTTP 422 preserves the error location, message, and type while omitting submitted values. The packaging allowlist now enumerates the bundled model files and excludes development data and caches.
- Desktop uses clear section hierarchy, consistent amounts, distinct payment status and risk labels, and readable explanations on demand. The 390 px layout stacks balance cards and preserves page width. The fraud message is further down the mobile page and dense tables need internal scrolling. A formal accessibility audit was outside this review.
- Alert labels and the latest-run summary show the wallet ID so repeated scripts no longer produce visually identical alerts. Analyst decisions use UTC, while wallet history and the fraud alert use Cairo local time. The headings and payment statuses distinguish these views.

## Critical and high-priority issue list

No critical or high defects were found within the reviewed local demonstration setup. Keep the following deployment gates out of the university demo's readiness claim.

| Priority and scope | Remaining item |
| --- | --- |
| High for real deployment | Payment settlement, trusted identity verification, revocation enforcement at the identity provider, authenticated transport, and individually attributable operator access need separate integration and review. Local keyless access assumes a trusted host and container network. |
| High for real deployment | Independently labeled production data, a defined cost model, load and resilience targets, and ongoing monitoring are required before the synthetic scores can support real decisions. |
| Medium for demonstration | Each run is a series of HTTP steps. If interrupted, it can leave an incomplete sample wallet under its own new ID. Use the wallet ID to select the desired run. |
| Low for demonstration | Mobile security alerts require scrolling and dense grids are best presented on desktop. |

Use the [demo checklist and screenshot plan](final-demo-checklist.md) for the presentation.

## Completion assessment

**Accepted for the local university demonstration.** The clean install, three regression configurations, repeated demo, role checks, and complete Docker lifecycle passed. Acceptance changes were limited to redacting validation details, identifying the current wallet in the interface, tightening Docker packaging, and correcting instructions. The database schema, bundled model artifacts, and payment decisions stayed unchanged. The assessment applies to synthetic wallets on a trusted local machine.
