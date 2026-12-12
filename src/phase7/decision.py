"""Phase 7 decision guard (v3): context-aware three-way decisions with audit explanations.

Changes from v2, each tied to a diagnosed Phase 6 failure (development data):

* S2 fan-out keeps BLOCK when any new payee is young (unknown or <= 90 days),
  when exposure to new payees in 60 minutes is at least half the usual amount,
  or when the context is unfamiliar. Otherwise the payment is REVIEWED (S2R) and
  no score can block it: low-exposure payments to established beneficiaries
  are uncertain, not malicious. This is a general beneficiary-maturity and
  exposure test, not a donation exception.
* S8 blocks card-not-present micro bursts: the current CNP payment is at most $5,
  after at least 4 earlier CNP attempts of at most $5 in 10 minutes, with
  amount variation (CV >= .15, so retries do not qualify), no duplicate, and
  velocity at least 3 above the wallet's own baseline. It applies even at
  known merchants and on familiar devices.
* S8B (dev v3) blocks an earlier stage of the same micro burst: at least 2 earlier
  tiny CNP attempts, amount variation, no duplicate, velocity at least 2 above
  baseline, *and* main model risk >= .7. Only model-corroborated bursts qualify;
* S9 blocks a sustained spending spike (>= 3x the usual, with an earlier spike in
  72 hours) when the specialist scores at least .5. This targets
  trusted-session spending fraud.
* R3 allows consistent, low-exposure card-present repeats at a known target in a
  familiar, verified session (amount CV <= .15; amount <= max($25, half the usual);
  at least 3 admitted payments; no spikes). S4 velocity review is skipped for them.
* The score review band requires agreement: main risk >= .45 *and* specialist >=
  ``review_floor`` (a development-selected disagreement threshold), or risky
  authentication. A strong rule or model signal is never required to agree.

Precedence: F1 → takeover → S1/S3/S5/S8 → S2 (block or capped review) → hold → S8B → S9
→ specialist → score threshold (R3/R1/R2) → review floors → ALLOW.
"""
from dataclasses import dataclass, field
import math
from numbers import Real

import numpy as np

from src.risk_engine import FLAG_THRESHOLD, hold_first_low_value_attempt, risky_authentication, takeover_pattern

RULES = {
    "F1_missing_input": "A required input was missing or non-finite",
    "takeover_override": "Account-takeover login and payment sequence",
    "S1_unknown_probes_then_new_payee": "Transfer to a new payee after small probes to unknown targets",
    "S2_new_payee_fanout": "Several new payees in an hour with young payees, high exposure or unfamiliar context",
    "S2R_low_exposure_fanout_review": "Several new established payees at low exposure",
    "S3_velocity_unfamiliar": "Velocity far above the wallet's baseline in unfamiliar or unverified context",
    "S5_new_device_new_payee": "New-payee transfer from a new device with two further risk signals",
    "S8_cnp_micro_burst": "Burst of tiny, varying card-not-present attempts far above the wallet's baseline",
    "S8B_cnp_micro_burst_corroborated": "Early stage of a tiny card-not-present burst, corroborated by the model",
    "S9_sustained_spike": "Repeated spending far above the usual, confirmed by the specialist",
    "SP_specialist": "Sequence specialist strongly indicates fraud, corroborated",
    "SP_specialist_review": "Sequence specialist indicates fraud without corroboration",
    "R1_low_risk_repeat": "Familiar verified repeat to a known target at an ordinary amount",
    "R2_trusted_new_payee": "Ordinary new-payee transfer in a familiar verified session",
    "R3_consistent_repeat": "Consistent low-value card-present repeat at a known target",
    "S4_velocity_review": "Velocity far above the wallet's baseline in familiar context",
    "S6_payee_escalation_review": "Rapid amount escalation to the same payee",
    "S7_spending_spike_review": "Repeated spending far above the usual",
    "score_threshold": "Model risk above the block threshold",
    "score_review_floor": "Model risk in the review band, confirmed by the specialist",
    "risky_authentication": "Repeated failed authentication on an unverified session",
    "first_low_value_hold": "First low-value attempt after a rapid login-country change",
}
PROBE_COUNT, MIN_TRANSFER, FANOUT_PRIOR_NEW_PAYEES, VELOCITY_EXCESS = 2, 20.0, 2, 4
CONFIDENT_PROBABILITY, MIN_HISTORY = .98, 3
TRUSTED_NEW_PAYEE_RATIO, ESCALATION, ESCALATION_RATIO, SPIKE_RATIO, SPIKE_SPECIALIST = 1.5, 1.5, 2.0, 3.0, .3
FANOUT_EXPOSURE = .5
CNP_BURST, CNP_TINY, CNP_CV, CNP_EXCESS = 4, 5.0, .15, 3
EARLY_CNP_BURST, EARLY_CNP_EXCESS, EARLY_CNP_RISK = 2, 2, .7
SPIKE_BLOCK_SPECIALIST = .5
REPEAT_CV, REPEAT_CAP, REPEAT_RATIO = .15, 25.0, .5
CUSTOMER_MESSAGES = {"ALLOW": "Payment approved.",
                     "REVIEW": "We need to confirm this payment before it can continue.",
                     "BLOCK": "This payment was declined to protect your wallet. Please contact support."}


@dataclass
class Decision:
    action: str
    rules: list = field(default_factory=list)


def _finite(value):
    return isinstance(value, (Real, np.number, bool, np.bool_)) and math.isfinite(float(value))


def familiar_context(f):
    return not (f["is_new_device"] or f["is_new_country"] or f["is_new_ip"] or f["recent_location_change"]
                or f.get("failed_auth_15m", 0) or not f.get("session_verified", 1))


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
    if (s["seq_is_cnp"] and f["amount"] <= CNP_TINY and s["seq_cnp_tiny_10m"] >= CNP_BURST
            and s["seq_amount_cv_10m"] >= CNP_CV and not s["seq_duplicates_2m"] and s["seq_velocity_excess"] >= CNP_EXCESS):
        hits.append("S8_cnp_micro_burst")
    return hits


def early_micro_burst(f, s):
    return bool(s["seq_is_cnp"] and f["amount"] <= CNP_TINY and s["seq_cnp_tiny_10m"] >= EARLY_CNP_BURST
                and s["seq_amount_cv_10m"] >= CNP_CV and not s["seq_duplicates_2m"]
                and s["seq_velocity_excess"] >= EARLY_CNP_EXCESS)


def fanout(f, s):
    """None, 'block' or 'review' for new-payee fan-out (S2 / S2R)."""
    if not (s["seq_is_transfer"] and s["seq_target_new"] and s["seq_new_transfer_targets_60m"] >= FANOUT_PRIOR_NEW_PAYEES):
        return None
    if s["seq_young_new_payees_60m"] >= 1 or s["seq_new_payee_exposure_60m"] >= FANOUT_EXPOSURE or not familiar_context(f):
        return "block"
    return "review"


def spike(s):
    return bool(s["seq_spike_ratio"] >= SPIKE_RATIO and s["seq_spikes_72h"] >= 1)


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
    if fan == "review":
        return Decision("REVIEW", ["S2R_low_exposure_fanout_review"])
    if hold_first_low_value_attempt(f):
        return Decision("REVIEW", ["first_low_value_hold"])
    if early_micro_burst(f, s) and risk >= EARLY_CNP_RISK:
        return Decision("BLOCK", ["S8B_cnp_micro_burst_corroborated"])
    if spike(s) and specialist >= SPIKE_BLOCK_SPECIALIST:
        return Decision("BLOCK", ["S9_sustained_spike"])
    relief = low_risk_repeat(f, s)
    if specialist >= specialist_threshold:
        if relief:
            return Decision("REVIEW", ["SP_specialist", "R1_low_risk_repeat"])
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
    "S1_unknown_probes_then_new_payee": ("seq_unknown_probes_10m", "amount"),
    "S2_new_payee_fanout": ("seq_new_transfer_targets_60m", "seq_young_new_payees_60m", "seq_new_payee_exposure_60m"),
    "S2R_low_exposure_fanout_review": ("seq_new_transfer_targets_60m", "seq_new_payee_exposure_60m"),
    "S3_velocity_unfamiliar": ("seq_velocity_excess", "is_new_device", "is_new_country", "session_verified"),
    "S5_new_device_new_payee": ("is_new_device", "is_new_country", "session_verified", "failed_auth_15m"),
    "S8_cnp_micro_burst": ("seq_cnp_tiny_10m", "seq_amount_cv_10m", "seq_velocity_excess"),
    "S8B_cnp_micro_burst_corroborated": ("seq_cnp_tiny_10m", "seq_amount_cv_10m", "seq_velocity_excess"),
    "S9_sustained_spike": ("seq_spike_ratio", "seq_spikes_72h"),
    "S4_velocity_review": ("seq_velocity_excess", "seq_burst_baseline"),
    "S6_payee_escalation_review": ("seq_same_target_escalation", "amount_over_user_avg"),
    "S7_spending_spike_review": ("seq_spike_ratio", "seq_spikes_72h"),
    "R3_consistent_repeat": ("seq_same_target_10m", "seq_amount_cv_10m"),
    "R2_trusted_new_payee": ("amount_over_user_avg",),
    "R1_low_risk_repeat": ("amount_over_user_avg", "seq_velocity_excess"),
}


def explain(decision, f, s, *, risk, probability, specialist):
    """Internal audit explanation built only from the rules and inputs on the decision path."""
    row = {**f, **s}
    steps = []
    for rule in decision.rules:
        evidence = {name: row[name] for name in EVIDENCE.get(rule, ()) if name in row}
        steps.append({"rule": rule, "meaning": RULES.get(rule, rule), "evidence": evidence})
    scores = {"main_risk": round(float(risk), 4), "fraud_probability": round(float(probability), 4)}
    if specialist is not None and _finite(specialist):
        scores["specialist_probability"] = round(float(specialist), 4)
    return {"action": decision.action, "path": steps or [{"rule": "no_signal", "meaning": "No rule or model signal",
                                                          "evidence": {}}],
            "scores": scores, "customer_message": CUSTOMER_MESSAGES[decision.action]}


def audit_record(decision, *, model_version, risk, probability, threshold, serving_action=None, latency_ms=None):
    record = {"model_version": model_version, "action": decision.action, "rules": list(decision.rules),
              "risk_score": round(float(risk), 4), "fraud_probability": round(float(probability), 4),
              "threshold": threshold}
    if serving_action is not None:
        record["serving_action"] = serving_action
    if latency_ms is not None:
        record["latency_ms"] = round(float(latency_ms), 3)
    return record


class Masks:
    """Vectorized ``decide`` (parity tested). Threshold-independent parts are cached."""

    def __init__(self, frame, features, probability):
        records = frame[features].to_dict("records")
        self.missing = ~np.isfinite(frame[features].to_numpy(float)).all(axis=1) | ~np.isfinite(probability)
        self.takeover = np.array([takeover_pattern(r) for r in records], bool)
        self.blocking = np.array([bool(blocking_rules(r, r)) for r in records], bool)
        fan = [fanout(r, r) for r in records]
        self.fan_block = np.array([x == "block" for x in fan], bool)
        self.fan_review = np.array([x == "review" for x in fan], bool)
        self.hold = np.array([hold_first_low_value_attempt(r) for r in records], bool)
        self.spike = np.array([spike(r) for r in records], bool)
        self.early = np.array([early_micro_burst(r, r) for r in records], bool)
        self.relief = np.array([low_risk_repeat(r, r) for r in records], bool)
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
        capped = ok & ~hard & self.fan_review
        live = ok & ~hard & ~capped
        hold = live & self.hold
        live &= ~hold
        s8b = live & self.early & (risk >= EARLY_CNP_RISK)
        live &= ~s8b
        s9 = live & self.spike & (specialist >= SPIKE_BLOCK_SPECIALIST)
        live &= ~s9
        spec = live & (specialist >= specialist_threshold)
        spec_block = spec & ~self.relief & ((risk >= FLAG_THRESHOLD) | self.spiked)
        spec_review = spec & ~spec_block
        live &= ~spec
        over = live & (risk >= threshold)
        over_allow = over & (self.consistent | (~self.consistent & self.relief & self.within))
        over_review = over & ~self.consistent & ((self.relief & ~self.within) | (~self.relief & self.trusted))
        over_block = over & ~over_allow & ~over_review
        rest = live & ~over
        floor = rest & (self.floors | (self.spike & (specialist >= SPIKE_SPECIALIST)) | self.risky
                        | ((risk >= FLAG_THRESHOLD) & (specialist >= review_floor)))
        block = hard | s8b | s9 | spec_block | over_block
        review = ~ok | capped | hold | spec_review | over_review | floor
        return block, review & ~block
