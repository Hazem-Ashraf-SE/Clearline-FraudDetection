"""Load simulator seed folders into point-in-time feature frames (research only).

Features come from the Phase 17 engine (`src/phase17/features.py`, unchanged) applied to a
canonicalized extract, plus history-maturity statistics computed under the same causal rules.
Labels, scenario names, recipient kind and late-join flags come from truth.json and are used only
as targets and reporting segments, never as model inputs.
"""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from src.phase17 import features as F

STOPPED = {"HELD", "DECLINED"}


def canonical_auth_events(extract):
    """Deduplicate exact repeats of an authentication event and order events by time.

    A delivery pipeline can repeat or reorder events. Counting a repeated failure twice would
    inflate failed-sign-in features. Events are identical when wallet, device, event time and kind
    match; the earliest observation is kept (later copies cannot make it more available).
    """
    best = {}
    for e in extract.get("auth_events", []):
        key = (e["wallet_id"], e.get("device_id"), e["event_time"], e["kind"])
        if key not in best or F.ts(e["observed_at"]) < F.ts(best[key]["observed_at"]):
            best[key] = e
    events = sorted(best.values(), key=lambda e: (F.ts(e["event_time"]), e["kind"]))
    return {**extract, "auth_events": events}


def history_stats(extract):
    """Per payment: observed approved payments before it and the span they cover (days)."""
    by_wallet = {}
    for p in extract["payments"]:
        by_wallet.setdefault(p["wallet_id"], []).append(p)
    out = {}
    for rows in by_wallet.values():
        rows = sorted(rows, key=lambda p: (F.ts(p["event_time"]), p["id"]))
        for p in rows:
            t = F.ts(p["event_time"])
            seen = [F.ts(q["event_time"]) for q in rows if F.ts(q["event_time"]) < t and F.ts(q["observed_at"]) <= t
                    and q.get("authorization_outcome") == "APPROVED" and F.ts(q["authorization_known_at"]) <= t]
            out[p["id"]] = {"hist_count": float(len(seen)), "hist_span_days": (t - min(seen)) / 86400 if seen else 0.0}
    return pd.DataFrame.from_dict(out, orient="index")


def load_seed(folder):
    folder = Path(folder)
    meta = json.loads((folder / "meta.json").read_text())
    extract = canonical_auth_events(json.loads((folder / "extract.json").read_text()))
    truth = json.loads((folder / "truth.json").read_text())
    production = json.loads((folder / "production.json").read_text())
    frame = F.build(extract).join(history_stats(extract))
    info = pd.DataFrame({p["id"]: {"t": F.ts(p["event_time"]), "wallet": p["wallet_id"], "cents": p["cents"]} for p in extract["payments"]}).T
    frame = frame.join(info)
    frame["seed"] = meta["seed"]
    frame["variant"] = meta.get("variant", "phase17")
    frame["eval_window"] = frame["t"].astype(float) >= F.ts(meta["evaluationStart"])
    frame["label"] = [int(truth[i]["label"] == "fraud") for i in frame.index]
    frame["scenario"] = [truth[i]["scenario"] for i in frame.index]
    frame["recipient_kind"] = [truth[i].get("recipient_kind", "unknown") for i in frame.index]
    frame["sender_joined_late"] = [bool(truth[i].get("sender_joined_late", False)) for i in frame.index]
    frame["prod_status"] = [production[i]["status"] for i in frame.index]
    frame["prod_model_decision"] = [production[i]["modelDecision"] for i in frame.index]
    frame["prod_rules"] = [tuple(production[i]["rules"]) for i in frame.index]
    frame["prod_risk"] = [production[i]["risk"] if production[i]["risk"] is not None else 1.0 for i in frame.index]
    names = list(next(iter(production.values()))["features"].keys())
    for n in names:
        frame[f"p_{n}"] = [production[i]["features"].get(n, np.nan) for i in frame.index]
    frame["wallet"] = frame["wallet"].astype(str) + f"@{meta['seed']}"
    for c in ("t", "cents"):
        frame[c] = frame[c].astype(float)
    return frame, [f"p_{n}" for n in names]


def load(folders):
    frames, prod = [], None
    for folder in folders:
        frame, prod = load_seed(folder)
        frames.append(frame)
    return pd.concat(frames), prod


def segments(frame, tiers):
    """Reporting segments (never model inputs)."""
    large = (frame["amt_vs_median"].fillna(0) >= math.log(5)) | (frame["balance_share"] >= .3)
    return pd.DataFrame({
        "history": tiers,
        "recipient_kind": frame["recipient_kind"],
        "relationship": np.where(frame["rel_n_prior"] > 0, "established", "new"),
        "size": np.where(large, "large_for_customer", "normal_for_customer"),
        "sender": np.where(frame["sender_joined_late"], "joined_during_period", "existing_customer"),
    }, index=frame.index)
