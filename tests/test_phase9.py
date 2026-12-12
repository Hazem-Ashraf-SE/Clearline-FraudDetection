from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.features import AUTH_FEATURE_ORDER
from src.phase5.simulation import FINAL_RANGES
from src.phase7 import decision as g7
from src.phase8 import decision as g8
from src.phase8.events import build_event
from src.phase8.sequence import SEQUENCE_FEATURES_V4
from src.phase8.study import FEATURES, replay_v4
from src.phase9 import combined
from src.phase9.data_contract import Outcome, label_state, quality_report, ranked, validate_v2
from src.phase9.identity import identity
from src.phase9.simulation import DEV_KINDS, FINAL_ONLY_V9, simulate

ROOT = Path(__file__).resolve().parents[1]
P7 = ROOT / "models/research/phase7-20261119/candidate"
P8 = ROOT / "models/research/phase8-20261119/candidate"
research = pytest.mark.skipif(not (P7.exists() and P8.exists()), reason="research bundles are not distributed")
T0 = datetime(2026, 7, 1, 9, tzinfo=timezone.utc)
F = [*AUTH_FEATURE_ORDER, "session_verified"]


@pytest.mark.parametrize("components", list({"a": {}, "b": {"s8_variation": True}, "c": {
    "s8_variation": True, "s8b_corroborated": True, "disagreement_review": True}, "d": {"disagreement_review": True}}.values()))
def test_combined_guard_vectorized_matches_scalar(components):
    frame = replay_v4(simulate(80, 4, "PAR9", (*DEV_KINDS, *FINAL_ONLY_V9), ranges=FINAL_RANGES, start="2027-01-01"))
    rng = np.random.default_rng(1)
    risk, probability, specialist = (rng.random(len(frame)) for _ in range(3))
    g7.FANOUT_EXPOSURE = 1.0
    records = frame[FEATURES].to_dict("records")
    m8 = g8.Masks(frame, FEATURES, probability)
    m7 = g7.Masks(frame, [c for c in FEATURES if c not in ("seq_cnp_tiny_2m", "seq_spikes_7d")], probability)
    b8, r8 = m8.actions(risk, .85, specialist, .8, 0.0)
    b7, _ = m7.actions(risk, .85, specialist, .8, 0.0)
    s8, early = combined.masks(records)
    block, review = combined.combine(b8, r8, b7, s8, early, risk, ~np.isfinite(frame[FEATURES].to_numpy(float)).all(1),
                                     components)
    scalar = np.array([combined.decide({k: r[k] for k in F}, {k: r[k] for k in SEQUENCE_FEATURES_V4}, risk[i],
                                       probability[i], .85, specialist[i], .8, 0.0, components).action
                       for i, r in enumerate(records)])
    assert np.array_equal(block, scalar == "BLOCK") and np.array_equal(review, scalar == "REVIEW")
    if components.get("s8_variation") is None and not components:
        assert not (block & ~b8).any()                     # the bare variant is exactly Phase 8


def test_combined_components_never_downgrade_a_phase8_block():
    b8 = np.array([True, False, False])
    block, review = combined.combine(b8, np.array([False, True, False]), np.zeros(3, bool), np.zeros(3, bool),
                                     np.zeros(3, bool), np.zeros(3), np.zeros(3, bool), {"disagreement_review": True})
    assert block[0] and not review[0]


@research
def test_decision_system_identity_is_deterministic_and_tamper_evident(tmp_path):
    first, _ = identity(P8)
    assert first == identity(P8)[0] and first != identity(P7)[0]
    copy = tmp_path / "bundle"
    shutil.copytree(P8, copy)
    config = json.loads((copy / "phase8_guard.json").read_text())
    config["threshold"] = .9
    (copy / "phase8_guard.json").write_text(json.dumps(config))
    assert identity(copy)[0] != first
    assert identity(P8, dependencies={"xgboost": "0"})[0] != first


def test_point_in_time_labels_never_use_future_outcomes_or_assume_legitimate():
    event = T0
    outcomes = [Outcome("investigation_opened", T0 + timedelta(days=3)), Outcome("chargeback", T0 + timedelta(days=40))]
    assert label_state(event, "card", outcomes, T0 + timedelta(days=10)) == "pending_investigation"
    assert label_state(event, "card", outcomes, T0 + timedelta(days=50)) == "confirmed_fraud"
    assert label_state(event, "card", [], T0 + timedelta(days=30)) == "insufficiently_mature"
    assert label_state(event, "card", [], T0 + timedelta(days=200)) == "unresolved"
    assert label_state(event, "wallet_transfer", [Outcome("confirmed_fraud", T0), Outcome("dispute_won", T0)],
                       T0 + timedelta(days=90)) == "unresolved"


def test_data_contract_validation_quality_report_and_priorities():
    assert validate_v2({"merchant_category_code": "5411", "authorization_outcome": "DECLINED"}) == []
    assert validate_v2({"merchant_category_code": "54A1", "issuer_response_code": "!!", "account_tenure_days": -1}) == [
        "issuer_response_code", "merchant_category_code", "account_tenure_days"]
    report = quality_report([{"event_time": T0, "merchant_category_code": "5411"}, {"event_time": T0 - timedelta(minutes=1)}],
                            T0 + timedelta(seconds=1))
    assert report["availability"]["merchant_category_code"] == .5 and report["stale_share"] == .5
    assert ranked()[0] in ("issuer_response_code", "merchant_category_code", "authorization_outcome")


KEY = b"k" * 32
INGEST, ANALYST = "ingest-key-0123456789", "analyst-key-0123456789"
FEATS = {**{k: 0.0 for k in AUTH_FEATURE_ORDER}, "amount": 20.0, "amount_over_user_avg": .5, "user_avg_amount": 40.0,
         "time_since_prev_txn_min": 600.0, "hour": 12.0, "session_verified": 1.0}


def event(i, serving="ALLOW"):
    return build_event(KEY, user_id="W", transaction_id=f"T{i}", ts=T0 + timedelta(minutes=i), amount=20.0,
                       channel="CARD_PRESENT", device_id="D", merchant_id="M", recipient_id=None, recipient_age_days=None,
                       features=FEATS, serving_action=serving, learn=True)


@research
def test_dual_service_scores_identical_events_isolates_failures_and_recovers_its_worker():
    from src.phase9.dual_service import create_app
    service = create_app([("p7", str(P7)), ("p8", str(P8))], ingest_key=INGEST, analyst_key=ANALYST, queue_size=100)
    head = {"X-Shadow-Key": INGEST}
    with TestClient(service) as http:
        assert http.get("/ready").status_code == 200
        assert http.post("/v1/events", json=[event(1), event(2, "BLOCK"), event(2)], headers=head).json()["accepted"] == 2
        service.state.drain()
        systems = service.state.systems

        def broken(evt):
            raise RuntimeError("challenger fault")
        systems[0].score = broken
        http.post("/v1/events", json=[event(3)], headers=head)
        service.state.drain()
        service.state.stop_worker()
        service.state.drain()
        http.post("/v1/events", json=[event(4)], headers=head)
        service.state.drain()
        comparison = http.get("/v1/comparison", headers={"X-Analyst-Key": ANALYST}).json()
        metrics = http.get("/v1/metrics", headers={"X-Analyst-Key": ANALYST}).json()
    assert comparison["total"] == 4 and comparison["categories"]["challenger_missing"]["count"] == 2
    assert metrics["challengers"]["p7"]["failures"] == 2 and metrics["challengers"]["p8"]["processed"] == 4
    assert metrics["service"]["worker_restarts"] == 1 and metrics["service"]["duplicates"] == 1
    assert metrics["challengers"]["p7"]["dsi"] != metrics["challengers"]["p8"]["dsi"]


@research
def test_dual_service_rejects_expired_or_wrong_credentials():
    from src.phase9.dual_service import create_app
    service = create_app([("p7", str(P7)), ("p8", str(P8))], ingest_key=INGEST, analyst_key=ANALYST,
                         expires_at="2020-01-01T00:00:00+00:00")
    with TestClient(service) as http:
        assert http.post("/v1/events", json=[event(1)], headers={"X-Shadow-Key": INGEST}).status_code == 401
        assert http.post("/v1/events", json=[event(1)], headers={"X-Shadow-Key": "wrong"}).status_code == 401
        assert http.get("/v1/comparison", headers={"X-Analyst-Key": INGEST}).status_code == 401
