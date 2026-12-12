"""Decision System Identity for Phase 10 bundles; older bundles keep their Phase 9 DSI unchanged.

Same canonical document and hash as ``src.phase9.identity`` (DSI schema 1). A bundle with
``phase10_guard.json`` adds generation 10, whose guard sources also include the Phase 9
combination and the Phase 10 sequence, policy and replay modules.
"""
from hashlib import sha256
import importlib.metadata
import json
from pathlib import Path

from src.model_artifacts import load_artifacts
from src.phase9 import identity as identity9

ROOT = identity9.ROOT
GUARD_SOURCES_10 = (*identity9.GUARD_SOURCES[9], "src/phase10/sequence.py", "src/phase10/policy.py",
                    "src/phase10/data.py")


def describe(directory, dependencies=None):
    directory = Path(directory)
    if not (directory / "phase10_guard.json").exists():
        return identity9.describe(directory, dependencies)
    _, manifest_version = load_artifacts(directory)
    files = {p.name: identity9._digest(p) for p in sorted(directory.iterdir()) if p.is_file()}
    guard = json.loads((directory / "phase10_guard.json").read_text(encoding="utf-8"))
    if files.get("phase10_specialist.joblib") != guard["specialist_sha256"]:
        raise ValueError("Specialist does not match the guard configuration")
    policy = json.loads((directory / "decision_policy.json").read_text(encoding="utf-8"))
    return {
        "dsi_schema": 1, "manifest_version": manifest_version, "guard_generation": 10, "files": files,
        "feature_schema": {"production": json.loads((directory / "feature_order.json").read_text(encoding="utf-8")),
                           "sequence": guard.get("sequence_features", []),
                           "specialist": guard.get("specialist_feature_order", [])},
        "guard_sources": {p: identity9._digest(ROOT / p) for p in GUARD_SOURCES_10},
        "decision": {"block_threshold": policy["block_threshold"],
                     "probability_calibration": policy["probability_calibration"],
                     **{k: guard[k] for k in ("threshold", "specialist_threshold", "review_floor", "constants",
                                              "components", "options") if k in guard}},
        "dependencies": dependencies or {d: importlib.metadata.version(d) for d in identity9.DEPENDENCIES},
    }


def identity(directory, dependencies=None):
    document = describe(directory, dependencies)
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return "dsi-" + sha256(canonical.encode()).hexdigest()[:16], document
