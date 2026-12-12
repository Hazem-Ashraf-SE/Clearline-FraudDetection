from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.model_artifacts import FILES, MANIFEST, load_artifacts, write_manifest
from src.realdata import promote as promotion


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def bundle(path, token, *, final=False):
    path.mkdir(parents=True)
    payloads = {
        "feature_order.json": ["amount"],
        "decision_policy.json": {"block_threshold": .8, "probability_calibration": {"slope": 1, "intercept": 0}},
        "anomaly_calibration.json": {"p50": .2, "p99": .7},
        "metrics.json": {"training_data": "test fixture", "evaluation_scope": "final_holdout" if final else "development_policy",
                         "promotion_eligible": final},
    }
    for name, value in payloads.items():
        write_json(path / name, value)
    # Hash-only fixture bundles are never deserialized; export is replaced by an in-memory fixture.
    for name in ("xgb_model.joblib", "iso_forest.joblib"):
        (path / name).write_bytes(f"non-pickle-fixture-{token}".encode())
    write_manifest(path)
    return load_artifacts(path)[1]


def export(bundle_path, destination):
    _, version = load_artifacts(bundle_path)
    value = {"version": version}
    for key, name in (("features", "feature_order"), ("policy", "decision_policy"),
                      ("calibration", "anomaly_calibration"), ("metrics", "metrics")):
        value[key] = json.loads((bundle_path / f"{name}.json").read_text())
    write_json(destination / "serving-model.json", value)
    (destination / "serving-model.sha256").write_text(sha256((destination / "serving-model.json").read_bytes()).hexdigest())


def evidence(root, candidate):
    code = ("src/realdata/train.py", "src/realdata/protocol.py", "src/features.py", "src/risk_engine.py")
    for name in code:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture source\n")
    frozen = {"protocol_version": 2, "data_fingerprint": "a" * 64,
              "artifacts": {name: sha256((candidate / name).read_bytes()).hexdigest() for name in FILES if name != "metrics.json"},
              "code": {name: sha256((root / name).read_bytes()).hexdigest() for name in code}}
    write_json(candidate.parent / "frozen.json", frozen)
    marker = {"data_fingerprint": frozen["data_fingerprint"],
              "frozen_sha256": sha256((candidate.parent / "frozen.json").read_bytes()).hexdigest()}
    write_json(candidate.parent / "FINAL_EVALUATION_STARTED", marker)
    write_json(candidate.parent / "final-evaluation.json", {**marker, "complete": True, "bundle_version": load_artifacts(candidate)[1]})


@pytest.fixture
def project(tmp_path, monkeypatch):
    models, registry = tmp_path / "models", tmp_path / "configs/model-registry.json"
    current = bundle(models, "current")
    export(models, tmp_path / "web")
    write_json(registry, {"models": [{"manifest_version": current, "status": "production", "path": "models", "dsi": "old"}]})
    for name, value in (("ROOT", tmp_path), ("MODELS", models), ("ARCHIVE", models / "archive"),
                        ("REGISTRY", registry), ("WEB_EXPORT", (tmp_path / "web/serving-model.json", tmp_path / "web/serving-model.sha256"))):
        monkeypatch.setattr(promotion, name, value)
    monkeypatch.setattr(promotion, "export_wallet_model", lambda root: export(root / "models", root / "web"))
    monkeypatch.setattr(promotion, "wallet_identities", lambda root: {"policy_2": "wallet-fixture"})
    monkeypatch.setattr(promotion, "identity", lambda path: ("new-dsi", {"model_dsi": "new-model-dsi"}))
    monkeypatch.setattr(promotion, "verify_regressions", lambda path: None)
    candidate = models / "research/fresh/bundle"
    version = bundle(candidate, "candidate", final=True)
    evidence(tmp_path, candidate)
    return SimpleNamespace(root=tmp_path, candidate=candidate, current=current, version=version)


def serving_snapshot():
    paths = [*(promotion.MODELS / name for name in (*FILES, MANIFEST)), *promotion.WEB_EXPORT, promotion.REGISTRY]
    return {path: path.read_bytes() for path in paths}


def test_failed_regression_does_not_touch_serving_or_archive(project, monkeypatch):
    before = serving_snapshot()
    def reject(path):
        raise RuntimeError("regression gate")
    monkeypatch.setattr(promotion, "verify_regressions", reject)
    with pytest.raises(RuntimeError, match="regression gate"):
        promotion.promote(project.candidate)
    assert serving_snapshot() == before
    assert not promotion.ARCHIVE.exists()
    assert not (promotion.MODELS / ".promotion.lock").exists()


def test_development_only_and_changed_freeze_refused(project):
    metrics = project.candidate / "metrics.json"
    raw = metrics.read_bytes()
    write_json(metrics, {"evaluation_scope": "development_policy", "promotion_eligible": False})
    write_manifest(project.candidate)
    with pytest.raises(RuntimeError, match="development-only"):
        promotion.promote(project.candidate)
    metrics.write_bytes(raw)
    write_manifest(project.candidate)
    (project.candidate.parent / "frozen.json").write_text("{}")
    with pytest.raises(RuntimeError, match="does not match"):
        promotion.promote(project.candidate)


def test_frozen_artifacts_and_source_must_still_match(project):
    model = project.candidate / "xgb_model.joblib"
    original = model.read_bytes()
    model.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="frozen model"):
        promotion.verify_final_evaluation(project.candidate, project.version)
    model.write_bytes(original)
    (project.root / "src/realdata/train.py").write_text("changed")
    with pytest.raises(RuntimeError, match="source differs"):
        promotion.verify_final_evaluation(project.candidate, project.version)


def test_promote_and_rollback_keep_one_production_and_matching_exports(project):
    before = serving_snapshot()
    result = promotion.promote(project.candidate)
    assert result["installed"] == project.version
    registry = json.loads(promotion.REGISTRY.read_text())
    production, = [m for m in registry["models"] if m["status"] == "production"]
    assert production["manifest_version"] == project.version
    assert production["dsi"] == "new-dsi" and production["model_dsi"] == "new-model-dsi"
    assert registry["wallet_identities"]["policy_2"] == "wallet-fixture"
    original_archive = promotion.ARCHIVE / project.current
    archived = {p.name: p.read_bytes() for p in original_archive.iterdir()}
    restored = promotion.rollback(original_archive)
    assert restored["restored"] == project.current
    assert {p.name: p.read_bytes() for p in original_archive.iterdir()} == archived
    for path, raw in before.items():
        if path != promotion.REGISTRY:
            assert path.read_bytes() == raw
    production, = [m for m in json.loads(promotion.REGISTRY.read_text())["models"] if m["status"] == "production"]
    assert production["manifest_version"] == project.current


def test_install_failure_restores_every_original_byte(project, monkeypatch):
    before = serving_snapshot()
    original = Path.write_bytes
    failed = False
    def fail_once(path, value):
        nonlocal failed
        if path == promotion.WEB_EXPORT[0] and not failed:
            failed = True
            raise OSError("injected write failure")
        return original(path, value)
    monkeypatch.setattr(Path, "write_bytes", fail_once)
    with pytest.raises(OSError, match="injected"):
        promotion.promote(project.candidate)
    assert failed and serving_snapshot() == before
    assert not (promotion.MODELS / ".promotion.lock").exists()


def test_tampered_existing_archive_is_never_overwritten(project):
    _, folder = promotion.archive_current()
    (folder / "serving-model.sha256").write_text("bad hash")
    before = serving_snapshot()
    with pytest.raises(RuntimeError, match="checksum"):
        promotion.promote(project.candidate)
    assert serving_snapshot() == before
    assert (folder / "serving-model.sha256").read_text() == "bad hash"


def test_rollback_rejects_nonarchive_and_unregistered_archive(project):
    with pytest.raises(RuntimeError, match="versioned archive"):
        promotion.rollback(project.candidate)
    folder = promotion.ARCHIVE / project.version
    promotion.copy_bundle(project.candidate, folder)
    export(folder, folder)
    with pytest.raises(RuntimeError, match="not registered"):
        promotion.rollback(folder)


def test_registry_mismatch_and_concurrent_promotion_fail_before_changes(project):
    write_json(promotion.REGISTRY, {"models": []})
    before = serving_snapshot()
    with pytest.raises(RuntimeError, match="registry production"):
        promotion.promote(project.candidate)
    assert serving_snapshot() == before
    lock = promotion.MODELS / ".promotion.lock"
    lock.write_text("other process")
    with pytest.raises(FileExistsError):
        promotion.promote(project.candidate)
    assert lock.read_text() == "other process"
