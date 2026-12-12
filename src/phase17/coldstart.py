"""Cold-start check: frozen candidates applied to ALL weeks of the held-out seeds (post-hoc, no tuning).

  python -m src.phase17.coldstart --out models/research/phase17-20261121/coldstart.json

The study trained and evaluated on the evaluation window only (weeks 5-6, when every customer has
weeks of observed history). This applies the frozen candidates and thresholds to every week and
reports the share of legitimate payments each would flag next to production's actual rate.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from src.phase17 import features as F
from src.phase17.shadow import Phase17Shadow
from src.phase17.study import DATA, FINAL_SEEDS

CANDIDATES = ("C_behavioral_xgb", "D1_single_wallet_xgb", "D_behavioral_recipient_xgb", "E_temporal_xgb", "E_temporal_logistic")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    shadows = {c: Phase17Shadow(c) for c in CANDIDATES}
    rows = []
    for seed in FINAL_SEEDS:
        folder = DATA / f"seed-{seed}"
        extract = json.loads((folder / "extract.json").read_text())
        truth = json.loads((folder / "truth.json").read_text())
        production = json.loads((folder / "production.json").read_text())
        start = F.ts("2026-01-05T00:00:00Z")
        week = {p["id"]: int((F.ts(p["event_time"]) - start) // (7 * 86400)) for p in extract["payments"]}
        scored = {c: {r["payment"]: r["recommendation"] == "FLAG" for r in s.score(extract)} for c, s in shadows.items()}
        for pid, w in week.items():
            if truth[pid]["label"] == "legit":
                rows.append({"week": w, "production": production[pid]["status"] in ("HELD", "DECLINED"), **{c: scored[c][pid] for c in CANDIDATES}})
    frame = pd.DataFrame(rows)
    table = frame.groupby("week").agg(n=("production", "size"), production=("production", "mean"), **{c: (c, "mean") for c in CANDIDATES})
    result = {"evidence": "SIMULATION ONLY; legitimate payments, held-out seeds 1711-1713, frozen thresholds",
              "note": "History before 2026-01-05 is absent from the extract (weeks 0-3 = short observed history)",
              "legit_flag_rate_by_week": json.loads(table.to_json(orient="index"))}
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=1)
    print(table.round(3).to_string())


if __name__ == "__main__":
    main()
