"""Point-in-time feature engine over a Phase 15 contract extract (`wallet-extract-v3`).

Input is the extract only: what an authorized wallet or processor would deliver. Labels, outcome
records and generator truth are never read here (`outcomes` is ignored by construction).

Causal rule, applied to every input:
* another payment q counts for payment p only if q.event_time < p.event_time and
  q.observed_at <= p.event_time (it had reached the platform);
* q's authorization outcome counts only if q.authorization_known_at <= p.event_time;
* an authentication event counts only if its observed_at <= p.event_time;
* recipient creation and session start count only if their *_observed_at <= p.event_time.
Missing stays NaN; nothing is imputed here.

Feature groups and the visibility they require (see FEATURE-AVAILABILITY-AUDIT.md):
  BEHAVIORAL         one wallet's own payments, devices and sign-ins
  RELATIONSHIP       one wallet's history with this recipient + recipient account age
  NETWORK            the recipient's inbound activity from OTHER wallets (processor-wide visibility)
  TEMPORAL           sequence and velocity of the wallet's own attempts
  SHORTCUT_SESSION   session age: a known simulator artefact (batch sign-ins), ablation only
"""
from collections import defaultdict
from datetime import datetime, timezone
import math

import numpy as np
import pandas as pd

BEHAVIORAL = ["log_amount", "balance_share", "hist_n_approved", "amt_vs_median", "amt_robust_z", "amt_pct_rank", "amt_vs_max",
              "hour_dev", "log_min_since_last", "device_known", "device_age_hours", "failed_auth_1h", "failed_auth_24h",
              "reset_hours", "new_device_signin_minutes", "tenure_days"]
RELATIONSHIP = ["rel_n_prior", "rel_age_days", "rel_amt_ratio", "recipient_age_days", "new_recipients_24h"]
NETWORK = ["rcpt_senders_7d", "rcpt_senders_30d", "rcpt_new_rel_share_30d", "rcpt_in_24h", "rcpt_declined_30d",
           "rcpt_new_device_share_30d"]
TEMPORAL = ["attempts_10m", "attempts_1h", "interval_z", "last_amount_ratio", "value_24h_share", "rate_change"]
SHORTCUT_SESSION = ["session_age_minutes"]
ALL = BEHAVIORAL + RELATIONSHIP + NETWORK + TEMPORAL + SHORTCUT_SESSION
CAP_HOURS = 720.0


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()


def _covered(intervals, wallet, t):
    return any(a <= t <= b for a, b in intervals.get(wallet, ()))


def build(extract):
    """Return a DataFrame (index: payment id) with every feature in ALL, computed point in time."""
    pays = []
    for row in extract["payments"]:
        pays.append({"id": row["id"], "wallet": row["wallet_id"], "recipient": row["recipient_id"], "device": row.get("device_id"),
                     "t": ts(row["event_time"]), "obs": ts(row["observed_at"]), "cents": row["cents"], "balance": row["balance_cents"],
                     "outcome": row.get("authorization_outcome"),
                     "outcome_at": ts(row["authorization_known_at"]) if row.get("authorization_known_at") else math.inf,
                     "rcpt_created": ts(row["recipient_created_at"]) if row.get("recipient_created_at") else None,
                     "rcpt_obs": ts(row["recipient_observed_at"]) if row.get("recipient_observed_at") else math.inf,
                     "session": ts(row["session_started_at"]) if row.get("session_started_at") else None,
                     "session_obs": ts(row["session_observed_at"]) if row.get("session_observed_at") else math.inf,
                     "tenure": row.get("account_tenure_days")})
    pays.sort(key=lambda p: (p["t"], p["id"]))
    by_wallet, by_recipient = defaultdict(list), defaultdict(list)
    for p in pays:
        by_wallet[p["wallet"]].append(p)
        by_recipient[p["recipient"]].append(p)
    auth = defaultdict(list)
    for e in extract.get("auth_events", []):
        auth[e["wallet_id"]].append((ts(e["event_time"]), ts(e["observed_at"]), e["kind"], e.get("device_id")))
    for events in auth.values():
        events.sort()
    coverage = defaultdict(list)
    for c in extract.get("auth_coverage", []):
        if ts(c["known_at"]) <= ts(c["end"]) + 86400 * 365:
            coverage[c["wallet_id"]].append((ts(c["start"]), ts(c["end"])))
    rows = {}
    device_known_at, first_relationship = {}, {}    # per payment, as known at its own decision time
    for p in pays:
        f = _wallet_features(p, by_wallet[p["wallet"]], auth[p["wallet"]], coverage)
        device_known_at[p["id"]] = f["device_known"]
        first_relationship[p["id"]] = math.isnan(f["rel_age_days"])
        rows[p["id"]] = f
    for p in pays:
        rows[p["id"]].update(_network_features(p, by_recipient[p["recipient"]], device_known_at, first_relationship))
    frame = pd.DataFrame.from_dict(rows, orient="index")
    return frame[ALL].astype(float)


def _visible(p, others):
    return [q for q in others if q["t"] < p["t"] and q["obs"] <= p["t"] and q["id"] != p["id"]]


def _approved(p, rows):
    return [q for q in rows if q["outcome"] == "APPROVED" and q["outcome_at"] <= p["t"]]


def _wallet_features(p, wallet_rows, auth_events, coverage):
    t = p["t"]
    prior = _visible(p, wallet_rows)
    trusted = _approved(p, prior)
    logs = np.log1p(np.array([q["cents"] / 100 for q in trusted])) if trusted else np.array([])
    log_amount = math.log1p(p["cents"] / 100)
    nan = float("nan")
    median = float(np.median(logs)) if len(logs) else nan
    mad = float(np.median(np.abs(logs - median))) * 1.4826 if len(logs) else nan
    hours = [(datetime.fromtimestamp(q["t"], timezone.utc).hour + 2) % 24 for q in trusted]     # Cairo local hour (UTC+2)
    hour = (datetime.fromtimestamp(t, timezone.utc).hour + 2) % 24
    if hours:
        ref = float(np.median(hours))
        hour_dev = min(abs(hour - ref), 24 - abs(hour - ref))
    else:
        hour_dev = nan
    last = prior[-1] if prior else None
    seen_auth = [e for e in auth_events if e[1] <= t]
    known_devices = {q["device"] for q in trusted if q["device"]}
    device_first = {}
    for e in seen_auth:
        if e[2] == "success" and e[3]:
            device_first.setdefault(e[3], e[0])
    for q in prior:
        if q["device"]:
            device_first[q["device"]] = min(device_first.get(q["device"], q["t"]), q["t"])
    covered = _covered(coverage, p["wallet"], t)
    failures = [e[0] for e in seen_auth if e[2] == "failure"]
    resets = [e[0] for e in seen_auth if e[2] == "password_reset"]
    # A sign-in from a device that had never been seen before that sign-in (ATO precursor).
    first_signin = {}
    for e in seen_auth:
        if e[2] == "success" and e[3] and e[3] not in first_signin:
            first_signin[e[3]] = e[0]
    novel = [s for d, s in first_signin.items() if not any(q["device"] == d and q["t"] < s for q in prior)]
    day = 86400.0
    recent_24h = [q for q in prior if t - q["t"] <= day]
    month = [q for q in prior if t - q["t"] <= 30 * day]
    rel = [q for q in prior if q["recipient"] == p["recipient"]]
    rel_trusted = _approved(p, rel)
    known_recipients_before = {q["recipient"] for q in prior if t - q["t"] > day}
    new_24h = {q["recipient"] for q in recent_24h if q["recipient"] not in known_recipients_before}
    intervals = np.diff([q["t"] for q in prior]) if len(prior) > 2 else np.array([])
    gap = (t - last["t"]) if last else nan
    session_age = (t - p["session"]) / 60 if p["session"] is not None and p["session_obs"] <= t else nan
    rcpt_age = (t - p["rcpt_created"]) / day if p["rcpt_created"] is not None and p["rcpt_obs"] <= t else nan
    return {
        "log_amount": log_amount,
        "balance_share": min(p["cents"] / p["balance"], 5.0) if p["balance"] > 0 else 5.0,
        "hist_n_approved": math.log1p(len(trusted)),
        "amt_vs_median": log_amount - median,
        "amt_robust_z": (log_amount - median) / (mad + .1) if len(logs) else nan,
        "amt_pct_rank": float(np.mean(logs < log_amount)) if len(logs) else nan,
        "amt_vs_max": log_amount - float(logs.max()) if len(logs) else nan,
        "hour_dev": hour_dev,
        "log_min_since_last": math.log1p(gap / 60) if last else nan,
        "device_known": (1.0 if p["device"] in known_devices else 0.0) if p["device"] else nan,
        "device_age_hours": min((t - device_first[p["device"]]) / 3600, CAP_HOURS) if p["device"] and p["device"] in device_first else (0.0 if p["device"] else nan),
        "failed_auth_1h": float(sum(t - 3600 <= x <= t for x in failures)) if covered else nan,
        "failed_auth_24h": float(sum(t - day <= x <= t for x in failures)) if covered else nan,
        "reset_hours": (min((t - max(r for r in resets if r <= t)) / 3600, CAP_HOURS) if any(r <= t for r in resets) else CAP_HOURS) if covered else nan,
        "new_device_signin_minutes": (min((t - max(novel)) / 60, CAP_HOURS * 60) if novel else CAP_HOURS * 60) if covered else nan,
        "tenure_days": float(p["tenure"]) if p["tenure"] is not None else nan,
        "rel_n_prior": math.log1p(len(rel_trusted)),
        "rel_age_days": (t - rel[0]["t"]) / day if rel else nan,
        "rel_amt_ratio": log_amount - float(np.median(np.log1p([q["cents"] / 100 for q in rel_trusted]))) if rel_trusted else nan,
        "recipient_age_days": rcpt_age,
        "new_recipients_24h": float(len(new_24h | ({p["recipient"]} if p["recipient"] not in known_recipients_before else set()))),
        "attempts_10m": float(sum(t - q["t"] <= 600 for q in prior)),
        "attempts_1h": float(sum(t - q["t"] <= 3600 for q in prior)),
        "interval_z": ((math.log1p(gap) - float(np.median(np.log1p(intervals)))) / (float(np.std(np.log1p(intervals))) + .1))
        if last and len(intervals) else nan,
        "last_amount_ratio": log_amount - math.log1p(last["cents"] / 100) if last else nan,
        "value_24h_share": min((p["cents"] + sum(q["cents"] for q in recent_24h)) / p["balance"], 10.0) if p["balance"] > 0 else 10.0,
        "rate_change": (len(recent_24h) + 1) / (len(month) / 30 + .1),
        "session_age_minutes": session_age,
    }


def _network_features(p, inbound, device_known_at, first_relationship):
    t, day = p["t"], 86400.0
    # Other senders only: the current wallet's own history is BEHAVIORAL/RELATIONSHIP information.
    prior = [q for q in _visible(p, inbound) if q["wallet"] != p["wallet"]]
    month = [q for q in prior if t - q["t"] <= 30 * day]
    week = [q for q in prior if t - q["t"] <= 7 * day]
    first_rel = sum(first_relationship[q["id"]] for q in month)
    known = [device_known_at[q["id"]] for q in month if not math.isnan(device_known_at[q["id"]])]
    return {
        "rcpt_senders_7d": float(len({q["wallet"] for q in week})),
        "rcpt_senders_30d": float(len({q["wallet"] for q in month})),
        "rcpt_new_rel_share_30d": first_rel / len(month) if month else float("nan"),
        "rcpt_in_24h": float(sum(t - q["t"] <= day for q in prior)),
        "rcpt_declined_30d": float(sum(q["outcome"] == "DECLINED" and q["outcome_at"] <= t for q in month)),
        "rcpt_new_device_share_30d": float(np.mean([1 - k for k in known])) if known else float("nan"),
    }


def future_invariance(extract, cutoff_iso):
    """Features of payments before the cutoff must not change when everything after it is altered."""
    cutoff = ts(cutoff_iso)
    before = build(extract)
    altered = {**extract, "payments": [dict(p) for p in extract["payments"]]}
    for p in altered["payments"]:
        if ts(p["event_time"]) > cutoff:
            p["cents"] = p["cents"] * 7 + 13
            p["recipient_id"] = "f" * 32
    after = build(altered)
    times = {p["id"]: ts(p["event_time"]) for p in extract["payments"]}
    keep = [i for i in before.index if times[i] <= cutoff]
    return before.loc[keep].equals(after.loc[keep])
