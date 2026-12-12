"""Authentic external schemas; no wallet feature synthesis or serving imports."""
from pathlib import Path
import json
import shutil
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from .acquire import ROOT, RAW, RESEARCH, SOURCES, digest

PROCESSED = ROOT / "data/external/phase13-20261121/processed"
NAMES = ("ulb", "elliptic", "baf", "paysim", "aml_small")
SEED = 131121


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as out:
        json.dump(json_safe(obj), out, indent=2, allow_nan=False, default=str)


def json_safe(obj):
    if isinstance(obj, np.generic): obj = obj.item()
    if isinstance(obj, float) and not np.isfinite(obj): return {"nonfinite_sentinel": str(obj)}
    if isinstance(obj, dict): return {str(k): json_safe(v) for k,v in obj.items()}
    if isinstance(obj, (list, tuple)): return [json_safe(v) for v in obj]
    return obj


def repair_csv_manifest():
    """Keep the downloaded bytes; record content, not the erroneous ZIP suffix."""
    path = RAW / "aml_small/source.zip"
    target = RAW / "aml_small/manifest-validated-csv.json"
    if target.exists():
        return
    with path.open("rb") as stream:
        header = stream.readline().decode().strip()
    if path.stat().st_size != 475664283 or not header.startswith("Timestamp,From Bank,Account,To Bank,Account,"):
        raise ValueError("IBM single-file response does not match publisher metadata")
    write_json(target, {"source_url": SOURCES["aml_small"][0], "downloaded_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(), "sha256": digest(path), "bytes": path.stat().st_size, "content": "CSV (original source.zip filename preserved)", "license": SOURCES["aml_small"][1], "provenance": "SIMULATED", "approved_use": "local academic noncommercial research, no redistribution", "schema_header": header, "validation": "CSV header and size match publisher file metadata; original ZIP parser failure preserved"})


def source_path(name):
    if name == "ulb": return RAW / "ulb/creditcard.csv"
    if name == "elliptic": return RAW / "elliptic/elliptic_bitcoin_dataset/elliptic_txs_features.csv"
    if name == "baf": return RAW / "baf/Base.csv"
    if name == "paysim": return next((RAW / "paysim").glob("PS*.csv"))
    if name == "aml_small": return RAW / "aml_small/source.zip"
    raise ValueError(name)


def row_hash(frame):
    return pd.util.hash_pandas_object(frame, index=False).to_numpy(dtype="uint64")


def adapt(name, frame):
    if name == "ulb":
        return frame.drop(columns=["Time", "Class"]), frame.Class.astype(int), frame.Time.to_numpy(), np.full(len(frame), ""), np.full(len(frame), ""), frame.Amount.to_numpy()
    if name == "elliptic":
        # 93 local features only; 72 pre-aggregated neighborhood features excluded.
        return frame.loc[:, list(range(2, 95))].rename(columns=lambda x: f"local_{x-2}"), frame.label.astype(int), frame[1].to_numpy(), frame[0].astype(str).to_numpy(), np.full(len(frame), ""), np.full(len(frame), np.nan)
    if name == "baf":
        return frame.drop(columns=["fraud_bool", "month"]), frame.fraud_bool.astype(int), frame.month.to_numpy(), np.full(len(frame), ""), np.full(len(frame), ""), np.full(len(frame), np.nan)
    if name == "paysim":
        # Post-transaction balances and simulator fraud flags are not admissible.
        return frame[["type", "amount"]], frame.isFraud.astype(int), frame.step.to_numpy(), frame.nameOrig.to_numpy(), frame.nameDest.to_numpy(), frame.amount.to_numpy()
    if name == "aml_small":
        x = frame[["Amount Received", "Receiving Currency", "Amount Paid", "Payment Currency", "Payment Format"]]
        time = pd.to_datetime(frame.Timestamp).astype("int64").to_numpy() / 1e9
        return x, frame["Is Laundering"].astype(int), time, (frame["From Bank"].astype(str)+":"+frame.Account.astype(str)).to_numpy(), (frame["To Bank"].astype(str)+":"+frame["Account.1"].astype(str)).to_numpy(), np.full(len(frame), np.nan)
    raise ValueError(name)


def partition(name, time, cuts=None):
    if name == "elliptic": cuts = [25, 30, 34, 39]
    elif name == "baf": cuts = [3, 4, 5, 6]
    elif name == "paysim": cuts = [400, 500, 560, 620]
    if cuts is None: raise ValueError("Feature-only time quantiles required")
    return np.searchsorted(cuts, time, side="left")


def processed_path(name):
    return PROCESSED / name / "validated-csv" if name == "aml_small" else PROCESSED / name


def prepare(name):
    destination = processed_path(name)
    destination.mkdir(parents=True, exist_ok=False)
    path = source_path(name)
    rate = {"ulb": 1., "elliptic": 1., "baf": .2, "paysim": .035, "aml_small": .045}[name]
    rows = missing = 0
    counts, missing_cols, minima, maxima = {}, {}, {}, {}
    samples, record_hashes = [], []
    header = None if name == "elliptic" else "infer"
    labels = None
    if name == "elliptic":
        table = pd.read_csv(path.with_name("elliptic_txs_classes.csv"))
        labels = table.set_index("txId")["class"].map({"1": 1, "2": 0})
    for chunk in pd.read_csv(path, chunksize=60000, header=header, compression=None):
        rows += len(chunk)
        record_hashes.append(row_hash(chunk))
        for c, v in chunk.isna().sum().items(): missing_cols[str(c)] = missing_cols.get(str(c), 0) + int(v)
        for c in chunk.select_dtypes(include=np.number):
            lo, hi = float(chunk[c].min()), float(chunk[c].max())
            if np.isfinite(lo): minima[str(c)] = min(minima.get(str(c), lo), lo)
            if np.isfinite(hi): maxima[str(c)] = max(maxima.get(str(c), hi), hi)
        if name == "elliptic":
            chunk["label"] = chunk[0].map(labels)
            lab = chunk.label.fillna(-1).astype(int)
        else:
            lab = chunk[{"ulb": "Class", "baf": "fraud_bool", "paysim": "isFraud", "aml_small": "Is Laundering"}[name]].astype(int)
        for k, v in lab.value_counts().items(): counts[str(k)] = counts.get(str(k), 0) + int(v)
        # Row-identity sampling is independent of labels, features and outcomes.
        ids = np.arange(rows-len(chunk), rows, dtype=np.uint64)
        hashes = (ids + np.uint64(SEED)) * np.uint64(11400714819323198485)
        selected = hashes.astype(np.float64) / np.iinfo(np.uint64).max < rate
        if name == "elliptic": selected &= lab.to_numpy() >= 0
        chosen = chunk.loc[selected].copy()
        chosen["_row"] = ids[selected]
        samples.append(chosen)
    hashes = np.concatenate(record_hashes)
    duplicates = len(hashes) - len(np.unique(hashes))
    frame = pd.concat(samples, ignore_index=True)
    # Deduplicate identical raw records, not identical sparse model features.
    identity = row_hash(frame.drop(columns="_row"))
    unique = ~pd.Series(identity).duplicated().to_numpy()
    sampled_duplicates = int((~unique).sum())
    frame = frame.loc[unique].reset_index(drop=True)
    x, y, times, orig, dest, amount = adapt(name, frame)
    cuts = np.quantile(times, [.55, .65, .75, .85]).tolist() if name in ("ulb", "aml_small") else None
    parts = partition(name, times, cuts)
    x.columns = x.columns.astype(str)
    meta = pd.DataFrame({"y": np.asarray(y), "time": times, "origin": orig, "recipient": dest, "amount": amount, "row": frame._row.to_numpy(), "partition": parts})
    # Customer/recipient stress reservation is fixed by actual entity identity.
    if name in ("paysim", "aml_small"):
        origin_stress = row_hash(meta[["origin"]]) % 5 == 0
        recipient_stress = row_hash(meta[["recipient"]]) % 5 == 0
        meta["origin_stress"] = origin_stress
        meta["recipient_stress"] = recipient_stress
        meta["development_eligible"] = ~(origin_stress | recipient_stress)
    else:
        meta["origin_stress"] = False; meta["recipient_stress"] = False; meta["development_eligible"] = True
    order = np.argsort(times, kind="stable")
    x.iloc[order].to_parquet(destination / "features.parquet", index=False)
    meta.iloc[order].to_parquet(destination / "metadata.parquet", index=False)
    feature_hashes = row_hash(x)
    feature_cross = 0
    for i in range(1,5): feature_cross += int(np.isin(feature_hashes[parts==i], feature_hashes[parts<i]).sum())
    quality = {"name": name, "raw_rows": rows, "schema": [str(c) for c in chunk.columns if c not in ("label", "_row")], "labels": counts, "unknown_excluded_from_fitting": counts.get("-1", 0), "missing": missing_cols, "numeric_min": minima, "numeric_max": maxima, "exact_raw_duplicates": duplicates, "sampled_duplicates_removed": sampled_duplicates, "sampled_rows": len(x), "sampling_probability": rate, "sampled_fraud_rate": float(meta.y.mean()), "features": list(x.columns), "time_min": float(min(times)), "time_max": float(max(times)), "time_cuts": cuts, "cross_partition_identical_model_vectors": feature_cross, "duplicate_note": "Full raw-record equality is removed. Repeated limited-feature vectors remain legitimate ambiguity, not automatically duplicate transactions.", "partitions": {str(i): {"n": int((parts==i).sum()), "positive": int(meta.loc[parts==i, "y"].sum())} for i in range(5)}, "raw_sha256": digest(path), "files": {p.name: digest(p) for p in destination.glob("*.parquet")}, "approved_use": "local academic research only; never serving", "recorded_utc": datetime.now(timezone.utc).isoformat()}
    write_json(destination / "manifest.json", quality)
    write_json(RESEARCH / "quality" / f"{name}.json", quality)
    print(json.dumps({"prepared": name, "rows": rows, "sampled": len(x), "labels": counts, "parts": quality["partitions"]}), flush=True)


def lineage_check():
    target = RESEARCH / "quality/zenodo-lineage.json"
    u = pd.read_csv(source_path("ulb"))
    z = pd.read_csv(RAW / "zenodo_claim/source.csv")
    names = [f"V{i}" for i in range(1,29)] + ["Amount", "Time"]
    zfeatures = z[[f"v{i}" for i in range(1,29)] + ["amount", "time_value"]].copy()
    zfeatures.columns = names
    # Quantization tolerates CSV serialization; 30-column equality is stringent.
    uh = row_hash(u[names].round(6)); zh = row_hash(zfeatures.round(6))
    ul = pd.DataFrame({"hash": uh, "label": u.Class}).drop_duplicates("hash")
    matched = pd.DataFrame({"hash": zh, "label": z.is_fraud}).merge(ul, on="hash", suffixes=("_zenodo", "_ulb"))
    write_json(target, {"zenodo_rows": len(z), "zenodo_positive": int(z.is_fraud.sum()), "all_30_features_match_ulb_round6": int(np.isin(zh, uh).sum()), "matched_label_agreements": int((matched.label_zenodo == matched.label_ulb).sum()), "matched_label_disagreements": int((matched.label_zenodo != matched.label_ulb).sum()), "method": "Exact pandas row hash after rounding 28 PCA fields, amount and elapsed time to six decimals; corroboration of lineage, not independent provenance certification", "excluded_output_columns": [c for c in z if c not in zfeatures.columns], "classification": "REAL_DERIVED_REPLAY if matched; otherwise UNVERIFIED", "decision": "Excluded from model development and independent final evidence"})


def load(name):
    p = processed_path(name)
    manifest = json.loads((p / "manifest.json").read_text())
    for file, expected in manifest["files"].items():
        if digest(p / file) != expected: raise ValueError("Processed data integrity failure")
    return pd.read_parquet(p / "features.parquet"), pd.read_parquet(p / "metadata.parquet"), manifest


def main():
    repair_csv_manifest()
    lineage_check()
    for name in NAMES: prepare(name)
    # All other BAF variants are acquired and hashed but not merged into Base.
    summaries = {}
    for p in sorted((RAW / "baf").glob("Variant*.csv")):
        n = positives = 0; months = set(); missing = 0
        for c in pd.read_csv(p, chunksize=60000):
            n += len(c); positives += int(c.fraud_bool.sum()); months.update(c.month.unique().tolist()); missing += int(c.isna().sum().sum())
        summaries[p.name] = {"rows": n, "positives": positives, "months": sorted(months), "missing_cells": missing, "sha256": digest(p), "use": "schema/label audit only; no fitting or pooling"}
    write_json(RESEARCH / "quality/baf-variants.json", summaries)


if __name__ == "__main__": main()
