"""Read-only Phase 9 contract adapter and temporal validation. No training or payment APIs.

Input is an authorized minimized JSON extract, never a database connection. Identifiers must
already be opaque HMAC pseudonyms. Labels never participate in feature construction.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from src.phase9.data_contract import MATURITY_DAYS, Outcome, label_state, validate_v2

ROOT = Path(__file__).resolve().parents[2]
ID = re.compile(r"^[a-f0-9]{16,64}$")
PAYMENT_FIELDS = {"id", "wallet_id", "recipient_id", "device_id", "event_time", "observed_at", "cents", "currency",
                  "balance_cents", "recipient_created_at", "recipient_observed_at", "session_started_at", "session_observed_at",
                  "session_verified", "authorization_outcome", "authorization_known_at", "issuer_response_code",
                  "merchant_category_code", "account_tenure_days", "payment_type", "outcomes", "fx", "cohort"}
AUTH_FIELDS = {"wallet_id", "device_id", "event_time", "observed_at", "kind"}
OUTCOMES = {"confirmed_fraud", "confirmed_legitimate", "investigation_opened", "chargeback", "dispute_won"}


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamps require timezone offsets")
    return parsed.astimezone(timezone.utc)


def allowed(row, fields):
    if set(row) - fields:
        raise ValueError("Unexpected fields in minimized extract")


def opaque(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("Identifiers must be opaque hex pseudonyms (16–64 characters)")
    return value


def cents(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 10**12:
        raise ValueError("Money must be non-negative integer cents within the offline contract limit")
    return value


def normalize(row):
    value, balance = cents(row["cents"]), cents(row["balance_cents"])
    if value == 0:
        raise ValueError("Payment must be positive")
    currency = row["currency"]
    if currency == "USD":
        return value, balance
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Invalid currency")
    quote = row.get("fx")
    if not quote or set(quote) != {"usd_per_unit", "effective_at", "known_at"} or not isinstance(quote["usd_per_unit"], str):
        raise ValueError("Non-USD payments need an authorized point-in-time FX quote")
    if max(instant(quote["effective_at"]), instant(quote["known_at"])) > instant(row["event_time"]):
        raise ValueError("Future FX quote would leak information")
    try:
        rate = Decimal(quote["usd_per_unit"])
    except InvalidOperation as error:
        raise ValueError("Invalid FX rate") from error
    if not rate.is_finite() or rate <= 0 or rate > Decimal("1000000"):
        raise ValueError("Invalid FX rate")
    converted = tuple(int((Decimal(n) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)) for n in (value, balance))
    if converted[0] < 1 or max(converted) > 10**12:
        raise ValueError("FX-normalized cents outside the supported range")
    return converted


def validate_extract(extract):
    allowed(extract, {"provenance", "payments", "auth_events", "auth_coverage"})
    provenance = extract["provenance"]
    allowed(provenance, {"kind", "authorization_reference", "description"})
    if provenance.get("kind") not in {"synthetic_fixture", "authorized_real"}:
        raise ValueError("Declare synthetic_fixture or authorized_real provenance")
    if provenance["kind"] == "authorized_real" and not provenance.get("authorization_reference"):
        raise ValueError("Real extracts require an authorization reference")
    seen = set()
    for row in extract["payments"]:
        allowed(row, PAYMENT_FIELDS)
        for key in ("id", "wallet_id", "recipient_id"):
            opaque(row[key])
        if row.get("device_id") is not None:
            opaque(row["device_id"])
        if row["id"] in seen:
            raise ValueError("Duplicate payment reference")
        seen.add(row["id"])
        if row.get("payment_type", "wallet_transfer") != "wallet_transfer":
            raise ValueError("This Phase 11 scorer supports wallet transfers only")
        if validate_v2(row):
            raise ValueError("Phase 9 v2 contract fields are invalid")
        if row.get("session_verified") is not None and type(row["session_verified"]) is not bool:
            raise ValueError("Invalid session verification")
        if row.get("cohort", "unknown") not in {"consumer", "business", "unknown"}:
            raise ValueError("Use an approved coarse cohort")
        if instant(row["observed_at"]) < instant(row["event_time"]):
            raise ValueError("Payment observation predates event")
        normalize(row)
        if row.get("authorization_outcome") is not None:
            if "authorization_known_at" not in row or instant(row["authorization_known_at"]) < instant(row["event_time"]):
                raise ValueError("Authorization outcome needs a causal known_at timestamp")
        for outcome in row.get("outcomes", []):
            allowed(outcome, {"kind", "known_at"})
            if outcome["kind"] not in OUTCOMES or instant(outcome["known_at"]) < instant(row["event_time"]):
                raise ValueError("Invalid or pre-payment outcome")
        for time_field, observed_field in (("recipient_created_at", "recipient_observed_at"), ("session_started_at", "session_observed_at")):
            if row.get(time_field) is not None:
                if observed_field not in row or instant(row[time_field]) > instant(row["event_time"]):
                    raise ValueError("Future entity timestamp or missing availability timestamp")
                instant(row[observed_field])
    for row in extract.get("auth_events", []):
        allowed(row, AUTH_FIELDS)
        opaque(row["wallet_id"])
        if row.get("device_id") is not None:
            opaque(row["device_id"])
        if row["kind"] not in {"failure", "success", "password_reset", "mfa_success", "mfa_failure"}:
            raise ValueError("Invalid authentication kind")
        if instant(row["observed_at"]) < instant(row["event_time"]):
            raise ValueError("Authentication observation predates event")
    for row in extract.get("auth_coverage", []):
        allowed(row, {"wallet_id", "start", "end", "known_at"})
        opaque(row["wallet_id"])
        if instant(row["end"]) < instant(row["start"]) or instant(row["known_at"]) < instant(row["end"]):
            raise ValueError("Invalid authentication coverage interval")


def build_cases(extract, cutoff, as_of, embargo_days=60):
    """Train labels are known by cutoff; test labels by as_of. Strict earlier-event history."""
    validate_extract(extract)
    cutoff, as_of = instant(cutoff), instant(as_of)
    if as_of <= cutoff or embargo_days < 0:
        raise ValueError("Invalid temporal split or embargo")
    cases, metadata, quality = [], [], Counter()
    payments = sorted(extract["payments"], key=lambda row: (instant(row["event_time"]), row["id"]))
    normalized = {row["id"]: normalize(row) for row in payments}
    for row in payments:
        event = instant(row["event_time"])
        if event > as_of:
            quality["future_events_excluded"] += 1
            continue
        if instant(row["observed_at"]) > event:
            quality["late_events_not_scored"] += 1
            continue
        part = "train" if event < cutoff - timedelta(days=embargo_days) else "test" if event >= cutoff else "embargo"
        label_as_of = cutoff if part == "train" else as_of
        state = label_state(event, "wallet_transfer", [Outcome(o["kind"], instant(o["known_at"])) for o in row.get("outcomes", [])], label_as_of)
        mature = label_as_of - event >= timedelta(days=MATURITY_DAYS["wallet_transfer"])
        eligible = part != "embargo" and mature and state in {"confirmed_fraud", "confirmed_legitimate"}
        past = []
        for previous in payments:
            previous_time = instant(previous["event_time"])
            if previous["wallet_id"] != row["wallet_id"] or previous_time >= event or instant(previous["observed_at"]) >= event:
                continue
            outcome_known = previous.get("authorization_known_at") is not None and instant(previous["authorization_known_at"]) < event
            # Labels and future chargebacks never change what was trusted at the time.
            approved = outcome_known and previous.get("authorization_outcome") == "APPROVED"
            past.append({"at": int(previous_time.timestamp() * 1000), "cents": normalized[previous["id"]][0],
                         "device": previous.get("device_id"), "recipient": previous["recipient_id"], "country": None,
                         "ip": None, "channel": "TRANSFER", "learn": int(approved and previous.get("session_verified") is True)})
        age = None
        if row.get("recipient_created_at") and instant(row["recipient_observed_at"]) <= event:
            age = (event - instant(row["recipient_created_at"])).days
        auth = {}
        start = instant(row["session_started_at"]) if row.get("session_started_at") and instant(row["session_observed_at"]) <= event else None
        coverage = start is not None and any(c["wallet_id"] == row["wallet_id"] and instant(c["start"]) <= start - timedelta(hours=1)
                    and instant(c["end"]) >= event and instant(c["known_at"]) <= event for c in extract.get("auth_coverage", []))
        if coverage:
            known = [a for a in extract.get("auth_events", []) if a["wallet_id"] == row["wallet_id"]
                     and instant(a["event_time"]) < event and instant(a["observed_at"]) <= event]
            resets = [instant(a["event_time"]) for a in known if a["kind"] == "password_reset"]
            reset_coverage = any(c["wallet_id"] == row["wallet_id"] and instant(c["start"]) <= event - timedelta(days=30)
                                 and instant(c["end"]) >= event and instant(c["known_at"]) <= event for c in extract.get("auth_coverage", []))
            auth = {"failedBeforeSession": sum(a["kind"] == "failure" and start - timedelta(hours=1) <= instant(a["event_time"]) <= start for a in known),
                    "credentialChangeHours": (event - max(resets)).total_seconds() / 3600 if resets else None if reset_coverage else -1,
                    "sessionAgeMinutes": (event - start).total_seconds() / 60}
        value, balance = normalized[row["id"]]
        payment = {"at": int(event.timestamp() * 1000), "cents": value, "recipient": row["recipient_id"],
                   "device": row.get("device_id"), "channel": "TRANSFER", "country": None, "ip": None,
                   "verified": row.get("session_verified") is True, "recipientAge": age}
        context = {"at": payment["at"], "cents": value, "balance": balance, "recipient": payment["recipient"], "recipientAge": age, "auth": auth}
        cases.append({"reference": row["id"], "payment": payment, "history": past, "context": context})
        metadata.append({"reference": row["id"], "partition": part, "label_state": state, "mature": mature, "eligible": eligible,
                         "label": int(state == "confirmed_fraud") if eligible else None, "cents_usd": value,
                         "cohort": row.get("cohort", "unknown"), "currency": row["currency"], "event_time": event.isoformat()})
        quality[f"label_{state}"] += 1
        quality["eligible_labels"] += int(eligible)
        quality["embargo_excluded"] += int(part == "embargo")
        for field in ("authorization_outcome", "issuer_response_code", "merchant_category_code", "account_tenure_days", "device_id"):
            quality[f"missing_{field}"] += int(row.get(field) is None)
        quality["missing_auth_coverage"] += int(not coverage)
        quality["missing_recipient_age"] += int(age is None)
    return cases, metadata, dict(quality)


def evaluate_rows(rows):
    """Only mature confirmed labels; never score unlabelled outcomes as negatives."""
    eligible = [r for r in rows if r["eligible"]]
    if not eligible:
        return {"eligible": 0, "excluded": len(rows), "systems": {}}
    from src.phase11.audit import metrics
    base = [{"label": r["label"], "cents": r["cents_usd"]} for r in eligible]
    return {"eligible": len(eligible), "excluded": len(rows) - len(eligible), "systems": {
        name: metrics(base, [r[key] for r in eligible], [r["challengerProbability"] for r in eligible] if name == "challenger" else None)
        for name, key in (("model", "modelDecision"), ("live_policy", "liveDecision"), ("challenger", "challengerDecision"))}}


def validate_file(input_path, out, cutoff, as_of, embargo_days=60):
    raw = Path(input_path).read_bytes()
    extract = json.loads(raw)
    cases, metadata, quality = build_cases(extract, cutoff, as_of, embargo_days)
    result = subprocess.run(["node", "web/real-validation.mjs"], input=json.dumps(cases), text=True,
                            capture_output=True, cwd=ROOT, check=True, timeout=180)
    scores = json.loads(result.stdout)
    if [r["reference"] for r in scores] != [r["reference"] for r in metadata]:
        raise ValueError("Scoring references differ")
    joined = [{**meta, **score} for meta, score in zip(metadata, scores)]
    source_names = ("src/phase11/real_validation.py", "src/phase9/data_contract.py", "web/real-validation.mjs")
    report = {"provenance_kind": extract["provenance"]["kind"], "input_sha256": sha256(raw).hexdigest(),
              "adapter_sources_sha256": {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in source_names},
              "cutoff": cutoff, "as_of": as_of, "embargo_days": embargo_days, "quality": quality,
              "partitions": {part: evaluate_rows([r for r in joined if r["partition"] == part]) for part in ("train", "test")},
              "test_cohorts": {cohort: evaluate_rows([r for r in joined if r["partition"] == "test" and r["cohort"] == cohort]) for cohort in sorted({r["cohort"] for r in joined})},
              "test_currency_cohorts": {currency: evaluate_rows([r for r in joined if r["partition"] == "test" and r["currency"] == currency]) for currency in sorted({r["currency"] for r in joined})},
              "rows": joined, "limitations": ["Read-only offline validation; no fitting, tuning or promotion", "Source authorization is an operator attestation, not verified by this program",
                  "Require immutable snapshots and a fresh untouched holdout after development", "Cohort samples need independent confidence intervals and risk approval",
                  "Current authorization outcome, issuer code and all labels are excluded from current-event features"]}
    out = Path(out)
    # Exclusive creation prevents silently replacing an already inspected evaluation.
    with out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    return report


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cutoff", required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--embargo-days", type=int, default=60)
    args = parser.parse_args()
    report = validate_file(args.input, args.out, args.cutoff, args.as_of, args.embargo_days)
    print(json.dumps({"provenance": report["provenance_kind"], "quality": report["quality"], "partitions": report["partitions"]}, indent=2))
