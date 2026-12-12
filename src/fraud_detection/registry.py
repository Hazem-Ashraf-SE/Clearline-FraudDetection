"""Model registry: `configs/model-registry.json` lists every model, its status, domain and artifact hashes.

Loading an entry verifies its artifacts first. Only one entry may have status "production",
and it must match the governed serving bundle; promotion is a reviewed edit of the registry
file plus the procedure in docs/phase14/MODEL-SELECTION-DECISION.md, never an automatic action.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "configs" / "model-registry.json"


def entries(path=REGISTRY):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    production = [m for m in data["models"] if m["status"] == "production"]
    if len(production) != 1:
        raise ValueError("Exactly one production model must be registered")
    return data["models"]


def load(model_id, path=REGISTRY):
    entry = next((m for m in entries(path) if m["id"] == model_id), None)
    if entry is None:
        raise KeyError(model_id)
    location = ROOT / entry["path"]
    if entry["adapter"] == "production":
        from src.fraud_detection.adapters.production import ProductionAdapter
        adapter = ProductionAdapter(location)
        if adapter.version != entry["manifest_version"]:
            raise ValueError("Registered production manifest differs from the bundle on disk")
    elif entry["adapter"] == "sentinel":
        from src.fraud_detection.adapters.sentinel import SentinelAdapter
        adapter = SentinelAdapter(location)
    else:
        raise ValueError(f"Unknown adapter {entry['adapter']}")
    if adapter.schema.domain != entry["domain"]:
        raise ValueError("Registered domain differs from the adapter contract")
    return adapter
