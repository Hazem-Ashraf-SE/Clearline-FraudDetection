"""Sequence features v5: slow tiny-attempt memory, merchant micro-relationship and explicit missingness.

All inputs already exist in the authorization request. Features use earlier attempts only.

* ``seq_cnp_tiny_30m``: earlier card-not-present attempts of at most $5 in 30 minutes.
  Slow card testing (gaps of 1-3 minutes) never reaches the 2-minute cadence of S10.
* ``seq_tiny_same_target_30m``: the same, at the current merchant only.
* ``seq_micro_relationship``: admitted tiny CNP purchases at the current merchant made
  more than ``MATURITY`` (24 h) before now. An attack burst cannot create this history
  for itself, which is the same idea as the payee-maturity test (``seq_recipient_age``).
* ``seq_recipient_age_known``: 1 when the payment is a transfer with a known payee age,
  0 when a transfer lacks it, -1 when not a transfer. Version 3 encodes "unknown" and
  "not a transfer" with the same -1, and the 22-feature contract sets
  ``is_recent_recipient`` to 0 when the age is missing, so absence looks like an
  established payee to the model (Phase 10 audit).
"""
from collections import deque
from datetime import timedelta

from src.phase5.sequence import TRANSFER_CHANNELS
from src.phase7.sequence import TINY_CNP
from src.phase8.sequence import SEQUENCE_FEATURES_V4, SequenceStateV4

MATURITY = timedelta(hours=24)
MICRO_MEMORY = timedelta(days=120)
SEQUENCE_FEATURES_V5 = [*SEQUENCE_FEATURES_V4, "seq_cnp_tiny_30m", "seq_tiny_same_target_30m", "seq_micro_relationship",
                        "seq_recipient_age_known"]


class SequenceStateV5(SequenceStateV4):
    def __init__(self):
        super().__init__()
        self.half_hour = deque()       # (ts, amount, channel, target) for 30 minutes, all attempts
        self.micro = {}                # target -> deque of timestamps of admitted tiny CNP purchases

    def features(self, ts, amount, channel, device, target, recipient_age=None):
        base = super().features(ts, amount, channel, device, target, recipient_age)
        while self.half_hour and ts - self.half_hour[0][0] > timedelta(minutes=30):
            self.half_hour.popleft()
        tiny = [e for e in self.half_hour if e[2] == "CARD_NOT_PRESENT" and e[1] <= TINY_CNP]
        history = self.micro.get(target, ())
        transfer = channel in TRANSFER_CHANNELS
        base.update({
            "seq_cnp_tiny_30m": len(tiny),
            "seq_tiny_same_target_30m": sum(1 for e in tiny if target and e[3] == target),
            "seq_micro_relationship": sum(1 for t in history if MATURITY < ts - t <= MICRO_MEMORY) if target else 0,
            "seq_recipient_age_known": (int(recipient_age is not None and recipient_age >= 0) if transfer else -1),
        })
        return base

    def record(self, ts, amount, channel, device, target, *, learn, features, recipient_age=None):
        self.half_hour.append((ts, amount, channel, target))
        if learn and target and channel == "CARD_NOT_PRESENT" and amount <= TINY_CNP:
            history = self.micro.setdefault(target, deque())
            history.append(ts)
            while history and ts - history[0] > MICRO_MEMORY:
                history.popleft()
            if len(history) > 64:
                history.popleft()
        super().record(ts, amount, channel, device, target, learn=learn, features=features, recipient_age=recipient_age)
