# Final security audit

Scope comprises the synthetic wallet, role-protected FastAPI routes, model bundles, SQLite, Streamlit, and the local Docker deployment. This assessment used source review, targeted integration tests, disposable model and database fixtures, dependency scanning, static lint, and container inspection. See the [baseline and standards mapping](security-assessment-plan.md), [advanced verification](advanced-verification.md), and [API contract](api.md).

## Findings and retest

| Severity | Root cause and impact | Remediation and evidence | Residual risk |
| --- | --- | --- | --- |
| High for enrolled traffic | A gateway debit could be initiated without a stable reference, preventing reliable retry deduplication. | Enrolled debits require a caller reference before balance modification. The owner route always requires one. Tests cover missing references, conflicting retries, and concurrent identical and distinct requests. | Score-only traffic can still omit IDs. Integrations must reuse the same reference for the same payment. |
| Medium | Model files were deserialized before file integrity was verified. | SHA-256 digests for every serving artifact are checked before deserialization. A damaged-bundle test asserts joblib never runs and payment fails closed. | Trusted host operators can replace the bundle and manifest. The manifest is neither a signing service nor artifact origin attestation. |
| Medium | Explicit keyless demo mode treated all peer addresses alike. Analyst-only configuration could also leave local gateway authorization open. | Keyless access is bounded by loopback or private bridge peers in explicit demo mode. Gateway keyless access is disabled whenever analyst credentials are set. Tests cover the role combinations and synthetic peers. Compose binds the port to loopback. | Keyless mode assumes a trusted host and bridge. A proxy can change the observed peer. |
| Medium | The API capped body size but had no total body receive deadline. | Mutating bodies are limited to 16 KiB and five seconds. A controlled delayed-body test verifies 408 without entering the handler. | Upstream connection, timeout, and load controls are deployment concerns. |
| High for financial integrity | Non-finite model outputs could fall through numerical threshold checks instead of yielding a scoring error. | Raw supervised and anomaly values and SHAP contributions must be finite before authorization. Both model output paths are covered by fail-closed tests with no balance or event changes. | This validates runtime failure handling. It does not establish model accuracy or calibration on real payments. |

## Applicable control evidence

| Domain | Status | Evidence |
| --- | --- | --- |
| Authentication and function boundaries | PASS | Missing and invalid keys, cross-role denials, owner-only lookups, authenticated analyst case and revocation routes. |
| Object permissions and output | PASS | Cross-wallet activity, payment, and alert denial. Filtered customer results, hidden analyst notes, masked network fields, and no-store on private reads. |
| Financial integrity | PASS | Exact stored cents, positive input, duplicate and concurrent debits, insufficient funds, holds, freezes, payment transaction rollback, and model unavailability. |
| Session protection | PASS | Verified-session lookup on the owner route, freeze and revocation read inside the serialized writer, concurrent follow-up denial, and persisted restrictions after restart. |
| Request data and error handling | PASS | Bounded inputs, responsible role budgets, redacted 422 fields, and scoped errors. No cross-origin grants are configured. |
| Model and lab integrity | PASS | Actual XGBoost margin and TreeSHAP checks, artifact validation, no model approval on unavailable state, prior-event features, and an analyst-only in-memory what-if path. |
| Database and audit | PASS | Parameterized user inputs, foreign keys, atomic migrations, preserved v1 cases, outbox recovery, and checks after restart. Application audit rows are not tamper-evident against privileged file access. |
| Dependencies and packaging | PASS for reviewed Python packages | Local dependency and frozen Linux image package advisory checks plus image allowlist inspection. |
| Container isolation and lifecycle | PASS | UID 10001, read-only root, no extra Linux capabilities, loopback host binding, resource limits, persistent volume, and clean shutdown. |
| Production identity, edge TLS, and independently governed payments | NOT APPLICABLE | The gateway attests synthetic identity metadata. The application handles no passwords, physical settlement, or real identity-provider sessions. |
| Broader assurance | NOT TESTED | Full ASVS Level 2 conformance, OS package CVE coverage, formal accessibility, and production resilience were outside the executed evidence. |

## Tools and findings

- **pip-audit 2.10.1** reported no known advisories for the resolved host requirements or the API image's frozen Python packages during this assessment. Docker Engine was **29.1.3**. The check covers advisory matches for those packages.
- **Bandit 1.9.4** ran against `app`, `src`, `streaming`, and `dashboard`. Six medium B608 reports came from composition of fixed SQL fragments with bound values. The low notices concerned synthetic random traffic or empty defaults. The code was inspected without suppressing scanner findings.
- **Docker inspect** and in-container inventory verified packaging, runtime identity, ports, limits, and missing local candidate files. The image check was paired with the Linux Python dependency scan.
- Optional tools not executed include Semgrep, Gitleaks, Trivy, and OWASP ZAP. Project testing used isolated application clients and synthetic data. No source or credentials were submitted to an external scanner.
- A failed browser assertion produced an accessibility snapshot containing a disposable synthetic wallet token. The isolated service was shut down. The browser harness now reports only a safe phase and exception type, and the retained screenshots mask credential fields.

## Security regression totals

On November 19, 2026, the complete Windows suite passed **47** tests with **0** failures and **0** skips on each of the reference, full candidate, and CI-sized candidate. This represents **141 passing executions**. Four named optional scanner runs were not executed. The Docker and package audits are separate checks.

## Remaining risks and acceptance scope

The implementation provides evidence for the local university demonstration. Before real-money deployment, review identity-provider enforcement, TLS and managed secrets, operator identities, credential expiration and rotation, external settlement reconciliation, independently evaluated models, data retention, and tamper-evident audit. Raw synthetic login context remains in the private SQLite volume. Local coverage and scanner results do not establish zero vulnerabilities or ASVS certification.
