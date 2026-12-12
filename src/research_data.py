"""Synthetic cohorts and prediction-time replay for the offline model study."""
from datetime import timedelta
from hashlib import sha256
from itertools import groupby

import numpy as np
import pandas as pd

from data.generate_dataset import generate
from src.features import UserState, can_learn
from src.risk_engine import FLAG_THRESHOLD, risky_authentication, rule_heuristic_score, takeover_pattern
from src.synthetic import CAIRO, counterfactual_features

DEVELOPMENT = {"n_users": 2100, "n_transactions": 105000, "fraud_rate": .014,
               "start_date": "2025-07-01", "seed": 427153}
FINAL = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012,
         "start_date": "2026-01-01", "seed": 93289}
CONTEXT_SEED = 251
SHIFT_SEED = 65071
FINAL_WARMUP_DAYS = 14


def cohort(settings, prefix):
    rows, _ = generate(**settings)
    rows["user_id"] = prefix + "-" + rows["user_id"]
    rows["transaction_id"] = prefix + "-" + rows["transaction_id"]
    return rows.fillna("")


def fingerprint(frame):
    return sha256(frame.to_csv(index=False, lineterminator="\n").encode()).hexdigest()


def sorted_rows(frame):
    rows = frame.assign(timestamp=pd.to_datetime(frame.timestamp, utc=True, format="mixed"))
    return rows.sort_values(["timestamp", "transaction_id"], kind="stable").reset_index(drop=True)


def audit(frame):
    rows = sorted_rows(frame)
    events = rows.sort_values(["user_id", "timestamp"])
    lag = events.groupby("user_id").timestamp.diff().dt.total_seconds()
    features = rows.drop(columns=["transaction_id", "is_fraud", "fraud_type"])
    by_label = {}
    for label, subset in rows.groupby("fraud_type"):
        by_label[label] = {
            "rows": len(subset),
            "median_amount": float(subset.amount.median()),
            "location_change_share": float(subset.recent_location_change.mean()),
            "recipient_share": float(subset.recipient_id.fillna("").ne("").mean()),
        }
        if "session_verified" in subset:
            by_label[label]["verified_share"] = float(subset.session_verified.mean())
            by_label[label]["mean_reported_failed_auth"] = float(subset.failed_auth_15m.mean())
    return {
        "rows": len(rows), "fraud": int(rows.is_fraud.sum()), "customers": int(rows.user_id.nunique()),
        "start": rows.timestamp.min().isoformat(), "end": rows.timestamp.max().isoformat(),
        "per_month": rows.groupby(rows.timestamp.dt.strftime("%Y-%m")).size().to_dict(),
        "missing": {name: int((rows[name].isna() | rows[name].eq("")).sum()) for name in rows},
        "duplicate_id": int(rows.transaction_id.duplicated().sum()),
        "duplicate_observations": int(features.duplicated().sum()),
        "same_customer_second": int(rows.duplicated(["user_id", "timestamp"]).sum()),
        "same_customer_within_two_seconds": int(lag.between(0, 2).sum()),
        "nonfinite_or_nonpositive_amount": int((~np.isfinite(rows.amount) | (rows.amount <= 0)).sum()),
        "label_disagreement": int((rows.is_fraud != rows.fraud_type.ne("NONE")).sum()),
        "largest_ip_count_per_device": int(rows.groupby("device_id").ip_address.nunique().max()),
        "amount_range": [float(rows.amount.min()), float(rows.amount.quantile(.99)), float(rows.amount.max())],
        "customer_activity_quantiles": rows.user_id.value_counts().quantile([0, .5, .99, 1]).to_list(),
        "by_type": by_label,
    }


def replay(frame, seed=CONTEXT_SEED):
    """Score each timestamp batch before admitting any of its attempts to history.

    The generator's fraud-dependent authentication and location telemetry are
    excluded. Identity signals below depend on observed context and independent
    randomness. A fixed, label-blind rules policy approximates accepted history.
    """
    rows = sorted_rows(frame)
    amount = pd.to_numeric(rows.amount, errors="raise")
    if (rows.timestamp.isna().any() or rows.transaction_id.isna().any() or rows.transaction_id.eq("").any()
            or rows.transaction_id.duplicated().any() or not (np.isfinite(amount) & amount.gt(0)).all()):
        raise ValueError("Research replay requires unique identifiers, timestamps and positive finite amounts")
    rows["amount"] = amount
    verification_seed, failure_seed = np.random.SeedSequence(seed).spawn(2)
    domestic = rows.country.eq(rows.home_country).to_numpy()
    rows["neutral_verified"] = np.random.default_rng(verification_seed).random(len(rows)) < np.where(domestic, .97, .76)
    rows["neutral_failures"] = np.random.default_rng(failure_seed).poisson(np.where(domestic, .2, 1.1))
    profiles = {}
    output = []
    for timestamp, batch in groupby(rows.itertuples(index=False), key=lambda row: row.timestamp):
        pending = []
        for row in batch:
            profile = profiles.setdefault(row.user_id, UserState())
            args = (row.amount, timestamp, row.channel, row.country, row.device_id)
            recipient = row.recipient_id or None
            age = int(row.recipient_age_days) if recipient and row.recipient_age_days != "" else None
            features = profile.features(
                *args, recipient_id=recipient, recipient_country=row.recipient_country or None,
                recipient_age_days=age, home_country=row.home_country,
                failed_auth_15m=row.neutral_failures, session_verified=row.neutral_verified,
            )
            allowed = not (takeover_pattern(features) or risky_authentication(features)
                           or rule_heuristic_score(features)[0] >= FLAG_THRESHOLD)
            pending.append((profile, args, recipient, row.neutral_verified and allowed and can_learn(features)))
            output.append({**features, "user_id": row.user_id, "transaction_id": row.transaction_id,
                           "timestamp": timestamp, "is_fraud": int(row.is_fraud), "fraud_type": row.fraud_type})
        for profile, args, recipient, learn in pending:
            profile.record(*args, recipient_id=recipient, learn=learn)
    return pd.DataFrame(output)


def group_held_out(user):
    return sha256(user.encode()).digest()[0] % 8 == 0


def chronological_cutoffs(frame, fractions):
    return [frame.timestamp.iloc[int(len(frame) * fraction)] for fraction in fractions]


def shift_cases():
    """Designed stress cases with overlapping observed behavior across outcomes."""
    from app.schemas import SyntheticPayment

    rng = np.random.default_rng(SHIFT_SEED)
    scenarios = {
        "unfamiliar_replacement": (
            0, {"new_device": True, "country": "GB", "auth_failures": 1, "amount": 66, "hour": 1}),
        "scheduled_high_value": (
            0, {"channel": "WIRE_TRANSFER", "amount": 625, "hour": 19, "existing_beneficiary": False}),
        "legitimate_repeated_small": (
            0, {"amount": 8, "channel": "CARD_PRESENT", "prior_attempts": 7, "hour": 12}),
        "long_term_spend_shift": (
            0, {"amount": 210, "prior_amounts": [56, 77, 130, 190, 225], "hour": 23}),
        "familiar_session_unauthorized": (
            1, {"amount": 92, "channel": "UPI_WALLET", "hour": 14}),
        "moderate_combined_anomalies": (
            1, {"amount": 310, "channel": "WIRE_TRANSFER", "hour": 4, "new_device": True, "country": "GB",
                "auth_failures": 1, "existing_beneficiary": False, "recipient_country": "GB", "recipient_age_days": 30}),
        "gradual_spend_shift_unauthorized": (
            1, {"amount": 210, "prior_amounts": [56, 77, 130, 190, 225], "hour": 23}),
        "repeated_ordinary_amount_unauthorized": (
            1, {"amount": 55, "channel": "UPI_WALLET", "prior_attempts": 3, "hour": 16,
                "existing_beneficiary": False, "recipient_country": "EG"}),
    }
    start = pd.Timestamp("2026-06-01", tz=CAIRO)
    # The same jitter for each scenario makes the two spend-shift cohorts observationally identical.
    jitter = rng.uniform(.85, 1.15, 75)
    output = []
    for name, (label, template) in scenarios.items():
        for index, factor in enumerate(jitter):
            timestamp = start + timedelta(days=index, hours=template["hour"], minutes=index % 53)
            properties = {"channel": "CARD_PRESENT",
                          **{key: value for key, value in template.items() if key not in {"amount", "hour"}}}
            request = SyntheticPayment(
                local_at=timestamp, amount=f"{template['amount'] * factor:.2f}", recipient_id="STRESS-PAYEE",
                ip_address="198.51.100.15" if properties.get("new_device") else "192.0.2.10", **properties,
            )
            output.append({**counterfactual_features(request), "timestamp": timestamp,
                           "user_id": f"{name}-{index}", "is_fraud": label, "fraud_type": name})
    return pd.DataFrame(output)
