"""Combine supervised, anomaly and policy signals into a gateway decision."""
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
import json

import numpy as np

MODEL_DIR = Path(__file__).resolve().parent.parent / "models"
WEIGHTS = (1.00, 0.00, 0.00)
FALSE_BLOCK_COST = 8.0
FLAG_THRESHOLD = 0.1793

SHAP_LABELS = {
    "amount": "transfer amount",
    "hour": "local transaction hour",
    "day_of_week": "day of the week",
    "is_weekend": "weekend timing",
    "is_late_night": "late-night timing",
    "time_since_prev_txn_min": "time since the previous attempt",
    "txns_last_10min": "frequency in the last 10 minutes",
    "txns_last_1h": "frequency in the last hour",
    "txns_last_24h": "frequency in the last 24 hours",
    "user_avg_amount": "historical average amount",
    "amount_over_user_avg": "amount compared with the usual amount",
    "amount_zscore": "amount outside the usual range",
    "is_new_device": "device familiarity",
    "is_new_country": "login country familiarity",
    "is_channel_switch": "payment channel change",
    "is_unusual_hour": "unusual hour for this wallet",
    "is_new_recipient": "recipient familiarity",
    "is_new_overseas_recipient": "new overseas recipient",
    "is_recent_recipient": "recently opened recipient account",
    "is_new_ip": "IP address familiarity",
    "recent_location_change": "recent login country change",
    "recent_small_purchase": "recent small card purchase",
    "failed_auth_15m": "recent failed authentications",
}


@lru_cache(maxsize=1)
def load_anomaly_calibration():
    return json.loads((MODEL_DIR / "anomaly_calibration.json").read_text())


@lru_cache(maxsize=1)
def load_policy():
    return json.loads((MODEL_DIR / "decision_policy.json").read_text())


@dataclass
class RiskResult:
    fraud_risk_score: float
    decision: str
    ml_supervised_score: float
    ml_anomaly_score: float
    rule_heuristic_score: float
    decision_threshold: float
    account_takeover: bool
    reasons: list[str]

    def to_dict(self):
        return asdict(self)


def takeover_pattern(features):
    original_sequence = (
        features["amount_over_user_avg"] >= 5
        and features["is_unusual_hour"]
        and features["is_new_overseas_recipient"]
        and features["recent_small_purchase"]
        and (features["recent_location_change"] or (
            features["is_new_country"] and (features["is_new_device"] or features["is_new_ip"])
        ))
    )
    password_attack = (
        risky_authentication(features) and features.get("failed_auth_15m", 0) >= 5
        and (features["amount_over_user_avg"] >= 3
             or (features["is_new_recipient"] and features["amount"] >= 50))
    )
    return bool(original_sequence or password_attack)


def risky_authentication(features):
    return bool(not features.get("session_verified", True)
                and features.get("failed_auth_15m", 0) >= 3)


def hold_first_low_value_attempt(features):
    return bool(
        features["amount"] <= FALSE_BLOCK_COST
        and features["recent_location_change"]
        and not features["txns_last_10min"]
    )


def rule_heuristic_score(features):
    score = 0.0
    reasons = []

    if features["txns_last_10min"] >= 5:
        score += 0.35
        reasons.append("At least five attempts in the previous 10 minutes")
    elif features["txns_last_1h"] >= 8:
        score += 0.20
        reasons.append("At least eight attempts in the previous hour")
    if features["time_since_prev_txn_min"] < 0.5 and features["txns_last_10min"]:
        score += 0.15
        reasons.append("The previous attempt was less than 30 seconds earlier")

    ratio = features["amount_over_user_avg"]
    if features["amount_zscore"] > 4 or ratio >= 5:
        score += 0.30
        reasons.append(f"The amount is {ratio:g} times the wallet's usual average")
    if features["is_late_night"] and ratio > 2:
        score += 0.10
        timing = "an unusual local hour" if features["is_unusual_hour"] else "a late local hour"
        reasons.append(f"The transfer was attempted at {timing} (the {features['hour']:02d}:00–{features['hour']:02d}:59 window)")
    if features["recent_small_purchase"] and ratio > 2:
        score += 0.15
        elapsed = features["time_since_prev_txn_min"]
        reasons.append(f"A small card purchase preceded the transfer. The last attempt was {elapsed:g} minutes earlier")
    if features["is_new_overseas_recipient"]:
        score += 0.15
        age = " recently created," if features["is_recent_recipient"] else ""
        reasons.append(f"The transfer goes to a new,{age} overseas recipient")
    if features["is_new_device"] and features["is_new_country"]:
        score += 0.25
        reasons.append("The login used both an unfamiliar device and an unfamiliar country")
    elif features["is_new_country"] or features["is_new_device"]:
        score += 0.10
        reasons.append("The login country or device is unfamiliar")
    if features["is_new_ip"]:
        score += 0.05
        reasons.append("The IP address is new to this wallet")
    if features["recent_location_change"]:
        score += 0.15
        reasons.append("The login country changed within 15 minutes of verified activity")
    if risky_authentication(features):
        score += 0.25
        reasons.append(f"{features['failed_auth_15m']} linked failed authentications in the past 15 minutes")
    return min(score, 1.0), reasons


def select_decision(risk, threshold, features, reasons):
    if takeover_pattern(features):
        reasons.insert(0, "Account-takeover policy matched the linked login and payment sequence")
        return "BLOCK"
    if hold_first_low_value_attempt(features):
        reasons.insert(0, "First low-value attempt after a rapid login country change held for review")
        return "FLAG"
    if risk >= threshold:
        return "BLOCK"
    if risk >= FLAG_THRESHOLD or risky_authentication(features):
        return "FLAG"
    return "ALLOW"


def normalize_anomaly_score(raw_score, calibration=None):
    calibration = calibration if calibration is not None else load_anomaly_calibration()
    p50, p99 = calibration["p50"], calibration["p99"]
    return np.clip((-raw_score - p50) / max(p99 - p50, 1e-6), 0.0, 1.0)


def fraud_probability(margin, calibration):
    log_odds = margin * calibration["slope"] + calibration["intercept"]
    return 1.0 / (1.0 + np.exp(-np.clip(log_odds, -60, 60)))


def blend(supervised, anomaly, rules):
    return WEIGHTS[0] * supervised + WEIGHTS[1] * anomaly + WEIGHTS[2] * rules


def score_transaction(features, xgb_model, iso_model, feature_order, *, policy=None, calibration=None):
    policy = policy if policy is not None else load_policy()
    X = np.array([[features[f] for f in feature_order]])
    if not np.isfinite(X).all():
        raise ValueError("The transaction contains a non-finite feature")
    margin = float(xgb_model.predict(X, output_margin=True)[0])
    anomaly_raw = float(iso_model.score_samples(X)[0])
    if not np.isfinite((margin, anomaly_raw)).all():
        raise ValueError("The model returned a non-finite score")
    supervised = float(fraud_probability(margin, policy["probability_calibration"]))
    anomaly = float(normalize_anomaly_score(anomaly_raw, calibration))
    rules, reasons = rule_heuristic_score(features)
    risk = float(blend(supervised, anomaly, rules))
    threshold = policy["block_threshold"]
    takeover = takeover_pattern(features)
    decision = select_decision(risk, threshold, features, reasons)

    return RiskResult(
        fraud_risk_score=round(risk, 4),
        decision=decision,
        ml_supervised_score=round(supervised, 4),
        ml_anomaly_score=round(anomaly, 4),
        rule_heuristic_score=round(rules, 4),
        decision_threshold=threshold,
        account_takeover=takeover or (
            decision == "BLOCK" and (bool(features["recent_location_change"]) or risky_authentication(features))
        ),
        reasons=reasons or ["No behavioral rules were triggered"],
    )
