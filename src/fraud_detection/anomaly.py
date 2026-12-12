"""Array-based evaluation of a fitted scikit-learn IsolationForest (Phase 14 performance).

`IsolationForest.score_samples` costs about 8.8 ms per single transaction for the frozen
300-tree production forest, almost all of it per-call overhead. This evaluator copies the
fitted trees into padded arrays once and walks all trees together, level by level, giving the
same `score_samples` values (parity is tested to 1e-12). It reads only the fitted forest's
public tree arrays plus the same per-tree path adjustments scikit-learn uses.
"""
import numpy as np
from sklearn.ensemble._iforest import _average_path_length


class FastIsolationForest:
    def __init__(self, forest):
        trees = []
        for estimator, columns, depths, adjustment in zip(forest.estimators_, forest.estimators_features_,
                                                         forest._decision_path_lengths, forest._average_path_length_per_tree):
            tree = estimator.tree_
            feature = np.where(tree.feature >= 0, np.asarray(columns)[np.maximum(tree.feature, 0)], -1)
            trees.append((tree.children_left, tree.children_right, feature, tree.threshold, depths + adjustment - 1.0))
        width = max(len(t[0]) for t in trees)
        pad = lambda values, fill, dtype: np.array([np.pad(v.astype(dtype), (0, width - len(v)), constant_values=fill)  # noqa: E731
                                                     for v in values])
        self.left = pad([t[0] for t in trees], -1, np.int64)
        self.right = pad([t[1] for t in trees], -1, np.int64)
        self.feature = pad([t[2] for t in trees], -1, np.int64)
        self.threshold = pad([t[3] for t in trees], 0.0, np.float64)
        self.path = pad([t[4] for t in trees], 0.0, np.float64)
        self.denominator = len(trees) * float(_average_path_length([forest._max_samples])[0])
        self._rows = np.arange(len(trees))

    def score_samples(self, X):
        X = np.asarray(X, dtype=np.float32)              # scikit-learn compares in float32
        out = np.empty(len(X))
        for i, x in enumerate(X):
            node = np.zeros(len(self._rows), dtype=np.int64)
            while True:
                feature = self.feature[self._rows, node]
                inner = feature >= 0
                if not inner.any():
                    break
                go_left = x[np.maximum(feature, 0)] <= self.threshold[self._rows, node]
                step = np.where(go_left, self.left[self._rows, node], self.right[self._rows, node])
                node = np.where(inner, step, node)
            out[i] = -(2 ** (-self.path[self._rows, node].sum() / self.denominator))
        return out
