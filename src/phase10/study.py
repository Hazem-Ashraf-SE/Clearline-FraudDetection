"""Phase 10 study: baseline audit, development (variant selection), one fresh final evaluation.

  python -m src.phase10.study develop  --output models/research/phase10-<date>
  python -m src.phase10.study evaluate --output models/research/phase10-<date>

No model is trained or re-calibrated: the Phase 5 main model, the Phase 6 specialist, the
Phase 8 thresholds and the Phase 9 frozen components are reused unchanged. Phase 10 only
selects guard layers (``src/phase10/policy.py``).

Partitions. The development simulation (fresh seed) is split by wallet hash: groups 0-2
are the *diagnosis* half (root-cause tooling, ``src/phase10/diagnose.py``) and groups 3-4
the *selection* half. Selection also uses the earlier phases' synthetic, Handbook and
TabFormer validation splits. The final evaluation uses new seeds, TabFormer customer
group 7 (never used before), new final-only scenario types and new stress seeds.

Predeclared selection (selection half only), fixed before any final data exists (dev v2):

1. Eligibility: (a) historic suites 150 blocked and 0 false blocks, and dev stress
   variants: combined-signal takeover 150/150 and unauthorized repeat >= Phase 9;
   (b) total fraud allowed on the selection simulation <= Phase 9, both with complete
   data and with every payee age withheld; (c) no fraud type allows more fraud than
   Phase 9 by more than max(2 rows, 2% of its rows); (d) friction as in final gate G8:
   legitimate blocks <= Phase 9 and legitimate reviews <= 1.1 x Phase 9 on the
   selection simulation (so REVIEW cannot be used to buy fraud reduction).
2. Objective: the lowest mean ``cost10`` per 1,000 attempts over the five selection
   domains (synthetic, Handbook, TabFormer, simulation, simulation without payee age).
   ``cost10`` is HYPOTHETICAL: $8 per legitimate block, $1.60 per legitimate review, the
   larger of the amount and $25 per allowed fraud attempt (a card-testing attempt is
   worth more than its $1 amount because it validates a card), and 10% of that per
   reviewed fraud attempt. Ties go to fewer legitimate blocks, then to the name.

Dev v1 (``phase10-20261119-dev-v1-superseded``) had neither (d) nor the missing-age
domain: it chose production-disagreement review, which nearly tripled legitimate
reviews, and its missing-age options tied because no selection row lacked a payee age.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from itertools import product
import json
from pathlib import Path
import shutil

import joblib
import numpy as np
import pandas as pd

from src.external_data import PROCESSED, handbook_to_wallet_schema, load_handbook
from src.model_artifacts import write_manifest
from src.phase4_study import HB_TRAIN_TYPES, handbook_development, handbook_frame, handbook_test
from src.phase5 import study as p5
from src.phase5 import tabformer
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.phase6 import study as p6
from src.phase7 import decision as g7
from src.phase7 import simulation as sim7
from src.phase7 import study as p7
from src.phase8 import decision as g8
from src.phase8 import study as p8
from src.phase9 import combined
from src.phase9 import study as s9
from src.phase10 import policy
from src.phase10 import simulation as sim10
from src.phase10.data import FEATURES, replay_v5, sequence_pass, withhold
from src.phase10.identity import identity
from src.phase10.sequence import SequenceStateV5
from src.research_data import DEVELOPMENT, FINAL_WARMUP_DAYS, chronological_cutoffs, cohort, fingerprint, group_held_out
from src.risk_engine import MODEL_DIR, takeover_pattern
from src.validate_models import digest

ROOT = MODEL_DIR.parent
PHASE9 = ROOT / "models" / "research" / "phase9-20261119"
SIM_DEV = {"n_wallets": 7000, "seed": 150011, "prefix": "SIM10DEV", "start": "2026-03-01"}
SIM_FINAL = {"n_wallets": 4200, "seed": 160933, "prefix": "SIM10FIN", "start": "2029-08-01"}
SYN_FINAL = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012, "start_date": "2029-09-01", "seed": 1600729}
STRESS_DEV_SEED, STRESS_FINAL_SEED, TF_FINAL_GROUP = 20320101, 20320505, 7
DIAGNOSIS_GROUPS, SELECTION_GROUPS = (0, 1, 2), (3, 4)
FLOOR, FLOOR_SENSITIVITY = 25.0, (10.0, 50.0)
GRID = {"missing_age": ("none", "sensitivity", "worst_case"), "sustained_tiny": (0, 3, 4, 5),
        "micro_relationship": (0, 2), "known_merchant_review": (0.0, .8), "production_disagreement_review": (False, True)}
VARIANTS = {"|".join(f"{k}={v}" for k, v in zip(GRID, values)): dict(zip(GRID, values)) for values in product(*GRID.values())}
REJECTED = ("P9+production_union", "P9+production_union_tiny_cnp")
SLOW = ("F_CARD_TEST_SLOW", "F_CARD_TEST_SLOW_CONSTANT", "F_SLOW_ADAPTIVE", "F_LOW_FREQUENCY_TEST", "F_SLOW_CONSTANT_LONG")
KNOWN = ("F_CARD_TEST_KNOWN_MERCHANT", "F_CNP_TEST_CONSTANT", "F_HABIT_MERCHANT_ABUSE")
MICRO = ("L_INAPP_MICRO", "L_ARCADE_TOKENS", "L_ARCADE_ADAPTIVE", "L_DIGITAL_HABIT", "L_INAPP_HABITUAL", "L_PARKING_METER")
RECURRING = ("L_DONATION_BURST", "L_WEEKLY_DONATION", "L_SUBSCRIPTIONS", "L_RECURRING_MONTHLY", "L_RETRY",
             "L_MERCHANT_RETRY", "L_SMALL_REPEAT", "L_WALLET_REPEAT")
GATES = {
    "G1": "Historic suites: repeated unauthorized 75/75 and combined signals 75/75 blocked with 0 false blocks; fresh "
          "new-device (combined-signal) takeover variants 150/150; fresh unauthorized-repeat variants >= Phase 9",
    "G2": "Each slow card-testing type: blocks >= 90% of the serving model's AND fraud allowed <= the serving model's",
    "G3": "Each known-merchant card-testing type: blocks >= Phase 9 and fraud allowed <= Phase 9",
    "G4": "Legitimate micro-payment false blocks (all micro look-alike types) < Phase 9 in total and <= serving per type",
    "G5": "Recurring legitimate types: false blocks <= Phase 9 per type; legitimate reviews <= 1.1 x Phase 9 in total",
    "G6": "Recipient age withheld: fraud allowed rises by at most 5 rows; with age, merchant and 20% device withheld, "
          "fraud allowed rises by at most 2% of fraud rows; legitimate block rate rises by at most 2 points in each",
    "G7": "No fraud type allows more fraud than max(Phase 9, serving) by more than max(2 rows, 2% of its rows)",
    "G8": "Simulation: legitimate block rate <= Phase 9 and legitimate review rate <= 1.1 x Phase 9; synthetic fresh "
          "false blocks per 10k <= the serving model's",
    "G9": "Compose recovery run: crash restart, health-based restart, duplicate suppression across restart, bounded "
          "queue, serving responses unchanged (deploy/validate_shadow_recovery.py)",
    "G10": "Frozen selection, verified locks and artifacts, new seeds, one-shot final marker, DSI recorded",
    "G11": "Authorized real wallet data, mature outcome labels and independent validation",
}
write_json = p5.write_json


# --- data ------------------------------------------------------------------

def cached(name, build):
    path = PROCESSED / f"phase10_{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    frame = build()
    frame.to_parquet(path, index=False)
    return frame


def handbook_v5():
    def build():
        raw, _ = load_handbook()
        return sequence_pass(handbook_frame()[0], handbook_to_wallet_schema(raw))
    return cached("handbook", build)


def tabformer_v5(groups):
    def build():
        raw = tabformer.to_wallet_schema(tabformer.load_raw())
        return replay_v5(raw.loc[raw.user_id.map(p5.tf_group).isin(groups)])
    return cached("tabformer_" + "".join(map(str, groups)), build)


@contextmanager
def v5_designed_cases():
    original = sim7.SequenceStateV3
    sim7.SequenceStateV3 = SequenceStateV5
    try:
        yield
    finally:
        sim7.SequenceStateV3 = original


def stress_frame():
    with v5_designed_cases():
        return sim7.stress_frame()


def stress_variations(seed):
    with v5_designed_cases():
        return sim7.stress_variations(seed)


def dev_simulation():
    raw = sim10.simulate(SIM_DEV["n_wallets"], SIM_DEV["seed"], SIM_DEV["prefix"], sim10.DEV_KINDS,
                         ranges=DEV_RANGES, start=SIM_DEV["start"])
    return raw, replay_v5(raw)


def selection_data():
    raw = cohort(DEVELOPMENT, "DEV")
    frame = replay_v5(raw)
    _, _, _, d, e, _, _ = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    eligible = frame.loc[~frame.user_id.map(group_held_out)]
    at = eligible.timestamp
    tf = tabformer_v5((1, 2))
    tf = tf.loc[(tf.timestamp >= p5.TF_CAL_END) & (tf.timestamp < p5.TF_VAL_END)]
    sim_raw, sim = dev_simulation()
    selection = sim_raw.user_id.map(p5.sim_group).isin(SELECTION_GROUPS)
    sim = sim.loc[sim.user_id.map(p5.sim_group).isin(SELECTION_GROUPS)]
    no_age = replay_v5(withhold(sim_raw.loc[selection].reset_index(drop=True), ("recipient_age_days",)))
    return ({"synthetic": eligible.loc[(at >= d) & (at < e)], "handbook": handbook_development(handbook_v5())["validation"],
             "tabformer": tf, "simulation": sim, "simulation_no_recipient_age": no_age},
            {"simulation_sha256": fingerprint(sim_raw)})


# --- systems -----------------------------------------------------------------

def frozen9():
    lock = json.loads((PHASE9 / "frozen.json").read_text(encoding="utf-8"))
    payload = (PHASE9 / "frozen.joblib").read_bytes()
    if sha256(payload).hexdigest() != lock["state_sha256"]:
        raise RuntimeError("Phase 9 frozen state changed")
    return joblib.load(BytesIO(payload))


class Models:
    def __init__(self):
        self.main, _ = p6.main_model()
        self.item8, self.item7, self.item9 = s9.frozen8(), p8.phase7_item(), frozen9()
        existing, _ = p6.bundles()
        self.reference = existing["reference"]
        self.base = {**{k: self.item9["p8"][k] for k in ("threshold", "specialist_threshold", "review_floor")},
                     "components": self.item9["components"]}


def phase9_run(frame, m):
    """Phase 9 decisions (block, review), main risk, S8/S8B additions and the challenger score."""
    b7, _ = p8.phase7_actions(frame, m.main, m.item7)
    b8, r8, score, _, _ = p8.candidate_actions(frame, m.main, m.item8)
    previous_fanout = g7.FANOUT_EXPOSURE
    previous = g8.configure(**{k: m.item8[k] for k in p8.CONSTANT_KEYS})
    g7.FANOUT_EXPOSURE = 1.0
    try:
        s8, early = combined.masks(frame[FEATURES].to_dict("records"))
    finally:
        g8.configure(**previous)
        g7.FANOUT_EXPOSURE = previous_fanout
    _, risk, _ = p5.candidate_scores(m.main, frame)
    missing = ~np.isfinite(frame[FEATURES].to_numpy(float)).all(axis=1)
    block, review = combined.combine(b8, r8, b7, s8, early, risk, missing, m.item9["components"])
    open_ = ~b8 & ~missing
    s8_add = open_ & s8 if m.item9["components"].get("s8_variation") else np.zeros(len(frame), bool)
    s8b_add = (open_ & ~s8_add & early & (risk >= combined.EARLY_RISK) if m.item9["components"].get("s8b_corroborated")
               else np.zeros(len(frame), bool))
    return (block, review), risk, s8_add | s8b_add, missing, score


def recent_frame(frame):
    out = frame.copy()
    out.loc[out.seq_recipient_age_known.eq(0), "is_recent_recipient"] = 1
    return out


def systems(frame, m, variants=VARIANTS):
    """Every system on identical rows and identical decision-time features."""
    out = {}
    values, block, review = p5.existing_actions(m.reference, frame)
    out["production"] = (block, review, values["hybrid"])
    b7, r7 = p8.phase7_actions(frame, m.main, m.item7)
    b8, r8, score8, _, _ = p8.candidate_actions(frame, m.main, m.item8)
    out["phase7"], out["phase8"] = (b7, r7, score8), (b8, r8, score8)
    given, risk, p7_added, missing, score = phase9_run(frame, m)
    out["phase9"] = (*given, score)
    if frame.seq_recipient_age_known.eq(0).any():
        recent, *_ = phase9_run(recent_frame(frame), m)
    else:
        recent = given
    records = frame[FEATURES].to_dict("records")
    layers = policy.Layers(frame, records, np.array([takeover_pattern(r) for r in records], bool))
    prod_block = out["production"][0]
    for name, options in variants.items():
        b, r = layers.apply(given, recent, p7_added, risk, missing, options)
        if options.get("production_disagreement_review"):
            r = r | (~b & ~r & prod_block & ~missing)
        out[name] = (b, r, score)
    out["P9+production_union"] = (given[0] | prod_block, given[1] & ~prod_block, score)
    out["P9+production_union_tiny_cnp"] = (given[0] | (prod_block & layers.tiny), given[1] & ~(prod_block & layers.tiny),
                                           score)
    return out


# --- outcomes ------------------------------------------------------------------

def cost10(frame, block, review, floor=FLOOR, review_cost=p7.REVIEW_COST):
    y = frame.is_fraud.to_numpy(bool)
    value = np.maximum(frame.amount.to_numpy(float), floor)
    allow = ~block & ~review
    return float(8 * (block & ~y).sum() + review_cost * (review & ~y).sum() + value[allow & y].sum()
                 + .1 * value[review & y].sum())


def outcome(frame, block, review, groups=None):
    result = p7.friction_outcome(frame, block, review, groups)
    o = result["overall"]
    o["cost10"] = cost10(frame, block, review)
    for floor in FLOOR_SENSITIVITY:
        o[f"cost10_floor_{floor:g}"] = cost10(frame, block, review, floor)
    o["cost10_review_4.0"] = cost10(frame, block, review, review_cost=4.0)
    legit = max(o["legitimate"], 1)
    o["intervention_rate"] = float((block | review).sum() / max(len(frame), 1))
    o["legitimate_block_rate"] = o["block_fp"] / legit
    o["legitimate_review_rate"] = o["review_legitimate"] / legit
    return result


def outcomes(frame, out):
    groups = frame.groupby("fraud_type").indices
    return {name: outcome(frame, b, r, groups) for name, (b, r, _) in out.items()}


def per_1000(result, key="cost10"):
    return float(np.mean([result[d]["overall"][key] / result[d]["overall"]["rows"] * 1000 for d in result]))


def eligible(name, sim, stress, variants_dev, no_age, reference="phase9"):
    by, ref = sim[name]["by_type"], sim[reference]["by_type"]
    allowed = lambda row: row["rows"] - row["blocked"] - row["reviewed"]  # noqa: E731
    fraud_types = [k for k in by if k.startswith("F_")]
    worse = [k for k in fraud_types if allowed(by[k]) > allowed(ref[k]) + max(2, .02 * by[k]["rows"])]
    suite = stress[name]["overall"]
    var = variants_dev[name]["by_type"]
    checks = {"suite": suite["block_tp"] >= 150 and suite["block_fp"] == 0,
              "takeover_variants": var["variant_combined_signal_takeover"]["blocked"] == 150,
              "unauthorized_variants": (var["variant_unauthorized_repeat"]["blocked"]
                                        >= variants_dev[reference]["by_type"]["variant_unauthorized_repeat"]["blocked"]),
              "fraud_allowed": sim[name]["overall"]["fraud_allowed"] <= sim[reference]["overall"]["fraud_allowed"],
              "fraud_allowed_without_payee_age": (no_age[name]["overall"]["fraud_allowed"]
                                                  <= no_age[reference]["overall"]["fraud_allowed"]),
              "no_type_regression": not worse,
              "legitimate_blocks": sim[name]["overall"]["block_fp"] <= sim[reference]["overall"]["block_fp"],
              "legitimate_reviews": (sim[name]["overall"]["review_legitimate"]
                                     <= 1.1 * sim[reference]["overall"]["review_legitimate"])}
    return all(checks.values()), checks, worse


def develop(args):
    out = args.output.resolve()
    if (out / "frozen.json").exists():
        raise RuntimeError("Already developed")
    out.mkdir(parents=True, exist_ok=True)
    sources = study_inputs()
    validation, fingerprints = selection_data()
    print("selection rows", {d: len(v) for d, v in validation.items()}, flush=True)
    m = Models()
    results = {d: outcomes(frame, systems(frame, m)) for d, frame in validation.items()}
    stress = outcomes(stress_frame(), systems(stress_frame(), m))
    variants_dev = outcomes(stress_variations(STRESS_DEV_SEED), systems(stress_variations(STRESS_DEV_SEED), m))
    summary = {}
    for name in [*VARIANTS, *REJECTED, "phase9"]:
        ok, checks, worse = eligible(name, results["simulation"], stress, variants_dev,
                                     results["simulation_no_recipient_age"])
        summary[name] = {"options": VARIANTS.get(name), "eligible": ok, "checks": checks, "worse_types": worse,
                         "cost10_per_1000": per_1000({d: results[d][name] for d in results}),
                         "cost7_per_1000": per_1000({d: results[d][name] for d in results}, "cost7"),
                         "legitimate_blocks": sum(results[d][name]["overall"]["block_fp"] for d in results),
                         "simulation": results["simulation"][name]["overall"]}
    pool = [n for n in VARIANTS if summary[n]["eligible"]]
    if not pool:
        raise RuntimeError("No eligible variant; record the failure and stop")
    chosen = min(pool, key=lambda n: (summary[n]["cost10_per_1000"], summary[n]["legitimate_blocks"], n))
    print("chosen", chosen, round(summary[chosen]["cost10_per_1000"], 2), "phase9",
          round(summary["phase9"]["cost10_per_1000"], 2), flush=True)
    frozen = {"name": chosen, "options": VARIANTS[chosen], "base": Models().base, "guard_version": policy.VERSION,
              "p8": frozen9()["p8"], "specialist": frozen9()["specialist"]}
    payload = {"created_utc": datetime.now(timezone.utc).isoformat(), "fingerprints": fingerprints,
               "validation_rows": {d: p5.describe(v) for d, v in validation.items()}, "variants": summary,
               "references": {d: {k: results[d][k] for k in ("production", "phase7", "phase8", "phase9", *REJECTED)}
                              for d in results},
               "chosen_by_type": results["simulation"][chosen]["by_type"],
               "stress_known": {k: stress[k]["overall"] for k in ("production", "phase9", chosen)},
               "stress_variants_dev": {k: variants_dev[k]["by_type"] for k in ("production", "phase9", chosen)},
               "chosen": chosen, "gates_predeclared": GATES, "grid": {k: list(v) for k, v in GRID.items()},
               "superseded": {"phase10-20261119-dev-v1-superseded":
                              "no friction eligibility (chose production-disagreement review: legitimate reviews "
                              "1,939 -> 5,543) and no missing-age selection domain (missing-age options tied)"},
               "sim_dev": SIM_DEV, "partitions": {"diagnosis_groups": DIAGNOSIS_GROUPS,
                                                  "selection_groups": SELECTION_GROUPS}}
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(frozen, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"), "sources": sources})
    print("frozen", chosen, flush=True)


def study_inputs():
    names = [*s9.study_inputs(), *(f"src/phase10/{n}" for n in ("sequence.py", "data.py", "policy.py", "simulation.py",
                                                                   "study.py", "identity.py"))]
    return {n: digest(ROOT / n) for n in dict.fromkeys(names)}


# --- final -------------------------------------------------------------------

def final_sets():
    sets = {}
    raw = cohort(SYN_FINAL, "P10FINAL")
    cutoff = pd.Timestamp(SYN_FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    frame = replay_v5(raw)
    sets["synthetic_fresh"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    frame = replay_v5(raw.assign(amount=(raw.amount * p5.AMOUNT_SHIFT).round(2)))
    sets["synthetic_amount_shift"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    tf = tabformer_v5((TF_FINAL_GROUP,))
    sets["tabformer_fresh_customers_2019"] = tf.loc[tf.timestamp.ge(p5.TF_VAL_END)].reset_index(drop=True)
    sim_raw = sim10.simulate(SIM_FINAL["n_wallets"], SIM_FINAL["seed"], SIM_FINAL["prefix"],
                             (*sim10.DEV_KINDS, *sim10.FINAL_ONLY_V10), ranges=FINAL_RANGES, start=SIM_FINAL["start"])
    episodes = lambda f: f.loc[f.fraud_type.ne("NONE")].reset_index(drop=True)  # noqa: E731
    s = replay_v5(sim_raw)
    sets["simulation_fresh"] = episodes(s)
    sets["simulation_fresh_history"] = s.loc[s.fraud_type.eq("NONE")].reset_index(drop=True)
    rng = lambda: np.random.default_rng(SIM_FINAL["seed"] + 1)  # noqa: E731
    for label, signals, share in (("no_recipient_age", ("recipient_age_days",), 1.0),
                                  ("no_merchant", ("merchant_id",), 1.0),
                                  ("no_device_20pct", ("device_id",), .2)):
        sets[f"simulation_fresh_{label}"] = episodes(replay_v5(withhold(sim_raw, signals, rng(), share)))
    multi = withhold(withhold(sim_raw, ("recipient_age_days", "merchant_id"), rng(), 1.0), ("device_id",), rng(), .2)
    sets["simulation_fresh_multi_missing"] = episodes(replay_v5(multi))
    jitter = sim_raw.assign(amount=(sim_raw.amount * np.random.default_rng(7).uniform(.99, 1.01, len(sim_raw))).round(2)
                            .clip(lower=.01))
    sets["simulation_fresh_amount_jitter_1pct"] = episodes(replay_v5(jitter))
    sets["stress_original_known"] = stress_frame()
    sets["stress_variations_fresh"] = stress_variations(STRESS_FINAL_SEED)
    hb = handbook_test(handbook_v5())
    sets["handbook_previously_observed"] = hb.loc[hb.fraud_type.isin(HB_TRAIN_TYPES)].reset_index(drop=True)
    return sets, {"synthetic_fresh_sha256": fingerprint(raw), "simulation_fresh_sha256": fingerprint(sim_raw)}


def gate_results(r, ops=None):
    sim, p10, p9, prod = r["simulation_fresh"], "phase10", "phase9", "production"
    t = lambda name, kind, key="blocked": sim[name]["by_type"].get(kind, {}).get(key, 0)  # noqa: E731
    allowed = lambda name, kind: (sim[name]["by_type"][kind]["rows"] - sim[name]["by_type"][kind]["blocked"]  # noqa: E731
                                  - sim[name]["by_type"][kind]["reviewed"])
    kinds = sim[p10]["by_type"]
    g = {}
    known, var = r["stress_original_known"][p10]["by_type"], r["stress_variations_fresh"]
    g["G1"] = (known["repeated_ordinary_amount_unauthorized"]["blocked"] == 75
               and known["moderate_combined_anomalies"]["blocked"] == 75
               and r["stress_original_known"][p10]["overall"]["block_fp"] == 0
               and var[p10]["by_type"]["variant_combined_signal_takeover"]["blocked"] == 150
               and var[p10]["by_type"]["variant_unauthorized_repeat"]["blocked"]
               >= var[p9]["by_type"]["variant_unauthorized_repeat"]["blocked"])
    g["G2"] = all(t(p10, k) >= .9 * t(prod, k) and allowed(p10, k) <= allowed(prod, k) for k in SLOW if k in kinds)
    g["G3"] = all(t(p10, k) >= t(p9, k) and allowed(p10, k) <= allowed(p9, k) for k in KNOWN if k in kinds)
    micro = [k for k in MICRO if k in kinds]
    g["G4"] = (sum(t(p10, k) for k in micro) < sum(t(p9, k) for k in micro)
               and all(t(p10, k) <= t(prod, k) for k in micro))
    rec = [k for k in RECURRING if k in kinds]
    g["G5"] = (all(t(p10, k) <= t(p9, k) for k in rec)
               and sum(t(p10, k, "reviewed") for k in rec) <= 1.1 * sum(t(p9, k, "reviewed") for k in rec))
    base = sim[p10]["overall"]

    def degraded(name, limit):
        o = r[name][p10]["overall"]
        return (o["fraud_allowed"] - base["fraud_allowed"] <= limit
                and o["legitimate_block_rate"] - base["legitimate_block_rate"] <= .02)
    g["G6"] = (degraded("simulation_fresh_no_recipient_age", 5)
               and degraded("simulation_fresh_multi_missing", .02 * base["fraud"]))
    g["G7"] = all(allowed(p10, k) <= max(allowed(p9, k), allowed(prod, k)) + max(2, .02 * kinds[k]["rows"])
                  for k in kinds if k.startswith("F_"))
    g["G8"] = (base["legitimate_block_rate"] <= sim[p9]["overall"]["legitimate_block_rate"]
               and base["legitimate_review_rate"] <= 1.1 * sim[p9]["overall"]["legitimate_review_rate"]
               and r["synthetic_fresh"][p10]["overall"]["false_blocks_per_10k_legitimate"]
               <= r["synthetic_fresh"][prod]["overall"]["false_blocks_per_10k_legitimate"])
    g["G9"] = bool(ops and ops.get("all_passed"))
    g["G10"] = True       # checked by evaluate() before scoring (locks, sources, marker) and src.phase10.validate
    g["G11"] = False      # no authorized real wallet data, no mature labels, no independent review
    return g


def evaluate(args):
    out = args.output.resolve()
    lock = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    payload = (out / "frozen.joblib").read_bytes()
    if (lock["state_sha256"] != sha256(payload).hexdigest() or lock["sources"] != study_inputs()
            or lock["development_sha256"] != digest(out / "development.json")):
        raise RuntimeError("Frozen local experiment or code changed")
    frozen = joblib.load(BytesIO(payload))
    m = Models()
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    sets, fingerprints = final_sets()
    keep = ("production", "phase7", "phase8", "phase9")
    results, raw, ablation, acts = {}, {}, {}, {}
    ablations = {"chosen": frozen["options"],
                 **{f"chosen_without_{k}": {**frozen["options"], k: policy.DEFAULT.get(k, False)}
                    for k in GRID if frozen["options"][k] != policy.DEFAULT.get(k, False)}}
    for name, frame in sets.items():
        out_sys = systems(frame, m, ablations)
        out_sys["phase10"] = out_sys["chosen"]
        res = outcomes(frame, out_sys)
        results[name] = {k: res[k] for k in (*keep, "phase10", *REJECTED)}
        ablation[name] = {k: res[k]["overall"] for k in ablations}
        for model in results[name]:
            score = out_sys[model][2]
            results[name][model]["ranking"] = p5.ranking(frame, score)
            for row in results[name][model]["by_type"].values():
                row["block_rate_ci95"] = s9.wilson(row["blocked"], row["rows"])
                row["intercept_rate_ci95"] = s9.wilson(row["blocked"] + row["reviewed"], row["rows"])
        raw[name] = {k: (out_sys[k][2], out_sys[k][0]) for k in (*keep, "phase10")}
        acts[name] = {k: np.where(out_sys[k][0], 2, np.where(out_sys[k][1], 1, 0)) for k in (*keep, "phase10")}
        print(name, {k: (results[name][k]["overall"]["block_tp"], results[name][k]["overall"]["block_fp"],
                         results[name][k]["overall"]["review_fraud"], results[name][k]["overall"]["review_legitimate"],
                         results[name][k]["overall"]["fraud_allowed"]) for k in (*keep, "phase10")}, flush=True)
    a, b = acts["simulation_fresh"], acts["simulation_fresh_amount_jitter_1pct"]
    stability = {k: {"changed": int((a[k] != b[k]).sum()), "rows": int(len(a[k]))} for k in a
                 if len(a[k]) == len(b[k])}
    intervals = {s: {f"phase10_vs_{k}": p5.bootstrap(sets[s], raw[s][k], raw[s]["phase10"])
                     for k in ("production", "phase9")}
                 for s in ("synthetic_fresh", "simulation_fresh", "tabformer_fresh_customers_2019")}
    bundle = export_bundle(out / "candidate", frozen)
    ops_path = out / "recovery-validation.json"
    ops = json.loads(ops_path.read_text(encoding="utf-8")) if ops_path.exists() else None
    write_json(out / "evaluation.json", {
        "fingerprints": fingerprints, "sets": {k: p5.describe(v) for k, v in sets.items()}, "results": results,
        "ablations": ablation, "decision_stability_amount_jitter_1pct": stability, "bootstrap": intervals, "candidate": bundle, "gates": gate_results(results, ops),
        "gates_predeclared": GATES, "syn_final": SYN_FINAL, "sim_final": SIM_FINAL,
        "stress_final_seed": STRESS_FINAL_SEED, "tabformer_group": TF_FINAL_GROUP, "chosen": frozen["name"]})
    print("Phase 10 evaluation complete", bundle, flush=True)


def export_bundle(path, frozen):
    shutil.copytree(PHASE9 / "candidate", path)
    guard9 = json.loads((path / "phase9_guard.json").read_text(encoding="utf-8"))
    (path / "phase9_guard.json").unlink()
    (path / "phase9_specialist.joblib").rename(path / "phase10_specialist.joblib")
    write_json(path / "phase10_guard.json", {
        **guard9, "guard_version": policy.VERSION, "base_guard": combined.VERSION, "options": frozen["options"],
        "sequence_features": [c for c in FEATURES if c.startswith("seq_")], "rules_v6": policy.RULES,
        "specialist_sha256": digest(path / "phase10_specialist.joblib")})
    write_manifest(path)
    dsi, _ = identity(path)
    return {"dsi": dsi, "options": frozen["options"], "name": frozen["name"]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("develop", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"develop": develop, "evaluate": evaluate}[arguments.action](arguments)
