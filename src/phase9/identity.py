"""Deterministic Decision System Identity (DSI).

A model manifest hash identifies model files only; Phase 7 and Phase 8 share one
(`72e3c98d7415`) although they decide differently. The DSI is SHA-256 over a canonical
JSON document of:

* every bundle file's SHA-256 (main model, Isolation Forest, calibration, policy,
  feature order, metrics, guard configuration, specialist artifacts);
* the feature schema (production order plus the guard's sequence features);
* the SHA-256 of the guard implementation and its sequence-feature source files;
* decision thresholds and guard constants (from the guard configuration);
* pinned dependency versions that affect scoring.

Same inputs give the same DSI on any machine; changing any of them changes it.
"""
from hashlib import sha256
import importlib.metadata
import json
from pathlib import Path

from src.model_artifacts import load_artifacts

ROOT = Path(__file__).resolve().parents[2]
GUARD_SOURCES = {
    None: ("src/risk_engine.py", "src/features.py"),
    6: ("src/risk_engine.py", "src/features.py", "src/phase5/sequence.py", "src/phase6/sequence.py", "src/phase6/decision.py"),
    7: ("src/risk_engine.py", "src/features.py", "src/phase5/sequence.py", "src/phase6/sequence.py",
        "src/phase7/sequence.py", "src/phase7/decision.py"),
    8: ("src/risk_engine.py", "src/features.py", "src/phase5/sequence.py", "src/phase6/sequence.py",
        "src/phase7/sequence.py", "src/phase7/decision.py", "src/phase8/sequence.py", "src/phase8/decision.py"),
    9: ("src/risk_engine.py", "src/features.py", "src/phase5/sequence.py", "src/phase6/sequence.py",
        "src/phase7/sequence.py", "src/phase7/decision.py", "src/phase8/sequence.py", "src/phase8/decision.py",
        "src/phase9/combined.py"),
}
DEPENDENCIES = ("numpy", "scikit-learn", "xgboost", "joblib", "pandas")


def _digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def guard_generation(directory):
    for name, generation in (("phase9_guard.json", 9), ("phase8_guard.json", 8), ("phase7_guard.json", 7),
                             ("phase6_guard.json", 6)):
        if (directory / name).exists():
            return generation, name
    return None, None


def describe(directory, dependencies=None):
    """Canonical identity document for a bundle directory (verifies the model manifest first)."""
    directory = Path(directory)
    _, manifest_version = load_artifacts(directory)      # raises if any manifest file changed
    generation, guard_file = guard_generation(directory)
    files = {p.name: _digest(p) for p in sorted(directory.iterdir()) if p.is_file()}
    guard = json.loads((directory / guard_file).read_text(encoding="utf-8")) if guard_file else {}
    if guard.get("specialist_sha256"):
        specialist = next((n for n in files if n.endswith("_specialist.joblib")), None)
        if specialist is None or files[specialist] != guard["specialist_sha256"]:
            raise ValueError("Specialist does not match the guard configuration")
    policy = json.loads((directory / "decision_policy.json").read_text(encoding="utf-8"))
    return {
        "dsi_schema": 1, "manifest_version": manifest_version, "guard_generation": generation,
        "files": files,
        "feature_schema": {"production": json.loads((directory / "feature_order.json").read_text(encoding="utf-8")),
                           "sequence": guard.get("sequence_features", []),
                           "specialist": guard.get("specialist_feature_order", [])},
        "guard_sources": {p: _digest(ROOT / p) for p in GUARD_SOURCES[generation]},
        "decision": {"block_threshold": policy["block_threshold"],
                     "probability_calibration": policy["probability_calibration"],
                     **{k: guard[k] for k in ("threshold", "specialist_threshold", "review_floor", "constants",
                                              "components") if k in guard}},
        "dependencies": dependencies or {d: importlib.metadata.version(d) for d in DEPENDENCIES},
    }


def identity(directory, dependencies=None):
    document = describe(directory, dependencies)
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return "dsi-" + sha256(canonical.encode()).hexdigest()[:16], document
