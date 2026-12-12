"""Combine the Phase 16 simulation seeds into one evidence file (simulation evidence only).

  python -m src.phase16.aggregate --root models/research/phase16-20261121 --out models/research/phase16-20261121/aggregate.json
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path

RUNS = ("p2shadow", "p1")


def pooled_scenarios(summaries, run):
    pool = defaultdict(lambda: {"payments": 0, "statuses": defaultdict(int), "attemptedCents": 0, "approvedCents": 0, "rules": defaultdict(int)})
    for s in summaries:
        for name, sc in s["runs"][run]["scenarios"].items():
            p = pool[name]
            p["label"] = sc["label"]
            p["payments"] += sc["payments"]
            p["attemptedCents"] += sc["attemptedCents"]
            p["approvedCents"] += sc["approvedCents"]
            for k, v in sc["statuses"].items():
                p["statuses"][k] += v
            for k, v in sc["rules"].items():
                p["rules"][k] += v
    out = {}
    for name, p in sorted(pool.items(), key=lambda kv: (kv[1]["label"], kv[0])):
        stopped = p["statuses"].get("HELD", 0) + p["statuses"].get("DECLINED", 0)
        out[name] = {"label": p["label"], "payments": p["payments"], "statuses": dict(p["statuses"]), "stopped_share": stopped / p["payments"],
                     "value_approved_share": p["approvedCents"] / p["attemptedCents"] if p["attemptedCents"] else None,
                     "rules": dict(p["rules"])}
    return out


def headline(summaries, run):
    rows = []
    for s in summaries:
        r = s["runs"][run]
        rows.append({"seed": s["seed"], "fraud_payment_interception": r["fraud"]["paymentInterception"],
                     "fraud_value_lost_share": r["fraud"]["approvedCents"] / r["fraud"]["attemptedCents"],
                     "campaigns": r["fraud"]["campaigns"], "campaigns_with_loss": r["fraud"]["campaignsWithLoss"],
                     "loss_share_of_victim_balance": r["fraud"]["lossShareOfVictimBalance"],
                     "legit_disruption": r["legit"]["disruptionRate"], "legit_held": r["legit"]["held"], "legit_declined": r["legit"]["declined"],
                     "legit_scored": r["legit"]["scored"], "customers_disrupted": r["legit"]["customersDisrupted"], "customers": r["legit"]["customers"],
                     "inference_ms": r["inferenceMs"], "shadow": r["shadow"], "locked_legit_sessions": r["lockedLegitSessions"]})
    return rows


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    paths = sorted(args.root.glob("sim-*/summary.json"))
    summaries = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    labels = {p.parent.name: json.loads((p.parent / "label-maturity.json").read_text(encoding="utf-8"))
              for p in paths if (p.parent / "label-maturity.json").exists()}
    result = {"evidence": "SIMULATION ONLY: generated labels and behaviours; not real-world performance",
              "seeds": [s["seed"] for s in summaries],
              "non_enforcement": {s["seed"]: s["nonEnforcement"] for s in summaries},
              "feature_audit": {s["seed"]: s["featureAudit"] for s in summaries},
              "identities": {s["seed"]: {run: s["runs"][run]["identity"] for run in s["runs"]} for s in summaries},
              "headline": {run: headline(summaries, run) for run in RUNS},
              "scenarios": {run: pooled_scenarios(summaries, run) for run in RUNS},
              "labels": labels}
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=1)
    print(json.dumps({run: [{k: v for k, v in h.items() if k not in ("shadow", "inference_ms")} for h in result["headline"][run]] for run in RUNS}, indent=1))


if __name__ == "__main__":
    main()
