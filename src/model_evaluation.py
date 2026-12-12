"""Offline ranking, decisions, uncertainty, and model-quality figures."""
from dataclasses import dataclass

import numpy as np
from sklearn.metrics import (
    average_precision_score, brier_score_loss, log_loss, precision_recall_curve, roc_auc_score, roc_curve,
)

from src.risk_engine import (
    FALSE_BLOCK_COST, FLAG_THRESHOLD, hold_first_low_value_attempt, risky_authentication, rule_heuristic_score,
    takeover_pattern,
)

FPR_BUDGET = .005
TARGET_RECALL = .80


@dataclass
class RuleSignals:
    score: np.ndarray
    override: np.ndarray
    force_hold: np.ndarray
    review: np.ndarray

    @classmethod
    def from_frame(cls, frame):
        records = frame.to_dict("records")
        return cls(
            np.array([rule_heuristic_score(row)[0] for row in records]),
            np.array([takeover_pattern(row) for row in records], dtype=bool),
            np.array([hold_first_low_value_attempt(row) for row in records], dtype=bool),
            np.array([risky_authentication(row) for row in records], dtype=bool),
        )

    def actions(self, scores, threshold):
        blocked = self.override | ((scores >= threshold) & ~self.force_hold)
        held = ~blocked & (self.force_hold | (scores >= FLAG_THRESHOLD) | self.review)
        return blocked, held


def ratio(numerator, denominator):
    return float(numerator / denominator) if denominator else 0.0


def metrics(frame, scores, blocked, held=None, *, probability=False):
    y = frame.is_fraud.to_numpy(dtype=bool)
    amount = frame.amount.to_numpy(dtype=float)
    held = np.zeros(len(y), dtype=bool) if held is None else held
    tp, fp = int((blocked & y).sum()), int((blocked & ~y).sum())
    fn, tn = int((~blocked & y).sum()), int((~blocked & ~y).sum())
    result = {
        "rows": len(frame), "fraud": tp + fn, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn), "f2": ratio(5 * tp, 5 * tp + fp + 4 * fn),
        "fpr": ratio(fp, fp + tn), "fnr": ratio(fn, tp + fn),
        "amount_capture": ratio(amount[blocked & y].sum(), amount[y].sum()),
        "alerts_per_1000": ratio((blocked | held).sum() * 1000, len(y)),
        "held": int(held.sum()), "held_fraud": int((held & y).sum()),
        "proxy_cost_usd": float(FALSE_BLOCK_COST * fp + amount[~blocked & y].sum()),
    }
    if y.any() and (~y).any():
        precision, recall, _ = precision_recall_curve(y, scores)
        fpr, tpr, _ = roc_curve(y, scores, drop_intermediate=False)
        result.update(ap=float(average_precision_score(y, scores)), roc_auc=float(roc_auc_score(y, scores)),
                      curve_precision_at_recall_80=float(precision[recall >= TARGET_RECALL].max()),
                      curve_recall_at_fpr_0_5=float(tpr[fpr <= FPR_BUDGET].max()))
    if probability:
        result.update(brier=float(brier_score_loss(y, scores)), log_loss=float(log_loss(y, scores, labels=[0, 1])))
        calibration = []
        for group in np.array_split(np.argsort(scores), min(10, len(scores))):
            calibration.append({"n": len(group), "mean_prediction": float(scores[group].mean()),
                                "observed_fraud": float(y[group].mean())})
        result["reliability"] = calibration
    return result


def choose_threshold(frame, scores, rules=None):
    """Tune on policy validation only, with a predeclared legitimate-block budget."""
    y = frame.is_fraud.to_numpy(dtype=bool)
    amount = frame.amount.to_numpy(dtype=float)
    if rules is None:
        order = np.argsort(scores, kind="stable")[::-1]
        ends = np.r_[np.flatnonzero(np.diff(scores[order])), len(order) - 1]
        ordered_labels = y[order]
        fps = np.r_[0, (~ordered_labels).cumsum()[ends]]
        saved = np.r_[0, np.cumsum(amount[order] * ordered_labels)[ends]]
        thresholds = np.r_[np.nextafter(scores.max(), np.inf), scores[order][ends]]
    else:
        thresholds = np.round(np.linspace(FLAG_THRESHOLD, 1, 111), 3)
        fps, saved = [], []
        for threshold in thresholds:
            blocked, _ = rules.actions(scores, threshold)
            fps.append((blocked & ~y).sum())
            saved.append(amount[blocked & y].sum())
        fps, saved = np.array(fps), np.array(saved)
    fprs = fps / max(1, (~y).sum())
    costs = FALSE_BLOCK_COST * fps + amount[y].sum() - saved
    feasible = np.flatnonzero(fprs <= FPR_BUDGET)
    if feasible.size:
        index = min(feasible, key=lambda i: (costs[i], -thresholds[i]))
    else:
        index = min(range(len(thresholds)), key=lambda i: (fprs[i], costs[i], -thresholds[i]))
    return {"value": float(thresholds[index]), "validation_fpr": float(fprs[index]),
            "validation_cost": float(costs[index]), "budget_met": bool(feasible.size)}


def paired_intervals(frame, ref_score, ref_block, candidate_score, candidate_block, draws=200):
    """Same customer draws for each model. Rows within each sampled customer stay together."""
    n_customers = frame.user_id.nunique()
    groups = list(frame.reset_index(drop=True).groupby("user_id", sort=False).indices.values())
    rng = np.random.default_rng(1909)
    label = frame.is_fraud.to_numpy(dtype=bool)
    amount = frame.amount.to_numpy(dtype=float)
    estimates = {}
    for _ in range(draws):
        indexes = np.concatenate([groups[i] for i in rng.integers(0, n_customers, n_customers)])
        y = label[indexes]
        if not (y.any() and (~y).any()):
            continue
        by_model = {}
        for key, scores, flags in (("reference", ref_score, ref_block), ("candidate", candidate_score, candidate_block)):
            block = flags[indexes]
            false_positives = (block & ~y).sum()
            by_model[key] = np.array([
                average_precision_score(y, scores[indexes]), (y & block).sum() / y.sum(),
                false_positives / (~y).sum(),
                (FALSE_BLOCK_COST * false_positives + amount[indexes][~block & y].sum()) / len(indexes) * 1000,
            ])
        by_model["difference"] = by_model["candidate"] - by_model["reference"]
        for key, value in by_model.items():
            estimates.setdefault(key, []).append(value)
    return {
        "customer_clusters": n_customers, "requested_draws": draws, "valid_draws": len(estimates["reference"]),
        **{key: dict(zip(("ap", "recall", "fpr", "cost_per_1000"),
                         np.quantile(values, [.025, .975], axis=0).T.tolist()))
           for key, values in estimates.items()},
    }


def stability_index(reference, comparison):
    cuts = np.unique(np.quantile(reference, np.linspace(.1, .9, 9)))
    edges = np.r_[-np.inf, cuts, np.inf]
    first, second = (np.histogram(values, bins=edges)[0] + .5 for values in (reference, comparison))
    first, second = first / first.sum(), second / second.sum()
    return float(np.sum((second - first) * np.log(second / first)))


def plot_results(output, curves, learning, reliability):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7.5), layout="constrained")
    fig.suptitle("Fraud model validation | synthetic data", fontsize=16)
    for name, (labels, scores) in curves.items():
        precision, recall, _ = precision_recall_curve(labels, scores)
        fpr, tpr, _ = roc_curve(labels, scores)
        axes[0, 0].plot(recall, precision, label=name)
        axes[0, 1].plot(fpr, tpr, label=name)
    axes[0, 0].set(title="Independent cohort · precision–recall", xlabel="Recall", ylabel="Precision")
    axes[0, 1].set(title="Independent cohort · low-FPR ROC", xlabel="False-positive rate", ylabel="Recall",
                   xlim=(0, .025))
    axes[0, 0].legend(fontsize=8)
    axes[0, 1].legend(fontsize=8)
    for name, rows in learning.items():
        xs = [row["training_rows"] for row in rows]
        axes[1, 0].plot(xs, [row["training_ap"] for row in rows], "--o", label=name + " fit")
        axes[1, 0].plot(xs, [row["validation_ap"] for row in rows], "-o", label=name + " validation")
    axes[1, 0].set(title="Development · chronological learning curves", xlabel="Fit rows", ylabel="Average precision")
    axes[1, 0].legend(fontsize=8)
    for name, bins in reliability.items():
        axes[1, 1].plot([bucket["mean_prediction"] for bucket in bins],
                        [bucket["observed_fraud"] for bucket in bins], "-o", label=name)
    axes[1, 1].plot([0, .25], [0, .25], ":", color="gray", label="Ideal")
    axes[1, 1].set(title="Independent cohort · probability reliability", xlabel="Mean probability",
                   ylabel="Observed fraud share")
    axes[1, 1].legend(fontsize=8)
    for axis in axes.flat:
        axis.grid(alpha=.22)
    fig.savefig(output, dpi=160)
    plt.close(fig)
