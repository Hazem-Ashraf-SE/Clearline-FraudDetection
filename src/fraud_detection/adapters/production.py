"""Adapter around the frozen production bundle (`models/`, 3c63142a5991). Read-only wrapper.

It reuses `src.risk_engine.score_transaction` unchanged, so its outputs are identical to the
serving API for the same 22 authorization features (tested).
"""
from io import BytesIO
import json
from pathlib import Path

import joblib
import numpy as np

from src.features import AUTH_FEATURE_ORDER
from src.fraud_detection.contracts import FeatureSchema, InferenceError, ModelOutput
from src.model_artifacts import load_artifacts
from src.risk_engine import (
    blend, fraud_probability, normalize_anomaly_score, rule_heuristic_score, score_transaction, select_decision,
)

DECISIONS = {"ALLOW": "ALLOW", "FLAG": "REVIEW", "BLOCK": "BLOCK"}


class ProductionAdapter:
    status = "production"

    def __init__(self, directory: Path):
        raw, version = load_artifacts(Path(directory))          # verifies the manifest hashes
        self.model_id = f"production-{version}"
        self.version = version
        self._xgb = joblib.load(BytesIO(raw["xgb_model.joblib"]))   # trusted local bundle, hash-checked above
        self._iso = joblib.load(BytesIO(raw["iso_forest.joblib"]))
        self._order = json.loads(raw["feature_order.json"])
        self._policy = json.loads(raw["decision_policy.json"])
        self._calibration = json.loads(raw["anomaly_calibration.json"])
        self._fast_iso = None
        self.schema = FeatureSchema("wallet-authorization-22", (*AUTH_FEATURE_ORDER, "session_verified"),
                                    "Causal wallet authorization features from src/features.py")

    def predict(self, rows):
        results = []
        try:
            for row in rows:
                results.append(score_transaction(dict(row), self._xgb, self._iso, self._order, policy=self._policy,
                                                 calibration=self._calibration))
        except ValueError as error:
            raise InferenceError(f"Production scoring failed: {error}") from None
        return ModelOutput(self.model_id, np.array([r.fraud_risk_score for r in results]),
                           [DECISIONS[r.decision] for r in results], calibrated=False,
                           details={"note": "fraud_risk_score is a 55/25/20 blend, not a probability",
                                    "supervised_probability": [r.ml_supervised_score for r in results]})

    def predict_fast(self, rows):
        """Low-latency path: `predict_batch` with the array IsolationForest (exact parity, tested)."""
        return self.predict_batch(rows, fast_anomaly=True)

    def predict_batch(self, rows, fast_anomaly=False):
        """Vectorized equivalent of `predict` for offline batches: one model call per batch.

        Same arithmetic and the same rule/decision functions as `score_transaction`; exact
        output parity with the reference path is tested and checked again in the benchmark.
        """
        X = np.array([[row[f] for f in self._order] for row in rows], dtype=float)
        if not np.isfinite(X).all():
            raise InferenceError("Production scoring failed: a transaction contains a non-finite feature")
        # The reference path converts each float32 margin to a Python float before calibrating;
        # calibrating in float32 moved one risk across a 4th-decimal rounding boundary in testing.
        margins = self._xgb.predict(X, output_margin=True).astype(np.float64)
        if fast_anomaly and self._fast_iso is None:
            from src.fraud_detection.anomaly import FastIsolationForest
            self._fast_iso = FastIsolationForest(self._iso)
        anomaly_raw = (self._fast_iso if fast_anomaly else self._iso).score_samples(X)
        if not (np.isfinite(margins).all() and np.isfinite(anomaly_raw).all()):
            raise InferenceError("Production scoring failed: the model returned a non-finite score")
        supervised = fraud_probability(margins, self._policy["probability_calibration"])
        anomaly = normalize_anomaly_score(anomaly_raw, self._calibration)
        risks, decisions = [], []
        for row, s, a in zip(rows, supervised, anomaly):
            rules, reasons = rule_heuristic_score(row)
            risk = float(blend(float(s), float(a), rules))
            risks.append(round(risk, 4))
            decisions.append(DECISIONS[select_decision(risk, self._policy["block_threshold"], row, reasons)])
        return ModelOutput(self.model_id, np.array(risks), decisions, calibrated=False,
                           details={"note": "fraud_risk_score is a 55/25/20 blend, not a probability",
                                    "supervised_probability": [round(float(s), 4) for s in supervised]})
