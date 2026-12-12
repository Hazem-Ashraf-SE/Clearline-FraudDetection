"""Adapters for external fraud datasets used by the Phase 4 offline study.

Raw downloads stay under ``data/external/raw`` and are never modified. The
adapters only read them, fingerprint them and produce analysis frames.

* Fraud Detection Handbook simulated card transactions (Le Borgne et al.,
  ULB Machine Learning Group): daily pandas pickles. Pickles can execute code,
  so they are decoded with an allow-listed unpickler that only resolves the
  pandas/numpy container classes found by static inspection of the files.
* ULB credit card fraud (Dal Pozzolo et al.), OpenML dataset 1597 (ARFF).
  PCA components are kept in their own feature space and never mapped onto the
  wallet feature contract.
"""
from hashlib import md5, sha256
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.compat import pickle_compat

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "external" / "raw"
PROCESSED = ROOT / "data" / "external" / "processed"
HANDBOOK_DIR = RAW / "handbook" / "simulated-data-raw-main" / "data"
ULB_ARFF = RAW / "ulb-openml" / "creditcard.arff"

SOURCES = {
    "handbook": {
        "url": "https://github.com/Fraud-Detection-Handbook/simulated-data-raw",
        "archive": "https://codeload.github.com/Fraud-Detection-Handbook/simulated-data-raw/tar.gz/refs/heads/main",
        "documentation": "https://fraud-detection-handbook.github.io/fraud-detection-handbook/"
                         "Chapter_3_GettingStarted/SimulatedDataset.html",
    },
    "ulb": {
        "url": "https://www.openml.org/d/1597",
        "download": "https://openml.org/data/v1/download/1673544/creditcard.arff",
        "openml_md5": "178bcf9bb1f31a3dfe12d0e577884add",
        "original": "https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud",
    },
}

# Every class reference in the handbook pickles, after pandas' own renaming of
# the removed Int64Index. Anything else aborts decoding.
_ALLOWED = {
    ("pandas.core.frame", "DataFrame"),
    ("pandas.core.internals.managers", "BlockManager"),
    ("pandas.core.indexes.base", "_new_Index"),
    ("pandas.core.indexes.base", "Index"),
    ("numpy.core.multiarray", "_reconstruct"),
    ("numpy", "ndarray"),
    ("numpy", "dtype"),
    ("builtins", "slice"),
}
HANDBOOK_COLUMNS = ["TRANSACTION_ID", "TX_DATETIME", "CUSTOMER_ID", "TERMINAL_ID", "TX_AMOUNT",
                    "TX_TIME_SECONDS", "TX_TIME_DAYS", "TX_FRAUD", "TX_FRAUD_SCENARIO"]


class RestrictedUnpickler(pickle_compat.Unpickler):
    def find_class(self, module, name):
        mapped = pickle_compat._class_locations_map.get((module, name), (module, name))
        if mapped not in _ALLOWED:
            raise pickle.UnpicklingError(f"Refusing to load {module}.{name} from an external pickle")
        return super().find_class(module, name)


def read_handbook_day(path):
    with path.open("rb") as handle:
        frame = RestrictedUnpickler(handle).load()
    if not isinstance(frame, pd.DataFrame) or list(frame.columns) != HANDBOOK_COLUMNS:
        raise ValueError(f"Unexpected handbook schema in {path.name}")
    return frame


def file_digests(paths):
    return {path.name: sha256(path.read_bytes()).hexdigest() for path in paths}


def combined_digest(digests):
    return sha256("".join(f"{name}:{value}\n" for name, value in sorted(digests.items())).encode()).hexdigest()


def load_handbook():
    files = sorted(HANDBOOK_DIR.glob("*.pkl"))
    if len(files) != 183:
        raise FileNotFoundError(f"Expected 183 daily handbook files in {HANDBOOK_DIR}, found {len(files)}")
    frame = pd.concat([read_handbook_day(path) for path in files], ignore_index=True)
    return frame, file_digests(files)


def handbook_to_wallet_schema(frame):
    """Express the observed handbook fields in the project's raw replay schema.

    Only customer, time and amount are observed. Device, country, IP, recipient
    and authentication context are absent from the source, so they are filled
    with one constant familiar value per customer. Replay then yields the same
    "familiar context" features a trusted live session would produce; no
    identity signal is invented. Terminal IDs are retained as merchant IDs,
    which the feature contract does not consume.
    """
    frame = frame.loc[frame.TX_AMOUNT.gt(0)]  # 42 zero-cent amounts cannot be authorized payments
    scenario = frame.TX_FRAUD_SCENARIO.astype(int)
    customer = frame.CUSTOMER_ID.astype(int).astype(str)
    return pd.DataFrame({
        "transaction_id": "HB-T" + frame.TRANSACTION_ID.astype(int).astype(str).str.zfill(8),
        "user_id": "HB-C" + customer,
        "timestamp": pd.to_datetime(frame.TX_DATETIME).dt.tz_localize("UTC"),
        "amount": frame.TX_AMOUNT.astype(float),
        "channel": "CARD_PRESENT",
        "country": "XX",
        "merchant_id": "HB-M" + frame.TERMINAL_ID.astype(int).astype(str),
        "device_id": "HB-D" + customer,
        "home_country": "XX",
        "ip_address": "",
        "recipient_id": "",
        "recipient_country": "",
        "recipient_age_days": 365,
        "recent_location_change": 0,
        "session_verified": 1,
        "failed_auth_15m": 0,
        "is_fraud": frame.TX_FRAUD.astype(int),
        "fraud_type": np.where(scenario.eq(0), "NONE", "HB_S" + scenario.astype(str)),
    }).reset_index(drop=True)


def audit_handbook(raw):
    events = raw.sort_values(["CUSTOMER_ID", "TX_DATETIME"])
    gaps = events.groupby("CUSTOMER_ID").TX_DATETIME.diff().dt.total_seconds()
    by_scenario = raw.groupby("TX_FRAUD_SCENARIO").agg(rows=("TX_AMOUNT", "size"),
                                                        median_amount=("TX_AMOUNT", "median"),
                                                        max_amount=("TX_AMOUNT", "max"))
    legit = raw.loc[raw.TX_FRAUD.eq(0)]
    observed = raw.drop(columns=["TRANSACTION_ID", "TX_FRAUD", "TX_FRAUD_SCENARIO"])
    return {
        "rows": len(raw), "fraud": int(raw.TX_FRAUD.sum()), "fraud_rate": float(raw.TX_FRAUD.mean()),
        "customers": int(raw.CUSTOMER_ID.nunique()), "terminals": int(raw.TERMINAL_ID.nunique()),
        "start": str(raw.TX_DATETIME.min()), "end": str(raw.TX_DATETIME.max()),
        "duplicate_transaction_id": int(raw.TRANSACTION_ID.duplicated().sum()),
        "duplicate_observations_without_id_and_label": int(observed.duplicated().sum()),
        "label_scenario_disagreement": int((raw.TX_FRAUD.eq(1) != raw.TX_FRAUD_SCENARIO.gt(0)).sum()),
        "zero_or_negative_amount": int(raw.TX_AMOUNT.le(0).sum()),
        "legitimate_amount_max": float(legit.TX_AMOUNT.max()),
        "legitimate_over_220": int(legit.TX_AMOUNT.gt(220).sum()),
        "same_customer_within_10_min": int(gaps.le(600).sum()),
        "same_customer_within_2_min": int(gaps.le(120).sum()),
        "customer_rows_quantiles": raw.CUSTOMER_ID.value_counts().quantile([0, .5, .99, 1]).to_list(),
        "by_scenario": {str(int(key)): {k: float(v) for k, v in row.items()} for key, row in by_scenario.iterrows()},
    }


def load_ulb():
    payload = ULB_ARFF.read_bytes()
    checksum = md5(payload).hexdigest()
    if checksum != SOURCES["ulb"]["openml_md5"]:
        raise ValueError("ULB ARFF checksum does not match the OpenML record")
    text = payload.decode("ascii")
    header, body = text.split("@data", 1)
    names = [line.split()[1] for line in header.splitlines() if line.lower().startswith("@attribute")]
    from io import StringIO
    frame = pd.read_csv(StringIO(body.strip()), header=None, names=names, quotechar="'")
    frame["Class"] = frame.Class.astype(int)
    return frame, {"md5": checksum, "sha256": sha256(payload).hexdigest(), "bytes": len(payload)}


def audit_ulb(frame):
    features = frame.drop(columns="Class")
    duplicated_all = frame.duplicated()
    return {
        "rows": len(frame), "fraud": int(frame.Class.sum()), "fraud_rate": float(frame.Class.mean()),
        "columns": list(frame.columns), "time_span_hours": float(frame.Time.max() / 3600),
        "missing": int(frame.isna().sum().sum()),
        "duplicate_rows_including_label": int(duplicated_all.sum()),
        "duplicate_feature_rows": int(features.duplicated().sum()),
        "conflicting_label_duplicates": int((features.duplicated(keep=False)
                                             & ~frame.duplicated(keep=False)).sum()),
        "fraud_rows_in_duplicate_groups": int(frame.loc[frame.duplicated(keep=False)].Class.sum()),
        "amount_zero": int(frame.Amount.eq(0).sum()),
        "amount_quantiles": frame.Amount.quantile([0, .5, .99, 1]).to_list(),
    }
