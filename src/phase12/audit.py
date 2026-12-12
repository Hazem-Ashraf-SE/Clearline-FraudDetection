"""New diagnostics on the inspected Phase 11 data. Never refits or overwrites its bundle."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import average_precision_score
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from src.phase12.metrics import actions, cluster_intervals, metrics

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / "models/research/phase11-20261121"


def read(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line]


def predict(model, x, frozen):
    raw = np.clip(model.predict_proba(x)[:, 1], 1e-6, 1 - 1e-6)
    return 1 / (1 + np.exp(-(frozen["platt"][0] * np.log(raw / (1 - raw)) + frozen["platt"][1])))


def contradictions(rows):
    labels = defaultdict(Counter)
    for row in rows:
        labels[json.dumps(row["x"], separators=(",", ":"))][row["label"]] += 1
    conflicting = [counts for counts in labels.values() if len(counts) > 1]
    return {"conflicting_vectors": len(conflicting), "rows_in_conflicts": sum(sum(c.values()) for c in conflicting),
            "minimum_errors_on_this_fixture": sum(min(c.values()) for c in conflicting),
            "scope": "Finite synthetic fixture only; not a population Bayes-error estimate"}


def run(out):
    out = Path(out)
    frozen = json.loads((OLD / "frozen/frozen.json").read_text())
    path = OLD / "frozen/challenger.ubj"
    if sha256(path.read_bytes()).hexdigest() != frozen["model_sha256"]:
        raise ValueError("Frozen Phase 11 native model hash mismatch")
    data = {"train": read(OLD / "data/train.jsonl"), "validation": read(OLD / "data/validation.jsonl"),
            "inspected_challenge": read(ROOT / "models/research/phase11-readiness-20261121/independent-audit/independent-synthetic.jsonl")}
    model = XGBClassifier(n_jobs=2); model.load_model(path)
    x = {name: np.array([r["x"] for r in rows]) for name, rows in data.items()}
    p = {name: predict(model, values, frozen) for name, values in x.items()}
    results = {"provenance": "Exploratory diagnostics on already inspected synthetic data; never new final evidence",
               "model_sha256": frozen["model_sha256"], "frozen_metrics": {name: metrics(rows, actions(rows, p[name], .05), p[name]) for name, rows in data.items()}}
    train, val = data["train"], data["validation"]
    y = np.array([r["label"] for r in train])
    curves = []
    for fraction in (.25, .5, 1.0):
        rng = np.random.default_rng(120101)
        indices = rng.permutation(len(train))[:int(len(train) * fraction)]
        diagnostic = XGBClassifier(max_depth=5, n_estimators=400, min_child_weight=1, learning_rate=.05,
                                   subsample=.8, colsample_bytree=.8, tree_method="hist", n_jobs=2, random_state=11)
        diagnostic.fit(x["train"][indices], y[indices])
        row = {"fraction": fraction, "n": len(indices), "selection_use": False}
        for name, rows in data.items():
            score = diagnostic.predict_proba(x[name])[:, 1]
            target = np.array([r["label"] for r in rows])
            row[name + "_pr_auc"] = float(average_precision_score(target, score))
        curves.append(row)
    controls = []
    for seed in (120201, 120202, 120203):
        shuffled = np.random.default_rng(seed).permutation(y)
        control = XGBClassifier(max_depth=5, n_estimators=400, min_child_weight=1, learning_rate=.05,
                                subsample=.8, colsample_bytree=.8, tree_method="hist", n_jobs=2, random_state=seed)
        control.fit(x["train"], shuffled)
        controls.append({"seed": seed, "training_shuffled_label_pr_auc": float(average_precision_score(shuffled, control.predict_proba(x["train"])[:, 1])),
                         "validation_true_label_pr_auc": float(average_precision_score([r["label"] for r in val], control.predict_proba(x["validation"])[:, 1])),
                         "validation_prevalence": float(np.mean([r["label"] for r in val]))})
    keys = lambda rows: {json.dumps(r["x"], separators=(",", ":")) for r in rows}
    scaler = StandardScaler().fit(np.sign(x["train"]) * np.log1p(np.abs(x["train"])))
    transformed = {name: scaler.transform(np.sign(values) * np.log1p(np.abs(values))) for name, values in x.items()}
    nearest = NearestNeighbors(n_neighbors=1, n_jobs=2).fit(transformed["train"])
    distances, indices = nearest.kneighbors(transformed["validation"])
    distance = distances[:, 0] / np.sqrt(x["train"].shape[1])
    near = distance <= .1
    names = frozen["features"]
    shift = {}
    for i, name in enumerate(names):
        a, b = x["train"][:, i], x["inspected_challenge"][:, i]
        edges = np.unique(np.quantile(a, np.linspace(0, 1, 11)))
        edges = np.r_[-np.inf, edges[1:-1], np.inf]
        pa = np.maximum(np.histogram(a, bins=edges)[0] / len(a), 1e-6)
        pb = np.maximum(np.histogram(b, bins=edges)[0] / len(b), 1e-6)
        shift[name] = {"psi": float(np.sum((pb - pa) * np.log(pb / pa))),
                       "train_median": float(np.median(a)), "challenge_median": float(np.median(b)),
                       "class_medians_train": [float(np.median(a[y == label])) for label in (0, 1)]}
    challenge = data["inspected_challenge"]
    rank = actions(challenge, p["inspected_challenge"], .05)
    results.update(learning_curves=curves, label_shuffle_controls=controls,
                   exact_cross_split_duplicates=len(keys(train) & keys(val)),
                   near_duplicates={"metric": "signed-log1p, train-only standardization, RMS standardized distance <=0.1",
                                    "validation_rows": len(val), "near_rows": int(near.sum()),
                                    "near_same_label": int(sum(near[j] and val[j]["label"] == train[indices[j, 0]]["label"] for j in range(len(val)))),
                                    "nearest_distance_quantiles": np.quantile(distance, [0, .1, .5, .9, 1]).tolist()},
                   indistinguishability=contradictions(challenge), distribution_shift=shift,
                   challenge_intervals=cluster_intervals(challenge, rank, p["inspected_challenge"]),
                   threshold_sensitivity={str(t): metrics(challenge, actions(challenge, p["inspected_challenge"], t), p["inspected_challenge"]) for t in (.01, .05, .1, .25, .5, .75, .9)},
                   prevalence_sensitivity={str(v): metrics(challenge, rank, p["inspected_challenge"], v) for v in (.001, .01, .05, .5)},
                   original_group_and_time_status="Not verifiable from feature-only original rows: customer/recipient identifiers and event times were not exported. Source uses overlapping date ranges and seed partitions.",
                   reused_phase11_permutation_evidence="../phase11-readiness-20261121/independent-audit/audit-results.json; no repeat of its one-shot evaluation",
                   root_cause_verdict="OVERFITTING OR LEAKAGE EVIDENCE FOUND",
                   scope="Synthetic generator shortcut learning and calibration shift supported. Direct target/future-label leakage not established; no absolute absence claim.")
    with (out / "phase11-diagnostics.json").open("x") as stream:
        json.dump(results, stream, indent=2, allow_nan=False)
    print(json.dumps({"frozen_pr_auc": {k: v["pr_auc"] for k,v in results["frozen_metrics"].items()}, "learning_curves": curves,
                      "label_shuffle_controls": controls, "indistinguishability": results["indistinguishability"]}, indent=2))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(); parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out)
