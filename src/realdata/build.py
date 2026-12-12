"""Convert PaySim and IBM TabFormer into the serving feature contract (22 features).

  python -m src.realdata.build --out models/research/realdata-20261122

Features are computed with the project's unchanged causal feature code (`src/features.py`,
UserState): each row only sees the same customer's earlier time buckets, and fraud labels are
never used to build features. Signals a dataset does not contain are NOT invented:

  device, IP address, sign-in location change   -> neutral (always "known"/0); neither dataset has them
  country                                       -> TabFormer merchant state (US state -> "US", otherwise the
                                                   foreign country named); online purchases have no location
                                                   and count as "US". PaySim has no geography ("PS").
  recipient                                     -> PaySim destination account / TabFormer merchant
  recipient age (days)                          -> time since the recipient was first seen in the data
                                                   (an observable proxy for account age), warm-up excluded

Splits are chronological (never random):
  TabFormer  history warm-up 2014 · train 2015-2017 · validation 2018 · test 2019
  PaySim     history warm-up steps 1-168 (7 days) · train 169-480 · validation 481-600 · test 601-743
PaySim CASH_IN rows are deposits into the customer's own account, not payments: they update
"first seen" but are not scored. Rows with a zero amount (PaySim) and refunds (negative TabFormer
amounts) are not payments and are dropped.

PaySim has hourly bins, so exact subhour gaps and rolling one-hour/ten-minute counts are unavailable
and neutralized. Its day count includes only definitely prior buckets within the preceding day.
TabFormer rows sharing a minute are scored before any row in that minute updates history. Neither
source's row order is evidence of event order inside a timestamp bucket.
"""
import argparse
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import pandas as pd

from src.features import FEATURE_ORDER, UserState

ROOT = Path(__file__).resolve().parents[2]
PAYSIM = ROOT / "data/datasets/PaySIM/PS_20174392719_1491204439457_log.csv"
TABFORMER = ROOT / "data/datasets/IBM-TabFormer/card_transaction.v1.csv"
PAYSIM_START = datetime(2017, 1, 2)          # step 1 = Monday 00:00 (PaySim gives hours, not dates)
TAB_CHANNEL = {"Swipe Transaction": "CARD_PRESENT", "Chip Transaction": "CARD_PRESENT", "Online Transaction": "CARD_NOT_PRESENT"}
PAY_CHANNEL = {"TRANSFER": "TRANSFER", "CASH_OUT": "CASH_OUT", "PAYMENT": "MERCHANT_PAYMENT", "DEBIT": "DEBIT"}


def _numeric(series, name, *, integer=False, minimum=None, maximum=None):
    values = pd.to_numeric(series, errors="raise")
    valid = np.isfinite(values)
    if integer:
        valid &= values == np.floor(values)
    if minimum is not None:
        valid &= values >= minimum
    if maximum is not None:
        valid &= values <= maximum
    if not valid.all():
        raise ValueError(f"Invalid {name}: expected finite values in the supported range")
    return values.astype(np.int64) if integer else values


def _known(series, allowed, name):
    if not series.isin(allowed).all():
        raise ValueError(f"Invalid {name}: missing or unsupported value")


def _identifiers(series, name):
    if series.isna().any() or series.astype(str).str.strip().eq("").any():
        raise ValueError(f"Invalid {name}: missing identifier")


def _record_batch(states, events, ts):
    channels = {}
    for user, amount, channel, country, recipient in events:
        states[user].record(amount, ts, channel, country, "device", recipient_id=recipient)
        channels.setdefault(user, set()).add(channel)
    for user, seen in channels.items():
        if len(seen) > 1:
            # Coarse timestamps cannot tell which of the tied channels was last.
            states[user].last_channel = None


def paysim_split(step):
    return np.select([step <= 168, step <= 480, step <= 600], ["warmup", "train", "validation"], "test")


def tabformer_split(year):
    return np.select([year <= 2014, year <= 2017, year == 2018], ["warmup", "train", "validation"], "test")


def build_paysim(path=PAYSIM):
    df = pd.read_csv(path, usecols=["step", "type", "amount", "nameOrig", "nameDest", "isFraud"],
                     dtype={"nameOrig": str, "nameDest": str})
    df["step"] = _numeric(df.step, "PaySim step", integer=True, minimum=1, maximum=743)
    df["amount"] = _numeric(df.amount, "PaySim amount", minimum=0)
    _known(df.type, [*PAY_CHANNEL, "CASH_IN"], "PaySim transaction type")
    _known(df.isFraud, [0, 1], "PaySim fraud label")
    for name in ("nameOrig", "nameDest"):
        _identifiers(df[name], f"PaySim {name}")
    df = df[df.amount > 0]                     # zero-amount rows are not payments (the wallet's minimum is 1 cent)
    df = df.sort_values("step", kind="stable").reset_index(drop=True)
    if df.empty:
        raise ValueError("PaySim has no positive payment rows")
    senders = df.loc[df.type != "CASH_IN", "nameOrig"].value_counts()
    if senders.empty:
        raise ValueError("PaySim has no outgoing payment rows")
    repeat = set(senders.index[senders > 1])
    first_seen = {}
    states = {}
    out = np.zeros((int((df.type != "CASH_IN").sum()), len(FEATURE_ORDER)), dtype=np.float32)
    meta = []
    k = 0
    step_arr, type_arr, amt_arr = df.step.to_numpy(), df.type.to_numpy(), df.amount.to_numpy()
    orig_arr, dest_arr, label_arr = df.nameOrig.to_numpy(), df.nameDest.to_numpy(), df.isFraud.to_numpy()
    previous_step = 0
    pending = []
    pending_records = []
    for step, kind, amount, orig, dest, label in zip(step_arr, type_arr, amt_arr, orig_arr, dest_arr, label_arr):
        if step != previous_step:              # accounts become "seen" only after their step has ended
            if pending_records:
                _record_batch(states, pending_records, PAYSIM_START + timedelta(hours=int(previous_step) - 1))
            for account in pending:
                first_seen.setdefault(account, previous_step)
            pending, pending_records, previous_step = [], [], step
        pending += [orig, dest]
        if kind == "CASH_IN":
            continue
        ts = PAYSIM_START + timedelta(hours=int(step) - 1)
        seen = first_seen.get(dest)
        age = None if seen is None else (step - seen) / 24
        context = dict(recipient_id=dest, recipient_country=None, recipient_age_days=age, ip_address=None,
                       location_change=False, home_country=None, failed_auth_15m=0, session_verified=True)
        state = states.setdefault(orig, UserState()) if orig in repeat else UserState()
        feats = state.features(float(amount), ts, PAY_CHANNEL[kind], "PS", "device", **context)
        feats.update(time_since_prev_txn_min=1440.0, txns_last_10min=0, txns_last_1h=0,
                     recent_small_purchase=0)
        # A bucket exactly 24 hours earlier straddles the rolling-window boundary.
        feats["txns_last_24h"] = sum((ts.replace(tzinfo=attempt.tzinfo) - attempt).total_seconds() < 86400
                                    for attempt, _ in state.attempts)
        if orig in repeat:
            pending_records.append((orig, float(amount), PAY_CHANNEL[kind], "PS", dest))
        out[k] = [feats[f] for f in FEATURE_ORDER]
        meta.append((int(step), kind, int(label)))
        k += 1
    frame = pd.DataFrame(out, columns=FEATURE_ORDER)
    steps = np.array([m[0] for m in meta])
    frame["label"] = [m[2] for m in meta]
    frame["kind"] = [m[1] for m in meta]
    frame["period"] = steps
    frame["event_time"] = int(pd.Timestamp(PAYSIM_START, tz="UTC").timestamp()) + (steps - 1) * 3600
    frame["split"] = paysim_split(steps)
    frame["dataset"] = "paysim"
    return frame


def tabformer_country(state):
    if not isinstance(state, str) or not state:
        return "US"                            # online purchase: no merchant location recorded
    return "US" if len(state) == 2 and state.isupper() else state


def build_tabformer(path=TABFORMER, first_year=2014, last_year=2019):
    if not (2014 <= first_year <= last_year <= 2019):
        raise ValueError("TabFormer build supports the frozen 2014-2019 chronological protocol")
    parts = []
    for chunk in pd.read_csv(path, chunksize=2_000_000, dtype={"Merchant Name": str, "Merchant State": str},
                             usecols=["User", "Year", "Month", "Day", "Time", "Amount", "Use Chip", "Merchant Name",
                                      "Merchant State", "Is Fraud?"]):
        chunk["Year"] = _numeric(chunk.Year, "TabFormer year", integer=True)
        chunk = chunk[(chunk.Year >= first_year) & (chunk.Year <= last_year)].copy()
        if chunk.empty:
            continue
        chunk["User"] = _numeric(chunk.User, "TabFormer user", integer=True, minimum=0)
        _known(chunk["Is Fraud?"], ["Yes", "No"], "TabFormer fraud label")
        _known(chunk["Use Chip"], TAB_CHANNEL, "TabFormer channel")
        _identifiers(chunk["Merchant Name"], "TabFormer merchant")
        chunk["amount"] = _numeric(chunk.Amount.str.replace("$", "", regex=False), "TabFormer amount")
        parts.append(chunk[chunk.amount > 0])  # refunds (negative amounts) are not payments
    if not parts or not any(len(part) for part in parts):
        raise ValueError("TabFormer has no positive payment rows in the requested years")
    df = pd.concat(parts, ignore_index=True)
    if not df.Time.str.fullmatch(r"\d{1,2}:\d{2}", na=False).all():
        raise ValueError("Invalid TabFormer time: expected hour:minute")
    hhmm = df.Time.str.split(":", expand=True).astype(int)
    _numeric(hhmm[0], "TabFormer hour", integer=True, minimum=0, maximum=23)
    _numeric(hhmm[1], "TabFormer minute", integer=True, minimum=0, maximum=59)
    _numeric(df.Month, "TabFormer month", integer=True, minimum=1, maximum=12)
    _numeric(df.Day, "TabFormer day", integer=True, minimum=1, maximum=31)
    df["ts"] = pd.to_datetime(dict(year=df.Year, month=df.Month, day=df.Day, hour=hhmm[0], minute=hhmm[1]))
    df = df.sort_values(["ts", "User"], kind="stable").reset_index(drop=True)
    countries = df["Merchant State"].map(tabformer_country).to_numpy()
    first_seen = {}
    states = {}
    out = np.zeros((len(df), len(FEATURE_ORDER)), dtype=np.float32)
    channel = df["Use Chip"].map(TAB_CHANNEL).to_numpy()
    previous_ts = None
    pending_records = []
    pending_merchants = []
    for k, (user, ts, amount, merchant, country) in enumerate(zip(
            df.User.to_numpy(), df.ts.dt.to_pydatetime(), df.amount.to_numpy(), df["Merchant Name"].to_numpy(), countries)):
        if previous_ts != ts:
            if pending_records:
                _record_batch(states, pending_records, previous_ts)
                for prior_merchant in pending_merchants:
                    first_seen.setdefault(prior_merchant, previous_ts)
            previous_ts, pending_records, pending_merchants = ts, [], []
        seen = first_seen.get(merchant)
        age = None if seen is None else (ts - seen).total_seconds() / 86400
        state = states.setdefault(int(user), UserState())
        feats = state.features(float(amount), ts, channel[k], country, "device",
                                       recipient_id=merchant, recipient_country=country, recipient_age_days=age,
                                       ip_address=None, location_change=False, home_country="US",
                                       failed_auth_15m=0, session_verified=True)
        pending_records.append((int(user), float(amount), channel[k], country, merchant))
        pending_merchants.append(merchant)
        out[k] = [feats[f] for f in FEATURE_ORDER]
    frame = pd.DataFrame(out, columns=FEATURE_ORDER)
    frame["label"] = df["Is Fraud?"].eq("Yes").astype(int).to_numpy()
    frame["kind"] = channel
    frame["period"] = df.Year.to_numpy()
    frame["event_time"] = df.ts.astype("int64").to_numpy() // 1_000_000_000
    frame["split"] = tabformer_split(df.Year.to_numpy())
    frame["dataset"] = "tabformer"
    return frame


def summary(frame):
    return {split: {"rows": int((frame.split == split).sum()), "fraud": int(frame.label[frame.split == split].sum())}
            for split in ("warmup", "train", "validation", "test")}


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare_output(folder):
    folder = Path(folder).resolve()
    research = (ROOT / "models/research").resolve()
    if not folder.is_relative_to(research) or folder == research:
        raise ValueError("Feature output must be a fresh directory under models/research")
    for parent in (folder, *folder.parents):
        if (parent / "FINAL_EVALUATION_STARTED").exists() or (parent / "training-report.json").exists():
            raise ValueError("Finished research is immutable; choose a fresh research directory")
        if parent == research:
            break
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError("Feature output directory is not empty; existing evidence is never overwritten")
    folder.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also rejects two builders racing for the same initially empty directory.
    with (folder / "BUILD_STARTED").open("x", encoding="utf-8") as stream:
        stream.write("Feature build started; failed or completed builds require a fresh directory.\n")
    return folder


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    args.out = prepare_output(args.out)
    report = {}
    sources = {name: {"path": str(path.relative_to(ROOT)), "sha256": digest(path), "bytes": path.stat().st_size}
               for name, path in (("paysim", PAYSIM), ("tabformer", TABFORMER))}
    code = {str(path.relative_to(ROOT)).replace("\\", "/"): digest(path)
            for path in (Path(__file__).resolve(), ROOT / "src/features.py")}
    for name, builder, source in (("paysim", build_paysim, PAYSIM), ("tabformer", build_tabformer, TABFORMER)):
        target = args.out / f"features-{name}.parquet"
        if target.exists():
            raise FileExistsError(f"{target} exists; feature tables are never overwritten")
        begin = time.time()
        frame = builder(source)
        frame.to_parquet(target, index=False)
        report[name] = {"seconds": round(time.time() - begin), **summary(frame)}
        print(name, json.dumps(report[name]), flush=True)
    for name, path in (("paysim", PAYSIM), ("tabformer", TABFORMER)):
        if digest(path) != sources[name]["sha256"]:
            raise RuntimeError(f"{name} source changed during the build")
    for name, value in code.items():
        if digest(ROOT / name) != value:
            raise RuntimeError("Feature-building code changed during the build")
    manifest = {
        "schema_version": 2,
        "final_evaluation_eligible": False,
        "final_evaluation_ineligible_reason": "Public source holdouts already inspected in completed studies; a new output folder does not make them unseen",
        "evidence": "PaySim simulated mobile money and IBM TabFormer synthetic cards; not observed wallet outcomes",
        "feature_order": FEATURE_ORDER, "sources": sources, "code": code,
        "files": {path.name: digest(path) for path in args.out.glob("features-*.parquet")},
        "event_time": "UTC epoch seconds; timestamp bucket, not precise within-bucket event time",
        "assumptions": {
            "tied_timestamps": "Every row sees history from strictly earlier buckets only",
            "paysim": "Hour bins; 10-minute/1-hour counts and recent-small-purchase neutral at 0, gap at 1440; day count excludes ambiguous 24h boundary",
            "tabformer": "Minute bins; merchant country proxy, missing geography defaults to US",
            "missing_signals": "No device, IP, authentication or sign-in location evidence; neutral features are not observed safe behavior",
            "recipient_age": "Time since first observed recipient in a prior bucket, not account creation age",
        },
    }
    for name, payload in (("build-report.json", report), ("build-manifest.json", manifest)):
        with (args.out / name).open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")


if __name__ == "__main__":
    main()
