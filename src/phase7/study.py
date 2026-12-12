"""Phase 7 study: guard v3, specialist choice, friction-aware gated selection, one fresh final.

  python -m src.phase7.study develop  --output models/research/phase7-<date>
  python -m src.phase7.study evaluate --output models/research/phase7-<date>

Predeclared friction-aware cost per 1,000 payments (mean over the four domains):
  $8 x false blocks + $1.60 x legitimate reviews (a review costs one fifth of a false block)
  + amount of fraud allowed + 10% of the amount of fraud reviewed.
Sensitivity at review costs of $0.80 and $4.00 is reported, not used for selection.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from itertools import groupby
import json
from pathlib import Path
import shutil
from time import perf_counter
import tracemalloc
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd

from src.external_data import PROCESSED, handbook_to_wallet_schema, load_handbook
from src.features import AUTH_FEATURE_ORDER, can_learn
from src.model_artifacts import load_artifacts, write_manifest
from src.model_evaluation import FPR_BUDGET
from src.phase4_study import HB_TRAIN_TYPES, handbook_development, handbook_frame, handbook_test, platt
from src.phase5 import study as p5
from src.phase5 import tabformer
from src.phase5.sequence import target_of
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.phase6 import decision as guard6
from src.phase6 import study as p6
from src.phase6.sequence import SEQUENCE_FEATURES_V2
from src.phase7 import decision as guard
from src.phase7 import simulation as sim7
from src.phase7.sequence import SEQUENCE_FEATURES_V3, SequenceStateV3
from src.research_data import DEVELOPMENT, FINAL_WARMUP_DAYS, chronological_cutoffs, cohort, fingerprint, group_held_out, replay
from src.risk_engine import FLAG_THRESHOLD, MODEL_DIR, fraud_probability, risky_authentication, rule_heuristic_score, takeover_pattern
from src.validate_models import digest

ROOT = MODEL_DIR.parent
PHASE6 = ROOT / "models" / "research" / "phase6-20261119"
FEATURES = [*AUTH_FEATURE_ORDER, "session_verified", *SEQUENCE_FEATURES_V3]
SPEC6_ORDER = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V2]
SPEC7_ORDER = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V3]
MAIN_GRID = (.6, .65, .7, .75, .8, .85)
SPEC_GRID = (.6, .7, .8, .9)
FLOOR_GRID = (0.0, .02, .05, .1, .2)
EXPOSURE_GRID = (.5, 1.0)          # dev v3: S2 exposure limit searched (v2 fixed .5)
REVIEW_COST, REVIEW_COSTS_SENSITIVITY = 1.6, (.8, 4.0)
SIM_DEV = {"n_wallets": 3400, "seed": 71039, "prefix": "SIM7DEV", "start": "2026-03-01"}
SIM_FINAL = {"n_wallets": 2400, "seed": 104729, "prefix": "SIM7FIN", "start": "2028-02-01"}
SYN_FINAL = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012, "start_date": "2028-03-01", "seed": 1200457}
STRESS_SEED, DEGRADE_SEED, DEGRADE_SHARE = 20290202, 7171, .05
GATES = ("G1_security", "G2_false_blocks", "G6_fraud_allowed", "G4_synthetic", "G3_handbook", "G5_review_friction")
write_json = p5.write_json


# --- Data ------------------------------------------------------------------

def sequence_pass(replayed, raw):
    lookup = raw.set_index("transaction_id")[["channel", "device_id", "merchant_id", "recipient_id", "recipient_age_days"]]
    rows = pd.concat([replayed.reset_index(drop=True), lookup.loc[replayed.transaction_id].reset_index(drop=True)], axis=1)
    states, output = {}, []
    for _, batch in groupby(rows.to_dict("records"), key=lambda row: row["timestamp"]):
        pending = []
        for row in batch:
            state = states.setdefault(row["user_id"], SequenceStateV3())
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


def replay_v3(raw):
    return sequence_pass(replay(raw), raw.fillna(""))


def cached(name, build):
    path = PROCESSED / f"phase7_{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    frame = build()
    frame.to_parquet(path, index=False)
    return frame


def handbook_v3():
    def build():
        raw, _ = load_handbook()
        return sequence_pass(handbook_frame()[0], handbook_to_wallet_schema(raw))
    return cached("handbook", build)


def tabformer_v3():
    def build():
        raw = tabformer.to_wallet_schema(tabformer.load_raw())
        return replay_v3(raw.loc[raw.user_id.map(p5.tf_group).isin([1, 2, 4])])
    return cached("tabformer", build)


def development_data():
    raw = cohort(DEVELOPMENT, "DEV")
    frame = replay_v3(raw)
    _, _, c, d, e, _, _ = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    eligible = frame.loc[~frame.user_id.map(group_held_out)]
    at = eligible.timestamp
    syn = {"train": eligible.loc[at < c], "calibration": eligible.loc[(at >= c) & (at < d)],
           "validation": eligible.loc[(at >= d) & (at < e)]}
    hb = handbook_development(handbook_v3())
    tf_all = tabformer_v3()
    tf_dev = tf_all.loc[tf_all.user_id.map(p5.tf_group).isin([1, 2])]
    at = tf_dev.timestamp
    tf = {"train": tf_dev.loc[at < p5.TF_FIT_END], "calibration": tf_dev.loc[(at >= p5.TF_FIT_END) & (at < p5.TF_CAL_END)],
          "validation": tf_dev.loc[(at >= p5.TF_CAL_END) & (at < p5.TF_VAL_END)]}
    sim_raw = sim7.simulate(SIM_DEV["n_wallets"], SIM_DEV["seed"], SIM_DEV["prefix"], sim7.DEV_KINDS,
                            ranges=DEV_RANGES, start=SIM_DEV["start"])
    sim_all = replay_v3(sim_raw)
    group = sim_all.user_id.map(p5.sim_group)
    sim = {"train": sim_all.loc[group <= 2], "calibration": sim_all.loc[group == 3], "validation": sim_all.loc[group == 4]}
    return ({"synthetic": syn, "handbook": {k: hb[k] for k in ("train", "calibration", "validation")}, "tabformer": tf,
             "simulation": sim}, {"synthetic_sha256": fingerprint(raw), "simulation_sha256": fingerprint(sim_raw)})


# --- Models and policies ---------------------------------------------------

def phase6_state():
    lock = json.loads((PHASE6 / "frozen.json").read_text(encoding="utf-8"))
    payload = (PHASE6 / "frozen.joblib").read_bytes()
    if sha256(payload).hexdigest() != lock["state_sha256"]:
        raise RuntimeError("Phase 6 frozen state changed")
    return joblib.load(BytesIO(payload))


def specialist_phase6():
    state = phase6_state()
    return SimpleNamespace(xgb=state["specialist"]["xgb"], probability=state["specialist"]["probability"], order=SPEC6_ORDER)


def fit_specialist(data, hb_weight=1.0):
    base = len(data["synthetic"]["train"])
    weights = {"synthetic": 1.0, "handbook": hb_weight, "tabformer": .25, "simulation": .25}
    train = pd.concat([data[d]["train"] for d in data], ignore_index=True)
    w = np.concatenate([np.full(len(data[d]["train"]), weights[d] * base / len(data[d]["train"])) for d in data])
    config = joblib.load(BytesIO((p6.PHASE4 / "frozen.joblib").read_bytes()))["xgb_config"]
    model = p5.fit_xgb_order(train, w, config, SPEC7_ORDER)
    cal = pd.concat([data[d]["calibration"] for d in data], ignore_index=True)
    cw = np.concatenate([np.full(len(data[d]["calibration"]), len(cal) / len(data[d]["calibration"]) / len(data)) for d in data])
    probability = platt(model.predict(cal[SPEC7_ORDER].to_numpy(np.float32), output_margin=True), cal.is_fraud, cw)
    return SimpleNamespace(xgb=model, probability=probability, order=SPEC7_ORDER)


def specialist_scores(spec, frame):
    return fraud_probability(spec.xgb.predict(frame[spec.order].to_numpy(np.float32), output_margin=True), spec.probability)


def prepare(frame, main, spec):
    probability, risk, _ = p5.candidate_scores(main, frame)
    return {"probability": probability, "risk": risk, "specialist": specialist_scores(spec, frame),
            "masks": guard.Masks(frame, FEATURES, probability), "groups": frame.groupby("fraud_type").indices}


def friction_outcome(frame, block, review, groups=None):
    y = frame.is_fraud.to_numpy(bool)
    amount = frame.amount.to_numpy(float)
    allow = ~block & ~review
    base = p5.policy_outcome(frame, block, review)
    legit = max((~y).sum(), 1)
    base.update({
        "legitimate_allowed": int((allow & ~y).sum()), "fraud_allowed": int((allow & y).sum()),
        "fraud_allowed_rate": float((allow & y).sum() / max(y.sum(), 1)),
        "legitimate_review_per_10k": 1e4 * (review & ~y).sum() / legit,
        "customer_friction_rate": float(((block | review) & ~y).sum() / legit),
        "review_to_block_ratio": float(review.sum() / max(block.sum(), 1)),
        "fraud_amount_allowed": float(amount[allow & y].sum()), "fraud_amount_reviewed": float(amount[review & y].sum()),
    })
    for name, cost in (("cost7", REVIEW_COST), *((f"cost7_review_{c}", c) for c in REVIEW_COSTS_SENSITIVITY)):
        base[name] = float(8 * (block & ~y).sum() + cost * (review & ~y).sum() + amount[allow & y].sum()
                           + .1 * amount[review & y].sum())
    return {"overall": base, "by_type": p5.by_type(frame, block, review, groups)}


def phase6_actions(frame, main, spec6, frozen6):
    probability, risk, _ = p5.candidate_scores(main, frame)
    records = frame[[*AUTH_FEATURE_ORDER, "session_verified", *SEQUENCE_FEATURES_V2]].to_dict("records")
    masks = guard6.Masks(records, probability, frame[[*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V2]].to_numpy(float))
    return masks.actions(risk, frozen6["threshold"], specialist_scores(spec6, frame), frozen6["specialist_threshold"])


def references(validation):
    outputs, existing = p6.references(validation)
    main, _ = p6.main_model()
    frozen6, spec6 = phase6_state(), specialist_phase6()
    outputs["phase6"] = {}
    for domain, frame in validation.items():
        block, review = phase6_actions(frame, main, spec6, frozen6)
        outputs["phase6"][domain] = friction_outcome(frame, block, review)
    for name in outputs:                         # friction fields for every reference
        for domain, frame in validation.items():
            if "fraud_allowed" not in outputs[name][domain]["overall"]:
                o = outputs[name][domain]["overall"]
                o["fraud_allowed"] = o["allow_fraud"]
                o["legitimate_reviews"] = o["review_legitimate"]
    return outputs, existing


def gates(result, refs):
    passed, ceilings = p5.gates(result, refs)
    p6ref = refs["phase6"]
    passed["G6_fraud_allowed"] = all(result[d]["overall"]["fraud_allowed"] <= p6ref[d]["overall"]["fraud_allowed"]
                                     for d in result)
    passed["G5_review_friction"] = (sum(result[d]["overall"]["review_legitimate"] for d in result)
                                    <= sum(p6ref[d]["overall"]["review_legitimate"] for d in result))
    return passed, ceilings


def mean_cost(result, key="cost7"):
    return float(np.mean([result[d]["overall"][key] / result[d]["overall"]["rows"] * 1000 for d in result]))


def develop(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = study_inputs()
    data, fingerprints = development_data()
    validation = {d: data[d]["validation"] for d in data}
    print("development rows", {d: {k: len(v) for k, v in data[d].items()} for d in data}, flush=True)
    refs, _ = references(validation)
    main, _ = p6.main_model()
    variants = {"V7a_guard3_phase6_specialist": specialist_phase6(), "V7b_guard3_retrained_specialist": fit_specialist(data)}
    summary, chosen = {}, None
    for name, spec in variants.items():
      for exposure in EXPOSURE_GRID:
        guard.FANOUT_EXPOSURE = exposure
        prepared = {d: prepare(validation[d], main, spec) for d in validation}
        best = None
        label = f"{name}_exposure{exposure}"
        for threshold in MAIN_GRID:
            for spec_threshold in SPEC_GRID:
                for floor in FLOOR_GRID:
                    result = {}
                    for d, frame in validation.items():
                        pr = prepared[d]
                        block, review = pr["masks"].actions(pr["risk"], threshold, pr["specialist"], spec_threshold, floor)
                        result[d] = friction_outcome(frame, block, review, pr["groups"])
                    passed, ceilings = gates(result, refs)
                    key = (tuple(not passed[g] for g in GATES), mean_cost(result), -threshold)
                    if best is None or key < best[0]:
                        best = (key, threshold, spec_threshold, floor, passed, result)
        key, threshold, spec_threshold, floor, passed, result = best
        summary[label] = {"threshold": threshold, "specialist_threshold": spec_threshold, "review_floor": floor,
                          "fanout_exposure": exposure, "specialist_name": name,
                         "gates": passed, "cost7_per_1000": mean_cost(result),
                         "cost_sensitivity": {k: mean_cost(result, k) for k in result["synthetic"]["overall"]
                                              if k.startswith("cost7_review_")},
                         "outcome": result}
        print(label, threshold, spec_threshold, floor, passed, round(summary[label]["cost7_per_1000"], 1), flush=True)
        rank = (*key[:2], label)
        if chosen is None or rank < chosen[0]:
            chosen = (rank, label)
    guard.FANOUT_EXPOSURE = .5
    keys = ("threshold", "specialist_threshold", "review_floor", "fanout_exposure")
    name = chosen[1]
    frozen = {"name": name, **{k: summary[name][k] for k in keys},
              "specialist": vars(variants[summary[name]["specialist_name"]]),
              "alternatives": {n: {**{k: summary[n][k] for k in keys},
                                   "specialist": vars(variants[summary[n]["specialist_name"]])}
                               for n in summary if n != name}}
    reference_costs = {m: mean_cost({d: friction_outcome_from(refs[m][d]) for d in refs[m]}) for m in refs}
    payload = {"created_utc": datetime.now(timezone.utc).isoformat(), "fingerprints": fingerprints,
               "partitions": {d: {k: p5.describe(v) for k, v in data[d].items()} for d in data},
               "references": refs, "reference_cost7_per_1000": reference_costs, "ceilings": ceilings,
               "variants": summary, "chosen": name, "gate_order": GATES, "guard_constants": guard_constants(),
               "sim_dev": SIM_DEV, "review_cost": REVIEW_COST,
               "superseded": {"phase7-20261119-dev-v1-superseded": "velocity baseline absorbed ongoing attack attempts; "
                                                                   "G1 failed on known-merchant card testing",
                              "phase7-20261119-dev-v2-superseded": "matured baseline fixed; G1 still failed (86/203 vs "
                                                                   "serving 150) and donation blocks remained via the "
                                                                   "S2 exposure limit"}}
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(frozen, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"), "sources": sources})
    print(f"Frozen {name}: main {frozen['threshold']}, specialist {frozen['specialist_threshold']}, "
          f"review floor {frozen['review_floor']}", flush=True)


def friction_outcome_from(item):
    """Cost for reference outcomes that lack amount detail (uses available counts only)."""
    o = item["overall"]
    o.setdefault("cost7", float(8 * o["block_fp"] + REVIEW_COST * o["review_legitimate"]))
    return item


def guard_constants():
    names = ("PROBE_COUNT", "MIN_TRANSFER", "FANOUT_PRIOR_NEW_PAYEES", "VELOCITY_EXCESS", "CONFIDENT_PROBABILITY",
             "MIN_HISTORY", "TRUSTED_NEW_PAYEE_RATIO", "ESCALATION", "ESCALATION_RATIO", "SPIKE_RATIO", "SPIKE_SPECIALIST",
             "FANOUT_EXPOSURE", "CNP_BURST", "CNP_TINY", "CNP_CV", "CNP_EXCESS", "EARLY_CNP_BURST", "EARLY_CNP_EXCESS",
             "EARLY_CNP_RISK", "SPIKE_BLOCK_SPECIALIST",
             "REPEAT_CV", "REPEAT_CAP", "REPEAT_RATIO")
    return {n: getattr(guard, n) for n in names}


def study_inputs():
    names = ["src/features.py", "src/risk_engine.py", "src/research_data.py", "src/model_evaluation.py",
             "src/phase4_study.py", "src/external_data.py", "src/synthetic.py", "app/schemas.py", "data/generate_dataset.py",
             *(f"src/phase5/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "tabformer.py", "study.py")),
             *(f"src/phase6/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "study.py")),
             *(f"src/phase7/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "study.py"))]
    return {n: digest(ROOT / n) for n in names}


# --- Final -----------------------------------------------------------------

def final_sets():
    sets = {}
    raw = cohort(SYN_FINAL, "P7FINAL")
    cutoff = pd.Timestamp(SYN_FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    frame = replay_v3(raw)
    sets["synthetic_fresh"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    frame = replay_v3(raw.assign(amount=(raw.amount * p5.AMOUNT_SHIFT).round(2)))
    sets["synthetic_amount_shift"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    tf = tabformer_v3()
    fresh = tf.loc[tf.user_id.map(p5.tf_group).eq(4)]
    sets["tabformer_fresh_customers_2019"] = fresh.loc[fresh.timestamp.ge(p5.TF_VAL_END)].reset_index(drop=True)
    sim_raw = sim7.simulate(SIM_FINAL["n_wallets"], SIM_FINAL["seed"], SIM_FINAL["prefix"],
                            (*sim7.DEV_KINDS, *sim7.FINAL_ONLY_V7), ranges=FINAL_RANGES, start=SIM_FINAL["start"])
    s = replay_v3(sim_raw)
    sets["simulation_fresh"] = s.loc[s.fraud_type.ne("NONE")].reset_index(drop=True)
    sets["simulation_fresh_history"] = s.loc[s.fraud_type.eq("NONE")].reset_index(drop=True)
    sets["stress_original_known"] = sim7.stress_frame()
    sets["stress_variations_fresh"] = sim7.stress_variations(STRESS_SEED)
    hb = handbook_test(handbook_v3())
    sets["handbook_previously_observed"] = hb.loc[hb.fraud_type.isin(HB_TRAIN_TYPES)].reset_index(drop=True)
    return sets, {"synthetic_fresh_sha256": fingerprint(raw), "simulation_fresh_sha256": fingerprint(sim_raw)}


def candidate_actions(frame, main, item, *, masks_frame=None):
    spec = SimpleNamespace(**item["specialist"])
    guard.FANOUT_EXPOSURE = item["fanout_exposure"]
    pr = prepare(masks_frame if masks_frame is not None else frame, main, spec)
    block, review = pr["masks"].actions(pr["risk"], item["threshold"], pr["specialist"], item["specialist_threshold"],
                                        item["review_floor"])
    return block, review, pr


def evaluate(args):
    out = args.output.resolve()
    lock = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    payload = (out / "frozen.joblib").read_bytes()
    if (lock["state_sha256"] != sha256(payload).hexdigest() or lock["sources"] != study_inputs()
            or lock["development_sha256"] != digest(out / "development.json")):
        raise RuntimeError("Frozen local experiment or code changed")
    frozen = joblib.load(BytesIO(payload))
    main, frozen5 = p6.main_model()
    frozen6, spec6 = phase6_state(), specialist_phase6()
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    sets, fingerprints = final_sets()
    _, existing = p6.references({})
    results, raw = {}, {}
    for set_name, frame in sets.items():
        results[set_name], raw[set_name] = {}, {}
        groups = frame.groupby("fraud_type").indices
        for name, bundle in existing.items():
            values, block, review = p5.existing_actions(bundle, frame)
            results[set_name][name] = {**friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, values["hybrid"]),
                                       "probability": p5.ranking(frame, values["xgb"], values["xgb"])}
            raw[set_name][name] = (values["hybrid"], block)
        probability, risk, _ = p5.candidate_scores(main, frame)
        block, review = p5.Masks(frame, probability).actions(risk, frozen5["threshold"])
        results[set_name]["phase5"] = {**friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, risk)}
        raw[set_name]["phase5"] = (risk, block)
        block, review = phase6_actions(frame, main, spec6, frozen6)
        s6 = specialist_scores(spec6, frame)
        results[set_name]["phase6"] = {**friction_outcome(frame, block, review, groups),
                                       "ranking": p5.ranking(frame, np.maximum(risk, s6))}
        raw[set_name]["phase6"] = (np.maximum(risk, s6), block)
        for name, item in (("phase7", frozen), *((f"alt_{k}", v) for k, v in frozen["alternatives"].items())):
            block, review, pr = candidate_actions(frame, main, item)
            score = np.maximum(pr["risk"], pr["specialist"])
            results[set_name][name] = {**friction_outcome(frame, block, review, groups), "ranking": p5.ranking(frame, score),
                                       "probability": p5.ranking(frame, pr["probability"], pr["probability"]),
                                       "specialist_probability": p5.ranking(frame, pr["specialist"], pr["specialist"]),
                                       "calibration_bands": bands(frame, pr["specialist"])}
            raw[set_name][name] = (score, block)
        print(set_name, {m: (r["overall"]["block_tp"], r["overall"]["block_fp"], r["overall"]["review_fraud"],
                             r["overall"]["review_legitimate"], r["overall"]["fraud_allowed"])
                         for m, r in results[set_name].items() if not m.startswith("alt")}, flush=True)
    results["ablations"] = ablations(sets, main, frozen)
    results["degraded_inputs"] = degraded(sets["synthetic_fresh"], main, frozen)
    intervals = {s: {f"phase7_vs_{m}": p5.bootstrap(sets[s], raw[s][m], raw[s]["phase7"])
                     for m in ("reference", "phase4", "phase5", "phase6")}
                 for s in ("synthetic_fresh", "tabformer_fresh_customers_2019", "simulation_fresh", "synthetic_amount_shift")}
    operations = operational(frozen, main, sets["synthetic_fresh"])
    version = export_bundle(out / "candidate", frozen)
    write_json(out / "evaluation.json", {
        "fingerprints": fingerprints, "sets": {k: p5.describe(v) for k, v in sets.items()}, "results": results,
        "bootstrap": intervals, "operational": operations, "candidate_version": version,
        "candidate_hashes": {p.name: digest(p) for p in sorted((out / "candidate").iterdir())},
        "syn_final": SYN_FINAL, "sim_final": SIM_FINAL, "stress_seed": STRESS_SEED})
    print(f"Phase 7 evaluation complete; candidate {version}", flush=True)


def bands(frame, probability):
    y = frame.is_fraud.to_numpy(bool)
    output = []
    for low, high in ((0, .05), (.05, .2), (.2, .5), (.5, .8), (.8, 1.0001)):
        mask = (probability >= low) & (probability < high)
        if mask.any():
            output.append({"band": [low, min(high, 1.0)], "n": int(mask.sum()), "mean_probability": float(probability[mask].mean()),
                           "observed_fraud": float(y[mask].mean())})
    return output


def ablations(sets, main, frozen):
    """Each Phase 7 change switched off, on the frozen thresholds, by monkeypatching the guard constants."""
    output = {}
    switches = {
        "no_s2_refinement": ("CNP_TINY", 5.0),             # no-op switch; exposure -1 makes every fan-out block
        "no_s8b": ("EARLY_CNP_RISK", 2.0),
        "no_s8": ("CNP_BURST", 10 ** 6),
        "no_s9": ("SPIKE_BLOCK_SPECIALIST", 2.0),
        "no_r3": ("REPEAT_CV", -1.0),
    }
    for name, (constant, value) in switches.items():
        original = getattr(guard, constant)
        setattr(guard, constant, value)
        try:
            item = {**frozen, "fanout_exposure": -1.0} if name == "no_s2_refinement" else frozen
            output[name] = {s: friction_outcome(sets[s], *candidate_actions(sets[s], main, item)[:2])["overall"]
                            for s in ("synthetic_fresh", "simulation_fresh", "stress_variations_fresh", "tabformer_fresh_customers_2019")}
        finally:
            setattr(guard, constant, original)
    item = {**frozen, "review_floor": 0.0}
    output["no_review_agreement"] = {s: friction_outcome(sets[s], *candidate_actions(sets[s], main, item)[:2])["overall"]
                                     for s in ("synthetic_fresh", "simulation_fresh", "tabformer_fresh_customers_2019")}
    return output


def degraded(frame, main, frozen):
    """Missing signals: a random 5% of rows lose one sequence input (set to NaN).

    Missing main-model inputs already fail closed in serving (HTTP 503), so only
    guard-level sequence signals are degraded here.
    """
    rng = np.random.default_rng(DEGRADE_SEED)
    broken = frame.copy()
    rows = rng.random(len(frame)) < DEGRADE_SHARE
    columns = ["seq_velocity_excess", "seq_spike_ratio", "seq_recipient_age", "seq_amount_cv_10m"]
    for i in np.flatnonzero(rows):
        broken.at[i, rng.choice(columns)] = np.nan
    block, review, _ = candidate_actions(frame, main, frozen, masks_frame=broken)
    y = frame.is_fraud.to_numpy(bool)
    return {"degraded_rows": int(rows.sum()), "degraded_reviewed": int((review & rows).sum()),
            "degraded_blocked": int((block & rows).sum()), "degraded_allowed": int((~block & ~review & rows).sum()),
            "degraded_fraud": int((rows & y).sum()), "degraded_fraud_allowed": int((rows & y & ~block & ~review).sum())}


def operational(frozen, main, frame):
    from src.risk_engine import blend, normalize_anomaly_score
    spec = SimpleNamespace(**frozen["specialist"])
    rows = frame.iloc[np.linspace(0, len(frame) - 1, 500, dtype=int)].to_dict("records")
    timings, state = [], SequenceStateV3()
    t0 = pd.Timestamp("2031-01-01", tz="UTC")
    tracemalloc.start()
    for i, row in enumerate(rows):
        begin = perf_counter()
        ts = t0 + pd.Timedelta(minutes=i)
        seq = state.features(ts, row["amount"], "UPI_WALLET", "D", f"P{i % 9}", 400)
        state.record(ts, row["amount"], "UPI_WALLET", "D", f"P{i % 9}", learn=True, features=seq, recipient_age=400)
        x = np.array([[row[f] for f in AUTH_FEATURE_ORDER]], dtype=np.float32)
        p = fraud_probability(main.xgb.predict(x, output_margin=True), main.probability)[0]
        risk = blend(p, normalize_anomaly_score(main.iso.score_samples(x), main.anomaly)[0], rule_heuristic_score(row)[0])
        xs = np.array([[row[f] if f in AUTH_FEATURE_ORDER else seq[f] for f in spec.order]], dtype=np.float32)
        sp = fraud_probability(spec.xgb.predict(xs, output_margin=True), spec.probability)[0]
        f = {k: row[k] for k in (*AUTH_FEATURE_ORDER, "session_verified")}
        decision = guard.decide(f, seq, risk, p, frozen["threshold"], sp, frozen["specialist_threshold"], frozen["review_floor"])
        guard.explain(decision, f, seq, risk=risk, probability=p, specialist=sp)
        timings.append(1000 * (perf_counter() - begin))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"events": len(timings), "ms_p50": float(np.percentile(timings, 50)), "ms_p95": float(np.percentile(timings, 95)),
            "ms_p99": float(np.percentile(timings, 99)), "python_peak_bytes_500_events": peak}


def export_bundle(path, frozen):
    shutil.copytree(PHASE6 / "candidate", path)
    for name in ("phase6_guard.json", "phase6_specialist.joblib"):
        (path / name).unlink()
    policy = json.loads((path / "decision_policy.json").read_text(encoding="utf-8"))
    policy["block_threshold"] = frozen["threshold"]
    write_json(path / "decision_policy.json", policy)
    spec = frozen["specialist"]
    joblib.dump({"xgb": spec["xgb"], "probability": spec["probability"], "order": spec["order"]}, path / "phase7_specialist.joblib")
    write_json(path / "phase7_guard.json", {
        "guard_version": 7, "variant": frozen["name"], "threshold": frozen["threshold"],
        "specialist_threshold": frozen["specialist_threshold"], "review_floor": frozen["review_floor"],
        "fanout_exposure": frozen["fanout_exposure"],
        "constants": {**guard_constants(), "FANOUT_EXPOSURE": frozen["fanout_exposure"]}, "rules": guard.RULES, "sequence_features": SEQUENCE_FEATURES_V3,
        "specialist_feature_order": spec["order"], "specialist_sha256": digest(path / "phase7_specialist.joblib")})
    write_manifest(path)
    return load_artifacts(path)[1]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("develop", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"develop": develop, "evaluate": evaluate}[arguments.action](arguments)
