"""Phase 6 decision guard (v2).

Changes from Phase 5, each traced to a measured development failure:
* inputs of any real numeric type (including numpy float32 from XGBoost) are
  accepted. Phase 5 treated float32 as missing, which sent every live
  decision to REVIEW;
* S1 counts only probes to unknown targets, so purchases at the wallet's own
  merchants are no longer probes;
* S5 blocks a transfer to a new payee from a new device combined with at least
  two of: new country, unverified session, failed authentication (dev v2: any one
  of them alone caused synthetic false blocks);
* R2: a score-only block of an ordinary transfer to a new payee from a familiar,
  verified session becomes REVIEW;
* S6 (same-payee transfer escalation) and S7 (sustained spending spike that the
  specialist also scores at least .3) add REVIEW floors. Dev v2 limited S6 to
  transfers and tied S7 to the specialist: spikes alone reviewed 2% of
  legitimate TabFormer card payments;
* an optional specialist detector (sequence-aware model) blocks only when
  corroborated by the main risk at review level or by a sustained spike.
  Otherwise it reviews, and relief R1 caps it at REVIEW.

Precedence (first match wins): F1 → takeover → S1/S2/S3/S5 → low-value hold →
specialist → score threshold (R1/R2 relief) → review floors (S4/S6/S7, score,
risky authentication) → ALLOW.
"""
from dataclasses import dataclass, field
import math
from numbers import Real

import numpy as np

from src.risk_engine import FLAG_THRESHOLD, hold_first_low_value_attempt, risky_authentication, takeover_pattern

RULES = {
    "F1_missing_input": "A required input was missing or non-finite",
    "S1_unknown_probes_then_new_payee": "Transfer to a new payee after at least two small probes to unknown targets in 10 minutes",
    "S2_new_payee_fanout": "Third or later new transfer payee within 60 minutes",
    "S3_velocity_unfamiliar": "Velocity at least four above the wallet's baseline in unfamiliar or unverified context",
    "S5_new_device_new_payee": "New-payee transfer from a new device with a new country, unverified session or failed authentication",
    "SP_specialist": "Sequence-aware specialist detector above its frozen threshold",
    "R1_low_risk_repeat": "Familiar, verified repeat to a known target at an ordinary amount",
    "R2_trusted_new_payee": "Ordinary new-payee transfer from a familiar, verified session without probes or spikes",
    "S4_velocity_review": "Velocity at least four above the wallet's baseline in familiar context",
    "S6_payee_escalation_review": "Amount escalates at least 1.5x to the same target within 10 minutes and is at least twice the usual",
    "S7_spending_spike_review": "Second payment of at least 3x the usual within 72 hours, specialist at least .3",
    "SP_specialist_review": "Specialist above threshold without corroboration",
}
PROBE_COUNT, MIN_TRANSFER, FANOUT_PRIOR_NEW_PAYEES, VELOCITY_EXCESS = 2, 20.0, 2, 4
CONFIDENT_PROBABILITY, MIN_HISTORY = .98, 3
TRUSTED_NEW_PAYEE_RATIO, ESCALATION, ESCALATION_RATIO, SPIKE_RATIO = 1.5, 1.5, 2.0, 3.0
SPIKE_SPECIALIST = .3


@dataclass
class Decision:
    action: str
    rules: list = field(default_factory=list)


def _finite(value):
    return isinstance(value, (Real, np.number, bool, np.bool_)) and math.isfinite(float(value))


def familiar_context(f):
    return not (f["is_new_device"] or f["is_new_country"] or f["is_new_ip"] or f["recent_location_change"]
                or f.get("failed_auth_15m", 0) or not f.get("session_verified", 1))


def security_rules(f, s):
    hits = []
    new_payee = bool(s["seq_is_transfer"] and s["seq_target_new"])
    if new_payee and s["seq_unknown_probes_10m"] >= PROBE_COUNT and f["amount"] >= MIN_TRANSFER:
        hits.append("S1_unknown_probes_then_new_payee")
    if new_payee and s["seq_new_transfer_targets_60m"] >= FANOUT_PRIOR_NEW_PAYEES:
        hits.append("S2_new_payee_fanout")
    if s["seq_velocity_excess"] >= VELOCITY_EXCESS and not familiar_context(f):
        hits.append("S3_velocity_unfamiliar")
    if new_payee and f["is_new_device"] and (int(bool(f["is_new_country"])) + int(not f.get("session_verified", 1))
                                             + int(f.get("failed_auth_15m", 0) >= 1)) >= 2:
        hits.append("S5_new_device_new_payee")
    return hits


def low_risk_repeat(f, s):
    return bool(familiar_context(f) and not s["seq_target_new"] and s["seq_history_n"] >= MIN_HISTORY
                and f["amount_over_user_avg"] <= 1.0 and s["seq_escalation_10m"] <= 2.0)


def trusted_new_payee(f, s):
    return bool(familiar_context(f) and s["seq_is_transfer"] and s["seq_target_new"]
                and s["seq_history_n"] >= MIN_HISTORY and f["amount_over_user_avg"] <= TRUSTED_NEW_PAYEE_RATIO
                and not s["seq_unknown_probes_10m"] and not s["seq_spikes_72h"])


def spike(s):
    return bool(s["seq_spike_ratio"] >= SPIKE_RATIO and s["seq_spikes_72h"] >= 1)


def static_floors(f, s):
    hits = []
    if s["seq_velocity_excess"] >= VELOCITY_EXCESS:
        hits.append("S4_velocity_review")
    if (s["seq_is_transfer"] and s["seq_same_target_escalation"] >= ESCALATION
            and f["amount_over_user_avg"] >= ESCALATION_RATIO):
        hits.append("S6_payee_escalation_review")
    return hits


def review_floors(f, s, specialist=None):
    hits = static_floors(f, s)
    if specialist is not None and spike(s) and specialist >= SPIKE_SPECIALIST:
        hits.append("S7_spending_spike_review")
    return hits


def decide(f, s, risk, probability, threshold, specialist=None, specialist_threshold=None):
    scores = {"risk": risk, "probability": probability}
    if specialist_threshold is not None:
        scores["specialist"] = specialist
    if not all(_finite(v) for row in (f, s, scores) for v in row.values()):
        return Decision("REVIEW", ["F1_missing_input"])
    if takeover_pattern(f):
        return Decision("BLOCK", ["takeover_override"])
    hits = security_rules(f, s)
    if hits:
        return Decision("BLOCK", hits)
    if hold_first_low_value_attempt(f):
        return Decision("REVIEW", ["first_low_value_hold"])
    relief = low_risk_repeat(f, s)
    if specialist_threshold is not None and specialist >= specialist_threshold:
        if relief:
            return Decision("REVIEW", ["SP_specialist", "R1_low_risk_repeat"])
        if risk >= FLAG_THRESHOLD or s["seq_spikes_72h"] >= 1:
            return Decision("BLOCK", ["SP_specialist"])
        return Decision("REVIEW", ["SP_specialist_review"])
    if risk >= threshold:
        if relief:
            within = s["seq_velocity_excess"] <= 0 and probability < CONFIDENT_PROBABILITY
            return Decision("ALLOW" if within else "REVIEW", ["R1_low_risk_repeat"])
        if trusted_new_payee(f, s):
            return Decision("REVIEW", ["R2_trusted_new_payee"])
        return Decision("BLOCK", ["score_threshold"])
    floors = review_floors(f, s, specialist if specialist_threshold is not None else None)
    if floors:
        return Decision("REVIEW", floors)
    if risk >= FLAG_THRESHOLD or risky_authentication(f):
        return Decision("REVIEW", ["score_review_floor"])
    return Decision("ALLOW")


class Masks:
    """Vectorized, threshold-independent parts of ``decide`` (parity is tested)."""

    def __init__(self, records, probability, numeric):
        self.missing = ~np.isfinite(numeric).all(axis=1)
        self.takeover = np.array([takeover_pattern(r) for r in records], bool)
        self.security = np.array([bool(security_rules(r, r)) for r in records], bool)
        self.hold = np.array([hold_first_low_value_attempt(r) for r in records], bool)
        self.relief = np.array([low_risk_repeat(r, r) for r in records], bool)
        self.trusted = np.array([trusted_new_payee(r, r) for r in records], bool)
        self.floors = np.array([bool(static_floors(r, r)) for r in records], bool)
        self.spike = np.array([spike(r) for r in records], bool)
        self.spiked = np.array([r["seq_spikes_72h"] >= 1 for r in records], bool)
        self.risky = np.array([risky_authentication(r) for r in records], bool)
        excess = np.array([r["seq_velocity_excess"] for r in records])
        self.within = (excess <= 0) & (probability < CONFIDENT_PROBABILITY)

    def actions(self, risk, threshold, specialist=None, specialist_threshold=None):
        early = ~self.missing & ~self.takeover & ~self.security & ~self.hold
        active = specialist_threshold is not None
        spec = early & (specialist >= specialist_threshold) if active else np.zeros_like(early)
        corroborated = (risk >= FLAG_THRESHOLD) | self.spiked
        score = early & ~spec & (risk >= threshold)
        block = ~self.missing & (self.takeover | self.security | (spec & ~self.relief & corroborated)
                                 | (score & ~self.relief & ~self.trusted))
        review = (self.missing | (~self.missing & ~self.takeover & ~self.security & self.hold)
                  | (spec & (self.relief | ~corroborated)) | (score & self.relief & ~self.within)
                  | (score & ~self.relief & self.trusted))
        rest = early & ~spec & ~score
        s7 = self.spike & (specialist >= SPIKE_SPECIALIST) if active else np.zeros_like(early)
        review |= rest & (self.floors | s7 | (risk >= FLAG_THRESHOLD) | self.risky)
        return block, review & ~block


def audit_record(decision, *, model_version, risk, probability, threshold):
    return {"model_version": model_version, "action": decision.action, "rules": list(decision.rules),
            "risk_score": round(float(risk), 4), "fraud_probability": round(float(probability), 4),
            "threshold": threshold}
