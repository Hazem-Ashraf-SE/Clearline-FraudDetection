"""Phase 14: model adapters, registry, fail-closed inference, fast paths and the one-shot benchmark."""
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from src.fraud_detection.contracts import FeatureSchema, InferenceError, SchemaError
from src.fraud_detection.inference import InferenceService

ROOT = Path(__file__).resolve().parents[1]
SENTINEL = ROOT / "data/external/phase14-20261121/raw/sentinel"
ULB = ROOT / "data/external/phase13-20261121/raw/ulb/creditcard.csv"
OUT = ROOT / "models/research/phase14-20261121"
needs_sentinel = pytest.mark.skipif(not (SENTINEL / "SHA256SUMS").exists(), reason="Sentinel artifacts not downloaded")
needs_production = pytest.mark.skipif(not (ROOT / "models/artifact_hashes.json").exists(), reason="production bundle absent")


def production_version():
    """The registry is the single source of truth for which bundle serves."""
    registry = json.loads((ROOT / "configs/model-registry.json").read_text(encoding="utf-8"))
    return next(m["manifest_version"] for m in registry["models"] if m["status"] == "production")


def vectors(n, seed=14):
    from tests.test_web_parity import random_vectors
    return random_vectors(np.random.default_rng(seed), n)


def ulb_row(**changes):
    row = {"Time": 3600.0, "Amount": 12.5, **{f"V{i}": 0.1 * i for i in range(1, 29)}}
    row.update(changes)
    return row


def test_schema_refuses_foreign_domains_missing_and_non_finite_inputs():
    schema = FeatureSchema("ulb-pca-30", ("Time", "Amount"))
    schema.validate({"Time": 1, "Amount": 2}, "ulb-pca-30")
    with pytest.raises(SchemaError, match="cannot score"):
        schema.validate({"Time": 1, "Amount": 2}, "wallet-authorization-22")
    with pytest.raises(SchemaError, match="Missing"):
        schema.validate({"Time": 1}, "ulb-pca-30")
    for bad in (float("nan"), float("inf"), None, "x"):
        with pytest.raises(SchemaError, match="Non-finite"):
            schema.validate({"Time": 1, "Amount": bad}, "ulb-pca-30")


def test_inference_service_fails_closed_and_never_returns_a_decision_on_error():
    class Broken:
        schema = FeatureSchema("d", ("x",))

        def predict(self, rows):
            raise ZeroDivisionError("boom")
    service = InferenceService(Broken())
    for rows in ([{"x": 1.0}], [{"x": float("nan")}], [{}]):
        with pytest.raises(InferenceError):
            service.score(rows, "d")
    assert service.errors == 3


@needs_sentinel
def test_sentinel_artifacts_are_verified_and_tampering_is_refused(tmp_path):
    from src.fraud_detection.adapters.sentinel import SentinelAdapter
    adapter = SentinelAdapter(SENTINEL)
    assert adapter.model_id == "sentinel-20261107-184917" and adapter.status == "candidate-offline"
    copy = tmp_path / "sentinel"
    shutil.copytree(SENTINEL, copy)
    with (copy / "xgb_model.json").open("ab") as handle:
        handle.write(b" ")
    with pytest.raises(InferenceError, match="SHA-256"):
        SentinelAdapter(copy)
    assert not any(p.suffix in (".pkl", ".joblib", ".pt", ".py") for p in SENTINEL.iterdir())


@needs_sentinel
def test_sentinel_refuses_wallet_inputs_and_only_recommends_review():
    from src.fraud_detection.adapters.sentinel import SentinelAdapter
    service = InferenceService(SentinelAdapter(SENTINEL))
    with pytest.raises(InferenceError, match="cannot score"):
        service.score([vectors(1)[0]], "wallet-authorization-22")
    output = service.score([ulb_row(), ulb_row(V14=-12.0, V4=8.0, V12=-10.0)], "ulb-pca-30")
    assert set(output.recommendation) <= {"ALLOW", "REVIEW"} and output.calibrated
    assert ((output.probability >= 0) & (output.probability <= 1)).all()


@needs_sentinel
@pytest.mark.skipif(not ULB.exists(), reason="ULB data absent")
def test_sentinel_reproduces_the_publisher_test_confusion_exactly():
    from src.phase14.benchmark import columns, load_ulb
    from src.fraud_detection.adapters.sentinel import SentinelAdapter
    adapter = SentinelAdapter(SENTINEL)
    _, _, test = load_ulb()
    flag = adapter.probability_from_columns(columns(test)) >= adapter.threshold
    y = test.Class.to_numpy() == 1
    assert (int((flag & y).sum()), int((flag & ~y).sum()), int((~flag & y).sum())) == (57, 18, 18)


@needs_production
def test_production_adapter_paths_are_identical_to_the_serving_reference():
    from src.fraud_detection.adapters.production import ProductionAdapter
    from src.fraud_detection.anomaly import FastIsolationForest
    adapter = ProductionAdapter(ROOT / "models")
    rows = vectors(400)
    reference, batch, fast = adapter.predict(rows), adapter.predict_batch(rows), adapter.predict_fast(rows)
    assert reference.recommendation == batch.recommendation == fast.recommendation
    assert np.array_equal(reference.probability, batch.probability) and np.array_equal(reference.probability, fast.probability)
    X = np.array([[r[f] for f in adapter._order] for r in rows], float)
    assert np.max(np.abs(FastIsolationForest(adapter._iso).score_samples(X) - adapter._iso.score_samples(X))) < 1e-12
    assert adapter.model_id == f"production-{production_version()}" and adapter.status == "production"


@needs_production
def test_registry_has_one_verified_production_model_and_refuses_ambiguity(tmp_path):
    from src.fraud_detection import registry
    models = registry.entries()
    version = production_version()
    assert [m["id"] for m in models if m["status"] == "production"] == [f"production-{version}"]
    assert registry.load(f"production-{version}").version == version
    data = json.loads(registry.REGISTRY.read_text(encoding="utf-8"))
    data["models"][1]["status"] = "production"
    bad = tmp_path / "registry.json"
    bad.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Exactly one production"):
        registry.entries(bad)


def test_new_layer_is_not_imported_by_serving_or_the_wallet():
    # Phase 15 (D-029): the gateway may import only the flag-gated fast scorer, nothing else from this layer.
    for path in [*(ROOT / "app").glob("*.py"), *(ROOT / "web").glob("*.js")]:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if "fraud_detection" in line]
        allowed = ["from src.fraud_detection.fast_scoring import FastScorer"] if path.name == "main.py" else []
        assert lines == allowed, path


@pytest.mark.skipif(not (OUT / "benchmark.json").exists(), reason="benchmark not run")
def test_benchmark_was_one_shot_with_a_protocol_written_first():
    protocol = json.loads((OUT / "benchmark-protocol.json").read_text(encoding="utf-8"))
    result = json.loads((OUT / "benchmark.json").read_text(encoding="utf-8"))
    assert (OUT / "BENCHMARK_EVALUATION_STARTED").exists()
    assert result["test_rows"] == 56962 and result["test_fraud"] == 75
    assert protocol["created_utc"] < (OUT / "BENCHMARK_EVALUATION_STARTED").read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        (OUT / "BENCHMARK_EVALUATION_STARTED").open("x")
