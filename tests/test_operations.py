from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, sleep
import json

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd
import pytest
from xgboost import DMatrix

from app.main import app
from app.migrations import SCHEMA_VERSION
from app.storage import GatewayStore
from src.features import UserState
from src.risk_engine import FLAG_THRESHOLD, select_decision
from src.train import build_feature_table
from streaming.omar_demo import run_scenario

GATEWAY = {"X-API-Key": "test-gateway"}
ANALYST = {"X-Analyst-Key": "test-analyst"}


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / "gateway.db"))
    monkeypatch.setenv("FRAUD_API_KEY", GATEWAY["X-API-Key"])
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", ANALYST["X-Analyst-Key"])


@pytest.fixture
def client():
    with TestClient(app, headers=GATEWAY) as http:
        yield http


def wallet(http, user="WALLET"):
    response = http.post("/wallets", json={
        "user_id": user, "opening_balance": 50, "home_country": "EG", "timezone": "Africa/Cairo",
    })
    assert response.status_code == 201
    return {"X-Wallet-Token": response.json()["wallet_token"]}


def login(http, user="WALLET", session="trusted", *, country="EG", device="known", ip="192.0.2.8",
          timestamp="2025-01-14T10:00:00Z", verified=True):
    return http.post(f"/wallets/{user}/logins", json={
        "session_id": session, "device_id": device, "country": country,
        "ip_address": ip, "timestamp": timestamp, "verified": verified,
    })


def payment(user="WALLET", **overrides):
    return {
        "user_id": user, "session_id": "trusted", "transaction_id": "payment", "amount": 30,
        "timestamp": "2025-01-14T11:00:00Z", "channel": "CARD_PRESENT",
        "country": "EG", "merchant_id": "test", "device_id": "known",
        **overrides,
    }


def test_new_device_international_ip_alert_and_wallet_isolation(client):
    owner = wallet(client)
    other = wallet(client, "OTHER")
    assert login(client).status_code == 201
    result = login(client, session="new", country="GB", device="new-device", ip="198.51.100.42",
                   timestamp="2025-01-14T10:05:00Z", verified=False).json()
    assert result["security_alert"]
    assert {"New device", "New IP address", "New login country"} <= set(result["signals"])
    assert client.get("/wallets/WALLET/activity", headers=other).status_code == 401
    activity = client.get("/wallets/WALLET/activity", headers=owner).json()
    alert = next(event for event in activity["security_activity"] if event["kind"] == "suspicious_login")
    assert alert["details"]["ip_prefix"] == "198.51.100.0/24"
    assert "198.51.100.42" not in json.dumps(activity)


def test_failed_authentication_uses_only_linked_prior_attempts(client):
    token = wallet(client)
    assert login(client).status_code == 201
    path = "/wallets/WALLET/auth-failures"
    failures = {"country": "EG", "device_id": "unknown", "ip_address": "203.0.113.44"}
    events = [
        (f"F{i}", f"2025-01-14T10:5{i}:00Z", "unknown", "203.0.113.44")
        for i in range(5)
    ] + [
        ("future", "2025-01-14T11:03:00Z", "unknown", "203.0.113.44"),
        ("old", "2025-01-14T10:30:00Z", "unknown", "203.0.113.44"),
        ("other", "2025-01-14T10:54:30Z", "other", "203.0.113.45"),
    ]
    for ref, at, device, ip in events:
        body = {**failures, "event_id": ref, "timestamp": at, "device_id": device, "ip_address": ip}
        assert client.post(path, json=body).status_code == 201
        assert client.post(path, json=body).status_code == 201
    assert client.post(path, json={**failures, "event_id": "F0", "country": "US"}).status_code == 409
    assert login(client, session="unverified", device="unknown", ip="203.0.113.44",
                 timestamp="2025-01-14T10:56:00Z", verified=False).json()["security_alert"]
    blocked = client.post("/score", json=payment(
        session_id="unverified", device_id="unknown", channel="WIRE_TRANSFER", amount=80,
        recipient_id="NEW", recipient_country="EG",
    )).json()
    assert blocked["session_frozen"] and blocked["payment_status"] == "DECLINED"
    assert any("5 linked failed authentications" in reason for reason in blocked["reasons"])
    event, = client.get("/events", headers=ANALYST).json()
    assert event["linked_failures"] == 5
    assert client.get("/wallets/WALLET", headers=token).json()["balance"] == 50
    legitimate = client.post("/score", json=payment(
        transaction_id="legitimate", timestamp="2025-01-14T11:20:00Z",
    )).json()
    assert legitimate["payment_status"] == "APPROVED"


def test_analyst_actions_are_scoped_and_revocation_survives_restart():
    with TestClient(app, headers=GATEWAY) as client:
        demo = run_scenario(client)
        user = demo["user_id"]
        revoke_path = f"/analyst/wallets/{user}/sessions/overseas/revoke"
        assert client.get("/events").status_code == 401
        assert client.post(revoke_path, json={"reason": "Investigation"}).status_code == 401
        cases = client.get("/analyst/investigations", headers=ANALYST).json()
        held = next(row for row in cases if row["transaction_id"] == "game-code")
        case_path = f"/analyst/investigations/{held['id']}"
        updated = client.put(case_path, headers=ANALYST, json={"status": "RESOLVED", "note": "No debit authorized"})
        assert updated.json()["status"] == "RESOLVED"
        for _ in range(2):
            assert client.post(revoke_path, headers=ANALYST, json={"reason": "Investigation"}).json()["status"] == "REVOKED"
        profile = client.get(f"/analyst/wallets/{user}", headers=ANALYST).json()
        assert sum(event["kind"] == "session_revoked" for event in profile["audit_log"]) == 1
        assert any(event["kind"] == "investigation_updated" for event in profile["audit_log"])
        customer = client.get(f"/wallets/{user}/activity", headers={"X-Wallet-Token": demo["wallet_token"]}).json()
        assert all(event["kind"] != "investigation_updated" for event in customer["security_activity"])
        assert "Investigation" not in json.dumps(customer)
        assert next(row for row in customer["transactions"] if row["transaction_id"] == "game-code")["status"] == "HELD"
    with TestClient(app, headers=GATEWAY) as client:
        result = client.post("/score", json=payment(
            user, session_id="overseas", country="GB", device_id="NEW-DEVICE",
            timestamp="2025-01-14T15:00:00Z",
        )).json()
        assert result["session_revoked"] and result["session_frozen"]
        assert result["payment_status"] == "DECLINED"
        assert result["wallet_balance"] == 1897


def test_notification_delivery_failure_retries_after_restart():
    with TestClient(app, headers=GATEWAY) as client:
        with app.state.store.connect(write=True) as db:
            db.execute("""
                CREATE TRIGGER test_failed_delivery BEFORE INSERT ON notifications
                BEGIN SELECT RAISE(ABORT, 'Injected delivery failure'); END
            """)
        demo = run_scenario(client)
        assert demo["transfer"]["payment_status"] == "DECLINED"
        assert demo["transfer"]["session_frozen"]
        assert demo["transfer"]["wallet_balance"] == 1900
        assert demo["inbox"]["notifications"] == []
        notice = demo["transfer"]["notification_id"]
        with app.state.store.connect() as db:
            assert db.execute("SELECT id FROM notification_outbox").fetchone()["id"] == notice
    with TestClient(app, headers=GATEWAY) as client:
        with app.state.store.connect(write=True) as db:
            db.execute("DROP TRIGGER test_failed_delivery")
        headers = {"X-Wallet-Token": demo["wallet_token"]}
        path = f"/wallets/{demo['user_id']}"
        deadline = monotonic() + 6
        while not (rows := client.get(path, headers=headers).json()["notifications"]) and monotonic() < deadline:
            sleep(.1)
        assert [row["id"] for row in rows] == [notice]
        app.state.store.deliver_notifications()
        assert client.get(path, headers=headers).json()["notifications"] == rows


def test_model_unavailable_fails_closed_without_debit(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_MODEL_DIR", str(tmp_path / "missing-model"))
    with TestClient(app, headers=GATEWAY) as client:
        health = client.get("/health")
        assert health.status_code == 503 and not health.json()["model_loaded"]
        headers = wallet(client)
        assert login(client).status_code == 201
        response = client.post("/score", json=payment())
        assert response.status_code == 503 and response.headers["Retry-After"] == "5"
        assert client.get("/wallets/WALLET", headers=headers).json()["balance"] == 50
        assert client.get("/events", headers=ANALYST).json() == []


def test_revoking_an_active_session_blocks_payment_without_model(tmp_path, monkeypatch):
    with TestClient(app, headers=GATEWAY) as client:
        token = wallet(client)
        assert login(client).status_code == 201
        assert client.post("/analyst/wallets/WALLET/sessions/trusted/revoke",
                           headers=ANALYST, json={"reason": "Requested by account owner"}).status_code == 200
    monkeypatch.setenv("FRAUD_MODEL_DIR", str(tmp_path / "missing-model"))
    with TestClient(app, headers=GATEWAY) as client:
        result = client.post("/score", json=payment()).json()
        assert result["session_revoked"] and not result["session_frozen"]
        assert result["payment_status"] == "DECLINED"
        assert result["fraud_risk_score"] is None
        assert client.get("/wallets/WALLET", headers=token).json()["balance"] == 50


def test_scoring_runtime_failure_is_retryable_without_changing_balance(client, monkeypatch):
    token = wallet(client)
    assert login(client).status_code == 201

    def unavailable(*args):
        raise RuntimeError("Injected scoring failure")

    with monkeypatch.context() as stopped:
        stopped.setattr("app.main.model_details", unavailable)
        assert client.post("/score", json=payment()).status_code == 503
        assert client.get("/wallets/WALLET", headers=token).json()["balance"] == 50
        assert client.get("/events", headers=ANALYST).json() == []
    retried = client.post("/score", json=payment()).json()
    assert retried["payment_status"] == "APPROVED"
    assert retried["wallet_balance"] == 20


def test_distinct_concurrent_payments_cannot_overdraw(client):
    owner = wallet(client)
    assert login(client).status_code == 201
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda i: client.post("/score", json=payment(transaction_id=f"PAY-{i}")).json(), range(2)
        ))
    assert sorted(row["payment_status"] for row in results) == ["APPROVED", "INSUFFICIENT_FUNDS"]
    assert client.get("/wallets/WALLET", headers=owner).json()["balance"] == 20


def test_replay_after_revocation_does_not_authorize_a_new_debit(client):
    owner = wallet(client)
    assert login(client).status_code == 201
    first = client.post("/score", json=payment()).json()
    assert first["payment_status"] == "APPROVED" and first["wallet_balance"] == 20
    revoked = client.post("/analyst/wallets/WALLET/sessions/trusted/revoke", headers=ANALYST,
                          json={"reason": "Synthetic session restriction"})
    assert revoked.status_code == 200
    duplicate = client.post("/score", json=payment(amount="30.00", timestamp="2025-01-14T13:00:00+02:00"))
    assert duplicate.json() == first
    denied = client.post("/score", json=payment(transaction_id="post-revocation")).json()
    assert denied["payment_status"] == "DECLINED" and denied["session_revoked"]
    assert client.get("/wallets/WALLET", headers=owner).json()["balance"] == 20
    assert len(client.get("/events", headers=ANALYST).json()) == 2


def test_request_size_and_rate_limit(monkeypatch):
    monkeypatch.setenv("FRAUD_GATEWAY_REQUESTS_PER_MINUTE", "2")
    with TestClient(app, headers=GATEWAY) as client:
        assert client.post("/score", content=b"x" * 16385).status_code == 413
        assert client.post("/score", headers={"X-API-Key": "invalid"}, json=payment()).status_code == 401
        assert client.post("/score", headers={"X-API-Key": "invalid"}, json=payment()).status_code == 401
        throttled = client.post("/score", json=payment())
        assert throttled.status_code == 429 and int(throttled.headers["Retry-After"]) > 0
        assert client.get("/events", headers=ANALYST).status_code == 200


def test_legacy_schema_migrates_without_rewriting_existing_rows(tmp_path, monkeypatch):
    path = Path(tmp_path) / "gateway.db"
    with monkeypatch.context() as before:
        before.setattr("app.storage.migrate", lambda db: None)
        legacy = GatewayStore(path)
        with legacy.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
        with legacy.connect(write=True) as db:
            db.execute("INSERT INTO wallets VALUES ('legacy', 2590, 'EG', 'Africa/Cairo', 'legacy-token-hash')")
            db.execute("INSERT INTO frozen_sessions VALUES ('legacy', 'session:old', 'prior-block')")
            assert db.execute("PRAGMA user_version").fetchone()[0] == 0
    for _ in range(2):
        with TestClient(app, headers=GATEWAY):
            with app.state.store.connect() as db:
                assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
                assert db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
                assert db.execute("SELECT balance_cents FROM wallets").fetchone()[0] == 2590
                assert db.execute("SELECT transaction_id FROM frozen_sessions").fetchone()[0] == "prior-block"
                assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("risk,expected", [
    (np.nextafter(FLAG_THRESHOLD, 0), "ALLOW"), (FLAG_THRESHOLD, "FLAG"),
    (np.nextafter(.455, 0), "FLAG"), (.455, "BLOCK"), (1, "BLOCK"),
])
def test_exact_threshold_boundaries(risk, expected):
    features = UserState().features(20, datetime(2025, 1, 1, tzinfo=timezone.utc), "CARD_PRESENT", "EG", "D")
    assert select_decision(risk, .455, features, []) == expected


def test_native_shap_reconstructs_model_margin(client):
    state = app.state
    features = UserState().features(20, datetime(2025, 1, 1, tzinfo=timezone.utc), "CARD_PRESENT", "EG", "D")
    vector = np.array([[features[name] for name in state.feature_order]])
    contributions = state.booster.predict(DMatrix(vector), pred_contribs=True)
    assert contributions.sum() == pytest.approx(state.xgb.predict(vector, output_margin=True)[0], abs=2e-5)


def test_replay_uses_verification_fields_without_using_eventual_label():
    sample = pd.DataFrame([
        {
            "user_id": "W", "timestamp": f"2025-01-1{i}T10:00:00Z", "amount": amount,
            "channel": "CARD_PRESENT", "country": "EG", "device_id": "D",
            "transaction_id": f"T{i}", "is_fraud": i == 1, "fraud_type": "NONE",
            "session_verified": i != 1,
        }
        for i, amount in enumerate((50, 900, 100))
    ])
    baseline = build_feature_table(sample)
    flipped = build_feature_table(sample.assign(is_fraud=~sample.is_fraud))
    pd.testing.assert_frame_equal(baseline.drop(columns="is_fraud"), flipped.drop(columns="is_fraud"))
    assert baseline.iloc[2]["user_avg_amount"] == 50
    changed = sample.copy()
    changed.loc[2, "amount"] = 5000
    pd.testing.assert_frame_equal(baseline.iloc[:2], build_feature_table(changed).iloc[:2])
