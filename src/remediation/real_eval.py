"""Read-only evaluation procedure for a future AUTHORIZED wallet extract.

  python -m src.remediation.real_eval --extract <authorized extract.json> --decisions <decisions.json>
         --as-of <ISO time> --out-dir <new folder>

1. Validates and ingests the extract with the Phase 15 pipeline (row quarantine, manifest, quality).
2. Assigns point-in-time label states (Phase 9 `label_state`): unknown stays unknown, immature
   rows are excluded, unreported fraud is never counted as legitimate.
3. Reports coverage first, then metrics on CONFIRMED labels only, for each decision source in
   `decisions.json` ({"<system>": {"<payment id>": "ALLOW"|"STEP_UP"|"HOLD"|"BLOCK"}}).
4. The validation gate can never pass automatically:
     BLOCKED_NOT_AUTHORIZED_REAL_DATA     provenance is not authorized_real (synthetic data cannot close it)
     BLOCKED_INSUFFICIENT_MATURE_LABELS   fewer than MIN_CONFIRMED confirmed fraud or legitimate labels
     EVIDENCE_COLLECTED_PENDING_INDEPENDENT_REVIEW   otherwise; a human validator decides
Nothing is written outside the new output folder; no database, network or payment access.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from src.fraud_detection.data.ingest import ingest
from src.phase9.data_contract import Outcome, label_state

MIN_CONFIRMED = 30
STOP = {"HOLD", "BLOCK"}


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def evaluate(extract_path, out_dir, as_of, decisions=None):
    manifest, _ = ingest(extract_path, out_dir, as_of)
    valid = json.loads((Path(out_dir) / "valid-extract.json").read_text(encoding="utf-8"))
    when = instant(as_of)
    states = {p["id"]: label_state(instant(p["event_time"]), p.get("payment_type", "wallet_transfer"),
                                   [Outcome(o["kind"], instant(o["known_at"])) for o in p.get("outcomes", [])], when)
              for p in valid["payments"]}
    counts = Counter(states.values())
    fraud = {i for i, s in states.items() if s == "confirmed_fraud"}
    legit = {i for i, s in states.items() if s == "confirmed_legitimate"}
    if manifest["provenance_kind"] != "authorized_real":
        gate = "BLOCKED_NOT_AUTHORIZED_REAL_DATA"
    elif len(fraud) < MIN_CONFIRMED or len(legit) < MIN_CONFIRMED:
        gate = "BLOCKED_INSUFFICIENT_MATURE_LABELS"
    else:
        gate = "EVIDENCE_COLLECTED_PENDING_INDEPENDENT_REVIEW"
    result = {"gate_status": gate, "provenance": manifest["provenance_kind"], "authorization_reference": manifest["authorization_reference"],
              "rows_valid": manifest["rows"]["valid"], "rows_quarantined": manifest["rows"]["quarantined"], "label_states": dict(counts),
              "coverage": {"confirmed_share": (len(fraud) + len(legit)) / max(len(states), 1),
                           "unknown_or_immature_share": 1 - (len(fraud) + len(legit)) / max(len(states), 1)},
              "systems": {},
              "caveat": ("Metrics use confirmed labels only. Legitimate payments are rarely confirmed, so disruption on confirmed "
                         "legitimate payments is a biased estimate; measure it by follow-up sampling before any decision.")}
    for system, decided in (decisions or {}).items():
        missing = [i for i in states if i not in decided]
        stopped = {i for i, a in decided.items() if a in STOP}
        result["systems"][system] = {
            "payments_without_decision": len(missing),
            "confirmed_fraud_stopped": len(fraud & stopped) / len(fraud) if fraud else None,
            "confirmed_legit_stopped": len(legit & stopped) / len(legit) if legit else None,
            "confirmed_fraud_n": len(fraud), "confirmed_legit_n": len(legit)}
    with (Path(out_dir) / "real-evaluation.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=1)
    return result


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--extract", type=Path, required=True)
    cli.add_argument("--decisions", type=Path)
    cli.add_argument("--as-of", required=True)
    cli.add_argument("--out-dir", type=Path, required=True)
    args = cli.parse_args()
    decisions = json.loads(args.decisions.read_text(encoding="utf-8")) if args.decisions else None
    print(json.dumps(evaluate(args.extract, args.out_dir, args.as_of, decisions), indent=1))


if __name__ == "__main__":
    main()
