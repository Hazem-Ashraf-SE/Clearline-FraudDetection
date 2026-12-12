"""Non-enforcing shadow adapter for a frozen Phase 17 candidate (research only).

Scores a Phase 15 contract extract (the same input the ingestion layer validates) with one frozen,
hash-verified candidate and returns recommendations marked `enforced: False`. It has no payment,
ledger, database or network access and is imported by no serving module (tests enforce this).

  python -m src.phase17.shadow --candidate D1_single_wallet_xgb --extract <extract.json>
"""
import argparse
import json
from pathlib import Path

from src.phase17 import features as F
from src.phase17 import study


class Phase17Shadow:
    def __init__(self, candidate):
        manifest, models = study.load_frozen()          # verifies FROZEN marker, dev data and model hashes
        if candidate not in models:
            raise KeyError(f"Unknown frozen candidate {candidate}")
        if models[candidate]["kind"] == "xgb+if":
            raise ValueError("The hybrid candidate is not offered for shadow use (12 ms/row, no measured gain)")
        self.name, self.model = candidate, models[candidate]
        self.version = f"phase17:{candidate}:{manifest['candidates'][candidate].get('model_sha256', 'rule')[:12]}"
        self.threshold = self.model["threshold"]

    def score(self, extract):
        frame = F.build(extract)
        scores = study.score_frozen(self.model, frame)
        return [{"payment": pid, "version": self.version, "score": float(s),
                 "recommendation": "FLAG" if s >= self.threshold else "ALLOW", "enforced": False}
                for pid, s in zip(frame.index, scores)]


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--candidate", required=True)
    cli.add_argument("--extract", type=Path, required=True)
    args = cli.parse_args()
    results = Phase17Shadow(args.candidate).score(json.loads(args.extract.read_text(encoding="utf-8")))
    print(json.dumps({"scored": len(results), "flagged": sum(r["recommendation"] == "FLAG" for r in results), "enforced": False}))


if __name__ == "__main__":
    main()
