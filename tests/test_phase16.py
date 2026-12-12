"""Phase 16: gateway idempotency/ordering on real servers, label-maturity honesty, and the
simulation evidence invariants (non-enforcement, decision-time features) when the seeds exist."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import numpy as np
import pytest

from src.phase16 import gateway_stress
from src.phase16.labels import study

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models/research/phase16-20261121"
SIMS = sorted(OUT.glob("sim-*/summary.json")) if OUT.exists() else []


@pytest.mark.parametrize("fast", [False, True], ids=["reference", "fast"])
def test_gateway_duplicates_conflicts_and_ordering_on_a_real_server(tmp_path, fast):
    gw = gateway_stress.Gateway(fast, tmp_path)
    try:
        rng = np.random.default_rng(16)
        assert gateway_stress.duplicate_storm(gw, rng)["passed"]
        assert gateway_stress.conflicting_reuse(gw, rng)["passed"]
        assert gateway_stress.ordering(gw, rng)["passed"]
        load = gateway_stress.sustained(gw, rng, users=16, per_user=3, threads=8)
        assert load["passed"] and load["server_errors"] == 0
    finally:
        gw.close()


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def test_unreported_fraud_is_never_counted_as_legitimate(tmp_path):
    t0 = datetime(2026, 2, 1, 12, tzinfo=timezone.utc)
    rows, truth = [], {}
    cases = [("fraud", "APPROVED", [("confirmed_fraud", 5)]), ("fraud", "APPROVED", []),
             ("fraud", "DECLINED", []), ("legit", "HELD", [("confirmed_legitimate", 1)]), ("legit", "APPROVED", []),
             ("legit", "APPROVED", [])]
    for i, (label, status, outcomes) in enumerate(cases):
        pid = f"{i:032x}"
        row = {"id": pid, "wallet_id": f"{i + 100:032x}", "recipient_id": f"{i + 200:032x}", "event_time": iso(t0 + timedelta(hours=i)),
               "observed_at": iso(t0 + timedelta(hours=i, seconds=1)), "cents": 5000, "currency": "USD", "balance_cents": 90000}
        if outcomes:
            row["outcomes"] = [{"kind": kind, "known_at": iso(t0 + timedelta(hours=i, days=d))} for kind, d in outcomes]
        rows.append(row)
        truth[pid] = {"label": label, "scenario": "fixture", "status": status}
    (tmp_path / "extract.json").write_text(json.dumps({"provenance": {"kind": "synthetic_fixture", "description": "invented"},
                                                       "payments": rows, "auth_events": [], "auth_coverage": []}))
    (tmp_path / "truth.json").write_text(json.dumps(truth))
    result = study(tmp_path)
    for window in ("+30d", "+120d"):
        r = result["as_of"][window]
        assert r["true_fraud_mislabelled_legitimate"] == 0
        assert r["true_fraud_not_confirmed"] == 2
        assert "confirmed_legitimate" not in r["label_states_by_truth"]["fraud"]
        assert r["metrics"]["generator_truth"]["fraud"] == 3
        assert r["metrics"]["naive_unknown_as_legit"]["fraud"] == 1          # the naive view loses two frauds
    assert result["as_of"]["+30d"]["label_states_by_truth"]["fraud"]["insufficiently_mature"] == 2
    assert result["as_of"]["+120d"]["label_states_by_truth"]["fraud"]["unresolved"] == 2
    with pytest.raises(FileExistsError):
        study(tmp_path)                                                       # evidence is never overwritten


@pytest.mark.skipif(not SIMS, reason="Phase 16 simulation seeds not run")
@pytest.mark.parametrize("summary_path", SIMS, ids=[p.parent.name for p in SIMS])
def test_simulation_evidence_invariants(summary_path):
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["nonEnforcement"]["identical"] and summary["nonEnforcement"]["differing"] == 0
    assert summary["featureAudit"]["mismatched"] == 0 and summary["featureAudit"]["checked"] > 1000
    assert summary["runs"]["p2shadow"]["identity"] == "dsi-wallet-b2c18f74b717e350"      # production wallet policy 2
    assert summary["runs"]["p1"]["identity"] == "dsi-wallet-a169563749b7caa9"            # rollback policy 1
    run = summary["runs"]["p2shadow"]
    if "shadowMonitor" in run:
        assert run["shadowMonitor"]["failures"] == 0
    else:
        # Older summaries lost the monitor counters to a key clash; the counterfactual only counts
        # payments with a successful shadow result, so full coverage means zero shadow failures.
        counterfactual = run["shadow"]["challengerEffective"]
        assert counterfactual["fraudPayments"] == run["fraud"]["payments"]
        assert counterfactual["legitPayments"] == run["legit"]["scored"]
    assert summary["evidence"].startswith("SIMULATION ONLY")
