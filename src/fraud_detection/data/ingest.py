"""Ingest an authorized minimized extract: row-level validation, quarantine, manifest, quality and drift.

  python -m src.fraud_detection.data.ingest --input <extract.json> --out-dir <new dir> --as-of <ISO time>
         [--retention-days 395] [--reference <earlier extract.json>]

* Validation reuses the Phase 11 checks row by row, so one bad row is quarantined with a reason
  code instead of rejecting the extract. Quarantine and reports carry the row's SHA-256, never
  its values.
* `manifest.json` records input hash, provenance kind and authorization reference, operator,
  ingestion and retention times, and counts. The output directory must be new (no overwrite).
* `authorized_real` extracts require an authorization reference; `synthetic_fixture` extracts are
  marked as contract tests and their quality numbers are not model evidence.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path

from src.fraud_detection.data.quality import drift_report, quality_report
from src.phase11.real_validation import validate_extract

REASONS = (
    ("Identifiers must be opaque", "identifier_not_pseudonymous"),
    ("Unexpected fields", "unexpected_field"),
    ("Duplicate payment", "duplicate_reference"),
    ("Money must be", "invalid_money"),
    ("Payment must be positive", "invalid_money"),
    ("FX", "invalid_or_future_fx"),
    ("Timestamps require timezone", "timestamp_without_timezone"),
    ("Payment observation predates event", "observation_before_event"),
    ("Authorization outcome needs", "outcome_without_known_at"),
    ("pre-payment outcome", "outcome_before_event"),
    ("Future entity timestamp", "future_or_unobserved_entity_time"),
    ("wallet transfers only", "unsupported_payment_type"),
    ("Phase 9 v2", "invalid_v2_field"),
    ("session verification", "invalid_session_flag"),
    ("cohort", "invalid_cohort"),
    ("currency", "invalid_currency"),
)


def reason(error):
    text = str(error)
    for needle, code in REASONS:
        if needle.lower() in text.lower():
            return code
    return f"invalid_{type(error).__name__}"


def row_hash(row):
    return sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def split_valid(extract):
    """Validate provenance and auth data as a whole, payments row by row (duplicates included)."""
    header = {k: v for k, v in extract.items() if k != "payments"}
    validate_extract({**header, "payments": []})            # provenance, auth events and coverage
    valid, quarantine, seen = [], [], set()
    for row in extract.get("payments", []):
        try:
            validate_extract({"provenance": extract["provenance"], "payments": [row]})
            if row["id"] in seen:
                raise ValueError("Duplicate payment reference")
        except (ValueError, KeyError, TypeError) as error:
            quarantine.append({"row_sha256": row_hash(row), "reason": reason(error) if not isinstance(error, KeyError) else
                               f"missing_field_{error.args[0]}"})
            continue
        seen.add(row["id"])
        valid.append(row)
    return valid, quarantine


def ingest(input_path, out_dir, as_of, retention_days=395, reference_path=None, operator=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)              # never overwrite an earlier ingestion
    raw = Path(input_path).read_bytes()
    extract = json.loads(raw)
    provenance = extract.get("provenance", {})
    if provenance.get("kind") == "authorized_real" and not provenance.get("authorization_reference"):
        raise ValueError("authorized_real extracts require an authorization reference")
    valid, quarantine = split_valid(extract)
    as_of_time = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    quality = quality_report(valid, extract.get("auth_coverage", []), as_of_time)
    drift = None
    if reference_path:
        reference_valid, _ = split_valid(json.loads(Path(reference_path).read_bytes()))
        drift = drift_report(reference_valid, valid)
    now = datetime.now(timezone.utc)
    manifest = {
        "contract": "wallet-extract-v3", "input_sha256": sha256(raw).hexdigest(), "input_bytes": len(raw),
        "provenance_kind": provenance.get("kind"), "authorization_reference": provenance.get("authorization_reference"),
        "evidence_status": "CONTRACT_TEST_ONLY" if provenance.get("kind") == "synthetic_fixture" else "AUTHORIZED_DATA_UNVALIDATED",
        "operator": operator or os.environ.get("USERNAME") or os.environ.get("USER") or "unknown",
        "ingested_at": now.isoformat(), "retain_until": (now + timedelta(days=retention_days)).isoformat(), "as_of": as_of,
        "rows": {"payments": len(extract.get("payments", [])), "valid": len(valid), "quarantined": len(quarantine),
                 "auth_events": len(extract.get("auth_events", []))},
        "quarantine_reasons": dict(Counter(q["reason"] for q in quarantine)),
    }
    for name, payload in (("manifest.json", manifest), ("quarantine.json", quarantine), ("quality.json", quality),
                          *((("drift.json", drift),) if drift is not None else ())):
        with (out_dir / name).open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=1, allow_nan=False)
    with (out_dir / "valid-extract.json").open("x", encoding="utf-8") as stream:
        json.dump({**{k: v for k, v in extract.items() if k != "payments"}, "payments": valid}, stream)
    return manifest, quality


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True)
    cli.add_argument("--out-dir", type=Path, required=True)
    cli.add_argument("--as-of", required=True)
    cli.add_argument("--retention-days", type=int, default=395)
    cli.add_argument("--reference", type=Path)
    args = cli.parse_args()
    manifest, quality = ingest(args.input, args.out_dir, args.as_of, args.retention_days, args.reference)
    print(json.dumps({"manifest": manifest, "label_states": quality["label_states"]}, indent=1))


if __name__ == "__main__":
    main()
