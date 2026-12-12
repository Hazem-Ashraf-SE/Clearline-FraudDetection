# Complete security assessment and hardening report

## 1. Executive Security Summary

Initial assessment, 19 November 2026 (Cairo). The local project is a synthetic FastAPI and Streamlit university demonstration with SQLite and three trusted model bundles. The authorized target is the local workspace and disposable services. Git metadata is absent from this checkout. There was no wallet database at the default host data path before testing. The shipped XGBoost and Isolation Forest artifacts were fingerprinted before changes.

Baseline regression results on Windows with Python 3.11 were 47/47 for the bundled reference, 47/47 for the full candidate, and 46/47 for the CI-sized candidate. The failing test expected a second immediately submitted customer payment to reach the insufficient-funds branch, but the CI model held it under the actual overnight clock. The fixture used the wall clock for both authorizations.

Initial source review identified a gateway-only dashboard authorization gap. Response cache coverage, validation output, CI dependencies, and standalone container health checks also required changes. Details and retest evidence appear below.

The final assessment ran all four requested tools and verified the hardened local workflow on Windows, Docker Engine 29.1.3 and Chromium 157. The final API image used Debian 13.7 and Python 3.11.18. The report retains identified OS package risks and the boundaries of the passive assessment.

## 2. Testing Methodology

The assessment used source review, local static and secret scanners, package and image advisory data, passive HTTP inspection, normal synthetic requests, and automated negative and concurrency assertions. The services used disposable SQLite state and separate synthetic customer, analyst, and gateway credentials. Registry and advisory access was for scanner setup. The application workflows used local targets and no real payment integration. Untrusted artifacts were checked with controlled fixtures before deserialization. Database lock and delivery faults were simulated inside disposable fixtures.

| Reference | Applied areas |
| --- | --- |
| [OWASP WSTG v4.2](https://wstg.owasp.org/v4.2/) | Configuration, identity, authentication, authorization, session handling, input validation, error handling, business logic, and client-side review |
| [OWASP ASVS 5.0.0](https://asvs.owasp.org/) | Encoding and sanitization, validation and business logic, API security, authentication, session management, authorization, secure communication, configuration, data protection, and logging |
| [OWASP API Security Top 10 (2023)](https://api-security.owasp.org/editions/2023/en/0x00-header/) | API1–API6 ownership, roles, fields, quotas, and transaction flow, plus API8–API9 configuration and inventory. The API7 and API10 application features were assessed for applicability |
| [NIST SP 800-218 SSDF 1.1](https://csrc.nist.gov/pubs/sp/800/218/final) | PW.4 dependency review, PW.7 code analysis, PW.8 executable checks, PW.9 secure defaults, RV.1 vulnerability identification, RV.2 remediation, and RV.3 root-cause analysis |

This mapping records sampled controls. It provides no certification or full standard verification.

## 3. Four Scanner Results

| Tool | Version | Execution Status | Findings | Fixed | Remaining |
| --- | --- | --- | --- | --- | --- |
| Semgrep | 1.185.0 | Local Community Edition with `p/python`, `p/owasp-top-ten` and `p/docker`. Baseline and retest completed, with 63 targets and zero scan errors in the final pass. | 3 initial rule matches, including two mutable CI references. | Both mutable references cleared. | 1 reviewed test-harness false positive. |
| Gitleaks | 8.30.1 | Read-only working tree scan with full redaction. Excluded local tool/venv directories and pytest cache. Git history unavailable because the checkout has no Git metadata. | 0 baseline working-tree matches. | 0 needed. | 0 matches in the working-tree retest. |
| Trivy | 0.76.2 | Filesystem, three requirement manifests, resolved host Python packages, Debian and Python packages in the built image, Dockerfile/image configuration, and secrets. Advisory DB snapshot from 18 November 2026 19:07 UTC. | 226 Debian package-advisory rows, 10 image Python rows and 11 host Python rows. Dockerfile DS-0026 flagged in both config contexts. 0 secret alerts. | Both zlib rows and DS-0026 cleared. All 10 image Python and 11 host Python rows cleared. | 224 Debian rows, representing 99 distinct advisory IDs. 0 Critical, 47 High, 103 Medium, 67 Low and 7 Unknown. 0 Python, secret or config findings in final scanned scope. |
| OWASP ZAP | 2.17.0 | Packaged passive baseline and separate authenticated passive traffic on an internal Docker network. Each authenticated pass observed 20 bounded exchanges through the proxy and loaded 55 passive rules. | Authenticated baseline reported 6 distinct IDs, 26 instances. Packaged baseline reported one missing MIME protection warning. | Five original IDs cleared, including framing, missing CSP, SRI, cross-domain script and MIME protection alerts. Final packaged baseline had 62 passing rules and zero warnings/failures. | Final authenticated passive pass reported 2 inline-style CSP instances and 2 informational instances. The active scan and generated OpenAPI request suite were NOT TESTED. |

The authenticated ZAP run observed HTTP 200 from the owner inbox and activity, six analyst reads, and one authorized gateway score. Five cross-role or unauthenticated calls returned the intended 401. Public health, Swagger, ReDoc and OpenAPI were observed, along with a normal 404. The OpenAPI document was read through the proxy. The active OpenAPI scanner and ZAP coverage of the Streamlit browser application remain outside the scan results. Streamlit was tested independently with Chromium. [ZAP baseline documentation](https://www.zaproxy.org/docs/docker/baseline-scan/).

The final ZAP rule 10055 applies to CSS generated by Swagger and ReDoc. Inline styles are permitted only on the documentation pages. Script execution requires specific SRI-backed or inline hashes. Rule 10109 identifies JavaScript-driven documentation and carries no security failure. Chromium rendered both pages under the enforced policies with the pinned assets supplied locally.

Trivy scanned 86 resolved host packages, 42 Python package entries in the final Docker image, and 87 Debian packages. The remaining Debian rows have no fixed package version reported for this Debian release in the scanned dataset. Trivy classified 222 as affected and two as fix deferred. Package rows can repeat an advisory across multiple binaries from one source package. The sanitized inventory lists each advisory, component, installed version, severity, fix version where supplied, and vendor reference. [Machine-readable scanner evidence](../security-reports/raw/scanner-evidence.json).

## 4. Penetration Testing Coverage

| Category | Result | Evidence |
| --- | --- | --- |
| SQL query handling | PASS (source review) | SQL values use bound parameters. Assembled queries in activity, monitor, outbox and event feed use application-defined clauses and columns. |
| XSS and DOM rendering | PASS (source and normal UI review) | Streamlit HTML is a static style block. Transaction and analyst data use Streamlit rendering with HTML disabled. |
| Command injection, file traversal, server-side template injection, SSRF | NOT APPLICABLE (public application routes) | Routes expose no command execution, upload, template evaluation, or user-selected server-side URL. Operator-supplied dashboard API URL and model directories are trusted configuration. |
| Unsafe deserialization boundary | PASS | Manifest mismatch stops startup before joblib load and marks scoring unavailable. Trusted local bundle and manifest ownership remains a prerequisite. |
| Invalid JSON, type and financial amount validation | PASS | Rejection and no-debit assertions in `test_validation_errors_do_not_echo_accidental_secrets`, `test_rejects_invalid_input`, and `test_owner_cannot_attest_or_cross_wallet_and_revoked_payment_stops`. |
| Unicode and normal URL encoding | PASS (sampled) | A mixed Arabic and Latin payment reference survived JSON serialization, database storage and an encoded analyst search without a text change. |
| Request size, timeout and rate checks | PASS | 16 KiB request gate, bounded read deadline, per-source and per-role request budgets, and 429 retry metadata have focused tests. |
| Browser credential gate | PASS | Chromium verified controls remain hidden before authorization and after an invalid gateway key. A valid key opened the legacy controls and ran Omar. The separated analyst flow also passed. |
| Ownership, roles, investigation and notification scope | PASS | Synthetic wrong-owner and wrong-role calls were denied without exposing wallet or analyst data. Analyst case mutations leave payment history intact. |
| Cache, framing, docs CSP/SRI and API CORS | PASS | Expected successes and 401/413 responses emit no-store, framing denial, MIME protection, and no-referrer. A cross-origin request received no API permission header. Passive ZAP and Chromium verified the documentation changes, with the inline-style finding retained. |
| Cookie and CSRF scope | NOT APPLICABLE (FastAPI authorization) | API uses explicit credential headers and no authentication cookie. Streamlit cookie and cross-site WebSocket behavior did not receive dedicated browser-security testing. |
| Revocation and frozen session enforcement | PASS | New payments after revocation and freeze are denied, including a serialized follow-up during concurrent requests. Verified sessions remain independently usable. |
| Credential expiry and rotation | NOT APPLICABLE (current identity simulation) | Application credentials have no automatic expiry or owner-token rotation. API service keys can be replaced in operator configuration. |
| Error sanitization and path ID range | PASS | Sanitized validation responses remove raw input, context and unknown field names. Analyst event IDs are constrained to the SQLite integer key range. |
| API documentation, methods and debug surface | PASS (sampled) | Public routes include health, OpenAPI, Swagger and ReDoc. An unsupported health method returned 405 and the debug path returned 404. No payment-network integration route is enabled. |
| Financial integrity, ML and recovery | PASS | Evidence in sections 7, 9 and 10. |
| Exploit payloads, automated active attack scans, broad fuzzing and saturation | NOT TESTED | Coverage comes from source review, passive observation and bounded control verification. |
| Broader encoding, fixation and cross-browser checks | NOT TESTED | Browser coverage used one Chromium version. Fixation and token lifecycle behavior beyond recorded-session enforcement were outside the exercised cases. |

## 5. Confirmed Vulnerabilities

| ID | Severity | Component and root cause | Impact | Remediation and verification |
| --- | --- | --- | --- | --- |
| SEC-01 | High | [Dashboard](../dashboard/app.py). Browser authentication was conditional on the analyst setting while gateway-only mode used the server's key. | A visitor to that dashboard could read the legacy stream and cause synthetic gateway writes with the dashboard's authority. | Legacy monitor validates the browser's gateway credential before exposing controls. The dashboard binds to loopback by default. Chromium verified the valid and invalid credential paths and confirmed the ledger remained empty before authentication. |
| SEC-02 | Medium | [CI workflow](../.github/workflows/ci.yml). Checkout and setup-python used mutable major tags. | A repointed upstream reference could change code executed by the runner. | Pinned the corresponding verified upstream commits, restricted workflow permissions to read, and disabled persisted checkout credentials. Semgrep cleared both alerts. Repository workflow execution on GitHub was unavailable from this checkout. [Checkout release](https://github.com/actions/checkout/releases/tag/v4), [setup-python release](https://github.com/actions/setup-python/releases/tag/v5). |
| SEC-03 | Low | [API middleware](../app/security.py). Sensitive response cache controls were set individually. | Payment decisions, security-action responses, and errors could lack explicit cache instructions. API HTML had inconsistent hardening headers. | Applied a shared no-store, no-sniff, no-referrer and frame-deny policy. Regression tests exercise success, error and body-gate responses. |
| SEC-04 | Low | [Validation handler](../app/main.py). An extra field name could appear in validation details. | Arbitrary client text could be reflected in an error body and retained by a consumer. | Redacted the extra-field name while retaining location and error type. Tested with a synthetic marker. |
| SEC-05 | Low | [Analyst ID schema](../app/schemas.py). The accepted integer domain exceeded SQLite's signed integer domain. | Unsupported IDs could fail as internal database-binding errors. | Bounded the shared path type. Both event lookup and investigation mutation return 422 when an ID exceeds the database range. |
| SEC-06 | Low | [Dockerfile](../Dockerfile). The health check existed only in Compose. | Standalone consumers of the image had no readiness signal. | Moved the same check into the image for standalone and Compose runs. Trivy config check DS-0026 cleared. |
| SEC-07 | Medium | [API documentation](../app/api_docs.py). FastAPI-generated Swagger and ReDoc used mutable CDN selectors without integrity or a CSP. | Changed upstream JavaScript could execute in the API documentation origin. | Pinned Swagger UI 5.34.1 and ReDoc 2.5.3, added SHA-384 SRI for external scripts and CSS, and restricted scripts to hashes. Disabled Swagger's external schema validator and ReDoc's external font import. [Swagger UI release](https://github.com/swagger-api/swagger-ui/releases/tag/v5.34.1), [ReDoc release](https://github.com/Redocly/redoc/releases/tag/v2.5.3). |
| SEC-08 | High (package ratings) | Python build and virtual-environment tooling. The image and host virtual environment inherited older versions of pip and setuptools, including vulnerable vendored packages. | Advisories apply to identified package versions. Installer use and runtime API exposure have different prerequisites. | Updated pip to 26.3 and setuptools to 84.2.1 during build and host setup. Removed pip and bundled bootstrap wheels from the runtime filesystem after checking installed requirements. Final host and image rescans reported zero Python findings. |
| SEC-09 | High (package rating) | Debian zlib. The base image contained a version older than the Debian 13 security update for CVE-2026-85091 and CVE-2026-27171. | Vulnerable library was present. The specific upstream trigger paths were outside application verification. | Installed the Debian security update for zlib1g, which cleared both advisories in the package rescan. [Debian zlib advisory tracker](https://security-tracker.debian.org/tracker/CVE-2026-85091), [second Debian zlib advisory](https://security-tracker.debian.org/tracker/CVE-2026-27171). |

## 6. False Positives

- Semgrep reported a subprocess taint warning in [the browser harness](../tests/browser_workflow.py). The interpreter override is a trusted local test-operator setting, arguments are literal local commands, and the process starts with an argument list and no shell argument. There is no API or browser input path to this subprocess. The rule and its visible result were retained.

## 7. Financial Integrity Security

- The gateway and owner payment routes share the authorizer and transaction record. Bound SQL, integer cents, an enrolled-wallet stable reference, per-wallet idempotency keys and fingerprints, and a write transaction serialize balance and event changes. Identical retries return their historical outcome with no second debit. A later restriction governs new requests.
- Negative, zero, invalid-typed and malformed amounts fail validation. A changed request under the same reference is rejected. Distinct concurrent requests cannot overdraw. Loss of inference and database write failures leave the balance and event history intact. An injected SQLite writer lock produced a retryable 503 with no effects, followed by a single debit after release.
- Omar's held $5 attempt and declined $1,200 transfer both preserve the $1,900 balance. A follow-up under the frozen session is denied. The verified morning session pays $3, reaching $1,897. Repeated runs have independent wallet IDs. Starting another rehearsal after an interrupted run preserves both earlier and partial wallet records.
- An outbox fault leaves the original fraud block committed. Restart and subsequent delivery move the same alert into the inbox once. Customer reports and analyst investigations add security records without changing the payment outcome or debiting funds.

## 8. Authentication and Authorization

| Principal | Verified permissions and denial paths |
| --- | --- |
| Payment gateway | Enrolls synthetic wallets, records login context and linked failed authentication, and submits authorization. Denied analyst reads and actions in two-key mode and owner reads without the owner token. |
| Fraud analyst | Reads transactions, comparisons and cases, updates investigation status and revokes specific recorded sessions. Denied gateway mutations and owner inbox reads without the applicable credential. |
| Customer | Reads and pays from their own wallet through a recorded verified session, and reports their own alert. Denied across wallet IDs, denied analyst and gateway privileges, and cannot supply trusted login or decision fields in owner payments. |

Stored session state is checked inside the write transaction for each newly authorized payment. The gateway attests verified identity, device or network metadata, and failed authentication events. Flagging uses bounded point-in-time history and verified login context. After analyst authentication, the dashboard may use its separately configured gateway credential to run the predefined synthetic demonstration workflows. The demo uses service keys and an opaque wallet token. Authentication at a real identity provider, risk-based reauthentication, token recovery, and consent are outside its observed behavior.

## 9. AI and Model Security

- The shipped bundles use XGBoost and Isolation Forest. TreeSHAP provides positive and negative model contributions. The bundled XGBoost and Isolation Forest SHA-256 checks matched before and after the review, as did both candidate manifests. The manifest protects against unintended or independently altered files.
- Tests cover unavailable and hash-corrupt bundles, raw non-finite model outputs, inference failure, policy thresholds, and isolation of analyst-only model comparisons. The authorization path uses the configured serving bundle and policy. Synthetic comparison choices stay inside a fixed alias set and do not write a ledger.
- Training sorts samples chronologically, builds causal per-user history, trains on past data, tunes on validation and reports on the latest holdout. A test checks that eventual fraud labels do not populate verification fields. This is a code and fixture check. Independent data provenance or leakage assessment, distribution drift measurement and adversarial robustness were outside tested scope.

## 10. Database and Docker Security

The scoped API runs non-root with UID/GID 10001, a read-only root filesystem, all capabilities dropped, no-new-privileges, one GiB memory and 256 PIDs. Docker publishes port 8000 on 127.0.0.1. SQLite has a dedicated volume with container directory mode 0700 and database mode 0600. The browser app defaults to 127.0.0.1. The approved isolated lifecycle uses separate named volume state and synthetic data.

Compose and an independent standalone container reached healthy status using the image's readiness check. Two full Omar runs on the rebuilt image reached $1,897 in separate wallets. Compose stopped gracefully with exit 0 and health became unreachable. Forced recreation with the same volume recovered health and preserved the first wallet's balance, customer report, frozen overseas session, and active morning session. SQLite integrity check returned `ok`, with zero foreign-key violations and zero queued alerts. Schema version was 3 and journaling mode was `delete`. The native application data path was absent after the assessment.

The disposable containers, networks and synthetic wallet volume were removed, and the temporary credentials file was cleared. Automatic command review rejected recursive deletion of the ignored local scanner staging directory, so its tool files and scan outputs remain under `.venv/security-final/`.

## 11. Automated Regression Testing

| Model configuration | Baseline | Final |
| --- | --- | --- |
| Bundled reference | 47 passed | 52 passed in 16.18 s |
| Full candidate | 47 passed | 52 passed in 14.88 s |
| CI-sized candidate | 46 passed, 1 failed | 52 passed in 13.13 s |
| **Total** | **140 passed, 1 failed** | **156 passed, 0 failed** |

The baseline used two payments at the workstation's live overnight clock. The corrected regression fixes the first payment to a daytime clock and advances beyond the velocity window before checking insufficient funds. The serving model, policy and original Omar inputs retain their prior behavior.

The suite covers the original and guided scenarios, owner payments, analyst cases and revocation, both labs, ledger integrity and outbox retry. Chromium 157.0.8103.79 completed the reference scenario, owner payment, customer report, analyst review, Simulation Lab, Explainability Lab and nine-step Guided Omar. The browser run checked layouts at 1440, 768 and 390 px. It also passed a separate gateway-only credential check and rendered Swagger and ReDoc with CSP and pinned fixture assets. No other browser engine was exercised.

A fresh Windows Python 3.11 environment passed the updated installation instructions, `pip check`, and an additional **52/52** reference tests. Those executions are outside the three-configuration total.

## 12. Remaining Risks

- Debian image advisories remain, including 47 High package rows across util-linux, ncurses, SQLite, systemd/udev, ACL and Perl packages. Source review found no route that accepts user SQL, invokes host utilities, or consumes externally submitted SQLite indexes or session changesets. SQLite-backed reads and writes still use the affected library. The local bind, non-root identity, read-only root and dropped capabilities reduce reachable paths. Treat the package advisories as open and rebuild and rescan when Debian publishes applicable fixes. [Debian SQLite tracker example](https://security-tracker.debian.org/tracker/CVE-2026-119373).
- This environment uses loopback HTTP and simulated identity and payments. Service keys are shared by role. Wallet tokens have no expiration or rotation workflow. Local demo access is available when configured without service keys. A real deployment would require secure transport, managed credentials and identity lifecycle.
- SQLite is single-writer. The process-local rate budget and serialized ledger were tested at bounded volumes. Windows host ACLs inherit from the workspace, and database files and operator backups are unencrypted. Backup access controls, full restore routines, audit tamper resistance and sustained availability were outside verified scope.
- The operator must protect model paths and matching manifests. Joblib is used only after integrity validation of trusted local bytes. A host operator able to replace both the bundle and manifest can change the loaded model.
- Swagger and ReDoc use pinned cross-origin assets with integrity checks. Browsing those pages with their live assets requires CDN availability. Generated documentation CSS retains a narrowly scoped inline-style allowance.
- HTTP security review is limited to the documented local surfaces. Active attack testing, supply-chain provenance beyond scanner data and verified CI pins, full standards assurance, and real-customer model generalization remain unverified.

## 13. Final Decision

**ACCEPTED WITH SECURITY LIMITATIONS**

Scope of acceptance is the isolated local university demonstration with synthetic identities and data. The verified workflow preserves the ledger, enforces access boundaries and demonstrates Omar's fraud block and recovery. Unpatched base-image advisories, the identity simulation, and incomplete active coverage limit the decision to that scope.
