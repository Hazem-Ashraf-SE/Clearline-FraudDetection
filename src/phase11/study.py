"""Phase 11 study: wallet challenger development, rule ablation and one fresh final evaluation.

  python -m src.phase11.study develop  --output models/research/phase11-20261121
  python -m src.phase11.study evaluate --output models/research/phase11-20261121

SIMULATION EVIDENCE ONLY. Features come from ``web/features11.js`` through
``web/sim11-export.mjs``, the same code the wallet would run, so training and serving
features cannot diverge. Splits are separate generator seeds: train 11001, validation 11002
(halved by row hash into *calibration* and *selection*), final 11101-11103 (base) and 11201
(distribution-shifted), all with typologies that never appear in development.

Predeclared selection (validation only):
1. Model: highest PR-AUC on the calibration half among the XGBoost grid, a logistic
   regression and XGBoost blended with an Isolation Forest; Platt-calibrated on that half.
2. Authority: the challenger may only HOLD. BLOCK stays with the frozen production model
   (and locked sessions) until real outcome data exists. A production BLOCK is never lowered.
3. Hold threshold and the subset of wallet-policy-2 rules kept as a safety net: the lowest
   HYPOTHETICAL cost on the selection half (legitimate hold $5, legitimate block $30, fraud
   allowed = its amount, fraud held = 10% of its amount, fraud blocked $0), subject to
   (a) fraud value intercepted >= wallet-policy-2 minus 1 point and (b) no more legitimate
   blocks than the production model. Ties: fewer legitimate holds.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import itertools
import json
from pathlib import Path
import subprocess

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

ROOT = Path(__file__).resolve().parents[2]
FEATURES = json.loads(subprocess.run(["node", "-e", "import('./web/features11.js').then(m => console.log(JSON.stringify(m.FEATURES_11)))"],
                                     cwd=ROOT, capture_output=True, text=True, check=True).stdout)
SPLITS = {"train": 11001, "validation": 11002}
FINAL = {"final_base_11101": (11101, "base"), "final_base_11102": (11102, "base"), "final_base_11103": (11103, "base"),
         "final_shifted_11201": (11201, "shifted"), "final_adversarial_aged_mules_11301": (11301, "aged_mules")}
RANK = {"ALLOW": 0, "FLAG": 1, "BLOCK": 2}
RULES = ("W1_new_wallet_limit", "W2_balance_drain", "W3_amount_spike", "W3B_spike_new_device_or_young_recipient",
         "W4_new_device_large", "W5_new_recipient_fanout", "W6_failed_signins_before_session", "W7_recent_credential_change")
RULE_SETS = {"none": (), "telemetry_W6_W7": RULES[6:], "all_v2": RULES}
XGB_GRID = [dict(max_depth=d, n_estimators=n, min_child_weight=m) for d, n, m in itertools.product((3, 4, 5), (200, 400), (1, 5))]
COST = {"legit_hold": 5.0, "legit_block": 30.0, "fraud_held_share": .1}
SOURCES = ("web/risk.js", "web/policy.js", "web/features11.js", "web/sim11.js", "web/sim11-export.mjs", "web/serving-model.json",
           "src/phase11/study.py")


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def sources():
    return {name: digest(ROOT / name) for name in SOURCES}


def export(split, seed, path, variant="base", cases=400):
    run = subprocess.run(["node", "web/sim11-export.mjs", "--split", split, "--seed", str(seed), "--variant", variant,
                          "--cases", str(cases), "--out", str(path)], cwd=ROOT, capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


def load(path):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line]
    return {"x": np.array([r["x"] for r in rows], float), "y": np.array([r["label"] for r in rows]),
            "cents": np.array([r["cents"] for r in rows], float), "scenario": np.array([r["scenario"] for r in rows]),
            "prod": np.array([RANK[r["prod"]] for r in rows]), "v1": np.array([RANK[r["v1"]] for r in rows]),
            "v2": np.array([RANK[r["v2"]] for r in rows]), "prod_risk": np.array([r["prod_risk"] for r in rows]),
            "prod_parts": np.array([r["prod_parts"] for r in rows], float),
            "rules": [set(r["v2_rules"]) for r in rows]}


def subset(data, mask):
    return {k: (v[mask] if isinstance(v, np.ndarray) else [item for item, keep in zip(v, mask) if keep]) for k, v in data.items()}


def halves(data):
    key = np.array([int(sha256(f"{i}".encode()).hexdigest()[:8], 16) % 2 for i in range(len(data["y"]))])
    return subset(data, key == 0), subset(data, key == 1)


def fit_xgb(train, params, seed=11):
    model = XGBClassifier(**params, learning_rate=.05, subsample=.8, colsample_bytree=.8, tree_method="hist",
                          eval_metric="aucpr", random_state=seed, n_jobs=4)
    return model.fit(train["x"], train["y"])


def platt(raw, y):
    logit = np.log(np.clip(raw, 1e-6, 1 - 1e-6) / (1 - np.clip(raw, 1e-6, 1 - 1e-6)))
    lr = LogisticRegression(C=1e6).fit(logit[:, None], y)
    return float(lr.coef_[0, 0]), float(lr.intercept_[0])


def calibrated(raw, slope, intercept):
    logit = np.log(np.clip(raw, 1e-6, 1 - 1e-6) / (1 - np.clip(raw, 1e-6, 1 - 1e-6)))
    return 1 / (1 + np.exp(-(slope * logit + intercept)))


def rule_rank(data, rules):
    return np.array([int(bool(hits & set(rules))) for hits in data["rules"]])


def outcome(data, rank, score=None):
    y, value = data["y"].astype(bool), data["cents"] / 100
    held, blocked = rank == 1, rank == 2
    stopped = held | blocked
    fraud, legit = y.sum(), (~y).sum()
    cost = (COST["legit_hold"] * (held & ~y).sum() + COST["legit_block"] * (blocked & ~y).sum()
            + value[~stopped & y].sum() + COST["fraud_held_share"] * value[held & y].sum())
    out = {"rows": int(len(y)), "fraud": int(fraud), "legitimate": int(legit),
           "fraud_blocked": int((blocked & y).sum()), "fraud_held": int((held & y).sum()), "fraud_allowed": int((~stopped & y).sum()),
           "legit_blocked": int((blocked & ~y).sum()), "legit_held": int((held & ~y).sum()), "legit_allowed": int((~stopped & ~y).sum()),
           "intercept_recall": float((stopped & y).sum() / max(fraud, 1)), "false_negative_rate": float((~stopped & y).sum() / max(fraud, 1)),
           "intercept_precision": float((stopped & y).sum() / max(stopped.sum(), 1)),
           "false_positive_rate": float((stopped & ~y).sum() / max(legit, 1)),
           "legit_hold_rate": float((held & ~y).sum() / max(legit, 1)), "legit_block_rate": float((blocked & ~y).sum() / max(legit, 1)),
           "fraud_value_intercepted": float(value[stopped & y].sum() / max(value[y].sum(), 1e-9)),
           "legit_value_disrupted": float(value[stopped & ~y].sum() / max(value[~y].sum(), 1e-9)),
           "review_rate": float(held.mean()), "hypothetical_cost_per_1000": float(1000 * cost / len(y))}
    if score is not None and y.any() and (~y).any():
        out["pr_auc"] = float(average_precision_score(y, score))
        out["roc_auc"] = float(roc_auc_score(y, score))
    return out


def ece(p, y, bins=10):
    order = np.array_split(np.argsort(p), bins)
    return float(sum(len(b) * abs(p[b].mean() - y[b].mean()) for b in order if len(b)) / len(y))


def by_scenario(data, rank):
    out = {}
    for scenario in sorted(set(data["scenario"])):
        mask = data["scenario"] == scenario
        r = rank[mask]
        out[scenario] = {"rows": int(mask.sum()), "allow": int((r == 0).sum()), "hold": int((r == 1).sum()), "block": int((r == 2).sum())}
    return out


def candidates(train, calib):
    """Model candidates scored on the calibration half (raw, uncalibrated scores)."""
    found = {}
    for params in XGB_GRID:
        model = fit_xgb(train, params)
        found[f"xgb_d{params['max_depth']}_n{params['n_estimators']}_m{params['min_child_weight']}"] = (
            "xgb", params, model, model.predict_proba(calib["x"])[:, 1])
    logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, C=1.0)).fit(train["x"], train["y"])
    found["logistic"] = ("logistic", {}, logistic, logistic.predict_proba(calib["x"])[:, 1])
    forest = IsolationForest(n_estimators=200, random_state=11).fit(train["x"][train["y"] == 0])
    anomaly_train = -forest.score_samples(train["x"])
    low, high = np.percentile(anomaly_train, [50, 99])
    best_xgb = max((k for k in found if k.startswith("xgb")), key=lambda k: average_precision_score(calib["y"], found[k][3]))
    for weight in (.15, .3):
        anomaly = np.clip((-forest.score_samples(calib["x"]) - low) / (high - low), 0, 1)
        found[f"{best_xgb}+iforest{weight}"] = ("blend", {"base": best_xgb, "weight": weight}, (forest, low, high),
                                               (1 - weight) * found[best_xgb][3] + weight * anomaly)
    return found, best_xgb


def decide(data, p, hold, rules):
    return np.maximum.reduce([data["prod"], (p >= hold).astype(int), rule_rank(data, rules)])


def develop(args):
    out = args.output.resolve()
    if (out / "frozen.json").exists():
        raise RuntimeError("Already developed; start a new directory")
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    before = sources()
    meta = {name: export(name, seed, data_dir / f"{name}.jsonl", cases=600 if name == "train" else 400) for name, seed in SPLITS.items()}
    train, validation = load(data_dir / "train.jsonl"), load(data_dir / "validation.jsonl")
    calib, select = halves(validation)
    found, best_xgb = candidates(train, calib)
    scores = {name: {"pr_auc": float(average_precision_score(calib["y"], s)), "roc_auc": float(roc_auc_score(calib["y"], s))}
              for name, (_, _, _, s) in found.items()}
    chosen = max(scores, key=lambda n: (scores[n]["pr_auc"], -len(n)))
    kind, params, model, raw_calib = found[chosen]
    if kind != "xgb":
        raise RuntimeError(f"Selected {chosen}; only XGBoost candidates can be exported to the wallet in this phase")
    slope, intercept = platt(raw_calib, calib["y"])
    p_select = calibrated(model.predict_proba(select["x"])[:, 1], slope, intercept)
    references = {name: outcome(select, select[name], select["prod_risk"] if name == "prod" else None) for name in ("prod", "v1", "v2")}
    floor = references["v2"]["fraud_value_intercepted"] - .01
    trials = []
    for rule_set, hold in itertools.product(RULE_SETS, np.round(np.arange(.01, .96, .01), 2)):
        result = outcome(select, decide(select, p_select, hold, RULE_SETS[rule_set]), p_select)
        ok = result["fraud_value_intercepted"] >= floor and result["legit_blocked"] <= references["prod"]["legit_blocked"]
        trials.append({"rule_set": rule_set, "hold": float(hold), "eligible": ok, **result})
    eligible = [t for t in trials if t["eligible"]]
    if not eligible:
        raise RuntimeError("No eligible decision configuration; record and stop")
    best = min(eligible, key=lambda t: (t["hypothetical_cost_per_1000"], t["legit_held"]))
    weights = {}
    parts = select["prod_parts"]
    for w in ((.55, .25, .2), (.7, .1, .2), (.4, .4, .2), (.5, .2, .3), (1, 0, 0), (0, 1, 0), (0, 0, 1)):
        weights[str(w)] = float(average_precision_score(select["y"], parts @ np.array(w)))
    ablation = rule_ablation(select)
    booster = model.get_booster()
    model_path = out / "frozen" / "challenger.ubj"
    model_path.parent.mkdir(exist_ok=True)
    booster.save_model(model_path)
    frozen = {"model": chosen, "params": params, "platt": [slope, intercept], "hold_threshold": best["hold"], "rule_set": best["rule_set"],
              "rules": list(RULE_SETS[best["rule_set"]]), "features": FEATURES, "authority": "hold-only; production BLOCK preserved",
              "model_sha256": digest(model_path)}
    gain = booster.get_score(importance_type="total_gain")
    total = sum(gain.values()) or 1
    importance = {FEATURES[int(k[1:])] if k[1:].isdigit() else k: round(v / total, 4)
                  for k, v in sorted(gain.items(), key=lambda kv: -kv[1])}
    payload = {"created_utc": datetime.now(timezone.utc).isoformat(), "splits": meta, "feature_gain_share": importance,
               "superseded": {"phase11-20261121-dev-v1-superseded": "validation PR-AUC 0.999998: the generator made recipient age "
                                                                   "and session length disjoint between classes",
                              "phase11-20261121-dev-v2-superseded": "hold threshold at the grid edge (0.05) and no adversarial "
                                                                   "aged-mule final set; grid extended to 0.01, final set added"}, "model_scores_calibration_half": scores,
               "chosen_model": chosen, "best_xgb": best_xgb, "references_selection_half": references, "trials": trials, "chosen": best,
               "production_weight_pr_auc_selection_half": weights, "rule_ablation_selection_half": ablation, "cost": COST,
               "validation_by_scenario": {"v2": by_scenario(select, select["v2"]),
                                          "chosen": by_scenario(select, decide(select, p_select, best["hold"], RULE_SETS[best["rule_set"]]))}}
    if sources() != before:
        raise RuntimeError("Sources changed during development")
    (out / "development.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    (out / "frozen" / "frozen.json").write_text(json.dumps(frozen, indent=1), encoding="utf-8")
    (out / "frozen.json").write_text(json.dumps({"sources": before, "frozen_sha256": digest(out / "frozen" / "frozen.json"),
                                                 "development_sha256": digest(out / "development.json")}, indent=1), encoding="utf-8")
    print(json.dumps({"chosen_model": chosen, "pr_auc": scores[chosen], "decision": {k: best[k] for k in
                      ("rule_set", "hold", "intercept_recall", "fraud_value_intercepted", "legit_hold_rate", "legit_block_rate",
                       "hypothetical_cost_per_1000")}, "v2": {k: references["v2"][k] for k in ("intercept_recall", "fraud_value_intercepted",
                                                                                              "legit_hold_rate", "legit_block_rate",
                                                                                              "hypothetical_cost_per_1000")}}, indent=1))


def rule_ablation(data):
    """Each wallet-policy-2 rule alone and its marginal effect when removed from the full set."""
    full = np.maximum(data["prod"], rule_rank(data, RULES))
    y = data["y"].astype(bool)
    hits = {rule: np.array([rule in r for r in data["rules"]]) for rule in RULES}
    out = {}
    for rule in RULES:
        without = np.maximum(data["prod"], rule_rank(data, [r for r in RULES if r != rule]))
        out[rule] = {"fires_fraud": int((hits[rule] & y).sum()), "fires_legit": int((hits[rule] & ~y).sum()),
                     "unique_fraud_intercepts": int(((full > 0) & (without == 0) & y).sum()),
                     "unique_legit_holds": int(((full > 0) & (without == 0) & ~y).sum()),
                     "needs_telemetry": rule.startswith(("W6", "W7")),
                     "overlap_with": {other: int((hits[rule] & hits[other]).sum()) for other in RULES if other != rule}}
    return out


def evaluate(args):
    out = args.output.resolve()
    lock = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    if lock["sources"] != sources() or lock["frozen_sha256"] != digest(out / "frozen" / "frozen.json"):
        raise RuntimeError("Frozen configuration or sources changed")
    frozen = json.loads((out / "frozen" / "frozen.json").read_text(encoding="utf-8"))
    if digest(out / "frozen" / "challenger.ubj") != frozen["model_sha256"]:
        raise RuntimeError("Challenger model changed")
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    model = XGBClassifier()
    model.load_model(out / "frozen" / "challenger.ubj")
    results, meta = {}, {}
    for name, (seed, variant) in FINAL.items():
        path = out / "data" / f"{name}.jsonl"
        meta[name] = export("final", seed, path, variant=variant)
        data = load(path)
        p = calibrated(model.predict_proba(data["x"])[:, 1], *frozen["platt"])
        chosen = decide(data, p, frozen["hold_threshold"], frozen["rules"])
        challenger_only = decide(data, p, frozen["hold_threshold"], ())
        results[name] = {
            "systems": {"production_model": outcome(data, data["prod"], data["prod_risk"]), "wallet_policy_1": outcome(data, data["v1"]),
                        "wallet_policy_2": outcome(data, data["v2"]), "phase11_challenger_only": outcome(data, challenger_only, p),
                        "phase11_chosen": outcome(data, chosen, p)},
            "calibration": {"challenger_brier": float(brier_score_loss(data["y"], p)), "challenger_ece": ece(p, data["y"]),
                            "production_supervised_brier": float(brier_score_loss(data["y"], data["prod_parts"][:, 0])),
                            "production_supervised_ece": ece(data["prod_parts"][:, 0], data["y"])},
            "by_scenario": {"wallet_policy_2": by_scenario(data, data["v2"]), "phase11_chosen": by_scenario(data, chosen)},
            "rule_ablation": rule_ablation(data)}
        s = results[name]["systems"]
        print(name, {k: (round(v["intercept_recall"], 3), round(v["legit_hold_rate"], 3), round(v["legit_block_rate"], 3),
                         round(v["hypothetical_cost_per_1000"], 1)) for k, v in s.items()}, flush=True)
    (out / "evaluation.json").write_text(json.dumps({"frozen": frozen, "splits": meta, "results": results, "cost": COST}, indent=1),
                                         encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("develop", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"develop": develop, "evaluate": evaluate}[arguments.action](arguments)
