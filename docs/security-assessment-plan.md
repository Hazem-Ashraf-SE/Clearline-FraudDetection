# Security assessment plan

Scope is this repository, development credentials, synthetic wallets, and loopback or isolated containers. The first pre-change regression was 31 passed on Windows with Python 3.11. The earlier three-model, 93-execution acceptance remains historical evidence. The audit also covers the new customer-owned payment adapter and later analyst or laboratory routes.

References are [OWASP ASVS 5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0), applicable Level 2 objectives, [OWASP API Security Top 10](https://owasp.org/API-Security/editions/2023/en/0x11-t10/), [NIST SSDF SP 800-218](https://csrc.nist.gov/pubs/sp/800/218/final), and the [OWASP Web Security Testing Guide](https://owasp.org/www-project-web-security-testing-guide/). This is an evidence matrix for selected applicable controls. Full standards conformance requires broader evidence.

| Control area | Initial status | Evidence or planned verification |
| --- | --- | --- |
| Ownership and function authorization | PASS for existing routes | Role dependencies, parameterized wallet-scoped queries, and original restricted-access tests. Extend to new routes and negative combinations. |
| Financial integrity | PASS for existing regression | Integer cents, serialized writes, idempotency by wallet and transaction reference, and prior rollback and concurrent spending tests. Test owner-initiated payment independently. |
| Idempotency on all new enrolled debits | FAIL | An omitted gateway reference can cause a fresh ID on retry. Require a stable reference before an enrolled payment can debit. |
| Session protection | PASS for existing regression | Frozen and revoked state is read in the authorization transaction before inference. Verify additional payment entry points and alternate sessions. |
| Validation, API output, and resource bounds | FAIL in part | Prior changes redact validation values and cap request size. Body read time is unbounded. Add a deadline and verify the response and compatibility. |
| Trusted deployment boundaries | FAIL in part | Explicit local-demo mode accepts any peer. Restrict that mode and disable keyless gateway access when analyst credentials are configured. |
| Model integrity before deserialization | FAIL | Current startup loads joblib files before validating model dimensions. Verify trusted bundle hashes before deserialization and keep failures closed. |
| Database isolation and audit trail | PASS for scoped regression | SQLite constraints, foreign keys, typed transactions and restart tests. Host-level administrators remain trusted. |
| Dependency and container review | NOT TESTED in this round | Resolve local dependencies, inspect the serving image, and rerun the isolated lifecycle. |
| Browser security | NOT TESTED in this round | Check loopback startup and credential isolation, with credentialed UI or API evidence where available. |
| Real identity, settlement, production TLS and external services | NOT APPLICABLE | Those services are outside the simulated payment platform. Their absence limits the assessment scope. |

Prioritize credential boundary and payment integrity, then model artifact loading, resource bounds, and evidence collection. Negative cases use controlled integration tests and disposable state. Record unsupported or unexecuted scans explicitly.
