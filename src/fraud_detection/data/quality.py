"""Data quality and drift reports for validated wallet extracts (aggregates only, no row values).

Quality: completeness per field, observation delay (event -> platform), authentication
coverage, recipient-age availability, currency mix, monthly volume and point-in-time label
states (Phase 9 `label_state`: unknown outcomes stay unknown; immature rows are reported as
such and are never negatives).

Drift: population stability index (PSI) between a reference extract and a new one for amount,
balance share, recipient age, hour of day and field missingness. PSI >= 0.25 is flagged
"investigate", 0.1-0.25 "watch". These are label-free monitoring signals, not performance.
"""
from collections import Counter
from datetime import datetime, timezone
import math

import numpy as np

from src.phase9.data_contract import Outcome, label_state

OPTIONAL = ("device_id", "recipient_created_at", "session_started_at", "session_verified", "authorization_outcome",
            "issuer_response_code", "merchant_category_code", "account_tenure_days", "cohort")


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def quality_report(rows, coverage, as_of):
    n = max(len(rows), 1)
    delays = [(instant(r["observed_at"]) - instant(r["event_time"])).total_seconds() for r in rows]
    states = Counter(label_state(instant(r["event_time"]), r.get("payment_type", "wallet_transfer"),
                                 [Outcome(o["kind"], instant(o["known_at"])) for o in r.get("outcomes", [])], as_of)
                     for r in rows)
    covered = {c["wallet_id"] for c in coverage}
    months = Counter(instant(r["event_time"]).strftime("%Y-%m") for r in rows)
    return {
        "rows": len(rows),
        "completeness": {f: round(sum(r.get(f) is not None for r in rows) / n, 4) for f in OPTIONAL},
        "observation_delay_seconds": ({q: float(np.percentile(delays, q)) for q in (50, 95, 99)} if delays else None),
        "delayed_over_5s_share": round(sum(d > 5 for d in delays) / n, 4),
        "wallets_with_auth_coverage_share": round(len({r["wallet_id"] for r in rows} & covered) / max(len({r["wallet_id"] for r in rows}), 1), 4),
        "currency_mix": dict(Counter(r["currency"] for r in rows)),
        "monthly_volume": dict(sorted(months.items())),
        "label_states": dict(states),
        "labelled_share": round((states["confirmed_fraud"] + states["confirmed_legitimate"]) / n, 4),
        "note": "Unknown, pending and immature outcomes are excluded from performance; they are never counted as legitimate.",
    }


def _values(rows):
    out = {"log_amount": [], "balance_share": [], "recipient_age_days": [], "hour": []}
    for r in rows:
        out["log_amount"].append(math.log10(r["cents"] / 100 + 1))
        out["balance_share"].append(min(r["cents"] / r["balance_cents"], 5) if r["balance_cents"] > 0 else 5)
        if r.get("recipient_created_at"):
            out["recipient_age_days"].append((instant(r["event_time"]) - instant(r["recipient_created_at"])).days)
        out["hour"].append(instant(r["event_time"]).hour)
    return out


def psi(reference, current, bins=10):
    if len(reference) < 20 or len(current) < 20:
        return None
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return 0.0
    ref = np.histogram(np.clip(reference, edges[0], edges[-1]), edges)[0] / len(reference)
    cur = np.histogram(np.clip(current, edges[0], edges[-1]), edges)[0] / len(current)
    ref, cur = np.clip(ref, 1e-4, None), np.clip(cur, 1e-4, None)
    return float(np.sum((cur - ref) * np.log(cur / ref)))


def drift_report(reference_rows, current_rows):
    ref, cur = _values(reference_rows), _values(current_rows)
    result = {}
    for name in ref:
        value = psi(np.array(ref[name], float), np.array(cur[name], float))
        result[name] = {"psi": value, "status": None if value is None else "investigate" if value >= .25 else "watch" if value >= .1 else "stable"}
    for field in OPTIONAL:
        before = sum(r.get(field) is None for r in reference_rows) / max(len(reference_rows), 1)
        after = sum(r.get(field) is None for r in current_rows) / max(len(current_rows), 1)
        result[f"missing_{field}"] = {"reference": round(before, 4), "current": round(after, 4),
                                      "status": "investigate" if abs(after - before) >= .1 else "stable"}
    return result
