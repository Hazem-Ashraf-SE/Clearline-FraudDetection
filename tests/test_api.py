from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from streaming.omar_demo import run_scenario


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / "gateway.db"))
    monkeypatch.setenv("FRAUD_API_KEY", "test-gateway-key")


@pytest.fixture
def client():
    with TestClient(app, headers={"X-API-Key": "test-gateway-key"}) as http:
        yield http


def score_payload(**overrides):
    return {
        "user_id": "TEST", "amount": 50, "channel": "CARD_PRESENT",
        "country": "EG", "merchant_id": "M1", "device_id": "D1",
        **overrides,
    }


def test_health_and_gateway_access(client):
    assert client.get("/health").json() == {"status": "ok", "tracked_users": 0, "model_loaded": True}
    assert client.post("/score", headers={"X-API-Key": "wrong"}, json=score_payload()).status_code == 401
    assert client.get("/events", headers={"X-API-Key": "wrong"}).status_code == 401


def test_normal_transaction_allows(client):
    response = client.post("/score", json=score_payload(timestamp="2025-01-14T11:00:00Z"))
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "ALLOW"
    assert body["payment_status"] == "APPROVED"
    assert 0.0 <= body["fraud_risk_score"] <= 1.0
    assert len(body["top_shap_features"]) == 4


def test_velocity_burst_escalates(client):
    for i in range(6):
        response = client.post("/score", json=score_payload(
            amount=1.5, channel="CARD_NOT_PRESENT", country="NG", merchant_id=f"M{i}",
            timestamp=f"2025-01-14T11:00:{i:02d}Z",
        ))
        assert response.status_code == 200
    body = response.json()
    assert body["decision"] in {"FLAG", "BLOCK"}
    assert "At least five attempts in the previous 10 minutes" in body["reasons"]


@pytest.mark.parametrize("overrides", [
    {"amount": -10}, {"amount": "NaN"}, {"amount": "5.001"}, {"ip_address": "invalid"},
    {"recipient_age_days": 1}, {"country": "invalid"},
])
def test_rejects_invalid_input(client, overrides):
    assert client.post("/score", json=score_payload(**overrides)).status_code == 422


def test_out_of_order_attempt_does_not_mutate_history(client):
    assert client.post("/score", json=score_payload(timestamp="2025-01-14T11:00:00Z")).status_code == 200
    before = client.get("/events").json()
    earlier = client.post("/score", json=score_payload(timestamp="2025-01-14T12:59:59+02:00"))
    assert earlier.status_code == 409
    assert client.get("/events").json() == before


def test_omar_flow_and_customer_verification(client):
    result = run_scenario(client)
    assert all(row["payment_status"] == "APPROVED" for row in result["history"])
    probe, transfer, retry, coffee = (result[key] for key in ("probe", "transfer", "follow_up", "coffee"))
    assert probe["payment_status"] == "HELD"
    assert not probe["session_frozen"]
    assert transfer["decision"] == "BLOCK"
    assert transfer["payment_status"] == "DECLINED"
    assert transfer["session_frozen"]
    # A policy override must preserve the model's actual confidence, even below its threshold.
    assert 0 <= transfer["ml_supervised_score"] <= 1
    assert transfer["account_takeover"]
    assert "Account-takeover policy matched the linked login and payment sequence" in transfer["reasons"]
    assert transfer["top_shap_features"]
    for evidence in ("10 times", "unusual local hour", "2 minutes", "overseas recipient", "SHAP"):
        assert evidence in transfer["explanation"]
    assert retry["session_frozen"] and retry["payment_status"] == "DECLINED"
    assert not retry["notification_id"]
    assert transfer["wallet_balance"] == retry["wallet_balance"] == result["inbox"]["balance"] == 1900
    assert coffee["payment_status"] == "APPROVED"
    assert coffee["wallet_balance"] == 1897

    entry, = result["inbox"]["notifications"]
    assert entry["transaction_id"] == "overseas-transfer"
    assert entry["id"] == transfer["notification_id"]
    assert entry["message"] == (
        "We blocked a suspicious $1,200 transfer at 2:18 AM. Please verify if this was you."
    )
    events = client.get("/events", params={"user_id": result["user_id"]}).json()
    audit = next(event for event in events if event["transaction_id"] == "overseas-transfer")
    assert audit["top_shap_features"] == transfer["top_shap_features"]
    assert audit["ts"].startswith("2025-01-14T00:18:00")

    path = f"/wallets/{result['user_id']}"
    assert client.get(path).status_code == 401
    verify = path + f"/notifications/{entry['id']}/verify"
    headers = {"X-Wallet-Token": result["wallet_token"]}
    assert client.post(verify, json={"was_this_you": False}).status_code == 401
    for _ in range(2):
        response = client.post(verify, headers=headers, json={"was_this_you": False})
        assert response.json()["was_this_you"] is False
    assert client.post(verify, headers=headers, json={"was_this_you": True}).status_code == 409
    assert client.get(path, headers=headers).json()["notifications"][0]["was_this_you"] is False


def test_restart_preserves_balance_freeze_and_inbox():
    headers = {"X-API-Key": "test-gateway-key"}
    with TestClient(app, headers=headers) as first:
        result = run_scenario(first)
    with TestClient(app, headers=headers) as restarted:
        inbox = restarted.get(f"/wallets/{result['user_id']}", headers={
            "X-Wallet-Token": result["wallet_token"],
        }).json()
        assert inbox["balance"] == 1897
        assert inbox["notifications"] == result["inbox"]["notifications"]
        declined = restarted.post("/score", json=score_payload(
            user_id=result["user_id"], session_id="overseas", amount=3, country="GB",
            device_id="NEW-DEVICE", timestamp="2025-01-14T08:00:00+02:00",
        )).json()
        assert declined["session_frozen"]
        assert declined["payment_status"] == "DECLINED"
        assert declined["wallet_balance"] == 1897


def open_verified_wallet(client):
    user = f"W-{uuid4().hex}"
    enrollment = client.post("/wallets", json={
        "user_id": user, "opening_balance": 50, "home_country": "EG", "timezone": "Africa/Cairo",
    })
    assert enrollment.status_code == 201
    assert client.post(f"/wallets/{user}/logins", json={
        "session_id": "verified", "device_id": "D1", "country": "EG", "ip_address": "192.0.2.10",
        "verified": True, "timestamp": "2025-01-14T08:00:00+02:00",
    }).status_code == 201
    return user, {"X-Wallet-Token": enrollment.json()["wallet_token"]}


def test_concurrent_retries_debit_once_and_conflicting_id_is_rejected(client):
    user, _ = open_verified_wallet(client)
    payload = score_payload(
        user_id=user, session_id="verified", amount=30, transaction_id="payment",
        timestamp="2025-01-14T10:00:00+02:00",
    )
    assert client.post("/score", json={**payload, "session_id": "missing"}).status_code == 409
    assert client.post("/score", json={**payload, "device_id": "mismatched"}).status_code == 409
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(lambda _: client.post("/score", json=payload), range(6)))
    assert all(response.status_code == 200 for response in responses)
    first = responses[0].json()
    assert all(response.json() == first for response in responses)
    assert first["payment_status"] == "APPROVED"
    assert first["wallet_balance"] == 20
    assert len(client.get("/events", params={"user_id": user}).json()) == 1
    assert client.post("/score", json={**payload, "amount": 31}).status_code == 409

    response = client.post("/score", json={
        **payload, "transaction_id": "second", "timestamp": "2025-01-15T10:00:00+02:00",
    })
    assert response.json()["payment_status"] == "INSUFFICIENT_FUNDS"
    assert response.json()["wallet_balance"] == 20


def test_failed_audit_write_rolls_back_debit():
    with TestClient(app, headers={"X-API-Key": "test-gateway-key"}, raise_server_exceptions=False) as client:
        user, token = open_verified_wallet(client)
        payload = score_payload(
            user_id=user, session_id="verified", amount=30, transaction_id="payment",
            timestamp="2025-01-14T10:00:00+02:00",
        )
        with app.state.store.connect(write=True) as db:
            db.execute("""
                CREATE TRIGGER test_failed_audit BEFORE INSERT ON events
                BEGIN SELECT RAISE(ABORT, 'Injected audit failure'); END
            """)
        assert client.post("/score", json=payload).status_code == 500
        assert client.get(f"/wallets/{user}", headers=token).json()["balance"] == 50
        assert client.get("/events").json() == []

        with app.state.store.connect(write=True) as db:
            db.execute("DROP TRIGGER test_failed_audit")
        retried = client.post("/score", json=payload).json()
        assert retried["payment_status"] == "APPROVED"
        assert retried["wallet_balance"] == 20
