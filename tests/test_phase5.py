from datetime import datetime, timedelta, timezone
from time import perf_counter

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
import pytest

from src.features import AUTH_FEATURE_ORDER
from src.phase5 import decision as guard
from src.phase5.sequence import SEQUENCE_FEATURES, SequenceState
from src.phase5.simulation import DEV_FRAUD, DEV_LEGIT, FINAL_ONLY, simulate, stress_frame, stress_variations
from src.phase5.study import Masks, replay_with_sequence, sim_group, tf_group
from src.phase5.tabformer import to_wallet_schema
from src.research_data import replay, shift_cases

T0 = datetime(2026, 5, 1, 12, tzinfo=timezone.utc)


def small_sim():
    return simulate(45, 3, "UNIT")


def base_features(**overrides):
    row = {name: 0 for name in AUTH_FEATURE_ORDER}
    row.update(amount=60.0, hour=12, time_since_prev_txn_min=1.0, user_avg_amount=100.0, amount_over_user_avg=.6,
               session_verified=1)
    row.update(overrides)
    return row


def sequence_for(events, current):
    state = SequenceState()
    for ts, amount, channel, device, target, learn in events:
        s = state.features(ts, amount, channel, device, target)
        state.record(ts, amount, channel, device, target, learn=learn, features=s)
    return state.features(*current)


def test_rebuilt_stress_cases_reproduce_original_features_exactly():
    columns = [*AUTH_FEATURE_ORDER, "session_verified"]
    assert_frame_equal(stress_frame()[columns], shift_cases()[columns], check_dtype=False)


def test_sequence_features_are_causal_and_label_blind():
    raw = small_sim()
    full = replay_with_sequence(raw)
    flipped = replay_with_sequence(raw.assign(is_fraud=1 - raw.is_fraud, fraud_type="FLIP"))
    columns = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES]
    assert_frame_equal(full[columns], flipped[columns])
    cut = raw.timestamp.iloc[len(raw) // 2]
    prefix = replay_with_sequence(raw.loc[raw.timestamp.lt(cut)])
    assert_frame_equal(prefix[columns], full.loc[full.timestamp.lt(cut), columns].reset_index(drop=True))
    assert_frame_equal(full[AUTH_FEATURE_ORDER], replay(raw)[AUTH_FEATURE_ORDER])  # training-serving parity


def test_unlearned_attempts_never_become_known_targets_or_baseline():
    events = [(T0 + timedelta(seconds=30 * i), 4.0, "CARD_PRESENT", "D", "M1", False) for i in range(6)]
    seq = sequence_for(events, (T0 + timedelta(minutes=4), 4.0, "CARD_PRESENT", "D", "M1"))
    assert seq["seq_target_new"] == 1 and seq["seq_burst_baseline"] == 0 and seq["seq_velocity_excess"] == 6
    assert seq["seq_same_target_10m"] == 6 and seq["seq_duplicates_2m"] == 2  # attempts at 120 s and 150 s


@pytest.mark.parametrize("amount,probes,device", [(25, 2, "D"), (63, 3, "D"), (480, 5, "NEW"), (2000, 4, "D")])
def test_probe_then_new_payee_is_blocked_across_amounts_and_devices(amount, probes, device):
    events = [(T0 - timedelta(days=d), 80.0, "CARD_PRESENT", "D", "KNOWN", True) for d in range(5, 0, -1)]
    events += [(T0 + timedelta(seconds=40 * i), 3.0, "CARD_NOT_PRESENT", device, None, False) for i in range(probes)]
    seq = sequence_for(events, (T0 + timedelta(minutes=5), float(amount), "UPI_WALLET", device, "NEW-PAYEE"))
    f = base_features(amount=float(amount), is_new_recipient=1, is_new_device=int(device == "NEW"))
    assert guard.decide(f, seq, risk=.1, probability=.01, threshold=.7).action == "BLOCK"


def test_trusted_session_fanout_is_not_trusted():
    events = [(T0 - timedelta(days=d), 80.0, "UPI_WALLET", "D", "KNOWN", True) for d in range(5, 0, -1)]
    events += [(T0 + timedelta(minutes=9 * i), 70.0, "UPI_WALLET", "D", f"NEW{i}", False) for i in range(2)]
    seq = sequence_for(events, (T0 + timedelta(minutes=25), 75.0, "UPI_WALLET", "D", "NEW9"))
    decision = guard.decide(base_features(is_new_recipient=1), seq, risk=.05, probability=.01, threshold=.7)
    assert decision.action == "BLOCK" and decision.rules == ["S2_new_payee_fanout"]


def test_familiar_repeat_to_known_target_is_reviewed_or_allowed_never_blocked_by_score():
    history = [(T0 - timedelta(days=d), 9.0, "CARD_PRESENT", "D", "TRANSIT", True) for d in range(6, 0, -1)]
    habit = [(T0 - timedelta(days=1, minutes=-i), 3.0, "CARD_PRESENT", "D", "TRANSIT", True) for i in range(6)]
    burst = [(T0 + timedelta(seconds=40 * i), 3.0, "CARD_PRESENT", "D", "TRANSIT", False) for i in range(5)]
    f = base_features(amount=3.0, amount_over_user_avg=.4, txns_last_10min=5)
    within = sequence_for(history + habit + burst, (T0 + timedelta(minutes=4), 3.0, "CARD_PRESENT", "D", "TRANSIT"))
    assert within["seq_velocity_excess"] == 0
    assert guard.decide(f, within, risk=.95, probability=.6, threshold=.7).action == "ALLOW"
    assert guard.decide(f, within, risk=.95, probability=.99, threshold=.7).action == "REVIEW"
    beyond = sequence_for(history + burst, (T0 + timedelta(minutes=4), 3.0, "CARD_PRESENT", "D", "TRANSIT"))
    assert guard.decide(f, beyond, risk=.95, probability=.6, threshold=.7).action == "REVIEW"
    unfamiliar = base_features(amount=3.0, amount_over_user_avg=.4, is_new_device=1)
    assert guard.decide(unfamiliar, within, risk=.95, probability=.6, threshold=.7).action == "BLOCK"


def test_missing_or_non_finite_inputs_fall_back_to_review():
    seq = sequence_for([], (T0, 10.0, "CARD_PRESENT", "D", "M"))
    for broken in (float("nan"), None, float("inf")):
        assert guard.decide(base_features(amount_zscore=broken), seq, .1, .1, .7).rules == ["F1_missing_input"]
    assert guard.decide(base_features(), seq, float("nan"), .1, .7).action == "REVIEW"


def test_vectorized_policy_matches_scalar_decisions():
    frame = pd.concat([replay_with_sequence(small_sim()), stress_frame(), stress_variations(5, n=30)], ignore_index=True)
    rng = np.random.default_rng(8)
    risk, probability = rng.random(len(frame)), rng.random(len(frame))
    masks = Masks(frame, probability)
    records = frame.to_dict("records")
    for threshold in (.45, .62, .9):
        block, review = masks.actions(risk, threshold)
        actions = [guard.decide({k: r[k] for k in (*AUTH_FEATURE_ORDER, "session_verified")},
                                {k: r[k] for k in SEQUENCE_FEATURES}, risk[i], probability[i], threshold).action
                   for i, r in enumerate(records)]
        assert np.array_equal(block, np.array(actions) == "BLOCK")
        assert np.array_equal(review, np.array(actions) == "REVIEW")


def test_simulation_is_deterministic_and_final_scenarios_are_unseen_in_development():
    first, again = simulate(30, 9, "DET"), simulate(30, 9, "DET")
    assert_frame_equal(first, again)
    dev, final = simulate(len(DEV_LEGIT + DEV_FRAUD) * 3, 1, "D"), simulate(60, 2, "F", final=True)
    assert set(FINAL_ONLY).isdisjoint(dev.fraud_type) and set(FINAL_ONLY) & set(final.fraud_type)
    assert set(dev.user_id).isdisjoint(final.user_id) and set(dev.merchant_id).isdisjoint(set(final.merchant_id) - {""})
    assert dev.loc[dev.fraud_type.str.startswith("F_"), "is_fraud"].eq(1).all()
    assert dev.loc[~dev.fraud_type.str.startswith("F_"), "is_fraud"].eq(0).all()


def test_partitions_are_customer_disjoint():
    users = [f"U{i}" for i in range(3000)]
    sims = {g: {u for u in users if sim_group(u) == g} for g in range(5)}
    assert sum(map(len, sims.values())) == len(users)
    tf = {u for u in users if tf_group(u) == 0}
    assert tf.isdisjoint({u for u in users if tf_group(u) in (1, 2)})


def test_tabformer_adapter_maps_only_observed_fields():
    raw = pd.DataFrame({"User": [7, 7, 7], "Year": 2019, "Month": 3, "Day": 1, "Time": ["10:00", "10:01", "10:02"],
                        "Amount": ["$12.50", "$-12.50", "$80.00"],
                        "Use Chip": ["Chip Transaction", "Chip Transaction", "Online Transaction"],
                        "Merchant Name": [11, 11, 12], "Errors?": [pd.NA, pd.NA, "Insufficient Balance"],
                        "Is Fraud?": ["No", "No", "Yes"]})
    out = to_wallet_schema(raw)
    assert len(out) == 2 and out.amount.tolist() == [12.5, 80.0]
    assert out.channel.tolist() == ["CARD_PRESENT", "CARD_NOT_PRESENT"] and out.device_id.nunique() == 1
    assert out.country.eq("XX").all() and out.recipient_id.eq("").all() and out.is_fraud.tolist() == [0, 1]


def test_audit_record_excludes_customer_data():
    record = guard.audit_record(guard.Decision("BLOCK", ["S1_probe_then_new_payee"]), model_version="v",
                                risk=.9, probability=.8, threshold=.7)
    assert set(record) == {"model_version", "action", "rules", "risk_score", "fraud_probability", "threshold"}


def test_sequence_and_guard_latency_and_large_replay():
    state, timings = SequenceState(), []
    for i in range(2000):
        ts = T0 + timedelta(seconds=20 * i)
        begin = perf_counter()
        s = state.features(ts, 5.0 + i % 3, "CARD_PRESENT", "D", f"M{i % 4}")
        state.record(ts, 5.0, "CARD_PRESENT", "D", f"M{i % 4}", learn=i % 2 == 0, features=s)
        guard.decide(base_features(), s, .5, .5, .7)
        timings.append(perf_counter() - begin)
    assert np.quantile(timings, .95) < .005 and len(state.recent) <= 181
    frame = replay_with_sequence(simulate(160, 4, "BIG"))
    assert len(frame) > 5000 and np.isfinite(frame[SEQUENCE_FEATURES].to_numpy(float)).all()
