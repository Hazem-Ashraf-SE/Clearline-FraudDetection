from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
import pytest

from src.features import AUTH_FEATURE_ORDER
from src.phase6 import decision as guard
from src.phase6.sequence import SEQUENCE_FEATURES_V2, SequenceStateV2
from src.phase6.simulation import DEV_KINDS, FINAL_ONLY_V6, simulate, stress_frame, stress_variations
from src.phase6.study import replay_v2
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.research_data import shift_cases

T0 = datetime(2026, 5, 1, 12, tzinfo=timezone.utc)
FEATURES = [*AUTH_FEATURE_ORDER, "session_verified"]


def base(**overrides):
    row = {name: 0 for name in AUTH_FEATURE_ORDER}
    row.update(amount=60.0, hour=12, time_since_prev_txn_min=1.0, user_avg_amount=100.0, amount_over_user_avg=.6,
               session_verified=1)
    row.update(overrides)
    return row


def walk(events, current):
    state = SequenceStateV2()
    for ts, amount, channel, device, target, learn in events:
        s = state.features(ts, amount, channel, device, target)
        state.record(ts, amount, channel, device, target, learn=learn, features=s)
    return state.features(*current)


HISTORY = [(T0 - timedelta(days=d), 80.0, "CARD_PRESENT", "D", "CAFE", True) for d in range(6, 0, -1)]


def test_numpy_scores_are_valid_inputs_not_missing():
    s = walk(HISTORY, (T0, 30.0, "CARD_PRESENT", "D", "CAFE"))
    decision = guard.decide(base(), s, np.float64(.1), np.float32(.05), .7, np.float32(.1), .9)
    assert decision.action == "ALLOW"
    assert guard.decide(base(), s, .1, float("nan"), .7).rules == ["F1_missing_input"]


def test_purchases_at_known_merchants_are_not_probes():
    known = [(T0 + timedelta(minutes=i), 4.0, "CARD_PRESENT", "D", "CAFE", False) for i in range(3)]
    s = walk(HISTORY + known, (T0 + timedelta(minutes=5), 70.0, "UPI_WALLET", "D", "NEW-FRIEND"))
    assert s["seq_small_probes_10m"] == 3 and s["seq_unknown_probes_10m"] == 0
    assert "S1_unknown_probes_then_new_payee" not in guard.security_rules(base(is_new_recipient=1), s)
    unknown = [(T0 + timedelta(minutes=i), 4.0, "CARD_NOT_PRESENT", "D", f"RANDOM{i}", False) for i in range(3)]
    s = walk(HISTORY + unknown, (T0 + timedelta(minutes=5), 70.0, "UPI_WALLET", "D", "NEW-PAYEE"))
    assert guard.decide(base(is_new_recipient=1), s, .1, .1, .7).rules == ["S1_unknown_probes_then_new_payee"]


@pytest.mark.parametrize("country,verified,failures,blocked", [
    (1, 0, 0, True), (0, 0, 1, True), (1, 1, 1, True), (1, 0, 2, True), (1, 1, 0, False), (0, 0, 0, False)])
def test_new_device_new_payee_needs_two_corroborating_signals(country, verified, failures, blocked):
    s = walk(HISTORY, (T0, 300.0, "WIRE_TRANSFER", "NEW-DEVICE", "NEW-PAYEE"))
    f = base(is_new_device=1, is_new_country=country, session_verified=verified, failed_auth_15m=failures)
    assert (guard.decide(f, s, .1, .1, .7).rules == ["S5_new_device_new_payee"]) is blocked


def test_trusted_new_payee_score_block_becomes_review_but_probes_or_spikes_do_not():
    s = walk(HISTORY, (T0, 90.0, "UPI_WALLET", "D", "NEW-FRIEND"))
    assert guard.decide(base(is_new_recipient=1, amount_over_user_avg=1.1), s, .9, .5, .7).rules == ["R2_trusted_new_payee"]
    big = walk(HISTORY + [(T0 - timedelta(hours=5), 400.0, "UPI_WALLET", "D", "X", False)],
               (T0, 400.0, "UPI_WALLET", "D", "NEW-FRIEND"))
    assert big["seq_spikes_72h"] == 1 and big["seq_spike_ratio"] == 5.0
    assert guard.decide(base(is_new_recipient=1, amount_over_user_avg=5), big, .9, .5, .7).action == "BLOCK"
    assert guard.decide(base(is_new_recipient=1, amount_over_user_avg=5), big, .3, .2, .7, .4, .9).rules == [
        "S7_spending_spike_review"]
    assert guard.decide(base(is_new_recipient=1, amount_over_user_avg=5), big, .3, .2, .7, .1, .9).action == "ALLOW"


def test_specialist_blocks_only_with_corroboration():
    s = walk(HISTORY, (T0, 30.0, "CARD_PRESENT", "D", "NEW-SHOP"))
    assert guard.decide(base(), s, .2, .1, .7, .95, .7).rules == ["SP_specialist_review"]
    assert guard.decide(base(), s, .5, .1, .7, .95, .7).rules == ["SP_specialist"]


def test_repeats_to_one_new_payee_are_not_fanout():
    repeats = [(T0 + timedelta(minutes=i), 50.0, "UPI_WALLET", "D", "ONE-NEW", False) for i in range(4)]
    s = walk(HISTORY + repeats, (T0 + timedelta(minutes=5), 50.0, "UPI_WALLET", "D", "ONE-NEW"))
    assert s["seq_new_transfer_targets_60m"] == 0
    others = [(T0 + timedelta(minutes=i), 50.0, "UPI_WALLET", "D", f"NEW{i}", False) for i in range(2)]
    s = walk(HISTORY + others, (T0 + timedelta(minutes=5), 50.0, "UPI_WALLET", "D", "NEW9"))
    assert s["seq_new_transfer_targets_60m"] == 2


def test_same_payee_escalation_is_reviewed():
    known = HISTORY + [(T0 - timedelta(hours=12), 90.0, "UPI_WALLET", "D", "KNOWN", True)]
    ramp = [(T0 + timedelta(minutes=i), 100.0 * 2 ** i, "UPI_WALLET", "D", "KNOWN", False) for i in range(2)]
    s = walk(known + ramp, (T0 + timedelta(minutes=3), 400.0, "UPI_WALLET", "D", "KNOWN"))
    assert s["seq_same_target_escalation"] == 2.0
    assert guard.decide(base(amount=400.0, amount_over_user_avg=4), s, .2, .1, .7).rules == ["S6_payee_escalation_review"]


def test_vectorized_guard_matches_scalar_guard():
    frame = pd.concat([replay_v2(simulate(60, 5, "PAR", (*DEV_KINDS, *FINAL_ONLY_V6), ranges=FINAL_RANGES,
                                          start="2027-01-01")), stress_variations(3, n=20)], ignore_index=True)
    rng = np.random.default_rng(2)
    risk, probability, spec = (rng.random(len(frame)) for _ in range(3))
    records = frame[[*FEATURES, *SEQUENCE_FEATURES_V2]].to_dict("records")
    masks = guard.Masks(records, probability, frame[[*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V2]].to_numpy(float))
    for threshold, spec_threshold in ((.5, None), (.65, .8), (.9, .5)):
        block, review = masks.actions(risk, threshold, spec, spec_threshold)
        actions = np.array([guard.decide({k: r[k] for k in FEATURES}, {k: r[k] for k in SEQUENCE_FEATURES_V2},
                                         risk[i], probability[i], threshold, spec[i], spec_threshold).action
                            for i, r in enumerate(records)])
        assert np.array_equal(block, actions == "BLOCK") and np.array_equal(review, actions == "REVIEW")


def test_v2_replay_is_label_blind_and_stress_rebuild_is_exact():
    raw = simulate(40, 8, "LB", DEV_KINDS, ranges=DEV_RANGES, start="2026-04-01")
    columns = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V2]
    assert_frame_equal(replay_v2(raw)[columns], replay_v2(raw.assign(is_fraud=1, fraud_type="X"))[columns])
    assert_frame_equal(stress_frame()[FEATURES], shift_cases()[FEATURES], check_dtype=False)


def test_phase6_final_only_types_are_absent_from_development_simulation():
    dev = simulate(len(DEV_KINDS) * 2, 1, "D6", DEV_KINDS, ranges=DEV_RANGES, start="2026-03-01")
    assert set(FINAL_ONLY_V6).isdisjoint(dev.fraud_type)
    final = simulate(len(DEV_KINDS) + 8, 2, "F6", (*DEV_KINDS, *FINAL_ONLY_V6), ranges=FINAL_RANGES, start="2027-01-01")
    assert set(FINAL_ONLY_V6) & set(final.fraud_type) and set(dev.user_id).isdisjoint(final.user_id)
