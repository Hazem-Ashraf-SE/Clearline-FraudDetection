"""Repository hygiene, secret and integrity gate (Phase 15). Runs locally and in CI.

  python -m src.phase15.repo_check            # all checks; exit 1 on any failure
  python -m src.phase15.repo_check --write-lock   # (re)create configs/protected-files.lock.json; a
                                                   # deliberate, reviewed act, never part of CI

Checks
1. secrets: credential patterns in every file Git would track (tracked + untracked-not-ignored).
2. forbidden paths: databases, env files, keys, external data, research outputs, private data.
3. size: no tracked file above 5 MB (the production bundle is ~4 MB).
4. model integrity: models/ loads through the hash-checked loader as the registry's production version.
5. registry: exactly one production entry (configs/model-registry.json is the single source of truth).
6. protected files: pinned study modules, locked web inputs and the production bundle match
   configs/protected-files.lock.json byte for byte.
7. fast inference stays opt-in: no deployment file enables FRAUD_FAST_INFERENCE.
Findings print paths and rule names only, never the matched text.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "configs/protected-files.lock.json"


def registry_production_version():
    registry = json.loads((ROOT / "configs/model-registry.json").read_text(encoding="utf-8"))
    entries = registry["models"] if isinstance(registry, dict) else registry
    found = [m.get("manifest_version") for m in entries if m.get("status") == "production"]
    return found[0] if len(found) == 1 else None


PRODUCTION_VERSION = registry_production_version()
MAX_BYTES = 5 * 1024 * 1024
PINNED_GLOBS = ("src/validate_models.py", "src/research_data.py", "src/model_evaluation.py", "src/phase4_study.py",
                "src/external_data.py", "src/phase5/*.py", "src/phase6/*.py", "src/phase7/*.py", "src/phase8/*.py",
                "src/phase9/*.py", "src/phase10/*.py", "src/phase11/study.py", "web/risk.js", "web/policy.js",
                "web/features11.js", "web/sim11.js", "web/sim11-export.mjs", "src/features.py", "src/risk_engine.py",
                "src/synthetic.py", "data/generate_dataset.py", "app/schemas.py", "models/*.json", "models/*.joblib",
                "web/serving-model.json", "web/serving-model.sha256")
PINNED_EXCEPT = {"src/phase10/diagnose.py", "src/phase10/service.py", "src/phase10/validate.py"}
SECRET_RULES = {
    "private_key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "aws_access_key": re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "slack_token": re.compile(rb"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "kaggle_credentials": re.compile(rb"\"username\"\s*:\s*\"[^\"]+\"\s*,\s*\"key\"\s*:\s*\"[0-9a-f]{32}\""),
    "anthropic_or_openai_key": re.compile(rb"\bsk-(?:ant-)?[A-Za-z0-9_-]{32,}"),
    "assigned_secret": re.compile(rb"(?i)\b(?:api_key|secret_key|password|token)\b\s*[:=]\s*[\"'][A-Za-z0-9+/_\-]{24,}[\"']"),
}
# Values that announce themselves as fixtures (tests use fixture keys only, per AGENTS.md).
FIXTURE_MARKER = re.compile(rb"(?i)fixture|test-|example|placeholder|dummy")
FORBIDDEN = re.compile(r"(^|/)(\.env(\..*)?|secrets/.*|.*\.(db|db-wal|db-shm|sqlite3?|pem|key|p12|pfx)|kaggle\.json)$"
                       r"|^(data/(datasets|external|private|backups)/|models/(research|candidate|ci-candidate|trained-candidate)/|security-reports/raw/)")


def repository_files():
    command = ["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    output = subprocess.run(command, capture_output=True, check=True).stdout
    return sorted({p for p in output.decode().split("\0") if p and (ROOT / p).is_file()})


def pinned_files():
    found = {p.relative_to(ROOT).as_posix() for pattern in PINNED_GLOBS for p in ROOT.glob(pattern) if p.is_file()}
    return sorted(found - PINNED_EXCEPT)


def digest(relative):
    return sha256((ROOT / relative).read_bytes()).hexdigest()


def check_files(paths):
    problems = []
    for relative in paths:
        if FORBIDDEN.search(relative):
            problems.append(("forbidden_path", relative))
        size = (ROOT / relative).stat().st_size
        if size > MAX_BYTES:
            problems.append(("file_too_large", relative))
        if size <= MAX_BYTES:
            content = (ROOT / relative).read_bytes()
            problems += [(f"secret:{name}", relative) for name, rule in SECRET_RULES.items()
                         if any(not FIXTURE_MARKER.search(m.group(0)) for m in rule.finditer(content))]
    return problems


def check_model():
    from src.model_artifacts import load_artifacts
    try:
        _, version = load_artifacts(ROOT / "models")
    except Exception as error:                      # noqa: BLE001 - any loader failure is an integrity failure
        return [("model_integrity", type(error).__name__)]
    return [] if version == PRODUCTION_VERSION else [("model_version", version)]


def check_registry():
    registry = json.loads((ROOT / "configs/model-registry.json").read_text(encoding="utf-8"))
    entries = registry["models"] if isinstance(registry, dict) else registry
    production = [m for m in entries if m.get("status") == "production"]
    ok = len(production) == 1 and PRODUCTION_VERSION in json.dumps(production[0])
    return [] if ok else [("registry_production_entry", f"{len(production)} production entries")]


def check_lock():
    if not LOCK.exists():
        return [("protected_lock_missing", LOCK.relative_to(ROOT).as_posix())]
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    locked = lock["files"]
    if lock.get("production_version") != PRODUCTION_VERSION:
        return [("protected_lock_for_other_production_version", str(lock.get("production_version")))]
    problems = [("protected_file_changed", p) for p, h in locked.items() if not (ROOT / p).is_file() or digest(p) != h]
    problems += [("protected_file_unlocked", p) for p in pinned_files() if p not in locked]
    return problems


def check_fast_flag():
    deploy = [p for p in ("docker-compose.yml", "Dockerfile", "Dockerfile.shadow", ".devcontainer/devcontainer.json",
                          ".github/workflows/ci.yml") if (ROOT / p).exists()]
    pattern = re.compile(r"FRAUD_FAST_INFERENCE\s*[:=]\s*[\"']?1")
    return [("fast_inference_enabled_by_default", p) for p in deploy if pattern.search((ROOT / p).read_text(encoding="utf-8"))]


def run():
    paths = repository_files()
    problems = check_files(paths) + check_model() + check_registry() + check_lock() + check_fast_flag()
    return {"files_checked": len(paths), "problems": [{"rule": r, "where": w} for r, w in problems]}


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--write-lock", action="store_true")
    args = cli.parse_args()
    if args.write_lock:
        files = {p: digest(p) for p in pinned_files()}
        LOCK.write_text(json.dumps({"production_version": PRODUCTION_VERSION, "files": files}, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
        print(f"locked {len(files)} files")
        return
    result = run()
    print(json.dumps(result, indent=1))
    sys.exit(1 if result["problems"] else 0)


if __name__ == "__main__":
    main()
