# Security and reliability follow-up

**Accepted with security limitations for the isolated local university demonstration.** Scope is local use with synthetic wallets and transactions. Review date is 19 November 2026 in Cairo. This report records new executions and uses the historical container findings as its comparison. [Previous security assessment](COMPLETE-SECURITY-PENETRATION-TEST-REPORT.md).

## Findings and changes

| Priority | Finding | Remediation and evidence |
| --- | --- | --- |
| High, authorization | A Streamlit timer could begin a delegated gateway batch using cached page authorization before checking the current analyst key. | Check authorization before each timed batch. A 401 sends the page back to its credential gate. The Chromium test interrupted the API, restarted it with a rotated analyst key, and verified the open tab made no further ledger writes. |
| Medium, credential lifecycle | Local fallback and indefinite service keys were the only built-in operating modes. | Optional strict mode, private credential files, independent key expiration and restart-based key rotation. The regression suite checks strict loopback denial, old and new credentials, expired analyst denial without gateway fallback, and wallet continuity. Legacy keyless and gateway-only demo modes remain available. |
| Medium, rate limiting | Independent API processes each maintained their own allowance. | Documented one-worker default. Optional private SQLite budget shares a per-role and per-peer allowance across processes. A bounded two-process check admitted exactly two gateway calls in total and returned 429 for both subsequent calls. The analyst retained access. |
| Medium, recovery | Base schema creation and upgrade had separate commit boundaries, and the old backup example accepted an existing destination. | Initialize and migrate in one transaction. The recovery CLI rejects invalid snapshots or existing destinations and publishes a verified copy to a new file. Tests cover migration rollback, foreign-key rejection, abrupt process termination and restoration of real synthetic workflow records. |
| Medium, inference integrity | A non-finite feature or invalid TreeSHAP base contribution could reach the model-validation boundary without an explicit check. | Validate the model vector and every TreeSHAP output element, including its base contribution and output shape. Regressions verify 503 with zero debit and no event on invalid inference. No model artifacts, risk thresholds or valid payment decisions were changed. |
| Medium, supply chain | CI ran regression but lacked required dependency, source and secret gates. The Debian image also contained unused privileged tooling. | Added mandatory pip-audit, Semgrep and Gitleaks checks. Scanner images are pinned by digest, with immutable checkout and Python setup references retained. Removed the unneeded container `mount` package and Python installer and build tooling. |
| Low, metadata exposure | Routine API access logs could retain accidental credential text in request URLs. | The documented native and container launch commands disable access logging. Authentication uses headers. Streamlit explicitly enables its existing CORS and XSRF controls. |

Financial regression covers different concurrent requests, identical retry de-duplication, normalized money and timestamps on replay, declined and held payments, insufficient funds, transaction rollback and the durable alert outbox. Repeating an approved reference after session revocation returns its historic result. A new transaction on the same session is declined and the balance stays unchanged.

## Dependency and scanner results

| Check | Result |
| --- | --- |
| Semgrep 1.185.0 | **Passed** the mandatory application and configuration scope. 52 files, 192 applicable rules, zero findings. The wider scan reported the existing test-only `Popen` warning. The test operator supplies the interpreter path, and the harness passes an argument vector with no shell or browser input. |
| Gitleaks 8.30.1 | **Passed** the redacted working-tree scan with zero matches. The history command passed on a disposable one-commit Git fixture. Project history was **blocked** because this checkout has no Git metadata. |
| pip-audit 2.10.1 | **Passed** against exact resolved Windows dependency versions. Zero advisories reported. The Ubuntu GitHub runner was **not tested**. |
| Trivy 0.76.2 | Filesystem, all three requirement manifests, image Python packages, Dockerfile/image config and secret checks **passed** with zero findings. Image OS package check **completed** with open findings below. |
| OWASP ZAP 2.17.0 | Packaged passive baseline **passed**, with 62 passing rules and zero warnings or failures. The separately authenticated passive pass observed 20 exchanges and five expected denials. It retained two medium inline-style alerts in Swagger/ReDoc and two informational JavaScript app observations. |

Trivy used the advisory snapshot dated 18 November 2026 at 19:07 UTC for the before-and-after comparison. The image was rebuilt on the supported Python 3.11 Debian 13 channel with current Debian package updates. Alpine was evaluated and rejected because the pinned CPU-only XGBoost distribution has no matching musllinux wheel. Removing Debian's essential `login` or `ncurses-bin` packages was excluded after APT simulation identified their essential status.

| Debian package advisory rows | Previous | This build |
| --- | ---: | ---: |
| Critical | 0 | 0 |
| High | 47 | 43 |
| Medium | 103 | 102 |
| Low | 67 | 66 |
| Unknown | 7 | 7 |
| Total rows | 224 | 218 |
| Distinct advisory IDs | 99 | 99 |

The six `mount` rows removed were CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410, CVE-2026-3184 and CVE-2022-0563. Those IDs still appear against other binaries. All 218 remaining Debian rows lack a fixed version for this release in the scanned database. Trivy marks 216 as affected and two as fix deferred. It reported zero findings across the 28 Python package entries in the runtime image. [Sanitized scanner evidence](../security-reports/raw/hardening-evidence.json).

## Regression and runtime verification

| Configuration | Baseline | Final |
| --- | ---: | ---: |
| Bundled reference | 52 passed | 65 passed in 20.91 s |
| Full candidate | 52 passed | 65 passed in 24.51 s |
| CI-sized candidate | 52 passed | 65 passed in 16.15 s |
| Total | 156 passed, 0 failed | **195 passed, 0 failed** |

- Docker Engine 29.1.3 rebuilt the image and reached health in both strict credential mode and the default keyless demo. The live configuration ran as UID/GID 10001 with a read-only root, all Linux capabilities dropped, no-new-privileges, 256 PIDs, 1 GiB RAM and host publication limited to loopback.
- Two separate Omar runs held the $5 probe, blocked the $1,200 transfer, froze the overseas session and approved the $3 payment from the verified morning session. The balance was $1,900 after the block and $1,897 after the coffee.
- Online backup, graceful stop, offline restore and restart on the new volume path passed. The restoration preserved the protected balance, fraud report and frozen session. A session revocation written after backup remained visible in the original database. All three database CLI checks reported schema 3 with integrity and foreign keys verified. The volume directory had mode 0700, and all three database files had mode 0600.
- Chromium 157.0.8103.79 and Playwright Firefox 157 completed the full wallet and analyst workflow, including both labs, guided Omar and gateway-only authentication. Layout checks passed at 1440, 768 and 390 px in both engines. The timed monitor rotation and outage test also passed in Chromium.
- The optional rate budget was exercised with actual separate local API processes. Sustained load and multi-host availability were **not tested**.
- The model digests and both candidate manifests match their pre-change hashes.

## Changed files

| File | Reason |
| --- | --- |
| `app/credentials.py` | Read, validate, expire and compare service credentials. |
| `app/security.py` | Apply role settings and add the optional shared rate-limit store. |
| `app/main.py` | Validate startup config before opening the ledger and reject invalid model explanations. |
| `app/storage.py` | Create private state files and combine schema and migration commits. |
| `app/db_admin.py` | Verify, back up and restore synthetic ledgers without overwriting data. |
| `src/risk_engine.py` | Reject non-finite features before inference. |
| `dashboard/app.py` | Recheck authorization before a timed write batch and return rejected credentials to the gate. |
| `streaming/omar_demo.py` | Honor file-based gateway keys from the CLI. |
| `streaming/simulator.py` | Honor file-based keys and disable ambient HTTP proxies for the synthetic demo. |
| `Dockerfile` | Refresh the supported slim base, trim runtime packages and enforce one quiet API worker. |
| `docker-compose.yml` | Forward optional security settings, support switching to a restored ledger and extend graceful stop. |
| `.github/workflows/ci.yml` | Add mandatory checks for dependencies, application source and secrets. |
| `.streamlit/config.toml` | Make existing CORS and XSRF protections explicit. |
| `.devcontainer/devcontainer.json` | Match the documented single-worker API launch. |
| `.gitignore` | Exclude conventional backup, rate state and secret paths. |
| `tests/conftest.py` | Keep the regression suite independent of host security environment settings. |
| `tests/test_hardening.py` | Cover credential lifecycle, shared limits, migration and recovery. |
| `tests/test_operations.py` | Verify idempotent payment replay after session revocation. |
| `tests/test_platform.py` | Exercise fail-closed behavior for model features and SHAP output. |
| `tests/browser_workflow.py` | Add Firefox support and check outage and rotation in a live browser session. |
| `README.md`, `docs/clean-install.md` | Align native launch with the one-worker, access-log-disabled default. |
| `docs/api.md`, `docs/security.md` | Explain strict mode, expiry, credential files, rotation and shared quotas. |
| `docs/database.md`, `docs/docker.md` | Document verified backup and restore steps and Docker paths. |
| `docs/hardening-verification.md` | Record this verification and remaining risks. |

## Remaining risks and manual actions

- The 43 high-severity Debian rows remain present in shared libraries and essential OS packages. Source and route checks found no API for arbitrary OS commands, user-written SQL, imported SQLite indexes or raw changesets. The base-image package findings remain open. Rebuild and rescan once the supported channel publishes fixes.
- Swagger/ReDoc keep scoped inline styles for library rendering. Their existing script hashes and resource integrity protections remain in place.
- The fraud service uses simulated identity, local HTTP, SQLite and shared role keys. Wallet-token expiry and replacement, network TLS, real identity-provider integration, protected long-term backups and financial operations remain outside verified scope. Keep the exercise synthetic, private and local.
- Active attack testing, broad fuzzing, session fixation attack coverage, dedicated Streamlit WebSocket/cookie security tests, and prolonged load were **not tested**. The supported browser workflow did exercise the ordinary Streamlit WebSocket session and credential rejection.
- In a real Git checkout, run the configured GitHub workflow to verify the Linux runner, scan repository history and enforce its results as branch requirements. This task verified the scanner commands locally.
- For a keyed rehearsal, configure `FRAUD_REQUIRE_AUTH=1` and matching private credentials. Use the [credential instructions](security.md#optional-authenticated-mode), [native recovery procedure](database.md), and [Docker recovery procedure](docker.md). Keep copied ledgers outside shared folders.
