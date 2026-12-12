"""IBM TabFormer synthetic card transactions (Padhi et al., ICASSP 2021) adapter.

Source: https://github.com/IBM/TabFormer (Apache-2.0 repository), Git LFS
object ``data/credit_card/transactions.tgz``. The data are synthetic,
produced by IBM's multi-agent generator. They contain multi-year
per-customer card histories with merchants, chip/swipe/online use, issuer
errors and retries, which supply repeated legitimate payment behaviour.

Mapping into the wallet raw schema uses only observed fields:
customer, minute timestamp, amount, merchant (as the card payment target)
and online vs. in-person use (CARD_NOT_PRESENT vs. CARD_PRESENT).
Merchant city/state is *merchant* location, not login location, so no
country or device signal is derived. One constant familiar device and
country per customer, as for the Handbook adapter. Refunds and
zero amounts are not authorizations and are excluded.
"""
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

from src.external_data import PROCESSED, RAW

TF_DIR = RAW / "tabformer"
TF_ARCHIVE_SHA256 = "e9f589a0958f40d60f81b1a2e8428db86e00c05755caf44fb055827976c0efa2"
TF_SOURCE = {"repository": "https://github.com/IBM/TabFormer",
             "archive": "https://media.githubusercontent.com/media/IBM/TabFormer/main/data/credit_card/transactions.tgz",
             "lfs_sha256": TF_ARCHIVE_SHA256}
YEARS = (2016, 2019)


def archive_digest(path=TF_DIR / "transactions.tgz"):
    digest = sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_raw(years=YEARS):
    cache = PROCESSED / f"tabformer_{years[0]}_{years[1]}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    if archive_digest() != TF_ARCHIVE_SHA256:
        raise ValueError("TabFormer archive does not match the published LFS object")
    parts = []
    columns = ["User", "Year", "Month", "Day", "Time", "Amount", "Use Chip", "Merchant Name", "Errors?", "Is Fraud?"]
    for chunk in pd.read_csv(TF_DIR / "card_transaction.v1.csv", usecols=columns, chunksize=2_000_000,
                             dtype={"Merchant Name": "int64", "Errors?": "string"}):
        parts.append(chunk.loc[chunk.Year.between(*years)])
    frame = pd.concat(parts, ignore_index=True)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(cache, index=False)
    return frame


def audit(raw):
    amount = raw.Amount.str.replace("$", "", regex=False).astype(float)
    return {"rows": len(raw), "fraud": int(raw["Is Fraud?"].eq("Yes").sum()), "users": int(raw.User.nunique()),
            "merchants": int(raw["Merchant Name"].nunique()), "years": list(YEARS),
            "non_positive_amount": int(amount.le(0).sum()), "with_error": int(raw["Errors?"].notna().sum()),
            "online_share": float(raw["Use Chip"].eq("Online Transaction").mean()),
            "use_chip": raw["Use Chip"].value_counts().to_dict(),
            "fraud_by_year": raw.groupby("Year")["Is Fraud?"].apply(lambda s: int(s.eq("Yes").sum())).to_dict()}


def to_wallet_schema(raw):
    amount = raw.Amount.str.replace("$", "", regex=False).astype(float)
    rows = raw.loc[amount.gt(0)].assign(amount=amount[amount.gt(0)])
    stamp = pd.to_datetime(dict(year=rows.Year, month=rows.Month, day=rows.Day)) + pd.to_timedelta(rows.Time + ":00")
    user = "TF-U" + rows.User.astype(str)
    fraud = rows["Is Fraud?"].eq("Yes").astype(int)
    out = pd.DataFrame({
        "transaction_id": "TF-T" + rows.index.astype(str).str.zfill(9),
        "user_id": user.to_numpy(), "timestamp": stamp.dt.tz_localize("UTC").to_numpy(),
        "amount": rows.amount.round(2).to_numpy(),
        "channel": np.where(rows["Use Chip"].eq("Online Transaction"), "CARD_NOT_PRESENT", "CARD_PRESENT"),
        "country": "XX", "merchant_id": ("TF-M" + rows["Merchant Name"].astype(str)).to_numpy(),
        "device_id": (user + "-D").to_numpy(), "home_country": "XX", "ip_address": "", "recipient_id": "",
        "recipient_country": "", "recipient_age_days": 365, "recent_location_change": 0, "session_verified": 1,
        "failed_auth_15m": 0, "is_fraud": fraud.to_numpy(),
        "fraud_type": np.where(fraud.eq(1), "TF_FRAUD", np.where(rows["Errors?"].notna(), "TF_ERROR_ATTEMPT", "NONE")),
    })
    out["timestamp"] = pd.to_datetime(out.timestamp, utc=True)
    return out.reset_index(drop=True)
