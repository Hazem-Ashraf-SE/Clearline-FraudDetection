import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from threading import Event
import shutil

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.main import app
from app.migrations import SCHEMA_VERSION, VERSION_1
from app.security import LimitRequestBody
from app.schemas import SyntheticPayment
from app.storage import GatewayStore
from src.model_artifacts import FILES, MANIFEST
from streaming.omar_demo import OmarRun, OVERSEAS, STEPS, run_scenario
from streaming.lab import replay

GATEWAY = {"X-API-Key": "platform-test-gateway"}
ANALYST = {"X-Analyst-Key": "platform-test-analyst"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / "isolated.db"))
    monkeypatch.setenv("FRAUD_API_KEY", GATEWAY["X-API-Key"])
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", ANALYST["X-Analyst-Key"])


@pytest.fixture
def client():
    with TestClient(app, headers=GATEWAY) as http:
        yield http


def register(http, user="OWNER", funds=50):
    made = http.post("/wallets", json={
        "user_id": user, "opening_balance": funds, "home_country": "EG", "timezone": "Africa/Cairo",
    })
    made.raise_for_status()
    login = http.post(f"/wallets/{user}/logins", json={
        "session_id": "verified-session", "verified": True, "device_id": "synthetic-device",
        "country": "EG", "ip_address": "192.0.2.10", "timestamp": "2025-01-14T10:00:00Z",
    })
    login.raise_for_status()
    return {"X-Wallet-Token": made.json()["wallet_token"]}


def payment(**kwargs):
    return {
        "amount": 30, "session_id": "verified-session", "channel": "CARD_PRESENT",
        "recipient_id": "DEMO-SHOP", "recipient_country": "EG", "transaction_id": "owner-payment",
        **kwargs,
    }


def test_customer_payment_and_duplicate_debit(client, monkeypatch):
    current = datetime(2025, 1, 15, 10, tzinfo=timezone.utc)

    class DemoClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current.astimezone(tz)

    monkeypatch.setattr("app.main.datetime", DemoClock)
    owner = register(client)
    route = "/wallets/OWNER/payments"
    with ThreadPoolExecutor(max_workers=4) as pool:
        replays = list(pool.map(lambda _: client.post(route, headers=owner, json=payment()), range(4)))
    assert all(response.status_code == 200 for response in replays)
    assert all(response.json() == replays[0].json() for response in replays)
    result = replays[0].json()
    assert result["payment_status"] == "APPROVED" and result["wallet_balance"] == 20
    assert "ml_supervised_score" not in result
    assert client.post(route, headers=owner, json=payment(amount=31)).status_code == 409
    current += timedelta(hours=2)
    insufficient = client.post(route, headers=owner, json=payment(transaction_id="second")).json()
    assert insufficient["payment_status"] == "INSUFFICIENT_FUNDS"
    activity = client.get("/wallets/OWNER/activity", headers=owner).json()
    assert activity["totals"] == {"incoming": 50, "outgoing": 30, "pending": 0, "pending_count": 0}
    assert activity["transactions"][0]["beneficiary"] == "DEMO-SHOP"
    assert [row["status"] for row in activity["transactions"]] == ["INSUFFICIENT_FUNDS", "APPROVED"]


def test_owner_cannot_attest_or_cross_wallet_and_revoked_payment_stops(client):
    owner, other = register(client), register(client, "OTHER")
    path = "/wallets/OWNER"
    assert client.post(path + "/payments", headers=other, json=payment()).status_code == 401
    assert client.get(path + "/activity", headers=other).status_code == 401
    assert client.post(path + "/notifications/synthetic/verify", headers=other,
                       json={"was_this_you": False}).status_code == 401
    assert client.post(path + "/payments", headers=owner, json=payment(verified=True)).status_code == 422
    assert client.post(path + "/payments", headers=owner, json=payment(amount=0)).status_code == 422
    assert client.post(path + "/payments", headers={}, json=payment()).status_code == 401
    assert client.get("/events", headers=owner).status_code == 401
    revoke = "/analyst/wallets/OWNER/sessions/verified-session/revoke"
    assert client.post(revoke, headers=owner, json={"reason": "test"}).status_code == 401
    assert client.post(revoke, headers=ANALYST, json={"reason": "test"}).status_code == 200
    result = client.post(path + "/payments", headers=owner, json=payment()).json()
    assert result["payment_status"] == "DECLINED" and result["wallet_balance"] == 50


def test_gateway_requires_stable_reference_before_enrolled_debit(client):
    owner = register(client)
    body = {
        "user_id": "OWNER", "session_id": "verified-session", "amount": 30, "channel": "CARD_PRESENT",
        "country": "EG", "device_id": "synthetic-device", "merchant_id": "synthetic",
    }
    assert client.post("/score", json=body).status_code == 422
    assert client.post("/score", headers={"X-API-Key": "", **ANALYST}, json=body).status_code == 401
    assert client.get("/wallets/OWNER", headers=owner).json()["balance"] == 50
    assert client.get("/events", headers=ANALYST).json() == []


def test_held_database_lock_returns_retry_and_preserves_payment(client, monkeypatch):
    owner = register(client)
    body = {
        "user_id": "OWNER", "transaction_id": "lock-retry", "session_id": "verified-session",
        "amount": 30, "channel": "CARD_PRESENT", "country": "EG", "device_id": "synthetic-device",
        "merchant_id": "synthetic", "timestamp": "2025-01-15T10:00:00Z",
    }
    with app.state.store.connect(write=True), monkeypatch.context() as busy:
        busy.setattr(app.state.store, "connect", partial(app.state.store.connect, timeout=.05))
        response = client.post("/score", json=body)
        assert response.status_code == 503 and response.headers["Retry-After"] == "2"
        assert client.get("/wallets/OWNER", headers=owner).json()["balance"] == 50
        assert client.get("/events", headers=ANALYST).json() == []
    assert client.post("/score", json=body).json()["payment_status"] == "APPROVED"
    assert client.get("/wallets/OWNER", headers=owner).json()["balance"] == 20


def test_interrupted_demo_does_not_change_previous_wallets(client):
    earlier = run_scenario(client)
    abandoned = OmarRun()
    for index in range(4):
        abandoned.step(index, client)
    later = run_scenario(client)
    assert len({earlier["user_id"], abandoned.user_id, later["user_id"]}) == 3
    assert later["coffee"]["wallet_balance"] == earlier["coffee"]["wallet_balance"] == 1897
    assert client.get(f"/wallets/{earlier['user_id']}", headers={
        "X-Wallet-Token": earlier["wallet_token"],
    }).json()["balance"] == 1897
    assert client.get(abandoned.path, headers=abandoned.owner).json()["balance"] == 1900


def test_manifest_failure_precedes_deserialization(tmp_path, monkeypatch):
    alternate = tmp_path / "bundle"
    alternate.mkdir()
    original = Path(__file__).resolve().parents[1] / "models"
    for name in (*FILES, MANIFEST):
        shutil.copy2(original / name, alternate / name)
    policy = alternate / "decision_policy.json"
    policy.write_bytes(policy.read_bytes() + b" ")
    monkeypatch.setenv("FRAUD_MODEL_DIR", str(alternate))

    def unexpected(*args, **kwargs):
        pytest.fail("The failed integrity check must precede deserialization")

    monkeypatch.setattr("app.main.joblib.load", unexpected)
    with TestClient(app, headers=GATEWAY) as http:
        assert http.get("/health").status_code == 503
        owner = register(http)
        assert http.post("/wallets/OWNER/payments", headers=owner, json=payment()).status_code == 503
        assert http.get("/wallets/OWNER", headers=owner).json()["balance"] == 50


def test_demo_access_is_bounded_by_peer_and_role_settings(monkeypatch):
    monkeypatch.delenv("FRAUD_API_KEY")
    monkeypatch.setenv("FRAUD_LOCAL_DEMO", "1")
    with TestClient(app, client=("127.0.0.1", 53000)) as http:
        assert http.get("/events").status_code == 401
        assert http.get("/events", headers=ANALYST).status_code == 200
    monkeypatch.delenv("FRAUD_ANALYST_API_KEY")
    with TestClient(app, client=("203.0.113.7", 53000)) as http:
        assert http.get("/events").status_code == 401
    with TestClient(app, client=("172.20.0.1", 53000)) as http:
        assert http.get("/events").status_code == 200


def test_request_body_deadline():
    output = []

    async def handler(*args):
        pytest.fail("A timed-out request reached the handler")

    async def receive():
        await asyncio.sleep(.02)
        return {"type": "http.request", "body": b"{}"}

    async def send(message):
        output.append(message)

    middleware = LimitRequestBody(handler, deadline=.001)
    asyncio.run(middleware({"type": "http", "method": "POST"}, receive, send))
    assert output[0]["status"] == 408


def test_analyst_monitor_filters_and_case_workflow_preserve_ledger(client):
    demo = run_scenario(client)
    user = demo["user_id"]
    path = "/analyst/monitor"
    assert client.get(path).status_code == 401
    page = client.get(path, headers=ANALYST, params={"wallet_id": user, "limit": 2}).json()
    assert page["summary"]["total"] == 9 and page["summary"]["frozen_sessions"] == 1
    assert len(page["transactions"]) == 2 and page["summary"]["open_cases"] == 2
    assert sum(row["alerts"] for row in page["alert_trend"]) == 1
    second = client.get(path, headers=ANALYST, params={"wallet_id": user, "limit": 2, "page": 2}).json()
    assert {row["id"] for row in page["transactions"]}.isdisjoint(row["id"] for row in second["transactions"])
    filters = {"wallet_id": user, "decision": "BLOCK", "search": "overseas", "min_amount": 1200, "max_amount": 1200,
               "from_time": "2025-01-14T00:17:00Z", "to_time": "2025-01-14T00:19:00Z", "risk_level": "HIGH",
               "case_status": "OPEN"}
    result = client.get(path, headers=ANALYST, params=filters)
    assert result.status_code == 200, result.text
    [row] = result.json()["transactions"]
    detail = client.get(f"/analyst/events/{row['id']}", headers=ANALYST).json()
    assert detail["seconds_after_login"] == 180 and detail["previous_review_or_block_15m"] == 1
    assert row["recipient_id"] == "NEW-PAYEE" and row["ip_prefix"] == "198.51.100.0/24"
    for state in ("AWAITING_CUSTOMER", "CONFIRMED_SUSPICIOUS", "RESOLVED", "FALSE_POSITIVE"):
        updated = client.put(f"/analyst/investigations/{row['id']}", headers=ANALYST,
                             json={"status": state, "note": "Synthetic investigation"})
        assert updated.status_code == 200 and updated.json()["status"] == state
    after = client.get(f"/analyst/events/{row['id']}", headers=ANALYST).json()
    assert after["transaction"]["payment_status"] == "DECLINED" and after["transaction"]["wallet_balance"] == 1900
    assert sum(item["kind"] == "investigation_updated" for item in after["audit_timeline"]) == 4
    assert client.get(path, headers=ANALYST, params={"min_amount": 10, "max_amount": 2}).status_code == 422


def lab_request(**changes):
    return {
        "amount": 1200, "channel": "WIRE_TRANSFER", "recipient_id": "NEW-LAB-RECIPIENT",
        "recipient_country": "GB", "local_at": "2025-01-14T02:18:00+02:00", "country": "GB",
        "new_device": True, "ip_address": "198.51.100.25", "existing_beneficiary": False, "prior_attempts": 1,
        **changes,
    }


def test_synthetic_replays_are_isolated_and_issue_real_events(client):
    settings = SyntheticPayment.model_validate(lab_request())
    first = replay(client, settings)
    second = replay(client, settings)
    assert first["user_id"] != second["user_id"]
    for result in (first, second):
        assert result["result"]["payment_status"] == "DECLINED"
        assert result["result"]["session_frozen"] and result["before"] == result["after"]
        assert result["alert"]["id"] == result["result"]["notification_id"]
        rows = client.get("/events", headers=ANALYST, params={"user_id": result["user_id"]}).json()
        assert len(rows) == 7 and rows[0]["fraud_risk_score"] == result["result"]["fraud_risk_score"]
    assert client.get(f"/wallets/{first['user_id']}", headers={"X-Wallet-Token": second["wallet_token"]}).status_code == 401


def test_authorized_what_if_and_explicit_model_selection_without_db_changes(client, monkeypatch):
    wallet = register(client)
    alternate = str(Path(__file__).resolve().parents[1] / "models")
    monkeypatch.setenv("FRAUD_LAB_FULL_MODEL_DIR", alternate)
    monkeypatch.setenv("FRAUD_LAB_CI_MODEL_DIR", alternate)
    payload = {"models": ["reference", "full", "ci"], "original": lab_request(), "modified": lab_request(
        amount=20, country="EG", recipient_country="EG", ip_address="192.0.2.10", new_device=False,
        existing_beneficiary=True, prior_attempts=0, local_at="2025-01-14T10:00:00+02:00",
    )}
    assert client.post("/analyst/lab/what-if", headers=wallet, json=payload).status_code == 401
    response = client.post("/analyst/lab/what-if", headers=ANALYST, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "synthetic_counterfactual"
    assert [row["model"] for row in response.json()["results"]] == payload["models"]
    for row in response.json()["results"]:
        assert len(row["version"]) == 12
        assert row["modified"]["fraud_risk_score"] < row["original"]["fraud_risk_score"]
        assert row["original"]["positive_factors"] and row["modified"]["negative_factors"]
    models = client.get("/analyst/lab/models", headers=ANALYST).json()
    assert all(sum(row["evaluation"][k] for k in ("tp", "tn", "fp", "fn")) ==
               row["evaluation"]["holdout_rows"] for row in models)
    assert client.get("/events", headers=ANALYST).json() == []
    assert client.get("/wallets/OWNER", headers=wallet).json()["balance"] == 50
    payload["original"]["ip_address"] = "127.0.0.1"
    assert client.post("/analyst/lab/what-if", headers=ANALYST, json=payload).status_code == 422


def test_missing_candidate_reports_unavailable_without_changing_serving_model(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_LAB_FULL_MODEL_DIR", str(tmp_path / "unavailable"))
    report = client.get("/analyst/lab/models", headers=ANALYST).json()
    assert report[0]["ready"] and report[1] == {"name": "full", "ready": False}
    response = client.post("/analyst/lab/what-if", headers=ANALYST,
                           json={"models": ["full"], "original": lab_request()})
    assert response.status_code == 503
    assert client.get("/health").json()["model_loaded"]


def test_guided_omar_pauses_and_reports_before_the_coffee(client):
    class Analyst:
        def request(self, method, path, **kwargs):
            return client.request(method, path, headers=ANALYST, **kwargs)

    run = OmarRun()
    for index in range(8):
        run.step(index, client, Analyst())
    assert len(run.timeline) == len(STEPS) - 1
    assert run.results["probe"]["payment_status"] == "HELD"
    assert run.results["transfer"]["payment_status"] == "DECLINED"
    assert run.results["transfer"]["wallet_balance"] == 1900
    assert run.results["case"]["was_this_you"] == 0
    assert client.get(run.path, headers=run.owner).json()["balance"] == 1900
    run.step(8, client, Analyst())
    assert run.results["coffee"]["payment_status"] == "APPROVED"
    assert client.get(run.path, headers=run.owner).json()["balance"] == 1897


def test_validation_errors_do_not_echo_accidental_secrets(client):
    response = client.post("/score", json={"unexpected": "synthetic-secret-value"})
    assert response.status_code == 422
    assert "synthetic-secret-value" not in response.text
    assert all(set(item) == {"loc", "msg", "type"} for item in response.json()["detail"])
    owner = register(client)
    unknown_field = "synthetic-extra-field"
    invalid_payment = client.post("/wallets/OWNER/payments", headers=owner,
                                  json=payment(**{unknown_field: "synthetic-marker"}))
    assert invalid_payment.status_code == 422
    assert unknown_field not in invalid_payment.text
    malformed = client.post("/score", content="{", headers={"Content-Type": "application/json"})
    assert malformed.status_code == 422
    assert client.post("/wallets/OWNER/payments", headers=owner, json=payment(amount=-1)).status_code == 422
    assert client.post("/score", json={"amount": ["invalid"]}).status_code == 422
    assert client.get("/wallets/OWNER", headers=owner).json()["balance"] == 50


def test_api_security_headers_cover_success_and_rejections(client):
    owner = register(client)
    responses = (
        client.get("/docs"),
        client.get("/wallets/OWNER", headers=owner),
        client.get("/wallets/OWNER", headers={"X-Wallet-Token": "invalid"}),
        client.post("/score", content=b"x" * 16385),
        client.get("/analyst/monitor", headers={**ANALYST, "Origin": "https://example.invalid"}),
    )
    assert [result.status_code for result in responses] == [200, 200, 401, 413, 200]
    for result in responses:
        assert result.headers["Cache-Control"] == "no-store"
        assert result.headers["X-Content-Type-Options"] == "nosniff"
        assert result.headers["X-Frame-Options"] == "DENY"
        assert result.headers["Referrer-Policy"] == "no-referrer"
        assert "Access-Control-Allow-Origin" not in result.headers


def test_analyst_event_ids_fit_the_database_key(client):
    out_of_range = 2**63
    assert client.get(f"/analyst/events/{out_of_range}", headers=ANALYST).status_code == 422
    assert client.put(f"/analyst/investigations/{out_of_range}", headers=ANALYST,
                      json={"status": "RESOLVED", "note": "Synthetic note"}).status_code == 422
    assert client.get("/analyst/events/1", headers=ANALYST).status_code == 404


def test_documentation_uses_pinned_integrity_and_restrictive_script_policy(client):
    for route, expected_assets in (("/docs", 2), ("/redoc", 1), ("/docs/oauth2-redirect", 0)):
        response = client.get(route)
        assert response.status_code == 200
        policy = response.headers["Content-Security-Policy"]
        assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
        script_policy = next(rule for rule in policy.split("; ") if rule.startswith("script-src "))
        assert all(value.startswith(("'sha256-", "'sha384-")) for value in script_policy.split()[1:])
        assert response.text.count('integrity="sha384-') == expected_assets
        assert response.text.count('crossorigin="anonymous"') == expected_assets
    assert not set(client.get("/openapi.json").json()["paths"]) & {"/docs", "/redoc"}


def test_serialized_freeze_denies_concurrent_follow_up_and_ignores_supplied_score(client, monkeypatch):
    from app.main import model_details

    run = OmarRun()
    for index in range(4):
        run.step(index, client)
    entered, resume = Event(), Event()

    def hold_scoring(state, features, **options):
        if features["amount"] == 1200:
            entered.set()
            assert resume.wait(timeout=8)
        return model_details(state, features, **options)

    monkeypatch.setattr("app.main.model_details", hold_scoring)
    with ThreadPoolExecutor(max_workers=2) as pool:
        blocked = pool.submit(run.payment, client, "overseas-transfer", "overseas", 1200,
            "2025-01-14T02:18:00+02:00", OVERSEAS, channel="WIRE_TRANSFER", recipient_id="NEW-PAYEE",
            recipient_country="GB", recipient_age_days=1, decision="ALLOW", fraud_risk_score=0, decision_threshold=1)
        try:
            assert entered.wait(timeout=5)
            following = pool.submit(run.payment, client, "concurrent-follow-up", "overseas", 3,
                                    "2025-01-14T02:19:00+02:00", OVERSEAS)
        finally:
            resume.set()
        result, follow_up = blocked.result(timeout=10), following.result(timeout=10)
    assert result["session_frozen"] and result["decision"] == "BLOCK"
    assert follow_up["session_frozen"] and follow_up["fraud_risk_score"] is None
    assert result["wallet_balance"] == follow_up["wallet_balance"] == 1900


def test_existing_case_rows_survive_migration(tmp_path, monkeypatch):
    def migrate_to_legacy(db):
        for statement in VERSION_1.split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute("PRAGMA user_version = 1")

    with monkeypatch.context() as old:
        old.setattr("app.storage.migrate", migrate_to_legacy)
        legacy = GatewayStore(tmp_path / "isolated.db")
        with legacy.connect(write=True) as db:
            db.execute("INSERT INTO events VALUES (1,'LEGACY','old','2025-01-14T00:00:00.000000+00:00',99,"
                       "'CARD_PRESENT','EG','historic-digest','{}')")
            db.execute("INSERT INTO investigations VALUES (1,'RESOLVED','2025-01-14T00:01:00Z')")
    with TestClient(app):
        with app.state.store.connect() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
            assert tuple(db.execute("SELECT * FROM investigations").fetchone()) == (1, "RESOLVED", "2025-01-14T00:01:00Z")
            assert db.execute("SELECT fingerprint FROM events WHERE id=1").fetchone()[0] == "historic-digest"
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("component", ("supervised", "anomaly", "shap_bias", "feature"))
def test_non_finite_predictions_fail_closed(client, monkeypatch, component):
    owner = register(client)
    if component == "supervised":
        monkeypatch.setattr(app.state.xgb, "predict", lambda *args, **kwargs: np.array([np.nan]))
    elif component == "anomaly":
        monkeypatch.setattr(app.state.iso, "score_samples", lambda data: np.array([np.inf]))
    elif component == "shap_bias":
        predict = app.state.booster.predict

        def invalid_bias(*args, **kwargs):
            result = predict(*args, **kwargs).copy()
            if kwargs.get("pred_contribs"):
                result[0, -1] = np.inf
            return result

        monkeypatch.setattr(app.state.booster, "predict", invalid_bias)
    else:
        from src.features import UserState

        features = UserState.features
        monkeypatch.setattr(UserState, "features", lambda *args, **kwargs: {
            **features(*args, **kwargs), "amount": np.inf,
        })
    assert client.post("/wallets/OWNER/payments", headers=owner, json=payment()).status_code == 503
    assert client.get("/wallets/OWNER", headers=owner).json()["balance"] == 50
    assert client.get("/events", headers=ANALYST).json() == []
