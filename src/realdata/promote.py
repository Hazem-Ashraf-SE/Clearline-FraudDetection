"""Replace the serving model bundle in models/ with a trained bundle, keeping a rollback copy.

  python -m src.realdata.promote --bundle models/research/realdata-20261122/bundle
  python -m src.realdata.promote --rollback models/archive/<version>

Promotion requires the owner's explicit request and a completed, frozen fresh evaluation.
Exports, identities and candidate API/shadow regressions are checked in a temporary project
before serving files are written. Archives are immutable and installation exceptions restore
the original bundle, wallet export and registry. Restart services after an authorized change.
Rollback selects a registered archive and passes the same behavioral regression gate.
"""
import argparse
from contextlib import contextmanager
from datetime import date
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from src.model_artifacts import FILES, MANIFEST, load_artifacts
from src.fraud_detection.serving_policy import identity

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
ARCHIVE = MODELS / "archive"
REGISTRY = ROOT / "configs" / "model-registry.json"
WEB_EXPORT = (ROOT / "web" / "serving-model.json", ROOT / "web" / "serving-model.sha256")
REGRESSION_TESTS = ("tests/test_api.py", "tests/test_serving_policy.py", "tests/test_shadow.py", "tests/test_phase8_infra.py")


def export_wallet_model(root):
    destination = root / "web" / "export_model.py"
    shutil.copy2(ROOT / "web" / "export_model.py", destination)
    spec = importlib.util.spec_from_file_location("export_model", destination)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main()


def copy_bundle(source, target):
    target.mkdir(parents=True, exist_ok=True)
    for name in (*FILES, MANIFEST):
        shutil.copy2(source / name, target / name)


def archive_current():
    _, version = load_artifacts(MODELS)
    verify_export(MODELS, WEB_EXPORT[0].parent, version)
    folder = ARCHIVE / version
    if folder.exists():
        _, check = load_artifacts(folder)
        verify_export(folder, folder, version)
        paths = [*(MODELS / name for name in (*FILES, MANIFEST)), *WEB_EXPORT]
        if check != version or any((folder / path.name).read_bytes() != path.read_bytes() for path in paths):
            raise RuntimeError("existing archive differs; immutable rollback copy cannot be overwritten")
    else:
        ARCHIVE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".archive-", dir=ARCHIVE) as temporary:
            staging = Path(temporary) / version
            copy_bundle(MODELS, staging)
            for path in WEB_EXPORT:
                shutil.copy2(path, staging / path.name)
            load_artifacts(staging)
            verify_export(staging, staging, version)
            staging.rename(folder)
    return version, folder


def registry_update(new_version, old_version, old_folder, training_data, dsi, model_dsi, wallet_ids):
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    production = [m for m in registry["models"] if m.get("status") == "production"]
    if len(production) != 1 or production[0].get("manifest_version") != old_version:
        raise RuntimeError("registry production does not match the installed bundle")
    previous_new = next((m for m in registry["models"] if m.get("manifest_version") == new_version), {})
    models = [m for m in registry["models"] if m.get("manifest_version") != new_version]
    for m in models:
        if m.get("manifest_version") == old_version and m["status"] == "production":
            m.update(status="rollback", path=old_folder.relative_to(ROOT).as_posix(),
                     role=f"Previous production bundle, kept for rollback (replaced {date.today().isoformat()})")
    models.insert(0, {**previous_new, "id": f"production-{new_version}", "status": "production", "adapter": "production", "path": "models",
                      "manifest_version": new_version, "domain": "wallet-authorization-22", "training_data": training_data,
                      "dsi": dsi, "model_dsi": model_dsi,
                      "approved": f"Project owner request in the working session, {date.today().isoformat()}",
                      "role": "Serving model for the wallet and the reference API"})
    registry["models"] = models
    if sum(m["status"] == "production" for m in models) != 1:
        raise RuntimeError("the registry must have exactly one production entry")
    registry["wallet_identities"] = {"note": f"Recomputed for model {new_version}", **wallet_ids}
    return (json.dumps(registry, indent=2) + "\n").encode("utf-8")


def verify_export(bundle, directory, version):
    raw = (directory / "serving-model.json").read_bytes()
    expected = (directory / "serving-model.sha256").read_text(encoding="ascii").strip()
    if sha256(raw).hexdigest() != expected:
        raise RuntimeError("wallet model export checksum differs")
    model = json.loads(raw)
    if model.get("version") != version:
        raise RuntimeError("wallet model export version differs")
    for key, name in (("features", "feature_order"), ("policy", "decision_policy"),
                      ("calibration", "anomaly_calibration"), ("metrics", "metrics")):
        if model.get(key) != json.loads((bundle / f"{name}.json").read_text(encoding="utf-8")):
            raise RuntimeError(f"wallet model export {key} differs")


def verify_final_evaluation(bundle, version):
    metrics = json.loads((bundle / "metrics.json").read_text(encoding="utf-8"))
    if metrics.get("evaluation_scope") != "final_holdout" or metrics.get("promotion_eligible") is not True:
        raise RuntimeError("promotion requires a completed fresh final evaluation; development-only bundles cannot serve")
    folder = bundle.parent
    try:
        frozen_raw = (folder / "frozen.json").read_bytes()
        marker = json.loads((folder / "FINAL_EVALUATION_STARTED").read_text(encoding="utf-8"))
        result = json.loads((folder / "final-evaluation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError("final evaluation evidence is missing or invalid") from exc
    if (marker.get("frozen_sha256") != sha256(frozen_raw).hexdigest()
            or result.get("frozen_sha256") != marker.get("frozen_sha256")
            or result.get("complete") is not True or result.get("bundle_version") != version):
        raise RuntimeError("final evaluation evidence does not match the candidate")
    frozen = json.loads(frozen_raw)
    fingerprint = frozen.get("data_fingerprint")
    if (frozen.get("protocol_version") != 2 or not isinstance(fingerprint, str) or len(fingerprint) != 64
            or marker.get("data_fingerprint") != fingerprint or result.get("data_fingerprint") != fingerprint):
        raise RuntimeError("final evaluation dataset fingerprint differs")
    artifact_names = set(FILES) - {"metrics.json"}
    artifacts = frozen.get("artifacts", {})
    if set(artifacts) != artifact_names or any(sha256((bundle / name).read_bytes()).hexdigest() != digest
                                              for name, digest in artifacts.items()):
        raise RuntimeError("candidate differs from the frozen model/policy")
    code = frozen.get("code", {})
    required_code = {"src/realdata/train.py", "src/realdata/protocol.py", "src/features.py", "src/risk_engine.py"}
    if not required_code.issubset(code):
        raise RuntimeError("frozen evaluation has no source hashes")
    for name, digest in code.items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT.resolve()) or sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("training source differs from the frozen evaluation")


def verify_regressions(bundle):
    env = os.environ.copy()
    env["FRAUD_MODEL_DIR"] = str(bundle.resolve())
    env.pop("PYTEST_ADDOPTS", None)
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *REGRESSION_TESTS]
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    if result.returncode:
        raise RuntimeError("candidate API/shadow regression gate failed; serving files were not changed")


def wallet_identities(root):
    names = ("risk.js", "policy.js", "ledger.js", "server.js", "passwords.js", "challenger.js",
             "features11.js", "shadow-monitor.js", "policy-candidate.js")
    for name in names:
        shutil.copy2(ROOT / "web" / name, root / "web" / name)
    (root / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    script = ("const m = await import(process.argv[1]); console.log(JSON.stringify({"
              "policy_2:m.identifyProduction('wallet-policy-2'),"
              "rollback_policy_1:m.identifyProduction('wallet-policy-1'),"
              "phase11_shadow:m.challengerIdentity(process.argv[2])}));")
    challenger = ROOT / "models/research/phase11-20261121/challenger/challenger-model.json"
    result = subprocess.run(["node", "--input-type=module", "-e", script,
                             (root / "web/shadow-monitor.js").as_uri(), str(challenger)],
                            cwd=ROOT, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


@contextmanager
def promotion_lock():
    lock = MODELS / ".promotion.lock"
    with lock.open("x", encoding="ascii") as stream:
        stream.write(str(os.getpid()))
    try:
        yield
    finally:
        lock.unlink()


def install(staging, registry):
    replacements = {MODELS / name: (staging / "models" / name).read_bytes() for name in (*FILES, MANIFEST)}
    replacements.update({path: (staging / "web" / path.name).read_bytes() for path in WEB_EXPORT})
    replacements[REGISTRY] = registry
    before = {path: path.read_bytes() for path in replacements}
    try:
        for path, raw in replacements.items():
            path.write_bytes(raw)
        _, version = load_artifacts(MODELS)
        verify_export(MODELS, WEB_EXPORT[0].parent, version)
    except BaseException:
        for path, raw in before.items():
            path.write_bytes(raw)
        raise


def replace_bundle(bundle, *, restoring=False):
    bundle = Path(bundle).resolve()
    _, version = load_artifacts(bundle)
    _, current = load_artifacts(MODELS)
    if version == current:
        raise RuntimeError("the bundle is already in production")
    if restoring:
        if bundle.parent != ARCHIVE.resolve() or bundle.name != version:
            raise RuntimeError("rollback must select the immutable versioned archive")
        registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
        if not any(m.get("manifest_version") == version and m.get("status") == "rollback"
                   for m in registry["models"]):
            raise RuntimeError("rollback bundle is not registered")
        verify_export(bundle, bundle, version)
    else:
        if not bundle.is_relative_to((MODELS / "research").resolve()):
            raise RuntimeError("candidate must be a trusted local research bundle")
        verify_final_evaluation(bundle, version)
    with promotion_lock(), tempfile.TemporaryDirectory(prefix="fraud-promotion-") as temporary:
        staging = Path(temporary)
        (staging / "web").mkdir()
        copy_bundle(bundle, staging / "models")
        if restoring:
            for path in WEB_EXPORT:
                shutil.copy2(bundle / path.name, staging / "web" / path.name)
        else:
            export_wallet_model(staging)
        verify_export(staging / "models", staging / "web", version)
        verify_regressions(staging / "models")
        dsi, identity_document = identity(staging / "models")
        wallets = wallet_identities(staging)
        old_folder = ARCHIVE / current
        training = json.loads((bundle / "metrics.json").read_text(encoding="utf-8")).get("training_data", "unrecorded")
        registry = registry_update(version, current, old_folder, training, dsi, identity_document["model_dsi"], wallets)
        old_version, _ = archive_current()
        if old_version != current:
            raise RuntimeError("serving bundle changed during promotion")
        install(staging, registry)
    return version, old_folder


def promote(bundle):
    new_version, old_folder = replace_bundle(bundle)
    return {"installed": new_version, "rollback": old_folder.relative_to(ROOT).as_posix()}


def rollback(folder):
    version, current_folder = replace_bundle(folder, restoring=True)
    return {"restored": version, "previous_archived_at": current_folder.relative_to(ROOT).as_posix()}


def main():
    cli = argparse.ArgumentParser()
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--bundle", type=Path)
    group.add_argument("--rollback", type=Path)
    args = cli.parse_args()
    print(json.dumps(promote(args.bundle) if args.bundle else rollback(args.rollback), indent=1))


if __name__ == "__main__":
    main()
