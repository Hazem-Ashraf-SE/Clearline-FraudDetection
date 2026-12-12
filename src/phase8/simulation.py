"""Phase 8 simulation (SIMULATION EVIDENCE ONLY).

Phase 7's final-only types are now known and move into development. Six new types are
held back for the Phase 8 final evaluation. They include deliberate look-alikes:

* L_ARCADE_TOKENS: legitimate constant $1 CNP purchases every 20-60 s (looks like card testing)
* F_CARD_TEST_SLOW: card testing with 50-150 s gaps (evades the 2-minute cadence)
* F_DONATION_MIMIC: tiny transfers to aged new payees (tests the negligible-exposure ALLOW tier)
* L_CHARITY_DRIVE: larger donations (0.2-0.5x usual) to aged charities
* L_HOLIDAY_SPEND: legitimate 3-5x purchases at known merchants over 2-6 days (looks like trusted-session fraud)
* F_TRUSTED_GRADUAL: 3-5x transfers to a known payee repeated over 2-6 days
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from src.phase5 import simulation as v5
from src.phase7 import simulation as v7

DEV_KINDS = (*v7.DEV_KINDS, *v7.FINAL_ONLY_V7)
FINAL_ONLY_V8 = ("L_ARCADE_TOKENS", "F_CARD_TEST_SLOW", "F_DONATION_MIMIC", "L_CHARITY_DRIVE", "L_HOLIDAY_SPEND",
                 "F_TRUSTED_GRADUAL")


def episode(wallet, kind, t, ranges):
    rng, w = wallet.rng, wallet
    if kind not in FINAL_ONLY_V8:
        return v7.episode(wallet, kind, t, ranges)
    fraud = int(kind.startswith("F_"))
    add = lambda *a, **k: w.add(*a, label=fraud, kind=kind, **k)  # noqa: E731
    if kind == "L_ARCADE_TOKENS":
        merchant = rng.choice(w.merchants)
        for _ in range(rng.integers(4, 9)):
            add(t, 1.0, "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(20, 61)))
    elif kind == "F_CARD_TEST_SLOW":
        merchant = rng.choice(w.merchants) if rng.random() < .5 else rng.choice(w.merchant_pool)
        for _ in range(rng.integers(5, 10)):
            add(t, round(float(rng.uniform(.5, 3)), 2), "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(50, 151)))
    elif kind == "F_DONATION_MIMIC":
        for _ in range(rng.integers(3, 7)):
            add(t, w.amount(rng.uniform(.02, .06)), "UPI_WALLET", recipient=f"X-{rng.integers(1e9)}",
                age=int(rng.integers(200, 3000)))
            t += timedelta(minutes=float(rng.uniform(1, 6)))
    elif kind == "L_CHARITY_DRIVE":
        for _ in range(rng.integers(3, 6)):
            add(t, w.amount(rng.uniform(.2, .5)), "UPI_WALLET", recipient=f"{w.uid}-C{rng.integers(1e6)}",
                age=int(rng.integers(300, 4000)))
            t += timedelta(minutes=float(rng.uniform(2, 12)))
    elif kind == "L_HOLIDAY_SPEND":
        for _ in range(rng.integers(2, 5)):
            add(t, w.amount(rng.uniform(3, 5)), "CARD_PRESENT", merchant=rng.choice(w.merchants))
            t += timedelta(days=float(rng.uniform(.5, 2)))
    elif kind == "F_TRUSTED_GRADUAL":
        payee = rng.choice(w.payees)
        for _ in range(rng.integers(2, 5)):
            add(t, w.amount(rng.uniform(3, 5)), "UPI_WALLET", recipient=payee)
            t += timedelta(days=float(rng.uniform(.5, 2)))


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
