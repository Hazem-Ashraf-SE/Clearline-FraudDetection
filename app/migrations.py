"""Additive migrations for databases created by the original gateway."""

VERSION_1 = """
CREATE TABLE authentication_failures (
    user_id TEXT NOT NULL REFERENCES wallets,
    event_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    country TEXT NOT NULL,
    device_id TEXT NOT NULL,
    ip_address TEXT NOT NULL,
    PRIMARY KEY (user_id, event_id)
);
CREATE INDEX authentication_timeline ON authentication_failures (user_id, occurred_at);
CREATE TABLE session_revocations (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    revoked_at TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id),
    FOREIGN KEY (user_id, session_id) REFERENCES logins
);
CREATE TABLE security_activity (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT NOT NULL,
    subject TEXT,
    details TEXT NOT NULL
);
CREATE INDEX security_activity_wallet ON security_activity (user_id, id);
CREATE TABLE payment_context (
    event_id INTEGER PRIMARY KEY REFERENCES events,
    session_id TEXT,
    device_hint TEXT NOT NULL,
    ip_prefix TEXT,
    linked_failures INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE investigations (
    event_id INTEGER PRIMARY KEY REFERENCES events,
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'INVESTIGATING', 'RESOLVED')),
    updated_at TEXT NOT NULL
);
CREATE TABLE notification_outbox (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES wallets,
    transaction_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    message TEXT NOT NULL,
    UNIQUE (user_id, transaction_id),
    FOREIGN KEY (user_id, transaction_id) REFERENCES events (user_id, transaction_id)
        DEFERRABLE INITIALLY DEFERRED
);
"""


VERSION_2 = """
ALTER TABLE payment_context ADD COLUMN recipient_id TEXT;
ALTER TABLE payment_context ADD COLUMN recipient_country TEXT;
"""

VERSION_3 = """
ALTER TABLE investigations RENAME TO investigations_v1;
CREATE TABLE investigations (
    event_id INTEGER PRIMARY KEY REFERENCES events,
    status TEXT NOT NULL CHECK (
        status IN ('OPEN', 'INVESTIGATING', 'AWAITING_CUSTOMER', 'CONFIRMED_SUSPICIOUS', 'RESOLVED', 'FALSE_POSITIVE')
    ),
    updated_at TEXT NOT NULL
);
INSERT INTO investigations SELECT event_id, status, updated_at FROM investigations_v1;
DROP TABLE investigations_v1;
"""

MIGRATIONS = (VERSION_1, VERSION_2, VERSION_3)
SCHEMA_VERSION = len(MIGRATIONS)


def migrate(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError("This gateway cannot open a newer database schema")
    for number, sql in enumerate(MIGRATIONS[version:], start=version + 1):
        for statement in sql.split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute(f"PRAGMA user_version = {number}")
