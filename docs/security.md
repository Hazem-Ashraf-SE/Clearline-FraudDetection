# Security and reliability report

See the [pre-change technical audit](technical-audit.md) for the original findings and measurement.

See the [security assessment plan](security-assessment-plan.md) and [final security audit](final-security-audit.md) for the expanded controls and evidence.

| Control | Implementation and verification |
| --- | --- |
| Gateway and analyst authorization | Distinct service keys, constant-time checks, and a gateway-only legacy event reader when no analyst key is configured. Optional strict mode requires both keys. Each configured key can expire independently. |
| Wallet ownership | A 256-bit random bearer token is issued on enrollment and stored as its SHA-256 digest. Every owner lookup is wallet-scoped. Tests attempt another wallet's access. |
| Password handling | The application receives verified or failed authentication events from the simulated identity gateway. Its schemas and user interface have no password collection or storage. |
| Session status | SQLite persists freezes and explicit revocations. A new payment from a denied session exits before inference or debit. Revocation is idempotent and auditable. |
| Sensitive context | Customer and analyst responses show masked network prefixes and hashed device hints. Analyst notes are excluded from customer history. Private read routes use no-store caching. |
| Validation and throttling | Validated money, timestamps, IPs and identifiers, 16 KiB request body limit, and per-source per-role request budgets. Invalid credentials consume the relevant budget. A separate SQLite file can share budgets across local processes. |
| Financial integrity | Wallet cents, idempotency, ledger events, freezes, and queued payment alerts share one serialized write transaction. Tests cover rollback, concurrency, restart, and insufficient funds. |
| Alert recovery | Durable outbox, idempotent inbox insertion, and retry after delivery failure or restart. Delivery failures preserve the authorization decision. |
| Degraded scoring | Readiness reports HTTP 503 when models are missing. New unscored payments fail closed. Existing inbox and audit data remain readable. |
| Database and container | Parameterized data queries, foreign keys, rollback journaling, restrictive permissions for new DB files on POSIX, read-only container root, non-root UID, and dropped capabilities. |

### Operational boundaries

- Run the keyless demo on loopback. Keep keys out of source, command output, and screenshots. With distinct keys, Streamlit verifies the analyst key before showing controls and repeats authorization before each timed batch of synthetic writes. The legacy monitor verifies the gateway key in gateway-only mode. A rejected credential sends the browser back to its credential gate.
- By default, budgets are per API process, source address and role. The demo runs one worker. Limits default to 600 gateway, 240 analyst, and 120 owner requests per minute. Override them with `FRAUD_GATEWAY_REQUESTS_PER_MINUTE`, `FRAUD_ANALYST_REQUESTS_PER_MINUTE`, and `FRAUD_CUSTOMER_REQUESTS_PER_MINUTE`. The in-memory budget resets on restart.
- To share limits across local API workers, give all of them identical limits and the same absolute `FRAUD_RATE_LIMIT_DB_PATH`. Use a local filesystem and a separate private file from the ledger. The database has minute buckets and a 4,096-entry cap. A locked or unavailable rate-limit store denies affected requests with a retryable 503. This setting is designed for one host.
- SQLite and its backup contain sensitive internal context if real gateway values were supplied. Keep the volume local and private, and use simulated accounts only. Application audit entries are append-only through the API. An administrator with file write access can modify SQLite records.

### Optional authenticated mode

| Setting | Meaning |
| --- | --- |
| `FRAUD_REQUIRE_AUTH=1` | Disable keyless access, including local peers. Startup requires two distinct keys of at least 32 characters. |
| `FRAUD_API_KEY` and `FRAUD_ANALYST_API_KEY` | Gateway and analyst credentials. Choose independently generated random values. |
| `FRAUD_API_KEY_FILE` and `FRAUD_ANALYST_API_KEY_FILE` | Private file containing the relevant key. Set either the file or its corresponding environment variable. |
| `FRAUD_API_KEY_EXPIRES_AT` and `FRAUD_ANALYST_API_KEY_EXPIRES_AT` | Optional ISO 8601 expiry with an offset, such as `2030-01-15T15:00:00Z`. An expired key fails with the same 401 as an invalid key. |

Set matching role configuration for the API and Streamlit. The browser analyst enters the analyst key. The dashboard uses the gateway key server-side for predefined synthetic scenarios. To rotate service credentials, prepare independent replacement keys, stop the API and dashboard, replace their configuration, and restart. Re-enter the new analyst key in the browser and update gateway client configuration. Replacing a file takes effect on restart. Expiration uses the API clock and leaves role separation in effect. Wallet access tokens have their existing lifetime. A frozen or revoked recorded session denies new payments independently of the wallet token.

The documented API launch disables access logs so accidental credential text in a URL is excluded from routine request logs. Clients authenticate through headers. The loopback Streamlit configuration enables its CORS and XSRF checks.
- The simulator trusts the gateway to attest identity verification and supply network context. Real deployments would require authenticated identity integration and TLS, individual analyst identities, centralized rate limits, and a managed data retention policy. No real payment or messaging service is part of this project.
- Alternate model directories are operator-controlled input. The service validates a SHA-256 bundle manifest before deserializing model bytes. The manifest detects corruption relative to the local expected file hashes. A host operator who can replace both files and manifest remains trusted.
- Owner payments derive session metadata on the server. The laboratory accepts synthetic documentation IPs and explicit model aliases. The what-if route has no ledger write path.
