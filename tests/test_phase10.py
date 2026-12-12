from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd
import pytest

from src.features import AUTH_FEATURE_ORDER
from src.phase5.simulation import DEV_RANGES
from src.phase7 import decision as g7
from src.phase8 import decision as g8
from src.phase8.events import build_event
from src.phase8.study import replay_v4
from src.phase10 import policy, simulation as sim10
from src.phase10.data import FEATURES, replay_v5, withhold
from src.phase10.sequence import SEQUENCE_FEATURES_V5, SequenceStateV5

ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "models/research/phase8-20261119/candidate"
P9 = ROOT / "models/research/phase9-20261119/candidate"
P10 = ROOT / "models/research/phase10-20261119/candidate"
research = pytest.mark.skipif(not (P8.exists() and P9.exists()), reason="research bundles are not distributed")
T0 = datetime(2026, 7, 1, 9, tzinfo=timezone.utc)
F = [*AUTH_FEATURE_ORDER, "session_verified"]
KEY, INGEST, ANALYST = b"k" * 32, "i" * 24, "a" * 24
BASE = {"threshold": .85, "specialist_threshold": .8, "review_floor": 0.0,
        "components": {"s8_variation": True, "s8b_corroborated": True}}


@pytest.fixture(autouse=True)
def restore_guard_constants():
    keys = ("CADENCE_2M", "ALLOW_EXPOSURE", "SPIKE_FEATURE", "ENUM_RISK")
    saved, fanout = {k: getattr(g8, k) for k in keys}, g7.FANOUT_EXPOSURE
    yield
    g8.configure(**saved)
    g7.FANOUT_EXPOSURE = fanout


@pytest.fixture(scope="module")
def small():
    raw = sim10.simulate(260, 4242, "T10", (*sim10.DEV_KINDS, *sim10.FINAL_ONLY_V10), ranges=DEV_RANGES,
                         start="2026-05-01")
    return raw, replay_v5(withhold(raw, ("recipient_age_days",), np.random.default_rng(3), .5))


def test_v5_replay_keeps_v4_features_identical_and_adds_the_contract(small):
    raw, v5 = small
    gone = withhold(raw, ("recipient_age_days",), np.random.default_rng(3), .5)
    v4 = replay_v4(gone)
    shared = [c for c in v4.columns if c in v5.columns]
    assert all((v4[c].to_numpy() == v5[c].to_numpy()).all() for c in shared)
    assert FEATURES[:len(F)] == F and SEQUENCE_FEATURES_V5[-4:] == ["seq_cnp_tiny_30m", "seq_tiny_same_target_30m",
                                                                    "seq_micro_relationship", "seq_recipient_age_known"]
    assert np.isfinite(v5[FEATURES].to_numpy(float)).all()


def test_v5_features_are_causal_prefix_invariant(small):
    raw, full = small
    wallet = full.user_id.iloc[len(full) // 2]
    cut = full.loc[full.user_id.eq(wallet)].timestamp.iloc[-2]
    gone = withhold(raw, ("recipient_age_days",), np.random.default_rng(3), .5)
    prefix = replay_v5(gone.loc[gone.timestamp.le(cut)])
    a = full.loc[full.user_id.eq(wallet) & full.timestamp.le(cut), SEQUENCE_FEATURES_V5].reset_index(drop=True)
    b = prefix.loc[prefix.user_id.eq(wallet), SEQUENCE_FEATURES_V5].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


def test_micro_relationship_needs_24h_maturity_and_age_missingness_is_explicit():
    state = SequenceStateV5()
    for i in range(6):                                  # an attack burst cannot build a relationship for itself
        s = state.features(T0 + timedelta(seconds=60 * i), 1.0, "CARD_NOT_PRESENT", "D", "M")
        state.record(T0 + timedelta(seconds=60 * i), 1.0, "CARD_NOT_PRESENT", "D", "M", learn=True, features=s)
    assert s["seq_micro_relationship"] == 0 and s["seq_cnp_tiny_30m"] == 5 and s["seq_tiny_same_target_30m"] == 5
    later = state.features(T0 + timedelta(days=2), 1.0, "CARD_NOT_PRESENT", "D", "M")
    assert later["seq_micro_relationship"] == 6 and later["seq_cnp_tiny_30m"] == 0
    assert state.features(T0 + timedelta(days=2), 9, "UPI_WALLET", "D", "P", None)["seq_recipient_age_known"] == 0
    assert state.features(T0 + timedelta(days=2), 9, "UPI_WALLET", "D", "P", 400)["seq_recipient_age_known"] == 1
    assert state.features(T0 + timedelta(days=2), 9, "CARD_PRESENT", "D", "M2")["seq_recipient_age_known"] == -1


def row(**changes):
    f = {**{k: 0.0 for k in F}, "amount": 1.0, "amount_over_user_avg": .02, "user_avg_amount": 50.0,
         "time_since_prev_txn_min": 1.5, "hour": 12.0, "session_verified": 1.0}
    s = {k: 0.0 for k in SEQUENCE_FEATURES_V5}
    s.update(seq_is_cnp=1, seq_history_n=40, seq_recipient_age=-1, seq_recipient_age_known=-1, seq_spike_ratio=.02,
             seq_same_target_escalation=1.0, seq_cnp_tiny_30m=5, seq_cnp_tiny_10m=2, seq_velocity_excess=2,
             seq_micro_relationship=0)
    for k, v in changes.items():
        (f if k in f else s)[k] = v
    return f, s


def test_guard_precedence_s11_blocks_caps_never_allow_and_takeover_is_never_capped():
    low = (.1, .05, .05)
    f, s = row()
    assert policy.decide(f, s, low, low, BASE, {"sustained_tiny": 4}).rules == ["S11_sustained_tiny_cnp"]
    assert policy.decide(f, s, low, low, BASE, {}).action != "BLOCK"
    f, s = row(seq_micro_relationship=3)
    d = policy.decide(f, s, low, low, BASE, {"sustained_tiny": 4, "micro_relationship": 2})
    assert d.action == "REVIEW" and d.rules[-1] == "R5_micro_relationship"
    f, s = row(seq_micro_relationship=3, is_new_device=1.0)        # unfamiliar session: no relief
    assert policy.decide(f, s, low, low, BASE, {"sustained_tiny": 4, "micro_relationship": 2}).action == "BLOCK"
    f, s = row(seq_micro_relationship=3, amount_over_user_avg=6, is_unusual_hour=1, is_new_overseas_recipient=1,
               recent_small_purchase=1, recent_location_change=1)
    assert policy.decide(f, s, low, low, BASE, {"micro_relationship": 2}).rules == ["takeover_override"]


def test_missing_age_policies_review_only_when_the_unknown_matters():
    f, s = row(seq_is_cnp=0, seq_is_transfer=1, seq_target_new=1, seq_recipient_age_known=0, amount=80.0,
               amount_over_user_avg=1.6, seq_cnp_tiny_30m=0, seq_velocity_excess=0)
    given, recent = (.2, .1, .1), (.95, .9, .1)
    plain = policy.decide(f, s, given, recent, BASE, {})
    assert plain.action == "ALLOW"
    assert policy.decide(f, s, given, recent, BASE, {"missing_age": "sensitivity"}).rules == ["M1_missing_age_sensitive"]
    assert policy.decide(f, s, given, recent, BASE, {"missing_age": "worst_case"}).action == "BLOCK"
    assert policy.decide(f, s, given, given, BASE, {"missing_age": "sensitivity"}).action == "ALLOW"
    s["seq_recipient_age_known"] = 1                                # known age: no missing-signal policy
    assert policy.decide(f, s, given, recent, BASE, {"missing_age": "worst_case"}).action == "ALLOW"


@research
@pytest.mark.parametrize("options", [
    {"missing_age": "sensitivity", "sustained_tiny": 4, "micro_relationship": 2, "known_merchant_review": .8},
    {"missing_age": "worst_case", "sustained_tiny": 3},
    {},
    {"known_merchant_review": .8, "micro_relationship": 2}])
def test_vectorized_layers_match_the_scalar_guard(small, options):
    from types import SimpleNamespace
    from src.phase8 import study as p8
    from src.phase10 import study as st
    _, frame = small
    e = frame.loc[frame.fraud_type.ne("NONE")].reset_index(drop=True)
    m = st.Models()
    out = st.systems(e, m, {"x": options})
    spec = SimpleNamespace(**m.item8["specialist"])
    p, r, sp = p8.scores(e, m.main, spec)
    pr, rr, spr = p8.scores(st.recent_frame(e), m.main, spec)
    g8.configure(**{k: m.item8[k] for k in p8.CONSTANT_KEYS})
    g7.FANOUT_EXPOSURE = 1.0
    records = e[FEATURES].to_dict("records")
    for i, rec in enumerate(records):
        d = policy.decide({k: rec[k] for k in F}, rec, (r[i], p[i], sp[i]), (rr[i], pr[i], spr[i]), m.base, options)
        expected = "BLOCK" if out["x"][0][i] else "REVIEW" if out["x"][1][i] else "ALLOW"
        assert d.action == expected, (i, d, expected)


@research
def test_missing_merchant_and_multiple_missing_signals_degrade_without_failure(small):
    from src.phase10 import study as st
    raw, _ = small
    rng = np.random.default_rng(5)
    multi = withhold(withhold(raw, ("recipient_age_days", "merchant_id"), rng, 1.0), ("device_id",), rng, .2)
    frame = replay_v5(multi)
    e = frame.loc[frame.fraud_type.ne("NONE")].reset_index(drop=True)
    assert np.isfinite(e[FEATURES].to_numpy(float)).all()
    assert e.seq_micro_relationship.eq(0).all() and e.seq_tiny_same_target_30m.eq(0).all()
    out = st.systems(e, st.Models(), {"x": {"missing_age": "sensitivity", "sustained_tiny": 4}})
    tiny = (e.seq_is_cnp.eq(1) & e.amount.le(5) & e.seq_cnp_tiny_30m.ge(4) & e.seq_velocity_excess.ge(1)).to_numpy()
    assert out["x"][0][tiny].all()                       # S11 needs no merchant identity


def test_final_partitions_are_fresh_and_never_used_in_development():
    from src.phase5 import study as p5
    from src.phase6 import study as p6
    from src.phase7 import study as p7
    from src.phase8 import study as p8
    from src.phase9 import study as p9
    from src.phase10 import study as st
    assert not set(sim10.FINAL_ONLY_V10) & set(sim10.DEV_KINDS)
    earlier = {p.SIM_FINAL["seed"] for p in (p7, p8, p9)} | {p.SYN_FINAL["seed"] for p in (p7, p8, p9)}
    assert st.SIM_FINAL["seed"] not in earlier | {st.SIM_DEV["seed"]} and st.SYN_FINAL["seed"] not in earlier
    assert st.TF_FINAL_GROUP == 7 and st.TF_FINAL_GROUP not in {0, 1, 2, 3, 4, 5, 6}
    assert set(st.DIAGNOSIS_GROUPS).isdisjoint(st.SELECTION_GROUPS)
    assert st.STRESS_FINAL_SEED not in (p8.STRESS_SEED, p9.STRESS_SEED, st.STRESS_DEV_SEED)
    assert all(f"src/phase10/{n}" in st.study_inputs() for n in ("policy.py", "sequence.py", "data.py", "study.py"))
    assert p5 and p6


@research
def test_phase10_identity_keeps_older_dsis_and_is_tamper_evident(tmp_path):
    from src.phase9 import identity as id9
    from src.phase10 import identity as id10
    assert id10.identity(P9)[0] == id9.identity(P9)[0] == "dsi-c7803bc360cd4b39"
    assert id10.identity(P8)[0] == id9.identity(P8)[0]
    if P10.exists():
        first, document = id10.identity(P10)
        assert first == id10.identity(P10)[0] and document["guard_generation"] == 10
        copy = tmp_path / "b"
        shutil.copytree(P10, copy)
        guard = json.loads((copy / "phase10_guard.json").read_text(encoding="utf-8"))
        guard["options"]["sustained_tiny"] = 99
        (copy / "phase10_guard.json").write_text(json.dumps(guard), encoding="utf-8")
        from src.model_artifacts import write_manifest
        write_manifest(copy)
        assert id10.identity(copy)[0] != first


FEATS = {**{k: 0.0 for k in AUTH_FEATURE_ORDER}, "amount": 20.0, "amount_over_user_avg": .5, "user_avg_amount": 40.0,
         "time_since_prev_txn_min": 600.0, "hour": 12.0, "session_verified": 1.0}


def event(i, serving="ALLOW", wallet="W"):
    return build_event(KEY, user_id=wallet, transaction_id=f"T{i}", ts=T0 + timedelta(minutes=i), amount=20.0,
                       channel="CARD_PRESENT", device_id="D", merchant_id="M", recipient_id=None, recipient_age_days=None,
                       features=FEATS, serving_action=serving, learn=True)


def challengers():
    pairs = [("p8", str(P8)), ("p9", str(P9))]
    return pairs + ([("p10", str(P10))] if P10.exists() else [])


def make(tmp_path=None, **kw):
    from src.phase10.service import create_app
    return create_app(challengers(), ingest_key=INGEST, analyst_key=ANALYST, queue_size=kw.pop("queue_size", 100),
                      state_dir=str(tmp_path) if tmp_path else "", exit_process=kw.pop("exit_process", lambda code: None),
                      **kw)


@research
def test_service_checkpoint_restores_counters_and_suppresses_duplicates_across_restart(tmp_path):
    head, analyst = {"X-Shadow-Key": INGEST}, {"X-Analyst-Key": ANALYST}
    first = make(tmp_path)
    with TestClient(first) as http:
        assert http.post("/v1/events", json=[event(i) for i in range(5)], headers=head).json()["accepted"] == 5
        first.state.drain()
    assert (tmp_path / "shadow-checkpoint.json").exists()        # written at shutdown
    second = make(tmp_path)
    with TestClient(second) as http:
        assert http.post("/v1/events", json=[event(i) for i in range(7)], headers=head).json()["accepted"] == 2
        second.state.drain()
        metrics = http.get("/v1/metrics", headers=analyst).json()
    assert metrics["service"]["restarts"] == 1 and metrics["service"]["duplicates"] == 5
    assert metrics["service"]["received"] == 7 and metrics["counters_restored"] and not metrics["state_restored"]
    assert all(c["processed"] == 7 and c["cold_state_wallets"] == 1 for c in metrics["challengers"].values())


@research
def test_service_dead_letters_revives_worker_and_bounds_its_queue():
    import threading
    head, analyst = {"X-Shadow-Key": INGEST}, {"X-Analyst-Key": ANALYST}
    service = make(queue_size=1)
    with TestClient(service) as http:
        originals = [s.score for s in service.state.systems]
        for system in service.state.systems:
            system.score = lambda evt: (_ for _ in ()).throw(RuntimeError("fault"))
        http.post("/v1/events", json=[event(1)], headers=head)
        service.state.drain()
        metrics = http.get("/v1/metrics", headers=analyst).json()
        assert metrics["service"]["dead_letters"] == 1 and len(metrics["dead_letter_ids"]) == 1
        service.state.stop_worker()
        service.state.drain()
        assert service.state.watchdog_check() is False             # a dead worker is revived in-process
        assert http.get("/v1/metrics", headers=analyst).json()["service"]["worker_restarts"] == 1
        gate = threading.Event()
        for system, original in zip(service.state.systems, originals):
            system.score = lambda evt, original=original: gate.wait(5) and original(evt)
        assert http.post("/v1/events", json=[event(2)], headers=head).status_code == 202   # being scored
        import time
        time.sleep(.2)
        assert http.post("/v1/events", json=[event(3)], headers=head).status_code == 202   # fills the queue
        assert http.post("/v1/events", json=[event(4)], headers=head).status_code == 429
        assert http.post("/v1/events", json=[event(4)], headers=head).status_code == 429   # not marked as seen
        gate.set()
        service.state.drain()
        assert http.post("/v1/events", json=[event(4)], headers=head).json()["accepted"] == 1
        service.state.drain()
        metrics = http.get("/v1/metrics", headers=analyst).json()
    assert metrics["service"]["rejected_queue_full"] == 2 and metrics["service"].get("duplicates", 0) == 0


@research
def test_service_watchdog_exits_on_a_stalled_worker_so_the_container_restarts():
    import threading
    exits, gate = [], threading.Event()
    service = make(exit_process=exits.append, stall_seconds=.05)
    head = {"X-Shadow-Key": INGEST}
    with TestClient(service) as http:
        original = service.state.systems[0].score
        service.state.systems[0].score = lambda evt: gate.wait(5) and original(evt)
        http.post("/v1/events", json=[event(1), event(2)], headers=head)
        import time
        time.sleep(.3)
        assert service.state.watchdog_check() is True
        assert http.get("/health").status_code == 503 and http.get("/ready").status_code == 503
        gate.set()


@research
def test_service_replay_is_deterministic_and_challengers_keep_separate_state():
    head, analyst = {"X-Shadow-Key": INGEST}, {"X-Analyst-Key": ANALYST}
    stream = [event(i, "BLOCK" if i % 7 == 0 else "ALLOW", wallet=f"W{i % 3}") for i in range(30)]
    views = []
    for _ in range(2):
        service = make()
        with TestClient(service) as http:
            http.post("/v1/events", json=stream, headers=head)
            service.state.drain()
            views.append((http.get("/v1/comparison", headers=analyst).json(),
                          {k: {x: v[x] for x in v if x.startswith(("action_", "processed", "rule_family"))}
                           for k, v in http.get("/v1/metrics", headers=analyst).json()["challengers"].items()}))
            states = [s.states for s in service.state.systems]
    assert views[0] == views[1]
    assert all(a is not b for a, b in zip(states, states[1:]))
    assert len({id(next(iter(s.values()))) for s in states}) == len(states)


def test_shadow_service_is_not_imported_by_the_serving_application():
    import ast
    tree = ast.parse((ROOT / "app/main.py").read_text(encoding="utf-8"))
    names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not any(n.startswith("src.phase10") for n in names)
