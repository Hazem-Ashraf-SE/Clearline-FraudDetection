"""Operational safeguards layered above the immutable research scorer."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

from src.phase10.identity import identity as model_identity

ROOT = Path(__file__).resolve().parents[2]
POLICY_VERSION = "api-safeguards-1"
BURST_REASON = "Rapid low-value card attempts held for review by the velocity safeguard"


def apply_safeguards(result, features, channel=None):
    """Hold a rapid card-testing-shaped burst without inventing model confidence.

    These boundaries reuse the existing low-value and velocity rule boundaries.
    A hold is reviewable and never overrides a stronger decision or freezes a session.
    """
    if (result.decision == "ALLOW" and channel == "CARD_NOT_PRESENT"
            and 0 < features["amount"] <= 8
            and features["txns_last_10min"] >= 5
            and 0 <= features["time_since_prev_txn_min"] < 0.5):
        return replace(result, decision="FLAG", reasons=[BURST_REASON, *result.reasons])
    return result


def identity(directory, dependencies=None):
    """Identify the effective API policy separately from frozen model-only studies."""
    base, _ = model_identity(directory, dependencies)
    sources = ("src/fraud_detection/serving_policy.py", "app/main.py", "app/lab.py")
    document = {"dsi_schema": 2, "system": "reference-api", "model_dsi": base,
                "policy_version": POLICY_VERSION,
                "sources": {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in sources}}
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return "dsi-" + sha256(canonical.encode()).hexdigest()[:16], document
