from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
import random
from types import SimpleNamespace

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
from pydantic import ValidationError
import pytest

from app.main import app
from app.schemas import CustomerPayment
from src.features import AUTH_FEATURE_ORDER
from src.model_evaluation import RuleSignals, choose_threshold
from src.research_data import chronological_cutoffs, replay, shift_cases
from src.risk_engine import MODEL_DIR, select_decision
from src.train import main as train


def transactions():
    return pd.DataFrame([
        {"transaction_id": f"LOCAL-{i}", "user_id": "SYNTHETIC", "timestamp": timestamp, "amount": amount,
         "country": "EG", "home_country": "EG", "channel": "CARD_PRESENT", "device_id": "DEV",
         "recipient_id": "", "recipient_country": "", "recipient_age_days": 365,
         "ip_address": "192.0.2.1", "session_verified": 1, "failed_auth_15m": 0, "recent_location_change": 0,
         "is_fraud": 0, "fraud_type": "NONE"} for i, (timestamp, amount) in enumerate([
             ("2025-01-01T10:00:00Z", 50), ("2025-01-01T10:01:00Z", 60),
             ("2025-01-01T10:01:00Z", 900), ("2025-01-01T10:04:00Z", 5),
             ("2025-01-01T11:00:00Z", 75), ("2025-01-01T12:00:00Z", 25),
         ])
    ])


def test_replay_removes_label_encoded_telemetry_and_future_rows():
    original = transactions()
    changed = original.assign(is_fraud=1, fraud_type="SYNTHETIC-FLIP", session_verified=0,
                              failed_auth_15m=7, recent_location_change=1, ip_address="203.0.113.1")
    available = [*AUTH_FEATURE_ORDER, "session_verified"]
    full = replay(original)[available]
    assert_frame_equal(full, replay(changed)[available])
    assert_frame_equal(full.iloc[:4], replay(original.iloc[:4])[available])
    assert "is_fraud" not in AUTH_FEATURE_ORDER and "merchant_id" not in AUTH_FEATURE_ORDER


def test_same_timestamp_has_no_within_bucket_lookahead():
    rows = replay(transactions())
    assert rows.loc[1:2, "txns_last_10min"].to_list() == [1, 1]
    cutoff, = chronological_cutoffs(rows, (.33,))
    assert rows.loc[rows.timestamp.lt(cutoff)].transaction_id.to_list() == ["LOCAL-0"]


def test_offline_actions_match_live_policy_and_tuning_budget():
    frame = shift_cases()
    signals = RuleSignals.from_frame(frame[[*AUTH_FEATURE_ORDER, "session_verified"]])
    scores = np.linspace(0, 1, len(frame))
    choice = choose_threshold(frame, scores, signals)
    blocked, held = signals.actions(scores, choice["value"])
    expected = [select_decision(score, choice["value"], row, [])
                for score, row in zip(scores, frame.to_dict("records"))]
    assert np.array_equal(blocked, np.array(expected) == "BLOCK")
    assert np.array_equal(held, np.array(expected) == "FLAG")
    assert choice["budget_met"] and choice["validation_fpr"] <= .005


def test_legacy_training_cannot_write_serving_bundle(tmp_path):
    args = SimpleNamespace(model_dir=MODEL_DIR, features_out=tmp_path / "new.parquet",
                           transactions=tmp_path / "nonexistent.csv")
    with pytest.raises(ValueError, match="bundled reference"):
        train(args)
    assert not Path(args.features_out).exists()


def test_generated_payment_cent_amounts_are_exact_or_rejected():
    rng = random.Random(534)
    body = dict(transaction_id="MONEY", session_id="VERIFIED", channel="CARD_PRESENT", recipient_id="PAYEE")
    for _ in range(60):
        cents = rng.randint(1, 10**12 - 1)
        amount = Decimal(cents).scaleb(-2)
        accepted = CustomerPayment(**body, amount=str(amount))
        assert accepted.amount * 100 == cents
        with pytest.raises(ValidationError):
            CustomerPayment(**body, amount=str(amount + Decimal(".001")))
    for amount in ("Infinity", "NaN", "0", "-1", "10000000000.00"):
        with pytest.raises(ValidationError):
            CustomerPayment(**body, amount=amount)


def test_concurrent_session_registration_and_revocation_history(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / "session.db"))
    monkeypatch.setenv("FRAUD_API_KEY", "fixture-gateway")
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", "fixture-analyst")
    headers = {"X-API-Key": "fixture-gateway"}
    permission = {"X-Analyst-Key": "fixture-analyst"}
    session = {"session_id": "SESSION", "device_id": "PHONE", "country": "EG", "ip_address": "192.0.2.1",
               "verified": True}
    with TestClient(app, headers=headers) as http:
        for user in ("OWNER", "OTHER"):
            assert http.post("/wallets", json={"user_id": user, "opening_balance": 5,
                                             "timezone": "UTC", "home_country": "EG"}).status_code == 201
        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(lambda _: http.post("/wallets/OWNER/logins", json=session).status_code, range(4)))
        assert sorted(statuses) == [201, 409, 409, 409]
        route = "/analyst/wallets/OWNER/sessions/SESSION/revoke"
        assert http.post(route, headers=permission, json={"reason": "Synthetic session review"}).status_code == 200
        assert http.post("/wallets/OWNER/logins", json=session).status_code == 409
        assert http.post("/wallets/OTHER/logins", json=session).status_code == 201
        for user, state in (("OWNER", "REVOKED"), ("OTHER", "ACTIVE")):
            profile = http.get(f"/analyst/wallets/{user}", headers=permission).json()
            assert profile["sessions"][0]["status"] == state
