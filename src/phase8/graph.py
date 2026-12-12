"""Relationship-intelligence prototype (Layer D). EXPERIMENTAL and UNVALIDATED; not used in decisions.

Lightweight, causal cross-wallet features computed from earlier events only:

* ``recipient_fan_in_24h``: distinct other wallets that paid this recipient in 24 hours
  (mule accounts collect from many victims);
* ``recipient_first_seen_age_h``: hours since any wallet first paid this recipient;
* ``device_wallets_7d``: distinct other wallets seen on this device in 7 days;
* ``shared_counterparty_wallets_7d``: other wallets that paid any of this wallet's
  recent recipients.

Why it is not in the candidate: in the available data the relationships carry no
fraud signal. The synthetic generator draws legitimate payees from eight IDs shared by
every customer, the simulator gives fraud recipients unique IDs, and Handbook/TabFormer
have no transfers. Graph features would therefore learn generator artefacts. They need
real cross-wallet payment data (see the Phase 8 report, §8).
"""
from collections import defaultdict, deque
from datetime import timedelta


class RelationshipGraph:
    def __init__(self):
        self.recipient_events = defaultdict(deque)     # recipient -> deque[(ts, wallet)]
        self.recipient_first = {}
        self.device_events = defaultdict(deque)         # device -> deque[(ts, wallet)]
        self.wallet_recipients = defaultdict(deque)     # wallet -> deque[(ts, recipient)]

    @staticmethod
    def _prune(events, ts, window):
        while events and ts - events[0][0] > window:
            events.popleft()

    def features(self, ts, wallet, device, recipient):
        day, week = timedelta(hours=24), timedelta(days=7)
        out = {"recipient_fan_in_24h": 0, "recipient_first_seen_age_h": -1.0, "device_wallets_7d": 0,
               "shared_counterparty_wallets_7d": 0}
        if recipient:
            events = self.recipient_events[recipient]
            self._prune(events, ts, day)
            out["recipient_fan_in_24h"] = len({w for _, w in events if w != wallet})
            if recipient in self.recipient_first:
                out["recipient_first_seen_age_h"] = (ts - self.recipient_first[recipient]).total_seconds() / 3600
        if device:
            events = self.device_events[device]
            self._prune(events, ts, week)
            out["device_wallets_7d"] = len({w for _, w in events if w != wallet})
        mine = self.wallet_recipients[wallet]
        self._prune(mine, ts, week)
        others = set()
        for _, r in mine:
            for when, w in self.recipient_events.get(r, ()):
                if w != wallet and ts - when <= week:
                    others.add(w)
        out["shared_counterparty_wallets_7d"] = len(others)
        return out

    def record(self, ts, wallet, device, recipient):
        if recipient:
            self.recipient_events[recipient].append((ts, wallet))
            self.recipient_first.setdefault(recipient, ts)
            self.wallet_recipients[wallet].append((ts, recipient))
        if device:
            self.device_events[device].append((ts, wallet))
