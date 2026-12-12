from datetime import datetime, timedelta, timezone
import json
import queue
import shutil
from hashlib import sha256
from time import perf_counter
from types import SimpleNamespace

from fastapi.testclient import TestClient
import joblib
import numpy as np
import pytest

from src.features import AUTH_FEATURE_ORDER
from src.model_artifacts import FILES, MANIFEST
from src.phase6.sequence import SEQUENCE_FEATURES_V2
from src.phase8.events import build_event, pseudonym, validate
from src.phase8.governance import OutcomeRecord, label_status, promotion_verdict, psi, resolve
from src.phase8.graph import RelationshipGraph
from src.risk_engine import MODEL_DIR

KEY = b"k" * 32
T0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
INGEST, ANALYST = "ingest-key-0123456789", "analyst-key-0123456789"
FEATURES = {**{k: 0.0 for k in AUTH_FEATURE_ORDER}, "amount": 20.0, "amount_over_user_avg": .5, "user_avg_amount": 40.0,
            "time_since_prev_txn_min": 600.0, "hour": 12.0, "session_verified": 1.0}


def event(i, ts=None, **overrides):
    payload = build_event(KEY, user_id="WALLET-1", transaction_id=f"T{i}", ts=ts or T0 + timedelta(minutes=i), amount=20.0,
                          channel="CARD_PRESENT", device_id="PHONE", merchant_id="CAFE", recipient_id=None,
                          recipient_age_days=None, features=FEATURES, serving_action="ALLOW", learn=True)
    payload.update(overrides)
    return payload


def bundle(tmp_path):
    from xgboost import XGBClassifier
    directory = tmp_path / "phase8-bundle"
    directory.mkdir()
    for name in (*FILES, MANIFEST):
        shutil.copy(MODEL_DIR / name, directory / name)
    order = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V2]
    rng = np.random.default_rng(0)
    model = XGBClassifier(n_estimators=4, max_depth=2).fit(rng.random((100, len(order))), rng.integers(0, 2, 100))
    joblib.dump({"xgb": model, "probability": {"slope": 1.0, "intercept": 0.0}, "order": order},
                directory / "phase8_specialist.joblib")
    (directory / "phase8_guard.json").write_text(json.dumps({
        "threshold": .85, "specialist_threshold": .8, "review_floor": 0.0,
        "constants": {"CADENCE_2M": 3, "ALLOW_EXPOSURE": 0.0, "SPIKE_FEATURE": "seq_spikes_72h"},
        "specialist_sha256": sha256((directory / "phase8_specialist.joblib").read_bytes()).hexdigest()}))
    return directory


def test_event_contract_pseudonymises_identifiers_and_rejects_malformed_events():
    good = event(1)
    assert good["wallet"] == pseudonym(KEY, "WALLET-1") and "WALLET-1" not in json.dumps(good)
    required = [*AUTH_FEATURE_ORDER, "session_verified"]
    assert validate(good, required)[1] is None
    for change, reason in (({"schema_version": 2}, "schema_version"), ({"amount": -1}, "amount"),
                           ({"event_time": "2026-06-01T09:00:00"}, "event_time"), ({"channel": "CASH"}, "enum"),
                           ({"features": {**FEATURES, "amount_zscore": float("nan")}}, "features")):
        assert validate({**good, **change}, required)[1] == reason


def test_isolated_service_deduplicates_orders_events_and_protects_metrics(tmp_path):
    from src.phase8.shadow_service import create_app
    service = create_app(bundle(tmp_path), ingest_key=INGEST, analyst_key=ANALYST, queue_size=100)
    with TestClient(service) as http:
        assert http.post("/v1/events", json=[event(1)]).status_code == 401
        batch = [event(1), event(2), event(2), event(0, ts=T0 - timedelta(days=1)), {**event(3), "amount": "x"}]
        reply = http.post("/v1/events", json=batch, headers={"X-Shadow-Key": INGEST})
        assert reply.status_code == 202 and reply.json() == {"accepted": 3}
        service.state.drain()
        assert http.get("/v1/metrics").status_code == 401
        metrics = http.get("/v1/metrics", headers={"X-Analyst-Key": ANALYST}).json()
    assert metrics["duplicates"] == 1 and metrics["out_of_order"] == 1 and metrics["processed"] == 2
    assert metrics["invalid_malformed"] == 1 and "WALLET-1" not in json.dumps(metrics)
    records = list(service.state.scorer.records)
    assert {"amount", "wallet", "event_id"}.isdisjoint(set().union(*records))


def test_service_applies_backpressure_when_its_queue_is_full(tmp_path, monkeypatch):
    from src.phase8.shadow_service import create_app
    service = create_app(bundle(tmp_path), ingest_key=INGEST, analyst_key=ANALYST, queue_size=1)

    def full(item):
        raise queue.Full
    monkeypatch.setattr(service.state.queue, "put_nowait", full)
    with TestClient(service) as http:
        assert http.post("/v1/events", json=[event(9)], headers={"X-Shadow-Key": INGEST}).status_code == 429


def test_transport_never_blocks_and_counts_drops_when_the_service_is_down():
    from app.shadow_transport import Transport
    transport = Transport("http://127.0.0.1:9", "p" * 32, INGEST, queue_size=2, timeout=.05)
    txn = SimpleNamespace(user_id="W", amount=10, channel="CARD_PRESENT", device_id="D", merchant_id="M",
                          recipient_id=None, recipient_age_days=None)
    transport.stop.set()                          # keep items queued so the bound is observable
    transport.thread.join(timeout=1)
    begin = perf_counter()
    results = [transport.submit(txn, T0, f"T{i}", FEATURES, "ALLOW", True) for i in range(5)]
    assert (perf_counter() - begin) / 5 < .005
    assert results == [True, True, False, False, False] and transport.counters["dropped_queue_full"] == 3


def test_serving_responses_are_identical_with_the_transport_pointing_at_a_dead_service(monkeypatch, tmp_path):
    from tests.test_shadow import run
    baseline, _ = run(monkeypatch, tmp_path, "transport-off")
    monkeypatch.setenv("FRAUD_SHADOW_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("FRAUD_SHADOW_PSEUDONYM_KEY", "p" * 32)
    monkeypatch.setenv("FRAUD_SHADOW_INGEST_KEY", INGEST)
    shadowed, _ = run(monkeypatch, tmp_path, "transport-on")
    assert shadowed == baseline


def test_graph_prototype_is_causal_and_counts_cross_wallet_relationships():
    graph = RelationshipGraph()
    for i, wallet in enumerate(("A", "B", "C")):
        ts = T0 + timedelta(minutes=i)
        before = graph.features(ts, wallet, "SHARED-PHONE", "MULE")
        assert before["recipient_fan_in_24h"] == i and before["device_wallets_7d"] == i
        graph.record(ts, wallet, "SHARED-PHONE", "MULE")
    later = graph.features(T0 + timedelta(days=2), "D", None, "MULE")
    assert later["recipient_fan_in_24h"] == 0 and later["recipient_first_seen_age_h"] == pytest.approx(48, abs=.1)


def test_label_quality_controls_and_promotion_verdicts():
    now = T0 + timedelta(days=90)
    old, recent = T0, now - timedelta(days=5)
    assert label_status(OutcomeRecord(old, "chargeback", True, old + timedelta(days=30)), now) == "trusted"
    assert label_status(OutcomeRecord(recent, "chargeback", True, now), now) == "provisional"
    assert label_status(OutcomeRecord(old, "analyst_confirmed", True, old), now) == "provisional"
    assert label_status(OutcomeRecord(old, "analyst_confirmed", True, old, second_review=True), now) == "trusted"
    assert resolve([OutcomeRecord(old, "chargeback", True, old), OutcomeRecord(old, "customer_confirmed", False, old)],
                   now) == "conflict"
    rng = np.random.default_rng(1)
    assert psi(rng.normal(0, 1, 5000), rng.normal(0, 1, 5000)) < .1 < psi(rng.normal(0, 1, 5000), rng.normal(1, 1, 5000))
    gates = {g: True for g in ("security", "card_testing", "legitimate_payments", "customer_friction", "trusted_session",
                               "generalization", "governance", "infrastructure", "regulatory")}
    assert promotion_verdict(gates)[0] == "SHADOW_MODE"
    assert promotion_verdict({**gates, "security": False})[0] == "EXPERIMENTAL"
