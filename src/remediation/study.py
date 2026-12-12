"""Remediation study: fresh development data -> frozen candidates + eligibility -> one-shot evaluation.

  python -m src.remediation.study develop    # development seeds 1801-1804 only
  python -m src.remediation.study freeze     # once
  python -m src.remediation.study evaluate   # ONE-SHOT on untouched seeds 1811-1813 + variants 1821-22, 1831-32
  python -m src.remediation.study verify

SIMULATION EVIDENCE ONLY. Candidates (no new dependency, no neural model):
  G1  single-wallet behavioral + relationship + history statistics, XGBoost
  G2  G1 without recipient account age (tests the merchant-friction driver), XGBoost
  G3  G1 features, regularized logistic regression
  B   production's 22 features refit (does the new feature set beat refitting?), XGBoost
  R   rule: first payment to an account under 30 days old
  D1  Phase 17 frozen single-wallet candidate, scored as frozen (no retuning)
Every candidate is also evaluated GATED: it decides only for MATURE histories (eligibility chosen
on development data); production decides otherwise.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time

import numpy as np
from sklearn.metrics import average_precision_score
import xgboost as xgb

from src.phase17 import features as F
from src.phase17 import study as p17
from src.remediation import data as D
from src.remediation import policy_sim
from src.remediation.eligibility import Eligibility, choose

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "models/research/remediation-20261121"
DATA = OUT / "data"
DEV, TEST = (1801, 1802, 1803, 1804), (1811, 1812, 1813)
VARIANTS = {"test_realistic": TEST, "seller_heavy": (1821, 1822), "overlap_adversarial": (1831, 1832)}
STOPPED = D.STOPPED
G1 = F.BEHAVIORAL + F.RELATIONSHIP + ["hist_span_days"]
G2 = [c for c in G1 if c != "recipient_age_days"]


def candidates(prod):
    return {"G1_single_wallet_xgb": (G1, "xgb"), "G2_no_recipient_age_xgb": (G2, "xgb"), "G3_single_wallet_logistic": (G1, "lr"),
            "B_production_features_refit_xgb": (prod, "xgb"), "R_rule_first_payment_young_account": (["rel_age_days", "recipient_age_days"], "rule")}


def folders(seeds):
    return [DATA / f"seed-{s}" for s in seeds]


def file_hash(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def d1_scorer():
    _, models = p17.load_frozen()          # hash-verified Phase 17 artifacts, unchanged
    return models["D1_single_wallet_xgb"]


def loso(dev, cols, kind):
    """Out-of-fold scores for ALL dev rows; each model trains on the other seeds' evaluation window."""
    oof = np.full(len(dev), np.nan)
    for s in DEV:
        train = (dev["seed"] != s) & dev["eval_window"]
        test = (dev["seed"] == s).to_numpy()
        oof[test] = p17.predict(p17.fit(kind, dev[train], cols), dev[test])
    return oof


def develop(write=True):
    dev, prod = D.load(folders(DEV))
    window = dev["eval_window"].to_numpy()
    y = dev["label"].to_numpy()
    prod_flag = dev["prod_status"].isin(STOPPED).to_numpy()
    budget = float(prod_flag[window & (y == 0)].mean())
    result = {"evidence": "SIMULATION ONLY; development seeds 1801-1804 (variant realistic)", "rows": len(dev),
              "fraud": int(y.sum()), "budget_legit_disruption_of_production_eval_window": budget, "candidates": {}}
    scores = {name: loso(dev, cols, kind) for name, (cols, kind) in candidates(prod).items()}
    scores["D1_phase17_frozen"] = p17.score_frozen(d1_scorer(), dev)
    for name, s in scores.items():
        kind = "rule" if name.startswith("R_") else "model"
        thr = p17.RULE_THRESHOLD if kind == "rule" else (
            d1_scorer()["threshold"] if name.startswith("D1") else p17.threshold_for(s[window & (y == 0)], budget))
        flag = s >= thr
        rule, table = choose(dev, flag, prod_flag)
        tiers = rule.tiers(dev) if rule else np.full(len(dev), "sparse")
        result["candidates"][name] = {
            "threshold": float(thr), "eligibility": rule.to_dict() if rule else None, "eligibility_grid": table,
            "eval_window": {"pr_auc": float(average_precision_score(y[window], s[window])), "recall": float(flag[window & (y == 1)].mean()),
                            "legit_disruption": float(flag[window & (y == 0)].mean())},
            "all_weeks_legit_flag_rate_ungated": float(flag[y == 0].mean()),
            "legit_flag_rate_by_tier_ungated": {t: float(flag[(tiers == t) & (y == 0)].mean()) for t in ("new", "sparse", "mature") if ((tiers == t) & (y == 0)).any()},
        }
    result["production"] = {"eval_window_recall": float(prod_flag[window & (y == 1)].mean()), "eval_window_legit": budget,
                            "all_weeks_legit": float(prod_flag[y == 0].mean())}
    if write:
        (OUT / "development.json").write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    return result


def freeze():
    folder = OUT / "frozen"
    folder.mkdir(parents=True, exist_ok=False)
    dev_result = develop(write=False)
    dev, prod = D.load(folders(DEV))
    train = dev[dev["eval_window"]]
    manifest = {"frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "dev_data_sha256": {f"seed-{s}/{n}": file_hash(DATA / f"seed-{s}" / n) for s in DEV for n in ("extract.json", "truth.json", "production.json", "meta.json")},
                "code_sha256": {p: file_hash(ROOT / p) for p in ("src/remediation/data.py", "src/remediation/eligibility.py", "src/remediation/study.py",
                                                                "src/remediation/policy_sim.py", "src/phase17/features.py", "web/sim-remediation.mjs")},
                "phase17_frozen_manifest_sha256": file_hash(ROOT / "models/research/phase17-20261121/frozen/frozen.json"),
                "budget": dev_result["budget_legit_disruption_of_production_eval_window"], "candidates": {}}
    for name, (cols, kind) in candidates(prod).items():
        entry = {"kind": kind, "features": cols, "threshold": dev_result["candidates"][name]["threshold"],
                 "eligibility": dev_result["candidates"][name]["eligibility"]}
        fitted = p17.fit(kind, train, cols)
        path = folder / f"{name}.json"
        if kind == "xgb":
            path.write_bytes(bytes(fitted["model"].get_booster().save_raw("json")))
        elif kind == "lr":
            path.write_text(json.dumps(p17.lr_params(fitted)), encoding="utf-8")
        if kind != "rule":
            entry["model_file"], entry["model_sha256"] = path.name, file_hash(path)
        manifest["candidates"][name] = entry
    manifest["candidates"]["D1_phase17_frozen"] = {"kind": "phase17", "threshold": dev_result["candidates"]["D1_phase17_frozen"]["threshold"],
                                                    "eligibility": dev_result["candidates"]["D1_phase17_frozen"]["eligibility"]}
    (folder / "frozen.json").write_text(json.dumps(manifest, indent=1, default=float), encoding="utf-8")
    (OUT / "development.json").write_text(json.dumps(dev_result, indent=1, default=float), encoding="utf-8")
    with (folder / "FROZEN").open("x") as stream:
        stream.write(file_hash(folder / "frozen.json"))
    return manifest


def load_frozen():
    folder = OUT / "frozen"
    manifest = json.loads((folder / "frozen.json").read_text())
    if (folder / "FROZEN").read_text().strip() != file_hash(folder / "frozen.json"):
        raise RuntimeError("frozen.json does not match its FROZEN marker")
    for rel, digest in manifest["dev_data_sha256"].items():
        if file_hash(DATA / rel) != digest:
            raise RuntimeError(f"development data changed: {rel}")
    models = {}
    for name, e in manifest["candidates"].items():
        if e["kind"] == "phase17":
            m = d1_scorer()
        else:
            m = {"kind": e["kind"], "cols": e["features"]}
            if "model_file" in e:
                if file_hash(folder / e["model_file"]) != e["model_sha256"]:
                    raise RuntimeError(f"model file changed: {name}")
                if e["kind"] == "xgb":
                    m["booster"] = xgb.Booster()
                    m["booster"].load_model(bytearray((folder / e["model_file"]).read_bytes()))
                else:
                    m["params"] = json.loads((folder / e["model_file"]).read_text())
        m = {**m, "threshold": e["threshold"], "eligibility": Eligibility(**e["eligibility"]) if e["eligibility"] else None}
        models[name] = m
    return manifest, models


def by_segment(frame, flags, seg):
    y = frame["label"].to_numpy() == 1
    out = {}
    for column in seg.columns:
        values = seg[column].to_numpy()
        out[column] = {}
        for v in sorted(set(values)):
            m = values == v
            out[column][str(v)] = {"legit_n": int((m & ~y).sum()), "fraud_n": int((m & y).sum()),
                                   **{name: {"legit_flag": float(f[m & ~y].mean()) if (m & ~y).any() else None,
                                             "fraud_flag": float(f[m & y].mean()) if (m & y).any() else None} for name, f in flags.items()}}
    return out


MASKS = {"no_device": ["device_known", "device_age_hours", "new_device_signin_minutes"],
         "no_auth_events": ["failed_auth_1h", "failed_auth_24h", "reset_hours", "new_device_signin_minutes"],
         "no_recipient_age": ["recipient_age_days"]}


def evaluate():
    marker = OUT / "FINAL_EVALUATION_STARTED"
    if not (OUT / "frozen" / "FROZEN").exists():
        raise RuntimeError("freeze before evaluating")
    with marker.open("x") as stream:
        stream.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    manifest, models = load_frozen()
    report = {"evidence": "SIMULATION ONLY; untouched seeds evaluated once after freezing", "manifest_sha256": file_hash(OUT / "frozen" / "frozen.json"), "sets": {}}
    for set_name, seeds in VARIANTS.items():
        frame, _ = D.load(folders(seeds))
        y = frame["label"].to_numpy()
        window = frame["eval_window"].to_numpy()
        prod_flag = frame["prod_status"].isin(STOPPED).to_numpy()
        flags, scores, section = {"A_production": prod_flag}, {"A_production": frame["prod_risk"].to_numpy()}, {"rows": len(frame), "fraud": int(y.sum()), "candidates": {}}
        primary_tiers = None
        for name, m in models.items():
            s = p17.score_frozen(m, frame)
            flag = s >= m["threshold"]
            tiers = m["eligibility"].tiers(frame) if m["eligibility"] else np.full(len(frame), "sparse")
            gated = np.where(tiers == "mature", flag, prod_flag)
            flags[f"{name}"], flags[f"{name}+gated"] = flag, gated
            scores[f"{name}"] = s
            scores[f"{name}+gated"] = np.where(tiers == "mature", s, frame["prod_risk"].to_numpy())
            if name == "G1_single_wallet_xgb":
                primary_tiers = tiers
            entry = {"threshold": m["threshold"], "eligibility": m["eligibility"].to_dict() if m["eligibility"] else None,
                     "tier_share": {t: float((tiers == t).mean()) for t in ("new", "sparse", "mature")},
                     "legit_flag_by_tier_ungated": {t: float(flag[(tiers == t) & (y == 0)].mean()) for t in ("new", "sparse", "mature") if ((tiers == t) & (y == 0)).any()}}
            for variant, f in (("ungated", flag), ("gated", gated)):
                entry[variant] = {"pr_auc_eval_window": float(average_precision_score(y[window], (s if variant == "ungated" else scores[f'{name}+gated'])[window])),
                                  "fraud_recall": float(f[y == 1].mean()), "legit_disruption_all_weeks": float(f[y == 0].mean()),
                                  "legit_disruption_eval_window": float(f[window & (y == 0)].mean()),
                                  "fraud_value_intercepted": float(frame["cents"].to_numpy()[(y == 1) & f].sum() / frame["cents"].to_numpy()[y == 1].sum()),
                                  "by_scenario": {sc: float(f[(frame["scenario"] == sc).to_numpy()].mean()) for sc in sorted(frame["scenario"].unique())}}
            if m["kind"] in ("xgb", "lr"):
                entry["calibration_eval_window"] = p17.calibration(y[window], s[window])
                entry["robustness_gated"] = {}
                for mask, cols in MASKS.items():
                    hit = [c for c in cols if c in m["cols"]]
                    if hit:
                        masked = frame.copy()
                        masked[hit] = np.nan
                        ms = p17.score_frozen(m, masked) >= m["threshold"]
                        mt = m["eligibility"].tiers(masked) if m["eligibility"] else np.full(len(frame), "sparse")
                        g = np.where(mt == "mature", ms, prod_flag)
                        entry["robustness_gated"][mask] = {"fraud_recall": float(g[y == 1].mean()), "legit_disruption_all_weeks": float(g[y == 0].mean())}
            section["candidates"][name] = entry
        section["A_production"] = {"fraud_recall": float(prod_flag[y == 1].mean()), "legit_disruption_all_weeks": float(prod_flag[y == 0].mean()),
                                   "legit_disruption_eval_window": float(prod_flag[window & (y == 0)].mean()),
                                   "pr_auc_eval_window": float(average_precision_score(y[window], frame["prod_risk"].to_numpy()[window])),
                                   "by_scenario": {sc: float(prod_flag[(frame["scenario"] == sc).to_numpy()].mean()) for sc in sorted(frame["scenario"].unique())}}
        seg = D.segments(frame, primary_tiers)
        keep = {k: flags[k] for k in ("A_production", "G1_single_wallet_xgb", "G1_single_wallet_xgb+gated", "G2_no_recipient_age_xgb+gated",
                                      "G3_single_wallet_logistic+gated", "B_production_features_refit_xgb+gated", "D1_phase17_frozen", "D1_phase17_frozen+gated")}
        section["segments"] = by_segment(frame, keep, seg)
        boot_frame = frame[window]
        section["bootstrap_eval_window_95ci"] = p17.bootstrap(boot_frame, {k: scores[k][window] for k in keep}, {k: keep[k][window] for k in keep}, reps=600)
        section["policies"] = {name: policy_sim.outcome(frame, actions) for name, actions in
                               policy_sim.policies(frame, flags["G1_single_wallet_xgb+gated"]).items()}
        section["policies_by_segment"] = {}
        for name, actions in policy_sim.policies(frame, flags["G1_single_wallet_xgb+gated"]).items():
            section["policies_by_segment"][name] = {col: {str(v): policy_sim.outcome(frame[(seg[col] == v).to_numpy()], actions[(seg[col] == v).to_numpy()])
                                                          for v in sorted(set(seg[col]))} for col in ("history", "recipient_kind", "relationship", "size")}
        report["sets"][set_name] = section
    with (OUT / "evaluation.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=1, default=float)
    return report


def verify():
    manifest, models = load_frozen()
    return {"candidates": list(models), "status": "REMEDIATION_FROZEN_OK"}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=("develop", "freeze", "evaluate", "verify"))
    action = cli.parse_args().action
    result = {"develop": develop, "freeze": freeze, "evaluate": evaluate, "verify": verify}[action]()
    if action == "develop":
        for name, c in result["candidates"].items():
            print(f"{name:34s} thr {c['threshold']:.4f} elig {c['eligibility']} | win AP {c['eval_window']['pr_auc']:.3f} rec {c['eval_window']['recall']:.3f} dis {c['eval_window']['legit_disruption']:.4f}"
                  f" | allweeks legit {c['all_weeks_legit_flag_rate_ungated']:.4f} | tiers {({k: round(v, 3) for k, v in c['legit_flag_rate_by_tier_ungated'].items()})}")
        print("production", result["production"])
    else:
        print(json.dumps(result if action == "verify" else {"done": action}, default=str)[:400])


if __name__ == "__main__":
    main()
