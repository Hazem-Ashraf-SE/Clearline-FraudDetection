"""Phase 14 fair benchmark: pretrained SENTINEL vs repository-standard XGBoost on identical ULB periods.

  python -m src.phase14.benchmark protocol --output models/research/phase14-20261121
  python -m src.phase14.benchmark evaluate --output models/research/phase14-20261121

RETROSPECTIVE, EXTERNAL-DATASET EVIDENCE ONLY. ULB was inspected in Phase 13, and SENTINEL's
authors reported on the same test period. Nothing here concerns wallet transfers: neither model
can score them (V1-V28 cannot be produced by the wallet).

Protocol (written and hashed by `protocol` before any test label is read):
* Data: local ULB `creditcard.csv` whose SHA-256 equals the publisher's training data hash.
* Split: stable sort by Time; SENTINEL's own time-ordered rows: train [0, 170884),
  validation [170884, 227845), test [227845, 284807). SENTINEL never trained on validation/test.
* Systems: A = SENTINEL as published (no refit). B = repository-standard XGBoost retrained on
  the train rows with SENTINEL's 31 features. C = the same model on the raw 30 columns.
  B and C: fixed hyperparameters, scale_pos_weight = negatives / positives, Platt calibration on
  validation margins, threshold minimising 111.58 * FN + 5 * FP on validation (SENTINEL's costs).
* Test, once: PR-AUC, ROC-AUC, Brier, ECE, precision/recall/FPR/cost at the validation
  threshold, recall at SENTINEL's test FPR (disruption-matched), amount-band segments, and a
  paired bootstrap (1,000 draws) of AP and recall differences.
* Operations: cold load, single-row and batch latency (CPU), batch latency on CUDA if present.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import time

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
import xgboost as xgb

from src.fraud_detection.adapters.sentinel import RAW_INPUTS, SentinelAdapter

ROOT = Path(__file__).resolve().parents[2]
ULB = ROOT / "data/external/phase13-20261121/raw/ulb/creditcard.csv"
SENTINEL = ROOT / "data/external/phase14-20261121/raw/sentinel"
ULB_SHA256 = "76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89"
SPLIT = (170884, 227845)
COSTS = (111.57672222222222, 5.0)
PARAMS = dict(n_estimators=300, max_depth=4, learning_rate=.05, subsample=.8, colsample_bytree=.8, min_child_weight=1,
              tree_method="hist", random_state=1402, n_jobs=4)
SOURCES = ("src/phase14/benchmark.py", "src/fraud_detection/adapters/sentinel.py", "src/fraud_detection/contracts.py")


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def load_ulb():
    if digest(ULB) != ULB_SHA256:
        raise RuntimeError("ULB file differs from the publisher's training data")
    frame = pd.read_csv(ULB).sort_values("Time", kind="stable").reset_index(drop=True)
    return frame.iloc[:SPLIT[0]], frame.iloc[SPLIT[0]:SPLIT[1]], frame.iloc[SPLIT[1]:]


def columns(frame):
    return {name: frame[name].to_numpy() for name in RAW_INPUTS}


def ece(p, y, bins=10):
    groups = np.array_split(np.argsort(p), bins)
    return float(sum(len(g) * abs(p[g].mean() - y[g].mean()) for g in groups if len(g)) / len(y))


def cost_threshold(p, y):
    grid = np.unique(np.quantile(p, np.linspace(.5, 1, 2001)))
    costs = [COSTS[0] * ((p < t) & (y == 1)).sum() + COSTS[1] * ((p >= t) & (y == 0)).sum() for t in grid]
    return float(grid[int(np.argmin(costs))])


def at(p, y, t):
    flag = p >= t
    tp, fp, fn = int((flag & (y == 1)).sum()), int((flag & (y == 0)).sum()), int((~flag & (y == 1)).sum())
    return {"threshold": t, "tp": tp, "fp": fp, "fn": fn, "precision": tp / max(tp + fp, 1), "recall": tp / max(tp + fn, 1),
            "fpr": fp / max(int((y == 0).sum()), 1), "cost": COSTS[0] * fn + COSTS[1] * fp}


class Retrained:
    """Repository-standard XGBoost: fixed parameters, Platt on validation, cost threshold on validation."""

    def __init__(self, transform):
        self.transform = transform

    def fit(self, train, validation):
        y = train.Class.to_numpy()
        self.model = xgb.XGBClassifier(**PARAMS, scale_pos_weight=float((y == 0).sum() / (y == 1).sum()))
        self.model.fit(self.transform(train), y)
        margin = self.model.predict(self.transform(validation), output_margin=True)
        self.platt = LogisticRegression(C=1e6).fit(margin[:, None], validation.Class.to_numpy())
        self.threshold = cost_threshold(self.proba(validation), validation.Class.to_numpy())
        return self

    def proba(self, frame):
        return self.platt.predict_proba(self.model.predict(self.transform(frame), output_margin=True)[:, None])[:, 1]


def bootstrap(y, pa, pb, ta, tb, draws=1000, seed=1402):
    rng = np.random.default_rng(seed)
    out = {"ap_diff": [], "recall_diff": [], "fpr_diff": []}
    for _ in range(draws):
        i = rng.integers(0, len(y), len(y))
        if y[i].sum() == 0:
            continue
        out["ap_diff"].append(average_precision_score(y[i], pa[i]) - average_precision_score(y[i], pb[i]))
        ra, rb = at(pa[i], y[i], ta), at(pb[i], y[i], tb)
        out["recall_diff"].append(ra["recall"] - rb["recall"])
        out["fpr_diff"].append(ra["fpr"] - rb["fpr"])
    return {k: {"mean": float(np.mean(v)), "ci95": [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]}
            for k, v in out.items()}


def protocol(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    path = out / "benchmark-protocol.json"
    if path.exists():
        raise RuntimeError("Protocol already written")
    document = {"created_utc": datetime.now(timezone.utc).isoformat(), "ulb_sha256": ULB_SHA256, "split_rows": SPLIT,
                "costs": COSTS, "params": PARAMS, "systems": ["A_sentinel_published", "B_retrained_sentinel_features",
                                                             "C_retrained_raw_features"],
                "sources": {s: digest(ROOT / s) for s in SOURCES}, "sentinel_sha256sums": digest(SENTINEL / "SHA256SUMS")}
    path.write_text(json.dumps(document, indent=1), encoding="utf-8")
    print("protocol written", digest(path))


def evaluate(args):
    out = args.output.resolve()
    document = json.loads((out / "benchmark-protocol.json").read_text(encoding="utf-8"))
    if document["sources"] != {s: digest(ROOT / s) for s in SOURCES}:
        raise RuntimeError("Benchmark sources changed after the protocol was written")
    with (out / "BENCHMARK_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    begin = time.perf_counter()
    sentinel = SentinelAdapter(SENTINEL)
    cold_ms = (time.perf_counter() - begin) * 1000
    train, validation, test = load_ulb()
    sentinel_features = lambda f: sentinel.transform(columns(f))      # noqa: E731
    raw_features = lambda f: f[list(RAW_INPUTS)].to_numpy(np.float32)  # noqa: E731
    b = Retrained(sentinel_features).fit(train, validation)
    c = Retrained(raw_features).fit(train, validation)
    y = test.Class.to_numpy()
    scores = {"A_sentinel_published": (sentinel.probability_from_columns(columns(test)), sentinel.threshold),
              "B_retrained_sentinel_features": (b.proba(test), b.threshold),
              "C_retrained_raw_features": (c.proba(test), c.threshold)}
    fpr_a = at(*scores["A_sentinel_published"][:1], y, scores["A_sentinel_published"][1])["fpr"]
    amount = test.Amount.to_numpy()
    bands = {"amount_le_10": amount <= 10, "amount_10_100": (amount > 10) & (amount <= 100), "amount_gt_100": amount > 100}
    results = {}
    for name, (p, t) in scores.items():
        legit = np.sort(p[y == 0])[::-1]
        matched = float(legit[max(int(round(fpr_a * len(legit))) - 1, 0)]) if fpr_a > 0 else float(legit[0]) + 1e-12
        results[name] = {"pr_auc": float(average_precision_score(y, p)), "roc_auc": float(roc_auc_score(y, p)),
                         "brier": float(brier_score_loss(y, p)), "ece": ece(p, y), "at_validation_threshold": at(p, y, t),
                         "recall_at_sentinel_fpr": at(p, y, matched),
                         "segments": {k: at(p[m], y[m], t) | {"rows": int(m.sum()), "fraud": int(y[m].sum())} for k, m in bands.items()}}
    paired = {other: bootstrap(y, scores["A_sentinel_published"][0], scores[other][0], scores["A_sentinel_published"][1],
                               scores[other][1]) for other in ("B_retrained_sentinel_features", "C_retrained_raw_features")}
    operations = measure_operations(sentinel, test, cold_ms)
    payload = {"protocol_sha256": digest(out / "benchmark-protocol.json"), "test_rows": int(len(y)), "test_fraud": int(y.sum()),
               "results": results, "paired_bootstrap_A_minus": paired, "operations": operations,
               "note": "Retrospective external-dataset evidence; not wallet evidence."}
    (out / "benchmark.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    for name, r in results.items():
        print(name, round(r["pr_auc"], 4), r["at_validation_threshold"], round(r["recall_at_sentinel_fpr"]["recall"], 4))
    print("paired", json.dumps(paired))


def measure_operations(sentinel, test, cold_ms):
    rows = [{k: float(v) for k, v in zip(RAW_INPUTS, values)} for values in test[list(RAW_INPUTS)].to_numpy()[:1000]]
    single = []
    for row in rows:
        begin = time.perf_counter()
        sentinel.predict([row])
        single.append((time.perf_counter() - begin) * 1000)
    data = columns(test)
    begin = time.perf_counter()
    sentinel.probability_from_columns(data)
    batch_cpu = (time.perf_counter() - begin) * 1000
    cuda = None
    try:
        matrix = sentinel.transform(data)
        booster = sentinel._booster.copy()
        booster.set_param({"device": "cuda"})
        booster.predict(xgb.DMatrix(matrix[:100], feature_names=sentinel.features))          # warm-up
        begin = time.perf_counter()
        booster.predict(xgb.DMatrix(matrix, feature_names=sentinel.features), output_margin=True)
        cuda = (time.perf_counter() - begin) * 1000
    except xgb.core.XGBoostError as error:
        cuda = f"unavailable: {str(error)[:80]}"
    q = lambda v, p: float(np.percentile(v, p))  # noqa: E731
    return {"cold_load_ms": cold_ms, "single_row_ms": {"p50": q(single, 50), "p95": q(single, 95), "p99": q(single, 99)},
            "batch_rows": len(test), "batch_cpu_ms": batch_cpu, "batch_cuda_ms": cuda}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("protocol", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"protocol": protocol, "evaluate": evaluate}[arguments.action](arguments)
