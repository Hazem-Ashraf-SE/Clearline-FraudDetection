"""Repository inventory and hash snapshots (Phase 14).

  python -m src.phase14.inventory snapshot --out models/research/phase14-20261121/baseline-hashes.json
  python -m src.phase14.inventory compare  --before <snapshot> --out <diff.json>

Covers every file outside .venv, node_modules, data/external and caches. Used to prove which
files a change touched and that protected artifacts stayed byte-identical.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".venv", "node_modules", "__pycache__", ".pytest_cache", ".git"}
SKIP_PREFIXES = ("data/external/",)
PROTECTED_PREFIXES = ("models/", "src/", "app/", "web/serving-model", "data/generate_dataset.py", "docs/AI-MODEL-PHASE",
                      "docs/phase13/")


def files():
    for path in sorted(ROOT.rglob("*")):
        relative = path.relative_to(ROOT).as_posix()
        if (path.is_file() and not SKIP_DIRS.intersection(path.relative_to(ROOT).parts)
                and not relative.startswith(SKIP_PREFIXES)):
            yield relative, path


def snapshot():
    return {relative: sha256(path.read_bytes()).hexdigest() for relative, path in files()}


def compare(before):
    now = snapshot()
    changed = sorted(p for p in before if p in now and now[p] != before[p])
    removed = sorted(p for p in before if p not in now)
    added = sorted(p for p in now if p not in before)
    protected = [p for p in changed + removed if p.startswith(PROTECTED_PREFIXES)]
    return {"files_before": len(before), "files_now": len(now), "changed": changed, "removed": removed, "added": added,
            "protected_changed_or_removed": protected}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=("snapshot", "compare"))
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--before", type=Path)
    args = cli.parse_args()
    result = snapshot() if args.action == "snapshot" else compare(json.loads(args.before.read_text(encoding="utf-8")))
    args.out.write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    print(len(result) if args.action == "snapshot" else {k: (len(v) if isinstance(v, list) else v) for k, v in result.items()})


if __name__ == "__main__":
    main()
