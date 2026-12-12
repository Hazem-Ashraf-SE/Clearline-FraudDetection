"""Sequence features v2: Phase 5 features plus probe novelty, sustained spikes and payee escalation.

New features (all causal, from attempts before the current one):
* ``seq_unknown_probes_10m``: small probes whose target was unknown at the time (no
  target, or new). Purchases at merchants the wallet already uses are not probes.
* ``seq_spike_ratio``: current amount over the wallet's own admitted mean (1 when no history).
* ``seq_spikes_72h``: earlier attempts in 72 hours at least 3x the then-current admitted mean.
* ``seq_same_target_escalation``: current amount over the latest amount to the same target in 10 minutes.

``seq_new_targets_60m`` and ``seq_new_transfer_targets_60m`` are redefined to
count *distinct* other new targets. Phase 5 counted attempts, so repeated
transfers to one new payee looked like fan-out.
"""
from collections import deque
from datetime import timedelta

from src.phase5.sequence import PROBE_CAP, PROBE_RATIO, SEQUENCE_FEATURES, SequenceState

SPIKE_RATIO = 3.0
SEQUENCE_FEATURES_V2 = [*SEQUENCE_FEATURES, "seq_unknown_probes_10m", "seq_spike_ratio", "seq_spikes_72h",
                        "seq_same_target_escalation"]


class SequenceStateV2(SequenceState):
    def __init__(self):
        super().__init__()
        self.long = deque()        # (ts, was_spike) for 72 hours
        self.n, self.mean = 0, 0.0

    def features(self, ts, amount, channel, device, target):
        base = super().features(ts, amount, channel, device, target)
        while self.long and ts - self.long[0][0] > timedelta(hours=72):
            self.long.popleft()
        limit = max(PROBE_CAP, PROBE_RATIO * amount)
        ten = [item for item in self.recent if ts - item[0] <= timedelta(minutes=10)]
        same = [item[1] for item in ten if target and item[2] == target]
        base.update({
            "seq_unknown_probes_10m": sum(1 for item in ten if item[1] <= limit and item[2] != target
                                          and (item[2] is None or item[5])),
            "seq_spike_ratio": round(amount / self.mean, 4) if self.n else 1.0,
            "seq_spikes_72h": sum(1 for _, spike in self.long if spike),
            "seq_same_target_escalation": round(amount / same[-1], 4) if same else 1.0,
            "seq_new_targets_60m": len({item[2] for item in self.recent if item[5] and item[2] != target}),
            "seq_new_transfer_targets_60m": len({item[2] for item in self.recent
                                                 if item[5] and item[3] and item[2] != target}),
        })
        return base

    def record(self, ts, amount, channel, device, target, *, learn, features):
        super().record(ts, amount, channel, device, target, learn=learn, features=features)
        self.long.append((ts, bool(self.n) and amount >= SPIKE_RATIO * self.mean))
        if learn:
            self.n += 1
            self.mean += (amount - self.mean) / self.n
