from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from secrets import token_urlsafe
import sqlite3
import subprocess
import sys

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.db_admin import check_database, copy_database, open_snapshot
from app.main import app
from app.migrations import SCHEMA_VERSION
from app.security import SharedRequestBudget
from app.storage import GatewayStore
from streaming.omar_demo import run_scenario


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "gateway.db"
    monkeypatch.setenv("FRAUD_DB_PATH", str(path))
    return path


def test_strict_file_credentials_expiry_and_rotation(ledger, monkeypatch):
    first, second, analyst = (token_urlsafe(32) for _ in range(3))
    credentials = ledger.with_suffix(".key")
    credentials.write_text(first + "\n", encoding="ascii")
    monkeypatch.delenv("FRAUD_API_KEY", raising=False)
    monkeypatch.setenv("FRAUD_REQUIRE_AUTH", "1")
    monkeypatch.setenv("FRAUD_LOCAL_DEMO", "1")
    monkeypatch.setenv("FRAUD_API_KEY_FILE", str(credentials))
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", analyst)
    gateway_header = {"X-API-Key": first}
    analyst_header = {"X-Analyst-Key": analyst}
    enroll = {"user_id": "ROTATION", "opening_balance": 50, "home_country": "EG", "timezone": "Africa/Cairo"}

    with TestClient(app, client=("127.0.0.1", 8000)) as http:
        assert http.post("/wallets", json=enroll).status_code == 401
        response = http.post("/wallets", headers=gateway_header, json=enroll)
        assert response.status_code == 201
        owner = {"X-Wallet-Token": response.json()["wallet_token"]}
        assert http.get("/events", headers=analyst_header).status_code == 200
        assert http.get("/events", headers=gateway_header).status_code == 401

    credentials.write_text(second + "\n", encoding="ascii")
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY_EXPIRES_AT", "2020-01-01T00:00:00Z")
    with TestClient(app, client=("127.0.0.1", 8000)) as http:
        assert http.post("/wallets", headers=gateway_header, json=enroll).status_code == 401
        replacement = {"X-API-Key": second}
        assert http.post("/wallets", headers=replacement, json=enroll).status_code == 409
        assert http.get("/events", headers=analyst_header).status_code == 401
        assert http.get("/events", headers=replacement).status_code == 401
        assert http.get("/wallets/ROTATION", headers=owner).json()["balance"] == 50


@pytest.mark.parametrize("setting", ("missing-key", "conflicting-file", "naive-expiry", "same-budget-file"))
def test_invalid_security_configuration_keeps_ledger_uncreated(ledger, monkeypatch, setting):
    monkeypatch.setenv("FRAUD_REQUIRE_AUTH", "1")
    monkeypatch.setenv("FRAUD_API_KEY", token_urlsafe(32))
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", token_urlsafe(32))
    if setting == "missing-key":
        monkeypatch.delenv("FRAUD_ANALYST_API_KEY")
    elif setting == "conflicting-file":
        monkeypatch.setenv("FRAUD_API_KEY_FILE", str(ledger.with_suffix(".key")))
    elif setting == "naive-expiry":
        monkeypatch.setenv("FRAUD_API_KEY_EXPIRES_AT", "2030-01-01")
    else:
        monkeypatch.setenv("FRAUD_RATE_LIMIT_DB_PATH", str(ledger))
    with pytest.raises(RuntimeError), TestClient(app):
        pytest.fail("Invalid configuration allowed startup")
    assert not ledger.exists()


def test_shared_request_budget_is_atomic_and_expires(tmp_path, monkeypatch):
    now = 7201
    monkeypatch.setattr("app.security.time", lambda: now)
    path = tmp_path / "budget.db"
    first = SharedRequestBudget({"gateway": 3, "analyst": 1}, path)
    second = SharedRequestBudget({"gateway": 3, "analyst": 1}, path)

    def attempt(budget):
        try:
            budget.check("gateway", "127.0.0.1")
        except HTTPException as error:
            assert error.status_code == 429 and error.headers["Retry-After"] == "59"
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as workers:
        assert sum(workers.map(attempt, (first, second, first, second, first, second))) == 3
    second.check("analyst", "127.0.0.1")
    now = 7260
    assert attempt(second)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT bucket, scope, count FROM rate_budget").fetchall() == [(121, "gateway", 1)]


def test_backup_restore_preserves_wallet_case_and_original(ledger, tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_API_KEY", "backup-test-gateway")
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", "backup-test-analyst")
    gateway = {"X-API-Key": "backup-test-gateway"}
    analyst = {"X-Analyst-Key": "backup-test-analyst"}
    backup = tmp_path / "snapshot.db"
    restored = tmp_path / "restore.db"
    with TestClient(app, headers=gateway) as http:
        demo = run_scenario(http)
        user = demo["user_id"]
        wallet_path = f"/wallets/{user}"
        owner = {"X-Wallet-Token": demo["wallet_token"]}
        alert = demo["transfer"]["notification_id"]
        assert http.post(f"{wallet_path}/notifications/{alert}/verify", headers=owner,
                         json={"was_this_you": False}).status_code == 200
        assert copy_database(ledger, backup) == SCHEMA_VERSION
        assert http.post(f"/analyst/wallets/{user}/sessions/morning/revoke", headers=analyst,
                         json={"reason": "Synthetic state after the backup"}).status_code == 200
    assert copy_database(backup, restored) == SCHEMA_VERSION
    with pytest.raises(RuntimeError, match="Destination"):
        copy_database(backup, restored)
    with pytest.raises(FileNotFoundError):
        copy_database(tmp_path / "absent.db", tmp_path / "not-created.db")
    assert not (tmp_path / "not-created.db").exists()
    monkeypatch.setenv("FRAUD_DB_PATH", str(restored))
    with TestClient(app) as http:
        inbox = http.get(wallet_path, headers=owner).json()
        assert inbox["balance"] == 1897 and inbox["notifications"][0]["was_this_you"] is False
        activity = http.get(wallet_path + "/activity", headers=owner).json()
        states = {row["session_id"]: row["status"] for row in activity["sessions"]}
        assert states["overseas"] == "FROZEN" and states["morning"] == "ACTIVE"
        cases = http.get("/analyst/investigations", headers=analyst).json()
        assert any(row["user_id"] == user and row["transaction_id"] == "overseas-transfer" for row in cases)
    with closing(open_snapshot(ledger)) as original:
        assert check_database(original) == SCHEMA_VERSION
        assert original.execute("SELECT 1 FROM session_revocations WHERE session_id = 'morning'").fetchone()


def test_schema_and_migration_roll_back_together(ledger, monkeypatch):
    def fail_after_schema(db):
        db.execute("CREATE TABLE incomplete (id INTEGER)")
        raise sqlite3.OperationalError("Synthetic migration failure")

    with monkeypatch.context() as interrupted:
        interrupted.setattr("app.storage.migrate", fail_after_schema)
        with pytest.raises(sqlite3.OperationalError):
            GatewayStore(ledger)
    with closing(sqlite3.connect(ledger)) as db:
        assert db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall() == []
    with GatewayStore(ledger).connect() as db:
        assert check_database(db) == SCHEMA_VERSION


def test_backup_rejects_unlinked_records_without_publishing(ledger, tmp_path):
    GatewayStore(ledger)
    with closing(sqlite3.connect(ledger)) as db, db:
        db.execute("INSERT INTO session_revocations VALUES ('SYNTHETIC', 'missing', '2025-01-15T00:00:00Z')")
    destination = tmp_path / "unverified.db"
    with pytest.raises(RuntimeError, match="foreign key"):
        copy_database(ledger, destination)
    assert not destination.exists()
    assert list(tmp_path.glob(".gateway-snapshot-*")) == []


def test_uncommitted_debit_is_recovered_after_process_exit(ledger):
    store = GatewayStore(ledger)
    with store.connect(write=True) as db:
        db.execute("INSERT INTO wallets VALUES ('EXIT-TEST', 5000, 'EG', 'UTC', ?)", ("0" * 64,))
    command = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE wallets SET balance_cents = 2000 WHERE user_id = 'EXIT-TEST'")
os._exit(13)
"""
    child = subprocess.run([sys.executable, "-c", command, str(ledger)], timeout=10, check=False)
    assert child.returncode == 13
    with GatewayStore(ledger).connect() as db:
        assert check_database(db) == SCHEMA_VERSION
        assert db.execute("SELECT balance_cents FROM wallets").fetchone()[0] == 5000
