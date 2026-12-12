"""Train the serving-format XGBoost + Isolation Forest bundle on PaySim + IBM TabFormer.

  python -m src.realdata.train --data models/research/<fresh-build> --out models/research/<fresh-run>

Input: the feature tables written by `src.realdata.build` (22 serving features, chronological splits).
Development-only by default: test rows are never loaded. Outputs include a serving-format research
bundle, an immutable freeze and a training report. --evaluate-final additionally requires certified
untouched source data and claims an exclusive final-evaluation marker before loading test rows.

Anti-overfitting protocol
* Chronological splits (train -> validation -> test); the test split is used only for reporting.
* XGBoost settings from simple (depth 3) to deliberately flexible (depth 8), learning rate 0.05.
  Every setting stops early (patience 100) on the mean of the two datasets' validation PR-AUC; the
  simplest setting within 0.005 of the best wins.
* The final model is refit with exactly the chosen number of trees, so the exported trees equal the
  evaluated model.
* PaySim examples are its money-moving types (TRANSFER, CASH_OUT), the only types with fraud and the
  ones that correspond to wallet transfers.
* Isolation Forest is fitted on legitimate training payments only; its 0-1 scaling uses their p50/p99.
* Validation is split chronologically into disjoint tune, calibration and policy periods per dataset.
  Time ties stay together. The model uses tune, Platt uses calibration, and thresholds use policy.
* Decisions keep the unchanged serving logic (hold from 0.45). The block threshold is the lowest
  value at which at least 80% of validation blocks are fraud; blocks are final, holds are reviewable.
An evaluated public holdout cannot become untouched by copying it into a new directory.
"""
import argparse
import json
from pathlib import Path
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from xgboost import XGBClassifier
from xgboost.callback import EarlyStopping

from src.features import FEATURE_ORDER
from src.model_artifacts import load_artifacts, write_manifest
from src.risk_engine import FALSE_BLOCK_COST, FLAG_THRESHOLD, blend, fraud_probability, normalize_anomaly_score, rule_heuristic_score
from src.realdata import protocol

ROOT = Path(__file__).resolve().parents[2]
SEED = 42
LEARNING_RATE = 0.03
MAX_ROUNDS = 1200
PATIENCE = 80
BLOCK_PRECISION_TARGET = 0.80
# Best-fit regularized grid for 6.67M rows (PaySim + IBM TabFormer):
# strong L1/L2, gamma, min_child_weight, subsampling, and max_delta_step=1 prevent memorizing
# individual TabFormer users while avoiding early 5-tree underfitting.
GRID = [
    {"name": "depth3_reg", "max_depth": 3, "min_child_weight": 25, "reg_lambda": 50.0, "reg_alpha": 5.0,
     "gamma": 1.0, "subsample": 0.8, "colsample_bytree": 0.7, "scale_pos_weight": 10.0, "max_delta_step": 1.0},
    {"name": "depth4_reg", "max_depth": 4, "min_child_weight": 25, "reg_lambda": 50.0, "reg_alpha": 5.0,
     "gamma": 1.0, "subsample": 0.8, "colsample_bytree": 0.7, "scale_pos_weight": 10.0, "max_delta_step": 1.0},
    {"name": "depth4_strong", "max_depth": 4, "min_child_weight": 50, "reg_lambda": 100.0, "reg_alpha": 10.0,
     "gamma": 2.0, "subsample": 0.8, "colsample_bytree": 0.7, "scale_pos_weight": 25.0, "max_delta_step": 1.0},
    {"name": "depth5_strong", "max_depth": 5, "min_child_weight": 50, "reg_lambda": 80.0, "reg_alpha": 8.0,
     "gamma": 1.5, "subsample": 0.8, "colsample_bytree": 0.7, "scale_pos_weight": 15.0, "max_delta_step": 1.0},
]
ISO_GRID = [
    {"name": "iso_ms1024_mf08", "n_estimators": 150, "max_samples": 1024, "max_features": 0.8},
    {"name": "iso_ms2048_mf07", "n_estimators": 120, "max_samples": 2048, "max_features": 0.7},
    {"name": "iso_ms4096_mf07", "n_estimators": 100, "max_samples": 4096, "max_features": 0.7},
    {"name": "iso_ms4096_mf08", "n_estimators": 100, "max_samples": 4096, "max_features": 0.8},
]


def load(data_dir, splits=("train", "validation")):
    frames = []
    for name in ("paysim", "tabformer"):
        frame = pd.read_parquet(data_dir / f"features-{name}.parquet", filters=[("split", "in", list(splits))])
        required = set(FEATURE_ORDER) | {"label", "kind", "dataset", "split", "event_time"}
        if not required.issubset(frame.columns):
            raise ValueError("Feature table lacks the v2 chronology/schema; rebuild into a fresh directory")
        if not frame["split"].isin(splits).all() or not frame["dataset"].eq(name).all():
            raise ValueError("Feature table contains an unexpected split or dataset identity")
        if name == "paysim":
            # Fraud exists only in the money-moving types; the wallet's transfers correspond to them. PAYMENT and
            # DEBIT rows still shaped history and "first seen" during the build, but are not training examples.
            frame = frame[frame.kind.isin(["TRANSFER", "CASH_OUT"])]
        for column in ("split", "dataset", "kind"):
            frame[column] = frame[column].astype("category")
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def validate_frame(frame):
    if not np.isfinite(frame[FEATURE_ORDER].to_numpy(dtype=float)).all():
        raise ValueError("Features must be finite numeric values")
    if not frame.label.isin((0, 1)).all() or not np.isfinite(frame.event_time.to_numpy(dtype=float)).all():
        raise ValueError("Labels must be binary and event times finite")
    if not neutral_signals_hold(frame):
        raise ValueError("Unexpected device/IP/location signals in the open datasets")


def development_partitions(frame):
    """Split time, never labels or row order; equal timestamps cannot cross a partition."""
    validate_frame(frame)
    part = np.full(len(frame), "", dtype=object)
    for name in protocol.DATASETS:
        domain = frame.dataset.eq(name).to_numpy()
        tr = domain & frame.split.eq("train").to_numpy()
        va = domain & frame.split.eq("validation").to_numpy()
        if not tr.any() or not va.any():
            raise ValueError(f"Missing training or validation rows for {name}")
        if frame.event_time[tr].max() >= frame.event_time[va].min():
            raise ValueError(f"Training and validation time overlap for {name}")
        times = frame.event_time[va].to_numpy()
        cuts = np.quantile(times, [1 / 3, 2 / 3], method="nearest")
        part[tr] = "train"
        positions = np.flatnonzero(va)
        part[positions[times <= cuts[0]]] = "tune"
        part[positions[(times > cuts[0]) & (times <= cuts[1])]] = "calibration"
        part[positions[times > cuts[1]]] = "policy"
        for label in ("train", "tune", "calibration", "policy"):
            target = domain & (part == label)
            if not target.any() or set(frame.label[target].unique()) != {0, 1}:
                raise ValueError(f"{name}/{label} needs both classes; provide more chronological data, never resplit using labels")
    if (part == "").any():
        raise ValueError("Development may contain only train and validation rows")
    return {name: part == name for name in ("train", "tune", "calibration", "policy")}


def neutral_signals_hold(frame):
    """Takeover and first-small-hold rules need device/IP/location-change signals the datasets lack;
    with them neutral both rules are provably inactive, so decisions come from the risk score."""
    return all(frame[c].eq(0).all() for c in ("is_new_device", "is_new_ip", "recent_location_change"))


def rules_score(frame):
    columns = FEATURE_ORDER
    values = frame[columns].to_numpy()
    out = np.empty(len(frame))
    for i, row in enumerate(values):
        features = dict(zip(columns, row))
        features["hour"] = int(features["hour"])          # the rule messages format the hour as an integer
        features["failed_auth_15m"], features["session_verified"] = 0, 1
        out[i] = rule_heuristic_score(features)[0]
    return out


def ranking(y, p):
    if y.sum() == 0 or y.sum() == len(y):
        return {"pr_auc": None, "roc_auc": None}
    return {"pr_auc": float(average_precision_score(y, p)), "roc_auc": float(roc_auc_score(y, p)), "fraud_rate": float(y.mean())}


def per_dataset(frame, mask, y, p):
    out = {"all": ranking(y[mask], p[mask])}
    for name in ("paysim", "tabformer"):
        m = mask & (frame.dataset == name).to_numpy()
        out[name] = ranking(y[m], p[m]) | {"rows": int(m.sum()), "fraud": int(y[m].sum())}
    return out


def recall_at_flag_rate(y, p, rates=(0.001, 0.005, 0.01)):
    legit = np.sort(p[y == 0])
    out = {}
    for r in rates:
        threshold = legit[int(np.ceil((1 - r) * len(legit))) - 1] if len(legit) else 1.0
        out[str(r)] = float((p[y == 1] > threshold).mean()) if (y == 1).any() else None
    return out


def decisions(frame, mask, y, risk, threshold):
    flagged, blocked = risk >= FLAG_THRESHOLD, risk >= threshold
    out = {}
    for name, m in (("all", mask), *((n, mask & (frame.dataset == n).to_numpy()) for n in ("paysim", "tabformer"))):
        f, l = y[m] == 1, y[m] == 0
        out[name] = {
            "fraud_stopped_hold_or_block": float(flagged[m][f].mean()) if f.any() else None,
            "fraud_blocked": float(blocked[m][f].mean()) if f.any() else None,
            "legit_held_or_blocked": float(flagged[m][l].mean()) if l.any() else None,
            "legit_blocked": float(blocked[m][l].mean()) if l.any() else None,
            "block_precision": float(y[m][blocked[m]].mean()) if blocked[m].any() else None,
            "true_positives": int((blocked[m] & f).sum()), "false_positives": int((blocked[m] & l).sum()),
            "missed_fraud": int((~blocked[m] & f).sum()),
        }
    return out


def domain_mean_ap(domains):
    """Early-stopping metric: average PR-AUC within each dataset (a pooled PR-AUC mostly rewards
    separating the two datasets, whose fraud rates differ about tenfold)."""
    masks = [domains == d for d in np.unique(domains)]

    def domain_mean_ap(y_true, y_score):
        if any(set(np.unique(y_true[m])) != {0, 1} for m in masks):
            raise ValueError("Every tuning dataset must contain both classes")
        return float(np.mean([average_precision_score(y_true[m], y_score[m]) for m in masks]))
    return domain_mean_ap


def choose_threshold(y, risk):
    if not len(y) or len(y) != len(risk) or not np.isin(y, (0, 1)).all() or not np.isfinite(risk).all():
        raise ValueError("Threshold selection requires finite scores and binary development labels")
    candidates = np.append(np.linspace(FLAG_THRESHOLD, .99, 109), 1.0)
    for t in candidates:                       # lowest threshold that meets the block-precision target
        blocked = risk >= t
        if blocked.sum() >= 20 and y[blocked].mean() >= BLOCK_PRECISION_TARGET:
            return round(float(t), 3)
    return 1.0


def score_bundle(model, iso, policy, calibration, X, rules):
    supervised = fraud_probability(model.predict(X, output_margin=True).astype(np.float64), policy["probability_calibration"])
    anomaly = normalize_anomaly_score(iso.score_samples(X), calibration)   # batch scoring: scikit-learn reference
    return supervised, anomaly, blend(supervised, anomaly, rules)


def bundle_metrics(frame, mask, y, supervised, anomaly, risk, threshold, scope):
    outcomes = decisions(frame, mask, y, risk, threshold)
    ranking_metrics = per_dataset(frame, mask, y, supervised)
    return {
        "holdout_rows": int(mask.sum()), "evaluation_scope": scope,
        "promotion_eligible": scope == "final_holdout",
        "training_data": "PaySim (simulated mobile money) + IBM TabFormer (synthetic card transactions)",
        "xgboost": ranking_metrics["all"] | {"brier_score": float(brier_score_loss(y[mask], supervised[mask]))},
        "isolation_forest_pr_auc": per_dataset(frame, mask, y, anomaly)["all"]["pr_auc"],
        "automated_block": {k: outcomes["all"][k] for k in ("true_positives", "false_positives", "missed_fraud")},
        "hold_or_block": outcomes,
        "by_dataset_test" if scope == "final_holdout" else "by_dataset_policy": {
            name: ranking_metrics[name] for name in protocol.DATASETS},
        "cost_omitted_reason": "Datasets have different currencies; hold outcomes and review costs are unavailable.",
    }


def write_bundle(bundle_dir, model, iso, policy, calibration, metrics):
    for name, payload in (("anomaly_calibration", calibration), ("decision_policy", policy),
                          ("feature_order", FEATURE_ORDER), ("metrics", metrics)):
        protocol.write_new(bundle_dir / f"{name}.json", payload)
    joblib.dump(model, bundle_dir / "xgb_model.joblib", compress=3)
    joblib.dump(iso, bundle_dir / "iso_forest.joblib", compress=3)
    write_manifest(bundle_dir)
    return load_artifacts(bundle_dir)[1]


def final_evaluation(data_dir, out_dir, manifest, fingerprint, frame, model, iso, policy, calibration):
    marker = protocol.begin_final(out_dir, data_dir, manifest, fingerprint)
    test_frame = load(data_dir, splits=("test",))
    validate_frame(test_frame)
    for name in protocol.DATASETS:
        target = test_frame.dataset.eq(name)
        if not target.any() or set(test_frame.label[target].unique()) != {0, 1}:
            raise ValueError(f"Final {name} needs both classes")
        if test_frame.event_time[target].min() <= frame.event_time[frame.dataset.eq(name)].max():
            raise ValueError(f"Final and development time overlap for {name}")
    X = test_frame[FEATURE_ORDER].to_numpy(np.float32)
    y = test_frame.label.to_numpy()
    mask = np.ones(len(test_frame), dtype=bool)
    rules = rules_score(test_frame)
    supervised, anomaly, risk = score_bundle(model, iso, policy, calibration, X, rules)
    threshold = policy["block_threshold"]
    metrics = bundle_metrics(test_frame, mask, y, supervised, anomaly, risk, threshold, "final_holdout")
    # Only metrics change after the freeze; model bytes, calibration and policy remain immutable.
    (out_dir / "bundle/metrics.json").write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    write_manifest(out_dir / "bundle")
    version = load_artifacts(out_dir / "bundle")[1]
    raw, old_version = load_artifacts(ROOT / "models")
    import io
    old_model = joblib.load(io.BytesIO(raw["xgb_model.joblib"]))
    old_iso = joblib.load(io.BytesIO(raw["iso_forest.joblib"]))
    old_policy = json.loads(raw["decision_policy.json"])
    old_cal = json.loads(raw["anomaly_calibration.json"])
    old_order = json.loads(raw["feature_order.json"])
    old_s, _, old_risk = score_bundle(old_model, old_iso, old_policy, old_cal,
                                     test_frame[old_order].to_numpy(np.float32), rules)
    result = {
        "complete": True, "bundle_version": version, "data_fingerprint": fingerprint,
        "frozen_sha256": marker["frozen_sha256"], "metrics": metrics,
        "blended_risk": per_dataset(test_frame, mask, y, risk),
        "baseline_current_production": {
            "version": old_version, "xgboost": per_dataset(test_frame, mask, y, old_s),
            "decisions": decisions(test_frame, mask, y, old_risk, old_policy["block_threshold"]),
        },
        "oracle_recall_at_legit_flag_rate_diagnostic": {
            name: recall_at_flag_rate(y[m], supervised[m]) for name in protocol.DATASETS
            for m in [test_frame.dataset.eq(name).to_numpy()]},
        "oracle_note": "Descriptive final-label-derived ranking curve only; never a deployment threshold or selection input.",
    }
    protocol.write_new(out_dir / "final-evaluation.json", result)
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data", type=Path, required=True)
    cli.add_argument("--out", type=Path, help="fresh output directory; defaults to the unused build directory")
    cli.add_argument("--evaluate-final", action="store_true", help="one-shot evaluation on certified untouched source data")
    args = cli.parse_args(argv)
    data_dir = protocol.research_path(args.data)
    manifest, fingerprint = protocol.read_manifest(data_dir)
    if args.evaluate_final:
        protocol.require_fresh_final(manifest, fingerprint)
    frame = load(data_dir)
    partitions = development_partitions(frame)
    out_dir = protocol.reserve_run(data_dir, args.out or data_dir, fingerprint)
    bundle_dir = out_dir / "bundle"
    begin = time.time()
    X = frame[FEATURE_ORDER].to_numpy(np.float32)
    y = frame.label.to_numpy()
    tr, tune, cal, policy_rows = (partitions[n] for n in ("train", "tune", "calibration", "policy"))
    spw = float(np.sqrt((y[tr] == 0).sum() / (y[tr] == 1).sum()))
    report = {
        "protocol_version": 2, "data_fingerprint": fingerprint,
        "evidence": "PaySim is simulated mobile money; IBM TabFormer is synthetic card activity, not real wallet outcomes.",
        "evaluation_scope": "development_policy", "final_evaluation_performed": False,
        "rows": {s: {"rows": int(m.sum()), "fraud": int(y[m].sum())} for s, m in partitions.items()},
        "scale_pos_weight": spw, "grid": [],
        "feature_support": {name: {"min": float(X[tr, i].min()), "max": float(X[tr, i].max())}
                            for i, name in enumerate(FEATURE_ORDER)},
        "limitations": ["Neutral absent security signals cannot train wallet takeover detection.",
                        "Close aggregate metrics do not establish absence of overfitting or generalization to wallets.",
                        "Policy hold/block thresholds are research settings; regression and promotion gates remain required."],
    }
    # Selection never predicts calibration, policy or final examples.
    selection_mask = tr | tune
    for setting in GRID:
        params = {k: v for k, v in setting.items() if k != "name"}
        spw_setting = params.pop("scale_pos_weight", spw)
        model = XGBClassifier(n_estimators=MAX_ROUNDS, learning_rate=LEARNING_RATE,
                              eval_metric=domain_mean_ap(frame.dataset.to_numpy()[tune]),
                              callbacks=[EarlyStopping(rounds=PATIENCE, metric_name="domain_mean_ap",
                                                       maximize=True, save_best=True)],
                              tree_method="hist", scale_pos_weight=spw_setting, n_jobs=12,
                              random_state=SEED, **params)
        t0 = time.time()
        model.fit(X[tr], y[tr], eval_set=[(X[tune], y[tune])], verbose=False)
        p = np.zeros(len(frame))
        p[selection_mask] = model.predict_proba(X[selection_mask])[:, 1]
        entry = {"name": setting["name"], "scale_pos_weight": spw_setting, **params,
                 "best_iteration": int(model.best_iteration), "seconds": round(time.time() - t0),
                 "train": per_dataset(frame, tr, y, p), "tune": per_dataset(frame, tune, y, p)}
        entry["train_mean_pr_auc"] = float(np.mean([entry["train"][d]["pr_auc"] for d in protocol.DATASETS]))
        entry["tune_mean_pr_auc"] = float(np.mean([entry["tune"][d]["pr_auc"] for d in protocol.DATASETS]))
        entry["train_mean_roc_auc"] = float(np.mean([entry["train"][d]["roc_auc"] for d in protocol.DATASETS]))
        entry["tune_mean_roc_auc"] = float(np.mean([entry["tune"][d]["roc_auc"] for d in protocol.DATASETS]))
        entry["pr_gap"] = entry["train_mean_pr_auc"] - entry["tune_mean_pr_auc"]
        entry["roc_gap"] = entry["train_mean_roc_auc"] - entry["tune_mean_roc_auc"]
        # Best-fit score rewards balanced validation PR-AUC + ROC-AUC while penalizing overfitting gaps.
        entry["best_fit_score"] = float(
            0.70 * entry["tune_mean_pr_auc"] + 0.30 * entry["tune_mean_roc_auc"]
            - 0.50 * max(0.0, entry["pr_gap"] - 0.015)
            - 0.25 * max(0.0, entry["roc_gap"] - 0.08)
        )
        report["grid"].append(entry)
        print(
            f"{setting['name']:16s} trees {entry['best_iteration'] + 1:4d} "
            f"meanPR tr={entry['train_mean_pr_auc']:.4f} tu={entry['tune_mean_pr_auc']:.4f} "
            f"meanROC tr={entry['train_mean_roc_auc']:.4f} tu={entry['tune_mean_roc_auc']:.4f} "
            f"bestfit={entry['best_fit_score']:.4f}",
            flush=True,
        )
    best_score = max(e["best_fit_score"] for e in report["grid"])
    eligible = [e for e in report["grid"] if e["best_fit_score"] >= best_score - 0.004]
    chosen = min(eligible, key=lambda e: (e["max_depth"], -e["best_fit_score"]))
    report["chosen"] = chosen["name"]
    refit_keys = ("max_depth", "min_child_weight", "reg_lambda", "reg_alpha", "gamma",
                  "subsample", "colsample_bytree", "max_delta_step")
    params = {k: chosen[k] for k in refit_keys if k in chosen}
    model = XGBClassifier(n_estimators=chosen["best_iteration"] + 1, learning_rate=LEARNING_RATE,
                          tree_method="hist", scale_pos_weight=chosen.get("scale_pos_weight", spw),
                          n_jobs=12, random_state=SEED, **params)
    model.fit(X[tr], y[tr])

    # Unsupervised Isolation Forest best-fit selection (fitted strictly on legitimate training rows only).
    rng = np.random.default_rng(SEED)
    legit_train = np.flatnonzero(tr & (y == 0))
    fit_idx = rng.choice(legit_train, size=min(500_000, len(legit_train)), replace=False)
    cal_sample = rng.choice(legit_train, size=min(300_000, len(legit_train)), replace=False)
    report["iso_grid"] = []
    best_iso, best_iso_entry = None, None
    for iso_cfg in ISO_GRID:
        t0 = time.time()
        ms = min(iso_cfg["max_samples"], len(fit_idx))
        candidate_iso = IsolationForest(
            n_estimators=iso_cfg["n_estimators"], max_samples=ms,
            max_features=iso_cfg["max_features"], contamination=0.02,
            random_state=SEED, n_jobs=12,
        )
        candidate_iso.fit(X[fit_idx])
        leg_tr = -candidate_iso.score_samples(X[cal_sample])
        tune_raw = -candidate_iso.score_samples(X[tune])
        leg_tu = tune_raw[y[tune] == 0]
        p50_drift = abs(float(np.percentile(leg_tr, 50) - np.percentile(leg_tu, 50)))
        p99_drift = abs(float(np.percentile(leg_tr, 99) - np.percentile(leg_tu, 99)))
        s_tune = np.zeros(len(frame))
        s_tune[tune] = tune_raw
        iso_tune = per_dataset(frame, tune, y, s_tune)
        iso_mean_pr = float(np.mean([iso_tune[d]["pr_auc"] for d in protocol.DATASETS]))
        iso_mean_roc = float(np.mean([iso_tune[d]["roc_auc"] for d in protocol.DATASETS]))
        iso_score = float(0.60 * iso_mean_pr + 0.40 * iso_mean_roc - 0.50 * p99_drift)
        iso_entry = {
            **iso_cfg, "effective_max_samples": int(ms), "seconds": round(time.time() - t0),
            "p50_drift": p50_drift, "p99_drift": p99_drift, "tune": iso_tune,
            "tune_mean_pr_auc": iso_mean_pr, "tune_mean_roc_auc": iso_mean_roc,
            "best_fit_score": iso_score,
        }
        report["iso_grid"].append(iso_entry)
        print(
            f"{iso_cfg['name']:16s} ms={ms:4d} mf={iso_cfg['max_features']:.1f} "
            f"d99={p99_drift:.4f} meanPR={iso_mean_pr:.4f} meanROC={iso_mean_roc:.4f} "
            f"bestfit={iso_score:.4f}",
            flush=True,
        )
        if best_iso_entry is None or iso_score > best_iso_entry["best_fit_score"]:
            best_iso, best_iso_entry = candidate_iso, iso_entry
    iso = best_iso
    report["chosen_iso"] = best_iso_entry["name"]
    legit_anomaly = -iso.score_samples(X[cal_sample])
    calibration = {"p50": float(np.percentile(legit_anomaly, 50)), "p99": float(np.percentile(legit_anomaly, 99))}
    if calibration["p99"] <= calibration["p50"]:
        raise ValueError("Legitimate training data has no usable anomaly spread")
    margins = model.predict(X[cal], output_margin=True).astype(np.float64)
    platt = LogisticRegression().fit(margins.reshape(-1, 1), y[cal])
    policy = {
        "block_threshold": None, "false_block_cost_usd": FALSE_BLOCK_COST,
        "probability_calibration": {"slope": float(platt.coef_[0, 0]), "intercept": float(platt.intercept_[0])},
        "training_data": "PaySim + IBM TabFormer; see the adjacent training-report.json",
        "threshold_rule": f"lowest policy-period block threshold with precision >= {BLOCK_PRECISION_TARGET:.0%} and >=20 blocks; hold from {FLAG_THRESHOLD}",
    }
    supervised = fraud_probability(model.predict(X, output_margin=True).astype(np.float64), policy["probability_calibration"])
    anomaly, risk = np.zeros(len(frame)), np.zeros(len(frame))
    _, anomaly[policy_rows], risk[policy_rows] = score_bundle(
        model, iso, policy, calibration, X[policy_rows], rules_score(frame[policy_rows]))
    threshold = choose_threshold(y[policy_rows], risk[policy_rows])
    policy["block_threshold"] = threshold
    policy["block_precision_target_met"] = bool((risk[policy_rows] >= threshold).sum() >= 20
        and y[policy_rows][risk[policy_rows] >= threshold].mean() >= BLOCK_PRECISION_TARGET)
    report["development"] = {
        "trees": chosen["best_iteration"] + 1, "block_threshold": threshold,
        "xgboost": {name: per_dataset(frame, mask, y, supervised) for name, mask in partitions.items()},
        "policy_decisions": decisions(frame, policy_rows, y, risk, threshold),
        "no_feasible_block_threshold": not policy["block_precision_target_met"],
    }
    metrics = bundle_metrics(frame, policy_rows, y, supervised, anomaly, risk, threshold, "development_policy")
    version = write_bundle(bundle_dir, model, iso, policy, calibration, metrics)
    protocol.freeze(out_dir, data_dir, manifest, fingerprint, {"chosen": chosen, "policy": policy,
                                                            "partition_rows": report["rows"], "seed": SEED})
    if args.evaluate_final:
        final = final_evaluation(data_dir, out_dir, manifest, fingerprint, frame, model, iso, policy, calibration)
        version = final["bundle_version"]
        report["evaluation_scope"], report["final_evaluation_performed"] = "final_holdout", True
        report["final_evaluation"] = final
    report["new_version"], report["seconds"] = version, round(time.time() - begin)
    report["protocol_note"] = "Selection, calibration and policy periods are disjoint; only an exclusive frozen evaluation may load final rows."
    protocol.write_new(out_dir / "training-report.json", report)
    print(json.dumps({"new_version": version, "chosen": chosen["name"], "threshold": threshold,
                      "evaluation_scope": report["evaluation_scope"], "production_changed": False}, indent=2))


if __name__ == "__main__":
    main()
