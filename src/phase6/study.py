"""Phase 6 study: guard v2 and a sequence-aware specialist, gated selection, one fresh final.

  python -m src.phase6.study develop  --output models/research/phase6-<date>
  python -m src.phase6.study evaluate --output models/research/phase6-<date>

Development: Phase 3 synthetic development cohort, Handbook development customers,
TabFormer development customers (hash groups 1-2) and a new development
simulation that includes the Phase 5 final-only scenario types. Final: a new
synthetic seed, TabFormer customers never used before (hash group 3), a new
simulation seed with four Phase 6 final-only types, and new stress variants.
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
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd

from src.external_data import PROCESSED, handbook_to_wallet_schema, load_handbook
from src.features import AUTH_FEATURE_ORDER, can_learn
from src.model_artifacts import FILES, MANIFEST, load_artifacts, write_manifest
from src.model_evaluation import FPR_BUDGET, RuleSignals
from src.phase4_study import HB_TRAIN_TYPES, bundles, handbook_development, handbook_frame, handbook_test, platt
from src.phase5 import study as p5
from src.phase5.sequence import target_of
from src.phase5.simulation import FINAL_RANGES, DEV_RANGES
from src.phase6 import decision as guard
from src.phase6 import simulation as sim6
from src.phase6.sequence import SEQUENCE_FEATURES_V2, SequenceStateV2
from src.phase5 import tabformer
from src.research_data import DEVELOPMENT, FINAL_WARMUP_DAYS, chronological_cutoffs, cohort, fingerprint, group_held_out, replay
from src.risk_engine import FLAG_THRESHOLD, MODEL_DIR, risky_authentication, rule_heuristic_score, takeover_pattern
from src.validate_models import digest

ROOT = MODEL_DIR.parent
PHASE4 = ROOT / "models" / "research" / "phase4-20261119" / "study"
PHASE5 = ROOT / "models" / "research" / "phase5-20261119"
SPEC_ORDER = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V2]
MAIN_GRID = np.round(np.arange(.50, .801, .025), 3)
SPEC_GRID = (None, .5, .6, .7, .8, .9, .95)
HB_WEIGHTS = (.5, 1.0)
SIM_DEV = {"n_wallets": 3400, "seed": 61027, "prefix": "SIM6DEV", "start": "2026-03-01"}
SIM_FINAL = {"n_wallets": 2100, "seed": 93301, "prefix": "SIM6FIN", "start": "2027-10-01"}
SYN_FINAL = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012, "start_date": "2027-09-01", "seed": 990127}
STRESS_SEED = 20280110
write_json = p5.write_json


def sequence_pass(replayed, raw):
    lookup = raw.set_index("transaction_id")[["channel", "device_id", "merchant_id", "recipient_id"]]
    rows = pd.concat([replayed.reset_index(drop=True),
                      lookup.loc[replayed.transaction_id].reset_index(drop=True)], axis=1)
    states, output = {}, []
    for _, batch in groupby(rows.to_dict("records"), key=lambda row: row["timestamp"]):
        pending = []
        for row in batch:
            state = states.setdefault(row["user_id"], SequenceStateV2())
            target = target_of(row["channel"], row["recipient_id"] or None, row["merchant_id"] or None)
            seq = state.features(row["timestamp"], row["amount"], row["channel"], row["device_id"], target)
            allowed = not (takeover_pattern(row) or risky_authentication(row)
                           or rule_heuristic_score(row)[0] >= FLAG_THRESHOLD)
            pending.append((state, row, target, seq, bool(row["session_verified"]) and allowed and can_learn(row)))
            output.append(seq)
        for state, row, target, seq, learn in pending:
            state.record(row["timestamp"], row["amount"], row["channel"], row["device_id"], target, learn=learn,
                         features=seq)
    return pd.concat([replayed.reset_index(drop=True), pd.DataFrame(output)], axis=1)


def replay_v2(raw):
    return sequence_pass(replay(raw), raw.fillna(""))


def cached(name, build):
    path = PROCESSED / f"phase6_{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    frame = build()
    frame.to_parquet(path, index=False)
    return frame


def handbook_v2():
    def build():
        raw, _ = load_handbook()
        return sequence_pass(handbook_frame()[0], handbook_to_wallet_schema(raw))
    return cached("handbook", build)


def tabformer_v2():
    def build():
        raw = tabformer.to_wallet_schema(tabformer.load_raw())
        return replay_v2(raw.loc[raw.user_id.map(p5.tf_group).isin([1, 2, 3])])
    return cached("tabformer", build)


def development_data():
    raw = cohort(DEVELOPMENT, "DEV")
    frame = replay_v2(raw)
    _, _, c, d, e, _, _ = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    eligible = frame.loc[~frame.user_id.map(group_held_out)]
    at = eligible.timestamp
    syn = {"train": eligible.loc[at < c], "calibration": eligible.loc[(at >= c) & (at < d)],
           "validation": eligible.loc[(at >= d) & (at < e)]}
    hb = handbook_development(handbook_v2())
    tf_all = tabformer_v2()
    tf_dev = tf_all.loc[tf_all.user_id.map(p5.tf_group).isin([1, 2])]
    at = tf_dev.timestamp
    tf = {"train": tf_dev.loc[at < p5.TF_FIT_END], "calibration": tf_dev.loc[(at >= p5.TF_FIT_END) & (at < p5.TF_CAL_END)],
          "validation": tf_dev.loc[(at >= p5.TF_CAL_END) & (at < p5.TF_VAL_END)]}
    sim_raw = sim6.simulate(SIM_DEV["n_wallets"], SIM_DEV["seed"], SIM_DEV["prefix"], sim6.DEV_KINDS,
                            ranges=DEV_RANGES, start=SIM_DEV["start"])
    sim_all = replay_v2(sim_raw)
    group = sim_all.user_id.map(p5.sim_group)
    sim = {"train": sim_all.loc[group <= 2], "calibration": sim_all.loc[group == 3], "validation": sim_all.loc[group == 4]}
    data = {"synthetic": syn, "handbook": {k: hb[k] for k in ("train", "calibration", "validation")},
            "tabformer": tf, "simulation": sim}
    return data, {"synthetic_sha256": fingerprint(raw), "simulation_sha256": fingerprint(sim_raw)}


def main_model():
    frozen = joblib.load(BytesIO((PHASE5 / "frozen.joblib").read_bytes()))
    lock = json.loads((PHASE5 / "frozen.json").read_text(encoding="utf-8"))
    if sha256((PHASE5 / "frozen.joblib").read_bytes()).hexdigest() != lock["state_sha256"]:
        raise RuntimeError("Phase 5 frozen state changed")
    return SimpleNamespace(**{k: frozen[k] for k in ("xgb", "iso", "order", "probability", "anomaly")}), frozen


def fit_specialist(data, hb_weight):
    base = len(data["synthetic"]["train"])
    weights = {"synthetic": 1.0, "handbook": hb_weight, "tabformer": .25, "simulation": .25}
    train = pd.concat([data[d]["train"] for d in data], ignore_index=True)
    w = np.concatenate([np.full(len(data[d]["train"]), weights[d] * base / len(data[d]["train"])) for d in data])
    config = joblib.load(BytesIO((PHASE4 / "frozen.joblib").read_bytes()))["xgb_config"]
    model = p5.fit_xgb_order(train, w, config, SPEC_ORDER)
    calibration = pd.concat([data[d]["calibration"] for d in data], ignore_index=True)
    cw = np.concatenate([np.full(len(data[d]["calibration"]), len(calibration) / len(data[d]["calibration"]) / len(data))
                         for d in data])
    probability = platt(model.predict(calibration[SPEC_ORDER].to_numpy(np.float32), output_margin=True),
                        calibration.is_fraud, cw)
    return SimpleNamespace(xgb=model, probability=probability, hb_weight=hb_weight)


def specialist_scores(spec, frame):
    from src.risk_engine import fraud_probability
    return fraud_probability(spec.xgb.predict(frame[SPEC_ORDER].to_numpy(np.float32), output_margin=True), spec.probability)


def prepare(frame, main, spec):
    probability, risk, _ = p5.candidate_scores(main, frame)
    records = frame[[*AUTH_FEATURE_ORDER, "session_verified", *SEQUENCE_FEATURES_V2]].to_dict("records")
    masks = guard.Masks(records, probability, frame[[*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES_V2]].to_numpy(float))
    return {"probability": probability, "risk": risk, "masks": masks,
            "specialist": specialist_scores(spec, frame) if spec is not None else None,
            "groups": frame.groupby("fraud_type").indices}


def outcome(frame, prepared, threshold, spec_threshold):
    block, review = prepared["masks"].actions(prepared["risk"], threshold, prepared["specialist"], spec_threshold)
    return {"overall": p5.policy_outcome(frame, block, review), "by_type": p5.by_type(frame, block, review, prepared["groups"])}, block, review


def references(validation):
    existing, _ = bundles()
    state4 = joblib.load(BytesIO((PHASE4 / "frozen.joblib").read_bytes()))
    existing["phase4"] = SimpleNamespace(xgb=state4["xgb"], iso=state4["iso"], order=AUTH_FEATURE_ORDER,
                                         probability=state4["probability"], anomaly=state4["anomaly"],
                                         threshold=state4["threshold"])
    output = p5.reference_outcomes(existing, validation)
    main, frozen5 = main_model()
    output["phase5"] = {}
    for domain, frame in validation.items():
        probability, risk, _ = p5.candidate_scores(main, frame)
        block, review = p5.Masks(frame, probability).actions(risk, frozen5["threshold"])
        output["phase5"][domain] = {"overall": p5.policy_outcome(frame, block, review),
                                    "by_type": p5.by_type(frame, block, review)}
    return output, existing


def develop(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = study_inputs()
    data, fingerprints = development_data()
    validation = {d: data[d]["validation"] for d in data}
    print("development rows", {d: {k: len(v) for k, v in data[d].items()} for d in data}, flush=True)
    refs, _ = references(validation)
    main, _ = main_model()
    variants = {"V1_guard2": None, **{f"V2_guard2_specialist_hb{w}": fit_specialist(data, w) for w in HB_WEIGHTS}}
    summary, chosen = {}, None
    for name, spec in variants.items():
        prepared = {d: prepare(validation[d], main, spec) for d in validation}
        best = None
        for threshold in MAIN_GRID:
            for spec_threshold in (SPEC_GRID if spec is not None else (None,)):
                result = {d: outcome(validation[d], prepared[d], threshold, spec_threshold)[0] for d in validation}
                passed, ceilings = p5.gates(result, refs)
                key = (tuple(not passed[g] for g in ("G1_security", "G2_false_blocks", "G3_handbook", "G4_synthetic")),
                       p5.legit_episode_blocks(result), p5.mean_cost(result), -threshold)
                if best is None or key < best[0]:
                    best = (key, threshold, spec_threshold, passed, result)
        key, threshold, spec_threshold, passed, result = best
        summary[name] = {"threshold": float(threshold), "specialist_threshold": spec_threshold, "gates": passed,
                         "legit_episode_blocks": p5.legit_episode_blocks(result),
                         "mean_cost_per_1000": p5.mean_cost(result), "outcome": result}
        print(name, threshold, spec_threshold, passed, summary[name]["legit_episode_blocks"],
              round(summary[name]["mean_cost_per_1000"], 1), flush=True)
        rank = (*key[:3], name)
        if chosen is None or rank < chosen[0]:
            chosen = (rank, name)
    name = chosen[1]
    spec = variants[name]
    frozen = {"name": name, "threshold": summary[name]["threshold"],
              "specialist_threshold": summary[name]["specialist_threshold"],
              "specialist": None if spec is None else {"xgb": spec.xgb, "probability": spec.probability,
                                                       "hb_weight": spec.hb_weight},
              "ablations": {n: {"threshold": summary[n]["threshold"], "specialist_threshold": summary[n]["specialist_threshold"],
                                "specialist": None if variants[n] is None else
                                {"xgb": variants[n].xgb, "probability": variants[n].probability}}
                            for n in variants if n != name}}
    payload = {"created_utc": datetime.now(timezone.utc).isoformat(), "fingerprints": fingerprints,
               "partitions": {d: {k: p5.describe(v) for k, v in data[d].items()} for d in data},
               "references": refs, "ceilings": ceilings, "variants": summary, "chosen": name,
               "guard_constants": guard_constants(), "sim_dev": SIM_DEV, "main_model": "Phase 5 frozen B (dev-trained)",
               "superseded": "phase6-20261119-dev-v1-superseded"}
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(frozen, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"), "sources": sources})
    print(f"Frozen {name} (main {frozen['threshold']}, specialist {frozen['specialist_threshold']})", flush=True)


def guard_constants():
    names = ("PROBE_COUNT", "MIN_TRANSFER", "FANOUT_PRIOR_NEW_PAYEES", "VELOCITY_EXCESS", "CONFIDENT_PROBABILITY",
             "MIN_HISTORY", "TRUSTED_NEW_PAYEE_RATIO", "ESCALATION", "ESCALATION_RATIO", "SPIKE_RATIO",
             "SPIKE_SPECIALIST")
    return {n: getattr(guard, n) for n in names}


def study_inputs():
    names = ["src/features.py", "src/risk_engine.py", "src/research_data.py", "src/model_evaluation.py",
             "src/phase4_study.py", "src/external_data.py", "src/synthetic.py", "app/schemas.py", "data/generate_dataset.py",
             *(f"src/phase5/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "tabformer.py", "study.py")),
             *(f"src/phase6/{n}" for n in ("sequence.py", "decision.py", "simulation.py", "study.py"))]
    return {n: digest(ROOT / n) for n in names}


def final_sets():
    sets = {}
    raw = cohort(SYN_FINAL, "P6FINAL")
    cutoff = pd.Timestamp(SYN_FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    frame = replay_v2(raw)
    sets["synthetic_fresh"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    frame = replay_v2(raw.assign(amount=(raw.amount * p5.AMOUNT_SHIFT).round(2)))
    sets["synthetic_amount_shift"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    tf_all = tabformer_v2()
    fresh = tf_all.loc[tf_all.user_id.map(p5.tf_group).eq(3)]
    sets["tabformer_fresh_customers_2019"] = fresh.loc[fresh.timestamp.ge(p5.TF_VAL_END)].reset_index(drop=True)
    sim_raw = sim6.simulate(SIM_FINAL["n_wallets"], SIM_FINAL["seed"], SIM_FINAL["prefix"],
                            (*sim6.DEV_KINDS, *sim6.FINAL_ONLY_V6), ranges=FINAL_RANGES, start=SIM_FINAL["start"])
    s = replay_v2(sim_raw)
    sets["simulation_fresh"] = s.loc[s.fraud_type.ne("NONE")].reset_index(drop=True)
    sets["simulation_fresh_history"] = s.loc[s.fraud_type.eq("NONE")].reset_index(drop=True)
    sets["stress_original_known"] = sim6.stress_frame()
    sets["stress_variations_fresh"] = sim6.stress_variations(STRESS_SEED)
    hb = handbook_test(handbook_v2())
    sets["handbook_previously_observed"] = hb.loc[hb.fraud_type.isin(HB_TRAIN_TYPES)].reset_index(drop=True)
    return sets, {"synthetic_fresh_sha256": fingerprint(raw), "simulation_fresh_sha256": fingerprint(sim_raw)}


def evaluate(args):
    out = args.output.resolve()
    lock = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    payload = (out / "frozen.joblib").read_bytes()
    if (lock["state_sha256"] != sha256(payload).hexdigest() or lock["sources"] != study_inputs()
            or lock["development_sha256"] != digest(out / "development.json")):
        raise RuntimeError("Frozen local experiment or code changed")
    frozen = joblib.load(BytesIO(payload))
    main, frozen5 = main_model()
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    sets, fingerprints = final_sets()
    _, existing = references({})
    candidates = {"phase6": frozen, **{f"ablation_{k}": v for k, v in frozen["ablations"].items()}}
    results, raw = {}, {}
    for set_name, frame in sets.items():
        results[set_name], raw[set_name] = {}, {}
        for name, bundle in existing.items():
            values, block, review = p5.existing_actions(bundle, frame)
            results[set_name][name] = {**p5.policy_outcome(frame, block, review), **p5.ranking(frame, values["hybrid"]),
                                       "probability": p5.ranking(frame, values["xgb"], values["xgb"]),
                                       "by_type": p5.by_type(frame, block, review)}
            raw[set_name][name] = (values["hybrid"], block)
        probability, risk, _ = p5.candidate_scores(main, frame)
        block, review = p5.Masks(frame, probability).actions(risk, frozen5["threshold"])
        results[set_name]["phase5"] = {**p5.policy_outcome(frame, block, review), **p5.ranking(frame, risk),
                                       "probability": p5.ranking(frame, probability, probability),
                                       "by_type": p5.by_type(frame, block, review)}
        raw[set_name]["phase5"] = (risk, block)
        for name, item in candidates.items():
            spec = None if item["specialist"] is None else SimpleNamespace(**item["specialist"])
            prepared = prepare(frame, main, spec)
            result, block, review = outcome(frame, prepared, item["threshold"], item["specialist_threshold"])
            score = prepared["risk"] if spec is None else np.maximum(prepared["risk"], prepared["specialist"])
            results[set_name][name] = {**result["overall"], **p5.ranking(frame, score),
                                       "probability": p5.ranking(frame, prepared["probability"], prepared["probability"]),
                                       "specialist_probability": (p5.ranking(frame, prepared["specialist"], prepared["specialist"])
                                                                  if spec is not None else {}),
                                       "by_type": result["by_type"]}
            raw[set_name][name] = (score, block)
        print(set_name, {m: (r["block_tp"], r["block_fp"], r["review_fraud"], r["review_legitimate"])
                         for m, r in results[set_name].items() if not m.startswith("ablation")}, flush=True)
    intervals = {s: {f"phase6_vs_{m}": p5.bootstrap(sets[s], raw[s][m], raw[s]["phase6"])
                     for m in ("reference", "phase3", "phase4", "phase5")}
                 for s in ("synthetic_fresh", "tabformer_fresh_customers_2019", "simulation_fresh", "synthetic_amount_shift")}
    resources = operational(frozen, main, sets["synthetic_fresh"])
    version = export_bundle(out / "candidate", frozen)
    write_json(out / "evaluation.json", {
        "fingerprints": fingerprints, "sets": {k: p5.describe(v) for k, v in sets.items()}, "results": results,
        "bootstrap": intervals, "operational": resources, "candidate_version": version,
        "candidate_hashes": {p.name: digest(p) for p in sorted((out / "candidate").iterdir())},
        "syn_final": SYN_FINAL, "sim_final": SIM_FINAL, "stress_seed": STRESS_SEED})
    print(f"Phase 6 evaluation complete; candidate {version}", flush=True)


def operational(frozen, main, frame):
    from src.risk_engine import blend, fraud_probability, normalize_anomaly_score
    spec = frozen["specialist"]
    rows = frame.iloc[np.linspace(0, len(frame) - 1, 300, dtype=int)].to_dict("records")
    timings, state = [], SequenceStateV2()
    t0 = pd.Timestamp("2030-01-01", tz="UTC")
    for i, row in enumerate(rows):
        begin = perf_counter()
        ts = t0 + pd.Timedelta(minutes=i)
        seq = state.features(ts, row["amount"], "CARD_PRESENT", "D", f"M{i % 7}")
        state.record(ts, row["amount"], "CARD_PRESENT", "D", f"M{i % 7}", learn=True, features=seq)
        x = np.array([[row[f] for f in AUTH_FEATURE_ORDER]], dtype=np.float32)
        p = fraud_probability(main.xgb.predict(x, output_margin=True), main.probability)[0]
        risk = blend(p, normalize_anomaly_score(main.iso.score_samples(x), main.anomaly)[0], rule_heuristic_score(row)[0])
        sp = None
        if spec is not None:
            xs = np.array([[row[f] for f in SPEC_ORDER]], dtype=np.float32)
            sp = fraud_probability(spec["xgb"].predict(xs, output_margin=True), spec["probability"])[0]
        guard.decide({k: row[k] for k in (*AUTH_FEATURE_ORDER, "session_verified")},
                     {k: row[k] for k in SEQUENCE_FEATURES_V2}, risk, p, frozen["threshold"], sp,
                     frozen["specialist_threshold"])
        timings.append(1000 * (perf_counter() - begin))
    return {"single_event_ms_p50": float(np.median(timings)), "single_event_ms_p95": float(np.quantile(timings, .95)),
            "events": len(timings)}


def export_bundle(path, frozen):
    """Serving-format main bundle (the Phase 5 retrained model) plus the guard configuration and specialist."""
    shutil.copytree(PHASE5 / "candidate", path)
    (path / "phase5_guard.json").unlink()
    policy = json.loads((path / "decision_policy.json").read_text(encoding="utf-8"))
    policy["block_threshold"] = frozen["threshold"]
    write_json(path / "decision_policy.json", policy)
    config = {"variant": frozen["name"], "threshold": frozen["threshold"],
              "specialist_threshold": frozen["specialist_threshold"], "constants": guard_constants(),
              "rules": guard.RULES, "sequence_features": SEQUENCE_FEATURES_V2, "specialist_feature_order": SPEC_ORDER}
    if frozen["specialist"] is not None:
        joblib.dump({"xgb": frozen["specialist"]["xgb"], "probability": frozen["specialist"]["probability"]},
                    path / "phase6_specialist.joblib")
        config["specialist_sha256"] = digest(path / "phase6_specialist.joblib")
    write_json(path / "phase6_guard.json", config)
    write_manifest(path)
    return load_artifacts(path)[1]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("develop", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"develop": develop, "evaluate": evaluate}[arguments.action](arguments)
