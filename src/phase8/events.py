"""Shadow event contract v1 (Layer A: transaction integrity).

Production builds one event per scored payment and sends it to the isolated
shadow service. Identifiers are pseudonymised with HMAC-SHA256 under a deployment
key before they leave the serving process. Equality is preserved (so sequences and
known-target features still work), but the service never sees raw wallet, device,
merchant or recipient identifiers. Amounts and features travel because scoring needs
them; the service never logs them.
"""
import hashlib
import hmac
import math
from datetime import datetime, timezone

SCHEMA_VERSION = 1
CHANNELS = {"CARD_PRESENT", "CARD_NOT_PRESENT", "UPI_WALLET", "WIRE_TRANSFER"}
SERVING_ACTIONS = {"ALLOW", "REVIEW", "BLOCK"}
MAX_AMOUNT = 10_000_000_000.0


def pseudonym(key, value):
    if value is None or value == "":
        return None
    return hmac.new(key, str(value).encode(), hashlib.sha256).hexdigest()[:32]


def build_event(key, *, user_id, transaction_id, ts, amount, channel, device_id, merchant_id, recipient_id,
                recipient_age_days, features, serving_action, learn):
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": pseudonym(key, f"{user_id}\x1f{transaction_id}"),
        "wallet": pseudonym(key, user_id), "event_time": ts.astimezone(timezone.utc).isoformat(),
        "amount": float(amount), "channel": channel, "device": pseudonym(key, device_id),
        "merchant": pseudonym(key, merchant_id), "recipient": pseudonym(key, recipient_id),
        "recipient_age_days": recipient_age_days if recipient_id else None,
        "features": {k: float(v) for k, v in features.items()}, "serving_action": serving_action, "learn": bool(learn),
    }


def validate(event, required_features):
    """Return (event_with_parsed_time, None) or (None, reason). Malformed events never touch state."""
    try:
        if event.get("schema_version") != SCHEMA_VERSION:
            return None, "schema_version"
        if not isinstance(event.get("event_id"), str) or len(event["event_id"]) != 32:
            return None, "event_id"
        if not isinstance(event.get("wallet"), str) or len(event["wallet"]) != 32:
            return None, "wallet"
        when = datetime.fromisoformat(event["event_time"])
        if when.tzinfo is None:
            return None, "event_time"
        amount = float(event["amount"])
        if not (math.isfinite(amount) and 0 < amount <= MAX_AMOUNT):
            return None, "amount"
        if event.get("channel") not in CHANNELS or event.get("serving_action") not in SERVING_ACTIONS:
            return None, "enum"
        features = event.get("features") or {}
        if set(required_features) - set(features) or not all(math.isfinite(float(features[k])) for k in required_features):
            return None, "features"
        age = event.get("recipient_age_days")
        if age is not None and (not isinstance(age, int) or age < 0):
            return None, "recipient_age_days"
    except (KeyError, TypeError, ValueError):
        return None, "malformed"
    return {**event, "event_time": when.astimezone(timezone.utc), "amount": amount}, None
