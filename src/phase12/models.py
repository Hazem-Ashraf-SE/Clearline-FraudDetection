"""Small research baselines with JSON/native-UBJ serialization. Never joblib/pickle."""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

FAMILIES = {
    "age": ["recipient_age_days", "recipient_age_known", "is_recent_recipient"],
    "exposure": ["balance_share", "new_recipient_exposure_1h_share", "new_recipients_1h", "log_balance"],
    "authentication": ["auth_telemetry", "failed_before_session", "credential_reset_hours", "session_age_minutes", "failed_observed", "reset_observed", "session_observed"],
    "device": ["is_new_device", "device_known_days", "device_observed"],
    "relationship": ["is_new_recipient", "recipient_mature", "recipient_prior_payments", "minutes_since_first_to_recipient"],
}
CANDIDATES = ("logistic_full", "logistic_no_age", "xgb_full", "xgb_no_age", "logistic_simple")


def indices_for(name, features, excluded=()):
    remove = set(excluded)
    if "no_age" in name:
        remove.update(FAMILIES["age"])
    if name == "logistic_simple":
        keep = {"amount_over_user_avg", "balance_share", "new_recipient_exposure_1h_share", "new_recipients_1h",
                "is_new_device", "failed_before_session", "credential_reset_hours", "device_observed", "failed_observed", "reset_observed", "cold_start"}
        return [i for i, f in enumerate(features) if f in keep and f not in remove]
    return [i for i, f in enumerate(features) if f not in remove]


def log_transform(x):
    return np.sign(x) * np.log1p(np.abs(x))


class ResearchModel:
    def __init__(self, name, features, excluded=()):
        self.name, self.features = name, features
        self.indices = indices_for(name, features, excluded)
        self.scaler = None
        self.model = None

    def fit(self, x, y):
        x = np.asarray(x)[:, self.indices]
        if self.name.startswith("logistic"):
            self.scaler = StandardScaler().fit(log_transform(x))
            self.model = LogisticRegression(C=.3, max_iter=2000, random_state=12).fit(self.scaler.transform(log_transform(x)), y)
        else:
            self.model = XGBClassifier(max_depth=3, n_estimators=150, min_child_weight=20, learning_rate=.04,
                                       reg_lambda=10, subsample=.8, colsample_bytree=.8, n_jobs=2,
                                       tree_method="hist", eval_metric="logloss", random_state=12).fit(x, y)
        return self

    def probability(self, x):
        values = np.asarray(x)[:, self.indices]
        if self.scaler is not None:
            values = self.scaler.transform(log_transform(values))
        return self.model.predict_proba(values)[:, 1]

    def export(self):
        result = {"kind": "logistic" if self.scaler is not None else "xgb", "name": self.name,
                  "features": self.features, "indices": self.indices}
        if self.scaler is not None:
            result.update(mean=self.scaler.mean_.tolist(), scale=self.scaler.scale_.tolist(), coef=self.model.coef_[0].tolist(),
                          intercept=float(self.model.intercept_[0]))
        else:
            learner = json.loads(bytes(self.model.get_booster().save_raw(raw_format="json")))["learner"]
            base = float(learner["learner_model_param"]["base_score"])
            result.update(base=float(np.log(base / (1-base))), xgb=[[tree[k] for k in ("left_children", "right_children", "split_indices", "split_conditions")]
                          for tree in learner["gradient_booster"]["model"]["trees"]])
        return result


def platt_fit(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    model = LogisticRegression(C=1, random_state=12).fit(np.log(p / (1-p))[:, None], y)
    return [float(model.coef_[0, 0]), float(model.intercept_[0])]


def calibrate(p, parameters):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    z = np.clip(parameters[0] * np.log(p / (1-p)) + parameters[1], -60, 60)
    return 1 / (1 + np.exp(-z))


def exported_probability(document, x):
    x = np.asarray(x)[:, document["indices"]]
    if document["kind"] == "logistic":
        z = (log_transform(x) - document["mean"]) / document["scale"] @ np.asarray(document["coef"]) + document["intercept"]
        p = 1 / (1 + np.exp(-np.clip(z, -60, 60)))
    else:
        x = x.astype(np.float32)
        margin = np.full(len(x), document["base"], np.float32)
        for left, right, indices, values in document["xgb"]:
            leaves = []
            for row in x:
                node = 0
                for _ in range(len(left)):
                    if left[node] == -1:
                        break
                    node = left[node] if row[indices[node]] < np.float32(values[node]) else right[node]
                else:
                    raise ValueError("Invalid research tree")
                leaves.append(values[node])
            margin = (margin + np.array(leaves, np.float32)).astype(np.float32)
        p = 1 / (1 + np.exp(-np.clip(margin, -60, 60)))
    return calibrate(p, document["platt"])


def load_document(directory):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    raw = (directory / "candidate.json").read_bytes()
    if sha256(raw).hexdigest() != manifest["candidate_sha256"]:
        raise ValueError("Research candidate checksum differs")
    return json.loads(raw)


def uncertain(x, p):
    values = np.asarray(x)
    missing = np.any(values[:, [32, 33, 34, 35, 37]] == 0, axis=1)
    return missing | ((np.asarray(p) >= .35) & (np.asarray(p) <= .65))
