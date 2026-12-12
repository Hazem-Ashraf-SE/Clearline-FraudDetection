"""Phase 10 point-in-time replay (v5 sequence features) and missing-signal transforms.

``replay_v5`` follows ``src.phase8.study.sequence_pass`` exactly (each timestamp batch is
scored before any of its attempts is admitted, with the same label-blind admission
rule) but uses ``SequenceStateV5``. The v4 columns are identical to Phase 8/9 (tested).
"""
from itertools import groupby

import numpy as np
import pandas as pd

from src.features import AUTH_FEATURE_ORDER, can_learn
from src.phase5.sequence import target_of
from src.phase10.sequence import SEQUENCE_FEATURES_V5, SequenceStateV5
from src.research_data import replay
from src.risk_engine import FLAG_THRESHOLD, risky_authentication, rule_heuristic_score, takeover_pattern

FEATURES = [*AUTH_FEATURE_ORDER, "session_verified", *SEQUENCE_FEATURES_V5]
# Explicit missing-signal classes (Phase 10 data contract addendum; see the report §8).
SIGNAL_CLASS = {
    "recipient_age_days": "critical",      # transfer risk tiers and payee maturity
    "device_id": "critical",               # takeover and unfamiliar-context rules
    "merchant_id": "important",            # same-merchant counts and micro relationship
    "ip_address": "optional",              # one rule-score increment
    "recipient_country": "contextual",
}


def sequence_pass(replayed, raw):
    lookup = raw.set_index("transaction_id")[["channel", "device_id", "merchant_id", "recipient_id", "recipient_age_days"]]
    rows = pd.concat([replayed.reset_index(drop=True), lookup.loc[replayed.transaction_id].reset_index(drop=True)], axis=1)
    states, output = {}, []
    for _, batch in groupby(rows.to_dict("records"), key=lambda row: row["timestamp"]):
        pending = []
        for row in batch:
            state = states.setdefault(row["user_id"], SequenceStateV5())
            target = target_of(row["channel"], row["recipient_id"] or None, row["merchant_id"] or None)
            age = int(row["recipient_age_days"]) if row["recipient_id"] and row["recipient_age_days"] != "" else None
            seq = state.features(row["timestamp"], row["amount"], row["channel"], row["device_id"], target, age)
            allowed = not (takeover_pattern(row) or risky_authentication(row)
                           or rule_heuristic_score(row)[0] >= FLAG_THRESHOLD)
            pending.append((state, row, target, seq, age, bool(row["session_verified"]) and allowed and can_learn(row)))
            output.append(seq)
        for state, row, target, seq, age, learn in pending:
            state.record(row["timestamp"], row["amount"], row["channel"], row["device_id"], target, learn=learn,
                         features=seq, recipient_age=age)
    return pd.concat([replayed.reset_index(drop=True), pd.DataFrame(output)], axis=1)


def replay_v5(raw):
    return sequence_pass(replay(raw), raw.fillna(""))


def withhold(raw, signals, rng=None, share=1.0):
    """Remove signals from the *raw* stream before replay (the scorer never sees them).

    Device context that is unavailable cannot be recognised as familiar: each affected
    attempt gets a one-off device identifier. Merchant and recipient age become empty.
    """
    out = raw.copy()
    out["recipient_age_days"] = out.recipient_age_days.astype(object)
    rng = rng or np.random.default_rng(0)
    rows = rng.random(len(out)) < share
    for signal in signals:
        if signal == "recipient_age_days":
            out.loc[rows & out.recipient_id.ne(""), "recipient_age_days"] = ""
        elif signal == "merchant_id":
            out.loc[rows, "merchant_id"] = ""
        elif signal == "device_id":
            out.loc[rows, "device_id"] = [f"UNKNOWN-{i}" for i in np.flatnonzero(rows)]
        else:
            raise ValueError(signal)
    return out
