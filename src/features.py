"""Causal behavioral features shared by training and live authorization."""
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import math

FEATURE_ORDER = [
    "amount", "hour", "day_of_week", "is_weekend", "is_late_night",
    "time_since_prev_txn_min", "txns_last_10min", "txns_last_1h", "txns_last_24h",
    "user_avg_amount", "amount_over_user_avg", "amount_zscore", "is_new_device",
    "is_new_country", "is_channel_switch", "is_unusual_hour", "is_new_recipient",
    "is_new_overseas_recipient", "is_recent_recipient", "is_new_ip",
    "recent_location_change", "recent_small_purchase",
]
AUTH_FEATURE_ORDER = [*FEATURE_ORDER, "failed_auth_15m"]


def utc(ts):
    return ts.astimezone(timezone.utc) if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


@dataclass
class UserState:
    n: int = 0
    mean: float = 0.0
    m2: float = 0.0
    attempts: deque = field(default_factory=deque)
    known_devices: set = field(default_factory=set)
    known_countries: set = field(default_factory=set)
    known_hours: set = field(default_factory=set)
    known_recipients: set = field(default_factory=set)
    known_ips: set = field(default_factory=set)
    last_channel: str | None = None
    last_attempt: datetime | None = None

    def dump(self):
        def encode(value):
            if isinstance(value, datetime):
                return value.isoformat()
            return list(value)

        return json.dumps(vars(self), default=encode)

    @classmethod
    def load(cls, data):
        row = json.loads(data)
        row["attempts"] = deque(
            (datetime.fromisoformat(ts), small_purchase) for ts, small_purchase in row["attempts"]
        )
        if row["last_attempt"]:
            row["last_attempt"] = datetime.fromisoformat(row["last_attempt"])
        for key in ("known_devices", "known_countries", "known_hours", "known_recipients", "known_ips"):
            row[key] = set(row[key])
        return cls(**row)

    @property
    def amount_std(self):
        return math.sqrt(max(self.m2, 0) / (self.n - 1)) if self.n > 1 else 0

    def features(self, amount, ts, channel, country, device_id, *, recipient_id=None,
                 recipient_country=None, recipient_age_days=None, ip_address=None,
                 location_change=False, local_ts=None, home_country=None,
                 failed_auth_15m=0, session_verified=True):
        ts = utc(ts)
        local_ts = local_ts or ts
        if self.last_attempt and ts < self.last_attempt:
            raise ValueError("Transaction timestamp predates the latest attempt for this user")
        while self.attempts and ts - self.attempts[0][0] > timedelta(days=1):
            self.attempts.popleft()

        hour_count = minute_count = 0
        small_purchase = False
        for attempt_ts, is_small_purchase in reversed(self.attempts):
            minutes = (ts - attempt_ts).total_seconds() / 60
            if minutes > 60:
                break
            hour_count += 1
            if minutes <= 10:
                minute_count += 1
                small_purchase |= minutes <= 5 and is_small_purchase
        since_last = (ts - self.last_attempt).total_seconds() / 60 if self.last_attempt else 1440
        std = self.amount_std
        average = self.mean if self.n else amount
        new_recipient = bool(recipient_id and recipient_id not in self.known_recipients)
        return {
            "amount": amount,
            "hour": local_ts.hour,
            "day_of_week": local_ts.weekday(),
            "is_weekend": int(local_ts.weekday() >= 5),
            "is_late_night": int(local_ts.hour <= 5 or local_ts.hour >= 23),
            "time_since_prev_txn_min": min(since_last, 1440.0),
            "txns_last_10min": minute_count,
            "txns_last_1h": hour_count,
            "txns_last_24h": len(self.attempts),
            "user_avg_amount": round(average, 2),
            "amount_over_user_avg": round(amount / average, 3),
            "amount_zscore": round((amount - self.mean) / std, 3) if std else 0.0,
            "is_new_device": int(bool(self.known_devices) and device_id not in self.known_devices),
            "is_new_country": int(bool(self.known_countries) and country not in self.known_countries),
            "is_channel_switch": int(bool(self.last_channel) and self.last_channel != channel),
            "is_unusual_hour": int(self.n >= 3 and local_ts.hour not in self.known_hours),
            "is_new_recipient": int(new_recipient),
            "is_new_overseas_recipient": int(
                new_recipient and bool(recipient_country) and recipient_country != (home_country or country)
            ),
            "is_recent_recipient": int(recipient_age_days is not None and recipient_age_days <= 7),
            "is_new_ip": int(bool(ip_address and self.known_ips) and ip_address not in self.known_ips),
            "recent_location_change": int(location_change),
            "recent_small_purchase": int(small_purchase),
            "failed_auth_15m": failed_auth_15m if not session_verified else 0,
            "session_verified": int(session_verified),
        }

    def record(self, amount, ts, channel, country, device_id, *, learn=True,
               recipient_id=None, ip_address=None, local_ts=None):
        ts = utc(ts)
        self.last_attempt = ts
        self.attempts.append((ts, amount <= 10 and channel.startswith("CARD")))
        if not learn:
            return
        self.n += 1
        delta = amount - self.mean
        self.mean += delta / self.n
        self.m2 += delta * (amount - self.mean)
        self.known_devices.add(device_id)
        self.known_countries.add(country)
        self.known_hours.add((local_ts or ts).hour)
        self.last_channel = channel
        if recipient_id:
            self.known_recipients.add(recipient_id)
        if ip_address:
            self.known_ips.add(ip_address)


def can_learn(features):
    """Exclude untrusted context from the usual-behavior baseline."""
    return not (
        features["recent_location_change"]
        or (features["is_new_country"] and (features["is_new_device"] or features["is_new_ip"]))
    )


class UserStateStore:
    def __init__(self):
        self._states = {}

    def compute_features(self, user_id, amount, ts, channel, country, device_id,
                         *, learn=True, **context):
        state = self._states.setdefault(user_id, UserState())
        features = state.features(amount, ts, channel, country, device_id, **context)
        state.record(
            amount, ts, channel, country, device_id, learn=learn and can_learn(features),
            **{key: context[key] for key in ("recipient_id", "ip_address", "local_ts") if key in context}
        )
        return features
