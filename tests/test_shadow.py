from datetime import datetime, timedelta, timezone
import json
import shutil

from fastapi.testclient import TestClient
import pytest

from app.main import app
from src.model_artifacts import FILES, MANIFEST
from src.risk_engine import MODEL_DIR

GATEWAY = {"X-API-Key": "shadow-test-gateway"}
HOME = {"device_id": "PHONE", "country": "EG", "ip_address": "192.0.2.10"}
T0 = datetime(2025, 4, 1, 9, tzinfo=timezone.utc)


def shadow_bundle(tmp_path, name="shadow-bundle"):
    directory = tmp_path / name
    directory.mkdir()
    for name in (*FILES, MANIFEST):
        shutil.copy(MODEL_DIR / name, directory / name)
    (directory / "phase6_guard.json").write_text(json.dumps({"threshold": .66, "specialist_threshold": None}))
    return directory


def run(monkeypatch, tmp_path, label, shadow_dir=None):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / f"{label}.db"))
    monkeypatch.setenv("FRAUD_API_KEY", GATEWAY["X-API-Key"])
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", "shadow-test-analyst")
    if shadow_dir:
        monkeypatch.setenv("FRAUD_SHADOW_GUARD_DIR", str(shadow_dir))
    else:
        monkeypatch.delenv("FRAUD_SHADOW_GUARD_DIR", raising=False)
    responses = []
    with TestClient(app, headers=GATEWAY) as http:
        assert http.post("/wallets", json={"user_id": "SHADOW", "opening_balance": 900, "home_country": "EG",
                                           "timezone": "Africa/Cairo"}).status_code == 201
        assert http.post("/wallets/SHADOW/logins", json={**HOME, "session_id": "S", "verified": True,
                                                         "timestamp": T0.isoformat()}).status_code == 201
        payments = [(T0 + timedelta(days=d, hours=1), 60 + d, "CARD_PRESENT", "M-CAFE", None) for d in range(5)]
        burst = T0 + timedelta(days=6)
        payments += [(burst + timedelta(seconds=40 * i), 4, "CARD_PRESENT", f"M-RANDOM-{i}", None) for i in range(3)]
        payments += [(burst + timedelta(minutes=3), 70, "UPI_WALLET", "WALLET", "NEW-PAYEE")]
        for i, (ts, amount, channel, merchant, recipient) in enumerate(payments):
            body = {**HOME, "user_id": "SHADOW", "transaction_id": f"S-{i}", "session_id": "S", "amount": amount,
                    "timestamp": ts.isoformat(), "channel": channel, "merchant_id": merchant}
            if recipient:
                body["recipient_id"] = recipient
            reply = http.post("/score", json=body)
            assert reply.status_code == 200
            # Alert IDs are random per run; everything else must match exactly.
            responses.append({k: v for k, v in reply.json().items() if k not in ("latency_ms", "notification_id")})
        records = list(app.state.shadow.records) if app.state.shadow else None
    return responses, records


def test_shadow_mode_never_changes_decisions_and_logs_only_audit_fields(monkeypatch, tmp_path):
    baseline, none = run(monkeypatch, tmp_path, "off")
    shadowed, records = run(monkeypatch, tmp_path, "on", shadow_bundle(tmp_path))
    assert none is None and shadowed == baseline
    assert len(records) == len(baseline)
    allowed = {"model_version", "guard_version", "action", "rules", "risk_score", "fraud_probability", "threshold",
               "serving_action", "latency_ms", "specialist_probability"}
    assert all(set(r) <= allowed for r in records)
    assert records[-1]["action"] == "BLOCK" and records[-1]["rules"] == ["S1_unknown_probes_then_new_payee"]


def test_invalid_shadow_bundle_or_shadow_failure_does_not_affect_serving(monkeypatch, tmp_path):
    broken = shadow_bundle(tmp_path)
    (broken / "xgb_model.joblib").write_bytes(b"tampered")
    responses, records = run(monkeypatch, tmp_path, "broken", broken)
    assert records is None and len(responses) == 9

    def fail(*args, **kwargs):
        raise RuntimeError("shadow fault")

    monkeypatch.setattr("app.shadow.ShadowGuard.submit", fail)
    failing, _ = run(monkeypatch, tmp_path, "failing", shadow_bundle(tmp_path, "healthy"))
    baseline, _ = run(monkeypatch, tmp_path, "baseline")
    assert failing == baseline


def phase7_bundle(tmp_path, name="phase7-bundle"):
    import joblib
    import numpy as np
    from hashlib import sha256
    from xgboost import XGBClassifier
    from src.features import AUTH_FEATURE_ORDER
    from src.phase7.sequence import SEQUENCE_FEATURES_V3

    directory = shadow_bundle(tmp_path, name)
    (directory / "phase6_guard.json").unlink()
    order = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V3]
    rng = np.random.default_rng(0)
    model = XGBClassifier(n_estimators=5, max_depth=2).fit(rng.random((200, len(order))), rng.integers(0, 2, 200))
    joblib.dump({"xgb": model, "probability": {"slope": 1.0, "intercept": 0.0}, "order": order},
                directory / "phase7_specialist.joblib")
    digest = sha256((directory / "phase7_specialist.joblib").read_bytes()).hexdigest()
    (directory / "phase7_guard.json").write_text(json.dumps({
        "guard_version": 7, "threshold": .8, "specialist_threshold": .8, "review_floor": .05,
        "specialist_sha256": digest, "specialist_feature_order": order}))
    return directory


def test_phase7_shadow_is_isolated_measured_and_summarised_for_analysts_only(monkeypatch, tmp_path):
    baseline, _ = run(monkeypatch, tmp_path, "p7-off")
    shadowed, records = run(monkeypatch, tmp_path, "p7-on", phase7_bundle(tmp_path))
    assert shadowed == baseline and len(records) == len(baseline)
    assert all(r["guard_version"] == 7 and r["serving_action"] in {"ALLOW", "REVIEW", "BLOCK"} and r["latency_ms"] >= 0
               for r in records)
    assert {"amount", "user_id", "transaction_id"}.isdisjoint(set().union(*records))
    with TestClient(app, headers=GATEWAY) as http:
        assert http.get("/analyst/shadow/summary").status_code in (401, 403)
        summary = http.get("/analyst/shadow/summary", headers={"X-Analyst-Key": "shadow-test-analyst"}).json()
    assert summary["enabled"] is False or summary["decisions"] == 0  # a new app lifespan starts empty
    from app import shadow as module
    guard = module.ShadowGuard(phase7_bundle(tmp_path, "direct"), max_wallets=2)
    for record in records:
        guard.disagreement[(record["serving_action"], record["action"])] += 1
    totals = guard.summary()
    assert totals["decisions"] == len(records) and 0 <= totals["agreement_rate"] <= 1


def test_shadow_wallet_state_is_bounded_and_disabled_mode_is_cheap(tmp_path):
    from time import perf_counter
    from types import SimpleNamespace
    from app import shadow as module

    guard = module.ShadowGuard(phase7_bundle(tmp_path), max_wallets=2)
    for user in ("A", "B", "C", "A"):
        guard._state(user)
    assert len(guard.states) == 2 and guard.evictions == 2
    disabled = SimpleNamespace(shadow=None)
    begin = perf_counter()
    for _ in range(20000):
        module.observe(disabled, None, None, None, learn=False)
    assert (perf_counter() - begin) / 20000 < 5e-6
    assert module.summary(disabled) == {"enabled": False}


def test_shadow_queue_is_bounded_and_failures_inside_the_worker_are_counted(tmp_path):
    from types import SimpleNamespace
    from app import shadow as module

    guard = module.ShadowGuard(phase7_bundle(tmp_path), queue_size=1)
    guard.slots.acquire()                       # simulate a full queue
    assert guard.submit(None, None, {}, learn=False, serving_action="ALLOW") is None and guard.dropped == 1
    guard.slots.release()
    guard.submit(SimpleNamespace(user_id="X"), None, {}, learn=False, serving_action="ALLOW").result()
    assert guard.failures == 1 and guard.summary()["dropped"] == 1
    guard.close()
