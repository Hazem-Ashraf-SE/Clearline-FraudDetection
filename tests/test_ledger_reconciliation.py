"""Exact-cent reconciliation under whichever model bundle FRAUD_MODEL_DIR selects."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import random

from fastapi.testclient import TestClient

from app.main import app

GATEWAY = {"X-API-Key": "ledger-test-gateway"}
HOME = {"device_id": "LEDGER-PHONE", "country": "EG", "ip_address": "192.0.2.10"}


def test_random_payments_reconcile_to_the_cent_and_replays_never_double_debit(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / "ledger.db"))
    monkeypatch.setenv("FRAUD_API_KEY", GATEWAY["X-API-Key"])
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", "ledger-test-analyst")
    rng = random.Random(9047)
    opening = Decimal("750.00")
    start = datetime(2025, 3, 1, 8, tzinfo=timezone.utc)
    with TestClient(app, headers=GATEWAY) as http:
        enrolled = http.post("/wallets", json={"user_id": "LEDGER", "opening_balance": str(opening),
                                               "home_country": "EG", "timezone": "Africa/Cairo"})
        assert enrolled.status_code == 201
        token = {"X-Wallet-Token": enrolled.json()["wallet_token"]}
        assert http.post("/wallets/LEDGER/logins", json={**HOME, "session_id": "S", "verified": True,
                                                         "timestamp": start.isoformat()}).status_code == 201
        approved, statuses, at = Decimal("0"), {}, start
        for index in range(120):
            at += timedelta(minutes=rng.choice((1, 3, 45, 180, 720)))
            amount = Decimal(rng.choice((rng.randint(50, 900), rng.randint(900, 25000)))).scaleb(-2)
            body = {**HOME, "user_id": "LEDGER", "transaction_id": f"L-{index}", "session_id": "S",
                    "amount": str(amount), "timestamp": at.isoformat(), "channel": "CARD_PRESENT",
                    "merchant_id": "M-LEDGER"}
            first = http.post("/score", json=body)
            assert first.status_code == 200
            result = first.json()
            replayed = http.post("/score", json=body)
            assert replayed.status_code == 200 and replayed.json()["wallet_balance"] == result["wallet_balance"]
            statuses[result["payment_status"]] = statuses.get(result["payment_status"], 0) + 1
            if result["payment_status"] == "APPROVED":
                approved += amount
            assert Decimal(str(result["wallet_balance"])) == opening - approved
            assert Decimal(str(result["wallet_balance"])) >= 0
        balance = Decimal(str(http.get("/wallets/LEDGER", headers=token).json()["balance"]))
        assert balance == opening - approved
        assert statuses.get("APPROVED", 0) > 0
