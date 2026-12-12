"""Export the frozen serving trees for Node.js inference. Run from the repository root."""
import hashlib
import io
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble._iforest import _average_path_length
from xgboost import XGBClassifier

from src.model_artifacts import load_artifacts


def main():
    root = Path(__file__).resolve().parents[1]
    artifacts, version = load_artifacts(root / "models")
    classifier = joblib.load(io.BytesIO(artifacts["xgb_model.joblib"]))
    forest = joblib.load(io.BytesIO(artifacts["iso_forest.joblib"]))
    assert isinstance(classifier, XGBClassifier)
    booster = classifier.get_booster()
    xgb = json.loads(bytes(booster.save_raw(raw_format="json")))['learner']
    assert xgb['objective']['name'] == 'binary:logistic'
    base = float(str(xgb['learner_model_param']['base_score']).strip('[]'))
    xgb_trees = [
        [tree[key] for key in ('left_children', 'right_children', 'split_indices', 'split_conditions', 'sum_hessian')]
        for tree in xgb['gradient_booster']['model']['trees']
    ]
    iso_trees = []
    for estimator, columns, depth, adjustment in zip(
        forest.estimators_, forest.estimators_features_, forest._decision_path_lengths,
        forest._average_path_length_per_tree, strict=True,
    ):
        tree = estimator.tree_
        iso_trees.append([
            tree.children_left.tolist(), tree.children_right.tolist(),
            [int(columns[c]) if c >= 0 else -1 for c in tree.feature], tree.threshold.tolist(),
            (depth + adjustment - 1).tolist(),
        ])
    output = {
        'version': version, 'features': json.loads(artifacts['feature_order.json']),
        'policy': json.loads(artifacts['decision_policy.json']),
        'calibration': json.loads(artifacts['anomaly_calibration.json']),
        'metrics': json.loads(artifacts['metrics.json']),
        'base': float(np.log(base / (1 - base))), 'xgb': xgb_trees, 'iso': iso_trees,
        'isoDenominator': len(iso_trees) * float(_average_path_length([forest.max_samples_])[0]),
    }
    destination = root / 'web' / 'serving-model.json'
    raw = json.dumps(output, separators=(',', ':'), allow_nan=False).encode()
    destination.write_bytes(raw)
    destination.with_suffix('.sha256').write_text(hashlib.sha256(raw).hexdigest() + '\n', encoding='ascii')


if __name__ == '__main__':
    main()
