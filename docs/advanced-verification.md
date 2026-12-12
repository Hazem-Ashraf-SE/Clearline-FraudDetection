# Advanced platform verification

Windows Python 3.11.9 was the native test environment. The original 31 tests passed before changes. The owner/payment and first hardening phase passed 37 tests, analyst monitoring and case migration passed 38, and the first lab and guided build passed 43 on each of the bundled, full candidate, and CI-size configurations.

| Area | Changed components and evidence |
| --- | --- |
| Wallet and ledger | `app/main.py`, `app/activity.py`, `app/schemas.py`, migration v2, and `dashboard/app.py`. Verified owner isolation, exact debit once under retries, insufficient balance, beneficiary history, and revoked sessions. |
| Analyst workflow | `app/monitor.py`, migration v3, `app/activity.py`, and the analyst UI. Verified filtered queries, pagination, migrated cases, case updates, and evidence without modifying financial outcomes. |
| Simulation and AI | `src/synthetic.py`, `streaming/lab.py`, `app/lab.py`, and `dashboard/labs.py`. Verified persisted gateway replay and read-only counterfactuals, signed factors, expected model availability, and explicit model aliases. |
| Guided presenter | `streaming/omar_demo.py` and `dashboard/labs.py`. Shared steps preserve the original reference runner and add pause, report, analyst review, and coffee stages. |
| Security | `app/security.py`, `src/model_artifacts.py`, `src/train.py`, and Docker configuration. See the [security audit](final-security-audit.md) for controls, static findings, and residual scope. |

The [regression suite](../tests/test_platform.py) includes new feature and security coverage. The original v1 database migration test now uses the declared schema version. It retains its preservation and foreign-key checks.

| Final model configuration | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Bundled reference | 47 | 0 | 0 |
| Full auth-aware candidate | 47 | 0 | 0 |
| CI-sized candidate | 47 | 0 | 0 |

The model catalog returned three distinct bundle identifiers. All ten presets produced real gateway outcomes in isolated wallets.

## Local performance measurements

The host used a Core i7-12700H with 14 cores, 20 logical processors, and 15.6 GiB of detected RAM. A single native Uvicorn worker and temporary SQLite database ran the bundled model. Each measured request was an independently seeded enrolled payment with an explicit reference. Setup calls were excluded. Times include loopback HTTP, model inference, explanations, and ledger commit.

| Workload | Approved | p50 | p95 | Measured throughput |
| --- | ---: | ---: | ---: | ---: |
| 80 sequential payments | 80 | 18.67 ms | 23.37 ms | 51.69 requests/s |
| 40 payments over four workers | 40 | 18.70 ms | 535.04 ms | 39.31 requests/s |

An intentionally held SQLite write lock of 150 ms produced one approved response at 184.14 ms. After removing an injected notification insertion failure, the same queued alert appeared once after 0.75 seconds. The block and freeze had already committed. Tail latency grew with concurrent writes. These single-host samples describe the university workload rather than a production service objective.

Run the [benchmark script](../tests/benchmark_gateway.py) only against a disposable loopback gateway. Supply `--api`, `--disposable-wallets`, and optionally `--database` for the contention check.

## Browser and Docker verification

The optional [browser workflow](../tests/browser_workflow.py) starts isolated Windows services and uses synthetic credentials, Playwright and local Chromium. It exercises an owner payment, a customer report, the analyst, Simulation Lab, Explainability Lab, and Guided Omar at 1440, 768, and 390 px. Set `FRAUD_BROWSER_EXE` to select an installed Chromium executable. Set `FRAUD_BROWSER_CAPTURE_DIR` to save masked screenshots. See the [presentation captures](final-demo-checklist.md#captured-examples).

A separate Windows copy with a fresh virtual environment passed requirements installation, `pip check`, and the reference regression without a preexisting database or generated features.

Docker Engine 29.1.3 built and started the CPU image, validated readiness and the model manifest, and reproduced **99.88%**, **99.93%**, and **45.5%**. A dedicated volume retained Omar's $1,897 balance, alert, and frozen session through restart, graceful stop, and container recreation. UID 10001, read-only root, dropped capabilities, the 1 GiB memory cap, 256 PID cap, and image allowlist were inspected. Test containers and the disposable volume were removed.
<!-- Historical test evidence from the Streamlit workspace before Clearline. -->
