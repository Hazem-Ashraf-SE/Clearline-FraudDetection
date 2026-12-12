"""Shared synthetic history and time conventions for replay and what-if scoring."""
from datetime import timedelta
from zoneinfo import ZoneInfo

from src.features import UserState

CAIRO = ZoneInfo("Africa/Cairo")
HOME = {"device_id": "FAMILIAR-DEVICE", "country": "EG", "ip_address": "192.0.2.10"}
TAKEOVER = {"channel": "WIRE_TRANSFER", "hour": 2, "prior_attempts": 1,
            "country": "GB", "ip_address": "198.51.100.25", "new_device": True,
            "existing_beneficiary": False, "recipient_country": "GB", "recipient_age_days": 1}
PRESETS = {
    "Normal everyday purchase": {"amount": 32},
    "High-value unusual transfer": {"amount": 1200, "channel": "WIRE_TRANSFER"},
    "New device and foreign location": {"new_device": True, "country": "GB", "ip_address": "198.51.100.25"},
    "Multiple rapid payment attempts": {"amount": 5, "prior_attempts": 6},
    "Small test payment followed by transfer": {"amount": 1200, **TAKEOVER},
    "Newly created beneficiary": {"amount": 210, "channel": "UPI_WALLET", "existing_beneficiary": False,
                                 "recipient_country": "GB", "recipient_age_days": 0},
    "Failed logins followed by payment": {"amount": 320, "channel": "WIRE_TRANSFER", "new_device": True,
                                         "auth_failures": 6, "ip_address": "203.0.113.25",
                                         "existing_beneficiary": False},
    "Legitimate late-night payment": {"amount": 16, "hour": 23},
    "Legitimate high-value payment": {"amount": 850, "channel": "WIRE_TRANSFER",
                                       "prior_amounts": [700, 750, 800, 900, 1000]},
    "Account takeover attempt": {"amount": 950, "auth_failures": 6, **TAKEOVER},
}


def context(settings):
    return {"device_id": "UNRECOGNIZED-DEVICE" if settings.new_device else HOME["device_id"],
            "country": settings.country, "ip_address": str(settings.ip_address)}


def verified(settings):
    return not (settings.new_device or settings.country != HOME["country"] or settings.auth_failures)


def history(settings):
    local = settings.local_at.astimezone(CAIRO)
    for i, amount in enumerate(settings.prior_amounts):
        ts = (local - timedelta(days=len(settings.prior_amounts) - i)).replace(hour=8 + i % 10, minute=0)
        yield ts, amount


def recent_attempts(settings):
    for n in range(settings.prior_attempts, 0, -1):
        yield settings.local_at - timedelta(seconds=60 + n * 8)


def counterfactual_features(settings):
    profile = UserState()
    for ts, amount in history(settings):
        profile.features(float(amount), ts, "CARD_PRESENT", HOME["country"], HOME["device_id"])
        profile.record(float(amount), ts, "CARD_PRESENT", **HOME, local_ts=ts,
                       recipient_id=settings.recipient_id if settings.existing_beneficiary else None)
    current = context(settings)
    for ts in recent_attempts(settings):
        profile.features(5, ts, "CARD_NOT_PRESENT", current["country"], current["device_id"])
        profile.record(5, ts, "CARD_NOT_PRESENT", **current, learn=False)
    return profile.features(
        float(settings.amount), settings.local_at, settings.channel, **current,
        recipient_id=settings.recipient_id, recipient_country=settings.recipient_country,
        recipient_age_days=settings.recipient_age_days, local_ts=settings.local_at.astimezone(CAIRO),
        home_country=HOME["country"], failed_auth_15m=settings.auth_failures,
        location_change=settings.country != HOME["country"], session_verified=verified(settings),
    )
