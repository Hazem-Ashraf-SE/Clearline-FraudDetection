"""Sequence features v4: enumeration cadence and a 7-day spending-spike memory.

* ``seq_cnp_tiny_2m``: earlier card-not-present attempts of at most $5 in the last 2 minutes.
  Card enumeration is fast; legitimate in-app purchases are slower (median gap 27-34 s
  vs 84 s on development data).
* ``seq_spikes_7d``: earlier attempts within 7 days at least 3x the then-current admitted mean.
  Trusted-session spending fraud recurs over days, not only within 72 hours.

Both use attempts before the current one only. Learned state is unchanged from v3
(matured velocity baseline, admitted-only means).
"""
from collections import deque
from datetime import timedelta

from src.phase7.sequence import SEQUENCE_FEATURES_V3, SequenceStateV3, TINY_CNP

SPIKE_RATIO = 3.0
SEQUENCE_FEATURES_V4 = [*SEQUENCE_FEATURES_V3, "seq_cnp_tiny_2m", "seq_spikes_7d"]


class SequenceStateV4(SequenceStateV3):
    def __init__(self):
        super().__init__()
        self.week = deque()        # (ts, was_spike)

    def features(self, ts, amount, channel, device, target, recipient_age=None):
        base = super().features(ts, amount, channel, device, target, recipient_age)
        while self.week and ts - self.week[0][0] > timedelta(days=7):
            self.week.popleft()
        base["seq_cnp_tiny_2m"] = sum(1 for e in self.events if ts - e[0] <= timedelta(minutes=2)
                                      and e[2] == "CARD_NOT_PRESENT" and e[1] <= TINY_CNP)
        base["seq_spikes_7d"] = sum(1 for _, spike in self.week if spike)
        return base

    def record(self, ts, amount, channel, device, target, *, learn, features, recipient_age=None):
        self.week.append((ts, bool(self.n) and amount >= SPIKE_RATIO * self.mean))
        super().record(ts, amount, channel, device, target, learn=learn, features=features, recipient_age=recipient_age)
