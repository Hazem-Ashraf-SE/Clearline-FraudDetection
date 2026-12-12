"""Phase 17 failure-mode separability on DEVELOPMENT seeds only (simulation evidence).

  python -m src.phase17.failure_modes --out models/research/phase17-20261121/failure-modes.json

For each Phase 16 failure, the fraud scenario is paired with its closest genuine look-alikes and a
small, heavily regularized classifier is cross-validated by seed on each visibility level:
  production_22    the 22 features the wallet already computes
  single_wallet    BEHAVIORAL + RELATIONSHIP (one wallet's own data)
  plus_network     + NETWORK (processor-wide view of the recipient)
Pairwise ROC-AUC near 0.5 means observationally indistinguishable at that visibility. The largest
standardized mean differences show which visible signals separate the pair.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score
import xgboost as xgb

from src.phase17 import features as F
from src.phase17 import study

PAIRS = {
    "moderate_app_scam": (["F_app_scam_moderate"], ["L_new_seller", "L_seller_repeat_buyer", "L_gift_new_recipient", "routine_new_recipient"]),
    "seasoned_mule_takeover": (["F_seasoned_mule"], ["L_new_phone", "L_password_reset", "routine_new_recipient", "L_gift_new_recipient"]),
    "familiar_device_hijack": (["F_session_hijack"], ["L_large_known_recipient", "L_new_seller", "L_gift_new_recipient"]),
    "large_known_vs_large_fraud": (["F_app_scam", "F_ato_failed_logins", "F_reset_takeover", "F_session_hijack"], ["L_large_known_recipient"]),
    "new_seller_vs_mule": (["F_app_scam", "F_app_scam_moderate", "F_seasoned_mule", "F_session_hijack"], ["L_new_seller", "L_seller_repeat_buyer"]),
    # strict look-alike pairs (added after v1 showed easy comparison rows inflating AUC)
    "STRICT_moderate_scam_vs_new_seller": (["F_app_scam_moderate"], ["L_new_seller", "L_seller_repeat_buyer"]),
    "STRICT_seasoned_mule_vs_reset_new_recipient": (["F_seasoned_mule"], ["L_password_reset", "L_new_phone"]),
}
PARAMS = dict(n_estimators=80, max_depth=2, learning_rate=.1, min_child_weight=2, reg_lambda=10.0, subsample=.9,
              tree_method="hist", n_jobs=4, random_state=1717)


def separability(frame, cols):
    scores = np.full(len(frame), np.nan)
    seeds = frame["seed"].to_numpy()
    for s in np.unique(seeds):
        train, test = seeds != s, seeds == s
        if frame["label"][train].nunique() < 2:
            continue
        model = xgb.XGBClassifier(**PARAMS).fit(frame[cols][train].to_numpy(float), frame["label"][train])
        scores[test] = model.predict_proba(frame[cols][test].to_numpy(float))[:, 1]
    ok = ~np.isnan(scores)
    return float(roc_auc_score(frame["label"][ok], scores[ok])) if frame["label"][ok].nunique() == 2 else None


def differences(frame, cols, top=6):
    fraud, legit = frame[frame.label == 1], frame[frame.label == 0]
    out = {}
    for c in cols:
        a, b = fraud[c].astype(float), legit[c].astype(float)
        missing_gap = abs(a.isna().mean() - b.isna().mean())
        spread = np.nanstd(np.concatenate([a.dropna(), b.dropna()])) or 1.0
        gap = abs(a.mean() - b.mean()) / spread if a.notna().any() and b.notna().any() else 0.0
        out[c] = {"std_mean_difference": float(gap), "missing_rate_fraud": float(a.isna().mean()), "missing_rate_legit": float(b.isna().mean()),
                  "fraud_median": None if a.dropna().empty else float(a.median()), "legit_median": None if b.dropna().empty else float(b.median()),
                  "score": float(max(gap, missing_gap))}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["score"])[:top])


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    dev = study.load(study.DEV_SEEDS)
    levels = {"production_22": study.PROD, "single_wallet": F.BEHAVIORAL + F.RELATIONSHIP,
              "plus_network": F.BEHAVIORAL + F.RELATIONSHIP + F.NETWORK + F.TEMPORAL}
    result = {"evidence": "SIMULATION ONLY; development seeds 1701-1704; pairwise cross-validated by seed", "pairs": {}}
    for name, (fraud, legit) in PAIRS.items():
        frame = dev[dev.scenario.isin(fraud + legit)].copy()
        frame["label"] = frame.scenario.isin(fraud).astype(int)
        entry = {"fraud": fraud, "legit": legit, "n_fraud": int(frame.label.sum()), "n_legit": int((frame.label == 0).sum()),
                 "auc": {level: separability(frame, cols) for level, cols in levels.items()},
                 "top_differences": differences(frame, levels["plus_network"])}
        result["pairs"][name] = entry
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=1)
    for name, e in result["pairs"].items():
        print(f"{name:28s} n={e['n_fraud']}/{e['n_legit']} AUC " + " ".join(f"{k}={v:.3f}" for k, v in e["auc"].items() if v is not None)
              + " | top: " + ", ".join(list(e["top_differences"])[:4]))


if __name__ == "__main__":
    main()
