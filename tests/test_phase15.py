"""Phase 15: fast inference behind FRAUD_FAST_INFERENCE, exact parity, failure semantics and API integration."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
import joblib
import numpy as np
import pytest

from app.main import app
from src.fraud_detection.fast_scoring import FastScorer
from src.model_artifacts import load_artifacts
from src.risk_engine import MODEL_DIR, score_transaction
from streaming.omar_demo import run_scenario

ROOT = Path(__file__).resolve().parents[1]
GATEWAY, ANALYST = "test-gateway-key-phase15", "test-analyst-key-phase15"
VOLATILE = {"latency_ms", "notification_id", "transaction_id"}


@pytest.fixture(scope="module")
def bundle():
    raw, version = load_artifacts(Path(os.environ.get("FRAUD_MODEL_DIR", MODEL_DIR)))   # same resolution as the app
    return {"xgb": joblib.load(BytesIO(raw["xgb_model.joblib"])), "iso": joblib.load(BytesIO(raw["iso_forest.joblib"])),
            "order": json.loads(raw["feature_order.json"]), "policy": json.loads(raw["decision_policy.json"]),
            "calibration": json.loads(raw["anomaly_calibration.json"]), "version": version}


def vectors(n, seed):
    from tests.test_web_parity import random_vectors
    return random_vectors(np.random.default_rng(seed), n)


def reference(b, row):
    return score_transaction(row, b["xgb"], b["iso"], b["order"], policy=b["policy"], calibration=b["calibration"])


def fast(scorer, b, row):
    return scorer.score(row, b["xgb"], b["order"], policy=b["policy"], calibration=b["calibration"])


def test_fast_scorer_is_identical_to_the_reference_on_4000_rows(bundle):
    scorer = FastScorer(bundle["iso"])
    rows = vectors(4000, 1515)
    mismatches = [i for i, row in enumerate(rows) if fast(scorer, bundle, row).to_dict() != reference(bundle, row).to_dict()]
    assert mismatches == []
    assert scorer.stats["scored"] == 4000 and scorer.stats["fast_failures"] == 0


def test_boundary_guard_restores_exact_parity_when_the_fast_score_is_perturbed(bundle):
    scorer = FastScorer(bundle["iso"])
    exact = scorer.fast.score_samples
    scorer.fast.score_samples = lambda X: exact(X) + 1e-13     # simulate a numerical difference
    rows = vectors(3000, 1516)
    assert all(fast(scorer, bundle, row).to_dict() == reference(bundle, row).to_dict() for row in rows)
    assert FastScorer._near_boundary(.455, .455) and FastScorer._near_boundary(.45, .455)
    assert FastScorer._near_boundary(.12345, .455) and not FastScorer._near_boundary(.1234, .455)


def test_failure_semantics_match_the_reference(bundle):
    scorer = FastScorer(bundle["iso"])
    row = dict(vectors(1, 1517)[0], amount=float("nan"))
    with pytest.raises(ValueError, match="non-finite feature"):
        fast(scorer, bundle, row)
    with pytest.raises(ValueError, match="non-finite feature"):
        reference(bundle, row)
    scorer.fast.score_samples = lambda X: (_ for _ in ()).throw(RuntimeError("evaluator fault"))
    good = vectors(1, 1518)[0]
    assert fast(scorer, bundle, good).to_dict() == reference(bundle, good).to_dict()
    assert scorer.stats["fast_failures"] == 1


def api(tmp_path, monkeypatch, enabled, name):
    monkeypatch.setenv("FRAUD_DB_PATH", str(tmp_path / f"{name}.db"))
    monkeypatch.setenv("FRAUD_API_KEY", GATEWAY)
    monkeypatch.setenv("FRAUD_ANALYST_API_KEY", ANALYST)
    if enabled:
        monkeypatch.setenv("FRAUD_FAST_INFERENCE", "1")
    else:
        monkeypatch.delenv("FRAUD_FAST_INFERENCE", raising=False)
    return TestClient(app, headers={"X-API-Key": GATEWAY})


def strip(body):
    return {k: v for k, v in body.items() if k not in VOLATILE}


def random_payloads(n, seed=1519):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        user = f"P15-{i % 25}"
        minute = i * 7 + int(rng.integers(0, 6))
        payload = {"transaction_id": f"T{i}", "user_id": user, "amount": round(float(rng.choice([rng.uniform(2, 60), rng.uniform(60, 3000)])), 2),
                   "channel": str(rng.choice(["CARD_PRESENT", "CARD_NOT_PRESENT", "UPI_WALLET", "WIRE_TRANSFER"])),
                   "country": str(rng.choice(["EG", "EG", "EG", "GB"])), "merchant_id": f"M{int(rng.integers(0, 9))}",
                   "device_id": str(rng.choice(["D1", "D1", "D2"])),
                   "timestamp": f"2026-03-{1 + minute // 1440:02d}T{(minute // 60) % 24:02d}:{minute % 60:02d}:00Z"}
        if payload["channel"] in ("UPI_WALLET", "WIRE_TRANSFER"):
            payload.update(recipient_id=f"R{int(rng.integers(0, 6))}", recipient_age_days=int(rng.integers(0, 400)))
        out.append(payload)
    return out


def test_api_responses_are_identical_with_the_flag_on_and_off(bundle, tmp_path, monkeypatch):
    outputs = {}
    for enabled in (False, True):
        with api(tmp_path, monkeypatch, enabled, f"api-{enabled}") as client:
            omar = run_scenario(client)
            scored = [client.post("/score", json=p) for p in random_payloads(300)]
            assert all(r.status_code == 200 for r in scored)
            outputs[enabled] = ({k: strip(v) for k, v in omar.items() if isinstance(v, dict) and "decision" in v},
                                [strip(r.json()) for r in scored])
            summary = client.get("/analyst/inference", headers={"X-Analyst-Key": ANALYST}).json()
            assert summary["path"] == ("fast" if enabled else "reference") and summary["model_version"] == bundle["version"]
            if enabled:
                assert summary["scored"] >= 300 and summary["fast_failures"] == 0
    assert outputs[True] == outputs[False]
    if bundle["version"] == "3c63142a5991":          # the Omar outcome is a property of the production bundle
        assert outputs[True][0]["transfer"]["decision"] == "BLOCK"


def test_health_contract_and_analyst_only_inference_endpoint(tmp_path, monkeypatch):
    with api(tmp_path, monkeypatch, True, "health") as client:
        assert client.get("/health").json() == {"status": "ok", "tracked_users": 0, "model_loaded": True}
        assert client.get("/analyst/inference").status_code == 401
        assert client.get("/analyst/inference", headers={"X-Analyst-Key": GATEWAY}).status_code == 401
        body = client.get("/analyst/inference", headers={"X-Analyst-Key": ANALYST}).json()
        assert set(body) <= {"path", "model_version", "scored", "boundary_rechecks", "fast_failures", "latency_ms"}


def test_concurrent_requests_on_the_fast_path(tmp_path, monkeypatch):
    payloads = [p | {"user_id": f"C-{i}", "transaction_id": f"C{i}"} for i, p in enumerate(random_payloads(80, 1520))]
    with api(tmp_path, monkeypatch, True, "concurrent") as client:
        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda p: client.post("/score", json=p).status_code, payloads))
        summary = client.get("/analyst/inference", headers={"X-Analyst-Key": ANALYST}).json()
    assert codes.count(200) == 80 and summary["scored"] == 80


def test_fast_path_start_failure_fails_closed(tmp_path, monkeypatch):
    import src.fraud_detection.fast_scoring as module
    monkeypatch.setattr(module, "FastScorer", lambda iso: (_ for _ in ()).throw(RuntimeError("cannot build")))
    with api(tmp_path, monkeypatch, True, "broken") as client:
        assert client.get("/health").status_code == 503
        response = client.post("/score", json=random_payloads(1)[0])
        assert response.status_code == 503
