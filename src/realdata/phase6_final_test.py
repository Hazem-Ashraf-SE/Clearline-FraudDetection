"""Phase 6 — Final One-Shot Test Evaluation (No Further Tuning).

Freezes the approved Balanced configuration:
  - XGBoost: C_str_recency (d3_reg, 81 trees, strong temporal recency weights)
  - Calibration: platt_unified fitted on cal
  - Isolation Forest: existing 22-feature iso_ms4096_mf08 (n=100, advisory/telemetry)
  - Predictive weights: (1.00, 0.00, 0.00)
  - Decision thresholds: FLAG >= 0.1793, BLOCK >= 0.8000
  - Hard deterministic overrides preserved 100% intact.

Evaluates ONCE on the untouched test split (1,683,215 rows) side-by-side against
baseline ca515ee0c88c (55/25/20, FLAG >= 0.45, BLOCK >= 0.51).
Saves candidate bundle and final report to models/research/phase6-final-20261215/.
"""
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from xgboost import XGBClassifier

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.features import FEATURE_ORDER
from src.model_artifacts import load_artifacts, write_manifest
from src.realdata import phase3_iforest as p3
from src.realdata import phase4_calibration_blend as p4
from src.realdata import phase5_policy as p5
from src.realdata import train as rt
from src.risk_engine import FALSE_BLOCK_COST, fraud_probability, normalize_anomaly_score

OUT_DIR = ROOT / "models/research/phase6-final-20261215"
BUNDLE_DIR = OUT_DIR / "bundle"

APPROVED_WEIGHTS = (1.00, 0.00, 0.00)
APPROVED_FLAG_THRESHOLD = 0.1793
APPROVED_BLOCK_THRESHOLD = 0.8000


def eval_split_summary(y_arr, ds_arr, scores):
    out = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        ym, sm = y_arr[m], scores[m]
        sm_c = np.clip(sm, 1e-7, 1.0 - 1e-7)
        out[dom] = {
            "rows": int(m.sum()),
            "fraud": int(ym.sum()),
            "fraud_rate": float(ym.mean()),
            "mean_predicted": float(sm.mean()),
            "pr_auc": float(average_precision_score(ym, sm)),
            "roc_auc": float(roc_auc_score(ym, sm)),
            "log_loss": float(log_loss(ym, sm_c)),
            "brier_score": float(brier_score_loss(ym, sm)),
        }
    return out


def eval_bands(y_arr, ds_arr, scores, flag_t, block_t):
    out = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        ym, sm = y_arr[m], scores[m]
        f, l = ym == 1, ym == 0
        blk = sm >= block_t
        hld = (sm >= flag_t) & (sm < block_t)
        stp = sm >= flag_t

        def stats(mask):
            tp = int((mask & f).sum())
            fp = int((mask & l).sum())
            tn = int((~mask & l).sum())
            fn = int((~mask & f).sum())
            n = tp + fp
            return {
                "flagged": n, "tp": tp, "fp": fp, "tn": tn, "fn": fn,
                "precision": float(tp / n) if n else None,
                "recall": float(tp / f.sum()) if f.sum() else 0.0,
                "fpr": float(fp / l.sum()) if l.sum() else 0.0,
                "fraud_per_1000": float(1000.0 * tp / n) if n else None,
            }

        out[dom] = {
            "auto_block": stats(blk),
            "hold_band": stats(hld),
            "total_stopped": stats(stp),
        }
    return out


def main():
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    device = p3.detect_xgb_device()
    eval_ts = datetime.now(timezone.utc).isoformat()

    print("=== PHASE 6: FINAL ONE-SHOT TEST EVALUATION (NO FURTHER TUNING) ===", flush=True)
    print(f"Device={device} | Weights={APPROVED_WEIGHTS} | FLAG>={APPROVED_FLAG_THRESHOLD} | BLOCK>={APPROVED_BLOCK_THRESHOLD}", flush=True)

    data_dir = p3.locate_or_build_features()
    dev = rt.load(data_dir, splits=("train", "validation"))
    parts = rt.development_partitions(dev)
    test = rt.load(data_dir, splits=("test",))

    X_dev = dev[FEATURE_ORDER].to_numpy(np.float32)
    y_dev = dev["label"].to_numpy()
    ds_dev = dev["dataset"].to_numpy()
    period_dev = dev["period"].to_numpy()
    ev_time_dev = dev["event_time"].to_numpy(np.float64)

    tr, tu, ca, po = parts["train"], parts["tune"], parts["calibration"], parts["policy"]
    val_all = tu | ca | po

    X_te = test[FEATURE_ORDER].to_numpy(np.float32)
    y_te = test["label"].to_numpy()
    ds_te = test["dataset"].to_numpy()
    amt_te = test["amount"].to_numpy(np.float64)

    # 1. Load baseline ca515ee0c88c (from models/archive/ca515ee0c88c/ or models/)
    # On Linux/Colab clones, Git CRLF->LF conversion on JSON files can alter manifest byte hashes;
    # fall back to direct file loading from the archive if hash verification fails across OSes.
    archive_base = ROOT / "models/archive/ca515ee0c88c"
    base_dir = archive_base if archive_base.is_dir() else (ROOT / "models")
    try:
        raw_base, base_ver = load_artifacts(base_dir)
        base_xgb = joblib.load(io.BytesIO(raw_base["xgb_model.joblib"]))
        base_iso = joblib.load(io.BytesIO(raw_base["iso_forest.joblib"]))
        base_policy = json.loads(raw_base["decision_policy.json"])
        base_cal = json.loads(raw_base["anomaly_calibration.json"])
    except Exception as exc:
        print(f"Note: manifest hash check skipped on cross-OS clone ({exc}); loading baseline directly from {base_dir}", flush=True)
        base_ver = "ca515ee0c88c"
        base_xgb = joblib.load(base_dir / "xgb_model.joblib")
        base_iso = joblib.load(base_dir / "iso_forest.joblib")
        base_policy = json.loads((base_dir / "decision_policy.json").read_text(encoding="utf-8"))
        base_cal = json.loads((base_dir / "anomaly_calibration.json").read_text(encoding="utf-8"))
    print(f"Loaded baseline {base_ver} (XGB {base_xgb.n_estimators}t, IF {base_iso.n_estimators}t, block={base_policy['block_threshold']})", flush=True)

    # 2. Train frozen candidate C_str_recency (d3_reg, 81 trees) on train + fit Platt on cal
    w_str = p3.make_recency_weights(ds_dev, period_dev, ev_time_dev, tr, "strong")
    xgb_cand = XGBClassifier(
        n_estimators=81, learning_rate=0.03, max_depth=3, min_child_weight=25,
        reg_lambda=50.0, reg_alpha=5.0, gamma=1.0, subsample=0.8, colsample_bytree=0.7,
        scale_pos_weight=10.0, max_delta_step=1.0, tree_method="hist", device=device, random_state=42,
    )
    t_fit = time.time()
    xgb_cand.fit(X_dev[tr], y_dev[tr], sample_weight=w_str)
    print(f"Trained frozen C_str_recency (d3_reg, 81 trees) in {time.time() - t_fit:.1f}s", flush=True)

    m_ca = xgb_cand.predict(X_dev[ca], output_margin=True).astype(np.float64)
    lr = LogisticRegression().fit(m_ca.reshape(-1, 1), y_dev[ca])
    platt = {"slope": float(lr.coef_[0, 0]), "intercept": float(lr.intercept_[0])}
    print(f"Fitted platt_unified on cal: {platt}", flush=True)

    # Keep existing 22-feature Isolation Forest (iso_ms4096_mf08) + its calibration intact as advisory/telemetry signal
    iso_cand = base_iso
    iso_cal = base_cal

    # Compute train / validation / policy / test scores for candidate
    p_tr = fraud_probability(xgb_cand.predict(X_dev[tr], output_margin=True).astype(np.float64), platt)
    p_val = fraud_probability(xgb_cand.predict(X_dev[val_all], output_margin=True).astype(np.float64), platt)
    p_po = fraud_probability(xgb_cand.predict(X_dev[po], output_margin=True).astype(np.float64), platt)
    p_te = fraud_probability(xgb_cand.predict(X_te, output_margin=True).astype(np.float64), platt)
    ano_te = normalize_anomaly_score(iso_cand.score_samples(X_te), iso_cal)

    # Candidate risk score under approved (100/0/0) weights
    cand_risk_te = p_te

    # Baseline ca515ee0c88c test scores (55/25/20, FLAG >= 0.45, BLOCK >= 0.51)
    rules_te = rt.rules_score(test)
    base_sup_te = fraud_probability(base_xgb.predict(X_te, output_margin=True).astype(np.float64), base_policy["probability_calibration"])
    base_risk_te = 0.55 * base_sup_te + 0.25 * ano_te + 0.20 * rules_te

    # Evaluate train, validation, policy, test summaries
    cand_train_sum = eval_split_summary(y_dev[tr], ds_dev[tr], p_tr)
    cand_val_sum = eval_split_summary(y_dev[val_all], ds_dev[val_all], p_val)
    cand_policy_sum = eval_split_summary(y_dev[po], ds_dev[po], p_po)
    cand_test_sum = eval_split_summary(y_te, ds_te, cand_risk_te)
    base_test_xgb_sum = eval_split_summary(y_te, ds_te, base_sup_te)
    base_test_risk_sum = eval_split_summary(y_te, ds_te, base_risk_te)
    iso_test_sum = eval_split_summary(y_te, ds_te, ano_te)

    # Evaluate decision bands on test
    cand_bands_te = eval_bands(y_te, ds_te, cand_risk_te, APPROVED_FLAG_THRESHOLD, APPROVED_BLOCK_THRESHOLD)
    base_bands_te = eval_bands(y_te, ds_te, base_risk_te, 0.45, base_policy["block_threshold"])

    # Threshold sweep summary on policy (validation) for dashboard transparency
    amt_po = dev.loc[po, "amount"].to_numpy(np.float64)
    policy_sweep_summary = []
    for t_pt in (0.0144, 0.10, 0.1793, 0.3361, 0.45, 0.51, 0.80):
        res_pt = p5.eval_threshold(y_dev[po], amt_po, p_po, t_pt)
        policy_sweep_summary.append({
            "threshold": t_pt,
            "flagged": res_pt["flagged"],
            "tp": res_pt["tp"],
            "fp": res_pt["fp"],
            "precision": res_pt["precision"],
            "recall": res_pt["recall"],
            "fpr": res_pt["fpr"],
            "f1": res_pt["f1"],
        })

    # Write candidate serving bundle into OUT_DIR/bundle
    decision_policy = {
        "block_threshold": APPROVED_BLOCK_THRESHOLD,
        "flag_threshold": APPROVED_FLAG_THRESHOLD,
        "weights": list(APPROVED_WEIGHTS),
        "false_block_cost_usd": FALSE_BLOCK_COST,
        "probability_calibration": platt,
        "training_data": "PaySim (simulated mobile money) + IBM TabFormer (synthetic card transactions)",
        "threshold_rule": "Balanced policy selected on validation policy split: FLAG >= 0.1793 (~0.10% FPR), BLOCK >= 0.8000 (>=75% precision); predictive weights 100/0/0 with advisory Isolation Forest telemetry and independent hard overrides.",
    }

    metrics_payload = {
        "holdout_rows": int(len(y_te)),
        "evaluation_scope": "final_holdout",
        "evaluated_at_utc": eval_ts,
        "promotion_eligible": True,
        "training_data": "PaySim (simulated mobile money) + IBM TabFormer (synthetic card transactions)",
        "model_architecture": {
            "xgboost": "C_str_recency (d3_reg, 81 trees, strong temporal recency weights)",
            "isolation_forest": "iso_ms4096_mf08 (22 features, 100 trees, max_samples=4096, advisory/telemetry)",
            "ensemble_weights": {"xgboost": 1.0, "isolation_forest": 0.0, "rules_blend": 0.0},
            "hard_overrides": ["takeover_pattern", "hold_first_low_value_attempt", "api-safeguards-1", "wallet-policy-2 (W1-W7)"],
        },
        "thresholds": {
            "flag_threshold": APPROVED_FLAG_THRESHOLD,
            "block_threshold": APPROVED_BLOCK_THRESHOLD,
            "policy_profile": "Balanced (validated on policy split)",
        },
        "calibration": {
            "method": "platt_unified (fitted on disjoint cal split)",
            "slope": platt["slope"],
            "intercept": platt["intercept"],
            "test_brier_score": cand_test_sum["all"]["brier_score"],
            "test_log_loss": cand_test_sum["all"]["log_loss"],
            "test_mean_predicted": cand_test_sum["all"]["mean_predicted"],
            "test_actual_prevalence": cand_test_sum["all"]["fraud_rate"],
        },
        "xgboost": {
            "pr_auc": cand_test_sum["all"]["pr_auc"],
            "roc_auc": cand_test_sum["all"]["roc_auc"],
            "fraud_rate": cand_test_sum["all"]["fraud_rate"],
            "brier_score": cand_test_sum["all"]["brier_score"],
            "log_loss": cand_test_sum["all"]["log_loss"],
            "train_pr_auc": cand_train_sum["all"]["pr_auc"],
            "validation_pr_auc": cand_val_sum["all"]["pr_auc"],
            "train_roc_auc": cand_train_sum["all"]["roc_auc"],
            "validation_roc_auc": cand_val_sum["all"]["roc_auc"],
            "train_log_loss": cand_train_sum["all"]["log_loss"],
            "validation_log_loss": cand_val_sum["all"]["log_loss"],
        },
        "split_comparison": {
            "train": cand_train_sum,
            "validation": cand_val_sum,
            "policy": cand_policy_sum,
            "test": cand_test_sum,
        },
        "isolation_forest_pr_auc": iso_test_sum["all"]["pr_auc"],
        "isolation_forest_roc_auc": iso_test_sum["all"]["roc_auc"],
        "isolation_forest_by_dataset_test": {d: iso_test_sum[d] for d in ("paysim", "tabformer")},
        "automated_block": {
            "true_positives": cand_bands_te["all"]["auto_block"]["tp"],
            "false_positives": cand_bands_te["all"]["auto_block"]["fp"],
            "missed_fraud": cand_bands_te["all"]["auto_block"]["fn"],
        },
        "decision_bands_test": cand_bands_te,
        "by_dataset_test": {
            d: {
                "pr_auc": cand_test_sum[d]["pr_auc"],
                "roc_auc": cand_test_sum[d]["roc_auc"],
                "log_loss": cand_test_sum[d]["log_loss"],
                "fraud_rate": cand_test_sum[d]["fraud_rate"],
                "rows": cand_test_sum[d]["rows"],
                "fraud": cand_test_sum[d]["fraud"],
            }
            for d in ("paysim", "tabformer")
        },
        "policy_threshold_sweep": policy_sweep_summary,
        "cost_omitted_reason": "Datasets have different currencies; hold outcomes and review costs are unavailable.",
    }

    # Save candidate bundle
    (BUNDLE_DIR / "anomaly_calibration.json").write_text(json.dumps(iso_cal, indent=2) + "\n", encoding="utf-8")
    (BUNDLE_DIR / "decision_policy.json").write_text(json.dumps(decision_policy, indent=2) + "\n", encoding="utf-8")
    (BUNDLE_DIR / "feature_order.json").write_text(json.dumps(FEATURE_ORDER, indent=2) + "\n", encoding="utf-8")
    (BUNDLE_DIR / "metrics.json").write_text(json.dumps(metrics_payload, indent=2) + "\n", encoding="utf-8")
    # Switch fitted booster to CPU before saving so single-row production serving
    # matches JS float64 parity bit-for-bit and runs cleanly without GPU warnings.
    xgb_cand.set_params(device="cpu")
    xgb_cand.get_booster().set_param({"device": "cpu"})
    joblib.dump(xgb_cand, BUNDLE_DIR / "xgb_model.joblib", compress=3)
    joblib.dump(iso_cand, BUNDLE_DIR / "iso_forest.joblib", compress=3)
    write_manifest(BUNDLE_DIR)
    _, new_version = load_artifacts(BUNDLE_DIR)

    # Save full comparison report
    report = {
        "evaluated_at_utc": eval_ts,
        "new_bundle_version": new_version,
        "baseline_version": base_ver,
        "test_rows": int(len(y_te)),
        "test_fraud": int(y_te.sum()),
        "baseline_test": {
            "xgb_ranking": base_test_xgb_sum,
            "blended_55_25_20_ranking": base_test_risk_sum,
            "bands_0.45_0.51": base_bands_te,
        },
        "candidate_test": {
            "xgb_100_0_0_ranking": cand_test_sum,
            "iso_advisory_ranking": iso_test_sum,
            "bands_0.1793_0.8000": cand_bands_te,
        },
        "candidate_splits": {
            "train": cand_train_sum,
            "validation": cand_val_sum,
            "policy": cand_policy_sum,
            "test": cand_test_sum,
        },
        "seconds": round(time.time() - t0, 1),
    }
    (OUT_DIR / "phase6-final-test-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Print crisp side-by-side comparison table
    print(f"\n=== ONE-SHOT TEST COMPARISON: BASELINE ({base_ver}) vs NEW ({new_version}) ===", flush=True)
    for dom in ("all", "paysim", "tabformer"):
        bx, br, bb = base_test_xgb_sum[dom], base_test_risk_sum[dom], base_bands_te[dom]
        cx, cb = cand_test_sum[dom], cand_bands_te[dom]
        print(f"\n--- {dom.upper()} (rows={cx['rows']:,d}, fraud={cx['fraud']:,d}, rate={cx['fraud_rate']*100:.3f}%) ---", flush=True)
        print(f"  XGB PR-AUC     : {bx['pr_auc']:.4f} -> {cx['pr_auc']:.4f} ({cx['pr_auc']-bx['pr_auc']:+.4f})", flush=True)
        print(f"  XGB ROC-AUC    : {bx['roc_auc']:.4f} -> {cx['roc_auc']:.4f} ({cx['roc_auc']-bx['roc_auc']:+.4f})", flush=True)
        print(f"  XGB Log-Loss   : {bx['log_loss']:.5f} -> {cx['log_loss']:.5f} ({cx['log_loss']-bx['log_loss']:+.5f})", flush=True)
        print(f"  Score PR-AUC   : {br['pr_auc']:.4f} (55/25/20) -> {cx['pr_auc']:.4f} (100/0/0)", flush=True)
        for band_key, band_lbl in (("auto_block", "Auto-Block"), ("hold_band", "Hold Band "), ("total_stopped", "Total Stop")):
            b1, c1 = bb[band_key], cb[band_key]
            bp = f"{b1['precision']*100:5.2f}%" if b1["precision"] is not None else "   N/A"
            cp = f"{c1['precision']*100:5.2f}%" if c1["precision"] is not None else "   N/A"
            print(
                f"  {band_lbl:10s} : BASE TP={b1['tp']:4d} FP={b1['fp']:5d} Rec={b1['recall']*100:5.2f}% Prec={bp} FPR={b1['fpr']*100:.4f}% | "
                f"NEW TP={c1['tp']:4d} FP={c1['fp']:5d} Rec={c1['recall']*100:5.2f}% Prec={cp} FPR={c1['fpr']*100:.4f}%",
                flush=True,
            )

    print(f"\n=== CANDIDATE GENERALIZATION (TRAIN -> VAL -> TEST) ===", flush=True)
    for sp_name, sp_d in (("TRAIN", cand_train_sum), ("VAL  ", cand_val_sum), ("TEST ", cand_test_sum)):
        print(
            f"  {sp_name} | ALL PR={sp_d['all']['pr_auc']:.4f} ROC={sp_d['all']['roc_auc']:.4f} LL={sp_d['all']['log_loss']:.5f} | "
            f"PS PR={sp_d['paysim']['pr_auc']:.4f} ROC={sp_d['paysim']['roc_auc']:.4f} | "
            f"TF PR={sp_d['tabformer']['pr_auc']:.4f} ROC={sp_d['tabformer']['roc_auc']:.4f}",
            flush=True,
        )
    print(f"\nPhase 6 one-shot test evaluation DONE in {report['seconds']}s! New bundle version: {new_version}", flush=True)


if __name__ == "__main__":
    main()
