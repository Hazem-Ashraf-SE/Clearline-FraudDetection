"""Compare the full wallet (model + unchanged policy) before and after a model replacement.

  python -m src.realdata.wallet_compare --before <sim folder> --after <sim folder> --out <file.json>

Both folders come from `node web/sim-remediation.mjs` with the same seed and variant, so the same
customers and attacks meet the real ledger. Labels come from the simulation (SIMULATION EVIDENCE ONLY).
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path

STOPPED = {"HELD", "DECLINED"}


def summarize(folder):
    truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
    production = json.loads((folder / "production.json").read_text(encoding="utf-8"))
    extract = {p["id"]: p for p in json.loads((folder / "extract.json").read_text(encoding="utf-8"))["payments"]}
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    by = defaultdict(lambda: {"payments": 0, "held": 0, "declined": 0, "approved": 0, "cents": 0, "cents_approved": 0})
    for pid, t in truth.items():
        status = production[pid]["status"]
        s = by[(t["label"], t["scenario"])]
        s["payments"] += 1
        s["held"] += status == "HELD"
        s["declined"] += status == "DECLINED"
        s["approved"] += status == "APPROVED"
        s["cents"] += extract[pid]["cents"]
        s["cents_approved"] += extract[pid]["cents"] if status == "APPROVED" else 0
    totals = {}
    for label in ("fraud", "legit"):
        rows = [v for (lab, _), v in by.items() if lab == label]
        n = sum(r["payments"] for r in rows)
        totals[label] = {"payments": n, "held": sum(r["held"] for r in rows), "declined": sum(r["declined"] for r in rows),
                         "stopped_share": sum(r["held"] + r["declined"] for r in rows) / max(n, 1),
                         "value_approved_share": sum(r["cents_approved"] for r in rows) / max(sum(r["cents"] for r in rows), 1)}
    return {"seed": meta["seed"], "identity": meta["identity"], "totals": totals,
            "by_scenario": {f"{lab}:{sc}": v for (lab, sc), v in sorted(by.items())}}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--before", type=Path, required=True)
    cli.add_argument("--after", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    result = {"evidence": "SIMULATION ONLY: same seed and plan through the real wallet code; labels from the simulator",
              "before": summarize(args.before), "after": summarize(args.after)}
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=1)
    for side in ("before", "after"):
        t = result[side]["totals"]
        print(side, result[side]["identity"], "| fraud stopped", f"{t['fraud']['stopped_share']:.3f}",
              "value lost", f"{t['fraud']['value_approved_share']:.3f}", "| legit disrupted", f"{t['legit']['stopped_share']:.4f}",
              f"(held {t['legit']['held']}, declined {t['legit']['declined']} of {t['legit']['payments']})")
    keys = sorted(set(result["before"]["by_scenario"]) | set(result["after"]["by_scenario"]))
    for key in keys:
        b, a = result["before"]["by_scenario"].get(key), result["after"]["by_scenario"].get(key)
        fmt = lambda s: "—" if not s else f"{s['payments']:5d}: held {s['held']:3d} declined {s['declined']:3d}"  # noqa: E731
        print(f"  {key:36s} before {fmt(b)} | after {fmt(a)}")


if __name__ == "__main__":
    main()
