"""Phase 8 decision guard (v4), versioned ``guard-4.0``.

Everything in v3 is kept except where a diagnosed failure required a change.

* **S10 enumeration** (replaces S8/S8B): BLOCK a card-not-present payment of at most
  $5 when at least ``CADENCE_2M`` earlier tiny CNP attempts happened within 2 minutes,
  at least ``ENUM_10M`` within 10 minutes, and velocity is at least 2 above the wallet's
  matured baseline. It does not depend on amount variation (constant-amount testing
  evaded S8/S8B), and legitimate retries of ordinary amounts are not tiny.
  **S10R** reviews tiny CNP bursts that are slower (at least 2 earlier attempts in
  10 minutes, velocity at least 2).
* **S10B corroborated enumeration** (dev v2): a slower tiny CNP burst (the S10R
  condition) is BLOCKED when main model risk >= ``ENUM_RISK`` (2.0 = off). It restores
  Phase 7 S8B-style protection without S8B's amount-variation requirement.
* **S2 tiers**: young, unknown-age, high-exposure (>= 1x usual) or unfamiliar fan-out
  → BLOCK. Established-payee fan-out with exposure below ``ALLOW_EXPOSURE`` in a
  familiar, verified session → ALLOW (bounded loss; probe-led attacks of $20 or
  more are still blocked by S1 first). Otherwise REVIEW
  (cap; no score may block).
* **R4 established small transfer**: a transfer to a new payee aged > 90 days, of at
  most 0.25x usual, in a familiar verified session, cannot be blocked
  by a model score alone (specialist or threshold). It is REVIEWED instead. Rules S1,
  S3, S5 and S10 still block.
* **S9** uses ``SPIKE_FEATURE`` (``seq_spikes_72h`` or ``seq_spikes_7d``), selected in development.
* ``STEP_UP_AUTHENTICATION`` is reserved: the wallet has no verified step-up channel,
  so the guard never returns it (interface only).
"""
from dataclasses import dataclass, field
import math
from numbers import Real

import numpy as np

from src.phase7.decision import (
    CONFIDENT_PROBABILITY, CUSTOMER_MESSAGES, ESCALATION, ESCALATION_RATIO, MIN_HISTORY, MIN_TRANSFER,
    PROBE_COUNT, REPEAT_CAP, REPEAT_CV, REPEAT_RATIO, SPIKE_BLOCK_SPECIALIST, SPIKE_RATIO, SPIKE_SPECIALIST,
    TRUSTED_NEW_PAYEE_RATIO, VELOCITY_EXCESS, FANOUT_PRIOR_NEW_PAYEES,
)
from src.phase7.sequence import YOUNG_PAYEE_DAYS
from src.risk_engine import FLAG_THRESHOLD, hold_first_low_value_attempt, risky_authentication, takeover_pattern

VERSION = "guard-4.0"
ACTIONS = ("ALLOW", "REVIEW", "BLOCK")
RESERVED_ACTIONS = ("STEP_UP_AUTHENTICATION",)
TINY = 5.0
CADENCE_2M, ENUM_10M, ENUM_EXCESS = 3, 3, 2
SLOW_ENUM_10M = 2
ENUM_RISK = 2.0
FANOUT_BLOCK_EXPOSURE = 1.0
ALLOW_EXPOSURE = 0.0
SMALL_TRANSFER_RATIO = .25
SPIKE_FEATURE = "seq_spikes_72h"
RULES = {
    "F1_missing_input": "A required input was missing or non-finite",
    "takeover_override": "Account-takeover login and payment sequence",
    "S1_unknown_probes_then_new_payee": "Transfer to a new payee after small probes to unknown targets",
    "S2_new_payee_fanout": "Several new payees in an hour with young payees, high exposure or unfamiliar context",
    "S2A_negligible_established_fanout": "Several new established payees at negligible exposure",
    "S2R_low_exposure_fanout_review": "Several new established payees at low exposure",
    "S3_velocity_unfamiliar": "Velocity far above the wallet's baseline in unfamiliar or unverified context",
    "S5_new_device_new_payee": "New-payee transfer from a new device with two further risk signals",
    "S10_enumeration": "Rapid repeated tiny card-not-present attempts above the wallet's baseline",
    "S10R_enumeration_review": "Repeated tiny card-not-present attempts above the wallet's baseline",
    "S10B_enumeration_corroborated": "Repeated tiny card-not-present attempts, corroborated by the model",
    "S9_sustained_spike": "Repeated spending far above the usual, confirmed by the specialist",
    "SP_specialist": "Sequence specialist strongly indicates fraud, corroborated",
    "SP_specialist_review": "Sequence specialist indicates fraud without corroboration",
    "R1_low_risk_repeat": "Familiar verified repeat to a known target at an ordinary amount",
    "R2_trusted_new_payee": "Ordinary new-payee transfer in a familiar verified session",
    "R3_consistent_repeat": "Consistent low-value card-present repeat at a known target",
    "R4_established_small_transfer": "Small transfer to an established new payee; model signal reviewed, not blocked",
    "S4_velocity_review": "Velocity far above the wallet's baseline in familiar context",
    "S6_payee_escalation_review": "Rapid amount escalation to the same payee",
    "S7_spending_spike_review": "Repeated spending far above the usual",
    "score_threshold": "Model risk above the block threshold",
    "score_review_floor": "Model risk in the review band, confirmed by the specialist",
    "risky_authentication": "Repeated failed authentication on an unverified session",
    "first_low_value_hold": "First low-value attempt after a rapid login-country change",
}


@dataclass
class Decision:
    action: str
    rules: list = field(default_factory=list)
    version: str = VERSION


def _finite(value):
    return isinstance(value, (Real, np.number, bool, np.bool_)) and math.isfinite(float(value))


def familiar_context(f):
    return not (f["is_new_device"] or f["is_new_country"] or f["is_new_ip"] or f["recent_location_change"]
                or f.get("failed_auth_15m", 0) or not f.get("session_verified", 1))


def established_payee(s):
    return s["seq_recipient_age"] > YOUNG_PAYEE_DAYS


def enumeration(f, s):
    if not (s["seq_is_cnp"] and f["amount"] <= TINY and s["seq_velocity_excess"] >= ENUM_EXCESS):
        return None
    if s["seq_cnp_tiny_2m"] >= CADENCE_2M and s["seq_cnp_tiny_10m"] >= ENUM_10M:
        return "block"
    if s["seq_cnp_tiny_10m"] >= SLOW_ENUM_10M:
        return "review"
    return None


def blocking_rules(f, s):
    hits = []
    new_payee = bool(s["seq_is_transfer"] and s["seq_target_new"])
    if new_payee and s["seq_unknown_probes_10m"] >= PROBE_COUNT and f["amount"] >= MIN_TRANSFER:
        hits.append("S1_unknown_probes_then_new_payee")
    if s["seq_velocity_excess"] >= VELOCITY_EXCESS and not familiar_context(f):
        hits.append("S3_velocity_unfamiliar")
    if new_payee and f["is_new_device"] and (int(bool(f["is_new_country"])) + int(not f.get("session_verified", 1))
                                             + int(f.get("failed_auth_15m", 0) >= 1)) >= 2:
        hits.append("S5_new_device_new_payee")
    if enumeration(f, s) == "block":
        hits.append("S10_enumeration")
    return hits


def fanout(f, s):
    if not (s["seq_is_transfer"] and s["seq_target_new"] and s["seq_new_transfer_targets_60m"] >= FANOUT_PRIOR_NEW_PAYEES):
        return None
    if (s["seq_young_new_payees_60m"] >= 1 or s["seq_new_payee_exposure_60m"] >= FANOUT_BLOCK_EXPOSURE
            or not familiar_context(f)):
        return "block"
    if s["seq_new_payee_exposure_60m"] < ALLOW_EXPOSURE:
        return "allow"
    return "review"


def small_established_transfer(f, s):
    return bool(s["seq_is_transfer"] and s["seq_target_new"] and established_payee(s) and familiar_context(f)
                and f["amount_over_user_avg"] <= SMALL_TRANSFER_RATIO and s["seq_history_n"] >= MIN_HISTORY)


def spike(s):
    return bool(s["seq_spike_ratio"] >= SPIKE_RATIO and s[SPIKE_FEATURE] >= 1)


def low_risk_repeat(f, s):
    return bool(familiar_context(f) and not s["seq_target_new"] and s["seq_history_n"] >= MIN_HISTORY
                and f["amount_over_user_avg"] <= 1.0 and s["seq_escalation_10m"] <= 2.0)


def consistent_repeat(f, s):
    return bool(low_risk_repeat(f, s) and not s["seq_is_transfer"] and not s["seq_is_cnp"]
                and s["seq_same_target_10m"] >= 1 and s["seq_amount_cv_10m"] <= REPEAT_CV
                and (f["amount"] <= REPEAT_CAP or f["amount_over_user_avg"] <= REPEAT_RATIO) and not s["seq_spikes_72h"])


def trusted_new_payee(f, s):
    return bool(familiar_context(f) and s["seq_is_transfer"] and s["seq_target_new"]
                and s["seq_history_n"] >= MIN_HISTORY and f["amount_over_user_avg"] <= TRUSTED_NEW_PAYEE_RATIO
                and not s["seq_unknown_probes_10m"] and not s["seq_spikes_72h"])


def static_floors(f, s):
    hits = []
    if enumeration(f, s) == "review":
        hits.append("S10R_enumeration_review")
    if s["seq_velocity_excess"] >= VELOCITY_EXCESS and not consistent_repeat(f, s):
        hits.append("S4_velocity_review")
    if (s["seq_is_transfer"] and s["seq_same_target_escalation"] >= ESCALATION
            and f["amount_over_user_avg"] >= ESCALATION_RATIO):
        hits.append("S6_payee_escalation_review")
    return hits


def decide(f, s, risk, probability, threshold, specialist, specialist_threshold, review_floor):
    if not all(_finite(v) for row in (f, s, {"r": risk, "p": probability, "s": specialist}) for v in row.values()):
        return Decision("REVIEW", ["F1_missing_input"])
    if takeover_pattern(f):
        return Decision("BLOCK", ["takeover_override"])
    hits = blocking_rules(f, s)
    fan = fanout(f, s)
    if fan == "block":
        hits.append("S2_new_payee_fanout")
    if hits:
        return Decision("BLOCK", hits)
    if fan == "allow":
        return Decision("ALLOW", ["S2A_negligible_established_fanout"])
    if fan == "review":
        return Decision("REVIEW", ["S2R_low_exposure_fanout_review"])
    if hold_first_low_value_attempt(f):
        return Decision("REVIEW", ["first_low_value_hold"])
    if enumeration(f, s) == "review" and risk >= ENUM_RISK:
        return Decision("BLOCK", ["S10B_enumeration_corroborated"])
    if spike(s) and specialist >= SPIKE_BLOCK_SPECIALIST:
        return Decision("BLOCK", ["S9_sustained_spike"])
    relief = low_risk_repeat(f, s)
    capped = small_established_transfer(f, s)
    if specialist >= specialist_threshold:
        if relief:
            return Decision("REVIEW", ["SP_specialist", "R1_low_risk_repeat"])
        if capped:
            return Decision("REVIEW", ["SP_specialist", "R4_established_small_transfer"])
        if risk >= FLAG_THRESHOLD or s["seq_spikes_72h"] >= 1:
            return Decision("BLOCK", ["SP_specialist"])
        return Decision("REVIEW", ["SP_specialist_review"])
    if risk >= threshold:
        if consistent_repeat(f, s):
            return Decision("ALLOW", ["R3_consistent_repeat"])
        if relief:
            within = s["seq_velocity_excess"] <= 0 and probability < CONFIDENT_PROBABILITY
            return Decision("ALLOW" if within else "REVIEW", ["R1_low_risk_repeat"])
        if trusted_new_payee(f, s):
            return Decision("REVIEW", ["R2_trusted_new_payee"])
        if capped:
            return Decision("REVIEW", ["R4_established_small_transfer"])
        return Decision("BLOCK", ["score_threshold"])
    floors = static_floors(f, s)
    if spike(s) and specialist >= SPIKE_SPECIALIST:
        floors.append("S7_spending_spike_review")
    if floors:
        return Decision("REVIEW", floors)
    if risky_authentication(f):
        return Decision("REVIEW", ["risky_authentication"])
    if risk >= FLAG_THRESHOLD and specialist >= review_floor:
        return Decision("REVIEW", ["score_review_floor"])
    return Decision("ALLOW", [])


EVIDENCE = {
    "S10_enumeration": ("seq_cnp_tiny_2m", "seq_cnp_tiny_10m", "seq_velocity_excess"),
    "S10R_enumeration_review": ("seq_cnp_tiny_10m", "seq_velocity_excess"),
    "S10B_enumeration_corroborated": ("seq_cnp_tiny_10m", "seq_velocity_excess"),
    "S2_new_payee_fanout": ("seq_new_transfer_targets_60m", "seq_young_new_payees_60m", "seq_new_payee_exposure_60m"),
    "S2A_negligible_established_fanout": ("seq_new_transfer_targets_60m", "seq_new_payee_exposure_60m"),
    "S2R_low_exposure_fanout_review": ("seq_new_transfer_targets_60m", "seq_new_payee_exposure_60m"),
    "R4_established_small_transfer": ("seq_recipient_age", "amount_over_user_avg"),
    "S9_sustained_spike": ("seq_spike_ratio", "seq_spikes_72h", "seq_spikes_7d"),
    "S7_spending_spike_review": ("seq_spike_ratio", "seq_spikes_72h", "seq_spikes_7d"),
    "S1_unknown_probes_then_new_payee": ("seq_unknown_probes_10m", "amount"),
    "S3_velocity_unfamiliar": ("seq_velocity_excess", "is_new_device", "is_new_country", "session_verified"),
    "S5_new_device_new_payee": ("is_new_device", "is_new_country", "session_verified", "failed_auth_15m"),
    "S4_velocity_review": ("seq_velocity_excess", "seq_burst_baseline"),
    "S6_payee_escalation_review": ("seq_same_target_escalation", "amount_over_user_avg"),
    "R3_consistent_repeat": ("seq_same_target_10m", "seq_amount_cv_10m"),
    "R1_low_risk_repeat": ("amount_over_user_avg", "seq_velocity_excess"),
    "R2_trusted_new_payee": ("amount_over_user_avg",),
}


def explain(decision, f, s, *, risk, probability, specialist):
    row = {**f, **s}
    path = [{"rule": rule, "meaning": RULES.get(rule, rule),
             "evidence": {k: row[k] for k in EVIDENCE.get(rule, ()) if k in row}} for rule in decision.rules]
    scores = {"main_risk": round(float(risk), 4), "fraud_probability": round(float(probability), 4)}
    if _finite(specialist):
        scores["specialist_probability"] = round(float(specialist), 4)
    return {"guard_version": decision.version, "action": decision.action,
            "path": path or [{"rule": "no_signal", "meaning": "No rule or model signal", "evidence": {}}],
            "scores": scores, "customer_message": CUSTOMER_MESSAGES[decision.action]}


class Masks:
    """Vectorized ``decide`` for the current module constants (parity tested)."""

    def __init__(self, frame, features, probability):
        records = frame[features].to_dict("records")
        self.missing = ~np.isfinite(frame[features].to_numpy(float)).all(axis=1) | ~np.isfinite(probability)
        self.takeover = np.array([takeover_pattern(r) for r in records], bool)
        self.blocking = np.array([bool(blocking_rules(r, r)) for r in records], bool)
        fan = [fanout(r, r) for r in records]
        self.fan_block, self.fan_allow, self.fan_review = (np.array([x == k for x in fan], bool)
                                                           for k in ("block", "allow", "review"))
        self.hold = np.array([hold_first_low_value_attempt(r) for r in records], bool)
        self.spike = np.array([spike(r) for r in records], bool)
        self.slow_enum = np.array([enumeration(r, r) == "review" for r in records], bool)
        self.relief = np.array([low_risk_repeat(r, r) for r in records], bool)
        self.capped = np.array([small_established_transfer(r, r) for r in records], bool)
        self.consistent = np.array([consistent_repeat(r, r) for r in records], bool)
        self.trusted = np.array([trusted_new_payee(r, r) for r in records], bool)
        self.floors = np.array([bool(static_floors(r, r)) for r in records], bool)
        self.risky = np.array([risky_authentication(r) for r in records], bool)
        self.spiked = np.array([r["seq_spikes_72h"] >= 1 for r in records], bool)
        excess = np.array([r["seq_velocity_excess"] for r in records])
        self.within = (excess <= 0) & (probability < CONFIDENT_PROBABILITY)

    def actions(self, risk, threshold, specialist, specialist_threshold, review_floor):
        ok = ~self.missing & np.isfinite(risk) & np.isfinite(specialist)
        hard = ok & (self.takeover | self.blocking | self.fan_block)
        settled = ok & ~hard & (self.fan_allow | self.fan_review)
        live = ok & ~hard & ~settled
        hold = live & self.hold
        live &= ~hold
        s10b = live & self.slow_enum & (risk >= ENUM_RISK)
        live &= ~s10b
        s9 = live & self.spike & (specialist >= SPIKE_BLOCK_SPECIALIST)
        live &= ~s9
        spec = live & (specialist >= specialist_threshold)
        spec_block = spec & ~self.relief & ~self.capped & ((risk >= FLAG_THRESHOLD) | self.spiked)
        spec_review = spec & ~spec_block
        live &= ~spec
        over = live & (risk >= threshold)
        allow = over & (self.consistent | (~self.consistent & self.relief & self.within))
        over_review = over & ~self.consistent & ((self.relief & ~self.within)
                                                 | (~self.relief & (self.trusted | self.capped)))
        over_block = over & ~allow & ~over_review
        rest = live & ~over
        floor = rest & (self.floors | (self.spike & (specialist >= SPIKE_SPECIALIST)) | self.risky
                        | ((risk >= FLAG_THRESHOLD) & (specialist >= review_floor)))
        block = hard | s10b | s9 | spec_block | over_block
        review = ~ok | (settled & self.fan_review) | hold | spec_review | over_review | floor
        return block, review & ~block


def configure(**constants):
    """Set guard constants (development grid). Returns the previous values for restoring."""
    previous = {}
    for name, value in constants.items():
        previous[name] = globals()[name]
        globals()[name] = value
    return previous
