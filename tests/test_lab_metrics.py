import pytest

from app.lab import evaluation


def metrics(rows=100, tp=0, fp=0, fn=3):
    return {"holdout_rows": rows, "automated_block": {"true_positives": tp,
        "false_positives": fp, "missed_fraud": fn}, "xgboost": {"pr_auc": .2}}


def test_zero_blocks_are_undefined_precision_but_zero_recall():
    result = evaluation(metrics())
    assert result["precision"] is None and result["recall"] == 0
    assert result["tn"] == 97 and result["estimated_cost_usd"] is None


def test_absent_classes_are_unavailable():
    result = evaluation(metrics(rows=0, fn=0))
    assert all(result[k] is None for k in ("precision", "recall", "f1", "false_positive_rate", "false_negative_rate"))


@pytest.mark.parametrize("changes", [{"rows": 1}, {"tp": -1}, {"fp": True}, {"fn": 2.5}])
def test_inconsistent_counts_are_rejected(changes):
    with pytest.raises(ValueError):
        evaluation(metrics(**changes))
