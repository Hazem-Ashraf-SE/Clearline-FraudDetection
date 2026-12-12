"""Phase 10 simulation (SIMULATION EVIDENCE ONLY; not real-world performance).

Phase 9's final-only types are known and move into development, together with new
development scenarios for slow card testing and its legitimate look-alikes. Timing is
drawn from shared *profiles* (fast, medium, slow), so a rule cannot separate fraud from
look-alikes by gap length alone: attackers choose their own timing.

Development types (new):

* F_SLOW_ADAPTIVE: constant tiny CNP amount, timing from a random profile, known or new merchant
* F_LOW_FREQUENCY_TEST: 3-6 tiny CNP attempts 4-20 minutes apart
* F_ORDINARY_AMOUNT_CNP: CNP fraud at ordinary amounts (0.4-1.2x usual) at new merchants
* L_ARCADE_ADAPTIVE: constant $1-2 CNP credits with timing from the same random profile
* L_DIGITAL_HABIT: fixed-price digital purchases at a merchant used for micro-purchases days earlier
* L_SUBSCRIPTIONS: several small fixed charges at different merchants over a few hours
* L_MERCHANT_RETRY: the same small amount retried 2-4 times within minutes
* L_WEEKLY_DONATION: small transfers to the same aged charity payee about weekly
* L_WALLET_REPEAT: repeated ordinary transfers to known payees

Final-only types (held back for the one Phase 10 final evaluation):

* F_SLOW_CONSTANT_LONG: constant tiny CNP every 3-8 minutes at a known merchant
* F_HABIT_MERCHANT_ABUSE: tiny CNP testing at a merchant the owner used for micro-purchases
  (adversarial against the micro-relationship relief)
* F_ORDINARY_KNOWN_MERCHANT: ordinary-amount CNP fraud at known merchants
* L_INAPP_HABITUAL: in-app price points at a merchant with micro-purchase history
* L_PARKING_METER: constant $2-3 CNP payments every 2-6 minutes without micro history
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from src.phase5 import simulation as v5
from src.phase9 import simulation as v9

PROFILES = {"fast": (20, 60), "medium": (50, 150), "slow": (150, 420)}
DEV_NEW = ("F_SLOW_ADAPTIVE", "F_LOW_FREQUENCY_TEST", "F_ORDINARY_AMOUNT_CNP", "L_ARCADE_ADAPTIVE", "L_DIGITAL_HABIT",
           "L_SUBSCRIPTIONS", "L_MERCHANT_RETRY", "L_WEEKLY_DONATION", "L_WALLET_REPEAT")
DEV_KINDS = (*v9.DEV_KINDS, *v9.FINAL_ONLY_V9, *DEV_NEW)
FINAL_ONLY_V10 = ("F_SLOW_CONSTANT_LONG", "F_HABIT_MERCHANT_ABUSE", "F_ORDINARY_KNOWN_MERCHANT", "L_INAPP_HABITUAL",
                  "L_PARKING_METER")
NEW = (*DEV_NEW, *FINAL_ONLY_V10)


def gap(rng, profile):
    low, high = PROFILES[profile]
    return timedelta(seconds=int(rng.integers(low, high + 1)))


def micro_habit(w, merchant, t):
    """Earlier legitimate micro-purchases at ``merchant`` (2-20 days before ``t``)."""
    rng = w.rng
    for _ in range(rng.integers(2, 6)):
        w.add(t - timedelta(days=float(rng.uniform(2, 20))), float(rng.choice([.99, 1.99, 2.99])), "CARD_NOT_PRESENT",
              merchant=merchant)


def episode(wallet, kind, t, ranges):
    rng, w = wallet.rng, wallet
    if kind not in NEW:
        return v9.episode(wallet, kind, t, ranges)
    fraud = int(kind.startswith("F_"))
    add = lambda *a, **k: w.add(*a, label=fraud, kind=kind, **k)  # noqa: E731
    if kind in ("F_SLOW_ADAPTIVE", "L_ARCADE_ADAPTIVE"):
        profile = str(rng.choice(list(PROFILES)))
        if kind == "F_SLOW_ADAPTIVE":
            merchant = rng.choice(w.merchants) if rng.random() < .6 else rng.choice(w.merchant_pool)
            value, count = float(rng.choice([.5, 1.0, 1.5, 2.0, 3.0])), rng.integers(4, 10)
        else:
            merchant, value, count = rng.choice(w.merchants), float(rng.choice([1.0, 2.0])), rng.integers(3, 9)
        for _ in range(count):
            add(t, value, "CARD_NOT_PRESENT", merchant=merchant)
            t += gap(rng, profile)
    elif kind == "F_LOW_FREQUENCY_TEST":
        merchant = rng.choice(w.merchants) if rng.random() < .5 else rng.choice(w.merchant_pool)
        for _ in range(rng.integers(3, 7)):
            add(t, round(float(rng.uniform(.5, 4)), 2), "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(minutes=float(rng.uniform(4, 20)))
    elif kind in ("F_ORDINARY_AMOUNT_CNP", "F_ORDINARY_KNOWN_MERCHANT"):
        for _ in range(rng.integers(2, 5)):
            merchant = rng.choice(w.merchant_pool if kind == "F_ORDINARY_AMOUNT_CNP" else w.merchants)
            add(t, w.amount(rng.uniform(.4, 1.2)), "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(minutes=float(rng.uniform(3, 40)))
    elif kind in ("L_DIGITAL_HABIT", "L_INAPP_HABITUAL"):
        merchant = rng.choice(w.merchants)
        micro_habit(w, merchant, t)
        price = float(rng.choice([.99, 1.99, 2.99, 4.99]))
        for _ in range(rng.integers(3, 8)):
            add(t, price if kind == "L_DIGITAL_HABIT" else float(rng.choice([.99, 1.99, 2.99, 4.99])),
                "CARD_NOT_PRESENT", merchant=merchant)
            t += gap(rng, str(rng.choice(["fast", "medium"])))
    elif kind == "L_SUBSCRIPTIONS":
        for _ in range(rng.integers(2, 5)):
            add(t, float(rng.choice([4.99, 7.99, 9.99, 14.99])), "CARD_NOT_PRESENT", merchant=rng.choice(w.merchant_pool))
            t += timedelta(minutes=float(rng.uniform(5, 90)))
    elif kind == "L_MERCHANT_RETRY":
        merchant, value = rng.choice(w.merchants), w.amount(rng.uniform(.05, .4))
        for _ in range(rng.integers(2, 5)):
            add(t, value, "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(30, 180)))
    elif kind == "L_WEEKLY_DONATION":
        payee, value = f"{w.uid}-CH{rng.integers(1e6)}", w.amount(rng.uniform(.03, .15))
        for _ in range(rng.integers(2, 5)):
            add(t, value, "UPI_WALLET", recipient=payee, age=int(rng.integers(400, 3000)))
            t += timedelta(days=float(rng.uniform(6, 8)))
    elif kind == "L_WALLET_REPEAT":
        for _ in range(rng.integers(2, 5)):
            add(t, w.amount(rng.uniform(.5, 1.3)), "UPI_WALLET", recipient=rng.choice(w.payees))
            t += timedelta(hours=float(rng.uniform(2, 48)))
    elif kind == "F_SLOW_CONSTANT_LONG":
        merchant, value = rng.choice(w.merchants), float(rng.choice([.5, 1.0, 2.0]))
        for _ in range(rng.integers(4, 9)):
            add(t, value, "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(180, 481)))
    elif kind == "F_HABIT_MERCHANT_ABUSE":
        merchant = rng.choice(w.merchants)
        micro_habit(w, merchant, t)
        value = float(rng.choice([.99, 1.0, 1.99]))
        for _ in range(rng.integers(4, 10)):
            add(t, value if rng.random() < .5 else round(float(rng.uniform(.5, 3)), 2), "CARD_NOT_PRESENT",
                merchant=merchant)
            t += gap(rng, str(rng.choice(list(PROFILES))))
    elif kind == "L_PARKING_METER":
        merchant, value = rng.choice(w.merchants), float(rng.choice([2.0, 2.5, 3.0]))
        for _ in range(rng.integers(3, 7)):
            add(t, value, "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(120, 361)))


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
