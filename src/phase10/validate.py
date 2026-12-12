"""Phase 10 validation-readiness evidence (does NOT constitute independent validation).

  python -m src.phase10.validate --out models/research/phase10-20261119/validation-evidence.json

Extends ``src.phase9.validate`` (unchanged) with the Phase 10 bundle and lock, the
recovery-run evidence, the final gates with G9 taken from the recovery run, and a
comparison of every file against the pre-implementation hash snapshot. Protected
files (production model, historical studies, results and reports) must be unchanged;
any other change is listed so a reviewer can inspect it. ``independent_review`` stays
"PENDING" until a human reviewer outside development signs the checklist.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib
import json
from pathlib import Path
import subprocess
import sys

from src.model_artifacts import load_artifacts
from src.phase9 import validate as v9
from src.phase10.identity import identity

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "models/research/phase10-20261119"
BUNDLES = {**v9.BUNDLES, "phase10": "models/research/phase10-20261119/candidate"}
LOCKS = {**v9.LOCKS, "phase10": ("src.phase10.study", "models/research/phase10-20261119")}
TESTS = [*v9.TESTS, "tests/test_phase10.py"]
PROTECTED = ("models/", "src/", "app/", "data/generate_dataset.py", "docs/AI-MODEL-PHASE")
# Files Phase 10 is expected to change (deployment of the opt-in shadow profile and the shared docs).
EXPECTED_CHANGES = ("docker-compose.yml", "Dockerfile.shadow", ".dockerignore", "AGENTS.md", "docs/STATE.md",
                    "docs/HANDOFF.md", "docs/TASKS.md", "docs/DECISIONS.md", "docs/governance/")


def hash_comparison():
    before = json.loads((OUT / "pre-implementation-hashes.json").read_text(encoding="utf-8"))
    changed, missing = [], []
    for path, digest in before.items():
        file = ROOT / path
        if not file.exists():
            missing.append(path)
        elif sha256(file.read_bytes()).hexdigest() != digest:
            changed.append(path)
    unexpected = [p for p in changed + missing if not p.startswith(EXPECTED_CHANGES)]
    protected = [p for p in unexpected if p.startswith(PROTECTED)]
    return {"files_before": len(before), "changed": changed, "missing": missing, "unexpected": unexpected,
            "protected_changed": protected}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, help="historical readiness evidence; omit for current API identity only")
    cli.add_argument("--skip-tests", action="store_true")
    args = cli.parse_args()
    from src.fraud_detection.serving_policy import identity as serving_identity
    serving_dsi, serving_document = serving_identity(ROOT / "models")
    if args.out is None:
        print(json.dumps({"serving_dsi": serving_dsi, **serving_document}, indent=2))
        return
    evidence = {"created_utc": datetime.now(timezone.utc).isoformat(), "independent_review": "PENDING",
                "note": "Automated developer-independent re-derivation; not a human independent validation.",
                "datasets": v9.datasets(), "bundles": {}, "locks": {}}
    for name, path in BUNDLES.items():
        directory = ROOT / path
        if not directory.exists():
            evidence["bundles"][name] = {"present": False}
            continue
        _, version = load_artifacts(directory)
        dsi, document = identity(directory)
        evidence["bundles"][name] = {"present": True, "manifest_version": version, "dsi": dsi,
                                     "guard_generation": document["guard_generation"]}
    for name, (module, path) in LOCKS.items():
        lock = ROOT / path / "frozen.json"
        if not lock.exists():
            evidence["locks"][name] = None
            continue
        study = importlib.import_module(module)
        evidence["locks"][name] = {"sources_match": study.study_inputs() == json.loads(lock.read_text())["sources"],
                                   "final_marker": (ROOT / path / "FINAL_EVALUATION_STARTED").exists()}
    evidence["hashes"] = hash_comparison()
    recovery = OUT / "recovery-validation.json"
    ops = json.loads(recovery.read_text(encoding="utf-8")) if recovery.exists() else None
    evidence["recovery"] = {"present": ops is not None, "all_passed": bool(ops and ops.get("all_passed")),
                            "checks": ops.get("checks") if ops else None}
    evaluation = OUT / "evaluation.json"
    if evaluation.exists():
        from src.phase10 import study
        result = json.loads(evaluation.read_text(encoding="utf-8"))
        gates = study.gate_results(result["results"], ops)
        gates["G10"] = bool(evidence["locks"]["phase10"] and evidence["locks"]["phase10"]["sources_match"]
                            and evidence["locks"]["phase10"]["final_marker"]
                            and evidence["bundles"]["phase10"].get("dsi") == result["candidate"]["dsi"])
        evidence["final_gates"] = gates
    if not args.skip_tests:
        run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS], cwd=ROOT,
                             capture_output=True, text=True)
        evidence["tests"] = {"returncode": run.returncode, "summary": run.stdout.strip().splitlines()[-1]}
    evidence["checks_passed"] = (all(b.get("present") is not False for b in evidence["bundles"].values())
                                 and all(v and v["sources_match"] for v in evidence["locks"].values())
                                 and not evidence["hashes"]["protected_changed"]
                                 and evidence.get("tests", {}).get("returncode", 0) == 0)
    args.out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: evidence.get(k) for k in ("independent_review", "checks_passed", "final_gates")}, indent=1))


if __name__ == "__main__":
    main()
