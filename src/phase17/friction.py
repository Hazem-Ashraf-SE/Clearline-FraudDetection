"""Post-hoc customer-friction tiers with FROZEN models and FROZEN thresholds (no selection, no tuning).

  python -m src.phase17.friction --out models/research/phase17-20261121/friction-tiers.json

Research-only decision alternatives on the already-evaluated held-out seeds:
  DECLINE  score >= threshold at a 0.25% legitimate budget
  HOLD     score >= threshold at a 0.5% budget
  VERIFY   score >= threshold at a 1% budget   (step-up verification, a research alternative)
  ALLOW    otherwise
compared with the production decision per scenario. Also records process memory after loading
and scoring all candidates. Simulation evidence only; production policy is unchanged.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from src.phase14.performance import peak_rss_mb
from src.phase17 import study

TIERS = (("DECLINE", "0.0025"), ("HOLD", "0.005"), ("VERIFY", "0.01"))


def tiers(scores, thresholds):
    out = np.full(len(scores), "ALLOW", dtype=object)
    for name, budget in reversed(TIERS):
        out[scores >= thresholds[budget]] = name
    return out


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    before = peak_rss_mb()
    _, models = study.load_frozen()
    frame = study.load(study.FINAL_SEEDS)
    result = {"evidence": "SIMULATION ONLY; post-hoc on held-out seeds with frozen models and thresholds", "candidates": {},
              "production": {s: dict(frame.loc[frame.scenario == s, "prod_status"].value_counts()) for s in sorted(frame.scenario.unique())}}
    for name in ("C_behavioral_xgb", "D1_single_wallet_xgb", "E_temporal_xgb", "E_temporal_logistic"):
        m = models[name]
        t = tiers(study.score_frozen(m, frame), m["thresholds_at_budget"])
        result["candidates"][name] = {s: {k: int(v) for k, v in zip(*np.unique(t[(frame.scenario == s).to_numpy()], return_counts=True))}
                                      for s in sorted(frame.scenario.unique())}
    result["peak_rss_mb"] = {"before_loading": before, "after_loading_and_scoring": peak_rss_mb()}
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=1, default=int)
    for scen in ("F_app_scam_moderate", "F_seasoned_mule", "L_large_known_recipient", "L_new_seller", "L_seller_repeat_buyer",
                 "L_password_reset", "L_new_phone", "L_gift_new_recipient"):
        print(f"{scen:26s} prod {result['production'][scen]} | " + " | ".join(f"{n.split('_')[0]} {result['candidates'][n][scen]}" for n in result["candidates"]))
    print(result["peak_rss_mb"])


if __name__ == "__main__":
    main()
