from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
import pytest

from src.features import AUTH_FEATURE_ORDER
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.phase7 import decision as guard
from src.phase7.sequence import SEQUENCE_FEATURES_V3, SequenceStateV3
from src.phase7.simulation import DEV_KINDS, FINAL_ONLY_V7, simulate, stress_frame, stress_variations
from src.phase7.study import FEATURES, replay_v3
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
    state = SequenceStateV3()
    for ts, amount, channel, device, target, learn, age in events:
        s = state.features(ts, amount, channel, device, target, age)
        state.record(ts, amount, channel, device, target, learn=learn, features=s, recipient_age=age)
    return state.features(*current)


def decide(f, s, risk=.1, probability=.05, specialist=.01, threshold=.8, spec_threshold=.8, floor=.05):
    return guard.decide(f, s, risk, probability, threshold, specialist, spec_threshold, floor)


def fanout(age, amount):
    prior = [(T0 + timedelta(minutes=3 * i), amount, "UPI_WALLET", "D", f"ORG{i}", False, age) for i in range(2)]
    return walk(HISTORY + prior, (T0 + timedelta(minutes=8), amount, "UPI_WALLET", "D", "ORG9", age))


def test_low_exposure_fanout_to_established_payees_is_reviewed_not_blocked():
    s = fanout(1500, 8.0)
    assert s["seq_young_new_payees_60m"] == 0 and s["seq_new_payee_exposure_60m"] == pytest.approx(.24)
    assert decide(base(amount=8.0, is_new_recipient=1), s, risk=.95, specialist=.99).rules == ["S2R_low_exposure_fanout_review"]


@pytest.mark.parametrize("age,amount,familiar", [(30, 8.0, True), (None, 8.0, True), (1500, 40.0, True), (1500, 8.0, False)])
def test_fanout_still_blocks_young_unknown_high_exposure_or_unfamiliar(age, amount, familiar):
    f = base(amount=amount, is_new_recipient=1, **({} if familiar else {"is_new_device": 1}))
    assert decide(f, fanout(age, amount)).rules == ["S2_new_payee_fanout"]


def cnp_burst(amounts, channel="CARD_NOT_PRESENT", history=HISTORY):
    prior = [(T0 + timedelta(seconds=20 * i), a, channel, "D", "CAFE", False, None) for i, a in enumerate(amounts[:-1])]
    return walk(history + prior, (T0 + timedelta(seconds=20 * len(amounts)), amounts[-1], channel, "D", "CAFE"))


def test_varying_tiny_cnp_burst_blocks_even_at_known_merchant():
    s = cnp_burst([.7, 2.4, 1.1, 2.9, 1.6])
    assert decide(base(amount=1.6), s).rules == ["S8_cnp_micro_burst"]


@pytest.mark.parametrize("amounts,channel", [([1.0] * 5, "CARD_NOT_PRESENT"), ([.7, 2.4, 1.1, 2.9, 1.6], "CARD_PRESENT"),
                                             ([.7, 2.4, 1.6], "CARD_NOT_PRESENT")])
def test_retries_card_present_repeats_and_short_bursts_are_not_s8(amounts, channel):
    s = cnp_burst(amounts, channel)
    assert "S8_cnp_micro_burst" not in guard.blocking_rules(base(amount=amounts[-1]), s)


def test_cnp_burst_within_the_wallets_own_baseline_is_not_s8():
    habit = [(T0 - timedelta(hours=20) + timedelta(seconds=20 * i), a, "CARD_NOT_PRESENT", "D", "CAFE", True, None)
             for i, a in enumerate([.9, 2.1, 1.3, 2.8, 1.7, 1.2])]
    s = cnp_burst([.7, 2.4, 1.1, 2.9, 1.6], history=HISTORY + habit)
    assert s["seq_velocity_excess"] < guard.CNP_EXCESS and "S8_cnp_micro_burst" not in guard.blocking_rules(base(amount=1.6), s)


def test_sustained_spike_blocks_only_with_specialist_confirmation():
    spikes = [(T0 - timedelta(hours=5), 500.0, "UPI_WALLET", "D", "KNOWN", False, 400)]
    s = walk(HISTORY + spikes, (T0, 480.0, "UPI_WALLET", "D", "KNOWN", 400))
    f = base(amount=480.0, amount_over_user_avg=4.8)
    assert decide(f, s, specialist=.6).rules == ["S9_sustained_spike"]
    assert decide(f, s, specialist=.35).rules == ["S7_spending_spike_review"]


def test_consistent_card_present_repeat_is_allowed_and_skips_velocity_review():
    repeats = [(T0 + timedelta(seconds=40 * i), 4.0, "CARD_PRESENT", "D", "CAFE", False, None) for i in range(5)]
    s = walk(HISTORY + repeats, (T0 + timedelta(minutes=4), 4.1, "CARD_PRESENT", "D", "CAFE"))
    f = base(amount=4.1, amount_over_user_avg=.04)
    assert s["seq_velocity_excess"] >= guard.VELOCITY_EXCESS
    assert decide(f, s, risk=.95).rules == ["R3_consistent_repeat"] and decide(f, s, risk=.3).action == "ALLOW"
    assert decide(base(amount=4.1, amount_over_user_avg=.04, is_new_device=1, is_new_country=1), s, risk=.95).action == "BLOCK"


def test_review_band_requires_model_agreement():
    s = walk(HISTORY, (T0, 60.0, "CARD_PRESENT", "D", "CAFE"))
    assert decide(base(), s, risk=.6, specialist=.01).action == "ALLOW"
    assert decide(base(), s, risk=.6, specialist=.2).rules == ["score_review_floor"]
    assert decide(base(), s, risk=.6, specialist=float("nan")).rules == ["F1_missing_input"]


def test_explanations_follow_the_decision_path_and_hide_thresholds():
    s = cnp_burst([.7, 2.4, 1.1, 2.9, 1.6])
    f = base(amount=1.6)
    decision = decide(f, s)
    explanation = guard.explain(decision, f, s, risk=.1, probability=.05, specialist=.01)
    assert [step["rule"] for step in explanation["path"]] == decision.rules
    assert set(explanation["path"][0]["evidence"]) == {"seq_cnp_tiny_10m", "seq_amount_cv_10m", "seq_velocity_excess"}
    assert not any(char.isdigit() for char in explanation["customer_message"])


def test_vectorized_guard_matches_scalar_guard():
    frame = pd.concat([replay_v3(simulate(90, 6, "PAR7", (*DEV_KINDS, *FINAL_ONLY_V7), ranges=FINAL_RANGES,
                                          start="2027-01-01")), stress_variations(4, n=15)], ignore_index=True)
    rng = np.random.default_rng(3)
    risk, probability, specialist = (rng.random(len(frame)) for _ in range(3))
    masks = guard.Masks(frame, FEATURES, probability)
    records = frame[FEATURES].to_dict("records")
    for threshold, spec_threshold, floor in ((.6, .6, 0.0), (.8, .8, .05), (.85, .9, .2)):
        block, review = masks.actions(risk, threshold, specialist, spec_threshold, floor)
        actions = np.array([guard.decide({k: r[k] for k in F}, {k: r[k] for k in SEQUENCE_FEATURES_V3}, risk[i],
                                         probability[i], threshold, specialist[i], spec_threshold, floor).action
                            for i, r in enumerate(records)])
        assert np.array_equal(block, actions == "BLOCK") and np.array_equal(review, actions == "REVIEW")


def test_v3_replay_is_label_blind_causal_and_stress_rebuild_exact():
    raw = simulate(45, 9, "LB7", DEV_KINDS, ranges=DEV_RANGES, start="2026-04-01")
    columns = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V3]
    full = replay_v3(raw)
    assert_frame_equal(full[columns], replay_v3(raw.assign(is_fraud=1, fraud_type="X"))[columns])
    cut = raw.timestamp.iloc[len(raw) // 2]
    assert_frame_equal(replay_v3(raw.loc[raw.timestamp.lt(cut)])[columns],
                       full.loc[full.timestamp.lt(cut), columns].reset_index(drop=True))
    assert_frame_equal(stress_frame()[F], shift_cases()[F], check_dtype=False)


def test_phase7_final_only_scenarios_are_unseen_in_development_and_deterministic():
    dev = simulate(len(DEV_KINDS) * 2, 1, "D7", DEV_KINDS, ranges=DEV_RANGES, start="2026-03-01")
    assert set(FINAL_ONLY_V7).isdisjoint(dev.fraud_type)
    final = simulate(len(DEV_KINDS) + 16, 2, "F7", (*DEV_KINDS, *FINAL_ONLY_V7), ranges=FINAL_RANGES, start="2027-01-01")
    assert set(FINAL_ONLY_V7) <= set(final.fraud_type) | {"L_LIMITED_HISTORY"} and set(dev.user_id).isdisjoint(final.user_id)
    assert_frame_equal(final, simulate(len(DEV_KINDS) + 16, 2, "F7", (*DEV_KINDS, *FINAL_ONLY_V7), ranges=FINAL_RANGES,
                                       start="2027-01-01"))


def test_an_ongoing_burst_cannot_raise_its_own_velocity_baseline():
    burst = [(T0 + timedelta(seconds=20 * i), 1.0 + i / 10, "CARD_NOT_PRESENT", "D", "CAFE", True, None) for i in range(6)]
    s = walk(HISTORY + burst, (T0 + timedelta(seconds=140), 1.9, "CARD_NOT_PRESENT", "D", "CAFE"))
    assert s["seq_burst_baseline"] == 0 and s["seq_velocity_excess"] == 6
    later = walk(HISTORY + burst, (T0 + timedelta(minutes=30), 1.9, "CARD_NOT_PRESENT", "D", "CAFE"))
    assert later["seq_burst_baseline"] == 5       # the finished burst now counts as demonstrated behaviour


def test_early_micro_burst_blocks_only_when_the_model_corroborates():
    s = cnp_burst([.7, 2.4, 1.3])
    assert "S8_cnp_micro_burst" not in guard.blocking_rules(base(amount=1.3), s)
    assert decide(base(amount=1.3), s, risk=.75).rules == ["S8B_cnp_micro_burst_corroborated"]
    assert decide(base(amount=1.3), s, risk=.3).action != "BLOCK"
    assert decide(base(amount=1.0), cnp_burst([1.0, 1.0, 1.0]), risk=.75).rules != ["S8B_cnp_micro_burst_corroborated"]
