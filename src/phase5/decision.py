"""Phase 5 decision guard: security rules, low-risk repeat relief and safe fallbacks.

The three signals stay distinct:
* ``probability``: Platt-calibrated XGBoost fraud probability;
* ``risk``: the hybrid score (probability, normalized anomaly, rule score),
  which is a ranking score and not a probability;
* rule and sequence signals: deterministic, explainable conditions.

Order of precedence (first match wins):
1. missing or non-finite inputs → REVIEW (conservative fallback);
2. existing account-takeover override → BLOCK;
3. sequence security rules S1–S3 → BLOCK;
4. existing first-low-value-after-location-change hold → REVIEW;
5. risk ≥ threshold → BLOCK, unless the payment qualifies for low-risk repeat
   relief, in which case REVIEW (or ALLOW within the wallet's own demonstrated
   velocity baseline and below a high-confidence probability);
6. risk ≥ review floor, risky authentication or S4 → REVIEW;
7. otherwise ALLOW.

Rule constants are threat-model choices fixed before development; they were
not fitted to any dataset.
"""
from dataclasses import dataclass, field
import math

from src.risk_engine import FLAG_THRESHOLD, hold_first_low_value_attempt, risky_authentication, takeover_pattern

RULES = {
    "S1_probe_then_new_payee": "Transfer to a new payee after at least two small probes to other targets in 10 minutes",
    "S2_new_payee_fanout": "Third or later new transfer payee within 60 minutes",
    "S3_velocity_unfamiliar": "Velocity at least four above the wallet's baseline in unfamiliar or unverified context",
    "S4_velocity_review": "Velocity at least four above the wallet's baseline in familiar context",
    "R1_low_risk_repeat": "Familiar, verified repeat to a known target at an ordinary amount",
    "F1_missing_input": "A required input was missing or non-finite",
}
PROBE_COUNT = 2
MIN_TRANSFER = 20.0
FANOUT_PRIOR_NEW_PAYEES = 2
VELOCITY_EXCESS = 4
CONFIDENT_PROBABILITY = .98
MIN_HISTORY = 3


@dataclass
class Decision:
    action: str                       # ALLOW, REVIEW or BLOCK
    rules: list = field(default_factory=list)


def familiar_context(f):
    return not (f["is_new_device"] or f["is_new_country"] or f["is_new_ip"] or f["recent_location_change"]
                or f.get("failed_auth_15m", 0) or not f.get("session_verified", 1))


def security_rules(f, s):
    hits = []
    new_payee = s["seq_is_transfer"] and s["seq_target_new"]
    if new_payee and s["seq_small_probes_10m"] >= PROBE_COUNT and f["amount"] >= MIN_TRANSFER:
        hits.append("S1_probe_then_new_payee")
    if new_payee and s["seq_new_transfer_targets_60m"] >= FANOUT_PRIOR_NEW_PAYEES:
        hits.append("S2_new_payee_fanout")
    if s["seq_velocity_excess"] >= VELOCITY_EXCESS and not familiar_context(f):
        hits.append("S3_velocity_unfamiliar")
    return hits


def low_risk_repeat(f, s):
    return bool(familiar_context(f) and not s["seq_target_new"] and s["seq_history_n"] >= MIN_HISTORY
                and f["amount_over_user_avg"] <= 1.0 and s["seq_escalation_10m"] <= 2.0)


def complete(*rows):
    return all(value is not None and isinstance(value, (int, float)) and math.isfinite(value)
               for row in rows for value in row.values())


def decide(f, s, risk, probability, threshold):
    if not complete(f, s, {"risk": risk, "probability": probability}):
        return Decision("REVIEW", ["F1_missing_input"])
    if takeover_pattern(f):
        return Decision("BLOCK", ["takeover_override"])
    hits = security_rules(f, s)
    if hits:
        return Decision("BLOCK", hits)
    if hold_first_low_value_attempt(f):
        return Decision("REVIEW", ["first_low_value_hold"])
    if risk >= threshold:
        if low_risk_repeat(f, s):
            within_baseline = s["seq_velocity_excess"] <= 0 and probability < CONFIDENT_PROBABILITY
            return Decision("ALLOW" if within_baseline else "REVIEW", ["R1_low_risk_repeat"])
        return Decision("BLOCK", ["score_threshold"])
    if s["seq_velocity_excess"] >= VELOCITY_EXCESS:
        return Decision("REVIEW", ["S4_velocity_review"])
    if risk >= FLAG_THRESHOLD or risky_authentication(f):
        return Decision("REVIEW", ["score_review_floor"])
    return Decision("ALLOW")


def audit_record(decision, *, model_version, risk, probability, threshold):
    """Decision log entry without amounts, identifiers or other customer data."""
    return {"model_version": model_version, "action": decision.action, "rules": list(decision.rules),
            "risk_score": round(float(risk), 4), "fraud_probability": round(float(probability), 4),
            "threshold": threshold}
