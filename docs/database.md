# Database and migration

```mermaid
erDiagram
    WALLETS ||--o{ LOGINS : records
    WALLETS ||--o{ AUTHENTICATION_FAILURES : receives
    WALLETS ||--o{ NOTIFICATIONS : receives
    WALLETS ||--o{ NOTIFICATION_OUTBOX : queues
    LOGINS ||--o| SESSION_REVOCATIONS : may_have
    EVENTS ||--o| PAYMENT_CONTEXT : includes
    EVENTS ||--o| INVESTIGATIONS : may_have
    EVENTS ||--o| NOTIFICATION_OUTBOX : may_queue
    EVENTS ||..o| NOTIFICATIONS : may_deliver
    WALLETS |o..o{ EVENTS : owns
    WALLETS |o..o| PROFILES : learns
    WALLETS |o..o{ FROZEN_SESSIONS : restricts
    WALLETS |o..o{ SECURITY_ACTIVITY : audits
    WALLETS {
        text user_id PK
        integer balance_cents
        text token_hash
    }
    LOGINS {
        text user_id PK, FK
        text session_id PK
        text country
        text login_at
        integer verified
    }
    EVENTS {
        int id PK
        text user_id
        text transaction_id
        integer amount_cents
        text response
    }
    AUTHENTICATION_FAILURES {
        text user_id PK, FK
        text event_id PK
        text occurred_at
        text device_id
        text ip_address
    }
    SESSION_REVOCATIONS {
        text user_id PK, FK
        text session_id PK, FK
        text revoked_at
    }
    PAYMENT_CONTEXT {
        int event_id PK, FK
        text session_id
        text device_hint
        text ip_prefix
        text recipient_id
        text recipient_country
        int linked_failures
    }
    INVESTIGATIONS {
        int event_id PK, FK
        text status
        text updated_at
    }
    NOTIFICATION_OUTBOX {
        text id PK
        text user_id FK
        text transaction_id FK
        text created_at
    }
    NOTIFICATIONS {
        text id PK
        text user_id FK
        text transaction_id
        int was_this_you
    }
    PROFILES {
        text user_id PK
        text state
    }
    FROZEN_SESSIONS {
        text user_id PK
        text session_id PK
        text transaction_id
    }
    SECURITY_ACTIVITY {
        int id PK
        text user_id
        text kind
        text actor
        text occurred_at
    }
```

Dashed associations are logical links. Existing score-only clients may have payments, profiles, or freezes without wallet enrollment. The original event key is unique on `(user_id, transaction_id)`. Profiles store causal behavioral aggregates. Event metadata retains a hashed device hint and a masked network prefix. Account authorization retains validated login metadata for matching. Store only synthetic data in this demo.

| Version | Change |
| --- | --- |
| 0 | Original wallets, logins, profiles, events, frozen sessions, and notifications |
| 1 | Adds authentication failures, revocations, security activity, payment context, investigations, and the notification outbox |
| 2 | Adds nullable beneficiary ID and country to payment context |
| 3 | Migrates the investigation status constraint and copies all existing case rows |

At startup the service opens the existing SQLite database and applies pending migrations in one transaction, guarded by `PRAGMA user_version`. Existing balances, notification IDs, and idempotency fingerprints retain their format. Historical beneficiary fields may be empty. Funds in held transactions remain available and pending totals represent review activity. The simulated opening credit is the only incoming funding source, derived from available balance plus recorded approved debits.

The service uses rollback journaling. Stop other writers before upgrading. Use SQLite's backup API through the provided command to capture a consistent snapshot, including committed data from older WAL databases. Store the backup and restore files in a private directory on NTFS or another local filesystem with hard-link support.

```powershell
.\.venv\Scripts\python.exe -m app.db_admin check data/gateway.db
.\.venv\Scripts\python.exe -m app.db_admin backup data/gateway.db gateway-backup.db
.\.venv\Scripts\python.exe -m app.db_admin restore gateway-backup.db gateway-backup.restored.db
.\.venv\Scripts\python.exe -m app.db_admin check gateway-backup.restored.db
```

Each copy checks the schema, SQLite integrity, and foreign keys before publishing to a new filename. A missing source or existing destination causes the operation to fail. Take normal service downtime before switching the active database. Keep the original file and its journal intact for investigation. Start the API with `FRAUD_DB_PATH` pointing to the verified restored file, then check health, a known balance, recent events, any frozen sessions, and the alert inbox. For a database that needs hot-journal recovery after an interruption, allow SQLite to recover it on the original writable volume or start from a verified snapshot. Keep any journal alongside its database.

```powershell
$env:FRAUD_DB_PATH = (Resolve-Path gateway-backup.restored.db).Path
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1 --no-proxy-headers --no-access-log
```
