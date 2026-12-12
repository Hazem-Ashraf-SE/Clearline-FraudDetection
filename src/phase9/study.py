"""Phase 9 study: baseline audit, root-cause attribution, component ablation, one fresh final.

  python -m src.phase9.study audit    --output models/research/phase9-<date>
  python -m src.phase9.study develop  --output models/research/phase9-<date>
  python -m src.phase9.study evaluate --output models/research/phase9-<date>

No new model is trained. Variants are the Phase 8 guard plus switchable Phase 7
components (``src/phase9/combined.py``), on the unchanged Phase 5 model and Phase 6 specialist.

Predeclared selection (development only): a variant must keep the historical security
suite at 150 blocked and 0 false blocks. Among those, choose the smallest total per-type
block deficit against production (the sum over fraud types of production blocks minus
candidate blocks, where positive); ties go to the lower Phase 7 friction-aware cost.
Dev v1 used the *number* of deficit types, which could not see partial recovery
(every variant had 5 deficit types), so it selected bare Phase 8 by a 0.3 cost margin.
The final gates G1–G10 are defined in ``GATES`` below, before the final evaluation.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from math import sqrt
from pathlib import Path
import shutil

import joblib
import numpy as np
import pandas as pd

from src.features import AUTH_FEATURE_ORDER
from src.model_artifacts import write_manifest
from src.phase4_study import HB_TRAIN_TYPES, handbook_development, handbook_test
from src.phase5 import study as p5
from src.phase5 import tabformer
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.phase6 import study as p6
from src.phase7 import decision as g7
from src.phase7 import study as p7
from src.phase8 import decision as g8
from src.phase8 import study as p8
from src.phase9 import combined
from src.phase9 import simulation as sim9
from src.phase9.identity import identity
from src.research_data import DEVELOPMENT, FINAL_WARMUP_DAYS, chronological_cutoffs, cohort, fingerprint, group_held_out
from src.risk_engine import MODEL_DIR
from src.validate_models import digest

ROOT = MODEL_DIR.parent
PHASE8 = ROOT / "models" / "research" / "phase8-20261119"
VARIANTS = {"P8": {}, "P8+S8": {"s8_variation": True}, "P8+S8+S8B": {"s8_variation": True, "s8b_corroborated": True},
            "P8+S8+S8B+DR": {"s8_variation": True, "s8b_corroborated": True, "disagreement_review": True},
            "P8+DR": {"disagreement_review": True}, "P8+S8+DR": {"s8_variation": True, "disagreement_review": True}}
CRITICAL = ("F_CNP_TEST_CONSTANT", "F_CARD_TEST_SLOW", "F_CARD_TEST_KNOWN_MERCHANT", "L_INAPP_MICRO", "L_DONATION_BURST",
            "L_ARCADE_TOKENS")
SIM_DEV = {"n_wallets": 4200, "seed": 91033, "prefix": "SIM9DEV", "start": "2026-03-01"}
SIM_FINAL = {"n_wallets": 2800, "seed": 127081, "prefix": "SIM9FIN", "start": "2029-02-01"}
SYN_FINAL = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012, "start_date": "2029-03-01", "seed": 1400617}
STRESS_SEED, TF_FINAL_GROUP = 20310404, 6
CARD_TYPES = ("F_CARD_TEST_SLOW", "F_CNP_TEST_CONSTANT", "F_CARD_TEST_KNOWN_MERCHANT")
LOOKALIKES = ("L_INAPP_MICRO", "L_ARCADE_TOKENS", "L_DONATION_BURST", "L_RETRY", "L_SMALL_REPEAT")
GATES = {
    "G1": "Historic suites 150/0 and 296+ blocked of fresh variants; no fresh simulated fraud type blocked less often "
          "than production",
    "G2": "Slow, constant-amount and known-merchant card testing each blocked at least as often as max(Phase 7, Phase 8)",
    "G3": "Look-alike legitimate false blocks at most min(Phase 7, Phase 8) per type, legitimate reviews <= Phase 8 x 1.1",
    "G4": "Handbook (trusted session) blocks >= Phase 8 with 0 false blocks",
    "G5": "With recipient age or device context withheld, fraud allowed does not rise and legitimate blocks rise "
          "by at most 2 percentage points",
    "G6": "Friction-aware cost per 1,000 lower than Phase 7 and Phase 8 on the fresh simulation",
    "G7": "Serving responses identical with shadow enabled, overloaded, unavailable or broken (tests and compose run)",
    "G8": "Compose shadow profile built, started and fault-injected",
    "G9": "Frozen selection, verified locks and artifacts, one-shot final, recorded history",
    "G10": "Authorized real wallet data, mature labels, independent review",
}
write_json = p5.write_json


def frozen8():
    lock = json.loads((PHASE8 / "frozen.json").read_text(encoding="utf-8"))
    payload = (PHASE8 / "frozen.joblib").read_bytes()
    if sha256(payload).hexdigest() != lock["state_sha256"]:
        raise RuntimeError("Phase 8 frozen state changed")
    return joblib.load(BytesIO(payload))


def actions(frame, main, item8, item7, reference):
    """All systems on identical rows: production, Phase 7, Phase 8 and every Phase 9 variant."""
    out = {}
    values, block, review = p5.existing_actions(reference, frame)
    out["production"] = (block, review, values["hybrid"])
    b7, r7 = p8.phase7_actions(frame, main, item7)
    b8, r8, score, _, _ = p8.candidate_actions(frame, main, item8)
    out["phase7"], out["phase8"] = (b7, r7, score), (b8, r8, score)
    previous = g8.configure(**{k: item8[k] for k in p8.CONSTANT_KEYS})
    g7.FANOUT_EXPOSURE = 1.0
    try:
        records = frame[p8.FEATURES].to_dict("records")
        s8, early = combined.masks(records)
    finally:
        g8.configure(**previous)
    _, risk, _ = p5.candidate_scores(main, frame)
    missing = ~np.isfinite(frame[p8.FEATURES].to_numpy(float)).all(axis=1)
    for name, components in VARIANTS.items():
        block, review = combined.combine(b8, r8, b7, s8, early, risk, missing, components)
        out[name] = (block, review, score)
    return out


def outcomes(frame, systems):
    groups = frame.groupby("fraud_type").indices
    return {name: p7.friction_outcome(frame, block, review, groups) for name, (block, review, _) in systems.items()}


def wilson(k, n, z=1.96):
    if not n:
        return [None, None]
    p = k / n
    centre, half = p + z * z / (2 * n), z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [(centre - half) / (1 + z * z / n), (centre + half) / (1 + z * z / n)]


def attribution(frame, main, item8, kinds):
    """Root cause: first rule on the decision path, per scenario, for Phase 7 and Phase 8."""
    probability, risk, specialist = p8.scores(frame, main, p7.specialist_phase6())
    previous = g8.configure(**{k: item8[k] for k in p8.CONSTANT_KEYS})
    g7.FANOUT_EXPOSURE = 1.0
    F = [*AUTH_FEATURE_ORDER, "session_verified"]
    seq = [c for c in p8.FEATURES if c not in F]
    result = {}
    try:
        records = frame[p8.FEATURES].to_dict("records")
        for kind in kinds:
            idx = np.flatnonzero(frame.fraud_type.eq(kind))
            table = {"phase7": {}, "phase8": {}}
            for i in idx:
                f, s = {k: records[i][k] for k in F}, {k: records[i][k] for k in seq}
                args = (float(risk[i]), float(probability[i]), .85, float(specialist[i]), .8, 0.0)
                for name, module in (("phase7", g7), ("phase8", g8)):
                    d = module.decide(f, s, *args)
                    key = f"{d.action}:{d.rules[0] if d.rules else 'no_signal'}"
                    table[name][key] = table[name].get(key, 0) + 1
            result[kind] = {"rows": int(len(idx)), **table}
    finally:
        g8.configure(**previous)
    return result


def development_data():
    raw = cohort(DEVELOPMENT, "DEV")
    frame = p8.replay_v4(raw)
    _, _, c, d, e, _, _ = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    eligible = frame.loc[~frame.user_id.map(group_held_out)]
    at = eligible.timestamp
    tf = p8.tabformer_v4()
    tf = tf.loc[tf.user_id.map(p5.tf_group).isin([1, 2]) & (tf.timestamp >= p5.TF_CAL_END) & (tf.timestamp < p5.TF_VAL_END)]
    sim_raw = sim9.simulate(SIM_DEV["n_wallets"], SIM_DEV["seed"], SIM_DEV["prefix"], sim9.DEV_KINDS,
                            ranges=DEV_RANGES, start=SIM_DEV["start"])
    sim = p8.replay_v4(sim_raw)
    sim = sim.loc[sim.user_id.map(p5.sim_group) == 4]
    return ({"synthetic": eligible.loc[(at >= d) & (at < e)], "handbook": handbook_development(p8.handbook_v4())["validation"],
             "tabformer": tf, "simulation": sim}, {"simulation_sha256": fingerprint(sim_raw)})


def audit(args):
    """Reproduce Phase 8 final numbers from their seeds (audit only; never used for selection)."""
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    main, _ = p6.main_model()
    item8 = frozen8()
    reported = json.loads((PHASE8 / "evaluation.json").read_text(encoding="utf-8"))["results"]
    raw = sim9.v8.simulate(p8.SIM_FINAL["n_wallets"], p8.SIM_FINAL["seed"], p8.SIM_FINAL["prefix"],
                           (*sim9.v8.DEV_KINDS, *sim9.v8.FINAL_ONLY_V8), ranges=FINAL_RANGES, start=p8.SIM_FINAL["start"])
    s = p8.replay_v4(raw)
    episodes = s.loc[s.fraud_type.ne("NONE")].reset_index(drop=True)
    b8, r8, *_ = p8.candidate_actions(episodes, main, item8)
    mine = p7.friction_outcome(episodes, b8, r8)
    rows = {}
    for kind in CRITICAL:
        ours, theirs = mine["by_type"][kind], reported["simulation_fresh"]["phase8"]["by_type"][kind]
        rows[kind] = {"reproduced": ours == theirs, "ours": ours, "reported": theirs,
                      "production_reported": reported["simulation_fresh"]["reference"]["by_type"][kind],
                      "phase7_reported": reported["simulation_fresh"]["phase7"]["by_type"][kind]}
    write_json(out / "baseline-audit.json", {"created_utc": datetime.now(timezone.utc).isoformat(),
                                              "simulation_sha256": fingerprint(raw), "scenarios": rows,
                                              "phase8_lock_verified": True})
    print({k: v["reproduced"] for k, v in rows.items()}, flush=True)


def develop(args):
    out = args.output.resolve()
    if (out / "frozen.json").exists():
        raise RuntimeError("Already developed")
    out.mkdir(parents=True, exist_ok=True)
    sources = study_inputs()
    validation, fingerprints = development_data()
    main, _ = p6.main_model()
    item8, item7 = frozen8(), p8.phase7_item()
    existing, _ = p6.bundles()
    stress = p8.stress_frame()
    summary, systems_by_domain = {}, {}
    for d, frame in validation.items():
        systems_by_domain[d] = outcomes(frame, actions(frame, main, item8, item7, existing["reference"]))
    stress_out = outcomes(stress, actions(stress, main, item8, item7, existing["reference"]))
    root = attribution(validation["simulation"], main, item8, CRITICAL)
    prod_sim = systems_by_domain["simulation"]["production"]["by_type"]
    for name in VARIANTS:
        sim = systems_by_domain["simulation"][name]["by_type"]
        shortfall = [k for k in sim if k.startswith("F_") and sim[k]["blocked"] < prod_sim[k]["blocked"]]
        cost = p7.mean_cost({d: systems_by_domain[d][name] for d in validation})
        suite = stress_out[name]["overall"]
        deficit = sum(max(0, prod_sim[k]["blocked"] - sim[k]["blocked"]) for k in sim if k.startswith("F_"))
        summary[name] = {"components": VARIANTS[name], "shortfall_types": shortfall, "cost7_per_1000": cost,
                         "block_deficit_vs_production": deficit,
                         "suite_ok": suite["block_tp"] >= 150 and suite["block_fp"] == 0,
                         "outcome": {d: systems_by_domain[d][name] for d in validation}}
        print(name, deficit, len(shortfall), round(cost, 1), summary[name]["suite_ok"], flush=True)
    eligible = [n for n in VARIANTS if summary[n]["suite_ok"]]
    chosen = min(eligible, key=lambda n: (summary[n]["block_deficit_vs_production"], summary[n]["cost7_per_1000"], n))
    frozen = {"name": chosen, "components": VARIANTS[chosen], "p8": {k: item8[k] for k in
                                                                     ("threshold", "specialist_threshold", "review_floor",
                                                                      *p8.CONSTANT_KEYS)},
              "specialist": item8["specialist"], "guard_version": combined.VERSION}
    payload = {"created_utc": datetime.now(timezone.utc).isoformat(), "fingerprints": fingerprints,
               "validation_rows": {d: p5.describe(v) for d, v in validation.items()}, "variants": summary,
               "references": {d: {m: systems_by_domain[d][m] for m in ("production", "phase7", "phase8")}
                              for d in validation},
               "stress_known": {m: stress_out[m]["overall"] for m in stress_out}, "root_cause": root,
               "chosen": chosen, "gates_predeclared": GATES, "sim_dev": SIM_DEV,
               "superseded": {"phase9-20261119-dev-v1-superseded": "selection by count of deficit types chose bare P8"}}
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(frozen, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"), "sources": sources})
    print("frozen", chosen, flush=True)


def study_inputs():
    names = [*p8.study_inputs(), "src/phase8/study.py", "src/phase9/combined.py", "src/phase9/simulation.py",
             "src/phase9/study.py", "src/phase9/identity.py"]
    return {n: digest(ROOT / n) for n in dict.fromkeys(names)}


def tabformer_group6():
    def build():
        raw = tabformer.to_wallet_schema(tabformer.load_raw())
        return p8.replay_v4(raw.loc[raw.user_id.map(p5.tf_group).eq(TF_FINAL_GROUP)])
    path = p8.PROCESSED / "phase9_tabformer_group6.parquet"
    if path.exists():
        return pd.read_parquet(path)
    frame = build()
    frame.to_parquet(path, index=False)
    return frame


def final_sets():
    sets = {}
    raw = cohort(SYN_FINAL, "P9FINAL")
    cutoff = pd.Timestamp(SYN_FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    frame = p8.replay_v4(raw)
    sets["synthetic_fresh"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    frame = p8.replay_v4(raw.assign(amount=(raw.amount * p5.AMOUNT_SHIFT).round(2)))
    sets["synthetic_amount_shift"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    tf = tabformer_group6()
    sets["tabformer_fresh_customers_2019"] = tf.loc[tf.timestamp.ge(p5.TF_VAL_END)].reset_index(drop=True)
    sim_raw = sim9.simulate(SIM_FINAL["n_wallets"], SIM_FINAL["seed"], SIM_FINAL["prefix"],
                            (*sim9.DEV_KINDS, *sim9.FINAL_ONLY_V9), ranges=FINAL_RANGES, start=SIM_FINAL["start"])
    s = p8.replay_v4(sim_raw)
    sets["simulation_fresh"] = s.loc[s.fraud_type.ne("NONE")].reset_index(drop=True)
    sets["simulation_fresh_history"] = s.loc[s.fraud_type.eq("NONE")].reset_index(drop=True)
    # Missing-signal variants of the same fresh simulation (G5).
    s = p8.replay_v4(sim_raw.assign(recipient_age_days=""))
    sets["simulation_fresh_no_recipient_age"] = s.loc[s.fraud_type.ne("NONE")].reset_index(drop=True)
    episodes = sets["simulation_fresh"].copy()
    rng = np.random.default_rng(99)
    rows = rng.random(len(episodes)) < .2
    episodes.loc[rows, ["is_new_device", "is_new_ip"]] = 1     # device context unavailable → treated as unfamiliar
    sets["simulation_fresh_no_device_context_20pct"] = episodes
    sets["stress_original_known"] = p8.stress_frame()
    sets["stress_variations_fresh"] = p8.stress_variations(STRESS_SEED)
    hb = handbook_test(p8.handbook_v4())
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
    main, _ = p6.main_model()
    item8, item7 = frozen8(), p8.phase7_item()
    existing, _ = p6.bundles()
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    sets, fingerprints = final_sets()
    results, raw = {}, {}
    for name, frame in sets.items():
        systems = actions(frame, main, item8, item7, existing["reference"])
        systems = {k: v for k, v in systems.items() if k in ("production", "phase7", "phase8", frozen["name"])}
        systems["phase9"] = systems[frozen["name"]]
        results[name] = outcomes(frame, systems)
        for model in results[name]:
            for kind, row in results[name][model]["by_type"].items():
                row["block_rate_ci95"] = wilson(row["blocked"], row["rows"])
        raw[name] = {m: (v[2], v[0]) for m, v in systems.items()}
        print(name, {m: (r["overall"]["block_tp"], r["overall"]["block_fp"], r["overall"]["review_fraud"],
                         r["overall"]["review_legitimate"], r["overall"]["fraud_allowed"])
                     for m, r in results[name].items() if m != frozen["name"]}, flush=True)
    results["ablation_all_variants_simulation"] = outcomes(sets["simulation_fresh"],
                                                           actions(sets["simulation_fresh"], main, item8, item7,
                                                                   existing["reference"]))
    results["root_cause_final"] = attribution(sets["simulation_fresh"], main, item8, (*CRITICAL, *sim9.FINAL_ONLY_V9))
    intervals = {s: {f"phase9_vs_{m}": p5.bootstrap(sets[s], raw[s][m], raw[s]["phase9"])
                     for m in ("production", "phase7", "phase8")}
                 for s in ("synthetic_fresh", "simulation_fresh", "tabformer_fresh_customers_2019")}
    bundle = export_bundle(out / "candidate", frozen)
    write_json(out / "evaluation.json", {"fingerprints": fingerprints, "sets": {k: p5.describe(v) for k, v in sets.items()},
                                         "results": results, "bootstrap": intervals, "candidate": bundle,
                                         "syn_final": SYN_FINAL, "sim_final": SIM_FINAL, "stress_seed": STRESS_SEED,
                                         "tabformer_group": TF_FINAL_GROUP, "chosen": frozen["name"]})
    print("Phase 9 evaluation complete", bundle, flush=True)


def export_bundle(path, frozen):
    shutil.copytree(PHASE8 / "candidate", path)
    guard8 = json.loads((path / "phase8_guard.json").read_text(encoding="utf-8"))
    (path / "phase8_guard.json").unlink()
    (path / "phase8_specialist.joblib").rename(path / "phase9_specialist.joblib")
    write_json(path / "phase9_guard.json", {
        **guard8, "guard_version": combined.VERSION, "components": frozen["components"], "p7_fanout_exposure": 1.0,
        "base_guard": "guard-4.0", "specialist_sha256": digest(path / "phase9_specialist.joblib")})
    write_manifest(path)
    dsi, _ = identity(path)
    return {"dsi": dsi, "components": frozen["components"], "name": frozen["name"]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("audit", "develop", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"audit": audit, "develop": develop, "evaluate": evaluate}[arguments.action](arguments)
