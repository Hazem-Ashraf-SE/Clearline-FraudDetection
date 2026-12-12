"""Explicit-assumption burst simulation and designed stress cases for Phase 5.

SIMULATION EVIDENCE ONLY. Labels come from the scenario that generated each
event, never from any feature. Every scenario below is a stated assumption
about how a population might behave; none is a real-world observation.

Two families of generated data:

1. ``simulate``: wallets with 20–40 days of ordinary history, followed by
   one labelled episode each. Development and final runs use different seeds,
   customers, merchant pools and widened parameter ranges, and the final run
   adds scenario types never seen in development (``FINAL_ONLY``).
2. ``stress_frame``: the eight original Phase 3 stress templates, rebuilt as
   explicit event sequences so that sequence features can be computed, plus
   ``stress_variations``: new unseen variants of the two burst templates.
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from src.features import UserState
from src.phase5.sequence import SEQUENCE_FEATURES, SequenceState, target_of
from src.synthetic import CAIRO, HOME, history, recent_attempts

DEV_LEGIT = ("L_SMALL_REPEAT", "L_RETRY", "L_SPREE", "L_BILLS", "L_TEST_TRANSFER")
DEV_FRAUD = ("F_PROBE_TRANSFER", "F_FANOUT", "F_CARD_TEST", "F_ESCALATION")
FINAL_ONLY = ("L_AUTO_BATCH", "L_SPLIT_BILL", "L_COFFEE_TRANSFER", "L_HIGHFREQ_BURST",
              "F_SLOW_DRIP", "F_KNOWN_PAYEE_ABUSE", "F_MICRO_PROBE", "F_CARD_TEST_FAMILIAR")
COUNTRIES = ["EG", "US", "GB", "IN", "AE"]
DEV_RANGES = {"burst": (3, 9), "gap_s": (20, 180), "probe": (2, 5), "fanout": (2, 5), "test": (5, 12)}
FINAL_RANGES = {"burst": (3, 12), "gap_s": (8, 240), "probe": (2, 7), "fanout": (2, 6), "test": (4, 16)}


class Wallet:
    def __init__(self, uid, rng, merchant_pool):
        self.uid, self.rng = uid, rng
        self.home = rng.choice(COUNTRIES, p=[.45, .2, .15, .1, .1])
        self.device = f"{uid}-D"
        self.avg = float(rng.gamma(2.2, 45) + 5)
        self.payees = [f"{uid}-P{k}" for k in range(rng.integers(2, 7))]
        self.merchants = list(rng.choice(merchant_pool, size=rng.integers(3, 11), replace=False))
        self.merchant_pool = merchant_pool
        self.highfreq = rng.random() < .2
        self.habit_merchant = self.merchants[0]
        self.events = []

    def add(self, ts, amount, channel, *, merchant="", recipient="", label=0, kind="NONE", device=None,
            country=None, recipient_country=None, age=365):
        self.events.append({
            "user_id": self.uid, "timestamp": ts, "amount": round(max(float(amount), .01), 2), "channel": channel,
            "country": country or self.home, "merchant_id": merchant, "device_id": device or self.device,
            "home_country": self.home, "ip_address": "", "recipient_id": recipient,
            "recipient_country": (recipient_country or self.home) if recipient else "",
            "recipient_age_days": age if recipient else 365, "recent_location_change": 0, "session_verified": 1,
            "failed_auth_15m": 0, "is_fraud": label, "fraud_type": kind,
        })

    def amount(self, scale=1.0, spread=.35):
        return self.avg * scale * float(np.exp(self.rng.normal(0, spread)))

    def history(self, start, days):
        rng = self.rng
        rate = rng.uniform(.5, 3)
        for day in range(days):
            base = start + timedelta(days=day)
            for _ in range(rng.poisson(rate)):
                ts = base + timedelta(seconds=int(rng.uniform(7, 22.5) * 3600))
                if rng.random() < .8:
                    merchant = (rng.choice(self.merchants) if rng.random() < .85 else rng.choice(self.merchant_pool))
                    self.add(ts, self.amount(.8), rng.choice(["CARD_PRESENT", "CARD_NOT_PRESENT"], p=[.7, .3]),
                             merchant=merchant)
                else:
                    payee = rng.choice(self.payees) if rng.random() < .9 else f"{self.uid}-H{rng.integers(1e6)}"
                    self.add(ts, self.amount(1.2), rng.choice(["UPI_WALLET", "WIRE_TRANSFER"], p=[.8, .2]),
                             recipient=payee, age=int(rng.integers(30, 900)))
            if self.highfreq and rng.random() < .35:       # habitual transit or vending taps
                ts = base + timedelta(hours=float(rng.uniform(7, 9)))
                small = min(self.avg * .15, 6) * rng.uniform(.7, 1.3)
                for _ in range(rng.integers(3, 7)):
                    self.add(ts, small * rng.uniform(.95, 1.05), "CARD_PRESENT", merchant=self.habit_merchant)
                    ts += timedelta(seconds=int(rng.integers(30, 70)))
        return start + timedelta(days=days)


def _gap(rng, ranges):
    return timedelta(seconds=int(rng.integers(*ranges["gap_s"])))


def _new_device(wallet, rng, familiar_share):
    if rng.random() < familiar_share:
        return wallet.device, wallet.home
    return f"{wallet.uid}-X{rng.integers(1e6)}", (rng.choice(COUNTRIES) if rng.random() < .5 else wallet.home)


def episode(wallet, kind, t, ranges):
    """Append one labelled episode. All attempts of a fraud episode are fraud."""
    rng, w = wallet.rng, wallet
    fraud = int(kind.startswith("F_"))
    add = lambda *a, **k: w.add(*a, label=fraud, kind=kind, **k)  # noqa: E731
    if kind in ("L_SMALL_REPEAT", "L_HIGHFREQ_BURST"):
        merchant = w.habit_merchant if kind == "L_HIGHFREQ_BURST" else rng.choice(w.merchants)
        size = rng.integers(*ranges["burst"]) + (3 if kind == "L_HIGHFREQ_BURST" else 0)
        small = min(w.avg * rng.uniform(.05, .3), 15)
        for _ in range(size):
            add(t, small * rng.uniform(.9, 1.1), "CARD_PRESENT", merchant=merchant)
            t += _gap(rng, ranges)
    elif kind == "L_RETRY":
        merchant, value = rng.choice(w.merchants), w.amount(.8)
        for _ in range(rng.integers(2, 5)):
            add(t, value, rng.choice(["CARD_PRESENT", "CARD_NOT_PRESENT"]), merchant=merchant)
            t += timedelta(seconds=int(rng.integers(15, 90)))
    elif kind == "L_SPREE":
        for _ in range(rng.integers(3, 7)):
            merchant = rng.choice(w.merchants) if rng.random() < .6 else rng.choice(w.merchant_pool)
            add(t, w.amount(.9), "CARD_PRESENT", merchant=merchant)
            t += timedelta(minutes=float(rng.uniform(1, 6)))
    elif kind == "L_BILLS":
        for payee in rng.choice(w.payees, size=min(len(w.payees), rng.integers(2, 6)), replace=False):
            add(t, w.amount(1.1), "UPI_WALLET", recipient=payee)
            t += _gap(rng, ranges)
    elif kind == "L_TEST_TRANSFER":
        payee = f"{w.uid}-N{rng.integers(1e6)}"
        add(t, rng.uniform(.5, 2), "UPI_WALLET", recipient=payee, age=int(rng.integers(0, 30)))
        t += timedelta(minutes=float(rng.uniform(1, 8)))
        add(t, w.amount(rng.uniform(.5, 3)), "UPI_WALLET", recipient=payee, age=int(rng.integers(0, 30)))
    elif kind == "L_AUTO_BATCH":                     # subscription renewals posted together overnight
        t = t.replace(hour=int(rng.integers(0, 4)))
        for merchant in rng.choice(w.merchants, size=min(len(w.merchants), rng.integers(3, 7)), replace=False):
            add(t, min(w.avg * rng.uniform(.05, .25), 20), "CARD_NOT_PRESENT", merchant=merchant)
            t += timedelta(seconds=int(rng.integers(1, 20)))
    elif kind == "L_SPLIT_BILL":                     # equal shares, one to a new friend
        share = w.amount(.6)
        payees = list(rng.choice(w.payees, size=min(len(w.payees), 2), replace=False)) + [f"{w.uid}-N{rng.integers(1e6)}"]
        for payee in payees:
            add(t, share, "UPI_WALLET", recipient=payee, age=int(rng.integers(0, 400)))
            t += _gap(rng, ranges)
    elif kind == "L_COFFEE_TRANSFER":                # small purchases, then paying a new person
        for _ in range(rng.integers(1, 4)):
            add(t, rng.uniform(2, 9), "CARD_PRESENT", merchant=rng.choice(w.merchants))
            t += timedelta(minutes=float(rng.uniform(1, 4)))
        add(t, w.amount(rng.uniform(.4, 1.5)), "UPI_WALLET", recipient=f"{w.uid}-N{rng.integers(1e6)}",
            age=int(rng.integers(0, 200)))
    elif kind in ("F_PROBE_TRANSFER", "F_MICRO_PROBE"):
        device, country = _new_device(w, rng, .5)
        for _ in range(rng.integers(*ranges["probe"])):
            if kind == "F_MICRO_PROBE":
                add(t, rng.uniform(.01, 2), "UPI_WALLET", recipient=f"X-{rng.integers(1e9)}", device=device,
                    country=country, age=int(rng.integers(0, 10)))
            else:
                add(t, rng.uniform(.5, 12), "CARD_NOT_PRESENT", merchant=rng.choice(w.merchant_pool),
                    device=device, country=country)
            t += _gap(rng, ranges)
        for _ in range(rng.integers(1, 3)):
            add(t, w.amount(rng.uniform(.3, 2)), rng.choice(["UPI_WALLET", "WIRE_TRANSFER"]),
                recipient=f"X-{rng.integers(1e9)}", device=device, country=country, age=int(rng.integers(0, 30)))
            t += _gap(rng, ranges)
    elif kind in ("F_FANOUT", "F_SLOW_DRIP"):        # session hijack: familiar device, ordinary amounts
        for _ in range(rng.integers(*ranges["fanout"])):
            add(t, w.amount(rng.uniform(.3, 1.2)), "UPI_WALLET", recipient=f"X-{rng.integers(1e9)}",
                age=int(rng.integers(0, 60)))
            t += (timedelta(minutes=float(rng.uniform(12, 30))) if kind == "F_SLOW_DRIP"
                  else timedelta(minutes=float(rng.uniform(1, 12))))
    elif kind in ("F_CARD_TEST", "F_CARD_TEST_FAMILIAR"):
        device, country = _new_device(w, rng, .2 if kind == "F_CARD_TEST" else 1.0)
        for _ in range(rng.integers(*ranges["test"])):
            add(t, rng.uniform(.5, 3), "CARD_NOT_PRESENT", merchant=rng.choice(w.merchant_pool), device=device,
                country=country)
            t += timedelta(seconds=int(rng.integers(3, 40)))
    elif kind == "F_ESCALATION":
        device, country = _new_device(w, rng, .8)
        payee, value = f"X-{rng.integers(1e9)}", w.amount(.4)
        for _ in range(rng.integers(3, 6)):
            add(t, value, "UPI_WALLET", recipient=payee, device=device, country=country, age=int(rng.integers(0, 20)))
            value *= rng.uniform(1.6, 2.4)
            t += timedelta(minutes=float(rng.uniform(1, 8)))
    elif kind == "F_KNOWN_PAYEE_ABUSE":              # coerced or insider transfers to a known payee
        payee, value = rng.choice(w.payees), w.amount(.8)
        for _ in range(rng.integers(3, 6)):
            add(t, value, "UPI_WALLET", recipient=payee)
            value *= rng.uniform(1.3, 2.0)
            t += timedelta(minutes=float(rng.uniform(1, 6)))
    else:
        raise ValueError(kind)


def simulate(n_wallets, seed, prefix, *, final=False, start="2026-03-01"):
    rng = np.random.default_rng(seed)
    pool = [f"{prefix}-M{k}" for k in range(4000)]
    kinds = list(DEV_LEGIT + DEV_FRAUD) + (list(FINAL_ONLY) if final else [])
    ranges = FINAL_RANGES if final else DEV_RANGES
    events = []
    for index in range(n_wallets):
        wallet = Wallet(f"{prefix}-W{index:05d}", rng, pool)
        begin = pd.Timestamp(start, tz="UTC") + pd.Timedelta(days=int(rng.integers(0, 60)))
        end = wallet.history(begin.to_pydatetime(), int(rng.integers(20, 41)))
        kind = kinds[index % len(kinds)]
        if kind == "L_HIGHFREQ_BURST" and not wallet.highfreq:
            kind = "L_SMALL_REPEAT"
        moment = end + timedelta(hours=float(rng.uniform(8, 60)))
        episode(wallet, kind, moment, ranges)
        events.extend(wallet.events)
    frame = pd.DataFrame(events).sort_values(["timestamp", "user_id"], kind="stable").reset_index(drop=True)
    frame["transaction_id"] = [f"{prefix}-T{i:08d}" for i in range(len(frame))]
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True)
    return frame


# --- Designed stress cases -------------------------------------------------

def case_features(history_events, prior_attempts, current):
    """UserState + SequenceState features for one designed case.

    Mirrors ``src.synthetic.counterfactual_features``: history at home on
    the familiar device is learned; prior attempts are recorded but not
    learned; the current payment uses the session's context.
    """
    profile, sequence = UserState(), SequenceState()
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
        location_change=current["country"] != HOME["country"], session_verified=current["verified"],
    )
    target = target_of(current["channel"], current["recipient_id"], current.get("merchant_id"))
    return {**features, **sequence.features(ts, current["amount"], current["channel"], current["device_id"], target)}


def settings_case(settings):
    """Translate an original ``SyntheticPayment`` stress request into explicit events."""
    current_context = {"device_id": "UNRECOGNIZED-DEVICE" if settings.new_device else HOME["device_id"],
                       "country": settings.country, "ip_address": str(settings.ip_address)}
    past = [(ts, amount, settings.recipient_id if settings.existing_beneficiary else None)
            for ts, amount in history(settings)]
    priors = [(ts, 5, "CARD_NOT_PRESENT", None) for ts in recent_attempts(settings)]
    current = {**current_context, "local_at": settings.local_at, "amount": float(settings.amount),
               "channel": settings.channel, "recipient_id": settings.recipient_id,
               "recipient_country": settings.recipient_country, "recipient_age_days": settings.recipient_age_days,
               "auth_failures": settings.auth_failures,
               "verified": not (settings.new_device or settings.country != HOME["country"] or settings.auth_failures)}
    return past, priors, current


def original_stress_requests():
    """The exact Phase 3 stress requests (same seed, jitter and templates as ``shift_cases``)."""
    from app.schemas import SyntheticPayment
    from src.research_data import SHIFT_SEED

    rng = np.random.default_rng(SHIFT_SEED)
    scenarios = {
        "unfamiliar_replacement": (0, {"new_device": True, "country": "GB", "auth_failures": 1, "amount": 66, "hour": 1}),
        "scheduled_high_value": (0, {"channel": "WIRE_TRANSFER", "amount": 625, "hour": 19, "existing_beneficiary": False}),
        "legitimate_repeated_small": (0, {"amount": 8, "channel": "CARD_PRESENT", "prior_attempts": 7, "hour": 12}),
        "long_term_spend_shift": (0, {"amount": 210, "prior_amounts": [56, 77, 130, 190, 225], "hour": 23}),
        "familiar_session_unauthorized": (1, {"amount": 92, "channel": "UPI_WALLET", "hour": 14}),
        "moderate_combined_anomalies": (1, {"amount": 310, "channel": "WIRE_TRANSFER", "hour": 4, "new_device": True,
                                            "country": "GB", "auth_failures": 1, "existing_beneficiary": False,
                                            "recipient_country": "GB", "recipient_age_days": 30}),
        "gradual_spend_shift_unauthorized": (1, {"amount": 210, "prior_amounts": [56, 77, 130, 190, 225], "hour": 23}),
        "repeated_ordinary_amount_unauthorized": (1, {"amount": 55, "channel": "UPI_WALLET", "prior_attempts": 3,
                                                      "hour": 16, "existing_beneficiary": False, "recipient_country": "EG"}),
    }
    start = pd.Timestamp("2026-06-01", tz=CAIRO)
    jitter = rng.uniform(.85, 1.15, 75)
    for name, (label, template) in scenarios.items():
        for index, factor in enumerate(jitter):
            timestamp = start + timedelta(days=index, hours=template["hour"], minutes=index % 53)
            properties = {"channel": "CARD_PRESENT",
                          **{key: value for key, value in template.items() if key not in {"amount", "hour"}}}
            request = SyntheticPayment(
                local_at=timestamp, amount=f"{template['amount'] * factor:.2f}", recipient_id="STRESS-PAYEE",
                ip_address="198.51.100.15" if properties.get("new_device") else "192.0.2.10", **properties)
            yield name, index, label, timestamp, request


def stress_frame():
    rows = []
    for name, index, label, timestamp, request in original_stress_requests():
        rows.append({**case_features(*settings_case(request)), "timestamp": timestamp,
                     "user_id": f"{name}-{index}", "is_fraud": label, "fraud_type": name})
    return pd.DataFrame(rows)


def stress_variations(seed, n=150):
    """New, unseen variants of the two burst templates with randomized structure.

    Legitimate: familiar verified wallet, low-value card repeats (2–8 prior
    attempts at the current amount ±20%) to a known merchant or payee; prior
    targets unknown or the same; history of 3–12 payments around a random
    usual amount. Unauthorized: 2–6 small probes ($0.50–$12) to unknown or
    random merchants, then a transfer of 0.3–1.5× the usual amount to a new
    payee; 30% from an unfamiliar device; no minimum amount.
    """
    rng = np.random.default_rng(seed)
    rows = []
    start = pd.Timestamp("2027-03-01", tz=CAIRO)
    for label, name in ((0, "variant_legitimate_repeat"), (1, "variant_unauthorized_repeat")):
        for index in range(n):
            local = start + timedelta(days=index, hours=int(rng.integers(6, 23)), minutes=int(rng.integers(0, 60)))
            usual = float(np.exp(rng.uniform(np.log(25), np.log(400))))
            target = "VAR-KNOWN"
            past = [((local - timedelta(days=13 - i)).replace(hour=8 + i % 10, minute=0),
                     round(usual * float(np.exp(rng.normal(0, .3))), 2), target)
                    for i in range(int(rng.integers(3, 13)))]
            familiar = label == 0 or rng.random() < .7
            context = ({"device_id": HOME["device_id"], "country": "EG", "ip_address": "192.0.2.10"} if familiar
                       else {"device_id": f"VAR-DEVICE-{index}", "country": rng.choice(["EG", "GB", "AE"]),
                             "ip_address": "198.51.100.40"})
            if label == 0:
                amount = round(min(usual * rng.uniform(.03, .3), 15), 2)
                k = int(rng.integers(2, 9))
                same = rng.random() < .5
                priors = [(local - timedelta(seconds=int(30 + j * rng.integers(10, 60))),
                           round(amount * rng.uniform(.8, 1.2), 2), rng.choice(["CARD_PRESENT", "CARD_NOT_PRESENT"]),
                           target if same else None) for j in range(k, 0, -1)]
                channel, recipient = "CARD_PRESENT", target
            else:
                amount = round(usual * rng.uniform(.3, 1.5), 2)
                k = int(rng.integers(2, 7))
                priors = [(local - timedelta(seconds=int(40 + j * rng.integers(15, 90))), round(rng.uniform(.5, 12), 2),
                           rng.choice(["CARD_NOT_PRESENT", "CARD_PRESENT"]),
                           rng.choice([None, f"VAR-M{rng.integers(1e6)}"])) for j in range(k, 0, -1)]
                channel, recipient = rng.choice(["UPI_WALLET", "WIRE_TRANSFER"]), f"VAR-NEW-{index}"
            priors.sort(key=lambda item: item[0])
            current = {**context, "local_at": local, "amount": amount, "channel": channel, "recipient_id": recipient,
                       "recipient_country": "EG", "recipient_age_days": int(rng.integers(0, 60)) if label else 400,
                       "auth_failures": 0 if familiar else int(rng.integers(0, 3)),
                       "verified": bool(familiar)}
            rows.append({**case_features(past, priors, current), "timestamp": local, "user_id": f"{name}-{index}",
                         "is_fraud": label, "fraud_type": name})
    return pd.DataFrame(rows)


__all__ = ["simulate", "stress_frame", "stress_variations", "SEQUENCE_FEATURES", "DEV_LEGIT", "DEV_FRAUD", "FINAL_ONLY"]
