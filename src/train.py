"""Train on past transactions, tune on validation, report on the latest holdout."""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
import xgboost as xgb

if __package__:
    from .model_artifacts import FILES, MANIFEST, write_manifest
    from .features import AUTH_FEATURE_ORDER, UserStateStore
    from .risk_engine import (
        FALSE_BLOCK_COST, FLAG_THRESHOLD, MODEL_DIR, blend, fraud_probability, normalize_anomaly_score,
        hold_first_low_value_attempt, rule_heuristic_score, takeover_pattern,
    )
else:
    from model_artifacts import FILES, MANIFEST, write_manifest
    from features import AUTH_FEATURE_ORDER, UserStateStore
    from risk_engine import (
        FALSE_BLOCK_COST, FLAG_THRESHOLD, MODEL_DIR, blend, fraud_probability, normalize_anomaly_score,
        hold_first_low_value_attempt, rule_heuristic_score, takeover_pattern,
    )


def build_feature_table(df):
    df = df.assign(timestamp=pd.to_datetime(df.timestamp, utc=True, format="mixed")).sort_values(
        "timestamp", kind="stable"
    )
    for name in ("session_verified", "failed_auth_15m"):
        if name in df:
            values = pd.to_numeric(df[name], errors="raise")
            if not ((values >= 0) & (values % 1 == 0)).all() or (name == "session_verified" and (values > 1).any()):
                raise ValueError(f"Invalid point-in-time values in {name}")
            df[name] = values
    store = UserStateStore()
    rows = []
    for row in df.itertuples(index=False):
        recipient = getattr(row, "recipient_id", None)
        verified = bool(getattr(row, "session_verified", True))
        feats = store.compute_features(
            row.user_id, row.amount, row.timestamp, row.channel, row.country, row.device_id,
            recipient_id=recipient, recipient_country=getattr(row, "recipient_country", None),
            recipient_age_days=getattr(row, "recipient_age_days", None) if recipient else None,
            ip_address=getattr(row, "ip_address", None), home_country=getattr(row, "home_country", None),
            location_change=bool(getattr(row, "recent_location_change", 0)),
            failed_auth_15m=int(getattr(row, "failed_auth_15m", 0)),
            session_verified=verified, learn=verified,
        )
        feats.update(transaction_id=row.transaction_id, is_fraud=row.is_fraud, fraud_type=row.fraud_type)
        rows.append(feats)
    return pd.DataFrame(rows)


def split_features(features):
    n = len(features)
    return features.iloc[:int(n * .6)], features.iloc[int(n * .6):int(n * .8)], features.iloc[int(n * .8):]


def scores(model, iso, data, probability_calibration, anomaly_calibration):
    X = data[AUTH_FEATURE_ORDER].to_numpy()
    supervised = fraud_probability(model.predict(X, output_margin=True), probability_calibration)
    raw_anomaly = iso.score_samples(X)
    anomaly = normalize_anomaly_score(raw_anomaly, anomaly_calibration)
    rows = data[[*AUTH_FEATURE_ORDER, "session_verified"]].to_dict("records")
    rules = np.array([rule_heuristic_score(row)[0] for row in rows])
    takeover = np.array([takeover_pattern(row) for row in rows])
    can_auto_block = np.array([not hold_first_low_value_attempt(row) for row in rows])
    return supervised, anomaly, blend(supervised, anomaly, rules), takeover, can_auto_block


def policy_cost(data, declined):
    fraud = data.is_fraud.to_numpy(dtype=bool)
    false_blocks = np.count_nonzero(declined & ~fraud)
    missed_loss = float(data.amount.to_numpy()[fraud & ~declined].sum())
    return false_blocks * FALSE_BLOCK_COST + missed_loss


def main(args):
    model_dir = Path(args.model_dir).resolve()
    features_out = Path(args.features_out).resolve() if args.features_out else model_dir / "features.parquet"
    protected = {(MODEL_DIR / name).resolve() for name in (*FILES, MANIFEST)}
    if model_dir == MODEL_DIR.resolve() or features_out in protected:
        raise ValueError("Training cannot write to the bundled reference artifacts. Use a candidate directory.")
    data = build_feature_table(pd.read_csv(args.transactions, keep_default_na=False))
    features_out.parent.mkdir(parents=True, exist_ok=True)
    data.to_parquet(features_out, index=False)
    train, validation, test = split_features(data)
    if any(part.is_fraud.nunique() < 2 for part in (train, validation, test)):
        raise ValueError("Each chronological split needs legitimate and fraud examples. Generate a larger dataset.")

    X = train[AUTH_FEATURE_ORDER].to_numpy()
    y = train.is_fraud.to_numpy()
    model = xgb.XGBClassifier(
        n_estimators=400, max_depth=5, learning_rate=0.05,
        subsample=0.85, colsample_bytree=0.85, eval_metric="aucpr",
        scale_pos_weight=(y == 0).sum() / (y == 1).sum(), n_jobs=4, random_state=42,
    )
    model.fit(X, y)
    iso = IsolationForest(n_estimators=300, contamination=.02, random_state=42, n_jobs=4)
    iso.fit(X[y == 0])
    legitimate_anomaly = -iso.score_samples(X[y == 0])
    anomaly_calibration = {
        "p50": float(np.percentile(legitimate_anomaly, 50)),
        "p99": float(np.percentile(legitimate_anomaly, 99)),
    }

    margins = model.predict(validation[AUTH_FEATURE_ORDER].to_numpy(), output_margin=True)
    calibrator = LogisticRegression().fit(margins.reshape(-1, 1), validation.is_fraud)
    probability_calibration = {
        "slope": float(calibrator.coef_[0, 0]),
        "intercept": float(calibrator.intercept_[0]),
    }
    _, _, risk, takeover, eligible = scores(model, iso, validation, probability_calibration, anomaly_calibration)
    # The policy's automated-block costs treat flagged attempts as unresolved.
    # Choose the higher threshold when multiple candidates have the same cost.
    candidates = np.append(np.linspace(FLAG_THRESHOLD, .99, 109), 1.0)
    cost, negative_threshold = min(
        (policy_cost(validation, ((risk >= threshold) & eligible) | takeover), -threshold)
        for threshold in candidates
    )
    threshold = round(float(-negative_threshold), 3)
    policy = {
        "block_threshold": threshold, "false_block_cost_usd": FALSE_BLOCK_COST,
        "validation_cost_usd": round(cost, 2), "probability_calibration": probability_calibration,
    }

    supervised, anomaly, risk, takeover, eligible = scores(model, iso, test, probability_calibration, anomaly_calibration)
    blocked = ((risk >= threshold) & eligible) | takeover
    actual = test.is_fraud.to_numpy(dtype=bool)
    raw_probability = model.predict_proba(test[AUTH_FEATURE_ORDER].to_numpy())[:, 1]
    metrics = {
        "holdout_rows": len(test),
        "xgboost": {
            "pr_auc": average_precision_score(actual, supervised),
            "roc_auc": roc_auc_score(actual, supervised),
            "brier_score": brier_score_loss(actual, supervised),
            "raw_brier_score": brier_score_loss(actual, raw_probability),
            "log_loss": log_loss(actual, supervised),
        },
        "holdout_fraud_by_type": {
            key: {"count": int(mask.sum()), "blocked": int((mask & blocked).sum())}
            for key in sorted(set(test.fraud_type) - {"NONE"})
            if (mask := test.fraud_type.eq(key).to_numpy()).any()
        },
        "isolation_forest_pr_auc": average_precision_score(actual, anomaly),
        "automated_block": {
            "true_positives": int(np.count_nonzero(blocked & actual)),
            "false_positives": int(np.count_nonzero(blocked & ~actual)),
            "missed_fraud": int(np.count_nonzero(~blocked & actual)),
            "estimated_cost_usd": round(policy_cost(test, blocked), 2),
            "baseline_0_80_cost_usd": round(policy_cost(test, ((risk >= .80) & eligible) | takeover), 2),
        },
    }
    model_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in {
        "anomaly_calibration": anomaly_calibration, "decision_policy": policy,
        "feature_order": AUTH_FEATURE_ORDER, "metrics": metrics,
    }.items():
        (model_dir / f"{name}.json").write_text(json.dumps(payload, indent=2) + "\n")
    joblib.dump(model, model_dir / "xgb_model.joblib")
    joblib.dump(iso, model_dir / "iso_forest.joblib")
    write_manifest(model_dir)
    print(json.dumps({"policy": policy, "metrics": metrics}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--transactions", default="data/transactions.csv")
    parser.add_argument("--features-out")
    parser.add_argument("--model-dir", default="models/trained-candidate")
    main(parser.parse_args())
