"""Independent-validation evidence tooling (does NOT constitute independent validation).

  python -m src.phase9.validate --out models/research/phase9-20261119/validation-evidence.json

It re-derives, from files on disk, everything a reviewer needs to check without
trusting the developer: dataset fingerprints, bundle manifests, Decision System
Identities, study source locks, one-shot final-evaluation markers, and a run of the
leakage, parity and isolation tests. The output records ``independent_review:
"PENDING"``. Only a human reviewer outside development can change that, in the
checklist (``docs/governance/INDEPENDENT-VALIDATION-CHECKLIST.md``).
"""
import argparse
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import subprocess
import sys

from src.model_artifacts import load_artifacts
from src.phase9.identity import identity

ROOT = Path(__file__).resolve().parents[2]
BUNDLES = {"production": "models", "phase7": "models/research/phase7-20261119/candidate",
           "phase8": "models/research/phase8-20261119/candidate", "phase9": "models/research/phase9-20261119/candidate"}
LOCKS = {"phase3": ("src.validate_models", "models/research/phase3-frozen"),
         "phase4": ("src.phase4_study", "models/research/phase4-20261119/study"),
         "phase5": ("src.phase5.study", "models/research/phase5-20261119"),
         "phase6": ("src.phase6.study", "models/research/phase6-20261119"),
         "phase7": ("src.phase7.study", "models/research/phase7-20261119"),
         "phase8": ("src.phase8.study", "models/research/phase8-20261119"),
         "phase9": ("src.phase9.study", "models/research/phase9-20261119")}
TESTS = ["tests/test_model_validation.py", "tests/test_external_data.py", "tests/test_phase7.py", "tests/test_phase8.py",
         "tests/test_phase8_infra.py", "tests/test_phase9.py", "tests/test_shadow.py", "tests/test_ledger_reconciliation.py"]


def datasets():
    from src.external_data import combined_digest, file_digests, HANDBOOK_DIR, ULB_ARFF, SOURCES
    from src.phase5.tabformer import TF_ARCHIVE_SHA256, archive_digest
    from hashlib import md5
    out = {}
    if HANDBOOK_DIR.exists():
        out["handbook_combined_sha256"] = combined_digest(file_digests(sorted(HANDBOOK_DIR.glob("*.pkl"))))
    if ULB_ARFF.exists():
        out["ulb_md5_matches_openml"] = md5(ULB_ARFF.read_bytes()).hexdigest() == SOURCES["ulb"]["openml_md5"]
    try:
        out["tabformer_archive_matches_lfs"] = archive_digest() == TF_ARCHIVE_SHA256
    except FileNotFoundError:
        out["tabformer_archive_matches_lfs"] = None
    return out


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--skip-tests", action="store_true")
    args = cli.parse_args()
    evidence = {"created_utc": datetime.now(timezone.utc).isoformat(), "independent_review": "PENDING",
                "note": "Automated developer-independent re-derivation; not a human independent validation."}
    evidence["datasets"] = datasets()
    evidence["bundles"] = {}
    for name, path in BUNDLES.items():
        directory = ROOT / path
        if not directory.exists():
            evidence["bundles"][name] = {"present": False}
            continue
        _, version = load_artifacts(directory)
        dsi, document = identity(directory)
        evidence["bundles"][name] = {"present": True, "manifest_version": version, "dsi": dsi,
                                     "guard_generation": document["guard_generation"]}
    evidence["locks"] = {}
    for name, (module, path) in LOCKS.items():
        lock = ROOT / path / "frozen.json"
        if not lock.exists():
            evidence["locks"][name] = None
            continue
        study = importlib.import_module(module)
        evidence["locks"][name] = {"sources_match": study.study_inputs() == json.loads(lock.read_text())["sources"],
                                   "final_marker": (ROOT / path / "FINAL_EVALUATION_STARTED").exists()}
    if not args.skip_tests:
        run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS], cwd=ROOT,
                             capture_output=True, text=True)
        evidence["tests"] = {"returncode": run.returncode, "summary": run.stdout.strip().splitlines()[-1]}
    evidence["checks_passed"] = (all(b.get("present") is not False for b in evidence["bundles"].values())
                                 and all(v and v["sources_match"] for v in evidence["locks"].values())
                                 and evidence.get("tests", {}).get("returncode", 0) == 0)
    args.out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: evidence[k] for k in ("independent_review", "checks_passed")}, indent=1))


if __name__ == "__main__":
    main()
