"""Boundaries for new real-data development runs and one-shot final evaluation."""
from hashlib import sha256
import json
from pathlib import Path

from src.features import FEATURE_ORDER

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ("paysim", "tabformer")
ARTIFACTS = ("feature_order.json", "xgb_model.joblib", "iso_forest.joblib",
             "decision_policy.json", "anomaly_calibration.json")


def digest(path):
    value = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def write_new(path, payload):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, allow_nan=False)
        stream.write("\n")


def research_path(path):
    path = Path(path).resolve()
    research = (ROOT / "models/research").resolve()
    if path == research or not path.is_relative_to(research):
        raise ValueError("Training inputs and outputs must be under models/research in a versioned directory")
    return path


def read_manifest(data_dir):
    data_dir = research_path(data_dir)
    path = data_dir / "build-manifest.json"
    if not path.is_file():
        raise ValueError("Rebuild into a fresh research directory: build-manifest.json v2 is required")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 2 or manifest.get("feature_order") != FEATURE_ORDER:
        raise ValueError("Unsupported feature manifest or feature order; rebuild the data")
    expected = {f"features-{name}.parquet" for name in DATASETS}
    if set(manifest.get("files", {})) != expected or set(manifest.get("sources", {})) != set(DATASETS):
        raise ValueError("Feature manifest must identify both datasets and their source files")
    for name, expected_hash in manifest["files"].items():
        if digest(data_dir / name) != expected_hash:
            raise ValueError(f"Feature data integrity check failed: {name}")
    for name, source in manifest["sources"].items():
        path = Path(source["path"])
        path = path if path.is_absolute() else ROOT / path
        if digest(path) != source.get("sha256"):
            raise ValueError(f"Raw source integrity check failed: {name}")
    identity = {"files": manifest["files"], "sources": {n: s["sha256"] for n, s in manifest["sources"].items()},
                "feature_order": manifest["feature_order"]}
    fingerprint = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return manifest, fingerprint


def reserve_run(data_dir, out_dir, fingerprint):
    data_dir, out_dir = research_path(data_dir), research_path(out_dir)
    if out_dir != data_dir and out_dir.exists():
        raise ValueError("Output directory already exists; use a fresh versioned research directory")
    for parent in (out_dir, *out_dir.parents):
        if parent == (ROOT / "models/research").resolve():
            break
        if any((parent / name).exists() for name in ("TRAINING_STARTED", "training-report.json", "FINAL_EVALUATION_STARTED")):
            raise ValueError("A training or evaluation run already exists here; finished studies are immutable")
    out_dir.mkdir(parents=True, exist_ok=True)
    write_new(out_dir / "TRAINING_STARTED", {"protocol_version": 2, "data_fingerprint": fingerprint})
    (out_dir / "bundle").mkdir(exist_ok=False)
    return out_dir


def require_fresh_final(manifest, fingerprint):
    if manifest.get("final_evaluation_eligible") is not True:
        raise ValueError("These source holdouts are not certified untouched; only development is allowed")
    sources = {s["sha256"] for s in manifest["sources"].values()}
    # Both historical public files have already been inspected. Copying or rebuilding them is not a new holdout.
    known = (ROOT / "data/external/phase13-20261121/raw/paysim/PS_20174392719_1491204439457_log.csv",
             ROOT / "data/external/raw/tabformer/card_transaction.v1.csv")
    if any(path.is_file() and digest(path) in sources for path in known):
        raise ValueError("Previously inspected public source data cannot be reused as an untouched final holdout")
    for path in (ROOT / "models/research").rglob("FINAL_EVALUATION_STARTED"):
        marker = json.loads(path.read_text(encoding="utf-8"))
        if marker.get("data_fingerprint") == fingerprint or sources.intersection(marker.get("source_hashes", {}).values()):
            raise ValueError("Final evaluation for this source data has already started")


def freeze(out_dir, data_dir, manifest, fingerprint, selection):
    bundle = out_dir / "bundle"
    frozen = {"protocol_version": 2, "data_fingerprint": fingerprint,
              "data_manifest_sha256": digest(data_dir / "build-manifest.json"),
              "source_hashes": {n: s["sha256"] for n, s in manifest["sources"].items()},
              "artifacts": {name: digest(bundle / name) for name in ARTIFACTS},
              "code": {name: digest(ROOT / name) for name in
                       ("src/realdata/train.py", "src/realdata/protocol.py", "src/features.py", "src/risk_engine.py")},
              "selection": selection}
    write_new(out_dir / "frozen.json", frozen)
    return frozen


def begin_final(out_dir, data_dir, manifest, fingerprint):
    require_fresh_final(manifest, fingerprint)
    current_manifest, current_fingerprint = read_manifest(data_dir)
    frozen = json.loads((out_dir / "frozen.json").read_text(encoding="utf-8"))
    if current_fingerprint != fingerprint or digest(data_dir / "build-manifest.json") != frozen["data_manifest_sha256"]:
        raise ValueError("Data changed after development was frozen")
    for name, expected in frozen["artifacts"].items():
        if digest(out_dir / "bundle" / name) != expected:
            raise ValueError("Candidate changed after development was frozen")
    for name, expected in frozen["code"].items():
        if digest(ROOT / name) != expected:
            raise ValueError("Training/scoring code changed after development was frozen")
    marker = {"data_fingerprint": fingerprint, "source_hashes": frozen["source_hashes"],
              "frozen_sha256": digest(out_dir / "frozen.json")}
    # Claim the source directory as well: two candidates cannot evaluate the same source concurrently.
    if data_dir != out_dir:
        write_new(data_dir / "FINAL_EVALUATION_STARTED", marker)
    write_new(out_dir / "FINAL_EVALUATION_STARTED", marker)
    return marker
