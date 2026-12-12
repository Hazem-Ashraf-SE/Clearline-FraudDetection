"""Metrics with honest denominators, calibration and customer-cluster uncertainty."""
import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

RANK = {"ALLOW": 0, "FLAG": 1, "BLOCK": 2}


def ranks(rows, key):
    return np.array([RANK[r[key]] if isinstance(r[key], str) else r[key] for r in rows])


def actions(rows, p, threshold):
    # Comparison authority is hold-only; serving HOLD/BLOCK always survives.
    return np.maximum(ranks(rows, "prod"), np.asarray(p) >= threshold)


def calibration(y, p, weights=None):
    y, p = np.asarray(y), np.asarray(p)
    w = np.ones(len(y)) if weights is None else np.asarray(weights)
    bins = []
    for low in np.arange(0, 1, .1):
        mask = (p >= low) & (p < low + .1 if low < .9 else p <= 1)
        if mask.any():
            bins.append({"low": float(low), "n": int(mask.sum()), "weight": float(w[mask].sum()),
                         "predicted": float(np.average(p[mask], weights=w[mask])), "observed": float(np.average(y[mask], weights=w[mask]))})
    return {"brier": float(np.average((p - y) ** 2, weights=w)),
            "ece": float(sum(b["weight"] * abs(b["predicted"] - b["observed"]) for b in bins) / w.sum()), "bins": bins}


def metrics(rows, rank, probability=None, prevalence=None):
    if not rows or any(type(r.get("label")) is not int or r["label"] not in (0, 1) for r in rows):
        raise ValueError("Metrics require nonempty confirmed binary labels; unknowns are excluded upstream")
    y = np.array([r["label"] for r in rows], bool)
    value = np.array([r["cents"] for r in rows], float)
    rank = np.asarray(rank)
    if len(rank) != len(rows) or not np.isin(rank, (0, 1, 2)).all():
        raise ValueError("Invalid decision ranks")
    w = np.ones(len(y))
    if prevalence is not None:
        if not 0 < prevalence < 1 or not y.any() or y.all():
            raise ValueError("Prevalence weighting needs both classes and a rate strictly inside (0,1)")
        w = np.where(y, prevalence / y.mean(), (1 - prevalence) / (1 - y.mean()))
    held, blocked, stopped = rank == 1, rank == 2, rank > 0
    ratio = lambda numerator, denominator: float(numerator / denominator) if denominator else None
    result = {"rows": len(rows), "fraud": int(y.sum()), "legitimate": int((~y).sum()),
              "prevalence": float(np.average(y, weights=w)), "recall": ratio(w[y & stopped].sum(), w[y].sum()),
              "precision": ratio(w[y & stopped].sum(), w[stopped].sum()), "false_positive_rate": ratio(w[~y & stopped].sum(), w[~y].sum()),
              "legitimate_hold_rate": ratio(w[~y & held].sum(), w[~y].sum()), "legitimate_block_rate": ratio(w[~y & blocked].sum(), w[~y].sum()),
              "review_rate": ratio(w[held].sum(), w.sum()), "fraud_value_intercepted": ratio((w * value)[y & stopped].sum(), (w * value)[y].sum()),
              "legitimate_value_disrupted": ratio((w * value)[~y & stopped].sum(), (w * value)[~y].sum()),
              "fraud_allowed": int((y & ~stopped).sum()), "legitimate_held": int((~y & held).sum()), "legitimate_blocked": int((~y & blocked).sum())}
    if probability is not None:
        p = np.asarray(probability)
        if not np.isfinite(p).all() or ((p < 0) | (p > 1)).any():
            raise ValueError("Invalid probabilities")
        result["calibration"] = calibration(y, p, w)
        if y.any() and not y.all():
            result.update(pr_auc=float(average_precision_score(y, p, sample_weight=w)), roc_auc=float(roc_auc_score(y, p, sample_weight=w)))
    return result


def cluster_intervals(rows, rank, p=None, repetitions=300, seed=12001, comparator=None):
    groups = np.array([r.get("group", r.get("caseId", str(i)).split("-")[0]) for i, r in enumerate(rows)])
    unique = np.unique(groups)
    members = [np.flatnonzero(groups == group) for group in unique]
    rng = np.random.default_rng(seed)
    keys = ("recall", "false_positive_rate", "review_rate", "fraud_value_intercepted", "legitimate_value_disrupted", "pr_auc")
    samples = {key: [] for key in keys}
    for _ in range(repetitions):
        indices = np.concatenate([members[i] for i in rng.integers(0, len(unique), len(unique))])
        subset = [rows[i] for i in indices]
        result = metrics(subset, np.asarray(rank)[indices], np.asarray(p)[indices] if p is not None else None)
        other = metrics(subset, np.asarray(comparator)[indices]) if comparator is not None else None
        for key in keys:
            if result.get(key) is not None and (other is None or other.get(key) is not None):
                samples[key].append(result[key] - other[key] if other else result[key])
    return {"clusters": len(unique), "repetitions": repetitions, "kind": "paired_cluster_difference" if comparator is not None else "customer_cluster_percentile",
            "ci95": {key: np.quantile(values, [.025, .975]).tolist() for key, values in samples.items() if values}}
