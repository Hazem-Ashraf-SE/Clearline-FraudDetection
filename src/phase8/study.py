"""Phase 8 study: guard v4 on the unchanged Phase 5 model and Phase 6 specialist.

  python -m src.phase8.study develop  --output models/research/phase8-<date>
  python -m src.phase8.study evaluate --output models/research/phase8-<date>

Development grid (predeclared): main threshold {.75, .8, .85} x specialist {.7, .8, .9}
x review floor {0, .05} x CADENCE_2M {2, 3} x ALLOW_EXPOSURE {0, .25} x SPIKE_FEATURE
{72h, 7d}. The gates extend Phase 7's with Phase 7 itself as a reference: fraud allowed
and legitimate reviews must not exceed Phase 7's, and per-type blocks must not fall below
the serving model's. Objective: Phase 7's friction-aware cost.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from itertools import groupby, product
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd

from src.external_data import PROCESSED, handbook_to_wallet_schema, load_handbook
from src.features import AUTH_FEATURE_ORDER, can_learn
from src.model_artifacts import load_artifacts, write_manifest
from src.phase4_study import HB_TRAIN_TYPES, handbook_development, handbook_frame, handbook_test
from src.phase5 import study as p5
from src.phase5 import tabformer
from src.phase5.sequence import target_of
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.phase6 import study as p6
from src.phase7 import decision as guard7
from src.phase7 import simulation as sim7
from src.phase7 import study as p7
from src.phase8 import decision as guard
from src.phase8 import simulation as sim8
from src.phase8.sequence import SEQUENCE_FEATURES_V4, SequenceStateV4
from src.research_data import DEVELOPMENT, FINAL_WARMUP_DAYS, chronological_cutoffs, cohort, fingerprint, group_held_out, replay
from src.risk_engine import FLAG_THRESHOLD, MODEL_DIR, risky_authentication, rule_heuristic_score, takeover_pattern
from src.validate_models import digest

ROOT = MODEL_DIR.parent
PHASE7 = ROOT / "models" / "research" / "phase7-20261119"
FEATURES = [*AUTH_FEATURE_ORDER, "session_verified", *SEQUENCE_FEATURES_V4]
MAIN_GRID, SPEC_GRID, FLOOR_GRID = (.75, .8, .85), (.7, .8, .9), (0.0, .05)
# dev v2: ENUM_RISK added; SPIKE_FEATURE fixed at the v1 selection (72h).
CONSTANT_GRID = [dict(CADENCE_2M=c, ALLOW_EXPOSURE=a, SPIKE_FEATURE="seq_spikes_72h", ENUM_RISK=e)
                 for c, a, e in product((2, 3), (0.0, .25), (2.0, .8, .7))]
SIM_DEV = {"n_wallets": 3800, "seed": 81049, "prefix": "SIM8DEV", "start": "2026-03-01"}
SIM_FINAL = {"n_wallets": 2600, "seed": 115249, "prefix": "SIM8FIN", "start": "2028-08-01"}
SYN_FINAL = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012, "start_date": "2028-09-01", "seed": 1300853}
STRESS_SEED, TF_FINAL_GROUP = 20300303, 5
GATES = ("G1_security", "G2_false_blocks", "G6_fraud_allowed", "G4_synthetic", "G3_handbook", "G5_review_friction")
write_json = p5.write_json


def sequence_pass(replayed, raw):
    lookup = raw.set_index("transaction_id")[["channel", "device_id", "merchant_id", "recipient_id", "recipient_age_days"]]
    rows = pd.concat([replayed.reset_index(drop=True), lookup.loc[replayed.transaction_id].reset_index(drop=True)], axis=1)
    states, output = {}, []
    for _, batch in groupby(rows.to_dict("records"), key=lambda row: row["timestamp"]):
        pending = []
        for row in batch:
            state = states.setdefault(row["user_id"], SequenceStateV4())
            target = target_of(row["channel"], row["recipient_id"] or None, row["merchant_id"] or None)
            age = int(row["recipient_age_days"]) if row["recipient_id"] and row["recipient_age_days"] != "" else None
            seq = state.features(row["timestamp"], row["amount"], row["channel"], row["device_id"], target, age)
            allowed = not (takeover_pattern(row) or risky_authentication(row)
                           or rule_heuristic_score(row)[0] >= FLAG_THRESHOLD)
            pending.append((state, row, target, seq, age, bool(row["session_verified"]) and allowed and can_learn(row)))
            output.append(seq)
        for state, row, target, seq, age, learn in pending:
            state.record(row["timestamp"], row["amount"], row["channel"], row["device_id"], target, learn=learn,
                         features=seq, recipient_age=age)
    return pd.concat([replayed.reset_index(drop=True), pd.DataFrame(output)], axis=1)


def replay_v4(raw):
    return sequence_pass(replay(raw), raw.fillna(""))


def cached(name, build):
    path = PROCESSED / f"phase8_{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    frame = build()
    frame.to_parquet(path, index=False)
    return frame


def handbook_v4():
    def build():
        raw, _ = load_handbook()
        return sequence_pass(handbook_frame()[0], handbook_to_wallet_schema(raw))
    return cached("handbook", build)


def tabformer_v4():
    def build():
        raw = tabformer.to_wallet_schema(tabformer.load_raw())
        return replay_v4(raw.loc[raw.user_id.map(p5.tf_group).isin([1, 2, TF_FINAL_GROUP])])
    return cached("tabformer", build)


@contextmanager
def v4_designed_cases():
    """Phase 7 stress builders with the v4 sequence state."""
    original = sim7.SequenceStateV3
    sim7.SequenceStateV3 = SequenceStateV4
    try:
        yield
    finally:
        sim7.SequenceStateV3 = original


def stress_frame():
    with v4_designed_cases():
        return sim7.stress_frame()


def stress_variations(seed):
    with v4_designed_cases():
        return sim7.stress_variations(seed)


def development_data():
    raw = cohort(DEVELOPMENT, "DEV")
    frame = replay_v4(raw)
    _, _, c, d, e, _, _ = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    eligible = frame.loc[~frame.user_id.map(group_held_out)]
    at = eligible.timestamp
    syn = {"train": eligible.loc[at < c], "calibration": eligible.loc[(at >= c) & (at < d)],
           "validation": eligible.loc[(at >= d) & (at < e)]}
    hb = handbook_development(handbook_v4())
    tf_all = tabformer_v4()
    tf_dev = tf_all.loc[tf_all.user_id.map(p5.tf_group).isin([1, 2])]
    tf_val = tf_dev.loc[(tf_dev.timestamp >= p5.TF_CAL_END) & (tf_dev.timestamp < p5.TF_VAL_END)]
    sim_raw = sim8.simulate(SIM_DEV["n_wallets"], SIM_DEV["seed"], SIM_DEV["prefix"], sim8.DEV_KINDS,
                            ranges=DEV_RANGES, start=SIM_DEV["start"])
    sim_all = replay_v4(sim_raw)
    validation = {"synthetic": syn["validation"], "handbook": hb["validation"], "tabformer": tf_val,
                  "simulation": sim_all.loc[sim_all.user_id.map(p5.sim_group) == 4]}
    return validation, {"synthetic_sha256": fingerprint(raw), "simulation_sha256": fingerprint(sim_raw)}


def phase7_item():
    lock = json.loads((PHASE7 / "frozen.json").read_text(encoding="utf-8"))
    payload = (PHASE7 / "frozen.joblib").read_bytes()
    if sha256(payload).hexdigest() != lock["state_sha256"]:
        raise RuntimeError("Phase 7 frozen state changed")
    return joblib.load(BytesIO(payload))


def phase7_actions(frame, main, item):
    previous = guard7.FANOUT_EXPOSURE
    try:
        return p7.candidate_actions(frame, main, item)[:2]
    finally:
        guard7.FANOUT_EXPOSURE = previous


def references(validation):
    refs, existing = p7.references(validation)
    main, _ = p6.main_model()
    item = phase7_item()
    refs["phase7"] = {}
    for domain, frame in validation.items():
        block, review = phase7_actions(frame, main, item)
        refs["phase7"][domain] = p7.friction_outcome(frame, block, review)
    return refs, existing


def gates(result, refs):
    passed, ceilings = p5.gates(result, refs)
    latest = refs["phase7"]
    passed["G6_fraud_allowed"] = all(result[d]["overall"]["fraud_allowed"] <= latest[d]["overall"]["fraud_allowed"]
                                     for d in result)
    passed["G5_review_friction"] = (sum(result[d]["overall"]["review_legitimate"] for d in result)
                                    <= sum(latest[d]["overall"]["review_legitimate"] for d in result))
    return passed, ceilings


def scores(frame, main, spec):
    probability, risk, _ = p5.candidate_scores(main, frame)
    return probability, risk, p7.specialist_scores(spec, frame)


def develop(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = study_inputs()
    validation, fingerprints = development_data()
    print("validation rows", {d: len(v) for d, v in validation.items()}, flush=True)
    refs, _ = references(validation)
    main, _ = p6.main_model()
    spec = p7.specialist_phase6()
    base = {d: scores(f, main, spec) for d, f in validation.items()}
    groups = {d: f.groupby("fraud_type").indices for d, f in validation.items()}
    trials, best = [], None
    for constants in CONSTANT_GRID:
        previous = guard.configure(**constants)
        masks = {d: guard.Masks(f, FEATURES, base[d][0]) for d, f in validation.items()}
        for threshold, spec_threshold, floor in product(MAIN_GRID, SPEC_GRID, FLOOR_GRID):
            result = {}
            for d, frame in validation.items():
                block, review = masks[d].actions(base[d][1], threshold, base[d][2], spec_threshold, floor)
                result[d] = p7.friction_outcome(frame, block, review, groups[d])
            passed, ceilings = gates(result, refs)
            key = (tuple(not passed[g] for g in GATES), p7.mean_cost(result), -threshold)
            trial = {**constants, "threshold": threshold, "specialist_threshold": spec_threshold, "review_floor": floor,
                     "gates": passed, "cost7_per_1000": p7.mean_cost(result)}
            trials.append(trial)
            if best is None or key < best[0]:
                best = (key, trial, result)
        guard.configure(**previous)
    key, trial, result = best
    print("chosen", trial, flush=True)
    frozen = {**trial, "specialist": vars(spec), "guard_version": guard.VERSION}
    payload = {"created_utc": datetime.now(timezone.utc).isoformat(), "fingerprints": fingerprints,
               "validation_rows": {d: p5.describe(v) for d, v in validation.items()}, "references": refs,
               "ceilings": ceilings, "trials": trials, "chosen": trial, "chosen_outcome": result, "gate_order": GATES,
               "sim_dev": SIM_DEV, "main_model": "Phase 5 frozen B (unchanged)", "specialist": "Phase 6 (unchanged)",
               "superseded": {"phase8-20261119-dev-v1-superseded": "no S10B; known-merchant card testing 70 vs Phase 7 87"}}
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(frozen, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"), "sources": sources})


def study_inputs():
    names = ["src/features.py", "src/risk_engine.py", "src/research_data.py", "src/model_evaluation.py",
             "src/phase4_study.py", "src/external_data.py", "src/synthetic.py", "app/schemas.py", "data/generate_dataset.py",
             *(f"src/phase5/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "tabformer.py", "study.py")),
             *(f"src/phase6/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "study.py")),
             *(f"src/phase7/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "study.py")),
             *(f"src/phase8/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "study.py"))]
    return {n: digest(ROOT / n) for n in names}


CONSTANT_KEYS = ("CADENCE_2M", "ALLOW_EXPOSURE", "SPIKE_FEATURE", "ENUM_RISK")


def candidate_actions(frame, main, item, overrides=None):
    previous = guard.configure(**{**{k: item[k] for k in CONSTANT_KEYS}, **(overrides or {})})
    try:
        probability, risk, specialist = scores(frame, main, SimpleNamespace(**item["specialist"]))
        block, review = guard.Masks(frame, FEATURES, probability).actions(
            risk, item["threshold"], specialist, item["specialist_threshold"], item["review_floor"])
        return block, review, np.maximum(risk, specialist), probability, specialist
    finally:
        guard.configure(**previous)


def final_sets():
    sets = {}
    raw = cohort(SYN_FINAL, "P8FINAL")
    cutoff = pd.Timestamp(SYN_FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    frame = replay_v4(raw)
    sets["synthetic_fresh"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    frame = replay_v4(raw.assign(amount=(raw.amount * p5.AMOUNT_SHIFT).round(2)))
    sets["synthetic_amount_shift"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    tf = tabformer_v4()
    fresh = tf.loc[tf.user_id.map(p5.tf_group).eq(TF_FINAL_GROUP)]
    sets["tabformer_fresh_customers_2019"] = fresh.loc[fresh.timestamp.ge(p5.TF_VAL_END)].reset_index(drop=True)
    sim_raw = sim8.simulate(SIM_FINAL["n_wallets"], SIM_FINAL["seed"], SIM_FINAL["prefix"],
                            (*sim8.DEV_KINDS, *sim8.FINAL_ONLY_V8), ranges=FINAL_RANGES, start=SIM_FINAL["start"])
    s = replay_v4(sim_raw)
    sets["simulation_fresh"] = s.loc[s.fraud_type.ne("NONE")].reset_index(drop=True)
    sets["simulation_fresh_history"] = s.loc[s.fraud_type.eq("NONE")].reset_index(drop=True)
    sets["stress_original_known"] = stress_frame()
    sets["stress_variations_fresh"] = stress_variations(STRESS_SEED)
    hb = handbook_test(handbook_v4())
    sets["handbook_previously_observed"] = hb.loc[hb.fraud_type.isin(HB_TRAIN_TYPES)].reset_index(drop=True)
    return sets, {"synthetic_fresh_sha256": fingerprint(raw), "simulation_fresh_sha256": fingerprint(sim_raw)}


ABLATIONS = {"no_s10_enumeration": {"CADENCE_2M": 10 ** 6, "SLOW_ENUM_10M": 10 ** 6}, "no_s10b": {"ENUM_RISK": 2.0},
             "no_allow_tier": {"ALLOW_EXPOSURE": 0.0}, "no_r4_cap": {"SMALL_TRANSFER_RATIO": -1.0},
             "spike_72h_only": {"SPIKE_FEATURE": "seq_spikes_72h"}}


def evaluate(args):
    out = args.output.resolve()
    lock = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    payload = (out / "frozen.joblib").read_bytes()
    if (lock["state_sha256"] != sha256(payload).hexdigest() or lock["sources"] != study_inputs()
            or lock["development_sha256"] != digest(out / "development.json")):
        raise RuntimeError("Frozen local experiment or code changed")
    frozen = joblib.load(BytesIO(payload))
    main, frozen5 = p6.main_model()
    frozen6, spec6 = p7.phase6_state(), p7.specialist_phase6()
    item7 = phase7_item()
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    sets, fingerprints = final_sets()
    _, existing = p6.references({})
    results, raw = {}, {}
    for name, frame in sets.items():
        results[name], raw[name] = {}, {}
        groups = frame.groupby("fraud_type").indices
        for model, bundle in existing.items():
            values, block, review = p5.existing_actions(bundle, frame)
            results[name][model] = {**p7.friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, values["hybrid"])}
            raw[name][model] = (values["hybrid"], block)
        probability, risk, _ = p5.candidate_scores(main, frame)
        block, review = p5.Masks(frame, probability).actions(risk, frozen5["threshold"])
        results[name]["phase5"] = {**p7.friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, risk)}
        raw[name]["phase5"] = (risk, block)
        block, review = p7.phase6_actions(frame, main, spec6, frozen6)
        score6 = np.maximum(risk, p7.specialist_scores(spec6, frame))
        results[name]["phase6"] = {**p7.friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, score6)}
        raw[name]["phase6"] = (score6, block)
        block, review = phase7_actions(frame, main, item7)
        results[name]["phase7"] = {**p7.friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, score6)}
        raw[name]["phase7"] = (score6, block)
        block, review, score, prob, spec = candidate_actions(frame, main, frozen)
        results[name]["phase8"] = {**p7.friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, score),
                                   "probability": p5.ranking(frame, prob, prob),
                                   "specialist_probability": p5.ranking(frame, spec, spec),
                                   "calibration_bands": p7.bands(frame, spec)}
        raw[name]["phase8"] = (score, block)
        print(name, {m: (r["overall"]["block_tp"], r["overall"]["block_fp"], r["overall"]["review_fraud"],
                         r["overall"]["review_legitimate"], r["overall"]["fraud_allowed"])
                     for m, r in results[name].items()}, flush=True)
    results["ablations"] = {
        label: {s: p7.friction_outcome(sets[s], *candidate_actions(sets[s], main, frozen, overrides)[:2])["overall"]
                for s in ("synthetic_fresh", "simulation_fresh", "handbook_previously_observed")}
        for label, overrides in ABLATIONS.items()}
    intervals = {s: {f"phase8_vs_{m}": p5.bootstrap(sets[s], raw[s][m], raw[s]["phase8"])
                     for m in ("reference", "phase4", "phase7")}
                 for s in ("synthetic_fresh", "tabformer_fresh_customers_2019", "simulation_fresh", "synthetic_amount_shift")}
    version = export_bundle(out / "candidate", frozen)
    write_json(out / "evaluation.json", {
        "fingerprints": fingerprints, "sets": {k: p5.describe(v) for k, v in sets.items()}, "results": results,
        "bootstrap": intervals, "candidate_version": version,
        "candidate_hashes": {p.name: digest(p) for p in sorted((out / "candidate").iterdir())},
        "syn_final": SYN_FINAL, "sim_final": SIM_FINAL, "stress_seed": STRESS_SEED, "tabformer_group": TF_FINAL_GROUP})
    print(f"Phase 8 evaluation complete; candidate {version}", flush=True)


def export_bundle(path, frozen):
    shutil.copytree(PHASE7 / "candidate", path)
    (path / "phase7_guard.json").unlink()
    (path / "phase7_specialist.joblib").rename(path / "phase8_specialist.joblib")
    policy = json.loads((path / "decision_policy.json").read_text(encoding="utf-8"))
    policy["block_threshold"] = frozen["threshold"]
    write_json(path / "decision_policy.json", policy)
    write_json(path / "phase8_guard.json", {
        "guard_version": guard.VERSION, "threshold": frozen["threshold"],
        "specialist_threshold": frozen["specialist_threshold"], "review_floor": frozen["review_floor"],
        "constants": {k: frozen[k] for k in CONSTANT_KEYS}, "rules": guard.RULES,
        "sequence_features": SEQUENCE_FEATURES_V4, "specialist_feature_order": frozen["specialist"]["order"],
        "specialist_sha256": digest(path / "phase8_specialist.joblib")})
    write_manifest(path)
    return load_artifacts(path)[1]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("develop", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"develop": develop, "evaluate": evaluate}[arguments.action](arguments)
