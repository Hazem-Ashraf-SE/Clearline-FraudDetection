import io
import pickle

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
import pytest

from src.external_data import (
    HANDBOOK_COLUMNS, HANDBOOK_DIR, RestrictedUnpickler, handbook_to_wallet_schema, read_handbook_day,
)
from src.features import AUTH_FEATURE_ORDER
from src.model_evaluation import RuleSignals
from src.phase4_study import (
    HB_TEST_START, HB_TRAIN_TYPES, choose_joint_threshold, handbook_development, handbook_test, hb_held_out,
)
from src.research_data import replay


def handbook_rows(fraud=0, scenario=0):
    times = pd.to_datetime(["2018-04-01 10:00:00", "2018-04-01 10:03:00", "2018-04-02 12:00:00",
                            "2018-04-03 09:30:00", "2018-04-03 09:30:00"])
    return pd.DataFrame({
        "TRANSACTION_ID": range(5), "TX_DATETIME": times, "CUSTOMER_ID": [7, 7, 7, 8, 7],
        "TERMINAL_ID": [1, 2, 3, 4, 5], "TX_AMOUNT": [20.5, 31.0, 0.0, 44.0, 150.0],
        "TX_TIME_SECONDS": 0, "TX_TIME_DAYS": 0, "TX_FRAUD": fraud, "TX_FRAUD_SCENARIO": scenario,
    })[HANDBOOK_COLUMNS]


class Payload:
    def __reduce__(self):
        return (print, ("executed",))


def test_external_pickles_cannot_resolve_arbitrary_callables():
    with pytest.raises(pickle.UnpicklingError, match="Refusing"):
        RestrictedUnpickler(io.BytesIO(pickle.dumps(Payload()))).load()
    day = HANDBOOK_DIR / "2018-04-01.pkl"
    if day.exists():  # downloaded data is optional for CI
        frame = read_handbook_day(day)
        assert list(frame.columns) == HANDBOOK_COLUMNS and len(frame) > 0


def test_handbook_adapter_invents_no_identity_signal_and_ignores_labels():
    honest = replay(handbook_to_wallet_schema(handbook_rows()))
    flipped = replay(handbook_to_wallet_schema(handbook_rows(fraud=1, scenario=3)))
    columns = [*AUTH_FEATURE_ORDER, "session_verified"]
    assert_frame_equal(honest[columns], flipped[columns])
    assert len(honest) == 4  # the zero-amount record is not an authorizable payment
    for name in ("is_new_device", "is_new_country", "is_channel_switch", "is_new_recipient",
                 "is_new_overseas_recipient", "is_recent_recipient", "is_new_ip", "recent_location_change"):
        assert honest[name].eq(0).all(), name
    assert set(flipped.fraud_type) == {"HB_S3"}


def test_handbook_partitions_are_customer_and_time_disjoint():
    users = [f"HB-C{i}" for i in range(400)]
    stamps = pd.date_range("2018-04-01", "2018-09-30", periods=len(users) * 3, tz="UTC")
    frame = pd.DataFrame({"user_id": np.repeat(users, 3), "timestamp": stamps, "is_fraud": 0,
                          "fraud_type": np.tile(["NONE", "HB_S2", "HB_S3"], len(users))})
    parts, test = handbook_development(frame), handbook_test(frame)
    assert test.user_id.map(hb_held_out).all() and test.timestamp.ge(HB_TEST_START).all()
    for name in ("train", "calibration", "validation"):
        assert not parts[name].user_id.map(hb_held_out).any()
        assert parts[name].fraud_type.isin(HB_TRAIN_TYPES).all()
        assert parts[name].timestamp.lt(HB_TEST_START).all()
    assert parts["train"].timestamp.max() < parts["calibration"].timestamp.min()


def test_joint_threshold_respects_budget_in_every_domain():
    rng = np.random.default_rng(3)
    domains = []
    for size in (400, 4000):
        frame = pd.DataFrame({name: 0 for name in AUTH_FEATURE_ORDER}, index=range(size)).assign(
            session_verified=1, amount=50.0, amount_over_user_avg=1.0, hour=12, time_since_prev_txn_min=600.0,
            is_fraud=(rng.random(size) < .05).astype(int))
        scores = np.clip(rng.normal(.3 + .5 * frame.is_fraud, .12), 0, 1)
        domains.append((frame, scores, RuleSignals.from_frame(frame[[*AUTH_FEATURE_ORDER, "session_verified"]])))
    choice = choose_joint_threshold(domains)
    assert choice["budget_met"] and max(choice["validation_fpr_by_domain"]) <= .005
