"""Phase 17 candidate study: develop on dev seeds, freeze, evaluate once on held-out seeds.

  python -m src.phase17.study develop     # leave-one-seed-out CV + ablations on dev seeds only
  python -m src.phase17.study freeze      # train on all dev seeds, save JSON models + thresholds (once)
  python -m src.phase17.study evaluate    # ONE-SHOT on held-out final + stress seeds
  python -m src.phase17.study verify      # re-check frozen hashes and dev-data hashes

SIMULATION EVIDENCE ONLY. Inputs are Phase 17 simulator outputs (web/sim17.mjs). Models read
features built from the contract extract only; truth.json provides labels for training and
scoring, and scenario names for reporting, never inputs. No production artifact is read or written
except the frozen production decisions recorded by the simulator (baseline A).
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
import xgboost as xgb

from src.phase17 import features as F

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "models/research/phase17-20261121"
DATA = OUT / "data"
DEV_SEEDS, FINAL_SEEDS, STRESS_SEEDS = (1701, 1702, 1703, 1704), (1711, 1712, 1713), (1721, 1722)
STOPPED = {"HELD", "DECLINED"}
BUDGETS = (.0025, .005, .01)            # legitimate-disruption budgets reported besides production's own
AMOUNT = ["log_amount", "balance_share", "amt_vs_median", "amt_robust_z", "amt_pct_rank", "amt_vs_max", "value_24h_share",
          "rel_amt_ratio", "last_amount_ratio"]
XGB_PARAMS = dict(n_estimators=300, max_depth=3, learning_rate=.05, subsample=.8, colsample_bytree=.8, min_child_weight=3,
                  reg_lambda=5.0, tree_method="hist", n_jobs=4, random_state=1717, eval_metric="logloss")
PROD = None    # production feature names, filled from the data


def candidates():
    e = F.BEHAVIORAL + F.RELATIONSHIP + F.NETWORK + F.TEMPORAL
    return {
        "B_production_features_xgb": (PROD, "xgb"),
        "C_behavioral_xgb": (F.BEHAVIORAL, "xgb"),
        "D1_single_wallet_xgb": (F.BEHAVIORAL + F.RELATIONSHIP, "xgb"),
        "D_behavioral_recipient_xgb": (F.BEHAVIORAL + F.RELATIONSHIP + F.NETWORK, "xgb"),
        "E_temporal_xgb": (e, "xgb"),
        "E_temporal_logistic": (e, "lr"),
        "F_hybrid_xgb_iforest": (e, "xgb+if"),
        "R_rule_first_payment_young_account": (["rel_age_days", "recipient_age_days"], "rule"),
    }


def ablations():
    e = F.BEHAVIORAL + F.RELATIONSHIP + F.NETWORK + F.TEMPORAL
    return {
        "E_minus_behavioral": [c for c in e if c not in F.BEHAVIORAL],
        "E_minus_relationship": [c for c in e if c not in F.RELATIONSHIP],
        "E_minus_network": [c for c in e if c not in F.NETWORK],
        "E_minus_temporal": [c for c in e if c not in F.TEMPORAL],
        "E_minus_amount": [c for c in e if c not in AMOUNT],
        "E_minus_auth_signals": [c for c in e if c not in ("failed_auth_1h", "failed_auth_24h", "reset_hours", "new_device_signin_minutes")],
        "E_plus_session_age_SHORTCUT": e + F.SHORTCUT_SESSION,
    }


def file_hash(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def load_seed(seed):
    global PROD
    folder = DATA / f"seed-{seed}"
    meta = json.loads((folder / "meta.json").read_text())
    extract = json.loads((folder / "extract.json").read_text())
    truth = json.loads((folder / "truth.json").read_text())
    production = json.loads((folder / "production.json").read_text())
    frame = F.build(extract)
    start = F.ts(meta["evaluationStart"])
    info = pd.DataFrame({p["id"]: {"t": F.ts(p["event_time"]), "wallet": p["wallet_id"], "cents": p["cents"]} for p in extract["payments"]}).T
    frame = frame.join(info)
    frame = frame[frame["t"] >= start].copy()
    frame["label"] = [int(truth[i]["label"] == "fraud") for i in frame.index]
    frame["scenario"] = [truth[i]["scenario"] for i in frame.index]
    frame["prod_status"] = [production[i]["status"] for i in frame.index]
    frame["prod_risk"] = [production[i]["risk"] if production[i]["risk"] is not None else 1.0 for i in frame.index]
    names = list(next(iter(production.values()))["features"].keys())
    PROD = [f"p_{n}" for n in names]
    for n in names:
        frame[f"p_{n}"] = [production[i]["features"].get(n, np.nan) for i in frame.index]
    frame["seed"] = seed
    frame["wallet"] = frame["wallet"].astype(str) + f"@{seed}"
    for c in ("t", "cents"):
        frame[c] = frame[c].astype(float)
    return frame


def load(seeds):
    return pd.concat([load_seed(s) for s in seeds])


# ---------- models ----------
def rule_score(frame):
    """Trivial baseline: first payment to this recipient AND the recipient account is under 30 days old.
    Unknown age scores 0.5, between the two certain cases."""
    new = frame["rel_age_days"].isna().to_numpy()
    age = frame["recipient_age_days"].to_numpy(float)
    return np.where(new & (age < 30), 1.0, np.where(new & np.isnan(age), .5, 0.0))


def fit(kind, train, cols):
    if kind == "rule":
        return {"kind": kind, "cols": cols}
    X, y = train[cols].to_numpy(float), train["label"].to_numpy()
    if kind == "lr":
        model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True), StandardScaler(),
                              LogisticRegression(C=.5, max_iter=5000))
        return {"kind": kind, "model": model.fit(X, y), "cols": cols}
    iso = None
    if kind == "xgb+if":
        iso = make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                            IsolationForest(n_estimators=200, random_state=1717)).fit(X[y == 0])
        X = np.column_stack([X, -iso.score_samples(X)])
    model = xgb.XGBClassifier(**XGB_PARAMS).fit(X, y)
    return {"kind": kind, "model": model, "cols": cols, "iso": iso}


def predict(fitted, frame):
    if fitted["kind"] == "rule":
        return rule_score(frame)
    X = frame[fitted["cols"]].to_numpy(float)
    if fitted["kind"] == "lr":
        return fitted["model"].predict_proba(X)[:, 1]
    if fitted["kind"] == "xgb+if":
        X = np.column_stack([X, -fitted["iso"].score_samples(X)])
    return fitted["model"].predict_proba(X)[:, 1]


def lr_params(fitted):
    """Plain-JSON parameters of the logistic pipeline (no pickle); `score_frozen` reproduces it."""
    imputer, scaler, lr = (step for _, step in fitted["model"].steps)
    return {"statistics": imputer.statistics_.tolist(), "indicator_features": imputer.indicator_.features_.tolist(),
            "mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist(), "coef": lr.coef_[0].tolist(), "intercept": float(lr.intercept_[0])}


# ---------- metrics ----------
def summarize(frame, flagged, score=None):
    y = frame["label"].to_numpy().astype(bool)
    flagged = np.asarray(flagged, bool)
    cents = frame["cents"].to_numpy()
    out = {"fraud": int(y.sum()), "legit": int((~y).sum()),
           "recall": float(flagged[y].mean()), "precision": float(flagged[y].sum() / max(flagged.sum(), 1)),
           "legit_disruption": float(flagged[~y].mean()), "fraud_value_intercepted": float(cents[y & flagged].sum() / cents[y].sum()),
           "missed_fraud": int((y & ~flagged).sum())}
    if score is not None:
        out["pr_auc"] = float(average_precision_score(y, score))
    out["by_scenario"] = {s: {"n": int(m.sum()), "flagged": float(flagged[m].mean())}
                          for s in sorted(frame["scenario"].unique()) for m in [frame["scenario"].to_numpy() == s]}
    hard = hard_subset(frame)
    out["hard_subset"] = {"rows": int(hard.sum()), "fraud": int((hard & y).sum()), "legit": int((hard & ~y).sum()),
                          "recall": float(flagged[hard & y].mean()) if (hard & y).any() else None,
                          "legit_disruption": float(flagged[hard & ~y].mean()) if (hard & ~y).any() else None}
    if score is not None and (hard & y).any() and (hard & ~y).any():
        out["hard_subset"]["pr_auc"] = float(average_precision_score(y[hard], np.asarray(score)[hard]))
        out["hard_subset"]["fraud_share"] = float(y[hard].mean())
    seller = frame["scenario"].isin(["L_new_seller", "L_seller_repeat_buyer"]).to_numpy()
    weights = np.where(seller, 10.0, 1.0)[~y]
    out["legit_disruption_if_sellers_10x"] = float((flagged[~y] * weights).sum() / weights.sum())
    return out


def hard_subset(frame):
    """First payment from this wallet to a recipient whose account is under 30 days old or of unknown age:
    where mules and genuine new sellers look alike."""
    age = frame["recipient_age_days"].to_numpy(float)
    return frame["rel_age_days"].isna().to_numpy() & ((age < 30) | np.isnan(age))


RULE_THRESHOLD = 1.0                    # the rule flags exactly when it fires; budgets do not apply to it


def threshold_for(legit_scores, budget):
    return float(np.quantile(legit_scores, 1 - budget, method="higher")) if budget > 0 else float("inf")


def calibration(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    ece = sum(abs(p[idx == b].mean() - y[idx == b].mean()) * (idx == b).mean() for b in range(bins) if (idx == b).any())
    return {"brier": float(brier_score_loss(y, p)), "ece": float(ece)}


def bootstrap(frame, scores, flags, reps=1000, seed=1717):
    """Cluster (sender wallet) bootstrap: AP, recall, disruption and paired differences against A."""
    rng = np.random.default_rng(seed)
    wallets = frame["wallet"].to_numpy()
    uniq, inv = np.unique(wallets, return_inverse=True)
    members = [np.flatnonzero(inv == k) for k in range(len(uniq))]
    y = frame["label"].to_numpy().astype(bool)
    stats = {name: {"pr_auc": [], "recall": [], "legit_disruption": [], "recall_minus_A": [], "disruption_minus_A": []} for name in scores}
    for rep in range(reps):
        rows = np.concatenate([members[k] for k in rng.integers(0, len(uniq), len(uniq))])
        yy = y[rows]
        if yy.sum() == 0:
            continue
        base_r, base_d = flags["A_production"][rows][yy].mean(), flags["A_production"][rows][~yy].mean()
        for name in scores:
            f = flags[name][rows]
            r, d = f[yy].mean(), f[~yy].mean()
            stats[name]["recall"].append(r)
            stats[name]["legit_disruption"].append(d)
            stats[name]["recall_minus_A"].append(r - base_r)
            stats[name]["disruption_minus_A"].append(d - base_d)
            if rep % 2 == 0:
                stats[name]["pr_auc"].append(average_precision_score(yy, scores[name][rows]))
    return {name: {k: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] for k, v in s.items() if v} for name, s in stats.items()}


# ---------- develop ----------
def develop():
    dev = load(DEV_SEEDS)
    budget = float(dev.loc[dev.label == 0, "prod_status"].isin(STOPPED).mean())
    result = {"evidence": "SIMULATION ONLY; development seeds only", "seeds": DEV_SEEDS, "rows": len(dev), "fraud": int(dev.label.sum()),
              "budget_legit_disruption_of_A": budget, "A_production": summarize(dev, dev.prod_status.isin(STOPPED), dev.prod_risk),
              "candidates": {}, "ablations": {}}
    def loso(cols, kind):
        oof = pd.Series(np.nan, index=dev.index)
        for s in DEV_SEEDS:
            test = dev.seed == s
            oof[test] = predict(fit(kind, dev[~test], cols), dev[test])
        thr = RULE_THRESHOLD if kind == "rule" else threshold_for(oof[dev.label == 0], budget)
        legit = oof[dev.label == 0]
        at_budget = {} if kind == "rule" else {str(b): float((oof[dev.label == 1] >= threshold_for(legit, b)).mean()) for b in BUDGETS}
        return summarize(dev, oof >= thr, oof.to_numpy()) | {"threshold": thr, "recall_at_budget": at_budget}
    for name, (cols, kind) in candidates().items():
        result["candidates"][name] = loso(cols, kind)
    for name, cols in ablations().items():
        result["ablations"][name] = loso(cols, "xgb")
    for name in ("E_temporal_xgb",):
        model = fit("xgb", dev, candidates()[name][0])
        gain = model["model"].get_booster().get_score(importance_type="total_gain")
        cols = candidates()[name][0]
        result["candidates"][name]["importance_total_gain"] = dict(sorted(((cols[int(k[1:])], v) for k, v in gain.items()), key=lambda kv: -kv[1]))
    (OUT / "development.json").write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    return result


# ---------- freeze ----------
def freeze():
    folder = OUT / "frozen"
    folder.mkdir(parents=True, exist_ok=False)
    dev = load(DEV_SEEDS)
    budget = float(dev.loc[dev.label == 0, "prod_status"].isin(STOPPED).mean())
    manifest = {"frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "budget_legit_disruption_of_A": budget,
                "dev_seeds": DEV_SEEDS, "final_seeds": FINAL_SEEDS, "stress_seeds": STRESS_SEEDS, "xgb_params": XGB_PARAMS,
                "dev_data_sha256": {f"seed-{s}/{n}": file_hash(DATA / f"seed-{s}" / n) for s in DEV_SEEDS
                                    for n in ("extract.json", "truth.json", "production.json", "meta.json")},
                "code_sha256": {p: file_hash(ROOT / p) for p in ("src/phase17/features.py", "src/phase17/study.py", "web/sim17.mjs")},
                "production_feature_names": PROD, "candidates": {}}
    for name, (cols, kind) in candidates().items():
        oof = pd.Series(np.nan, index=dev.index)
        for s in DEV_SEEDS:
            test = dev.seed == s
            oof[test] = predict(fit(kind, dev[~test], cols), dev[test])
        thr = RULE_THRESHOLD if kind == "rule" else threshold_for(oof[dev.label == 0], budget)
        fitted = fit(kind, dev, cols)
        legit = oof[dev.label == 0]
        entry = {"kind": kind, "features": cols, "threshold": thr,
                 "thresholds_at_budget": {} if kind == "rule" else {str(b): threshold_for(legit, b) for b in BUDGETS}}
        if kind in ("xgb", "xgb+if"):
            path = folder / f"{name}.json"
            path.write_bytes(bytes(fitted["model"].get_booster().save_raw("json")))
            entry["model_file"], entry["model_sha256"] = path.name, file_hash(path)
        if kind == "lr":
            path = folder / f"{name}.json"
            path.write_text(json.dumps(lr_params(fitted)), encoding="utf-8")
            entry["model_file"], entry["model_sha256"] = path.name, file_hash(path)
        if kind == "xgb+if":
            # The forest is refitted deterministically from the hashed dev data at load time (no pickle);
            # this digest of its dev-set scores proves the refit is identical.
            entry["iforest_dev_score_sha256"] = sha256(np.round(-fitted["iso"].score_samples(dev[cols].to_numpy(float)), 10).tobytes()).hexdigest()
        manifest["candidates"][name] = entry
    (folder / "frozen.json").write_text(json.dumps(manifest, indent=1, default=float), encoding="utf-8")
    with (folder / "FROZEN").open("x") as stream:
        stream.write(file_hash(folder / "frozen.json"))
    return manifest


def load_frozen(dev=None):
    folder = OUT / "frozen"
    manifest = json.loads((folder / "frozen.json").read_text())
    if (folder / "FROZEN").read_text().strip() != file_hash(folder / "frozen.json"):
        raise RuntimeError("frozen.json does not match its FROZEN marker")
    for rel, digest in manifest["dev_data_sha256"].items():
        if file_hash(DATA / rel) != digest:
            raise RuntimeError(f"development data changed: {rel}")
    models = {}
    for name, entry in manifest["candidates"].items():
        if "model_file" in entry and file_hash(folder / entry["model_file"]) != entry["model_sha256"]:
            raise RuntimeError(f"model file changed: {name}")
        m = {"kind": entry["kind"], "cols": entry["features"], "threshold": entry["threshold"],
             "thresholds_at_budget": entry["thresholds_at_budget"]}
        if entry["kind"] in ("xgb", "xgb+if"):
            booster = xgb.Booster()
            booster.load_model(bytearray((folder / entry["model_file"]).read_bytes()))
            m["booster"] = booster
        if entry["kind"] == "lr":
            m["params"] = json.loads((folder / entry["model_file"]).read_text())
        if entry["kind"] == "xgb+if":
            dev = load(DEV_SEEDS) if dev is None else dev
            iso = make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), IsolationForest(n_estimators=200, random_state=1717))
            iso.fit(dev.loc[dev.label == 0, entry["features"]].to_numpy(float))
            digest = sha256(np.round(-iso.score_samples(dev[entry["features"]].to_numpy(float)), 10).tobytes()).hexdigest()
            if digest != entry["iforest_dev_score_sha256"]:
                raise RuntimeError("isolation forest refit differs from the frozen one")
            m["iso"] = iso
        models[name] = m
    return manifest, models


def score_frozen(m, frame):
    if m["kind"] == "rule":
        return rule_score(frame)
    X = frame[m["cols"]].to_numpy(float)
    if m["kind"] == "lr":
        p = m["params"]
        filled = np.where(np.isnan(X), np.array(p["statistics"]), X)
        indicators = np.isnan(X[:, p["indicator_features"]]).astype(float)
        Z = (np.column_stack([filled, indicators]) - np.array(p["mean"])) / np.array(p["scale"])
        return 1 / (1 + np.exp(-(Z @ np.array(p["coef"]) + p["intercept"])))
    if m["kind"] == "xgb+if":
        X = np.column_stack([X, -m["iso"].score_samples(X)])
    return m["booster"].inplace_predict(X)


MASKS = {
    "no_recipient_age": ["recipient_age_days"],
    "no_device": ["device_known", "device_age_hours", "new_device_signin_minutes", "rcpt_new_device_share_30d"],
    "no_auth_events": ["failed_auth_1h", "failed_auth_24h", "reset_hours", "new_device_signin_minutes"],
    "no_network_single_wallet_only": F.NETWORK,
}


# ---------- evaluate (one shot) ----------
def evaluate():
    marker = OUT / "FINAL_EVALUATION_STARTED"
    if not (OUT / "frozen" / "FROZEN").exists():
        raise RuntimeError("freeze before evaluating")
    with marker.open("x") as stream:                         # refuses a second evaluation
        stream.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    manifest, models = load_frozen()
    report = {"evidence": "SIMULATION ONLY; held-out seeds evaluated once after freezing", "manifest_sha256": file_hash(OUT / "frozen" / "frozen.json")}
    for part, seeds in (("final", FINAL_SEEDS), ("stress_no_mule_reuse", STRESS_SEEDS)):
        begin = time.perf_counter()
        frame = load(seeds)
        build_seconds = time.perf_counter() - begin
        y = frame["label"].to_numpy()
        scores = {"A_production": frame["prod_risk"].to_numpy()}
        flags = {"A_production": frame["prod_status"].isin(STOPPED).to_numpy()}
        section = {"rows": len(frame), "fraud": int(y.sum()), "feature_build_ms_per_payment": build_seconds * 1000 / len(frame),
                   "A_production": summarize(frame, flags["A_production"], scores["A_production"]), "candidates": {}}
        a_budget = float(flags["A_production"][y == 0].mean())
        for name, m in models.items():
            s = score_frozen(m, frame)
            scores[name], flags[name] = s, s >= m["threshold"]
            entry = summarize(frame, flags[name], s) | {"threshold": m["threshold"],
                                                        "calibration": calibration(y, s) if m["kind"] != "rule" else None}
            entry["at_frozen_budgets"] = {b: summarize(frame, s >= t, s) | {"threshold": t} for b, t in m["thresholds_at_budget"].items()}
            for b in entry["at_frozen_budgets"].values():
                b.pop("by_scenario")
            diag_thr = threshold_for(s[y == 0], a_budget)
            entry["diagnostic_recall_at_A_disruption"] = float((s[y == 1] >= diag_thr).mean())
            entry["robustness"] = {}
            for mask, cols in MASKS.items():
                hit = [c for c in cols if c in m["cols"]]
                if hit:
                    masked = frame.copy()
                    masked[hit] = np.nan
                    ms = score_frozen(m, masked)
                    entry["robustness"][mask] = {"pr_auc": float(average_precision_score(y, ms)), "recall": float((ms[y == 1] >= m["threshold"]).mean()),
                                                 "legit_disruption": float((ms[y == 0] >= m["threshold"]).mean())}
            section["candidates"][name] = entry
        halves = frame["t"] >= frame["t"].median()
        section["temporal_halves"] = {name: {h: summarize(frame[mask], flags[name][mask.to_numpy()], scores[name][mask.to_numpy()])["pr_auc"]
                                             for h, mask in (("first_week", ~halves), ("second_week", halves))} for name in scores}
        section["bootstrap_95ci"] = bootstrap(frame, scores, flags)
        section["latency"] = latency(models, frame)
        report[part] = section
    with (OUT / "evaluation.json").open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=1, default=float))
    return report


def latency(models, frame, n=2000):
    out = {}
    rows = frame.sample(min(n, len(frame)), random_state=1)
    for name, m in models.items():
        times = []
        for _, row in rows.iterrows():
            one = row.to_frame().T
            begin = time.perf_counter()
            score_frozen(m, one)
            times.append((time.perf_counter() - begin) * 1000)
        size = (OUT / "frozen" / f"{name}.json").stat().st_size if (OUT / "frozen" / f"{name}.json").exists() else None
        out[name] = {"p50_ms": float(np.percentile(times, 50)), "p99_ms": float(np.percentile(times, 99)), "model_bytes": size}
    return out


def verify():
    manifest, _ = load_frozen()
    return {"candidates": list(manifest["candidates"]), "status": "FROZEN_ARTIFACTS_OK"}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=("develop", "freeze", "evaluate", "verify"))
    action = cli.parse_args().action
    result = {"develop": develop, "freeze": freeze, "evaluate": evaluate, "verify": verify}[action]()
    if action == "develop":
        rows = {"A_production": result["A_production"], **result["candidates"], **result["ablations"]}
        for k, v in rows.items():
            h = v["hard_subset"]
            print(f"{k:36s} AP {v['pr_auc']:.4f} rec {v['recall']:.3f} dis {v['legit_disruption']:.4f} | hard AP {h.get('pr_auc', float('nan')):.3f}"
                  f" rec {h['recall']:.3f} dis {h['legit_disruption']:.3f} | sellers10x {v['legit_disruption_if_sellers_10x']:.4f} | "
                  f"budgets {v.get('recall_at_budget', {})}")
    elif action == "verify":
        print(json.dumps(result))
    else:
        print(action, "done")


if __name__ == "__main__":
    main()
