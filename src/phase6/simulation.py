"""Phase 6 simulation and stress builders (SIMULATION EVIDENCE ONLY).

Phase 5's final-only scenario types have now been observed, so they move into
Phase 6 development. Four new types are held back for the Phase 6 final
evaluation only (``FINAL_ONLY_V6``). Two are deliberately hard and expected to
expose remaining weaknesses.
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from src.features import UserState
from src.phase5 import simulation as v5
from src.phase5.sequence import target_of
from src.phase6.sequence import SequenceStateV2
from src.synthetic import CAIRO, HOME

DEV_KINDS = (*v5.DEV_LEGIT, *v5.DEV_FRAUD, *v5.FINAL_ONLY)
FINAL_ONLY_V6 = ("L_DONATION_BURST", "L_PAYDAY_TRANSFERS", "F_SINGLE_LARGE_NEW_PAYEE", "F_CARD_TEST_KNOWN_MERCHANT")


def episode(wallet, kind, t, ranges):
    rng, w = wallet.rng, wallet
    if kind not in FINAL_ONLY_V6:
        return v5.episode(wallet, kind, t, ranges)
    fraud = int(kind.startswith("F_"))
    add = lambda *a, **k: w.add(*a, label=fraud, kind=kind, **k)  # noqa: E731
    if kind == "L_DONATION_BURST":            # several small gifts to new charities
        for _ in range(rng.integers(3, 7)):
            add(t, rng.uniform(2, 15), "UPI_WALLET", recipient=f"{w.uid}-C{rng.integers(1e6)}",
                age=int(rng.integers(200, 3000)))
            t += timedelta(seconds=int(rng.integers(30, 150)))
    elif kind == "L_PAYDAY_TRANSFERS":        # known payees, then a new landlord
        for payee in rng.choice(w.payees, size=min(len(w.payees), rng.integers(2, 5)), replace=False):
            add(t, w.amount(rng.uniform(1, 2)), "UPI_WALLET", recipient=payee)
            t += timedelta(minutes=float(rng.uniform(1, 8)))
        add(t, w.amount(rng.uniform(2, 4)), "WIRE_TRANSFER", recipient=f"{w.uid}-L{rng.integers(1e6)}",
            age=int(rng.integers(5, 400)))
    elif kind == "F_SINGLE_LARGE_NEW_PAYEE":  # unusual spend inside a trusted session
        add(t, w.amount(rng.uniform(1.5, 4)), rng.choice(["UPI_WALLET", "WIRE_TRANSFER"]),
            recipient=f"X-{rng.integers(1e9)}", age=int(rng.integers(0, 30)))
    elif kind == "F_CARD_TEST_KNOWN_MERCHANT":  # tiny repeats at a merchant the wallet already uses
        merchant = rng.choice(w.merchants)
        for _ in range(rng.integers(4, 11)):
            add(t, rng.uniform(.5, 3), "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(5, 60)))


def simulate(n_wallets, seed, prefix, kinds, *, ranges, start):
    rng = np.random.default_rng(seed)
    pool = [f"{prefix}-M{k}" for k in range(4000)]
    events = []
    for index in range(n_wallets):
        wallet = v5.Wallet(f"{prefix}-W{index:05d}", rng, pool)
        begin = pd.Timestamp(start, tz="UTC") + pd.Timedelta(days=int(rng.integers(0, 60)))
        end = wallet.history(begin.to_pydatetime(), int(rng.integers(20, 41)))
        kind = kinds[index % len(kinds)]
        if kind == "L_HIGHFREQ_BURST" and not wallet.highfreq:
            kind = "L_SMALL_REPEAT"
        episode(wallet, kind, end + timedelta(hours=float(rng.uniform(8, 60))), ranges)
        events.extend(wallet.events)
    frame = pd.DataFrame(events).sort_values(["timestamp", "user_id"], kind="stable").reset_index(drop=True)
    frame["transaction_id"] = [f"{prefix}-T{i:08d}" for i in range(len(frame))]
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True)
    return frame


def case_features(history_events, prior_attempts, current):
    """``phase5.simulation.case_features`` with the v2 sequence state."""
    profile, sequence = UserState(), SequenceStateV2()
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
    return {**features, **sequence.features(ts, current["amount"], current["channel"], current["device_id"], target)}


def stress_frame():
    rows = []
    for name, index, label, timestamp, request in v5.original_stress_requests():
        rows.append({**case_features(*v5.settings_case(request)), "timestamp": timestamp,
                     "user_id": f"{name}-{index}", "is_fraud": label, "fraud_type": name})
    return pd.DataFrame(rows)


def stress_variations(seed, n=150):
    """Fresh burst variants (same structure as Phase 5) plus combined-signal variants.

    Combined-signal unauthorized: a new device with a foreign country or
    0-2 failed authentications, then a 0.5-3x transfer to a new payee.
    Combined-signal legitimate counterpart: a new phone at home on a verified
    session paying a known payee an ordinary amount.
    """
    rng = np.random.default_rng(seed)
    rows = []
    start = pd.Timestamp("2028-01-10", tz=CAIRO)
    for label, name in ((0, "variant_legitimate_repeat"), (1, "variant_unauthorized_repeat"),
                        (0, "variant_new_phone_known_payee"), (1, "variant_combined_signal_takeover")):
        for index in range(n):
            local = start + timedelta(days=index, hours=int(rng.integers(6, 23)), minutes=int(rng.integers(0, 60)))
            usual = float(np.exp(rng.uniform(np.log(25), np.log(400))))
            past = [((local - timedelta(days=13 - i)).replace(hour=8 + i % 10, minute=0),
                     round(usual * float(np.exp(rng.normal(0, .3))), 2), "VAR-KNOWN")
                    for i in range(int(rng.integers(3, 13)))]
            home = {"device_id": HOME["device_id"], "country": "EG", "ip_address": "192.0.2.10"}
            if name == "variant_legitimate_repeat":
                amount = round(min(usual * rng.uniform(.03, .3), 15), 2)
                same = rng.random() < .5
                priors = [(local - timedelta(seconds=int(30 + j * rng.integers(10, 60))), round(amount * rng.uniform(.8, 1.2), 2),
                           rng.choice(["CARD_PRESENT", "CARD_NOT_PRESENT"]), "VAR-KNOWN" if same else None)
                          for j in range(int(rng.integers(2, 9)), 0, -1)]
                current = {**home, "amount": amount, "channel": "CARD_PRESENT", "recipient_id": "VAR-KNOWN",
                           "auth_failures": 0, "verified": True, "recipient_age_days": 400}
            elif name == "variant_unauthorized_repeat":
                familiar = rng.random() < .7
                context = home if familiar else {"device_id": f"VAR-D{index}", "country": rng.choice(["EG", "GB", "AE"]),
                                                 "ip_address": "198.51.100.40"}
                priors = [(local - timedelta(seconds=int(40 + j * rng.integers(15, 90))), round(rng.uniform(.5, 12), 2),
                           rng.choice(["CARD_NOT_PRESENT", "CARD_PRESENT"]), rng.choice([None, f"VAR-M{rng.integers(1e6)}"]))
                          for j in range(int(rng.integers(2, 7)), 0, -1)]
                current = {**context, "amount": round(usual * rng.uniform(.3, 1.5), 2),
                           "channel": rng.choice(["UPI_WALLET", "WIRE_TRANSFER"]), "recipient_id": f"VAR-NEW-{index}",
                           "auth_failures": 0 if familiar else int(rng.integers(0, 3)), "verified": bool(familiar),
                           "recipient_age_days": int(rng.integers(0, 60))}
            elif name == "variant_new_phone_known_payee":
                priors = []
                current = {"device_id": f"VAR-PHONE-{index}", "country": "EG", "ip_address": "192.0.2.10",
                           "amount": round(usual * rng.uniform(.5, 1.5), 2), "channel": "UPI_WALLET",
                           "recipient_id": "VAR-KNOWN", "auth_failures": 0, "verified": True, "recipient_age_days": 400}
            else:
                foreign = rng.random() < .6
                failures = int(rng.integers(0 if foreign else 1, 3))
                priors = []
                current = {"device_id": f"VAR-ATO-{index}", "country": rng.choice(["GB", "AE", "US"]) if foreign else "EG",
                           "ip_address": "198.51.100.60", "amount": round(usual * rng.uniform(.5, 3), 2),
                           "channel": rng.choice(["UPI_WALLET", "WIRE_TRANSFER"]), "recipient_id": f"VAR-ATO-P{index}",
                           "auth_failures": failures, "verified": False, "recipient_age_days": int(rng.integers(0, 90))}
            priors.sort(key=lambda item: item[0])
            current.update(local_at=local, recipient_country="EG")
            rows.append({**case_features(past, priors, current), "timestamp": local, "user_id": f"{name}-{index}",
                         "is_fraud": label, "fraud_type": name})
    return pd.DataFrame(rows)
