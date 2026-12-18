"""Phase 4 — Probability Calibration & Score Blending (Validation-Only).

Strictly uses train (for model refit fallback only), calibration (cal), and policy splits.
NEVER loads or touches the test split.
Does NOT modify production models (models/) or configs/.
Writes all outputs to models/research/phase4-calibration-blend-20261215/.
"""
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from xgboost import XGBClassifier

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.features import FEATURE_ORDER
from src.model_artifacts import load_artifacts
from src.realdata import phase3_iforest as p3
from src.realdata import train as rt
from src.risk_engine import fraud_probability, normalize_anomaly_score, rule_heuristic_score, takeover_pattern

OUT_DIR = ROOT / "models/research/phase4-calibration-blend-20261215"
PHASE3_DIR = ROOT / "models/research/phase3-iforest-20261215"

WEIGHT_GRID = (
    ("55/25/20", (0.55, 0.25, 0.20)),
    ("75/20/5",  (0.75, 0.20, 0.05)),
    ("80/15/5",  (0.80, 0.15, 0.05)),
    ("85/15/0",  (0.85, 0.15, 0.00)),
    ("90/10/0",  (0.90, 0.10, 0.00)),
    ("95/5/0",   (0.95, 0.05, 0.00)),
    ("100/0/0",  (1.00, 0.00, 0.00)),
)


def cal_metrics(y_arr, ds_arr, probs):
    out = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        ym = y_arr[m]
        pm = np.clip(probs[m], 1e-7, 1.0 - 1e-7)
        out[dom] = {
            "rows": int(m.sum()),
            "actual_prevalence": float(ym.mean()),
            "mean_predicted": float(probs[m].mean()),
            "pred_to_actual_ratio": float(probs[m].mean() / max(ym.mean(), 1e-12)),
            "brier": float(brier_score_loss(ym, probs[m])),
            "log_loss": float(log_loss(ym, pm)),
            "pr_auc": float(average_precision_score(ym, probs[m])),
            "roc_auc": float(roc_auc_score(ym, probs[m])),
            "p99": float(np.percentile(probs[m], 99)),
            "max": float(probs[m].max()),
        }
    return out


def blend_metrics(y_arr, ds_arr, scores):
    out = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        ym = y_arr[m]
        sm = np.clip(scores[m], 1e-7, 1.0 - 1e-7)
        out[dom] = {
            "pr_auc": float(average_precision_score(ym, scores[m])),
            "roc_auc": float(roc_auc_score(ym, scores[m])),
            "log_loss": float(log_loss(ym, sm)),
            "p99": float(np.percentile(scores[m], 99)),
            "max": float(scores[m].max()),
        }
    return out


def load_or_fit_xgb(name, X, y, ds, period, ev_time, tr, device):
    saved = PHASE3_DIR / f"xgb_{name}.joblib"
    if saved.is_file():
        print(f"Loaded {name} from {saved}", flush=True)
        return joblib.load(saved)
    t0 = time.time()
    if name.startswith("C_"):
        w = p3.make_recency_weights(ds, period, ev_time, tr, "strong")
        params = dict(
            n_estimators=81, learning_rate=0.03, max_depth=3, min_child_weight=25,
            reg_lambda=50.0, reg_alpha=5.0, gamma=1.0, subsample=0.8, colsample_bytree=0.7,
            scale_pos_weight=10.0, max_delta_step=1.0, tree_method="hist", device=device, random_state=42,
        )
    else:
        w = p3.make_recency_weights(ds, period, ev_time, tr, "moderate")
        params = dict(
            n_estimators=91, learning_rate=0.03, max_depth=4, min_child_weight=50,
            reg_lambda=100.0, reg_alpha=10.0, gamma=2.0, subsample=0.75, colsample_bytree=0.6,
            scale_pos_weight=10.0, max_delta_step=1.0, tree_method="hist", device=device, random_state=42,
        )
    model = XGBClassifier(**params)
    model.fit(X[tr], y[tr], sample_weight=w)
    print(f"Fitted {name} on {device} in {time.time() - t0:.1f}s", flush=True)
    return model


def load_or_fit_iso22(X, y, tr):
    try:
        raw_prod, prod_ver = load_artifacts(ROOT / "models")
        iso = joblib.load(io.BytesIO(raw_prod["iso_forest.joblib"]))
        cal = json.loads(raw_prod["anomaly_calibration.json"])
        print(f"Loaded 22-feature Isolation Forest from models/ ({prod_ver})", flush=True)
        return iso, cal, prod_ver
    except Exception as exc:
        print(f"Note: models/ hash check skipped on this clone ({exc}); fitting 22f iso_ms4096_mf08 (n=100) on legit train...", flush=True)
        legit_train = np.flatnonzero(tr & (y == 0))
        rng = np.random.default_rng(42)
        fit_idx = rng.choice(legit_train, size=min(500_000, len(legit_train)), replace=False)
        cal_idx = rng.choice(legit_train, size=min(300_000, len(legit_train)), replace=False)
        iso = IsolationForest(
            n_estimators=100, max_samples=4096, max_features=0.8,
            contamination=0.02, random_state=42, n_jobs=-1,
        )
        iso.fit(X[fit_idx])
        leg_raw = -iso.score_samples(X[cal_idx])
        cal = {"p50": float(np.percentile(leg_raw, 50)), "p99": float(np.percentile(leg_raw, 99))}
        return iso, cal, "iso_ms4096_mf08_22f_refit"


def fit_and_eval_calibrators(margins_cal, y_cal, ds_cal, margins_po, y_po, ds_po):
    # 1. Unified Platt (sigmoid) on cal
    platt_lr = LogisticRegression().fit(margins_cal.reshape(-1, 1), y_cal)
    platt_params = {"slope": float(platt_lr.coef_[0, 0]), "intercept": float(platt_lr.intercept_[0])}
    p_platt = fraud_probability(margins_po, platt_params)

    # 2. Isotonic regression on cal
    iso_reg = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(margins_cal, y_cal)
    p_iso = iso_reg.predict(margins_po).astype(np.float64)

    # 3. Domain-specific Platt (PaySim cal + TabFormer cal separately)
    dom_platt_params = {}
    p_dom_platt = np.zeros(len(y_po), dtype=np.float64)
    for dom in ("paysim", "tabformer"):
        mc = ds_cal == dom
        mp = ds_po == dom
        lr_d = LogisticRegression().fit(margins_cal[mc].reshape(-1, 1), y_cal[mc])
        dom_platt_params[dom] = {"slope": float(lr_d.coef_[0, 0]), "intercept": float(lr_d.intercept_[0])}
        p_dom_platt[mp] = fraud_probability(margins_po[mp], dom_platt_params[dom])

    return {
        "platt_unified": {"params": platt_params, "policy": cal_metrics(y_po, ds_po, p_platt), "probs_po": p_platt},
        "isotonic_unified": {
            "n_thresholds": int(len(iso_reg.X_thresholds_)),
            "calibrator": iso_reg,
            "policy": cal_metrics(y_po, ds_po, p_iso),
            "probs_po": p_iso,
        },
        "platt_domain_specific": {"params": dom_platt_params, "policy": cal_metrics(y_po, ds_po, p_dom_platt), "probs_po": p_dom_platt},
    }


def missing_signal_check(selected_weights):
    """Verify how live wallet security signals (absent offline) behave under the chosen blend weights."""
    w_xgb, w_if, w_rules = selected_weights
    # Case 1: Offline transaction (device/IP/location neutral = 0)
    offline_feat = {f: 0.0 for f in FEATURE_ORDER}
    offline_feat.update(amount=500.0, hour=14, user_avg_amount=100.0, amount_over_user_avg=5.0,
                        is_new_recipient=1.0, is_new_overseas_recipient=1.0, failed_auth_15m=0, session_verified=1)
    r_off, _ = rule_heuristic_score(offline_feat)

    # Case 2: Live wallet account-takeover attempt (new device + new country + new IP + location change + small probe)
    takeover_feat = dict(offline_feat)
    takeover_feat.update(
        amount=1200.0, hour=2, is_late_night=1.0, is_unusual_hour=1.0, amount_over_user_avg=10.0,
        is_new_device=1.0, is_new_country=1.0, is_new_ip=1.0, recent_location_change=1.0,
        recent_small_purchase=1.0, time_since_prev_txn_min=2.0,
    )
    r_to, reasons_to = rule_heuristic_score(takeover_feat)
    hard_to = takeover_pattern(takeover_feat)

    return {
        "selected_weights_xgb_if_rules": list(selected_weights),
        "offline_zero_var_features": ["is_new_device", "is_new_ip", "recent_location_change"],
        "offline_rule_score_example": float(r_off),
        "live_takeover_rule_score_example": float(r_to),
        "live_takeover_hard_override_triggers_BLOCK": bool(hard_to),
        "max_blended_score_when_rules_zero": float(w_xgb + w_if),
        "architectural_analysis": [
            f"Under weights ({w_xgb:.2f}/{w_if:.2f}/{w_rules:.2f}), offline transactions with rules=0 can reach a score ceiling of {w_xgb + w_if:.2f} (vs 0.80 under 55/25/20).",
            "Hard deterministic security overrides remain 100% independent of blend weights: takeover_pattern (immediate BLOCK + session freeze), hold_first_low_value_attempt (FLAG), api-safeguards-1 velocity burst (FLAG), and wallet-policy-2 W1-W7 (FLAG).",
            "Because is_new_device, is_new_ip, and recent_location_change are zero-variance in PaySim and TabFormer, XGBoost and Isolation Forest cannot learn weights for them; live wallet defense for those signals is enforced by the independent rule/policy layers, not diluted into the ML score.",
        ],
    }


def main():
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    device = p3.detect_xgb_device()
    print("=== PHASE 4: CALIBRATION & SCORE BLENDING (VALIDATION-ONLY) ===", flush=True)
    print(f"XGBoost device={device} | Calibration split=cal | Evaluation split=policy (test NEVER touched)", flush=True)

    data_dir = p3.locate_or_build_features()
    dev = rt.load(data_dir, splits=("train", "validation"))
    parts = rt.development_partitions(dev)
    assert set(dev.split.unique()) == {"train", "validation"}, "Test split must NEVER be loaded in Phase 4!"

    X = dev[FEATURE_ORDER].to_numpy(np.float32)
    y = dev["label"].to_numpy()
    ds = dev["dataset"].to_numpy()
    period = dev["period"].to_numpy()
    ev_time = dev["event_time"].to_numpy(np.float64)

    tr, ca, po = parts["train"], parts["calibration"], parts["policy"]
    X_ca, y_ca, ds_ca = X[ca], y[ca], ds[ca]
    X_po, y_po, ds_po = X[po], y[po], ds[po]
    rules_po = rt.rules_score(dev[po])

    # Load or fit locked-in models
    xgb_C = load_or_fit_xgb("C_str_recency_d3_reg", X, y, ds, period, ev_time, tr, device)
    xgb_B = load_or_fit_xgb("B_mod_recency_d4_strong", X, y, ds, period, ev_time, tr, device)
    iso22, iso22_cal, iso22_ver = load_or_fit_iso22(X, y, tr)

    ano_po = normalize_anomaly_score(iso22.score_samples(X_po), iso22_cal)

    # ------------------------------------------------------------------
    # STEP 1: Probability Calibration Comparison (fit on cal -> eval on policy)
    # ------------------------------------------------------------------
    print("\n=== STEP 1: PROBABILITY CALIBRATION COMPARISON (fit on cal -> eval on policy) ===", flush=True)
    cal_results = {}
    for label, model in (("C_str_recency_d3_reg", xgb_C), ("B_mod_recency_d4_strong", xgb_B)):
        m_ca = model.predict(X_ca, output_margin=True).astype(np.float64)
        m_po = model.predict(X_po, output_margin=True).astype(np.float64)
        res = fit_and_eval_calibrators(m_ca, y_ca, ds_ca, m_po, y_po, ds_po)
        cal_results[label] = res
        print(f"\n--- {label} ---", flush=True)
        for cal_name in ("platt_unified", "isotonic_unified", "platt_domain_specific"):
            pol = res[cal_name]["policy"]
            a, ps, tf = pol["all"], pol["paysim"], pol["tabformer"]
            print(
                f"  {cal_name:22s} | ALL  Brier={a['brier']:.5f} LL={a['log_loss']:.5f} PR={a['pr_auc']:.4f} ROC={a['roc_auc']:.4f} pred={a['mean_predicted']*100:.3f}% (act {a['actual_prevalence']*100:.3f}%)\n"
                f"                         | PS   Brier={ps['brier']:.5f} LL={ps['log_loss']:.5f} PR={ps['pr_auc']:.4f} pred={ps['mean_predicted']*100:.3f}% (act {ps['actual_prevalence']*100:.3f}%)\n"
                f"                         | TF   Brier={tf['brier']:.5f} LL={tf['log_loss']:.5f} PR={tf['pr_auc']:.4f} pred={tf['mean_predicted']*100:.3f}% (act {tf['actual_prevalence']*100:.3f}%)",
                flush=True,
            )

    # Pick winning unified calibrator for C (Platt vs Isotonic) based on policy ALL Log-Loss + Brier
    c_platt_ll = cal_results["C_str_recency_d3_reg"]["platt_unified"]["policy"]["all"]["log_loss"]
    c_iso_ll = cal_results["C_str_recency_d3_reg"]["isotonic_unified"]["policy"]["all"]["log_loss"]
    c_platt_brier = cal_results["C_str_recency_d3_reg"]["platt_unified"]["policy"]["all"]["brier"]
    c_iso_brier = cal_results["C_str_recency_d3_reg"]["isotonic_unified"]["policy"]["all"]["brier"]
    # Note: Platt is natively supported by web/risk.js (slope/intercept); check if Isotonic materially improves LL & Brier
    best_unified_cal_name = "isotonic_unified" if (c_iso_ll < c_platt_ll - 0.0002 and c_iso_brier < c_platt_brier) else "platt_unified"
    print(f"\nCalibration check (C_str_recency): Platt LL={c_platt_ll:.5f}/Brier={c_platt_brier:.5f} vs Isotonic LL={c_iso_ll:.5f}/Brier={c_iso_brier:.5f} -> preferred={best_unified_cal_name}", flush=True)

    # ------------------------------------------------------------------
    # STEP 2: Standalone Components & Blend Weight Sweep on policy
    # ------------------------------------------------------------------
    print("\n=== STEP 2: STANDALONE COMPONENTS ON POLICY ===", flush=True)
    standalone = {
        "iso_forest_0_100_0": blend_metrics(y_po, ds_po, ano_po),
        "rules_0_0_100": blend_metrics(y_po, ds_po, rules_po),
        "xgb_C_platt_100_0_0": blend_metrics(y_po, ds_po, cal_results["C_str_recency_d3_reg"]["platt_unified"]["probs_po"]),
        "xgb_C_isotonic_100_0_0": blend_metrics(y_po, ds_po, cal_results["C_str_recency_d3_reg"]["isotonic_unified"]["probs_po"]),
        "xgb_B_platt_100_0_0": blend_metrics(y_po, ds_po, cal_results["B_mod_recency_d4_strong"]["platt_unified"]["probs_po"]),
    }
    for k, v in standalone.items():
        a, ps, tf = v["all"], v["paysim"], v["tabformer"]
        print(
            f"  {k:24s} | ALL PR={a['pr_auc']:.4f} ROC={a['roc_auc']:.4f} LL={a['log_loss']:.5f} p99={a['p99']:.4f} max={a['max']:.4f} | "
            f"PS PR={ps['pr_auc']:.4f} | TF PR={tf['pr_auc']:.4f}",
            flush=True,
        )

    print("\n=== STEP 3: BLEND WEIGHT SWEEP ON POLICY (Primary C Platt, Primary C Isotonic, Secondary B Platt) ===", flush=True)
    sweeps = {}
    for sweep_name, probs_xgb in (
        ("C_platt", cal_results["C_str_recency_d3_reg"]["platt_unified"]["probs_po"]),
        ("C_isotonic", cal_results["C_str_recency_d3_reg"]["isotonic_unified"]["probs_po"]),
        ("B_platt", cal_results["B_mod_recency_d4_strong"]["platt_unified"]["probs_po"]),
    ):
        print(f"\n--- Weight Sweep: {sweep_name} ---", flush=True)
        rows = []
        xgb_only_pr = average_precision_score(y_po, probs_xgb)
        xgb_only_roc = roc_auc_score(y_po, probs_xgb)
        for w_label, (wx, wi, wr) in WEIGHT_GRID:
            sc = wx * probs_xgb + wi * ano_po + wr * rules_po
            bm = blend_metrics(y_po, ds_po, sc)
            a, ps, tf = bm["all"], bm["paysim"], bm["tabformer"]
            beats_or_matches = (a["pr_auc"] >= xgb_only_pr - 0.002) and (a["roc_auc"] >= xgb_only_roc - 0.005)
            rows.append({
                "weights_label": w_label, "weights": [wx, wi, wr],
                "delta_pr_vs_xgb_only": float(a["pr_auc"] - xgb_only_pr),
                "delta_roc_vs_xgb_only": float(a["roc_auc"] - xgb_only_roc),
                "beats_or_matches_standalone_xgb": bool(beats_or_matches),
                "metrics": bm,
            })
            print(
                f"  {w_label:9s} | ALL PR={a['pr_auc']:.4f} ({a['pr_auc']-xgb_only_pr:+.4f}) ROC={a['roc_auc']:.4f} LL={a['log_loss']:.5f} p99={a['p99']:.4f} max={a['max']:.4f} | "
                f"PS PR={ps['pr_auc']:.4f} ROC={ps['roc_auc']:.4f} | TF PR={tf['pr_auc']:.4f} ROC={tf['roc_auc']:.4f}",
                flush=True,
            )
        sweeps[sweep_name] = rows

    # Select best weight set on Primary C (using preferred calibrator): highest ALL PR-AUC among configs matching/beating standalone XGB without degrading ROC
    primary_sweep_key = "C_isotonic" if best_unified_cal_name == "isotonic_unified" else "C_platt"
    primary_rows = sweeps[primary_sweep_key]
    eligible = [r for r in primary_rows if r["beats_or_matches_standalone_xgb"]]
    winner_row = max(eligible, key=lambda r: (r["metrics"]["all"]["pr_auc"], r["metrics"]["all"]["roc_auc"]))
    print(f"\nSelected primary blend ({primary_sweep_key}): {winner_row['weights_label']} -> ALL PR={winner_row['metrics']['all']['pr_auc']:.4f}, ROC={winner_row['metrics']['all']['roc_auc']:.4f}", flush=True)

    # Missing-signal handling check
    missing_check = missing_signal_check(tuple(winner_row["weights"]))

    # Save calibration artifacts & report
    winning_cal_payload = {
        "primary_xgb": "C_str_recency_d3_reg",
        "iso_forest": iso22_ver,
        "selected_calibrator": best_unified_cal_name,
        "platt_unified": cal_results["C_str_recency_d3_reg"]["platt_unified"]["params"],
        "platt_domain_specific": cal_results["C_str_recency_d3_reg"]["platt_domain_specific"]["params"],
        "isotonic_n_thresholds": cal_results["C_str_recency_d3_reg"]["isotonic_unified"]["n_thresholds"],
        "iso_calibration": iso22_cal,
        "selected_blend_weights": winner_row["weights"],
        "selected_blend_label": winner_row["weights_label"],
    }
    (OUT_DIR / "winning_calibration.json").write_text(json.dumps(winning_cal_payload, indent=2) + "\n", encoding="utf-8")
    joblib.dump(cal_results["C_str_recency_d3_reg"]["isotonic_unified"]["calibrator"], OUT_DIR / "C_isotonic_calibrator.joblib", compress=3)

    # Strip numpy arrays & sklearn objects before JSON serialization
    cal_report_clean = {}
    for m_key, m_val in cal_results.items():
        cal_report_clean[m_key] = {
            "platt_unified": {"params": m_val["platt_unified"]["params"], "policy": m_val["platt_unified"]["policy"]},
            "isotonic_unified": {"n_thresholds": m_val["isotonic_unified"]["n_thresholds"], "policy": m_val["isotonic_unified"]["policy"]},
            "platt_domain_specific": {"params": m_val["platt_domain_specific"]["params"], "policy": m_val["platt_domain_specific"]["policy"]},
        }

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "test_split_touched": False,
        "xgb_device": device,
        "iso_forest_version": iso22_ver,
        "calibration_comparison_policy": cal_report_clean,
        "preferred_unified_calibrator": best_unified_cal_name,
        "standalone_components_policy": standalone,
        "weight_sweeps_policy": sweeps,
        "selected_configuration": {
            "xgb": "C_str_recency_d3_reg",
            "calibrator": best_unified_cal_name,
            "weights_label": winner_row["weights_label"],
            "weights": winner_row["weights"],
            "policy_metrics": winner_row["metrics"],
        },
        "missing_signal_handling_check": missing_check,
        "seconds": round(time.time() - t0, 1),
    }
    (OUT_DIR / "phase4-calibration-blend-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nPhase 4 DONE in {report['seconds']}s! Saved report & artifacts to: {OUT_DIR}", flush=True)


if __name__ == "__main__":
    main()
