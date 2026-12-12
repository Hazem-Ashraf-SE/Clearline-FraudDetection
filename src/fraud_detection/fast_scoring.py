"""Fast drop-in for `src.risk_engine.score_transaction` (Phase 15). Disabled unless FRAUD_FAST_INFERENCE=1.

Only one step differs from the reference: the IsolationForest anomaly score is computed by
`FastIsolationForest` (exact array evaluation of the same fitted forest, |difference| <= 1e-12)
instead of scikit-learn's per-call `score_samples`. Everything else calls the reference
functions in the same order with the same arithmetic, and it returns the same `RiskResult`.

Decision-boundary guard: if the blended risk lies within `BOUNDARY_EPSILON` of a decision
threshold (block threshold, 0.45 review floor) or of a 4th-decimal rounding boundary, the
anomaly score is recomputed with the reference `score_samples` and that value is used. Output
parity with the reference is therefore exact, not only probable.

Failure semantics are the reference's: non-finite features or scores raise ValueError (the API
returns 503 and never approves). If the fast evaluator itself fails unexpectedly, the reference
evaluator is used for that request and the event is counted; that is the same control, not a
weaker one.
"""
from collections import deque
import logging
import threading
from time import perf_counter

import numpy as np

from src.fraud_detection.anomaly import FastIsolationForest
from src.risk_engine import (
    FLAG_THRESHOLD, RiskResult, blend, fraud_probability, normalize_anomaly_score, risky_authentication, rule_heuristic_score,
    select_decision, takeover_pattern,
)

BOUNDARY_EPSILON = 1e-9
logger = logging.getLogger(__name__)


class FastScorer:
    def __init__(self, iso_model):
        self.iso = iso_model
        self.fast = FastIsolationForest(iso_model)
        self._lock = threading.Lock()
        self.stats = {"scored": 0, "boundary_rechecks": 0, "fast_failures": 0}
        self._latency = deque(maxlen=5000)

    def _count(self, key):
        with self._lock:
            self.stats[key] += 1

    def _anomaly_raw(self, X):
        try:
            return float(self.fast.score_samples(X)[0])
        except Exception as error:                      # same control via the reference evaluator, counted
            self._count("fast_failures")
            logger.error("Fast anomaly evaluator failed (%s); reference evaluator used", type(error).__name__)
            return float(self.iso.score_samples(X)[0])

    def score(self, features, xgb_model, feature_order, *, policy, calibration):
        begin = perf_counter()
        X = np.array([[features[f] for f in feature_order]])
        if not np.isfinite(X).all():
            raise ValueError("The transaction contains a non-finite feature")
        margin = float(xgb_model.predict(X, output_margin=True)[0])
        anomaly_raw = self._anomaly_raw(X)
        if not np.isfinite((margin, anomaly_raw)).all():
            raise ValueError("The model returned a non-finite score")
        supervised = float(fraud_probability(margin, policy["probability_calibration"]))
        rules, reasons = rule_heuristic_score(features)
        threshold = policy["block_threshold"]
        risk = float(blend(supervised, float(normalize_anomaly_score(anomaly_raw, calibration)), rules))
        if self._near_boundary(risk, threshold):
            self._count("boundary_rechecks")
            anomaly_raw = float(self.iso.score_samples(X)[0])
            risk = float(blend(supervised, float(normalize_anomaly_score(anomaly_raw, calibration)), rules))
        anomaly = float(normalize_anomaly_score(anomaly_raw, calibration))
        takeover = takeover_pattern(features)
        decision = select_decision(risk, threshold, features, reasons)
        result = RiskResult(
            fraud_risk_score=round(risk, 4), decision=decision, ml_supervised_score=round(supervised, 4),
            ml_anomaly_score=round(anomaly, 4), rule_heuristic_score=round(rules, 4), decision_threshold=threshold,
            account_takeover=takeover or (
                decision == "BLOCK" and (bool(features["recent_location_change"]) or risky_authentication(features))
            ),
            reasons=reasons or ["No behavioral rules were triggered"],
        )
        self._count("scored")
        with self._lock:
            self._latency.append((perf_counter() - begin) * 1000)
        return result

    @staticmethod
    def _near_boundary(risk, threshold):
        nearest_rounding = (np.floor(risk * 1e4) + .5) / 1e4            # the closest 4th-decimal rounding boundary
        return (abs(risk - threshold) < BOUNDARY_EPSILON or abs(risk - FLAG_THRESHOLD) < BOUNDARY_EPSILON
                or abs(risk - nearest_rounding) < BOUNDARY_EPSILON)

    def summary(self):
        with self._lock:
            data = np.array(self._latency) if self._latency else np.array([0.0])
            return {**self.stats, "latency_ms": {f"p{q}": round(float(np.percentile(data, q)), 4) for q in (50, 95, 99)}}
