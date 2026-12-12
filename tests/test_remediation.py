"""Remediation research components: authentication-event canonicalization, causal history statistics,
eligibility, the non-enforcing decision simulator, the real-data evaluation gate, isolation, and the
frozen one-shot evidence. Synthetic fixtures only (contract tests)."""
from datetime import timedelta
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.phase17 import features as F
from src.remediation import data as D
from src.remediation import policy_sim
from src.remediation.eligibility import Eligibility, choose
from src.remediation.real_eval import evaluate as real_evaluate
from tests.test_phase17 import T0, hexid, iso, synthetic_extract

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models/research/remediation-20261121"


def with_failures(extract, copies=1, delay_minutes=0):
    p = extract["payments"][50]
    t = F.ts(p["event_time"])
    events = []
    for k in range(3):
        moment = pd.Timestamp(t - 600 + k * 60, unit="s", tz="UTC").to_pydatetime()
        event = {"wallet_id": p["wallet_id"], "device_id": hexid(999), "event_time": iso(moment),
                 "observed_at": iso(moment + timedelta(minutes=delay_minutes)), "kind": "failure"}
        events += [dict(event) for _ in range(copies)]
    return {**extract, "auth_events": extract["auth_events"] + events[::-1]}, p["id"]


def test_duplicated_and_reordered_auth_events_are_counted_once():
    base = synthetic_extract()
    once, pid = with_failures(base, copies=1)
    thrice, _ = with_failures(base, copies=3)
    a = F.build(D.canonical_auth_events(once)).loc[pid, "failed_auth_1h"]
    b = F.build(D.canonical_auth_events(thrice)).loc[pid, "failed_auth_1h"]
    raw = F.build(thrice).loc[pid, "failed_auth_1h"]
    assert a == b and raw > a          # without canonicalization a delivery repeat would inflate the count


def test_auth_events_observed_after_the_payment_are_not_used():
    base = synthetic_extract()
    late, pid = with_failures(base, delay_minutes=30)
    on_time, _ = with_failures(base, delay_minutes=0)
    assert F.build(D.canonical_auth_events(late)).loc[pid, "failed_auth_1h"] < F.build(D.canonical_auth_events(on_time)).loc[pid, "failed_auth_1h"]


def test_history_statistics_are_causal():
    extract = synthetic_extract(n=40)
    stats = D.history_stats(extract)
    first = min(extract["payments"], key=lambda p: F.ts(p["event_time"]))
    assert stats.loc[first["id"], "hist_count"] == 0 and stats.loc[first["id"], "hist_span_days"] == 0
    later = dict(extract)
    later["payments"] = [dict(p) for p in extract["payments"]]
    for p in later["payments"]:
        p["observed_at"] = iso(pd.Timestamp(F.ts(p["event_time"]) + 86400 * 400, unit="s", tz="UTC").to_pydatetime())
    assert (D.history_stats(later)["hist_count"] == 0).all()          # nothing observed in time: no history
    assert (stats["hist_count"] > 0).any()                             # while the on-time extract does build history


def frame_for_tiers():
    return pd.DataFrame({"hist_count": [0, 2, 10, 10, 30], "hist_span_days": [0, 3, 30, 30, 40],
                         "amt_vs_median": [np.nan, .1, .1, np.nan, .2], "hour_dev": [np.nan, 1, 1, 1, 1],
                         "device_known": [1, 1, 1, 1, 1], "label": [0, 0, 0, 0, 0]})


def test_eligibility_needs_count_span_and_complete_features():
    tiers = Eligibility(5, 14).tiers(frame_for_tiers())
    assert list(tiers) == ["new", "sparse", "mature", "sparse", "mature"]     # row 3 lacks a key feature


def test_eligibility_choice_compares_against_production_on_the_same_payments():
    frame = frame_for_tiers()
    flagged = np.array([True, True, False, False, False])     # the candidate floods short histories only
    production = np.zeros(5, bool)
    rule, table = choose(frame, flagged, production)
    assert rule is not None and rule.min_payments >= 3
    assert all(not row["accepted"] or row["candidate_legit_flag_rate"] <= row["production_legit_flag_rate_on_same"] + .002 for row in table)


def policy_frame():
    return pd.DataFrame({
        "prod_status": ["DECLINED", "DECLINED", "DECLINED", "APPROVED", "HELD", "DECLINED"],
        "prod_model_decision": ["BLOCK", "BLOCK", "ALLOW", "ALLOW", "FLAG", "BLOCK"],
        "prod_rules": [(), (), ("W3B",), (), ("W6",), ()],
        "rel_n_prior": [np.log1p(10), np.log1p(10), np.log1p(10), 0, 0, np.log1p(1)],
        "rel_age_days": [90, 90, 90, np.nan, np.nan, 90],
        "device_known": [1, 0, 1, 1, 1, 1], "failed_auth_1h": [0, 0, 0, 0, 0, 0], "reset_hours": [720] * 6,
        "label": [0, 1, 1, 0, 1, 0], "scenario": ["L_large_known_recipient", "F_session_hijack", "F_x", "routine", "F_ato_low_amount", "L_x"],
        "cents": [100_000] * 6})


def test_policy_simulator_only_relaxes_amount_only_blocks_to_established_recipients_in_a_clean_context():
    actions = policy_sim.policies(policy_frame(), candidate_flag=np.array([False, False, False, True, False, False]))
    p0, p1, p2 = actions["P0_production"], actions["P1_established_recipient_hold"], actions["P2_established_recipient_step_up"]
    assert list(p0) == ["BLOCK", "BLOCK", "BLOCK", "ALLOW", "HOLD", "BLOCK"]
    assert list(p1) == ["HOLD", "BLOCK", "BLOCK", "ALLOW", "HOLD", "BLOCK"]     # unknown device, rule-based and young relationship stay BLOCK
    assert list(p2) == ["STEP_UP", "BLOCK", "BLOCK", "ALLOW", "HOLD", "BLOCK"]
    assert actions["P3_production_plus_candidate_hold"][3] == "HOLD" and "ALLOW" not in set(p1[p0 != "ALLOW"])


def test_step_up_does_not_stop_authorized_push_scams():
    frame = pd.DataFrame({"label": [1, 1], "scenario": ["F_app_scam_moderate", "F_ato_low_amount"], "cents": [100, 100]})
    result = policy_sim.outcome(frame, np.array(["STEP_UP", "STEP_UP"], dtype=object))
    assert result["fraud_stopped"] == .5


def contract(kind, reference=None, labelled=True):
    rows = []
    for i in range(80):
        t = T0 + timedelta(hours=i)
        row = {"id": hexid(1000 + i), "wallet_id": hexid(1 + i % 7), "recipient_id": hexid(50 + i % 9), "event_time": iso(t),
               "observed_at": iso(t + timedelta(seconds=1)), "cents": 5000 + i, "currency": "USD", "balance_cents": 90_000}
        if labelled:
            row["outcomes"] = [{"kind": "confirmed_fraud" if i % 2 else "confirmed_legitimate", "known_at": iso(t + timedelta(days=2))}]
        rows.append(row)
    provenance = {"kind": kind, "description": "fixture"} | ({"authorization_reference": reference} if reference else {})
    return {"provenance": provenance, "payments": rows, "auth_events": [], "auth_coverage": []}


def test_synthetic_data_can_never_close_the_real_validation_gate(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(contract("synthetic_fixture")))
    result = real_evaluate(path, tmp_path / "out", iso(T0 + timedelta(days=200)), {"production": {}})
    assert result["gate_status"] == "BLOCKED_NOT_AUTHORIZED_REAL_DATA"


def test_authorized_data_yields_evidence_for_review_never_an_automatic_pass(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(contract("authorized_real", "DPA-FIXTURE-1")))
    ids = [r["id"] for r in contract("authorized_real", "DPA-FIXTURE-1")["payments"]]
    result = real_evaluate(path, tmp_path / "out", iso(T0 + timedelta(days=200)), {"production": {i: "BLOCK" for i in ids[::2]}})
    assert result["gate_status"] == "EVIDENCE_COLLECTED_PENDING_INDEPENDENT_REVIEW"
    assert result["systems"]["production"]["confirmed_fraud_n"] == 40
    early = real_evaluate(path, tmp_path / "out2", iso(T0 + timedelta(days=1)))       # outcomes not yet known
    assert early["gate_status"] == "BLOCKED_INSUFFICIENT_MATURE_LABELS"
    assert early["label_states"].get("confirmed_legitimate", 0) == 0                    # unknown never becomes legitimate


def test_remediation_research_is_isolated_from_serving_code():
    for path in [*ROOT.glob("app/*.py"), ROOT / "web/ledger.js", ROOT / "web/server.js", ROOT / "web/risk.js", ROOT / "web/policy.js"]:
        text = path.read_text(encoding="utf-8")
        assert "remediation" not in text and "sim-remediation" not in text, path


@pytest.mark.skipif(not (OUT / "frozen/FROZEN").exists(), reason="remediation candidates not frozen")
def test_frozen_remediation_artifacts_verify_and_evaluation_is_one_shot():
    from src.remediation import study
    assert study.verify()["status"] == "REMEDIATION_FROZEN_OK"
    if (OUT / "FINAL_EVALUATION_STARTED").exists():
        with pytest.raises(FileExistsError):
            study.evaluate()


@pytest.mark.skipif(not (OUT / "evaluation.json").exists(), reason="remediation evaluation not run")
def test_recorded_evaluation_keeps_production_unchanged_and_covers_segments():
    report = json.loads((OUT / "evaluation.json").read_text())
    for name, section in report["sets"].items():
        assert section["policies"]["P0_production"]["legit_any_friction"] == pytest.approx(section["A_production"]["legit_disruption_all_weeks"])
        assert {"history", "recipient_kind", "relationship", "size", "sender"} <= set(section["segments"])
    for seed_dir in (OUT / "data").glob("seed-*"):
        assert json.loads((seed_dir / "meta.json").read_text())["identity"] == "dsi-wallet-b2c18f74b717e350"
