from dataclasses import asdict

from fastapi.testclient import TestClient
import pytest

from app.main import app
from src.fraud_detection.serving_policy import BURST_REASON, apply_safeguards, identity
from src.risk_engine import RiskResult


def result(decision="ALLOW"):
    return RiskResult(.12, decision, .03, .1, .5, 1., False, ["existing reason"])


def features(**changes):
    return {"amount": 1.5, "txns_last_10min": 5, "time_since_prev_txn_min": 1 / 60, **changes}


def test_velocity_hold_preserves_model_scores_and_original_result():
    original = result()
    held = apply_safeguards(original, features(), "CARD_NOT_PRESENT")
    assert held.decision == "FLAG" and held.reasons == [BURST_REASON, "existing reason"]
    assert {k: v for k, v in asdict(held).items() if k not in ("decision", "reasons")} == {
        k: v for k, v in asdict(original).items() if k not in ("decision", "reasons")}
    assert original.decision == "ALLOW" and original.reasons == ["existing reason"]


@pytest.mark.parametrize("changes,channel", [
    ({"amount": 8.01}, "CARD_NOT_PRESENT"), ({"amount": 0}, "CARD_NOT_PRESENT"),
    ({"txns_last_10min": 4}, "CARD_NOT_PRESENT"),
    ({"time_since_prev_txn_min": .5}, "CARD_NOT_PRESENT"),
    ({}, "CARD_PRESENT"), ({}, "WIRE_TRANSFER"), ({}, None),
])
def test_ordinary_payments_do_not_gain_a_velocity_hold(changes, channel):
    original = result()
    assert apply_safeguards(original, features(**changes), channel) is original


@pytest.mark.parametrize("decision", ["FLAG", "BLOCK"])
def test_safeguard_never_downgrades_or_relabels_existing_decisions(decision):
    original = result(decision)
    assert apply_safeguards(original, features(), "CARD_NOT_PRESENT") is original


@pytest.mark.parametrize("fast", ["0", "1"])
def test_api_holds_burst_without_debit_or_session_freeze(tmp_path, monkeypatch, fast):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / "wallet.db"))
    monkeypatch.setenv("FRAUD_API_KEY", "test-serving-policy-key")
    monkeypatch.setenv("FRAUD_FAST_INFERENCE", fast)
    with TestClient(app, headers={"X-API-Key": "test-serving-policy-key"}) as client:
        assert client.post("/wallets", json={"user_id": "BURST", "opening_balance": 100,
            "home_country": "EG", "timezone": "Africa/Cairo"}).status_code == 201
        assert client.post("/wallets/BURST/logins", json={"session_id": "s", "device_id": "d",
            "country": "EG", "ip_address": "192.0.2.10", "verified": True,
            "timestamp": "2025-01-14T10:00:00Z"}).status_code == 201
        for i in range(6):
            response = client.post("/score", json={"user_id": "BURST", "amount": 1.5,
                "channel": "CARD_NOT_PRESENT", "country": "EG", "device_id": "d", "session_id": "s",
                "merchant_id": f"M{i}", "transaction_id": f"T{i}", "timestamp": f"2025-01-14T11:00:{i:02d}Z"})
            assert response.status_code == 200
            if i == 4:
                before = response.json()["wallet_balance"]
        body = response.json()
        assert body["payment_status"] in ("HELD", "DECLINED")
        assert body["wallet_balance"] == before
        if body["decision"] == "FLAG":
            assert not body["session_frozen"]
        assert app.state.decision_system_identity.startswith("dsi-")


def test_effective_identity_includes_operational_guard_and_wiring():
    from src.risk_engine import MODEL_DIR
    dsi, document = identity(MODEL_DIR)
    assert dsi != document["model_dsi"]
    assert set(document["sources"]) == {"app/main.py", "app/lab.py", "src/fraud_detection/serving_policy.py"}
