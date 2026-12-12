from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
import pytest

from src.features import AUTH_FEATURE_ORDER
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.phase8 import decision as guard
from src.phase8.sequence import SEQUENCE_FEATURES_V4, SequenceStateV4
from src.phase8.simulation import DEV_KINDS, FINAL_ONLY_V8, simulate
from src.phase8.study import FEATURES, replay_v4, stress_frame
from src.research_data import shift_cases

T0 = datetime(2026, 5, 1, 12, tzinfo=timezone.utc)
F = [*AUTH_FEATURE_ORDER, "session_verified"]
HISTORY = [(T0 - timedelta(days=d), 100.0, "CARD_PRESENT", "D", "CAFE", True, None) for d in range(6, 0, -1)]


def base(**overrides):
    row = {name: 0 for name in AUTH_FEATURE_ORDER}
    row.update(amount=60.0, hour=12, time_since_prev_txn_min=1.0, user_avg_amount=100.0, amount_over_user_avg=.6,
               session_verified=1)
    row.update(overrides)
    return row


def walk(events, current):
    state = SequenceStateV4()
    for ts, amount, channel, device, target, learn, age in events:
        s = state.features(ts, amount, channel, device, target, age)
        state.record(ts, amount, channel, device, target, learn=learn, features=s, recipient_age=age)
    return state.features(*current)


def decide(f, s, risk=.1, probability=.05, specialist=.01):
    return guard.decide(f, s, risk, probability, .85, specialist, .8, .05)


def burst(amounts, gap, channel="CARD_NOT_PRESENT"):
    prior = [(T0 + timedelta(seconds=gap * i), a, channel, "D", "CAFE", False, None) for i, a in enumerate(amounts[:-1])]
    return walk(HISTORY + prior, (T0 + timedelta(seconds=gap * (len(amounts) - 1)), amounts[-1], channel, "D", "CAFE"))


def test_constant_amount_fast_enumeration_blocks_even_at_known_merchant():
    s = burst([1.0] * 5, 25)
    assert s["seq_amount_cv_10m"] == 0 and s["seq_duplicates_2m"] >= 3
    assert decide(base(amount=1.0), s).rules == ["S10_enumeration"]


@pytest.mark.parametrize("amounts,gap,channel", [([60.0] * 4, 25, "CARD_NOT_PRESENT"), ([1.0] * 5, 25, "CARD_PRESENT"),
                                                 ([1.0, 1.0], 25, "CARD_NOT_PRESENT")])
def test_ordinary_retries_card_present_and_short_runs_are_not_enumeration(amounts, gap, channel):
    s = burst(amounts, gap, channel)
    assert "S10_enumeration" not in guard.blocking_rules(base(amount=amounts[-1]), s)


def test_slow_tiny_cnp_runs_are_reviewed_not_blocked():
    s = burst([1.5, 2.0, .9, 2.6, 1.1], 90)
    decision = decide(base(amount=1.1), s)
    assert decision.action == "REVIEW" and decision.rules[0] == "S10R_enumeration_review"


def fanout(age, amount):
    prior = [(T0 + timedelta(minutes=3 * i), amount, "UPI_WALLET", "D", f"ORG{i}", False, age) for i in range(2)]
    return walk(HISTORY + prior, (T0 + timedelta(minutes=8), amount, "UPI_WALLET", "D", "ORG9", age))


def test_fanout_tiers_block_review_and_allow_only_negligible_established_exposure():
    previous = guard.configure(ALLOW_EXPOSURE=.25)
    try:
        assert decide(base(amount=5.0, is_new_recipient=1), fanout(1500, 5.0)).rules == ["S2A_negligible_established_fanout"]
        assert decide(base(amount=15.0, is_new_recipient=1), fanout(1500, 15.0)).rules == ["S2R_low_exposure_fanout_review"]
        assert decide(base(amount=5.0, is_new_recipient=1), fanout(20, 5.0)).rules == ["S2_new_payee_fanout"]
        assert decide(base(amount=40.0, is_new_recipient=1), fanout(1500, 40.0)).rules == ["S2_new_payee_fanout"]
    finally:
        guard.configure(**previous)


def test_small_transfer_to_established_new_payee_is_reviewed_not_score_blocked():
    s = walk(HISTORY, (T0, 20.0, "UPI_WALLET", "D", "CHARITY", 1500))
    f = base(amount=20.0, amount_over_user_avg=.2, is_new_recipient=1)
    assert decide(f, s, risk=.95, specialist=.95).rules == ["SP_specialist", "R4_established_small_transfer"]
    young = walk(HISTORY, (T0, 20.0, "UPI_WALLET", "D", "MULE", 10))
    assert decide(f, young, risk=.95, specialist=.95).action == "BLOCK"


def test_seven_day_spike_memory_is_selectable():
    early = [(T0 - timedelta(days=d), 100.0, "CARD_PRESENT", "D", "CAFE", True, None) for d in range(12, 6, -1)]
    spikes = [(T0 - timedelta(days=4), 500.0, "UPI_WALLET", "D", "KNOWN", False, 400)]
    s = walk(early + spikes, (T0, 480.0, "UPI_WALLET", "D", "KNOWN", 400))
    f = base(amount=480.0, amount_over_user_avg=4.8)
    assert s["seq_spikes_72h"] == 0 and s["seq_spikes_7d"] == 1
    assert decide(f, s, specialist=.6).action != "BLOCK"
    previous = guard.configure(SPIKE_FEATURE="seq_spikes_7d")
    try:
        assert decide(f, s, specialist=.6).rules == ["S9_sustained_spike"]
    finally:
        guard.configure(**previous)


def test_step_up_is_reserved_and_never_returned():
    assert "STEP_UP_AUTHENTICATION" in guard.RESERVED_ACTIONS and "STEP_UP_AUTHENTICATION" not in guard.ACTIONS


@pytest.mark.parametrize("constants", [dict(CADENCE_2M=3, ALLOW_EXPOSURE=0.0, SPIKE_FEATURE="seq_spikes_72h", ENUM_RISK=2.0),
                                       dict(CADENCE_2M=2, ALLOW_EXPOSURE=.25, SPIKE_FEATURE="seq_spikes_7d", ENUM_RISK=.7)])
def test_vectorized_guard_matches_scalar_guard(constants):
    previous = guard.configure(**constants)
    try:
        frame = replay_v4(simulate(90, 7, "PAR8", (*DEV_KINDS, *FINAL_ONLY_V8), ranges=FINAL_RANGES, start="2027-01-01"))
        rng = np.random.default_rng(5)
        risk, probability, specialist = (rng.random(len(frame)) for _ in range(3))
        masks = guard.Masks(frame, FEATURES, probability)
        records = frame[FEATURES].to_dict("records")
        for threshold, spec_threshold, floor in ((.75, .7, 0.0), (.85, .9, .05)):
            block, review = masks.actions(risk, threshold, specialist, spec_threshold, floor)
            actions = np.array([guard.decide({k: r[k] for k in F}, {k: r[k] for k in SEQUENCE_FEATURES_V4}, risk[i],
                                             probability[i], threshold, specialist[i], spec_threshold, floor).action
                                for i, r in enumerate(records)])
            assert np.array_equal(block, actions == "BLOCK") and np.array_equal(review, actions == "REVIEW")
    finally:
        guard.configure(**previous)


def test_v4_replay_is_label_blind_and_final_types_unseen():
    raw = simulate(40, 3, "LB8", DEV_KINDS, ranges=DEV_RANGES, start="2026-04-01")
    columns = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V4]
    assert_frame_equal(replay_v4(raw)[columns], replay_v4(raw.assign(is_fraud=1, fraud_type="X"))[columns])
    assert set(FINAL_ONLY_V8).isdisjoint(raw.fraud_type)
    assert_frame_equal(stress_frame()[F], shift_cases()[F], check_dtype=False)


def test_corroborated_slow_enumeration_blocks_only_above_the_risk_bar():
    s = burst([1.5, 2.0, .9, 2.6, 1.1], 90)
    previous = guard.configure(ENUM_RISK=.7)
    try:
        assert decide(base(amount=1.1), s, risk=.75).rules == ["S10B_enumeration_corroborated"]
        assert decide(base(amount=1.1), s, risk=.5).action == "REVIEW"
    finally:
        guard.configure(**previous)
