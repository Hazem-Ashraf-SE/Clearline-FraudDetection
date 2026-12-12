"""Phase 16 label-maturity and unknown-outcome study on a simulated wallet extract.

  python -m src.phase16.labels --sim models/research/phase16-20261121/sim-1601

Runs the Phase 15 ingestion (`src.fraud_detection.data.ingest`) on the exported extract at two
evaluation dates (30 and 120 days after the simulation ends) and compares point-in-time label
states with the generator's hidden truth (`truth.json`, never part of the extract).

It quantifies what a naive evaluation would report if unlabelled payments were treated as
legitimate, against the honest one (confirmed labels only) and the generator truth.
Simulation evidence only.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from src.fraud_detection.data.ingest import ingest
from src.phase9.data_contract import Outcome, label_state

STOPPED = {"HELD", "DECLINED"}


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def rates(pairs):
    """pairs: (is_fraud, stopped). Returns interception of fraud and disruption of legitimate."""
    fraud = [s for f, s in pairs if f]
    legit = [s for f, s in pairs if not f]
    return {"fraud": len(fraud), "legit": len(legit),
            "fraud_interception": sum(fraud) / len(fraud) if fraud else None,
            "legit_disruption": sum(legit) / len(legit) if legit else None}


def study(sim_dir):
    sim_dir = Path(sim_dir)
    extract = json.loads((sim_dir / "extract.json").read_text(encoding="utf-8"))
    truth = json.loads((sim_dir / "truth.json").read_text(encoding="utf-8"))
    end = max(instant(p["event_time"]) for p in extract["payments"])
    result = {"payments": len(extract["payments"]), "truth": dict(Counter(t["label"] for t in truth.values())), "as_of": {}}
    for days in (30, 120):
        as_of = end + timedelta(days=days)
        manifest, quality = ingest(sim_dir / "extract.json", sim_dir / f"ingest-asof-plus{days}d", as_of.isoformat())
        by_truth = defaultdict(Counter)
        naive, honest, actual = [], [], []
        for p in extract["payments"]:
            t = truth[p["id"]]
            state = label_state(instant(p["event_time"]), "wallet_transfer",
                                [Outcome(o["kind"], instant(o["known_at"])) for o in p.get("outcomes", [])], as_of)
            by_truth[t["label"]][state] += 1
            stopped = t["status"] in STOPPED
            actual.append((t["label"] == "fraud", stopped))
            naive.append((state == "confirmed_fraud", stopped))                  # unknown counted as legitimate
            if state in ("confirmed_fraud", "confirmed_legitimate"):
                honest.append((state == "confirmed_fraud", stopped))
        hidden_fraud = sum(n for s, n in by_truth["fraud"].items() if s != "confirmed_fraud")
        result["as_of"][f"+{days}d"] = {
            "quarantined": manifest["rows"]["quarantined"], "evidence_status": manifest["evidence_status"],
            "label_states_by_truth": {k: dict(v) for k, v in by_truth.items()},
            "true_fraud_not_confirmed": hidden_fraud,
            "true_fraud_mislabelled_legitimate": by_truth["fraud"]["confirmed_legitimate"],
            "labelled_share": quality["labelled_share"],
            "metrics": {"generator_truth": rates(actual), "naive_unknown_as_legit": rates(naive),
                        "confirmed_labels_only": rates(honest)},
            "observation_delay_seconds": quality["observation_delay_seconds"],
        }
    with (sim_dir / "label-maturity.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=1)
    return result


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--sim", type=Path, required=True)
    print(json.dumps(study(cli.parse_args().sim), indent=1))


if __name__ == "__main__":
    main()
