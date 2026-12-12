"""One-shot, fixed-model synthetic challenge and exploratory dependency audit. No fitting."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss
from xgboost import XGBClassifier

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = ROOT / "models/research/phase11-20261121"
GROUPS = {
    "recipient_age": ["recipient_age_days", "recipient_age_known"],
    "authentication": ["auth_telemetry", "failed_before_session", "credential_reset_hours", "session_age_minutes"],
    "relationship": ["is_new_recipient", "is_recent_recipient", "recipient_mature", "recipient_prior_payments", "minutes_since_first_to_recipient"],
    "exposure": ["balance_share", "new_recipient_exposure_1h_share", "new_recipients_1h"],
    "device": ["is_new_device", "device_known_days"],
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def metrics(rows, decisions, probability=None):
    y = np.array([r["label"] for r in rows], bool)
    values = np.array([r["cents"] for r in rows], float)
    held, blocked = np.array(decisions) == "FLAG", np.array(decisions) == "BLOCK"
    intercepted = held | blocked
    ratio = lambda a, b: float(a / b) if b else None
    result = {"rows": len(rows), "fraud": int(y.sum()), "legitimate": int((~y).sum()),
              "recall": ratio((y & intercepted).sum(), y.sum()), "precision": ratio((y & intercepted).sum(), intercepted.sum()),
              "false_positive_rate": ratio((~y & intercepted).sum(), (~y).sum()),
              "legitimate_hold_rate": ratio((~y & held).sum(), (~y).sum()),
              "legitimate_block_rate": ratio((~y & blocked).sum(), (~y).sum()),
              "review_rate": float(held.mean()), "fraud_value_intercepted": ratio(values[y & intercepted].sum(), values[y].sum())}
    if probability is not None and len(set(y)) == 2:
        result.update(pr_auc=float(average_precision_score(y, probability)), brier=float(brier_score_loss(y, probability)))
    return result


def run(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    frozen = json.loads((ORIGINAL / "frozen/frozen.json").read_text())
    source_names = ["web/audit11-data.mjs", "src/phase11/audit.py", "web/policy-candidate.js"]
    plan = {"created_utc": datetime.now(timezone.utc).isoformat(), "kind": "independent-generator synthetic challenge, developer-authored after prior findings; not external validation",
            "seed": 211121, "cases_per_scenario": 250, "no_tuning": True, "threshold": frozen["hold_threshold"], "groups": GROUPS,
            "sources": {name: digest(ROOT / name) for name in source_names},
            "challenger_sha256": digest(ORIGINAL / "frozen/challenger.ubj"),
            "analyses": ["fixed-model challenge", "paired indistinguishable inputs", "group permutation", "age sweep", "missing auth and age", "archived W1 marginal counts"]}
    with (out / "audit-plan.json").open("x") as stream:
        json.dump(plan, stream, indent=2)
    (out / "AUDIT_EVALUATION_STARTED").open("x").close()
    generated = subprocess.run(["node", "web/audit11-data.mjs"], cwd=ROOT, capture_output=True, text=True, check=True)
    (out / "independent-synthetic.jsonl").write_text(generated.stdout)
    rows = [json.loads(line) for line in generated.stdout.splitlines()]
    model = XGBClassifier(n_jobs=1)
    model.load_model(ORIGINAL / "frozen/challenger.ubj")
    x = np.array([r["x"] for r in rows], float)
    y = np.array([r["label"] for r in rows])
    names = frozen["features"]

    def probability(values):
        raw = np.clip(model.predict_proba(values)[:, 1], 1e-6, 1 - 1e-6)
        return 1 / (1 + np.exp(-(frozen["platt"][0] * np.log(raw / (1 - raw)) + frozen["platt"][1])))

    def evaluate(values):
        p = probability(values)
        decisions = [r["prod"] if r["prod"] in ("BLOCK", "FLAG") else "FLAG" if score >= frozen["hold_threshold"] else "ALLOW"
                     for r, score in zip(rows, p)]
        return metrics(rows, decisions, p)

    p = probability(x)
    comparisons = {key: metrics(rows, [r[key] for r in rows], p if key == "challenger" else None)
                   for key in ("prod", "v2", "w1Disabled", "w1Selective", "challenger")}
    sensitivity = {}
    for group, features in GROUPS.items():
        repeats = []
        for seed in (901, 902, 903, 904, 905):
            altered = x.copy()
            indices = [names.index(f) for f in features]
            altered[:, indices] = x[np.random.default_rng(seed).permutation(len(x))][:, indices]
            repeats.append(evaluate(altered))
        sensitivity[f"permutation_{group}"] = repeats
    for age in (-1, 2, 30, 365, 2000):
        altered = x.copy()
        altered[:, names.index("recipient_age_days")] = age
        altered[:, names.index("recipient_age_known")] = int(age >= 0)
        sensitivity[f"all_recipient_age_{age}"] = evaluate(altered)
    altered = x.copy()
    for name in GROUPS["authentication"]:
        altered[:, names.index(name)] = 0 if name == "auth_telemetry" else -1
    sensitivity["authentication_missing"] = evaluate(altered)
    altered[:, names.index("recipient_age_days")] = -1
    altered[:, names.index("recipient_age_known")] = 0
    sensitivity["authentication_and_age_missing"] = evaluate(altered)

    archived = [json.loads(line) for line in (ORIGINAL / "data/final_base_11101.jsonl").read_text().splitlines()]
    unique = [r for r in archived if r["prod"] == "ALLOW" and r["v2_rules"] == ["W1_new_wallet_limit"]]
    train = [json.loads(line) for line in (ORIGINAL / "data/train.jsonl").read_text().splitlines()]
    validation = [json.loads(line) for line in (ORIGINAL / "data/validation.jsonl").read_text().splitlines()]
    key = lambda row: json.dumps(row["x"], separators=(",", ":"))
    overlap = len(set(map(key, train)) & set(map(key, validation)))
    feature_only = {}
    for i, name in enumerate(names):
        feature_only[name] = float(max(average_precision_score(y, x[:, i]), average_precision_score(y, -x[:, i])))
    results = {"plan": plan, "comparisons": comparisons, "by_scenario": {scenario: {system: metrics([r for r in rows if r["scenario"] == scenario],
               [r[system] for r in rows if r["scenario"] == scenario]) for system in comparisons} for scenario in sorted({r["scenario"] for r in rows})},
               "sensitivity": sensitivity, "parity_max_gap": float(np.max(np.abs(p - [r["probability"] for r in rows]))),
               "single_feature_pr_auc_exploratory": feature_only,
               "archived_final_W1_exploratory": dict(Counter("fraud" if r["label"] else "legitimate" for r in unique)),
               "exact_train_validation_feature_duplicates": overlap,
               "limitations": ["Synthetic labels only; no claim of real performance", "Permutation can create off-manifold combinations; dependency diagnostic only",
                               "Existing final labels inspected; archived analyses are exploratory", "No model or threshold fitted or selected",
                               "Seed separation is not customer-disjoint or chronological validation", "Identical observable pairs intentionally expose unobserved intent"]}
    (out / "audit-results.json").write_text(json.dumps(results, indent=2))
    print(json.dumps({"comparisons": comparisons, "parity_max_gap": results["parity_max_gap"], "archived_W1": results["archived_final_W1_exploratory"]}, indent=2))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out)
