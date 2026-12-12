"""Phase 7 simulation, adversarial scenarios and stress builders (SIMULATION EVIDENCE ONLY).

Phase 6's final-only types are now known and move into development. Eight new
types are held back for the Phase 7 final evaluation. They include deliberate
attempts to evade the new Phase 7 rules (``ADVERSARIAL``):

* F_FANOUT_ESTABLISHED: ordinary amounts to aged mule accounts (tests the S2 maturity test)
* F_FANOUT_ESTABLISHED_SMALL: tiny amounts to aged accounts (expected to be reviewed, not blocked)
* F_CNP_TEST_CONSTANT: constant-amount card testing at a known merchant (evades S8's variation test)
* F_TRUSTED_SINGLE_SPIKE: one large transfer to a known payee, with no earlier spike (S9 needs one)
* F_MIXED_SEQUENCE: ordinary purchases, then transfers to two young new payees
* L_INAPP_MICRO: legitimate card-not-present micro-purchases at a known merchant (S8 collateral)
* L_NEW_ESTABLISHED_BILLERS: legitimate setup of several new, established billers (S2 collateral)
* L_LIMITED_HISTORY: wallets with one day of history making ordinary payments
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from src.features import UserState
from src.phase5 import simulation as v5
from src.phase5.sequence import target_of
from src.phase6 import simulation as v6
from src.phase7.sequence import SequenceStateV3
from src.synthetic import CAIRO, HOME

DEV_KINDS = (*v6.DEV_KINDS, *v6.FINAL_ONLY_V6)
FINAL_ONLY_V7 = ("L_INAPP_MICRO", "L_NEW_ESTABLISHED_BILLERS", "L_LIMITED_HISTORY", "F_FANOUT_ESTABLISHED",
                 "F_FANOUT_ESTABLISHED_SMALL", "F_CNP_TEST_CONSTANT", "F_TRUSTED_SINGLE_SPIKE", "F_MIXED_SEQUENCE")
ADVERSARIAL = ("F_FANOUT_ESTABLISHED", "F_FANOUT_ESTABLISHED_SMALL", "F_CNP_TEST_CONSTANT", "F_TRUSTED_SINGLE_SPIKE")


def episode(wallet, kind, t, ranges):
    rng, w = wallet.rng, wallet
    if kind not in FINAL_ONLY_V7:
        return v6.episode(wallet, kind, t, ranges)
    fraud = int(kind.startswith("F_"))
    add = lambda *a, **k: w.add(*a, label=fraud, kind=kind, **k)  # noqa: E731
    if kind == "L_INAPP_MICRO":
        merchant = rng.choice(w.merchants)
        for _ in range(rng.integers(3, 8)):
            add(t, rng.choice([.99, 1.99, 2.99, 4.99]), "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(20, 120)))
    elif kind == "L_NEW_ESTABLISHED_BILLERS":
        for _ in range(rng.integers(3, 5)):
            add(t, w.amount(rng.uniform(.5, 1.2)), "UPI_WALLET", recipient=f"{w.uid}-B{rng.integers(1e6)}",
                age=int(rng.integers(400, 3000)))
            t += timedelta(minutes=float(rng.uniform(2, 9)))
    elif kind == "L_LIMITED_HISTORY":
        for _ in range(rng.integers(1, 4)):
            if rng.random() < .6:
                add(t, w.amount(.8), "CARD_PRESENT", merchant=rng.choice(w.merchants))
            else:
                add(t, w.amount(1.0), "UPI_WALLET", recipient=rng.choice(w.payees))
            t += timedelta(hours=float(rng.uniform(1, 30)))
    elif kind in ("F_FANOUT_ESTABLISHED", "F_FANOUT_ESTABLISHED_SMALL"):
        scale = (.4, 1.0) if kind == "F_FANOUT_ESTABLISHED" else (.05, .15)
        for _ in range(rng.integers(3, 6)):
            add(t, w.amount(rng.uniform(*scale)), "UPI_WALLET", recipient=f"X-{rng.integers(1e9)}",
                age=int(rng.integers(400, 3000)))
            t += timedelta(minutes=float(rng.uniform(1, 10)))
    elif kind == "F_CNP_TEST_CONSTANT":
        merchant = rng.choice(w.merchants)
        value = float(rng.choice([1.0, 2.0, .5]))
        for _ in range(rng.integers(5, 11)):
            add(t, value, "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(5, 45)))
    elif kind == "F_TRUSTED_SINGLE_SPIKE":
        add(t, w.amount(rng.uniform(4, 8)), "UPI_WALLET", recipient=rng.choice(w.payees))
    elif kind == "F_MIXED_SEQUENCE":
        for _ in range(2):
            w.add(t, w.amount(.8), "CARD_PRESENT", merchant=rng.choice(w.merchants))   # the owner's own purchases
            t += timedelta(minutes=float(rng.uniform(2, 10)))
        for _ in range(2):
            add(t, w.amount(rng.uniform(.5, 1.5)), "UPI_WALLET", recipient=f"X-{rng.integers(1e9)}",
                age=int(rng.integers(0, 60)))
            t += timedelta(minutes=float(rng.uniform(2, 8)))


def simulate(n_wallets, seed, prefix, kinds, *, ranges, start):
    rng = np.random.default_rng(seed)
    pool = [f"{prefix}-M{k}" for k in range(4000)]
    events = []
    for index in range(n_wallets):
        wallet = v5.Wallet(f"{prefix}-W{index:05d}", rng, pool)
        kind = kinds[index % len(kinds)]
        begin = pd.Timestamp(start, tz="UTC") + pd.Timedelta(days=int(rng.integers(0, 60)))
        days = 1 if kind == "L_LIMITED_HISTORY" else int(rng.integers(20, 41))
        end = wallet.history(begin.to_pydatetime(), days)
        if kind == "L_HIGHFREQ_BURST" and not wallet.highfreq:
            kind = "L_SMALL_REPEAT"
        episode(wallet, kind, end + timedelta(hours=float(rng.uniform(8, 60))), ranges)
        events.extend(wallet.events)
    frame = pd.DataFrame(events).sort_values(["timestamp", "user_id"], kind="stable").reset_index(drop=True)
    frame["transaction_id"] = [f"{prefix}-T{i:08d}" for i in range(len(frame))]
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True)
    return frame


def case_features(history_events, prior_attempts, current):
    """Designed-case features with the v3 sequence state (mirrors ``counterfactual_features``)."""
    profile, sequence = UserState(), SequenceStateV3()
    for ts, amount, target in history_events:
        profile.features(float(amount), ts, "CARD_PRESENT", HOME["country"], HOME["device_id"])
        profile.record(float(amount), ts, "CARD_PRESENT", **HOME, local_ts=ts, recipient_id=target)
        s = sequence.features(ts, float(amount), "CARD_PRESENT", HOME["device_id"], target)
        sequence.record(ts, float(amount), "CARD_PRESENT", HOME["device_id"], target, learn=True, features=s)
    for ts, amount, channel, target in prior_attempts:
        profile.features(amount, ts, channel, current["country"], current["device_id"])
        profile.record(amount, ts, channel, current["country"], current["device_id"], learn=False,
                       ip_address=current["ip_address"])
        s = sequence.features(ts, amount, channel, current["device_id"], target)
        sequence.record(ts, amount, channel, current["device_id"], target, learn=False, features=s)
    ts = current["local_at"]
    features = profile.features(
        current["amount"], ts, current["channel"], current["country"], current["device_id"],
        recipient_id=current["recipient_id"], recipient_country=current.get("recipient_country"),
        recipient_age_days=current.get("recipient_age_days"), ip_address=current["ip_address"],
        local_ts=ts.astimezone(CAIRO), home_country=HOME["country"], failed_auth_15m=current["auth_failures"],
        location_change=current["country"] != HOME["country"], session_verified=current["verified"])
    target = target_of(current["channel"], current["recipient_id"], current.get("merchant_id"))
    return {**features, **sequence.features(ts, current["amount"], current["channel"], current["device_id"], target,
                                            current.get("recipient_age_days"))}


def _rows(builder):
    rows = []
    for name, index, label, timestamp, request in v5.original_stress_requests():
        past, priors, current = v5.settings_case(request)
        rows.append({**builder(past, priors, current), "timestamp": timestamp, "user_id": f"{name}-{index}",
                     "is_fraud": label, "fraud_type": name})
    return pd.DataFrame(rows)


def stress_frame():
    return _rows(case_features)


def stress_variations(seed, n=150):
    """Phase 6 variant families rebuilt with v3 features and a new seed."""
    original = v6.case_features
    try:
        v6.case_features = case_features      # same generator, v3 sequence state
        return v6.stress_variations(seed, n)
    finally:
        v6.case_features = original
