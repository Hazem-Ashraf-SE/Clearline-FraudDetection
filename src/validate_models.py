"""Develop a local research bundle, then evaluate its frozen predictions once."""
import argparse
from hashlib import sha256
import importlib.metadata
from io import BytesIO
import json
from pathlib import Path
from datetime import datetime, timezone
from time import perf_counter
from types import SimpleNamespace
import tracemalloc

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import DMatrix, XGBClassifier
from xgboost.callback import EarlyStopping

from app.main import load_models, model_details
from src.features import AUTH_FEATURE_ORDER
from src.model_artifacts import FILES, MANIFEST, load_artifacts, write_manifest
from src.model_evaluation import RuleSignals, choose_threshold, metrics, paired_intervals, plot_results, stability_index
from src.research_data import (
    CONTEXT_SEED, DEVELOPMENT, FINAL, FINAL_WARMUP_DAYS, SHIFT_SEED, audit, chronological_cutoffs, cohort,
    fingerprint, group_held_out, replay, shift_cases,
)
from src.risk_engine import FALSE_BLOCK_COST, MODEL_DIR, blend, fraud_probability, normalize_anomaly_score

FIT_THREADS = 3
MODEL_SEED = 42
POLICIES = {"rules", "reference_hybrid", "optimized_hybrid", "xgb_rules"}
PROBABILITIES = {"prevalence", "reference_xgb", "optimized_xgb", "logistic", "random_forest", "hist_gradient"}
XGB_TRIALS = (
    {"max_depth": 5, "min_child_weight": 1, "learning_rate": .05, "n_estimators": 400, "subsample": .85,
     "colsample_bytree": .85, "gamma": 0, "reg_alpha": 0, "reg_lambda": 1, "weight_factor": 1},
    {"max_depth": 3, "min_child_weight": 5, "learning_rate": .07, "n_estimators": 300, "subsample": .9,
     "colsample_bytree": .9, "gamma": 0, "reg_alpha": .15, "reg_lambda": 5, "weight_factor": .4},
    {"max_depth": 4, "min_child_weight": 4, "learning_rate": .04, "n_estimators": 440, "subsample": .8,
     "colsample_bytree": .75, "gamma": .15, "reg_alpha": .25, "reg_lambda": 4, "weight_factor": .65},
    {"max_depth": 6, "min_child_weight": 7, "learning_rate": .06, "n_estimators": 340, "subsample": .8,
     "colsample_bytree": .8, "gamma": .35, "reg_alpha": .5, "reg_lambda": 8, "weight_factor": .65},
    {"max_depth": 2, "min_child_weight": 8, "learning_rate": .09, "n_estimators": 350, "subsample": 1.,
     "colsample_bytree": 1., "gamma": .4, "reg_alpha": .5, "reg_lambda": 12, "weight_factor": .25},
    {"max_depth": 5, "min_child_weight": 3, "learning_rate": .07, "n_estimators": 300, "subsample": .7,
     "colsample_bytree": 1., "gamma": .3, "reg_alpha": .1, "reg_lambda": 3, "weight_factor": .5},
)
ISO_TRIALS = (
    {"n_estimators": 100, "max_samples": 256, "contamination": "auto", "max_features": 1.},
    {"n_estimators": 100, "max_samples": 256, "contamination": .02, "max_features": 1.},
    {"n_estimators": 160, "max_samples": 512, "contamination": "auto", "max_features": .8},
    {"n_estimators": 200, "max_samples": 1024, "contamination": .015, "max_features": 1.},
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def reference_model():
    state = SimpleNamespace()
    load_models(state, MODEL_DIR)
    return state


def matrix(frame, order=AUTH_FEATURE_ORDER):
    return frame[order].to_numpy(dtype=np.float32)


def xgb_fit(rows, parameters, seed=MODEL_SEED, evaluation=None):
    config = parameters.copy()
    weight = config.pop("weight_factor")
    x, y = matrix(rows), rows.is_fraud.to_numpy()
    callbacks = [EarlyStopping(rounds=25, save_best=True)] if evaluation is not None else None
    model = XGBClassifier(
        **config, n_jobs=FIT_THREADS, random_state=seed, tree_method="hist", eval_metric="aucpr",
        scale_pos_weight=weight * (y == 0).sum() / (y == 1).sum(), callbacks=callbacks,
    )
    model.fit(x, y, eval_set=[(matrix(evaluation), evaluation.is_fraud)] if evaluation is not None else None,
              verbose=False)
    return model


def iso_fit(rows, parameters, seed=MODEL_SEED):
    model = IsolationForest(**parameters, random_state=seed, n_jobs=FIT_THREADS)
    model.fit(matrix(rows.loc[rows.is_fraud.eq(0)]))
    return model


def ap(model, rows, family):
    x = matrix(rows)
    score = model.predict(x, output_margin=True) if family == "xgb" else -model.score_samples(x)
    return float(average_precision_score(rows.is_fraud, score))


def search(folds):
    rankings = {}
    for family, settings, fit in (("xgb", XGB_TRIALS, xgb_fit), ("iso", ISO_TRIALS, iso_fit)):
        trials = []
        for parameters in settings:
            measurements = []
            for fit_rows, next_rows in folds:
                model = fit(fit_rows, parameters, evaluation=next_rows) if family == "xgb" else fit(fit_rows, parameters)
                item = {"training_rows": len(fit_rows), "validation_rows": len(next_rows),
                        "validation_fraud": int(next_rows.is_fraud.sum()),
                        "training_fraud": int(fit_rows.is_fraud.sum()),
                        "training_ap": ap(model, fit_rows, family), "validation_ap": ap(model, next_rows, family)}
                if family == "xgb":
                    item["rounds"] = model.get_booster().num_boosted_rounds()
                else:
                    item["offset"] = float(model.offset_)
                measurements.append(item)
            mean = float(np.mean([item["validation_ap"] for item in measurements]))
            trials.append({"parameters": parameters, "folds": measurements, "mean_validation_ap": mean})
            print(f"{family} trial {len(trials)}/{len(settings)}: validation AP {mean:.6f}", flush=True)
        rankings[family] = trials
    return rankings


def raw_score(name, estimator, x):
    if name == "optimized_xgb":
        return estimator.predict(x, output_margin=True)
    if name == "logistic":
        return estimator.decision_function(x)
    p = np.clip(estimator.predict_proba(x)[:, 1], 1e-7, 1 - 1e-7)
    return np.log(p / (1 - p))


def fit_models(train, calibration, rankings):
    winners = {name: max(trials, key=lambda trial: trial["mean_validation_ap"]) for name, trials in rankings.items()}
    xgb_config = dict(winners["xgb"]["parameters"])
    xgb_config["n_estimators"] = int(np.median([row["rounds"] for row in winners["xgb"]["folds"]]))
    iso_config = winners["iso"]["parameters"]
    estimators = {
        "optimized_xgb": xgb_fit(train, xgb_config),
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=400)),
        "random_forest": RandomForestClassifier(n_estimators=130, max_depth=12, min_samples_leaf=8,
                                               max_features=.6, class_weight="balanced_subsample",
                                               random_state=MODEL_SEED, n_jobs=FIT_THREADS),
        "hist_gradient": HistGradientBoostingClassifier(
            max_iter=150, max_leaf_nodes=15, min_samples_leaf=30, l2_regularization=3,
            class_weight="balanced", early_stopping=False, random_state=MODEL_SEED,
        ),
    }
    for name, estimator in estimators.items():
        if name != "optimized_xgb":
            estimator.fit(matrix(train), train.is_fraud)
    calibrated = {}
    y = calibration.is_fraud
    for name, estimator in estimators.items():
        margins = raw_score(name, estimator, matrix(calibration))
        calibrator = LogisticRegression(random_state=MODEL_SEED).fit(margins[:, None], y)
        calibrated[name] = {"slope": float(calibrator.coef_[0, 0]), "intercept": float(calibrator.intercept_[0])}
    iso = iso_fit(train, iso_config)
    p50, p99 = np.quantile(-iso.score_samples(matrix(train.loc[train.is_fraud.eq(0)])), [.50, .99])
    if not (0 <= p50 < p99 <= 1 and calibrated["optimized_xgb"]["slope"] > 0):
        raise RuntimeError("Candidate calibration does not satisfy the serving policy")
    return {
        "estimators": estimators, "probability": calibrated, "isolation": iso,
        "anomaly": {"p50": float(p50), "p99": float(p99)}, "xgb_config": xgb_config, "iso_config": iso_config,
        "prevalence": float(train.is_fraud.mean()),
    }


def scores(frame, candidate, reference):
    x = matrix(frame)
    records = frame[[*AUTH_FEATURE_ORDER, "session_verified"]]
    rules = RuleSignals.from_frame(records)
    values = {"prevalence": np.full(len(frame), candidate["prevalence"]), "rules": rules.score}
    for name, estimator in candidate["estimators"].items():
        values[name] = fraud_probability(raw_score(name, estimator, x), candidate["probability"][name])
    xr = matrix(frame, reference.feature_order)
    values["reference_xgb"] = fraud_probability(reference.xgb.predict(xr, output_margin=True),
                                                 reference.policy["probability_calibration"])
    values["optimized_isolation"] = -candidate["isolation"].score_samples(x)
    values["reference_isolation"] = -reference.iso.score_samples(xr)
    values["optimized_hybrid"] = blend(
        values["optimized_xgb"], normalize_anomaly_score(-values["optimized_isolation"], candidate["anomaly"]), rules.score,
    )
    values["reference_hybrid"] = blend(
        values["reference_xgb"], normalize_anomaly_score(-values["reference_isolation"], reference.calibration), rules.score,
    )
    values["xgb_rules"] = .75 * values["optimized_xgb"] + .25 * rules.score
    return values, rules


def decisions(values, rules, thresholds):
    return {
        name: rules.actions(score, thresholds[name]) if name in POLICIES else (score >= thresholds[name], None)
        for name, score in values.items()
    }


def results(frame, values, actions):
    return {name: metrics(frame, score, *actions[name], probability=name in PROBABILITIES)
            for name, score in values.items()}


def measure(frame, candidate, reference):
    values, rules = scores(frame, candidate, reference)
    return results(frame, values, decisions(values, rules, candidate["thresholds"]))


def describe(frame):
    return {"rows": len(frame), "fraud": int(frame.is_fraud.sum()), "customers": int(frame.user_id.nunique()),
            "start": frame.timestamp.min().isoformat(), "end": frame.timestamp.max().isoformat()}


def study_inputs():
    files = ("data/generate_dataset.py", "src/features.py", "src/risk_engine.py", "src/research_data.py",
             "src/model_evaluation.py", "src/validate_models.py", "src/synthetic.py", "app/schemas.py")
    root = MODEL_DIR.parent
    return {name: digest(root / name) for name in files}


def develop(args):
    sources = study_inputs()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    historical = pd.read_csv(args.transactions, keep_default_na=False)
    raw = cohort(DEVELOPMENT, "DEV")
    frame = replay(raw)
    boundaries = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    a, b, c, d, e, f, g = boundaries
    groups = frame.user_id.map(group_held_out)
    eligible = frame.loc[~groups]
    at = eligible.timestamp
    folds = [
        (eligible.loc[at < a], eligible.loc[(at >= a) & (at < b)]),
        (eligible.loc[at < b], eligible.loc[(at >= b) & (at < c)]),
    ]
    train, calibration, validation = eligible.loc[at < c], eligible.loc[(at >= c) & (at < d)], eligible.loc[(at >= d) & (at < e)]
    rankings = search(folds)
    candidate = fit_models(train, calibration, rankings)
    reference = reference_model()
    values, rules = scores(validation, candidate, reference)
    sensitivity = {name: choose_threshold(validation, score, rules if name in POLICIES else None)
                   for name, score in values.items() if name != "reference_hybrid"}
    candidate["thresholds"] = {name: item["value"] for name, item in sensitivity.items()}
    candidate["thresholds"]["reference_hybrid"] = reference.policy["block_threshold"]
    candidate["validation_hybrid"] = sensitivity["optimized_hybrid"]
    learning, seeds = {}, {}
    for family, fit, config, fitted in (
        ("xgb", xgb_fit, candidate["xgb_config"], candidate["estimators"]["optimized_xgb"]),
        ("iso", iso_fit, candidate["iso_config"], candidate["isolation"]),
    ):
        learning[family] = []
        for fraction in (.25, .5, 1.):
            point = train.iloc[:int(len(train) * fraction)]
            estimator = fitted if fraction == 1 else fit(point, config)
            learning[family].append({"training_rows": len(point), "training_fraud": int(point.is_fraud.sum()),
                                     "training_ap": ap(estimator, point, family),
                                     "validation_ap": ap(estimator, validation, family)})
        seeds[family] = {seed: ap(fitted if seed == MODEL_SEED else fit(train, config, seed), validation, family)
                         for seed in (17, MODEL_SEED, 71)}
    segments = {
        "training": train, "calibration": calibration, "policy_validation": validation,
        "oot_1": eligible.loc[(at >= e) & (at < f)], "oot_2": eligible.loc[(at >= f) & (at < g)],
        "oot_3": eligible.loc[at >= g], "unseen_group": frame.loc[groups & frame.timestamp.ge(e)],
    }
    payload = {
        "created_utc": datetime.now(timezone.utc).isoformat(), "historical_csv_sha256": digest(args.transactions),
        "historical_data": audit(historical), "development_sha256": fingerprint(raw), "development_data": audit(raw),
        "historical_reference_metrics": reference.metrics, "reference_version": reference.model_version,
        "generation": {"development": DEVELOPMENT, "locked_final": FINAL, "context_seed": CONTEXT_SEED,
                       "shift_seed": SHIFT_SEED, "warmup_days": FINAL_WARMUP_DAYS},
        "dependencies": {name: importlib.metadata.version(name) for name in
                         ("numpy", "pandas", "scikit-learn", "xgboost", "joblib", "matplotlib")},
        "feature_schema": AUTH_FEATURE_ORDER, "cutoffs": [stamp.isoformat() for stamp in boundaries],
        "group_overlap": len(set(train.user_id) & set(segments["unseen_group"].user_id)),
        "windows": {name: describe(part) for name, part in segments.items()},
        "benchmark": {name: measure(part, candidate, reference) for name, part in segments.items()},
        "search": rankings, "chosen_xgb": candidate["xgb_config"], "chosen_isolation": candidate["iso_config"],
        "thresholds": candidate["thresholds"], "policy_search": sensitivity,
        "learning": learning, "seed_stability": seeds,
        "reference_hyperparameters": {"xgb": {**reference.xgb.get_params(), "missing": "NaN"},
                                     "iso": reference.iso.get_params(),
                                     "policy": reference.policy},
        "development_calibration": candidate["probability"],
    }
    # Freeze a small, label-free reference slice for drift bins.
    candidate["drift_reference"] = {"optimized_xgb": values["optimized_xgb"],
                                    "reference_xgb": values["reference_xgb"],
                                    **{name: validation[name].to_numpy() for name in
                                       ("amount", "txns_last_10min", "is_new_device", "amount_over_user_avg")}}
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(candidate, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"),
                                     "reference_version": reference.model_version, "sources": sources})
    print(f"Frozen selection and thresholds at {out}", flush=True)


def candidate_state(candidate):
    model = candidate["estimators"]["optimized_xgb"]
    return SimpleNamespace(xgb=model, booster=model.get_booster(), iso=candidate["isolation"],
                           feature_order=AUTH_FEATURE_ORDER, calibration=candidate["anomaly"], model_version="research",
                           policy={"block_threshold": candidate["thresholds"]["optimized_hybrid"],
                                   "probability_calibration": candidate["probability"]["optimized_xgb"]})


def explanations(state, frame):
    indexes = np.linspace(0, len(frame) - 1, 400, dtype=int)
    x = matrix(frame.iloc[indexes], state.feature_order)
    contributions = state.booster.predict(DMatrix(x, nthread=1), pred_contribs=True)
    margins = state.xgb.predict(x, output_margin=True)
    if contributions.shape != (len(x), len(state.feature_order) + 1) or not np.isfinite(contributions).all():
        raise RuntimeError("Unexpected TreeSHAP output")
    error = float(np.abs(contributions.sum(axis=1) - margins).max())
    if error > 1e-3:
        raise RuntimeError("TreeSHAP contributions do not reconstruct the authorized model margin")
    most_important = np.argsort(-np.abs(contributions[:, :-1]).mean(axis=0))
    rows = frame.iloc[indexes[:60]].to_dict("records")
    first = model_details(state, rows[0])
    deterministic = first == model_details(state, rows[0])
    timings = []
    for row in rows:
        start = perf_counter()
        model_details(state, row)
        timings.append(1000 * (perf_counter() - start))
    tracemalloc.start()
    model_details(state, rows[0])
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "shap_rows": len(x), "shape": list(contributions.shape), "max_margin_error": error,
        "base_value_range": [float(contributions[:, -1].min()), float(contributions[:, -1].max())],
        "deterministic_full_response_for_one_input": deterministic,
        "mean_abs_shap": {state.feature_order[j]: float(np.abs(contributions[:, j]).mean()) for j in most_important},
        "effective_xgb_rounds": state.booster.num_boosted_rounds(), "isolation_trees": len(state.iso.estimators_),
        "latency_rows": len(rows), "latency_ms_p50": float(np.median(timings)),
        "latency_ms_p95": float(np.quantile(timings, .95)), "one_score_python_peak_bytes": peak,
    }


def export_bundle(path, candidate, result):
    path.mkdir(exist_ok=False)
    xgb_result = result["optimized_xgb"]
    hybrid = result["optimized_hybrid"]
    policy = {
        "block_threshold": candidate["thresholds"]["optimized_hybrid"], "false_block_cost_usd": FALSE_BLOCK_COST,
        "validation_cost_usd": candidate["validation_hybrid"]["validation_cost"],
        "probability_calibration": candidate["probability"]["optimized_xgb"],
    }
    report = {
        "evaluation_scope": "independent synthetic cohort after 14-day profile warm-up",
        "holdout_rows": hybrid["rows"],
        "xgboost": {"pr_auc": xgb_result["ap"], "roc_auc": xgb_result["roc_auc"], "brier_score": xgb_result["brier"]},
        "isolation_forest_pr_auc": result["optimized_isolation"]["ap"],
        "automated_block": {"true_positives": hybrid["tp"], "false_positives": hybrid["fp"],
                            "missed_fraud": hybrid["fn"], "estimated_cost_usd": hybrid["proxy_cost_usd"]},
    }
    for name, payload in (("decision_policy", policy), ("anomaly_calibration", candidate["anomaly"]),
                          ("metrics", report), ("feature_order", AUTH_FEATURE_ORDER)):
        write_json(path / f"{name}.json", payload)
    joblib.dump(candidate["estimators"]["optimized_xgb"], path / "xgb_model.joblib")
    joblib.dump(candidate["isolation"], path / "iso_forest.joblib")
    write_manifest(path)
    return load_artifacts(path)[1]


def evaluate(args):
    out = args.output.resolve()
    with (out / "frozen.json").open(encoding="utf-8") as file:
        lock = json.load(file)
    frozen = (out / "frozen.joblib").read_bytes()
    if (lock["state_sha256"] != sha256(frozen).hexdigest() or lock["sources"] != study_inputs()
            or lock["development_sha256"] != digest(out / "development.json")):
        raise RuntimeError("Frozen local experiment or code changed")
    reference = reference_model()
    if reference.model_version != lock["reference_version"]:
        raise RuntimeError("The reference bundle changed")
    # Only load the research snapshot generated locally by develop.
    candidate = joblib.load(BytesIO(frozen))
    development = json.loads((out / "development.json").read_text(encoding="utf-8"))
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    raw = cohort(FINAL, "FINAL")
    all_rows = replay(raw)
    cutoff = pd.Timestamp(FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    final = all_rows.loc[all_rows.timestamp.ge(cutoff)].reset_index(drop=True)
    values, rules = scores(final, candidate, reference)
    actions = decisions(values, rules, candidate["thresholds"])
    result = results(final, values, actions)
    # A separate designed stress suite reports scenario-level outcomes as well as totals.
    stress = shift_cases()
    sv, sr = scores(stress, candidate, reference)
    sa = decisions(sv, sr, candidate["thresholds"])
    compared = ("reference_hybrid", "optimized_hybrid", "xgb_rules")
    by_scenario = {}
    for scenario, indexes in stress.groupby("fraud_type").indices.items():
        by_scenario[scenario] = {
            name: metrics(stress.iloc[indexes], sv[name][indexes], sa[name][0][indexes], sa[name][1][indexes])
            for name in compared
        }
    windows = {}
    for period, group in final.groupby(final.timestamp.dt.strftime("%Y-%m")):
        idx = group.index.to_numpy()
        windows[period] = {name: metrics(group, values[name][idx], actions[name][0][idx], actions[name][1][idx]
                                        if actions[name][1] is not None else None, probability=name in PROBABILITIES)
                           for name in (*compared, "reference_xgb", "optimized_xgb")}
    bootstrap = paired_intervals(final, values["reference_hybrid"], actions["reference_hybrid"][0],
                                 values["optimized_hybrid"], actions["optimized_hybrid"][0])
    drift = {name: stability_index(baseline, values[name] if name in values else final[name].to_numpy())
             for name, baseline in candidate["drift_reference"].items()}
    raw_calibration = {
        "reference_xgb": float(brier_score_loss(final.is_fraud, reference.xgb.predict_proba(
            matrix(final, reference.feature_order))[:, 1])),
        "optimized_xgb": float(brier_score_loss(final.is_fraud, candidate["estimators"]["optimized_xgb"].
                                              predict_proba(matrix(final))[:, 1])),
    }
    explanation = {"reference": explanations(reference, final), "candidate": explanations(candidate_state(candidate), final)}
    version = export_bundle(out / "candidate", candidate, result)
    for label, directory in (("reference", MODEL_DIR), ("candidate", out / "candidate")):
        explanation[label]["artifact_bytes"] = sum((directory / name).stat().st_size for name in
                                                   ("xgb_model.joblib", "iso_forest.joblib"))
    payload = {
        "final_generated_rows": len(raw), "final_sha256": fingerprint(raw), "final": describe(final),
        "warmup_rows": len(all_rows) - len(final), "benchmark": result,
        "strict_final_seed": FINAL["seed"], "bootstrap": bootstrap,
        "monthly": windows, "stress": {"aggregate": results(stress, sv, sa), "by_scenario": by_scenario},
        "psi_vs_policy_validation": drift, "uncalibrated_brier": raw_calibration,
        "explanations_resources": explanation,
        "candidate_version": version, "candidate_hashes": {name: digest(out / "candidate" / name) for name in (*FILES, MANIFEST)},
    }
    write_json(out / "evaluation.json", payload)
    plot_results(out / "model-quality.png",
                 {name: (final.is_fraud, values[name]) for name in
                  ("reference_hybrid", "optimized_hybrid", "xgb_rules", "logistic", "hist_gradient")},
                 development["learning"], {name: result[name]["reliability"] for name in
                                           ("reference_xgb", "optimized_xgb")})
    for name in compared:
        print(name, {key: result[name][key] for key in ("ap", "recall", "fpr", "proxy_cost_usd")}, flush=True)
    print(f"Independent results and candidate {version} at {out}", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    for action in ("develop", "evaluate"):
        parser = actions.add_parser(action)
        parser.add_argument("--output", type=Path, required=True)
        if action == "develop":
            parser.add_argument("--transactions", default=Path("data/transactions.csv"), type=Path)
    args = cli.parse_args()
    (develop if args.action == "develop" else evaluate)(args)
