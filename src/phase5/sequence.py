"""Causal per-wallet sequence features computed alongside ``UserState``.

Every input is already in the wallet's authorization request: timestamp,
amount, channel, device and payment target. The target is ``recipient_id``
for transfers and ``merchant_id`` for card payments; both are fields of the
existing API schemas. Features use only attempts that precede the current
one. Learned state (known targets, velocity baseline) changes only for
admitted payments, mirroring how ``UserState`` learns.
"""
from collections import deque
from datetime import timedelta
import math

TRANSFER_CHANNELS = {"UPI_WALLET", "WIRE_TRANSFER"}
SEQUENCE_FEATURES = [
    "seq_is_transfer", "seq_target_new", "seq_same_target_10m", "seq_distinct_targets_10m",
    "seq_small_probes_10m", "seq_new_targets_60m", "seq_new_transfer_targets_60m", "seq_amount_cv_10m",
    "seq_escalation_10m", "seq_duplicates_2m", "seq_burst_baseline", "seq_velocity_excess",
    "seq_device_continuity", "seq_history_n",
]
PROBE_CAP = 10.0       # a probe is at most $10 ...
PROBE_RATIO = .25      # ... or a quarter of the current amount, whichever is larger


def target_of(channel, recipient_id=None, merchant_id=None):
    return (recipient_id or None) if channel in TRANSFER_CHANNELS else (merchant_id or recipient_id or None)


class SequenceState:
    def __init__(self):
        self.recent = deque()           # (ts, amount, target, is_transfer, device, target_was_new)
        self.known_targets = set()
        self.burst_baseline = 0
        self.history_n = 0
        self.last = None

    def _window(self, ts, minutes):
        return [item for item in self.recent if ts - item[0] <= timedelta(minutes=minutes)]

    def features(self, ts, amount, channel, device, target):
        if self.last is not None and ts < self.last:
            raise ValueError("Sequence timestamp predates the latest attempt for this wallet")
        while self.recent and ts - self.recent[0][0] > timedelta(minutes=60):
            self.recent.popleft()
        ten, two = self._window(ts, 10), self._window(ts, 2)
        is_transfer = channel in TRANSFER_CHANNELS
        probe_limit = max(PROBE_CAP, PROBE_RATIO * amount)
        amounts = [item[1] for item in ten] + [amount]
        mean = sum(amounts) / len(amounts)
        cv = (math.sqrt(sum((a - mean) ** 2 for a in amounts) / len(amounts)) / mean) if len(amounts) > 1 else 0.0
        peak = max((item[1] for item in ten), default=0.0)
        return {
            "seq_is_transfer": int(is_transfer),
            "seq_target_new": int(bool(target) and target not in self.known_targets),
            "seq_same_target_10m": sum(1 for item in ten if target and item[2] == target),
            "seq_distinct_targets_10m": len({item[2] for item in ten if item[2]}),
            "seq_small_probes_10m": sum(1 for item in ten if item[1] <= probe_limit and item[2] != target),
            "seq_new_targets_60m": sum(1 for item in self.recent if item[5]),
            "seq_new_transfer_targets_60m": sum(1 for item in self.recent if item[5] and item[3]),
            "seq_amount_cv_10m": round(cv, 4),
            "seq_escalation_10m": round(amount / peak, 4) if peak else 1.0,
            "seq_duplicates_2m": sum(1 for item in two if item[2] == target and abs(item[1] - amount) < .005),
            "seq_burst_baseline": self.burst_baseline,
            "seq_velocity_excess": max(0, len(ten) - self.burst_baseline),
            "seq_device_continuity": int(all(item[4] == device for item in ten)),
            "seq_history_n": self.history_n,
        }

    def record(self, ts, amount, channel, device, target, *, learn, features):
        self.last = ts
        self.recent.append((ts, amount, target, channel in TRANSFER_CHANNELS, device,
                            bool(features["seq_target_new"])))
        if learn:
            self.history_n += 1
            if target:
                self.known_targets.add(target)
            # Velocity the customer demonstrably sustains on admitted payments.
            self.burst_baseline = max(self.burst_baseline, len(self._window(ts, 10)) - 1)
