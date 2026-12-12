"""Sequence features v3: beneficiary maturity, new-payee exposure and card-not-present micro bursts.

All inputs exist in the authorization request: ``recipient_age_days`` is an
optional field of ``TransactionRequest``. When it is missing, the payee is
treated as young (conservative fallback). New features (causal):

* ``seq_is_cnp``: current payment is card-not-present.
* ``seq_cnp_tiny_10m``: earlier card-not-present attempts of at most $5 in 10 minutes.
* ``seq_young_new_payees_60m``: distinct new transfer payees in 60 minutes (including the
  current one) whose account age is unknown or at most 90 days.
* ``seq_new_payee_exposure_60m``: amount sent to new transfer payees in 60 minutes
  (including the current payment) over the wallet's admitted mean; 999 without history.
* ``seq_recipient_age``: current payee account age in days, or -1 when unknown or not a transfer.

``seq_burst_baseline`` and ``seq_velocity_excess`` are redefined (dev v2). The
baseline only counts bursts that ended more than 10 minutes before the current
attempt. In Phase 5/6 an ongoing attack's admitted attempts raised the baseline
during the attack itself, which hid card testing from velocity-relative rules.
"""
from collections import deque
from datetime import timedelta

from src.phase5.sequence import TRANSFER_CHANNELS
from src.phase6.sequence import SEQUENCE_FEATURES_V2, SequenceStateV2

TINY_CNP = 5.0
YOUNG_PAYEE_DAYS = 90
NO_HISTORY_EXPOSURE = 999.0
SEQUENCE_FEATURES_V3 = [*SEQUENCE_FEATURES_V2, "seq_is_cnp", "seq_cnp_tiny_10m", "seq_young_new_payees_60m",
                        "seq_new_payee_exposure_60m", "seq_recipient_age"]


def young(age):
    return age is None or age < 0 or age <= YOUNG_PAYEE_DAYS


class SequenceStateV3(SequenceStateV2):
    def __init__(self):
        super().__init__()
        self.events = deque()      # (ts, amount, channel, target, target_was_new, recipient_age)
        self.pending_bursts = deque()   # (ts, preceding 10-minute count) for admitted payments
        self.matured_baseline = 0

    def features(self, ts, amount, channel, device, target, recipient_age=None):
        base = super().features(ts, amount, channel, device, target)
        while self.events and ts - self.events[0][0] > timedelta(minutes=60):
            self.events.popleft()
        transfer = channel in TRANSFER_CHANNELS
        current_new = bool(transfer and base["seq_target_new"])
        new_payees = {}
        for _, value, item_channel, item_target, was_new, age in self.events:
            if was_new and item_channel in TRANSFER_CHANNELS and item_target:
                total, item_age = new_payees.get(item_target, (0.0, age))
                new_payees[item_target] = (total + value, item_age)
        if current_new and target:
            total, item_age = new_payees.get(target, (0.0, recipient_age))
            new_payees[target] = (total + amount, recipient_age if recipient_age is not None else item_age)
        exposure = sum(total for total, _ in new_payees.values())
        ten = [e for e in self.events if ts - e[0] <= timedelta(minutes=10)]
        while self.pending_bursts and ts - self.pending_bursts[0][0] > timedelta(minutes=10):
            self.matured_baseline = max(self.matured_baseline, self.pending_bursts.popleft()[1])
        base.update({
            "seq_burst_baseline": self.matured_baseline,
            "seq_velocity_excess": max(0, len(ten) - self.matured_baseline),
            "seq_is_cnp": int(channel == "CARD_NOT_PRESENT"),
            "seq_cnp_tiny_10m": sum(1 for e in ten if e[2] == "CARD_NOT_PRESENT" and e[1] <= TINY_CNP),
            "seq_young_new_payees_60m": sum(1 for _, age in new_payees.values() if young(age)),
            "seq_new_payee_exposure_60m": round(exposure / self.mean, 4) if self.n else
                                          (NO_HISTORY_EXPOSURE if exposure else 0.0),
            "seq_recipient_age": int(recipient_age) if transfer and recipient_age is not None and recipient_age >= 0 else -1,
        })
        return base

    def record(self, ts, amount, channel, device, target, *, learn, features, recipient_age=None):
        if learn:
            self.pending_bursts.append((ts, sum(1 for e in self.events if ts - e[0] <= timedelta(minutes=10))))
        self.events.append((ts, amount, channel, target, bool(features["seq_target_new"]), recipient_age))
        super().record(ts, amount, channel, device, target, learn=learn, features=features)
