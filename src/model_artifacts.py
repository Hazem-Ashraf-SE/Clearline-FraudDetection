"""Hash model inputs before opening the trusted local joblib bundle."""
from hashlib import sha256
import json

FILES = (
    "feature_order.json", "xgb_model.joblib", "iso_forest.joblib", "decision_policy.json",
    "anomaly_calibration.json", "metrics.json",
)
MANIFEST = "artifact_hashes.json"


def write_manifest(directory):
    hashes = {name: sha256((directory / name).read_bytes()).hexdigest() for name in FILES}
    (directory / MANIFEST).write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")


def load_artifacts(directory, *, allow_legacy=False):
    manifest = directory / MANIFEST
    if not manifest.exists() and not allow_legacy:
        raise ValueError("Model artifact manifest is missing")
    expected = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else None
    raw = {name: (directory / name).read_bytes() for name in FILES}
    hashes = {name: sha256(value).hexdigest() for name, value in raw.items()}
    if expected is not None and expected != hashes:
        raise ValueError("Model artifact integrity check failed")
    version = sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()[:12]
    return raw, version
