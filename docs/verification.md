# Automated verification report

The baseline run passed all 14 existing tests. The expanded suite contains 31 tests. Run it from the project directory with `python -m pytest -q -ra`.

| Windows, Python 3.11 suite | Passed | Failed | Skipped | Elapsed |
| --- | ---: | ---: | ---: | ---: |
| Bundled model | 31 | 0 | 0 | 10.40 s |
| Retrained full synthetic auth-aware model | 31 | 0 | 0 | 11.02 s |
| Retrained CI-size auth-aware model | 31 | 0 | 0 | 8.67 s |

## Coverage

| Requested behavior | Automated evidence |
| --- | --- |
| Normal payment, suspicious high-value transfer, new beneficiary, and legitimate payment after fraud | Normal approval and the full Omar flow in [test_api.py](../tests/test_api.py) |
| New device, overseas IP, and owner isolation | Suspicious-login and masking checks in [test_operations.py](../tests/test_operations.py) |
| Rapid payments and linked failed sign-ins | Burst test, repeated sign-in event IDs, and rejection of future, expired, or unrelated signals |
| Held, declined, approved, and insufficient funds | Status and balance assertions in the full demo and concurrent-payment tests |
| Duplicate payments and concurrent spending | Same-ID race, conflicting-ID rejection, and race between different payments that jointly exceed the balance |
| Database error and application restart | Injected audit-write failure rolls back debits. Legacy WAL schema migrates without losing the wallet or freeze. Restart preserves balances, alerts, freezes, and revocations |
| Freeze and explicit revocation | Attempt from the frozen session is declined. A revoked active session is declined even while the model is unavailable |
| Customer report and analyst actions | Owner report is idempotent, case update and revocation are scoped to the analyst, and analyst notes stay out of the owner activity |
| Model unavailable | Startup readiness and inference failure return 503 with no debit or audit event. A retry after recovery succeeds |
| Notification delivery failure | The block and freeze commit, the outbox survives restart, and the worker delivers one notification after the injected failure clears |
| Decision boundaries | Tests immediately below and exactly at the flag and block thresholds, plus risk 1.0 |
| Request security | Invalid inputs, oversized body, failed credential budgets, role separation, and protected wallet ownership |
| ML explanation and causal replay | Signed SHAP values plus the base reconstruct the margin. Flipping future labels does not change replay features |

## Browser and latency checks

Chromium exercised the running FastAPI and Streamlit services at 1440 px and 390 px. It verified the analyst credential gate, demo replay, model probability display, wallet balance, suspicious login, fraud alert, customer report, and a case update persisted back to the API. The mobile view fit the viewport.

The default demo reported **99.88%** supervised probability, **99.93%** hybrid risk, and a **45.5%** block threshold. The $1,200 transfer was declined at a $1,900 balance. After the legitimate coffee payment, the customer wallet showed $1,897.

| Measured loopback HTTP calls with bundled model | p50 | p95 |
| --- | ---: | ---: |
| 80 sequential gateway calls | 29.20 ms | 33.96 ms |
| 40 gateway calls across four concurrent clients | 48.63 ms | 347.93 ms |

The small, single-host sample includes client round trips, explanation, and SQLite writes. The concurrent tail shows contention. These measurements describe a local demo and do not establish a service-level objective.

Python dependency resolution passed `pip check`. The PyPI advisory scan of the resolved full Python environment reported no known vulnerabilities.

## Docker verification

Docker Engine 29.1.3 built the API-only CPU image and started it from a fresh named volume. Health and OpenAPI endpoints responded, the process ran as UID 10001, and Docker reported a read-only container root. The container reproduced **99.88%**, **99.93%**, and **45.5%**. The test restarted the API and verified the persisted $1,897 balance, original notification, and denial of another payment from the frozen session. Dependency resolution passed inside the container. The PyPI advisory scan of the container's installed Python packages reported no known vulnerabilities.
