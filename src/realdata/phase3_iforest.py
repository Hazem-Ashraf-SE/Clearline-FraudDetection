"""Phase 3 — Isolation Forest Optimization (Validation-Only, Colab T4 GPU + Cloud CPU Ready).

Strictly uses train, tune, calibration, and policy splits. NEVER loads or touches the test split.
Does NOT modify production models (models/) or configs/.
Writes all outputs to models/research/phase3-iforest-20261215/.
"""
import io
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score
from xgboost import XGBClassifier

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.features import FEATURE_ORDER
from src.model_artifacts import load_artifacts
from src.realdata import build as rb
from src.realdata import train as rt
from src.risk_engine import blend, fraud_probability, normalize_anomaly_score

OUT_DIR = ROOT / "models/research/phase3-iforest-20261215"
DEFAULT_DATA_DIR = ROOT / "models/research/realdata-20261212"

# Confirmed zero-variance in BOTH PaySim and IBM TabFormer (Phase 1 audit)
DEAD_FEATURES = ("is_new_device", "is_new_ip", "recent_location_change")
ACTIVE_IDX = [i for i, f in enumerate(FEATURE_ORDER) if f not in DEAD_FEATURES]
ACTIVE_FEATURES = [FEATURE_ORDER[i] for i in ACTIVE_IDX]

SEEDS = (42, 101, 2026)
MAX_SAMPLES_GRID = (256, 512, 1024, 2048, 4096)
N_ESTIMATORS_GRID = (100, 200, 300)
ISO_MAX_FEATURES = 0.8


def detect_xgb_device():
    """Use Colab T4 GPU (cuda) when available, otherwise fall back to cpu."""
    try:
        X_tmp = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float32)
        y_tmp = np.array([0, 1], dtype=np.int32)
        XGBClassifier(n_estimators=1, max_depth=1, tree_method="hist", device="cuda").fit(X_tmp, y_tmp)
        return "cuda"
    except Exception:
        return "cpu"


def locate_or_build_features():
    """Find pre-built 22-feature parquets, or build them once from PaySim + TabFormer CSVs."""
    candidates = [
        DEFAULT_DATA_DIR,
        ROOT / "data/external",
        ROOT / "data/datasets",
    ]
    for folder in candidates:
        if (folder / "features-paysim.parquet").is_file() and (folder / "features-tabformer.parquet").is_file():
            print(f"Using existing feature parquets in: {folder}", flush=True)
            return folder

    # Search for raw CSVs under data/
    ps_csv = next(iter((ROOT / "data").rglob("PS_20174392719_1491204439457_log.csv")), None)
    tf_csv = next(iter((ROOT / "data").rglob("card_transaction.v1.csv")), None)
    if ps_csv is None or tf_csv is None:
        raise FileNotFoundError(
            f"Could not find feature parquets or raw CSVs under {ROOT / 'data'}. "
            f"Found PaySim={ps_csv}, TabFormer={tf_csv}."
        )
    print(f"Building 22-feature parquets into {DEFAULT_DATA_DIR} from:\n  PaySim={ps_csv}\n  TabFormer={tf_csv}", flush=True)
    DEFAULT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    ps_frame = rb.build_paysim(ps_csv)
    ps_frame.to_parquet(DEFAULT_DATA_DIR / "features-paysim.parquet", index=False)
    tf_frame = rb.build_tabformer(tf_csv)
    tf_frame.to_parquet(DEFAULT_DATA_DIR / "features-tabformer.parquet", index=False)
    return DEFAULT_DATA_DIR


def make_recency_weights(ds_arr, period_arr, ev_time_arr, mask, strength="moderate"):
    w = np.ones(int(mask.sum()), dtype=np.float32)
    ds_m = ds_arr[mask]
    per_m = period_arr[mask]
    t_m = ev_time_arr[mask]
    m_ps = ds_m == "paysim"
    if m_ps.any():
        t_ps = t_m[m_ps]
        norm = (t_ps - t_ps.min()) / max(t_ps.max() - t_ps.min(), 1.0)
        alpha = 1.0 if strength == "moderate" else 2.0
        w[m_ps] = np.exp(alpha * norm).astype(np.float32)
        w[m_ps] /= w[m_ps].mean()
    m_tf = ds_m == "tabformer"
    if m_tf.any():
        tf_map = {2015: 0.5, 2016: 1.0, 2017: 4.0} if strength == "moderate" else {2015: 0.25, 2016: 0.5, 2017: 12.0}
        w_tf = np.array([tf_map.get(int(yr), 1.0) for yr in per_m[m_tf]], dtype=np.float32)
        w[m_tf] = w_tf / w_tf.mean()
    return w


def fit_platt(margins_cal, y_cal):
    lr = LogisticRegression().fit(margins_cal.reshape(-1, 1), y_cal)
    return {"slope": float(lr.coef_[0, 0]), "intercept": float(lr.intercept_[0])}


def eval_scores_by_domain(y_arr, ds_arr, scores, threshold_hi=1.0, threshold_mid=0.5):
    out = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        ym, sm = y_arr[m], scores[m]
        f = ym == 1
        l = ym == 0
        hit_hi = sm >= threshold_hi
        hit_mid = sm >= threshold_mid
        out[dom] = {
            "pr_auc": float(average_precision_score(ym, sm)),
            "roc_auc": float(roc_auc_score(ym, sm)),
            "recall_at_p99": float(hit_hi[f].mean()) if f.any() else 0.0,
            "fpr_at_p99": float(hit_hi[l].mean()) if l.any() else 0.0,
            "recall_at_050": float(hit_mid[f].mean()) if f.any() else 0.0,
            "fpr_at_050": float(hit_mid[l].mean()) if l.any() else 0.0,
        }
    return out


def eval_blend_metrics(y_arr, ds_arr, sup, ano, rules):
    """Evaluate 55/25/20 serving blend and 75/25 ML-only blend on policy split."""
    risk_55_25_20 = blend(sup, ano, rules)
    risk_75_25 = 0.75 * sup + 0.25 * ano
    out = {}
    for label, sc in (("blend_55_25_20", risk_55_25_20), ("blend_75_25_ml", risk_75_25)):
        out[label] = {}
        for dom in ("all", "paysim", "tabformer"):
            m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
            out[label][dom] = {
                "pr_auc": float(average_precision_score(y_arr[m], sc[m])),
                "roc_auc": float(roc_auc_score(y_arr[m], sc[m])),
            }
    return out


def main():
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    device = detect_xgb_device()
    cpu_count = os.cpu_count() or 2
    print(f"=== PHASE 3: ISOLATION FOREST OPTIMIZATION (VALIDATION-ONLY) ===", flush=True)
    print(f"XGBoost device={device} (tree_method='hist') | IsolationForest n_jobs=-1 (CPUs={cpu_count})", flush=True)
    print(f"Active IF features ({len(ACTIVE_FEATURES)}/22): dropped zero-var {DEAD_FEATURES}", flush=True)

    data_dir = locate_or_build_features()

    # Strictly load ONLY train + validation (NEVER test!)
    dev = rt.load(data_dir, splits=("train", "validation"))
    parts = rt.development_partitions(dev)
    assert set(dev.split.unique()) == {"train", "validation"}, "Test split must NEVER be loaded in Phase 3!"

    X = dev[FEATURE_ORDER].to_numpy(np.float32)
    y = dev["label"].to_numpy()
    ds = dev["dataset"].to_numpy()
    period = dev["period"].to_numpy()
    ev_time = dev["event_time"].to_numpy(np.float64)

    tr, tu, ca, po = parts["train"], parts["tune"], parts["calibration"], parts["policy"]
    X_po, y_po, ds_po = X[po], y[po], ds[po]
    rules_po = rt.rules_score(dev[po])

    # ------------------------------------------------------------------
    # STEP 1: Fit Phase 2 Unified XGBoost Candidates on T4 GPU
    #   - B_mod_recency_combined (d4_strong, 91 trees)
    #   - C_str_recency_combined (d3_reg, 81 trees) + 3-seed stability check
    # ------------------------------------------------------------------
    print("\n=== STEP 1: PHASE 2 UNIFIED XGBOOST CANDIDATES + C(d3_reg) 3-SEED STABILITY ===", flush=True)
    w_mod = make_recency_weights(ds, period, ev_time, tr, "moderate")
    w_str = make_recency_weights(ds, period, ev_time, tr, "strong")

    b_params = dict(
        n_estimators=91, learning_rate=0.03, max_depth=4, min_child_weight=50,
        reg_lambda=100.0, reg_alpha=10.0, gamma=2.0, subsample=0.75, colsample_bytree=0.6,
        scale_pos_weight=10.0, max_delta_step=1.0, tree_method="hist", device=device, random_state=42,
    )
    t_b = time.time()
    xgb_B = XGBClassifier(**b_params)
    xgb_B.fit(X[tr], y[tr], sample_weight=w_mod)
    platt_B = fit_platt(xgb_B.predict(X[ca], output_margin=True).astype(np.float64), y[ca])
    sup_B_po = fraud_probability(xgb_B.predict(X_po, output_margin=True).astype(np.float64), platt_B)
    xgb_B_policy = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_po), dtype=bool) if dom == "all" else (ds_po == dom)
        xgb_B_policy[dom] = {
            "pr_auc": float(average_precision_score(y_po[m], sup_B_po[m])),
            "roc_auc": float(roc_auc_score(y_po[m], sup_B_po[m])),
            "log_loss": float(log_loss(y_po[m], np.clip(sup_B_po[m], 1e-7, 1 - 1e-7))),
        }
    print(
        f"XGB B_mod_recency (d4_strong, 91t, {time.time()-t_b:.1f}s) | "
        f"POL ALL={xgb_B_policy['all']['pr_auc']:.4f}/{xgb_B_policy['all']['roc_auc']:.4f} | "
        f"PS={xgb_B_policy['paysim']['pr_auc']:.4f} | TF={xgb_B_policy['tabformer']['pr_auc']:.4f}",
        flush=True,
    )

    c_seed_runs = []
    xgb_C, platt_C, sup_C_po = None, None, None
    for sd in SEEDS:
        t_c = time.time()
        c_params = dict(
            n_estimators=81, learning_rate=0.03, max_depth=3, min_child_weight=25,
            reg_lambda=50.0, reg_alpha=5.0, gamma=1.0, subsample=0.8, colsample_bytree=0.7,
            scale_pos_weight=10.0, max_delta_step=1.0, tree_method="hist", device=device, random_state=sd,
        )
        m_c = XGBClassifier(**c_params)
        m_c.fit(X[tr], y[tr], sample_weight=w_str)
        p_c = fit_platt(m_c.predict(X[ca], output_margin=True).astype(np.float64), y[ca])
        s_tu = fraud_probability(m_c.predict(X[tu], output_margin=True).astype(np.float64), p_c)
        s_po = fraud_probability(m_c.predict(X_po, output_margin=True).astype(np.float64), p_c)
        run_info = {"seed": sd, "seconds": round(time.time() - t_c, 1), "platt": p_c, "tune": {}, "policy": {}}
        for sp_name, y_sp, ds_sp, sc_sp in (("tune", y[tu], ds[tu], s_tu), ("policy", y_po, ds_po, s_po)):
            for dom in ("all", "paysim", "tabformer"):
                m = np.ones(len(y_sp), dtype=bool) if dom == "all" else (ds_sp == dom)
                run_info[sp_name][dom] = {
                    "pr_auc": float(average_precision_score(y_sp[m], sc_sp[m])),
                    "roc_auc": float(roc_auc_score(y_sp[m], sc_sp[m])),
                    "log_loss": float(log_loss(y_sp[m], np.clip(sc_sp[m], 1e-7, 1 - 1e-7))),
                }
        c_seed_runs.append(run_info)
        if sd == 42:
            xgb_C, platt_C, sup_C_po = m_c, p_c, s_po

    c_stability = {}
    for dom in ("all", "paysim", "tabformer"):
        prs = [r["policy"][dom]["pr_auc"] for r in c_seed_runs]
        rocs = [r["policy"][dom]["roc_auc"] for r in c_seed_runs]
        lls = [r["policy"][dom]["log_loss"] for r in c_seed_runs]
        c_stability[dom] = {
            "pr_mean": float(np.mean(prs)), "pr_std": float(np.std(prs)),
            "roc_mean": float(np.mean(rocs)), "roc_std": float(np.std(rocs)),
            "ll_mean": float(np.mean(lls)), "ll_std": float(np.std(lls)),
        }
    xgb_C_policy = c_seed_runs[0]["policy"]
    print(
        f"XGB C_str_recency (d3_reg, 81t, 3-seed) | "
        f"POL ALL={c_stability['all']['pr_mean']:.4f}±{c_stability['all']['pr_std']:.4f} (ROC {c_stability['all']['roc_mean']:.4f}) | "
        f"PS={c_stability['paysim']['pr_mean']:.4f}±{c_stability['paysim']['pr_std']:.4f} | "
        f"TF={c_stability['tabformer']['pr_mean']:.4f}±{c_stability['tabformer']['pr_std']:.4f}",
        flush=True,
    )

    # Save Phase 2 XGBoost reference models for Phase 4 reuse
    joblib.dump(xgb_B, OUT_DIR / "xgb_B_mod_recency_d4_strong.joblib", compress=3)
    joblib.dump(xgb_C, OUT_DIR / "xgb_C_str_recency_d3_reg.joblib", compress=3)
    (OUT_DIR / "xgb_candidates_meta.json").write_text(
        json.dumps({"B": {"platt": platt_B, "policy": xgb_B_policy}, "C": {"platt": platt_C, "policy": xgb_C_policy, "stability_3seed": c_stability}}, indent=2) + "\n",
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # STEP 2: Baseline iso_ms4096_mf08 (from models/, or fresh-fit fallback if Colab clone differs)
    # ------------------------------------------------------------------
    print("\n=== STEP 2: BASELINE iso_ms4096_mf08 (READ-ONLY) ===", flush=True)
    legit_train = np.flatnonzero(tr & (y == 0))
    try:
        raw_prod, prod_ver = load_artifacts(ROOT / "models")
        base_iso = joblib.load(io.BytesIO(raw_prod["iso_forest.joblib"]))
        base_cal = json.loads(raw_prod["anomaly_calibration.json"])
        base_ano_po = normalize_anomaly_score(base_iso.score_samples(X_po), base_cal)
    except Exception as exc:
        print(f"Note: models/ hash check skipped on this clone ({exc}); fitting baseline iso_ms4096_mf08 (22f, n=100, ms=4096) on legit train...", flush=True)
        prod_ver = "baseline_ms4096_mf08_22f_refit"
        rng_b = np.random.default_rng(42)
        b_fit = rng_b.choice(legit_train, size=min(500_000, len(legit_train)), replace=False)
        b_cal = rng_b.choice(legit_train, size=min(300_000, len(legit_train)), replace=False)
        base_iso = IsolationForest(n_estimators=100, max_samples=4096, max_features=0.8, contamination=0.02, random_state=42, n_jobs=-1)
        base_iso.fit(X[b_fit])
        b_leg = -base_iso.score_samples(X[b_cal])
        base_cal = {"p50": float(np.percentile(b_leg, 50)), "p99": float(np.percentile(b_leg, 99))}
        base_ano_po = normalize_anomaly_score(base_iso.score_samples(X_po), base_cal)
    base_iso_standalone = eval_scores_by_domain(y_po, ds_po, base_ano_po)
    base_with_B = eval_blend_metrics(y_po, ds_po, sup_B_po, base_ano_po, rules_po)
    base_with_C = eval_blend_metrics(y_po, ds_po, sup_C_po, base_ano_po, rules_po)
    print(
        f"BASELINE IF ({prod_ver}, 22f, ms=4096, n=100) | "
        f"Standalone ALL={base_iso_standalone['all']['pr_auc']:.4f}/{base_iso_standalone['all']['roc_auc']:.4f} "
        f"PS={base_iso_standalone['paysim']['pr_auc']:.4f} TF={base_iso_standalone['tabformer']['pr_auc']:.4f} | "
        f"With B(55/25/20)={base_with_B['blend_55_25_20']['all']['pr_auc']:.4f} | "
        f"With C(55/25/20)={base_with_C['blend_55_25_20']['all']['pr_auc']:.4f}",
        flush=True,
    )

    # ------------------------------------------------------------------
    # STEP 3: Isolation Forest Sweep (19 Active Features, Legit Train Only, 3 Seeds)
    # ------------------------------------------------------------------
    print("\n=== STEP 3: ISOLATION FOREST SWEEP (19 ACTIVE FEATURES, LEGIT TRAIN ONLY, 3 SEEDS) ===", flush=True)
    X_po_active = X_po[:, ACTIVE_IDX]

    sweep_summary = []
    best_key, best_score, best_cfg = None, -1e9, None

    for ms in MAX_SAMPLES_GRID:
        for n_est in N_ESTIMATORS_GRID:
            cfg_name = f"if19_ms{ms}_n{n_est}"
            t_cfg = time.time()
            seed_metrics = []
            for sd in SEEDS:
                rng = np.random.default_rng(sd)
                fit_idx = rng.choice(legit_train, size=min(500_000, len(legit_train)), replace=False)
                cal_idx = rng.choice(legit_train, size=min(200_000, len(legit_train)), replace=False)

                iso = IsolationForest(
                    n_estimators=n_est, max_samples=min(ms, len(fit_idx)),
                    max_features=ISO_MAX_FEATURES, contamination=0.02,
                    random_state=sd, n_jobs=-1,
                )
                iso.fit(X[fit_idx][:, ACTIVE_IDX])

                leg_raw = -iso.score_samples(X[cal_idx][:, ACTIVE_IDX])
                cal_sd = {"p50": float(np.percentile(leg_raw, 50)), "p99": float(np.percentile(leg_raw, 99))}
                raw_po = iso.score_samples(X_po_active)
                ano_po = normalize_anomaly_score(raw_po, cal_sd)

                leg_po_raw = -raw_po[y_po == 0]
                p99_drift = abs(cal_sd["p99"] - float(np.percentile(leg_po_raw, 99)))

                standalone = eval_scores_by_domain(y_po, ds_po, ano_po)
                with_B = eval_blend_metrics(y_po, ds_po, sup_B_po, ano_po, rules_po)
                with_C = eval_blend_metrics(y_po, ds_po, sup_C_po, ano_po, rules_po)
                seed_metrics.append({
                    "seed": sd, "calibration": cal_sd, "p99_drift": float(p99_drift),
                    "standalone": standalone, "with_B": with_B, "with_C": with_C,
                })

            # Aggregate 3-seed mean ± std
            def agg_metric(getter):
                vals = [getter(m) for m in seed_metrics]
                return {"mean": float(np.mean(vals)), "std": float(np.std(vals))}

            entry = {
                "name": cfg_name, "max_samples": ms, "n_estimators": n_est, "max_features": ISO_MAX_FEATURES,
                "active_features": len(ACTIVE_IDX), "seconds": round(time.time() - t_cfg, 1),
                "p99_drift": agg_metric(lambda m: m["p99_drift"]),
                "standalone": {
                    dom: {
                        k: agg_metric(lambda m, d=dom, mk=k: m["standalone"][d][mk])
                        for k in ("pr_auc", "roc_auc", "recall_at_p99", "fpr_at_p99", "recall_at_050", "fpr_at_050")
                    }
                    for dom in ("all", "paysim", "tabformer")
                },
                "with_B_55_25_20": {
                    dom: {
                        k: agg_metric(lambda m, d=dom, mk=k: m["with_B"]["blend_55_25_20"][d][mk])
                        for k in ("pr_auc", "roc_auc")
                    }
                    for dom in ("all", "paysim", "tabformer")
                },
                "with_C_55_25_20": {
                    dom: {
                        k: agg_metric(lambda m, d=dom, mk=k: m["with_C"]["blend_55_25_20"][d][mk])
                        for k in ("pr_auc", "roc_auc")
                    }
                    for dom in ("all", "paysim", "tabformer")
                },
                "with_B_75_25_ml": {
                    dom: {
                        k: agg_metric(lambda m, d=dom, mk=k: m["with_B"]["blend_75_25_ml"][d][mk])
                        for k in ("pr_auc", "roc_auc")
                    }
                    for dom in ("all", "paysim", "tabformer")
                },
                "with_C_75_25_ml": {
                    dom: {
                        k: agg_metric(lambda m, d=dom, mk=k: m["with_C"]["blend_75_25_ml"][d][mk])
                        for k in ("pr_auc", "roc_auc")
                    }
                    for dom in ("all", "paysim", "tabformer")
                },
            }
            # Incremental deltas vs standalone XGBoost (B and C) and vs baseline IF
            entry["delta_vs_B_alone_pr"] = entry["with_B_55_25_20"]["all"]["pr_auc"]["mean"] - xgb_B_policy["all"]["pr_auc"]
            entry["delta_vs_C_alone_pr"] = entry["with_C_55_25_20"]["all"]["pr_auc"]["mean"] - xgb_C_policy["all"]["pr_auc"]
            entry["delta_vs_baseIF_with_B_pr"] = entry["with_B_55_25_20"]["all"]["pr_auc"]["mean"] - base_with_B["blend_55_25_20"]["all"]["pr_auc"]
            entry["delta_vs_baseIF_with_C_pr"] = entry["with_C_55_25_20"]["all"]["pr_auc"]["mean"] - base_with_C["blend_55_25_20"]["all"]["pr_auc"]

            # Selection score: rewards standalone mean domain PR/ROC + blended PR with B & C, penalizing instability/drift
            dom_mean_pr = 0.5 * (entry["standalone"]["paysim"]["pr_auc"]["mean"] + entry["standalone"]["tabformer"]["pr_auc"]["mean"])
            dom_mean_roc = 0.5 * (entry["standalone"]["paysim"]["roc_auc"]["mean"] + entry["standalone"]["tabformer"]["roc_auc"]["mean"])
            blend_mean_pr = 0.5 * (entry["with_B_55_25_20"]["all"]["pr_auc"]["mean"] + entry["with_C_55_25_20"]["all"]["pr_auc"]["mean"])
            sel_score = 0.35 * dom_mean_pr + 0.25 * dom_mean_roc + 0.40 * blend_mean_pr - 0.50 * entry["p99_drift"]["mean"]
            entry["selection_score"] = float(sel_score)
            sweep_summary.append(entry)

            if sel_score > best_score:
                best_score, best_key, best_cfg = sel_score, cfg_name, (ms, n_est)

            st_a = entry["standalone"]["all"]
            st_p = entry["standalone"]["paysim"]
            st_t = entry["standalone"]["tabformer"]
            print(
                f"{cfg_name:15s} ({entry['seconds']:5.1f}s) | "
                f"IF ALL={st_a['pr_auc']['mean']:.4f}±{st_a['pr_auc']['std']:.4f} (ROC {st_a['roc_auc']['mean']:.4f}) | "
                f"PS={st_p['pr_auc']['mean']:.4f} TF={st_t['pr_auc']['mean']:.4f} | "
                f"Rec@p99={st_a['recall_at_p99']['mean']*100:5.2f}% FPR={st_a['fpr_at_p99']['mean']*100:4.2f}% | "
                f"+B={entry['with_B_55_25_20']['all']['pr_auc']['mean']:.4f} ({entry['delta_vs_baseIF_with_B_pr']:+.4f}) "
                f"+C={entry['with_C_55_25_20']['all']['pr_auc']['mean']:.4f} ({entry['delta_vs_baseIF_with_C_pr']:+.4f})",
                flush=True,
            )

    # ------------------------------------------------------------------
    # STEP 4: Refit Top Candidate & Legit Training p50/p99 Anchors (300k legit sample)
    # ------------------------------------------------------------------
    best_ms, best_n = best_cfg
    print(f"\n=== STEP 4: REFITTING TOP CANDIDATE {best_key} (max_samples={best_ms}, n_estimators={best_n}) ===", flush=True)
    rng = np.random.default_rng(42)
    fit_idx = rng.choice(legit_train, size=min(500_000, len(legit_train)), replace=False)
    cal_idx = rng.choice(legit_train, size=min(300_000, len(legit_train)), replace=False)
    best_iso = IsolationForest(
        n_estimators=best_n, max_samples=min(best_ms, len(fit_idx)),
        max_features=ISO_MAX_FEATURES, contamination=0.02, random_state=42, n_jobs=-1,
    )
    best_iso.fit(X[fit_idx][:, ACTIVE_IDX])
    leg_scores = -best_iso.score_samples(X[cal_idx][:, ACTIVE_IDX])
    best_cal = {
        "p50": float(np.percentile(leg_scores, 50)),
        "p99": float(np.percentile(leg_scores, 99)),
        "active_feature_indices": ACTIVE_IDX,
        "active_features": ACTIVE_FEATURES,
        "dropped_zero_var_features": list(DEAD_FEATURES),
        "max_samples": best_ms,
        "n_estimators": best_n,
        "max_features": ISO_MAX_FEATURES,
        "calibration_legit_rows": int(len(cal_idx)),
    }
    joblib.dump(best_iso, OUT_DIR / "best_iso_forest.joblib", compress=3)
    (OUT_DIR / "best_iso_calibration.json").write_text(json.dumps(best_cal, indent=2) + "\n", encoding="utf-8")
    iso_mb = (OUT_DIR / "best_iso_forest.joblib").stat().st_size / (1024 * 1024)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "test_split_touched": False,
        "xgb_device": device,
        "active_feature_indices": ACTIVE_IDX,
        "dropped_zero_var_features": list(DEAD_FEATURES),
        "xgb_candidates": {
            "B_mod_recency_d4_strong": {"trees": 91, "platt": platt_B, "policy": xgb_B_policy},
            "C_str_recency_d3_reg": {"trees": 81, "platt": platt_C, "policy": xgb_C_policy,
                                     "stability_3seed_policy": c_stability, "seed_runs": c_seed_runs},
        },
        "baseline_iso": {
            "version": prod_ver, "calibration": base_cal,
            "standalone_policy": base_iso_standalone, "with_B": base_with_B, "with_C": base_with_C,
        },
        "sweep_3seed": sweep_summary,
        "selected_candidate": {
            "name": best_key, "max_samples": best_ms, "n_estimators": best_n,
            "joblib_mb": round(iso_mb, 3), "calibration": best_cal,
        },
        "seconds": round(time.time() - t0, 1),
    }
    (OUT_DIR / "phase3-iforest-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nPhase 3 DONE in {report['seconds']}s! Selected: {best_key} ({iso_mb:.2f} MB), p50={best_cal['p50']:.4f}, p99={best_cal['p99']:.4f}", flush=True)
    print(f"Saved report & artifacts to: {OUT_DIR}", flush=True)


if __name__ == "__main__":
    main()
