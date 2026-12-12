"""Real-wallet data contract v2 (design + validators). No real data exists in this repository.

* ``SIGNALS``: every candidate signal with security value, availability today, privacy
  sensitivity, reliability, acquisition cost and inference-time availability (1 = low,
  3 = high). Availability "contract" means the field exists in the API contract today;
  "absent" means it must be acquired.
* ``validate_v2``: schema validation of the optional v2 fields on top of the v1 event.
* ``quality_report``: availability, freshness and invalid rates for a batch of events.
* ``label_state``: a point-in-time label for an event, given outcome records, using
  only records known at ``as_of`` (no future leakage). "Unreported" is never
  "legitimate"; immature events are "insufficiently_mature".
* ``MATURITY_DAYS``: initial windows per payment type. These are ASSUMPTIONS to be
  replaced by measured investigation and dispute timelines; they are not universal.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

SIGNALS = {
    # name: (group, security, availability, privacy, reliability, cost, inference_time)
    "issuer_response_code": ("authorization", 3, "absent", 1, 3, 2, True),
    "authorization_outcome": ("authorization", 3, "absent", 1, 3, 1, True),
    "authorization_attempt_id": ("authorization", 2, "absent", 1, 3, 1, True),
    "merchant_category_code": ("merchant", 3, "absent", 1, 3, 1, True),
    "merchant_id": ("merchant", 2, "contract", 1, 2, 1, True),
    "recipient_account_age_days": ("recipient", 3, "contract", 2, 2, 2, True),
    "recipient_verified_relationship": ("recipient", 2, "absent", 2, 2, 2, True),
    "account_tenure_days": ("customer", 2, "absent", 1, 3, 1, True),
    "device_risk_score": ("security", 3, "absent", 3, 2, 3, True),
    "session_verified": ("security", 3, "contract", 2, 3, 1, True),
    "failed_auth_15m": ("security", 3, "contract", 2, 3, 1, True),
    "security_alert": ("security", 2, "absent", 2, 2, 2, True),
    "confirmed_unauthorized": ("outcome", 3, "absent", 3, 3, 2, False),
    "chargeback_outcome": ("outcome", 3, "absent", 2, 3, 2, False),
    "dispute_outcome": ("outcome", 3, "absent", 2, 2, 2, False),
    "investigation_outcome": ("outcome", 2, "partial", 2, 2, 1, False),
    "customer_confirmed_legitimate": ("outcome", 2, "partial", 2, 2, 1, False),
}
V2_FIELDS = {"authorization_outcome": {"APPROVED", "DECLINED", "ERROR"}, "issuer_response_code": None,
             "merchant_category_code": None, "account_tenure_days": None}
MATURITY_DAYS = {"card": 120, "wallet_transfer": 60, "bank_transfer": 90}    # assumptions, see docstring
FRESHNESS_SECONDS = 5


def priority(name):
    group, security, availability, privacy, reliability, cost, inference = SIGNALS[name]
    return round(security * 2 + reliability + (1 if inference else 0) - privacy - cost * .5, 2)


def ranked():
    return sorted(SIGNALS, key=lambda n: (-priority(n), n))


def validate_v2(event):
    problems = []
    outcome = event.get("authorization_outcome")
    if outcome is not None and outcome not in V2_FIELDS["authorization_outcome"]:
        problems.append("authorization_outcome")
    code = event.get("issuer_response_code")
    if code is not None and not (isinstance(code, str) and 1 <= len(code) <= 4 and code.isalnum()):
        problems.append("issuer_response_code")
    mcc = event.get("merchant_category_code")
    if mcc is not None and not (isinstance(mcc, str) and len(mcc) == 4 and mcc.isdigit()):
        problems.append("merchant_category_code")
    tenure = event.get("account_tenure_days")
    if tenure is not None and not (isinstance(tenure, int) and tenure >= 0):
        problems.append("account_tenure_days")
    return problems


def quality_report(events, received_at):
    """events: list of dicts with event_time (datetime) and optional v2 fields."""
    n = max(len(events), 1)
    availability = {f: sum(e.get(f) is not None for e in events) / n for f in V2_FIELDS}
    invalid = Counter(p for e in events for p in validate_v2(e))
    late = sum((received_at - e["event_time"]).total_seconds() > FRESHNESS_SECONDS for e in events)
    return {"events": len(events), "availability": availability, "invalid": dict(invalid), "stale_share": late / n}


@dataclass(frozen=True)
class Outcome:
    kind: str            # confirmed_fraud | confirmed_legitimate | investigation_opened | chargeback | dispute_won
    known_at: datetime


LABEL_STATES = ("confirmed_fraud", "confirmed_legitimate", "pending_investigation", "unresolved",
                "insufficiently_mature")


def label_state(event_time, payment_type, outcomes, as_of):
    """Point-in-time label. Outcomes known after ``as_of`` are ignored (no leakage)."""
    known = [o for o in outcomes if o.known_at <= as_of]
    fraud = any(o.kind in ("confirmed_fraud", "chargeback") for o in known)
    legit = any(o.kind in ("confirmed_legitimate", "dispute_won") for o in known)
    if fraud and legit:
        return "unresolved"
    if fraud:
        return "confirmed_fraud"
    if legit:
        return "confirmed_legitimate"
    if any(o.kind == "investigation_opened" for o in known):
        return "pending_investigation"
    if as_of - event_time < timedelta(days=MATURITY_DAYS[payment_type]):
        return "insufficiently_mature"
    return "unresolved"      # mature but unreported: not assumed legitimate


# Missing-signal degradation policy (Section 7 of the Phase 9 report). Each entry states the
# signal's decision role and the compensating evidence; "measured" refers to the Phase 9
# missing-signal experiment. No entry treats missing as safe or as fraudulent.
DEGRADATION = {
    "recipient_age_days": {"role": "S2 fan-out maturity, R4 cap", "policy": "treat as young (conservative), which "
                           "removes the S2R/R4 relief only; models and other rules unchanged"},
    "merchant_category_code": {"role": "absent today", "policy": "no effect; listed as a dependency for look-alikes"},
    "issuer_response_code": {"role": "absent today", "policy": "no effect; would separate card testing from retries"},
    "device_context": {"role": "S3/S5/takeover rules, familiar-context reliefs", "policy": "treat as unfamiliar "
                       "(removes reliefs, can enable S3/S5); measured"},
    "customer_history": {"role": "baselines, ratios, reliefs need >= 3 admitted payments", "policy": "cold start: no "
                         "relief, model and hard rules decide; measured on limited-history scenarios"},
    "sequence_inputs": {"role": "guard inputs", "policy": "non-finite → REVIEW (F1); measured in Phase 7"},
    "delayed_events": {"role": "ordering", "policy": "shadow drops out-of-order events (counted); serving rejects "
                       "out-of-order with 409"},
}
