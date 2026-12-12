"""Node.js wallet scorer against the Python reference on identical inputs.

Two levels: (1) model scoring of the same 22-feature vectors with the production bundle,
(2) feature extraction from the same randomized payment histories. Skipped when Node.js
is not installed. The maximum discrepancies are asserted, not only the decisions.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import subprocess
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from src.features import AUTH_FEATURE_ORDER, UserState
from src.model_artifacts import load_artifacts
from src.risk_engine import MODEL_DIR, score_transaction

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
CAIRO = ZoneInfo("Africa/Cairo")
pytestmark = pytest.mark.skipif(NODE is None or MODEL_DIR.resolve() != (ROOT / "models").resolve(),
                                reason="needs Node.js and the production bundle")


def node(payload):
    run = subprocess.run([NODE, str(ROOT / "web/parity-cli.mjs")], input=json.dumps(payload), capture_output=True,
                         text=True, cwd=ROOT, timeout=120)
    assert run.returncode == 0, run.stderr[-500:]
    return json.loads(run.stdout)


def random_vectors(rng, n):
    vectors = []
    for _ in range(n):
        f = {"amount": round(float(rng.choice([rng.uniform(1, 30), rng.uniform(30, 600), rng.uniform(600, 9000)])), 2),
             "hour": int(rng.integers(0, 24)), "day_of_week": int(rng.integers(0, 7)),
             "time_since_prev_txn_min": float(rng.choice([1440, rng.uniform(0, 3), rng.uniform(3, 1440)])),
             "txns_last_10min": int(rng.integers(0, 7)), "txns_last_1h": 0, "txns_last_24h": 0,
             "user_avg_amount": round(float(rng.uniform(5, 800)), 2), "amount_zscore": round(float(rng.normal(0, 3)), 3),
             "failed_auth_15m": int(rng.integers(0, 7)), "session_verified": int(rng.random() < .8)}
        f["is_weekend"] = int(f["day_of_week"] >= 5)
        f["is_late_night"] = int(f["hour"] <= 5 or f["hour"] >= 23)
        f["txns_last_1h"] = f["txns_last_10min"] + int(rng.integers(0, 5))
        f["txns_last_24h"] = f["txns_last_1h"] + int(rng.integers(0, 10))
        f["amount_over_user_avg"] = round(f["amount"] / f["user_avg_amount"], 3)
        for key in ("is_new_device", "is_new_country", "is_channel_switch", "is_unusual_hour", "is_new_recipient",
                    "is_new_overseas_recipient", "is_recent_recipient", "is_new_ip", "recent_location_change",
                    "recent_small_purchase"):
            f[key] = int(rng.random() < .3)
        if not f["session_verified"] == 0:
            f["failed_auth_15m"] = 0
        vectors.append(f)
    return vectors


def random_sequences(rng, n, length=12):
    sequences = []
    channels = ["CARD_PRESENT", "CARD_NOT_PRESENT", "UPI_WALLET", "WIRE_TRANSFER"]
    for _ in range(n):
        t = datetime(2026, 3, 1, 8, tzinfo=timezone.utc) + timedelta(days=int(rng.integers(0, 200)))
        steps = []
        for _ in range(length):
            t += timedelta(minutes=float(rng.choice([rng.uniform(.1, 4), rng.uniform(4, 90), rng.uniform(90, 4000)])))
            transfer = rng.random() < .5
            steps.append({
                "at": int(t.timestamp() * 1000), "cents": int(rng.choice([rng.integers(100, 1500), rng.integers(1500, 90000)])),
                "channel": str(rng.choice(channels[2:] if transfer else channels[:2])),
                "country": str(rng.choice(["EG", "EG", "EG", "GB"])), "device": str(rng.choice(["D1", "D1", "D2"])),
                "ip": str(rng.choice(["192.0.2.1", "192.0.2.1", "198.51.100.7"])),
                "recipient": str(rng.choice(["P1", "P2", "P3"])) if transfer else None,
                "recipientCountry": str(rng.choice(["EG", "GB"])) if transfer else None,
                "recipientAge": int(rng.integers(0, 40)) if transfer else None,
                "locationChange": bool(rng.random() < .1), "verified": bool(rng.random() < .85),
                "failedAuth": int(rng.integers(0, 6)), "learn": bool(rng.random() < .75),
            })
        sequences.append(steps)
    return sequences


def python_features(steps):
    state, rows = UserState(), []
    for step in steps:
        ts = datetime.fromtimestamp(step["at"] / 1000, timezone.utc)
        local = ts.astimezone(CAIRO)
        rows.append(state.features(step["cents"] / 100, ts, step["channel"], step["country"], step["device"],
                                   recipient_id=step["recipient"], recipient_country=step["recipientCountry"],
                                   recipient_age_days=step["recipientAge"], ip_address=step["ip"],
                                   location_change=step["locationChange"], local_ts=local, home_country="EG",
                                   failed_auth_15m=step["failedAuth"], session_verified=step["verified"]))
        state.record(step["cents"] / 100, ts, step["channel"], step["country"], step["device"], learn=step["learn"],
                     recipient_id=step["recipient"], ip_address=step["ip"], local_ts=local)
    return rows


def test_node_scores_match_python_reference_on_identical_vectors():
    import joblib
    from io import BytesIO
    raw, version = load_artifacts(ROOT / "models")
    xgb, iso = joblib.load(BytesIO(raw["xgb_model.joblib"])), joblib.load(BytesIO(raw["iso_forest.joblib"]))
    order = json.loads(raw["feature_order.json"])
    policy, calibration = json.loads(raw["decision_policy.json"]), json.loads(raw["anomaly_calibration.json"])
    vectors = random_vectors(np.random.default_rng(20261121), 600)
    js = node({"vectors": vectors})["scored"]
    gaps = {"risk": 0.0, "supervised": 0.0, "anomaly": 0.0, "rules": 0.0}
    mismatched = 0
    for features, other in zip(vectors, js):
        mine = score_transaction(features, xgb, iso, order, policy=policy, calibration=calibration)
        for key, value in (("risk", mine.fraud_risk_score), ("supervised", mine.ml_supervised_score),
                           ("anomaly", mine.ml_anomaly_score), ("rules", mine.rule_heuristic_score)):
            gaps[key] = max(gaps[key], abs(value - other[key]))
        python_decision = {"FLAG": "FLAG"}.get(mine.decision, mine.decision)
        mismatched += python_decision != other["decision"]
    print("max discrepancy", gaps, "decision mismatches", mismatched, "of", len(vectors), "model", version)
    registry = json.loads((ROOT / "configs/model-registry.json").read_text(encoding="utf-8"))
    assert version == next(m["manifest_version"] for m in registry["models"] if m["status"] == "production")
    assert mismatched == 0
    assert max(gaps.values()) <= 1e-4          # both sides round to 4 decimals


def test_node_feature_extraction_matches_python_reference_on_identical_histories():
    sequences = random_sequences(np.random.default_rng(1121), 80)
    js = node({"sequences": sequences})["extracted"]
    worst, differences = 0.0, []
    for steps, theirs in zip(sequences, js):
        for i, (mine, other) in enumerate(zip(python_features(steps), theirs)):
            for key in [*AUTH_FEATURE_ORDER, "session_verified"]:
                gap = abs(float(mine[key]) - float(other[key]))
                worst = max(worst, gap)
                if gap > 1e-6:
                    differences.append((i, key, mine[key], other[key]))
    print("max feature discrepancy", worst, "over", sum(map(len, sequences)), "attempts")
    assert not differences, differences[:10]


PHASE11 = ROOT / "models/research/phase11-20261121"


@pytest.mark.skipif(not (PHASE11 / "challenger/challenger-model.json").exists(), reason="Phase 11 challenger not exported")
def test_node_challenger_matches_python_on_validation_vectors():
    from xgboost import XGBClassifier
    from src.phase11.study import calibrated
    frozen = json.loads((PHASE11 / "frozen/frozen.json").read_text(encoding="utf-8"))
    model = XGBClassifier()
    model.load_model(PHASE11 / "frozen/challenger.ubj")
    rows = [json.loads(line) for line in (PHASE11 / "data/validation.jsonl").read_text(encoding="utf-8").splitlines()[:1500]]
    vectors = [row["x"] for row in rows]
    python = calibrated(model.predict_proba(np.array(vectors, float))[:, 1], *frozen["platt"])
    js = np.array(node({"challenger": vectors})["challenged"])
    gap = float(np.max(np.abs(python - js)))
    flips = int(((python >= frozen["hold_threshold"]) != (js >= frozen["hold_threshold"])).sum())
    print("challenger max probability discrepancy", gap, "threshold flips", flips, "of", len(rows))
    assert gap < 1e-5 and flips == 0
