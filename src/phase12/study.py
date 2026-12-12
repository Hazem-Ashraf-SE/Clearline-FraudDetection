"""Prepare sealed synthetic data, develop once, freeze, evaluate once. Offline only."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess

import numpy as np
import sklearn
import xgboost
from sklearn.metrics import average_precision_score
from sklearn.model_selection import GroupShuffleSplit, train_test_split

from src.phase12.audit import read, contradictions
from src.phase12.metrics import actions, cluster_intervals, metrics, ranks
from src.phase12.models import CANDIDATES, FAMILIES, ResearchModel, calibrate, exported_probability, load_document, platt_fit, uncertain

ROOT = Path(__file__).resolve().parents[2]
PARTITIONS = {"train": (120101, 300), "selection": (120102, 120), "calibration": (120103, 120),
              "final": (120901, 150), "independent_final": (121901, 220)}
THRESHOLDS = [.05, .1, .2, .3, .4, .5, .6, .7, .8, .9, .95]
SOURCE_NAMES = ["web/features12.js", "web/sim12-development.js", "web/sim12-independent.js", "web/phase12-data.mjs",
                "web/phase12-candidate.js", "web/phase12-parity.mjs", "src/phase12/study.py", "src/phase12/models.py", "src/phase12/metrics.py",
                "src/phase12/audit.py", "web/features11.js", "web/risk.js", "web/policy.js", "web/challenger.js", "web/serving-model.json"]


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def sources():
    return {name: digest(ROOT / name) for name in SOURCE_NAMES}


def write(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)


def registry(out, event, **details):
    with (out / "experiment-registry.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), "event": event, **details}) + "\n")


def features():
    run = subprocess.run(["node", "--input-type=module", "-e", "import {FEATURES_12} from './web/features12.js'; console.log(JSON.stringify(FEATURES_12));"],
                         cwd=ROOT, capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


def prepare(out):
    out.mkdir(parents=True, exist_ok=False)
    (out / "data").mkdir()
    protocol = {"sources": sources(), "features": features(), "partitions": PARTITIONS, "candidates": CANDIDATES,
                "thresholds": THRESHOLDS, "provenance": "synthetic only; separate code generators, same developer; no external reviewer",
                "architecture_selection": "Highest worst-environment raw PR-AUC on selection; simpler candidate wins exact ties",
                "calibration": "Chosen model only: fixed regularized Platt fit on calibration partition, no refit on final",
                "threshold_selection": "Among eligible thresholds, lowest worst-environment legitimate disruption, then highest worst recall",
                "eligibility": "Each selection environment: conservative recall >= Phase11-.02; fraud value >= Phase11-.03; legitimate disruption <= Phase11; review <= Phase11+.02; model BLOCK/HOLD preserved",
                "if_no_eligible": "Freeze a diagnostic nominee minimizing squared eligibility violations; mark REJECTED_IN_SELECTION, never approved",
                "uncertainty": "Missing measurement flags or calibrated p in [.35,.65] -> abstention; conservative comparison counts every abstention as HOLD, no free detection or workload",
                "final_gains_test": "Both final environments: paired cluster CI95 for recall difference vs Phase11 lower >=-.02 and disruption difference upper <0, no fraud value loss >.03; real-world evidence still required",
                "sealed_final_access": "No final labels read by develop; final files generated/hashed before selection; evaluate exclusive marker once",
                "dependencies": {"python": platform.python_version(), "numpy": np.__version__, "sklearn": sklearn.__version__, "xgboost": xgboost.__version__}}
    write(out / "protocol.json", protocol)
    manifest = {}
    for split, (seed, count) in PARTITIONS.items():
        destination = out / "data" / f"{split}.jsonl"
        run = subprocess.run(["node", "web/phase12-data.mjs", split, str(seed), str(count), str(destination)], cwd=ROOT,
                             capture_output=True, text=True, check=True)
        metadata = json.loads(run.stdout)
        # No label inspection here: final bytes are hashed, not loaded into model development.
        manifest[split] = {**metadata, "seed": seed, "sha256": digest(destination)}
    write(out / "data-manifest.json", manifest)
    registry(out, "DATA_PREPARED_AND_FINAL_SEALED", protocol_sha256=digest(out / "protocol.json"), data_manifest_sha256=digest(out / "data-manifest.json"))
    print(json.dumps(manifest, indent=2))


def verify(out):
    protocol = json.loads((out / "protocol.json").read_text())
    if sources() != protocol["sources"]:
        raise ValueError("Study source lock differs; preserve this run and start a new protocol")
    manifest = json.loads((out / "data-manifest.json").read_text())
    for split, item in manifest.items():
        if digest(out / "data" / f"{split}.jsonl") != item["sha256"]:
            raise ValueError("Dataset checksum differs")
    return protocol


def subset(rows, indices):
    return [rows[i] for i in indices]


def evaluate_score(rows, p, threshold, abstain=False):
    rank = actions(rows, p, threshold)
    if abstain:
        rank = np.maximum(rank, uncertain([r["x"] for r in rows], p))
    return rank, metrics(rows, rank, p)


def develop(out):
    protocol = verify(out)
    if (out / "FINAL_EVALUATION_STARTED").exists():
        raise RuntimeError("Final evaluation is already exposed; development is forbidden")
    (out / "DEVELOPMENT_STARTED").open("x").close()
    datasets = {name: read(out / "data" / f"{name}.jsonl") for name in ("train", "selection", "calibration")}
    names = protocol["features"]
    x = {name: np.array([r["x"] for r in rows]) for name, rows in datasets.items()}
    y = {name: np.array([r["label"] for r in rows]) for name, rows in datasets.items()}
    groups = {name: {r["group"] for r in rows} for name, rows in datasets.items()}
    assert not groups["train"] & groups["selection"] and not groups["calibration"] & (groups["train"] | groups["selection"])
    architectures, fitted = {}, {}
    for name in CANDIDATES:
        candidate = ResearchModel(name, names).fit(x["train"], y["train"])
        fitted[name] = candidate
        p = candidate.probability(x["selection"])
        domains = {}
        for environment in sorted({r["environment"] for r in datasets["selection"]}):
            mask = np.array([r["environment"] == environment for r in datasets["selection"]])
            domains[environment] = float(average_precision_score(y["selection"][mask], p[mask]))
        architectures[name] = {"selection_pr_auc": float(average_precision_score(y["selection"], p)), "by_environment": domains,
                               "worst_environment_pr_auc": min(domains.values()), "training_pr_auc": float(average_precision_score(y["train"], candidate.probability(x["train"])))}
    chosen = max(CANDIDATES, key=lambda name: (architectures[name]["worst_environment_pr_auc"], -CANDIDATES.index(name)))
    model = fitted[chosen]
    platt = platt_fit(model.probability(x["calibration"]), y["calibration"])
    selected_p = calibrate(model.probability(x["selection"]), platt)
    trials = []
    environments = sorted({r["environment"] for r in datasets["selection"]})
    for threshold in THRESHOLDS:
        domains, violations = {}, []
        for environment in environments:
            indices = np.flatnonzero([r["environment"] == environment for r in datasets["selection"]])
            rows = subset(datasets["selection"], indices)
            _, result = evaluate_score(rows, selected_p[indices], threshold, True)
            baseline = metrics(rows, ranks(rows, "phase11"))
            delta = [max(0, baseline["recall"]-.02-result["recall"]),
                     max(0, baseline["fraud_value_intercepted"]-.03-result["fraud_value_intercepted"]),
                     max(0, result["false_positive_rate"]-baseline["false_positive_rate"]),
                     max(0, result["review_rate"]-baseline["review_rate"]-.02)]
            violations.extend(delta); domains[environment] = {"candidate": result, "phase11": baseline}
        trials.append({"threshold": threshold, "eligible": max(violations) <= 1e-12, "violation_loss": float(np.dot(violations, violations)),
                       "worst_disruption": max(v["candidate"]["false_positive_rate"] for v in domains.values()),
                       "worst_recall": min(v["candidate"]["recall"] for v in domains.values()), "domains": domains})
    eligible = [row for row in trials if row["eligible"]]
    selected = min(eligible, key=lambda row: (row["worst_disruption"], -row["worst_recall"], row["threshold"])) if eligible else min(trials, key=lambda row: (row["violation_loss"], row["worst_disruption"], row["threshold"]))
    # Feature-family ablation retrains controlled variants; never selects on final outcomes.
    ablations = {}
    for family, excluded in FAMILIES.items():
        variant = ResearchModel(chosen, names, excluded).fit(x["train"], y["train"])
        ablations[family] = {"excluded": excluded, "selection_pr_auc": float(average_precision_score(y["selection"], variant.probability(x["selection"])))}
    permutation = {}
    for family, family_names in FAMILIES.items():
        indices = [names.index(f) for f in family_names]
        repeats = []
        for seed in (12031, 12032, 12033, 12034, 12035):
            changed = x["selection"].copy()
            # One donor row for the entire feature family; off-manifold effects are diagnostic only.
            donor = np.random.default_rng(seed).permutation(len(datasets["selection"]))
            changed[:, indices] = x["selection"][donor][:, indices]
            repeats.append(float(average_precision_score(y["selection"], model.probability(changed))))
        permutation[family] = repeats
    curves = []
    group_array = np.array([r["group"] for r in datasets["train"]]); unique = np.unique(group_array)
    for fraction in (.25, .5, 1.0):
        used = np.random.default_rng(123).permutation(unique)[:int(len(unique)*fraction)]
        mask = np.isin(group_array, used)
        fit = ResearchModel(chosen, names).fit(x["train"][mask], y["train"][mask])
        curves.append({"fraction_groups": fraction, "rows": int(mask.sum()), "training_pr_auc": float(average_precision_score(y["train"][mask], fit.probability(x["train"][mask]))),
                       "selection_pr_auc": float(average_precision_score(y["selection"], fit.probability(x["selection"])) )})
    split_a, split_b = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=12).split(x["train"], y["train"], group_array))
    row_a, row_b = train_test_split(np.arange(len(group_array)), test_size=.25, random_state=12, stratify=y["train"])
    contamination = {}
    for name, first, second in (("customer_disjoint", split_a, split_b), ("random_rows", row_a, row_b)):
        fit = ResearchModel(chosen, names).fit(x["train"][first], y["train"][first])
        contamination[name] = {"group_overlap": len(set(group_array[first]) & set(group_array[second])),
                               "pr_auc": float(average_precision_score(y["train"][second], fit.probability(x["train"][second])))}
    controls = []
    for seed in (12081, 12082, 12083):
        shuffled = np.random.default_rng(seed).permutation(y["train"])
        fit = ResearchModel(chosen, names).fit(x["train"], shuffled)
        controls.append({"seed": seed, "selection_pr_auc": float(average_precision_score(y["selection"], fit.probability(x["selection"]))), "selection_prevalence": float(y["selection"].mean())})
    document = {**model.export(), "platt": platt, "threshold": selected["threshold"], "version": "phase12-offline-research",
                "authority": "offline only; never loaded by wallet", "selection_eligible": bool(eligible),
                "uncertainty_policy": "missing flags or p in [.35,.65]; abstention counted as HOLD in conservative comparisons"}
    candidate_dir = out / "candidate"; candidate_dir.mkdir()
    write(candidate_dir / "candidate.json", document)
    identity_payload = {"candidate_sha256": digest(candidate_dir / "candidate.json"), "sources": sources(), "dependencies": protocol["dependencies"]}
    dsi = "dsi-phase12-" + sha256(json.dumps(identity_payload, sort_keys=True).encode()).hexdigest()[:16]
    write(candidate_dir / "manifest.json", {**identity_payload, "dsi": dsi, "enforced": False})
    write(out / "development.json", {"chosen": chosen, "selection_eligible": bool(eligible), "architectures": architectures, "platt": platt,
                                      "threshold_trials": trials, "chosen_threshold": selected, "feature_family_ablation": ablations,
                                      "grouped_permutation": permutation, "learning_curves": curves, "group_contamination_control": contamination,
                                      "label_shuffle_controls": controls, "development_partition_metrics": {
                                          name: evaluate_score(rows, calibrate(model.probability(x[name]), platt), selected["threshold"], True)[1] for name, rows in datasets.items()}})
    write(out / "frozen.json", {"sources": sources(), "protocol_sha256": digest(out / "protocol.json"), "data_manifest_sha256": digest(out / "data-manifest.json"),
                                "candidate_sha256": digest(candidate_dir / "candidate.json"), "manifest_sha256": digest(candidate_dir / "manifest.json"),
                                "development_sha256": digest(out / "development.json"), "dsi": dsi})
    registry(out, "CANDIDATE_FROZEN", architecture=chosen, dsi=dsi, selection_status="ELIGIBLE" if eligible else "REJECTED_IN_SELECTION", threshold=selected["threshold"])
    print(json.dumps({"chosen": chosen, "dsi": dsi, "selection_eligible": bool(eligible), "threshold": selected["threshold"], "architectures": architectures}, indent=2))


def evaluate(out):
    verify(out)
    frozen = json.loads((out / "frozen.json").read_text())
    for key, filename in (("candidate_sha256", "candidate/candidate.json"), ("manifest_sha256", "candidate/manifest.json"),
                          ("development_sha256", "development.json"), ("protocol_sha256", "protocol.json"), ("data_manifest_sha256", "data-manifest.json")):
        if digest(out / filename) != frozen[key]:
            raise ValueError("Frozen development artifacts differ")
    (out / "FINAL_EVALUATION_STARTED").open("x").close()
    document = load_document(out / "candidate")
    development = {name: read(out / "data" / f"{name}.jsonl") for name in ("train", "selection", "calibration")}
    seen_groups = {r["group"] for rows in development.values() for r in rows}
    seen_recipients = {r["recipientGroup"] for rows in development.values() for r in rows}
    latest = max(r["eventTime"] for rows in development.values() for r in rows)
    results, all_gain_gates = {}, []
    for split in ("final", "independent_final"):
        rows = read(out / "data" / f"{split}.jsonl")
        if seen_groups & {r["group"] for r in rows} or seen_recipients & {r["recipientGroup"] for r in rows} or min(r["eventTime"] for r in rows) <= latest:
            raise ValueError("Final group or temporal contamination")
        seen_groups.update(r["group"] for r in rows); seen_recipients.update(r["recipientGroup"] for r in rows)
        x = np.array([r["x"] for r in rows]); p = exported_probability(document, x)
        raw, raw_metrics = evaluate_score(rows, p, document["threshold"])
        conservative, cons_metrics = evaluate_score(rows, p, document["threshold"], True)
        systems = {"production_model": (ranks(rows, "prod"), None), "wallet_policy_2": (ranks(rows, "v2"), None),
                   "phase11": (ranks(rows, "phase11"), np.array([r["p11"] for r in rows])),
                   "phase12_raw": (raw, p), "phase12_conservative": (conservative, p)}
        comparison = {name: metrics(rows, rank, probability) for name, (rank, probability) in systems.items()}
        ci = cluster_intervals(rows, conservative, comparator=systems["phase11"][0])
        gate = (ci["ci95"]["recall"][0] >= -.02 and ci["ci95"]["false_positive_rate"][1] < 0
                and cons_metrics["fraud_value_intercepted"] >= comparison["phase11"]["fraud_value_intercepted"]-.03)
        all_gain_gates.append(gate)
        by_scenario = {}
        for scenario in sorted({r["scenario"] for r in rows}):
            indices = np.flatnonzero([r["scenario"] == scenario for r in rows])
            by_scenario[scenario] = {name: metrics(subset(rows, indices), rank[indices], probability[indices] if probability is not None else None) for name, (rank, probability) in systems.items()}
        results[split] = {"systems": comparison, "candidate_intervals": cluster_intervals(rows, conservative, p),
                          "paired_difference_vs_phase11": ci, "gains_gate": bool(gate), "abstention_rate": float(uncertain(x, p).mean()),
                          "by_scenario": by_scenario, "identifiability": contradictions(rows),
                          "prevalence_sensitivity": {str(v): {name: metrics(rows, rank, probability, v) for name, (rank, probability) in systems.items()} for v in (.001, .01, .05, .5)},
                          "threshold_sensitivity_diagnostic_only": {str(t): evaluate_score(rows, p, t, True)[1] for t in THRESHOLDS},
                          "integrity": {"customer_overlap": 0, "recipient_overlap": 0, "chronological": True, "point_in_time_rows": sum(r["pointInTimeChecked"] for r in rows), "accounting_rows": sum(r["accountingChecked"] for r in rows)}}
    verdict = {"reliable_synthetic_gains_demonstrated": bool(all(all_gain_gates) and document["selection_eligible"]),
               "candidate_status": "OFFLINE_RESEARCH_ONLY", "promotion_authorized": False,
               "readiness": "READY FOR CONTROLLED SHADOW EVALUATION", "scope": "Existing supervised Phase11 demo/staging only; Phase12 is not integrated",
               "real_data": False, "independent_external_validation": False}
    write(out / "evaluation.json", {"frozen": frozen, "results": results, "verdict": verdict})
    registry(out, "FINAL_EVALUATED_ONCE", **verdict)
    print(json.dumps({"verdict": verdict, "results": {k: {"systems":v["systems"], "gains_gate":v["gains_gate"], "abstention_rate":v["abstention_rate"]} for k,v in results.items()}}, indent=2))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(); parser.add_argument("command", choices=("prepare", "develop", "evaluate")); parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(); {"prepare": prepare, "develop": develop, "evaluate": evaluate}[args.command](args.out.resolve())
