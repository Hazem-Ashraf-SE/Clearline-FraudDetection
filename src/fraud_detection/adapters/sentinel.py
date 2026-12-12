"""Adapter for the external SENTINEL XGBoost model (HarryDataScience/sentinel-fraud-xgboost, MIT).

Pinned to Hub commit 1365659cb2b48109f2912f0e2da6f1a614c702d8. Only JSON artifacts are read
(no pickle, no repository code). Every file is checked against `SHA256SUMS` recorded at
download time and the model file also against the publisher's own `metadata.json` hash.

Domain: the ULB credit-card schema (Time, V1-V28 PCA components, Amount). The wallet cannot
produce V1-V28, so this adapter refuses wallet inputs by contract.

Reproduced publisher rule (verified on the publisher's time-ordered test split: TP 57, FP 18,
FN 18): features = standardized log1p(Amount), V1-V28, sin/cos of hour = (Time mod 86400)/3600;
calibrated p = sigmoid(a * margin + b); REVIEW when p >= metadata threshold (0.0717).
The publisher intends human review only, so this adapter never recommends BLOCK.
"""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import xgboost as xgb

from src.fraud_detection.contracts import FeatureSchema, InferenceError, ModelOutput, SchemaError

RAW_INPUTS = ("Time", *(f"V{i}" for i in range(1, 29)), "Amount")
COMMIT = "1365659cb2b48109f2912f0e2da6f1a614c702d8"


def verify(directory: Path) -> dict:
    """Check every downloaded file against SHA256SUMS; return {file: sha256}."""
    recorded = {}
    for line in (directory / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split(maxsplit=1)
        recorded[Path(name.lstrip("*")).name] = digest
    for name, digest in recorded.items():
        if sha256((directory / name).read_bytes()).hexdigest() != digest:
            raise InferenceError(f"Artifact {name} does not match its recorded SHA-256")
    return recorded


class SentinelAdapter:
    status = "candidate-offline"

    def __init__(self, directory: Path):
        directory = Path(directory)
        hashes = verify(directory)
        self.metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        if self.metadata["artifact_sha256"]["xgb_model.json"] != hashes["xgb_model.json"]:
            raise InferenceError("Model hash differs from the publisher's metadata")
        self._pre = json.loads((directory / "preprocess.json").read_text(encoding="utf-8"))
        self._cal = json.loads((directory / "calibrator.json").read_text(encoding="utf-8"))
        if self._cal.get("method") != "sigmoid" or self._pre.get("scaled_features") != ["log_amount"]:
            raise InferenceError("Unexpected preprocessing or calibration contract")
        self._booster = xgb.Booster()
        self._booster.load_model(str(directory / "xgb_model.json"))      # native JSON, no pickle
        self._booster.set_param({"nthread": 1})
        self.features = list(self.metadata["feature_names"])
        self.threshold = float(self.metadata["threshold"])
        self.model_id = f"sentinel-{self.metadata['model_version']}"
        self.schema = FeatureSchema("ulb-pca-30", RAW_INPUTS, "ULB credit-card schema; V1-V28 anonymised PCA components")

    def transform(self, columns: dict) -> np.ndarray:
        seconds = np.asarray(columns["Time"], float) % 86400
        hour = seconds / 3600
        log_amount = (np.log1p(np.asarray(columns["Amount"], float)) - self._pre["mean"][0]) / self._pre["scale"][0]
        derived = {"log_amount": log_amount, "hour_sin": np.sin(2 * np.pi * hour / 24), "hour_cos": np.cos(2 * np.pi * hour / 24)}
        return np.column_stack([derived[f] if f in derived else np.asarray(columns[f], float) for f in self.features]).astype(np.float32)

    def probability_from_columns(self, columns: dict) -> np.ndarray:
        matrix = self.transform(columns)
        if not np.isfinite(matrix).all():
            raise SchemaError("Non-finite Sentinel inputs")
        # In-place prediction skips DMatrix construction (Phase 14 performance; margins identical, tested).
        margin = self._booster.inplace_predict(matrix, predict_type="margin")
        return 1 / (1 + np.exp(-(self._cal["a"] * margin + self._cal["b"])))

    def predict(self, rows, domain="ulb-pca-30"):
        for row in rows:
            self.schema.validate(row, domain)
        columns = {name: [row[name] for row in rows] for name in RAW_INPUTS}
        p = self.probability_from_columns(columns)
        return ModelOutput(self.model_id, p, ["REVIEW" if v >= self.threshold else "ALLOW" for v in p], calibrated=True,
                           details={"threshold": self.threshold, "calibration": "publisher sigmoid on validation split",
                                    "commit": COMMIT})
