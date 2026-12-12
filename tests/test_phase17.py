"""Phase 17: point-in-time features, missing signals, schema, reproducibility, artifact integrity,
model isolation and the recorded evaluation. Synthetic extracts only (contract tests)."""
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re

import numpy as np
import pandas as pd
import pytest

from src.phase17 import features as F
from src.phase17 import study

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models/research/phase17-20261121"
T0 = datetime(2026, 2, 1, 8, tzinfo=timezone.utc)


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def hexid(n):
    return f"{n:032x}"


def synthetic_extract(n=240, seed=17):
    rng = np.random.default_rng(seed)
    payments, auth = [], []
    for i in range(n):
        t = T0 + timedelta(minutes=int(i * 37 + rng.integers(0, 20)))
        wallet = int(rng.integers(1, 9))
        row = {"id": hexid(10_000 + i), "wallet_id": hexid(wallet), "recipient_id": hexid(100 + int(rng.integers(0, 12))),
               "device_id": hexid(500 + wallet + 50 * int(rng.random() < .1)), "event_time": iso(t),
               "observed_at": iso(t + timedelta(seconds=float(rng.choice([1, 30, 1800])))), "cents": int(rng.integers(100, 90_000)),
               "currency": "USD", "balance_cents": int(rng.integers(50_000, 400_000)),
               "recipient_created_at": iso(T0 - timedelta(days=int(rng.integers(0, 300)))),
               "recipient_observed_at": iso(T0 - timedelta(days=int(rng.integers(0, 2)))), "account_tenure_days": 200,
               "authorization_outcome": "APPROVED" if rng.random() < .9 else "DECLINED", "authorization_known_at": iso(t),
               "session_started_at": iso(t - timedelta(minutes=30)), "session_observed_at": iso(t - timedelta(minutes=30))}
        if rng.random() < .1:
            row["outcomes"] = [{"kind": "confirmed_fraud", "known_at": iso(t + timedelta(days=3))}]
        payments.append(row)
        if rng.random() < .2:
            auth.append({"wallet_id": hexid(wallet), "device_id": row["device_id"], "event_time": iso(t - timedelta(minutes=3)),
                         "observed_at": iso(t - timedelta(minutes=2)), "kind": "failure" if rng.random() < .5 else "success"})
    coverage = [{"wallet_id": hexid(w), "start": iso(T0 - timedelta(days=1)), "end": iso(T0 + timedelta(days=30)),
                 "known_at": iso(T0 + timedelta(days=31))} for w in range(1, 9)]
    return {"provenance": {"kind": "synthetic_fixture", "description": "invented"}, "payments": payments, "auth_events": auth,
            "auth_coverage": coverage}


def test_schema_is_stable_and_numeric():
    frame = F.build(synthetic_extract())
    assert list(frame.columns) == F.ALL
    assert all(dtype == float for dtype in frame.dtypes)
    assert len(set(F.BEHAVIORAL) | set(F.RELATIONSHIP) | set(F.NETWORK) | set(F.TEMPORAL) | set(F.SHORTCUT_SESSION)) == len(F.ALL)


def test_future_data_never_changes_past_features():
    extract = synthetic_extract()
    middle = extract["payments"][120]["event_time"]
    assert F.future_invariance(extract, middle)


def test_features_equal_a_rebuild_from_only_what_was_observed_at_decision_time():
    extract = synthetic_extract()
    full = F.build(extract)
    for k in (40, 90, 150, 230):
        p = extract["payments"][k]
        t = F.ts(p["event_time"])
        visible = {**extract,
                   "payments": [q for q in extract["payments"] if q["id"] == p["id"] or (F.ts(q["event_time"]) < t and F.ts(q["observed_at"]) <= t)],
                   "auth_events": [e for e in extract["auth_events"] if F.ts(e["observed_at"]) <= t]}
        pd.testing.assert_series_equal(F.build(visible).loc[p["id"]], full.loc[p["id"]], check_names=False)


def test_a_payment_not_yet_observed_is_invisible():
    extract = synthetic_extract(n=3)
    a, b = extract["payments"][0], extract["payments"][1]
    b["wallet_id"] = a["wallet_id"]
    b["event_time"] = iso(datetime.fromisoformat(a["event_time"].replace("Z", "+00:00")) + timedelta(minutes=5))
    a["observed_at"] = iso(datetime.fromisoformat(a["event_time"].replace("Z", "+00:00")) + timedelta(minutes=10))   # reaches the platform late
    frame = F.build(extract)
    assert frame.loc[b["id"], "attempts_10m"] == 0 and math.isnan(frame.loc[b["id"], "log_min_since_last"])


def test_outcomes_and_labels_never_influence_features():
    extract = synthetic_extract()
    stripped = {**extract, "payments": [{k: v for k, v in p.items() if k != "outcomes"} for p in extract["payments"]]}
    assert F.build(extract).equals(F.build(stripped))
    source = (ROOT / "src/phase17/features.py").read_text()
    assert "truth" not in re.sub(r'""".*?"""', "", source, flags=re.S) and '"outcomes"' not in source


def test_missing_signals_stay_missing():
    extract = synthetic_extract(n=60)
    for p in extract["payments"]:
        p["device_id"] = None
        p.pop("recipient_created_at")
        p.pop("recipient_observed_at")
    extract["auth_coverage"] = []
    frame = F.build(extract)
    for column in ("device_known", "recipient_age_days", "failed_auth_1h", "reset_hours", "new_device_signin_minutes"):
        assert frame[column].isna().all(), column


def frame_for_training(n=600, seed=3):
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame(rng.normal(size=(n, 5)), columns=list("abcde"))
    frame.iloc[rng.random(n) < .1, 2] = np.nan
    frame["label"] = (frame["a"] + rng.normal(size=n) > 1.6).astype(int)
    return frame


def test_training_is_reproducible_and_json_artifacts_reproduce_scores(tmp_path):
    frame, cols = frame_for_training(), list("abcde")
    one, two = study.fit("xgb", frame, cols), study.fit("xgb", frame, cols)
    assert np.array_equal(study.predict(one, frame), study.predict(two, frame))
    raw = bytes(one["model"].get_booster().save_raw("json"))
    import xgboost as xgb
    booster = xgb.Booster()
    booster.load_model(bytearray(raw))
    assert np.allclose(booster.inplace_predict(frame[cols].to_numpy(float)), study.predict(one, frame), atol=1e-6)
    lr = study.fit("lr", frame, cols)
    frozen = {"kind": "lr", "cols": cols, "params": json.loads(json.dumps(study.lr_params(lr)))}
    assert np.allclose(study.score_frozen(frozen, frame), study.predict(lr, frame), atol=1e-12)


def test_research_candidates_are_isolated_from_serving():
    for path in [*ROOT.glob("app/*.py"), *ROOT.glob("web/*.js"), *ROOT.glob("web/*.jsx"), ROOT / "web/server.js", ROOT / "web/ledger.js"]:
        text = path.read_text(encoding="utf-8")
        assert "phase17" not in text and "sim17" not in text, path


@pytest.mark.skipif(not (OUT / "frozen/FROZEN").exists(), reason="Phase 17 candidates not frozen")
def test_frozen_artifacts_verify_and_evaluation_is_one_shot():
    assert study.verify()["status"] == "FROZEN_ARTIFACTS_OK"
    if (OUT / "FINAL_EVALUATION_STARTED").exists():
        with pytest.raises(FileExistsError):
            study.evaluate()


@pytest.mark.skipif(not (OUT / "evaluation.json").exists(), reason="Phase 17 final evaluation not run")
def test_recorded_evaluation_covers_every_scenario_and_keeps_production_unchanged():
    report = json.loads((OUT / "evaluation.json").read_text())
    final = report["final"]
    scenarios = set(final["A_production"]["by_scenario"])
    assert {"F_seasoned_mule", "F_app_scam_moderate", "L_large_known_recipient", "L_new_seller", "routine"} <= scenarios
    for entry in final["candidates"].values():
        assert set(entry["by_scenario"]) == scenarios and 0 <= entry["legit_disruption"] <= 1
    for seed_dir in (OUT / "data").glob("seed-*"):
        assert json.loads((seed_dir / "meta.json").read_text())["identity"] == "dsi-wallet-b2c18f74b717e350"


@pytest.mark.skipif(not (OUT / "frozen/FROZEN").exists(), reason="Phase 17 candidates not frozen")
def test_shadow_adapter_is_non_enforcing_and_refuses_the_hybrid():
    from src.phase17.shadow import Phase17Shadow
    shadow = Phase17Shadow("D1_single_wallet_xgb")
    results = shadow.score(synthetic_extract(n=80))
    assert len(results) == 80 and all(r["enforced"] is False and r["recommendation"] in ("FLAG", "ALLOW") for r in results)
    assert shadow.version.startswith("phase17:D1_single_wallet_xgb:")
    with pytest.raises(ValueError):
        Phase17Shadow("F_hybrid_xgb_iforest")
    with pytest.raises(KeyError):
        Phase17Shadow("no_such_candidate")
