"""Phase 4 offline study: external data, transfer and a frozen candidate.

Stages (each writes only inside ``--output``):

  develop   Replay the Phase 3 synthetic development cohort and the Fraud
            Detection Handbook corpus under the unchanged feature contract,
            select the external-data weight on development validation only,
            calibrate, choose the threshold and freeze the candidate.
  evaluate  Write an exclusive marker, then score frozen models once on a new
            synthetic cohort, Handbook held-out customers in a later time
            window, the designed stress suite and the Phase 3 cohort.
  ulb       Separate benchmark on the ULB PCA dataset in its own feature space.

The serving bundle in ``models/`` is read-only here.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.metadata
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from src.external_data import (
    PROCESSED, SOURCES, audit_handbook, audit_ulb, combined_digest, handbook_to_wallet_schema, load_handbook,
    load_ulb,
)
from src.features import AUTH_FEATURE_ORDER
from src.model_artifacts import FILES, MANIFEST, load_artifacts, write_manifest
from src.model_evaluation import FPR_BUDGET, RuleSignals, choose_threshold, metrics, paired_intervals
from src.research_data import (
    DEVELOPMENT, FINAL, FINAL_WARMUP_DAYS, audit, chronological_cutoffs, cohort, fingerprint, group_held_out,
    replay, shift_cases,
)
from src.risk_engine import FALSE_BLOCK_COST, FLAG_THRESHOLD, MODEL_DIR, blend, fraud_probability, normalize_anomaly_score
from src.validate_models import candidate_state, digest, explanations, matrix, reference_model, write_json

ROOT = MODEL_DIR.parent
PHASE3 = ROOT / "models" / "research" / "phase3-frozen"
THREADS = 6
SEED = 42
FINAL4 = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012, "start_date": "2026-09-01", "seed": 731177}
# Handbook partitions. Held-out customers never contribute fit, calibration or
# policy rows; their events before TEST_START only warm their profiles.
HB_FIT_END, HB_CAL_END, HB_VAL_END = (pd.Timestamp(day, tz="UTC") for day in ("2018-07-01", "2018-08-01", "2018-08-21"))
HB_TEST_START = HB_VAL_END
# Scenario 1 labels every amount above 220 as fraud and scenario 2 labels every
# payment at a compromised terminal; neither is learnable within the wallet
# contract (no terminal feature), so both stay out of supervised targets.
HB_TRAIN_TYPES = {"NONE", "HB_S3"}
ALPHAS = (.25, .5, 1.)
POLICY_GRID = np.round(np.linspace(FLAG_THRESHOLD, 1, 111), 3)


def hb_held_out(user):
    return sha256(user.encode()).digest()[1] % 4 == 0


def study_inputs():
    files = ("data/generate_dataset.py", "src/features.py", "src/risk_engine.py", "src/research_data.py",
             "src/model_evaluation.py", "src/validate_models.py", "src/synthetic.py", "app/schemas.py",
             "src/external_data.py", "src/phase4_study.py")
    return {name: digest(ROOT / name) for name in files}


def handbook_frame():
    """Replay the full Handbook corpus once and cache it with its fingerprints."""
    cache = PROCESSED / "handbook_replay.parquet"
    meta = PROCESSED / "handbook_replay.json"
    raw, digests = load_handbook()
    source = combined_digest(digests)
    if cache.exists() and meta.exists() and json.loads(meta.read_text())["source_sha256"] == source:
        return pd.read_parquet(cache), json.loads(meta.read_text())
    wallet = handbook_to_wallet_schema(raw)
    frame = replay(wallet)
    info = {"source_sha256": source, "files": len(digests), "audit": audit_handbook(raw),
            "wallet_rows": len(wallet), "wallet_sha256": fingerprint(wallet)}
    PROCESSED.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(cache, index=False)
    meta.write_text(json.dumps(info, indent=2, default=str), encoding="utf-8")
    return frame, info


def synthetic_development():
    raw = cohort(DEVELOPMENT, "DEV")
    frame = replay(raw)
    boundaries = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    _, _, c, d, e, f, g = boundaries
    groups = frame.user_id.map(group_held_out)
    eligible = frame.loc[~groups]
    at = eligible.timestamp
    parts = {"train": eligible.loc[at < c], "calibration": eligible.loc[(at >= c) & (at < d)],
             "validation": eligible.loc[(at >= d) & (at < e)], "oot": eligible.loc[at >= e],
             "unseen_group": frame.loc[groups & frame.timestamp.ge(e)]}
    return raw, parts


def handbook_development(frame):
    held = frame.user_id.map(hb_held_out)
    dev, at = frame.loc[~held], frame.loc[~held].timestamp
    target = dev.fraud_type.isin(HB_TRAIN_TYPES)
    parts = {"train": dev.loc[(at < HB_FIT_END) & target],
             "calibration": dev.loc[(at >= HB_FIT_END) & (at < HB_CAL_END) & target],
             "validation": dev.loc[(at >= HB_CAL_END) & (at < HB_VAL_END) & target],
             "validation_all_scenarios": dev.loc[(at >= HB_CAL_END) & (at < HB_VAL_END)]}
    return parts


def handbook_test(frame):
    held = frame.user_id.map(hb_held_out)
    return frame.loc[held & frame.timestamp.ge(HB_TEST_START)].reset_index(drop=True)


def domain_weights(syn, hb, alpha):
    return np.r_[np.ones(len(syn)), np.full(len(hb), alpha * len(syn) / max(len(hb), 1))]


def fit_xgb(rows, weights, config, seed=SEED):
    config = dict(config)
    factor = config.pop("weight_factor")
    y = rows.is_fraud.to_numpy()
    model = XGBClassifier(**config, n_jobs=THREADS, random_state=seed, tree_method="hist", eval_metric="aucpr",
                          scale_pos_weight=factor * weights[y == 0].sum() / weights[y == 1].sum())
    model.fit(matrix(rows), y, sample_weight=weights, verbose=False)
    return model


def fit_isolation(syn, hb, config, seed=SEED, per_domain=60000, domains=("synthetic", "handbook")):
    """Legitimate-only forest with equal legitimate samples from each selected domain."""
    rng = np.random.default_rng(seed)
    pools = [part.loc[part.is_fraud.eq(0)] for name, part in (("synthetic", syn), ("handbook", hb)) if name in domains]
    sample = pd.concat([pool.iloc[rng.choice(len(pool), min(per_domain, len(pool)), replace=False)] for pool in pools])
    model = IsolationForest(**config, random_state=seed, n_jobs=THREADS).fit(matrix(sample))
    p50, p99 = np.quantile(-model.score_samples(matrix(sample)), [.5, .99])
    return model, {"p50": float(p50), "p99": float(p99)}


def platt(margins, y, weights):
    model = LogisticRegression(random_state=SEED).fit(margins[:, None], y, sample_weight=weights)
    return {"slope": float(model.coef_[0, 0]), "intercept": float(model.intercept_[0])}


def bundles():
    """Reference serving bundle and the frozen Phase 3 candidate, both read-only."""
    reference = reference_model()
    lock = json.loads((PHASE3 / "frozen.json").read_text(encoding="utf-8"))
    payload = (PHASE3 / "frozen.joblib").read_bytes()
    if sha256(payload).hexdigest() != lock["state_sha256"]:
        raise RuntimeError("Phase 3 frozen state changed")
    phase3 = joblib.load(BytesIO(payload))
    return {
        "reference": SimpleNamespace(xgb=reference.xgb, iso=reference.iso, order=reference.feature_order,
                                     probability=reference.policy["probability_calibration"],
                                     anomaly=reference.calibration, threshold=reference.policy["block_threshold"],
                                     version=reference.model_version),
        "phase3": SimpleNamespace(xgb=phase3["estimators"]["optimized_xgb"], iso=phase3["isolation"],
                                  order=AUTH_FEATURE_ORDER, probability=phase3["probability"]["optimized_xgb"],
                                  anomaly=phase3["anomaly"], threshold=phase3["thresholds"]["optimized_hybrid"],
                                  version="036592913ee4"),
    }, reference


def bundle_scores(bundle, frame, rules):
    x = matrix(frame, bundle.order)
    probability = fraud_probability(bundle.xgb.predict(x, output_margin=True), bundle.probability)
    anomaly = normalize_anomaly_score(bundle.iso.score_samples(x), bundle.anomaly)
    return {"xgb": probability, "isolation_raw": -bundle.iso.score_samples(x),
            "hybrid": blend(probability, anomaly, rules.score)}


def evaluate_set(frame, models, *, by_type=True):
    rules = RuleSignals.from_frame(frame[[*AUTH_FEATURE_ORDER, "session_verified"]])
    output, raw = {}, {}
    for name, bundle in models.items():
        values = bundle_scores(bundle, frame, rules)
        blocked, held = rules.actions(values["hybrid"], bundle.threshold)
        raw[name] = (values, blocked, held)
        result = {"hybrid": metrics(frame, values["hybrid"], blocked, held),
                  "xgb_probability": metrics(frame, values["xgb"], values["xgb"] >= .5, probability=True),
                  "isolation": metrics(frame, values["isolation_raw"], np.zeros(len(frame), bool))}
        result["xgb_probability"]["ece"] = ece(result["xgb_probability"]["reliability"])
        if by_type:
            result["by_type"] = {
                kind: {"rows": len(index), "blocked": int(blocked[index].sum()), "held": int(held[index].sum()),
                       "amount_blocked_share": float(frame.amount.to_numpy()[index][blocked[index]].sum()
                                                     / max(frame.amount.to_numpy()[index].sum(), 1e-9))}
                for kind, index in frame.groupby("fraud_type").indices.items()}
        output[name] = result
    return output, raw, rules


def ece(reliability):
    total = sum(bucket["n"] for bucket in reliability)
    return float(sum(bucket["n"] * abs(bucket["mean_prediction"] - bucket["observed_fraud"])
                     for bucket in reliability) / total)


def threshold_curve(frame, scores, rules):
    y = frame.is_fraud.to_numpy(bool)
    rows = []
    for threshold in (.45, .47, .5, .55, .6, .65, .7, .8):
        blocked, held = rules.actions(scores, threshold)
        rows.append({"threshold": threshold, "recall": float((blocked & y).sum() / max(y.sum(), 1)),
                     "fpr": float((blocked & ~y).sum() / max((~y).sum(), 1)),
                     "legitimate_holds": int((held & ~y).sum())})
    return rows


def choose_joint_threshold(domains, ceilings=None):
    """Lowest mean per-1,000 cost subject to a false-block ceiling in every domain.

    The ceiling is the 0.5% budget, tightened (Phase 4 v2) to the lowest
    false-block rate any existing bundle achieves on the same validation window.
    """
    ceilings = ceilings or [FPR_BUDGET] * len(domains)
    options = []
    for threshold in POLICY_GRID:
        costs, fprs = [], []
        for frame, scores, rules in domains:
            y = frame.is_fraud.to_numpy(bool)
            amount = frame.amount.to_numpy(float)
            blocked, _ = rules.actions(scores, threshold)
            fp = (blocked & ~y).sum()
            fprs.append(fp / max((~y).sum(), 1))
            costs.append((FALSE_BLOCK_COST * fp + amount[y & ~blocked].sum()) / len(frame) * 1000)
        options.append((threshold, float(np.mean(costs)), [float(v) for v in fprs], [float(v) for v in costs]))
    excess = [max(f / c for f, c in zip(item[2], ceilings)) for item in options]
    feasible = [i for i, value in enumerate(excess) if value <= 1]
    index = (min(feasible, key=lambda i: (options[i][1], -options[i][0])) if feasible
             else min(range(len(options)), key=lambda i: (excess[i], options[i][1])))
    best = options[index]
    return {"value": float(best[0]), "mean_cost_per_1000": best[1], "validation_fpr_by_domain": best[2],
            "validation_cost_per_1000_by_domain": best[3], "ceilings": [float(c) for c in ceilings],
            "budget_met": bool(feasible)}


def describe(frame):
    return {"rows": len(frame), "fraud": int(frame.is_fraud.sum()), "customers": int(frame.user_id.nunique()),
            "start": frame.timestamp.min().isoformat(), "end": frame.timestamp.max().isoformat(),
            "types": frame.fraud_type.value_counts().to_dict()}


def develop(args):
    sources = study_inputs()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    models, reference = bundles()
    phase3_config = joblib.load(BytesIO((PHASE3 / "frozen.joblib").read_bytes()))
    xgb_config, iso_config = phase3_config["xgb_config"], phase3_config["iso_config"]
    syn_raw, syn = synthetic_development()
    hb_all, hb_info = handbook_frame()
    hb = handbook_development(hb_all)
    print("Replayed development data", {k: len(v) for k, v in syn.items()}, {k: len(v) for k, v in hb.items()},
          flush=True)

    train = pd.concat([syn["train"], hb["train"]], ignore_index=True)
    calibration = pd.concat([syn["calibration"], hb["calibration"]], ignore_index=True)
    rules = {name: RuleSignals.from_frame(part["validation"][[*AUTH_FEATURE_ORDER, "session_verified"]])
             for name, part in (("synthetic", syn), ("handbook", hb))}
    # Non-regression ceiling: the lowest false-block rate of the existing bundles per window.
    ceilings = []
    for name, part in (("synthetic", syn), ("handbook", hb)):
        frame, y = part["validation"], part["validation"].is_fraud.to_numpy(bool)
        rates = [float((rules[name].actions(bundle_scores(models[m], frame, rules[name])["hybrid"],
                                            models[m].threshold)[0] & ~y).sum() / (~y).sum())
                 for m in ("reference", "phase3")]
        ceilings.append(min(FPR_BUDGET, *rates))
    forests = {key: fit_isolation(syn["train"], hb["train"], iso_config, domains=domains)
               for key, domains in (("mixed", ("synthetic", "handbook")), ("synthetic", ("synthetic",)))}
    selection, built = [], {}
    for alpha in ALPHAS:
        xgb = fit_xgb(train, domain_weights(syn["train"], hb["train"], alpha), xgb_config)
        probability = platt(xgb.predict(matrix(calibration), output_margin=True), calibration.is_fraud,
                            domain_weights(syn["calibration"], hb["calibration"], 1.))
        aps = {name: float(average_precision_score(part["validation"].is_fraud,
                                                   xgb.predict(matrix(part["validation"]), output_margin=True)))
               for name, part in (("synthetic", syn), ("handbook", hb))}
        for forest, (iso, anomaly) in forests.items():
            bundle = SimpleNamespace(xgb=xgb, iso=iso, order=AUTH_FEATURE_ORDER, probability=probability,
                                     anomaly=anomaly, threshold=None, version="phase4")
            domains = [(part["validation"], bundle_scores(bundle, part["validation"], rules[name])["hybrid"], rules[name])
                       for name, part in (("synthetic", syn), ("handbook", hb))]
            policy = choose_joint_threshold(domains, ceilings)
            row = {"alpha": alpha, "isolation_fit": forest, "xgb_validation_ap": aps, "policy": policy}
            selection.append(row)
            built[(alpha, forest)] = (bundle, policy)
            print("trial", {k: row[k] for k in ("alpha", "isolation_fit")}, policy, flush=True)
    best = min(selection, key=lambda row: (not row["policy"]["budget_met"], row["policy"]["mean_cost_per_1000"],
                                           row["alpha"]))
    alpha = best["alpha"]
    candidate, policy = built[(alpha, best["isolation_fit"])]
    candidate.threshold = policy["value"]
    xgb, iso, anomaly, probability = candidate.xgb, candidate.iso, candidate.anomaly, candidate.probability
    if not (probability["slope"] > 0 and 0 <= anomaly["p50"] < anomaly["p99"] <= 1):
        raise RuntimeError("Candidate calibration does not satisfy the serving policy")
    domains = [(part["validation"], bundle_scores(candidate, part["validation"], rules[name])["hybrid"], rules[name])
               for name, part in (("synthetic", syn), ("handbook", hb))]
    synthetic_only = choose_threshold(domains[0][0], domains[0][1], domains[0][2])
    models["phase4"] = candidate

    diagnostics = {}
    for name, part in (("synthetic_validation", syn["validation"]), ("synthetic_oot", syn["oot"]),
                       ("synthetic_unseen_group", syn["unseen_group"]),
                       ("handbook_validation_all_scenarios", hb["validation_all_scenarios"])):
        diagnostics[name] = evaluate_set(part, models)[0]
    seeds = {}
    for seed in (17, 71):
        model = fit_xgb(train, domain_weights(syn["train"], hb["train"], alpha), xgb_config, seed)
        seeds[seed] = {name: float(average_precision_score(part.is_fraud, model.predict(matrix(part), output_margin=True)))
                       for name, part in (("synthetic", syn["validation"]), ("handbook", hb["validation"]))}
    seeds[SEED] = best["xgb_validation_ap"]

    state = {"xgb": xgb, "iso": iso, "probability": probability, "anomaly": anomaly, "threshold": candidate.threshold,
             "alpha": alpha, "isolation_fit": best["isolation_fit"], "xgb_config": xgb_config, "iso_config": iso_config}
    payload = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "sources": SOURCES, "handbook": hb_info, "development_sha256": fingerprint(syn_raw),
        "development_data": audit(syn_raw), "reference_version": models["reference"].version,
        "phase3_version": models["phase3"].version, "phase3_frozen_sha256": digest(PHASE3 / "frozen.joblib"),
        "partitions": {"synthetic": {k: describe(v) for k, v in syn.items()},
                       "handbook": {k: describe(v) for k, v in hb.items()},
                       "handbook_cutoffs": [str(x) for x in (HB_FIT_END, HB_CAL_END, HB_VAL_END)],
                       "handbook_customer_overlap_train_vs_test": len(
                           set(hb["train"].user_id) & set(handbook_test(hb_all).user_id))},
        "selection": selection, "false_block_ceilings": ceilings, "chosen_alpha": alpha,
        "chosen_isolation_fit": best["isolation_fit"], "xgb_config": xgb_config, "iso_config": iso_config,
        "probability_calibration": probability, "anomaly_calibration": anomaly, "policy": policy,
        "synthetic_only_threshold_reference": synthetic_only, "seed_stability": seeds,
        "development_diagnostics": diagnostics,
        "dependencies": {name: importlib.metadata.version(name) for name in
                         ("numpy", "pandas", "scikit-learn", "xgboost", "joblib")},
    }
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(state, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"),
                                     "reference_version": models["reference"].version, "sources": sources})
    print(f"Frozen Phase 4 candidate (alpha {alpha}, threshold {candidate.threshold}) at {out}", flush=True)


def export_bundle(path, state, result):
    path.mkdir(exist_ok=False)
    hybrid = result["phase4"]["hybrid"]
    policy = {"block_threshold": state["threshold"], "false_block_cost_usd": FALSE_BLOCK_COST,
              "probability_calibration": state["probability"]}
    report = {"evaluation_scope": "Phase 4 independent synthetic cohort (seed 731177) after 14-day warm-up",
              "holdout_rows": hybrid["rows"],
              "xgboost": {"pr_auc": result["phase4"]["xgb_probability"]["ap"],
                          "roc_auc": result["phase4"]["xgb_probability"]["roc_auc"],
                          "brier_score": result["phase4"]["xgb_probability"]["brier"]},
              "isolation_forest_pr_auc": result["phase4"]["isolation"]["ap"],
              "automated_block": {"true_positives": hybrid["tp"], "false_positives": hybrid["fp"],
                                  "missed_fraud": hybrid["fn"], "estimated_cost_usd": hybrid["proxy_cost_usd"]}}
    for name, payload in (("decision_policy", policy), ("anomaly_calibration", state["anomaly"]),
                          ("metrics", report), ("feature_order", AUTH_FEATURE_ORDER)):
        write_json(path / f"{name}.json", payload)
    joblib.dump(state["xgb"], path / "xgb_model.joblib")
    joblib.dump(state["iso"], path / "iso_forest.joblib")
    write_manifest(path)
    return load_artifacts(path)[1]


def paired(frame, raw, first, second):
    return paired_intervals(frame, raw[first][0]["hybrid"], raw[first][1], raw[second][0]["hybrid"], raw[second][1])


def evaluate(args):
    out = args.output.resolve()
    lock = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    frozen = (out / "frozen.joblib").read_bytes()
    if (lock["state_sha256"] != sha256(frozen).hexdigest() or lock["sources"] != study_inputs()
            or lock["development_sha256"] != digest(out / "development.json")):
        raise RuntimeError("Frozen local experiment or code changed")
    models, reference = bundles()
    if models["reference"].version != lock["reference_version"]:
        raise RuntimeError("The reference bundle changed")
    state = joblib.load(BytesIO(frozen))
    models["phase4"] = SimpleNamespace(xgb=state["xgb"], iso=state["iso"], order=AUTH_FEATURE_ORDER,
                                       probability=state["probability"], anomaly=state["anomaly"],
                                       threshold=state["threshold"], version="phase4")
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")

    sets = {}
    raw4 = cohort(FINAL4, "P4FINAL")
    replayed = replay(raw4)
    cutoff = pd.Timestamp(FINAL4["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    sets["synthetic_phase4_final"] = replayed.loc[replayed.timestamp.ge(cutoff)].reset_index(drop=True)
    raw3 = cohort(FINAL, "FINAL")
    replayed3 = replay(raw3)
    cutoff3 = pd.Timestamp(FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    sets["synthetic_phase3_final"] = replayed3.loc[replayed3.timestamp.ge(cutoff3)].reset_index(drop=True)
    hb_all, _ = handbook_frame()
    sets["handbook_test"] = handbook_test(hb_all)
    sets["handbook_test_in_contract"] = sets["handbook_test"].loc[
        sets["handbook_test"].fraud_type.isin(HB_TRAIN_TYPES)].reset_index(drop=True)
    sets["stress"] = shift_cases()

    results, intervals, thresholds = {}, {}, {}
    for name, frame in sets.items():
        result, raw, rules = evaluate_set(frame, models)
        results[name] = result
        thresholds[name] = {model: threshold_curve(frame, raw[model][0]["hybrid"], rules) for model in models}
        if name != "stress":
            intervals[name] = {"phase4_vs_reference": paired(frame, raw, "reference", "phase4"),
                               "phase4_vs_phase3": paired(frame, raw, "phase3", "phase4")}
        print(name, {model: {k: round(result[model]["hybrid"].get(k, 0), 5) for k in ("ap", "recall", "fpr")}
                     for model in models}, flush=True)
    version = export_bundle(out / "candidate", state, results["synthetic_phase4_final"])
    explanation = {"phase4": explanations(candidate_state({
        "estimators": {"optimized_xgb": state["xgb"]}, "isolation": state["iso"], "anomaly": state["anomaly"],
        "thresholds": {"optimized_hybrid": state["threshold"]}, "probability": {"optimized_xgb": state["probability"]},
    }), sets["synthetic_phase4_final"])}
    explanation["phase4"]["artifact_bytes"] = sum((out / "candidate" / n).stat().st_size
                                                  for n in ("xgb_model.joblib", "iso_forest.joblib"))
    payload = {
        "phase4_final_generated_rows": len(raw4), "phase4_final_sha256": fingerprint(raw4),
        "phase4_final_generation": FINAL4, "warmup_days": FINAL_WARMUP_DAYS,
        "sets": {name: describe(frame) for name, frame in sets.items()},
        "results": results, "paired_bootstrap": intervals, "threshold_curves": thresholds,
        "explanations_resources": explanation, "candidate_version": version,
        "candidate_hashes": {name: digest(out / "candidate" / name) for name in (*FILES, MANIFEST)},
        "reference_version": models["reference"].version,
    }
    write_json(out / "evaluation.json", payload)
    print(f"Phase 4 evaluation and candidate {version} at {out}", flush=True)


def ulb(args):
    """Same model families and policy method on real anonymized card data, own features."""
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    frame, checksums = load_ulb()
    audit_before = audit_ulb(frame)
    frame = frame.sort_values("Time", kind="stable").reset_index(drop=True)
    frame = frame.loc[~frame.duplicated()].reset_index(drop=True)   # keep first, earliest occurrence
    frame["hour"] = (frame.Time % 86400) // 3600
    features = [*(f"V{i}" for i in range(1, 29)), "Amount", "hour"]
    frame = frame.rename(columns={"Class": "is_fraud"}).assign(amount=lambda f: f.Amount)
    cuts = frame.Time.quantile([.6, .7, .8]).to_list()
    parts = {"train": frame.loc[frame.Time < cuts[0]], "calibration": frame.loc[(frame.Time >= cuts[0]) & (frame.Time < cuts[1])],
             "validation": frame.loc[(frame.Time >= cuts[1]) & (frame.Time < cuts[2])], "test": frame.loc[frame.Time >= cuts[2]]}
    # No feature-identical rows may cross partitions.
    seen = set()
    for name in ("train", "calibration", "validation", "test"):
        keys = pd.util.hash_pandas_object(parts[name][features], index=False)
        parts[name] = parts[name].loc[~keys.isin(seen).to_numpy()]
        seen |= set(keys)
    x = {name: part[features].to_numpy(np.float32) for name, part in parts.items()}
    y = {name: part.is_fraud.to_numpy() for name, part in parts.items()}
    phase3 = joblib.load(BytesIO((PHASE3 / "frozen.joblib").read_bytes()))
    config = dict(phase3["xgb_config"])
    factor = config.pop("weight_factor")
    scores, families = {}, {}
    for seed in (SEED, 17, 71):
        model = XGBClassifier(**config, n_jobs=THREADS, random_state=seed, tree_method="hist", eval_metric="aucpr",
                              scale_pos_weight=factor * (y["train"] == 0).sum() / (y["train"] == 1).sum())
        model.fit(x["train"], y["train"], verbose=False)
        families[f"xgb_seed_{seed}"] = model
    logistic = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=1000)).fit(
        x["train"], y["train"])
    iso = IsolationForest(**phase3["iso_config"], random_state=SEED, n_jobs=THREADS).fit(x["train"][y["train"] == 0])
    p50, p99 = np.quantile(-iso.score_samples(x["train"][y["train"] == 0]), [.5, .99])
    anomaly = {"p50": float(p50), "p99": float(p99)}

    def margin(name, model, data):
        return model.decision_function(data) if name == "logistic" else model.predict(data, output_margin=True)

    calibrations = {}
    for name, model in {**families, "logistic": logistic}.items():
        calibrations[name] = platt(margin(name, model, x["calibration"]), y["calibration"], None)

    def score_all(split):
        values = {name: fraud_probability(margin(name, model, x[split]), calibrations[name])
                  for name, model in {**families, "logistic": logistic}.items()}
        values["isolation"] = -iso.score_samples(x[split])
        norm = normalize_anomaly_score(iso.score_samples(x[split]), anomaly)
        values["hybrid_xgb_isolation"] = (.55 * values[f"xgb_seed_{SEED}"] + .25 * norm) / .80
        return values

    validation, test = score_all("validation"), score_all("test")
    result = {}
    for name in validation:
        choice = choose_threshold(parts["validation"], validation[name])
        blocked = test[name] >= choice["value"]
        result[name] = {"threshold": choice, "test": metrics(parts["test"], test[name], blocked,
                                                               probability=name not in ("isolation", "hybrid_xgb_isolation")),
                        "validation_ap": float(average_precision_score(y["validation"], validation[name]))}
        if "brier" in result[name]["test"]:
            result[name]["test"]["ece"] = ece(result[name]["test"]["reliability"])
        # Fixed 0.5 probability cut for comparison with threshold tuning.
        if name not in ("isolation", "hybrid_xgb_isolation"):
            result[name]["test_at_0_5"] = metrics(parts["test"], test[name], test[name] >= .5)
    payload = {"source": SOURCES["ulb"], "checksums": checksums, "audit": audit_before,
               "partitions": {name: {"rows": len(part), "fraud": int(part.is_fraud.sum()),
                                     "time_start_h": float(part.Time.min() / 3600), "time_end_h": float(part.Time.max() / 3600)}
                              for name, part in parts.items()},
               "features": features, "xgb_config": phase3["xgb_config"], "iso_config": phase3["iso_config"],
               "calibration": calibrations, "anomaly": anomaly, "results": result}
    write_json(out / "ulb-benchmark.json", payload)
    for name, item in result.items():
        t = item["test"]
        print(name, {k: round(t.get(k, 0), 5) for k in ("ap", "roc_auc", "recall", "fpr", "precision", "brier")},
              "thr", round(item["threshold"]["value"], 4), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("develop", "evaluate", "ulb"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"develop": develop, "evaluate": evaluate, "ulb": ulb}[arguments.action](arguments)
