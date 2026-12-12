"""Phase 9 simulation (SIMULATION EVIDENCE ONLY).

Phase 8's final-only types are known and move into development. Three new types are
held back for the Phase 9 final evaluation only:

* F_CARD_TEST_SLOW_CONSTANT: constant-amount card testing with 50-150 s gaps
  (evades both S10's cadence and S8's amount-variation tests)
* L_RECURRING_MONTHLY: legitimate recurring charges at known merchants, about 30 days apart
* F_NEW_MERCHANT_BURST: tiny varying CNP attempts at new merchants every 20-90 s
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from src.phase5 import simulation as v5
from src.phase8 import simulation as v8

DEV_KINDS = (*v8.DEV_KINDS, *v8.FINAL_ONLY_V8)
FINAL_ONLY_V9 = ("F_CARD_TEST_SLOW_CONSTANT", "L_RECURRING_MONTHLY", "F_NEW_MERCHANT_BURST")


def episode(wallet, kind, t, ranges):
    rng, w = wallet.rng, wallet
    if kind not in FINAL_ONLY_V9:
        return v8.episode(wallet, kind, t, ranges)
    fraud = int(kind.startswith("F_"))
    add = lambda *a, **k: w.add(*a, label=fraud, kind=kind, **k)  # noqa: E731
    if kind == "F_CARD_TEST_SLOW_CONSTANT":
        merchant, value = rng.choice(w.merchants), float(rng.choice([1.0, .5, 2.0]))
        for _ in range(rng.integers(5, 10)):
            add(t, value, "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(50, 151)))
    elif kind == "L_RECURRING_MONTHLY":
        merchant, value = rng.choice(w.merchants), w.amount(rng.uniform(.2, .8))
        for _ in range(rng.integers(2, 4)):
            add(t, value, "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(days=float(rng.uniform(29, 31)))
    elif kind == "F_NEW_MERCHANT_BURST":
        for _ in range(rng.integers(4, 9)):
            add(t, round(float(rng.uniform(.5, 4)), 2), "CARD_NOT_PRESENT", merchant=rng.choice(w.merchant_pool))
            t += timedelta(seconds=int(rng.integers(20, 91)))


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
