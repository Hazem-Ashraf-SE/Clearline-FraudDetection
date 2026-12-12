"""SQLite state for the simulated gateway and the customer notification inbox."""
from collections import deque
from contextlib import closing, contextmanager
from pathlib import Path
import logging
import os
import sqlite3
import threading

from app.migrations import SCHEMA_VERSION, migrate

logger = logging.getLogger(__name__)


class WriteGate:
    """First-come-first-served admission for write transactions inside one process.

    SQLite admits one writer at a time. Without this gate every waiting request polls SQLite's busy
    handler on its own; that polling is not FIFO, so under 32-way load some requests starve past
    the busy timeout and fail with 503 (measured in Phase 16). Here waiters queue on an event
    instead and are admitted in arrival order. A waiter that exceeds `timeout` gives up exactly as
    before (sqlite3.OperationalError -> 503 "Database temporarily unavailable"). Transactions,
    ordering checks and idempotency are unchanged; other processes are still covered by the SQLite
    busy timeout. Disable with FRAUD_DB_WRITE_GATE=0 (rollback).
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._queue = deque()
        self._held = False

    @contextmanager
    def admit(self, timeout):
        turn = threading.Event()
        with self._lock:
            if not self._held and not self._queue:
                self._held = True
                turn.set()
            else:
                self._queue.append(turn)
        if not turn.wait(timeout):
            with self._lock:
                if turn in self._queue:              # still waiting: leave the queue and fail as SQLite would
                    self._queue.remove(turn)
                    raise sqlite3.OperationalError("database is locked (write queue timeout)")
            # admitted between the timeout and taking the lock: proceed normally
        try:
            yield
        finally:
            with self._lock:
                if self._queue:
                    self._queue.popleft().set()      # hand over directly; _held stays True
                else:
                    self._held = False


def private_database_file(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
    except FileExistsError:
        pass


class GatewayStore:
    def __init__(self, path):
        self.path = Path(path)
        self.write_gate = None if os.environ.get("FRAUD_DB_WRITE_GATE") == "0" else WriteGate()
        private_database_file(self.path)
        with self.connect() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] > SCHEMA_VERSION:
                raise RuntimeError("This gateway cannot open a newer database schema")
            # Rollback journaling avoids the WAL reset defect in older SQLite runtimes.
            db.execute("PRAGMA journal_mode = DELETE")
            db.execute("BEGIN IMMEDIATE")
            schema = """
                CREATE TABLE IF NOT EXISTS wallets (
                    user_id TEXT PRIMARY KEY,
                    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0),
                    home_country TEXT NOT NULL,
                    timezone TEXT NOT NULL,
                    token_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS logins (
                    user_id TEXT NOT NULL REFERENCES wallets,
                    session_id TEXT NOT NULL,
                    country TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    ip_address TEXT NOT NULL,
                    login_at TEXT NOT NULL,
                    verified INTEGER NOT NULL,
                    PRIMARY KEY (user_id, session_id)
                );
                CREATE INDEX IF NOT EXISTS verified_login_history
                    ON logins (user_id, verified, login_at);
                CREATE TABLE IF NOT EXISTS frozen_sessions (
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    transaction_id TEXT NOT NULL,
                    PRIMARY KEY (user_id, session_id)
                );
                CREATE TABLE IF NOT EXISTS profiles (
                    user_id TEXT PRIMARY KEY,
                    state TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    transaction_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    country TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    response TEXT NOT NULL,
                    UNIQUE (user_id, transaction_id)
                );
                CREATE INDEX IF NOT EXISTS wallet_events ON events (user_id, id);
                CREATE TABLE IF NOT EXISTS notifications (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES wallets,
                    transaction_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    message TEXT NOT NULL,
                    was_this_you INTEGER,
                    UNIQUE (user_id, transaction_id)
                );
                CREATE INDEX IF NOT EXISTS wallet_notifications
                    ON notifications (user_id, created_at);
            """
            for statement in schema.split(";"):
                if statement.strip():
                    db.execute(statement)
            migrate(db)

    @contextmanager
    def connect(self, *, write=False, timeout=10):
        with closing(sqlite3.connect(self.path, timeout=timeout)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            if write and self.write_gate is not None:
                # Only the transaction itself is serialized; the connection is opened outside the gate.
                with self.write_gate.admit(timeout), db:
                    db.execute("BEGIN IMMEDIATE")
                    yield db
            else:
                with db:
                    if write:
                        db.execute("BEGIN IMMEDIATE")
                    yield db

    def deliver_notifications(self, notification_id=None):
        """Move queued alerts to the inbox. Either both writes commit or the alert stays queued."""
        try:
            where = "WHERE id = ?" if notification_id else ""
            params = (notification_id,) if notification_id else ()
            with self.connect(timeout=.2) as db:
                pending = db.execute(
                    f"SELECT id FROM notification_outbox {where} ORDER BY created_at, id LIMIT 50", params
                ).fetchall()
            for item in pending:
                try:
                    with self.connect(write=True, timeout=.2) as db:
                        db.execute("""
                            INSERT INTO notifications (id, user_id, transaction_id, created_at, message)
                            SELECT id, user_id, transaction_id, created_at, message FROM notification_outbox
                            WHERE id = ? ON CONFLICT(id) DO NOTHING
                        """, (item["id"],))
                        db.execute("DELETE FROM notification_outbox WHERE id = ?", (item["id"],))
                except sqlite3.Error:
                    logger.warning("Wallet alert delivery deferred for retry")
        except sqlite3.Error:
            logger.warning("Could not read the wallet alert queue")
