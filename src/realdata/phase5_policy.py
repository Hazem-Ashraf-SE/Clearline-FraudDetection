"""Phase 5 — Decision Policy Optimization (Validation policy Split Only).

Locked predictive model: C_str_recency (d3_reg, 81 trees) + platt_unified + (100/0/0).
Advisory/telemetry Isolation Forest (22f iso_ms4096_mf08) and all hard deterministic
security overrides (takeover_pattern, hold_first_low_value_attempt, api-safeguards-1,
wallet-policy-2 W1-W7) remain 100% intact.

Strictly uses train (for model refit fallback only), cal (Platt fit), and policy (evaluation).
NEVER loads or touches the test split.
Writes all outputs to models/research/phase5-policy-20261215/phase5-policy-report.json.
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.features import FEATURE_ORDER
from src.realdata import phase3_iforest as p3
from src.realdata import phase4_calibration_blend as p4
from src.realdata import train as rt
from src.risk_engine import FALSE_BLOCK_COST, fraud_probability

OUT_DIR = ROOT / "models/research/phase5-policy-20261215"
PHASE4_DIR = ROOT / "models/research/phase4-calibration-blend-20261215"

FPR_BUDGETS = (0.0001, 0.0005, 0.0010, 0.0050, 0.0100)  # 0.01%, 0.05%, 0.10%, 0.50%, 1.00%
PRECISION_KS = (50, 100, 250, 500, 1000, 2500, 5000)


def eval_threshold(y_arr, amt_arr, scores, t):
    flagged = scores >= t
    f = y_arr == 1
    l = y_arr == 0
    tp = int((flagged & f).sum())
    fp = int((flagged & l).sum())
    fn = int((~flagged & f).sum())
    tn = int((~flagged & l).sum())
    n_flag = tp + fp
    precision = float(tp / n_flag) if n_flag > 0 else None
    recall = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
    fpr = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    f1 = float(2 * precision * recall / (precision + recall)) if (precision and (precision + recall) > 0) else 0.0
    fraud_per_1k = float(1000.0 * tp / n_flag) if n_flag > 0 else None
    missed_fraud_amt = float(amt_arr[~flagged & f].sum())
    false_block_amt = float(fp * FALSE_BLOCK_COST)
    expected_loss = float(false_block_amt + missed_fraud_amt)
    return {
        "threshold": round(float(t), 6),
        "flagged": n_flag,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": precision,
        "recall": recall,
        "fpr": fpr,
        "f1": f1,
        "fraud_per_1000_flagged": fraud_per_1k,
        "false_block_cost_usd": round(false_block_amt, 2),
        "missed_fraud_amount": round(missed_fraud_amt, 2),
        "expected_financial_loss": round(expected_loss, 2),
    }


def eval_threshold_by_domain(y_arr, ds_arr, amt_arr, scores, t):
    out = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        out[dom] = eval_threshold(y_arr[m], amt_arr[m], scores[m], t)
    return out


def eval_precision_at_k(y_arr, ds_arr, scores):
    out = {}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        ym, sm = y_arr[m], scores[m]
        order = np.argsort(-sm, kind="mergesort")
        y_sorted = ym[order]
        res = {}
        for k in PRECISION_KS:
            k_eff = min(k, len(y_sorted))
            tp_k = int(y_sorted[:k_eff].sum())
            res[str(k)] = {
                "k": k_eff,
                "tp": tp_k,
                "precision": float(tp_k / k_eff) if k_eff else None,
                "recall": float(tp_k / ym.sum()) if ym.sum() else 0.0,
            }
        out[dom] = res
    return out


def threshold_for_fpr(y_arr, scores, target_fpr):
    legit = np.sort(scores[y_arr == 0])
    idx = min(len(legit) - 1, max(0, int(np.ceil((1.0 - target_fpr) * len(legit))) - 1))
    # Use nextfloat above quantile boundary so empirical FPR <= target_fpr
    return float(np.nextafter(legit[idx], np.float64(1.0)))


def eval_policy_pair(y_arr, ds_arr, amt_arr, scores, flag_t, block_t):
    out = {"flag_threshold": round(float(flag_t), 4), "block_threshold": round(float(block_t), 4), "domains": {}}
    for dom in ("all", "paysim", "tabformer"):
        m = np.ones(len(y_arr), dtype=bool) if dom == "all" else (ds_arr == dom)
        ym, am, sm = y_arr[m], amt_arr[m], scores[m]
        f, l = ym == 1, ym == 0
        blk = sm >= block_t
        hld = (sm >= flag_t) & (sm < block_t)
        stp = sm >= flag_t
        mis = ~stp

        def band(mask):
            tp = int((mask & f).sum())
            fp = int((mask & l).sum())
            n = tp + fp
            return {
                "count": n, "tp": tp, "fp": fp,
                "precision": float(tp / n) if n else None,
                "recall": float(tp / f.sum()) if f.sum() else 0.0,
                "fpr": float(fp / l.sum()) if l.sum() else 0.0,
                "fraud_per_1000": float(1000.0 * tp / n) if n else None,
            }

        block_loss = float(int((blk & l).sum()) * FALSE_BLOCK_COST + am[~blk & f].sum())
        stop_loss = float(int((stp & l).sum()) * FALSE_BLOCK_COST + am[mis & f].sum())
        out["domains"][dom] = {
            "auto_block": band(blk),
            "hold_band": band(hld),
            "total_stopped": band(stp),
            "missed": {"count": int(mis.sum()), "fn": int((mis & f).sum()), "recall_missed": float((mis & f).sum() / f.sum()) if f.sum() else 0.0},
            "expected_loss_block_only": round(block_loss, 2),
            "expected_loss_hold_or_block": round(stop_loss, 2),
        }
    return out


def pick_block_threshold(sweep_rows, min_precision, min_blocks=20):
    """Lowest threshold in sweep meeting min_precision and min_blocks on policy ALL."""
    eligible = [
        r for r in sweep_rows
        if r["all"]["flagged"] >= min_blocks
        and r["all"]["precision"] is not None
        and r["all"]["precision"] >= min_precision
    ]
    if eligible:
        return min(eligible, key=lambda r: r["threshold"])["threshold"]
    # Fallback: highest precision with >= min_blocks
    non_empty = [r for r in sweep_rows if r["all"]["flagged"] >= min_blocks and r["all"]["precision"] is not None]
    return max(non_empty, key=lambda r: r["all"]["precision"])["threshold"] if non_empty else 0.51


def main():
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    device = p3.detect_xgb_device()
    print("=== PHASE 5: DECISION POLICY OPTIMIZATION (VALIDATION policy SPLIT ONLY) ===", flush=True)
    print(f"Locked score: C_str_recency (d3_reg, 81t) + platt_unified + (100/0/0) | device={device}", flush=True)

    data_dir = p3.locate_or_build_features()
    dev = rt.load(data_dir, splits=("train", "validation"))
    parts = rt.development_partitions(dev)
    assert set(dev.split.unique()) == {"train", "validation"}, "Test split must NEVER be loaded in Phase 5!"

    X = dev[FEATURE_ORDER].to_numpy(np.float32)
    y = dev["label"].to_numpy()
    ds = dev["dataset"].to_numpy()
    amt = dev["amount"].to_numpy(np.float64)
    period = dev["period"].to_numpy()
    ev_time = dev["event_time"].to_numpy(np.float64)

    tr, ca, po = parts["train"], parts["calibration"], parts["policy"]
    X_ca, y_ca = X[ca], y[ca]
    X_po, y_po, ds_po, amt_po = X[po], y[po], ds[po], amt[po]

    xgb_C = p4.load_or_fit_xgb("C_str_recency_d3_reg", X, y, ds, period, ev_time, tr, device)

    # Load Platt params from Phase 4 if present, else fit identically on cal
    p4_cal_path = PHASE4_DIR / "winning_calibration.json"
    if p4_cal_path.is_file():
        platt = json.loads(p4_cal_path.read_text(encoding="utf-8"))["platt_unified"]
        print(f"Loaded platt_unified from {p4_cal_path}: {platt}", flush=True)
    else:
        m_ca = xgb_C.predict(X_ca, output_margin=True).astype(np.float64)
        lr = LogisticRegression().fit(m_ca.reshape(-1, 1), y_ca)
        platt = {"slope": float(lr.coef_[0, 0]), "intercept": float(lr.intercept_[0])}
        print(f"Fitted platt_unified on cal: {platt}", flush=True)

    m_po = xgb_C.predict(X_po, output_margin=True).astype(np.float64)
    scores_po = fraud_probability(m_po, platt)

    print(
        f"Policy split: rows={len(y_po):,d} fraud={int(y_po.sum()):,d} | "
        f"PR-AUC={average_precision_score(y_po, scores_po):.4f} ROC-AUC={roc_auc_score(y_po, scores_po):.4f}",
        flush=True,
    )

    # 1. Fine-grained threshold sweep: 0.01..0.50 (step 0.01), 0.51, 0.55..0.95 (step 0.05)
    grid = sorted({round(0.01 * i, 2) for i in range(1, 51)} | {0.51} | {round(0.55 + 0.05 * i, 2) for i in range(9)})
    sweep = []
    for t in grid:
        res = eval_threshold_by_domain(y_po, ds_po, amt_po, scores_po, t)
        sweep.append({"threshold": t, **res})

    # Print key checkpoints from the fine-grained sweep
    print("\n=== 1. FINE-GRAINED THRESHOLD SWEEP (KEY CHECKPOINTS ON POLICY ALL) ===", flush=True)
    print(f"{'Thresh':>6s} | {'Flagged':>7s} {'TP':>5s} {'FP':>6s} | {'Prec':>7s} {'Recall':>7s} {'FPR':>8s} {'F1':>6s} | {'Frd/1k':>6s} | {'ExpLoss($)':>13s} | {'PS Rec/Pr':>13s} | {'TF Rec/Pr':>13s}", flush=True)
    key_t = {0.01, 0.02, 0.03, 0.05, 0.08, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.51, 0.60, 0.70, 0.80, 0.90}
    for r in sweep:
        if r["threshold"] not in key_t:
            continue
        a, ps, tf = r["all"], r["paysim"], r["tabformer"]
        pr_s = f"{a['precision']*100:6.2f}%" if a["precision"] is not None else "    N/A"
        f1k = f"{a['fraud_per_1000_flagged']:6.1f}" if a["fraud_per_1000_flagged"] is not None else "   N/A"
        ps_pr = f"{ps['precision']*100:4.1f}%" if ps["precision"] is not None else "  N/A"
        tf_pr = f"{tf['precision']*100:4.1f}%" if tf["precision"] is not None else "  N/A"
        print(
            f"{r['threshold']:6.2f} | {a['flagged']:7,d} {a['tp']:5,d} {a['fp']:6,d} | "
            f"{pr_s} {a['recall']*100:6.2f}% {a['fpr']*100:7.4f}% {a['f1']:6.3f} | "
            f"{f1k} | {a['expected_financial_loss']:13,.0f} | "
            f"{ps['recall']*100:5.1f}%/{ps_pr} | {tf['recall']*100:5.1f}%/{tf_pr}",
            flush=True,
        )

    # 2. Fixed-FPR operating points (0.01%, 0.05%, 0.10%, 0.50%, 1.00%)
    print("\n=== 2. FIXED-FPR OPERATING POINTS ON POLICY ===", flush=True)
    fixed_fpr = {}
    for target_fpr in FPR_BUDGETS:
        t_fpr = threshold_for_fpr(y_po, scores_po, target_fpr)
        res = eval_threshold_by_domain(y_po, ds_po, amt_po, scores_po, t_fpr)
        label = f"{target_fpr*100:.2f}%"
        fixed_fpr[label] = {"target_fpr": target_fpr, "threshold": t_fpr, **res}
        a, ps, tf = res["all"], res["paysim"], res["tabformer"]
        pr_s = f"{a['precision']*100:6.2f}%" if a["precision"] is not None else "    N/A"
        f1k = f"{a['fraud_per_1000_flagged']:6.1f}" if a["fraud_per_1000_flagged"] is not None else "   N/A"
        print(
            f"  FPR<={label:5s} (t={t_fpr:.5f}) | Flagged={a['flagged']:6,d} TP={a['tp']:4,d} FP={a['fp']:5,d} | "
            f"Prec={pr_s} Rec={a['recall']*100:6.2f}% F1={a['f1']:.3f} Frd/1k={f1k} | "
            f"PS Rec={ps['recall']*100:5.1f}% TF Rec={tf['recall']*100:5.1f}%",
            flush=True,
        )

    # 3. Precision@K
    prec_at_k = eval_precision_at_k(y_po, ds_po, scores_po)
    print("\n=== 3. PRECISION@K ON POLICY ===", flush=True)
    for k in PRECISION_KS:
        ka = prec_at_k["all"][str(k)]
        kp = prec_at_k["paysim"][str(k)]
        kt = prec_at_k["tabformer"][str(k)]
        print(
            f"  K={k:4d} | ALL P@K={ka['precision']*100:6.2f}% (Rec {ka['recall']*100:5.2f}%) | "
            f"PS P@K={kp['precision']*100:6.2f}% (Rec {kp['recall']*100:5.2f}%) | "
            f"TF P@K={kt['precision']*100:6.2f}% (Rec {kt['recall']*100:5.2f}%)",
            flush=True,
        )

    # 4. Compare Legacy (0.45 / 0.51) vs 3 Recommended Operating-Point Pairs (Conservative / Balanced / High-Recall)
    blk_conservative = pick_block_threshold(sweep, min_precision=0.85, min_blocks=20)
    blk_balanced = pick_block_threshold(sweep, min_precision=0.80, min_blocks=20)
    blk_high_recall = pick_block_threshold(sweep, min_precision=0.75, min_blocks=20)

    # Select FLAG thresholds from fixed-FPR budgets (rounded cleanly to 4 decimals, strictly < BLOCK)
    flg_conservative = min(round(fixed_fpr["0.05%"]["threshold"], 4), round(blk_conservative - 0.01, 4))
    flg_balanced = min(round(fixed_fpr["0.10%"]["threshold"], 4), round(blk_balanced - 0.01, 4))
    flg_high_recall = min(round(fixed_fpr["0.50%"]["threshold"], 4), round(blk_high_recall - 0.01, 4))

    policy_comparison = {
        "legacy_0.45_0.51": eval_policy_pair(y_po, ds_po, amt_po, scores_po, 0.45, 0.51),
        "conservative": eval_policy_pair(y_po, ds_po, amt_po, scores_po, flg_conservative, blk_conservative),
        "balanced": eval_policy_pair(y_po, ds_po, amt_po, scores_po, flg_balanced, blk_balanced),
        "high_recall": eval_policy_pair(y_po, ds_po, amt_po, scores_po, flg_high_recall, blk_high_recall),
    }

    print("\n=== 4. LEGACY vs 3 RECOMMENDED (FLAG / BLOCK) POLICY PAIRS ON POLICY ===", flush=True)
    for pname, pval in policy_comparison.items():
        d_all = pval["domains"]["all"]
        d_ps = pval["domains"]["paysim"]
        d_tf = pval["domains"]["tabformer"]
        ab, hb, st = d_all["auto_block"], d_all["hold_band"], d_all["total_stopped"]
        ab_pr = f"{ab['precision']*100:5.1f}%" if ab["precision"] is not None else "  N/A"
        hb_pr = f"{hb['precision']*100:5.1f}%" if hb["precision"] is not None else "  N/A"
        st_pr = f"{st['precision']*100:5.1f}%" if st["precision"] is not None else "  N/A"
        print(
            f"\n  [{pname.upper()}] FLAG>={pval['flag_threshold']:.4f} | BLOCK>={pval['block_threshold']:.4f}\n"
            f"    ALL Block : count={ab['count']:5,d} TP={ab['tp']:4,d} FP={ab['fp']:4,d} Rec={ab['recall']*100:5.2f}% Prec={ab_pr} FPR={ab['fpr']*100:.4f}%\n"
            f"    ALL Hold  : count={hb['count']:5,d} TP={hb['tp']:4,d} FP={hb['fp']:4,d} Rec={hb['recall']*100:5.2f}% Prec={hb_pr} FPR={hb['fpr']*100:.4f}%\n"
            f"    ALL Total : count={st['count']:5,d} TP={st['tp']:4,d} FP={st['fp']:4,d} Rec={st['recall']*100:5.2f}% Prec={st_pr} FPR={st['fpr']*100:.4f}% | Loss(stop)=${d_all['expected_loss_hold_or_block']:,.0f}\n"
            f"    PaySim    : Block Rec={d_ps['auto_block']['recall']*100:5.2f}% | Total Stopped Rec={d_ps['total_stopped']['recall']*100:5.2f}% (FP={d_ps['total_stopped']['fp']})\n"
            f"    TabFormer : Block Rec={d_tf['auto_block']['recall']*100:5.2f}% | Total Stopped Rec={d_tf['total_stopped']['recall']*100:5.2f}% (FP={d_tf['total_stopped']['fp']})",
            flush=True,
        )

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "test_split_touched": False,
        "locked_configuration": {
            "xgb": "C_str_recency_d3_reg (81 trees)",
            "calibrator": "platt_unified",
            "platt_params": platt,
            "blend_weights": [1.0, 0.0, 0.0],
            "advisory_iso_forest": "22f iso_ms4096_mf08 (n=100, telemetry only)",
            "hard_overrides_preserved": ["takeover_pattern", "hold_first_low_value_attempt", "api-safeguards-1", "wallet-policy-2 (W1-W7)"],
        },
        "policy_split_summary": {
            "rows": int(len(y_po)), "fraud": int(y_po.sum()),
            "pr_auc": float(average_precision_score(y_po, scores_po)),
            "roc_auc": float(roc_auc_score(y_po, scores_po)),
            "false_block_cost_usd": FALSE_BLOCK_COST,
            "currency_note": "PaySim uses simulated mobile-money units; TabFormer uses USD. Combined expected_financial_loss sums both directly and per-domain losses are reported separately.",
        },
        "threshold_sweep": sweep,
        "fixed_fpr_operating_points": fixed_fpr,
        "precision_at_k": prec_at_k,
        "policy_comparison": policy_comparison,
        "seconds": round(time.time() - t0, 1),
    }
    out_file = OUT_DIR / "phase5-policy-report.json"
    out_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nPhase 5 DONE in {report['seconds']}s! Saved full report to: {out_file}", flush=True)


if __name__ == "__main__":
    main()
