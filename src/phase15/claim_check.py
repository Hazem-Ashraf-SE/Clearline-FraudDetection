"""Re-measure the Phase 14 latency claim next to the Phase 15 serving scorer (same process, same rows).

  python -m src.phase15.claim_check --out models/research/phase15-20261121/phase14-claim-check.json

Phase 14 reported 9.5 ms (reference `score_transaction`) and 0.42 ms (`ProductionAdapter.predict_fast`,
one row) with zero decision mismatches. The gateway now uses `FastScorer`, which also builds the full
`RiskResult` (reasons, sub-scores) the API returns. Each path is timed in its own loop over the same
rows, after a warm-up, and decisions and risks are compared against the reference.
"""
import argparse
import json
from pathlib import Path
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def timed(function, rows):
    for row in rows[:200]:
        function(row)                                   # warm-up
    times, outputs = [], []
    for row in rows:
        begin = time.perf_counter()
        outputs.append(function(row))
        times.append((time.perf_counter() - begin) * 1000)
    return {f"p{p}": float(np.percentile(times, p)) for p in (50, 95, 99)}, outputs


def main():
    from src.fraud_detection.adapters.production import ProductionAdapter
    from src.fraud_detection.fast_scoring import FastScorer
    from src.risk_engine import score_transaction
    from tests.test_web_parity import random_vectors
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--rows", type=int, default=10000)
    args = cli.parse_args()
    adapter = ProductionAdapter(ROOT / "models")
    xgb, iso, order, policy, calibration = adapter._xgb, adapter._iso, adapter._order, adapter._policy, adapter._calibration
    scorer = FastScorer(iso)
    rows = random_vectors(np.random.default_rng(1514), args.rows)
    ref_ms, ref = timed(lambda r: score_transaction(r, xgb, iso, order, policy=policy, calibration=calibration), rows)
    adapter_ms, fast14 = timed(lambda r: adapter.predict_fast([r]), rows)
    scorer_ms, fast15 = timed(lambda r: scorer.score(r, xgb, order, policy=policy, calibration=calibration), rows)
    from src.fraud_detection.adapters.production import DECISIONS     # FLAG is reported as REVIEW by adapters
    result = {
        "model_version": adapter.version, "rows": len(rows),
        "reference_score_transaction_ms": ref_ms,
        "phase14_predict_fast_ms": adapter_ms,
        "phase15_fastscorer_ms": scorer_ms,
        "phase14_decision_mismatches": sum(o.recommendation[0] != DECISIONS[r.decision] for o, r in zip(fast14, ref)),
        "phase14_max_risk_difference": float(max(abs(o.probability[0] - r.fraud_risk_score) for o, r in zip(fast14, ref))),
        "phase15_result_mismatches": sum(a.to_dict() != b.to_dict() for a, b in zip(ref, fast15)),
        "phase15_boundary_rechecks": scorer.stats["boundary_rechecks"],
    }
    args.out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
