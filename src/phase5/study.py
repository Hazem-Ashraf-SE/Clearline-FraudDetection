"""Phase 5 study: sequence-aware decision guard, retrained candidates, gated selection.

  python -m src.phase5.study develop  --output models/research/phase5-<date>
  python -m src.phase5.study evaluate --output models/research/phase5-<date>

``develop`` uses development data only: the Phase 3 synthetic development
cohort, Handbook development customers, TabFormer development customers
and the development burst simulation. It selects a variant and threshold
by predeclared gates, then freezes everything. ``evaluate`` verifies the
lock, writes an exclusive marker, builds fresh final data and scores it once.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.metadata
from io import BytesIO
from itertools import groupby
import json
from pathlib import Path
import tracemalloc
from time import perf_counter
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from src.external_data import PROCESSED, handbook_to_wallet_schema, load_handbook
from src.features import AUTH_FEATURE_ORDER, can_learn
from src.model_artifacts import FILES, MANIFEST, load_artifacts, write_manifest
from src.model_evaluation import FPR_BUDGET, RuleSignals
from src.phase4_study import (
    HB_TRAIN_TYPES, bundles, bundle_scores, domain_weights, fit_xgb, handbook_development, handbook_frame,
    handbook_test, platt,
)
from src.phase5 import decision as guard
from src.phase5 import tabformer
from src.phase5.sequence import SEQUENCE_FEATURES, SequenceState, target_of
from src.phase5.simulation import simulate, stress_frame, stress_variations
from src.research_data import (
    DEVELOPMENT, FINAL_WARMUP_DAYS, chronological_cutoffs, cohort, fingerprint, group_held_out, replay,
)
from src.risk_engine import (
    FALSE_BLOCK_COST, FLAG_THRESHOLD, MODEL_DIR, blend, fraud_probability, normalize_anomaly_score,
    risky_authentication, rule_heuristic_score, takeover_pattern, hold_first_low_value_attempt,
)
from src.validate_models import digest, matrix


def _plain(value):
    if isinstance(value, (np.bool_, np.integer)):
        return value.item()
    if isinstance(value, np.floating):
        return float(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, allow_nan=False, default=_plain) + "\n", encoding="utf-8")

ROOT = MODEL_DIR.parent
PHASE4 = ROOT / "models" / "research" / "phase4-20261119" / "study"
SEED = 42
THREADS = 6
GRID = np.round(np.arange(FLAG_THRESHOLD, 1.0001, .005), 3)
SIM_DEV = {"n_wallets": 2700, "seed": 51013, "prefix": "SIMDEV", "start": "2026-03-01"}
SIM_FINAL = {"n_wallets": 2550, "seed": 77141, "prefix": "SIMFIN", "start": "2027-04-01"}
SYN_FINAL = {"n_users": 1100, "n_transactions": 46000, "fraud_rate": .012, "start_date": "2027-02-01", "seed": 880211}
STRESS_VARIATION_SEED = 20270301
AMOUNT_SHIFT = 1.6
TF_FIT_END, TF_CAL_END, TF_VAL_END = (pd.Timestamp(d, tz="UTC") for d in ("2018-01-01", "2018-07-01", "2019-01-01"))
SIM_WEIGHTS = (.25, .5)          # domain weight shared by TabFormer and simulation rows
HB_ALPHAS = (.5, 1.0)            # dev v2: Handbook weight searched (v1 fixed .5 and lost Handbook recall)
SEQ_ORDER = [*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES]


# --- Data ------------------------------------------------------------------

def tf_group(user):
    return sha256(user.encode()).digest()[2] % 8


def sim_group(user):
    return sha256(user.encode()).digest()[3] % 5          # 0-2 fit, 3 calibration, 4 validation


def sequence_pass(replayed, raw):
    """Add causal sequence features, using the same batches and learning gate as ``replay``."""
    lookup = raw.set_index("transaction_id")[["channel", "device_id", "merchant_id", "recipient_id"]]
    context = lookup.loc[replayed.transaction_id].reset_index(drop=True)
    rows = pd.concat([replayed.reset_index(drop=True), context], axis=1)
    states, output = {}, []
    records = rows.to_dict("records")
    for _, batch in groupby(records, key=lambda row: row["timestamp"]):
        pending = []
        for row in batch:
            state = states.setdefault(row["user_id"], SequenceState())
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


def cached(name, build):
    path = PROCESSED / f"phase5_{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    frame = build()
    PROCESSED.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    return frame


def replay_with_sequence(raw):
    return sequence_pass(replay(raw), raw.fillna(""))


def handbook_sequence():
    def build():
        frame, _ = handbook_frame()
        raw, _ = load_handbook()
        return sequence_pass(frame, handbook_to_wallet_schema(raw))
    return cached("handbook", build)


def tabformer_sequence():
    def build():
        raw = tabformer.to_wallet_schema(tabformer.load_raw())
        raw = raw.loc[raw.user_id.map(tf_group).isin([0, 1, 2])]
        return replay_with_sequence(raw)
    return cached("tabformer", build)


def synthetic_sequence():
    raw = cohort(DEVELOPMENT, "DEV")
    frame = replay_with_sequence(raw)
    boundaries = chronological_cutoffs(frame, (.40, .50, .62, .70, .79, .86, .93))
    _, _, c, d, e, _, _ = boundaries
    held = frame.user_id.map(group_held_out)
    eligible, at = frame.loc[~held], frame.loc[~held].timestamp
    return raw, {"train": eligible.loc[at < c], "calibration": eligible.loc[(at >= c) & (at < d)],
                 "validation": eligible.loc[(at >= d) & (at < e)]}


def development_data():
    syn_raw, syn = synthetic_sequence()
    hb = handbook_development(handbook_sequence())
    tf_all = tabformer_sequence()
    tf_dev = tf_all.loc[tf_all.user_id.map(tf_group).isin([1, 2])]
    at = tf_dev.timestamp
    tf = {"train": tf_dev.loc[at < TF_FIT_END], "calibration": tf_dev.loc[(at >= TF_FIT_END) & (at < TF_CAL_END)],
          "validation": tf_dev.loc[(at >= TF_CAL_END) & (at < TF_VAL_END)]}
    sim_raw = simulate(**SIM_DEV)
    sim_all = replay_with_sequence(sim_raw)
    group = sim_all.user_id.map(sim_group)
    sim = {"train": sim_all.loc[group <= 2], "calibration": sim_all.loc[group == 3], "validation": sim_all.loc[group == 4]}
    return {"synthetic": syn, "handbook": {k: hb[k] for k in ("train", "calibration", "validation")},
            "tabformer": tf, "simulation": sim}, {"synthetic_sha256": fingerprint(syn_raw),
                                                   "simulation_sha256": fingerprint(sim_raw)}


# --- Scoring and policies --------------------------------------------------

def existing_actions(bundle, frame):
    rules = RuleSignals.from_frame(frame[[*AUTH_FEATURE_ORDER, "session_verified"]])
    values = bundle_scores(bundle, frame, rules)
    blocked, held = rules.actions(values["hybrid"], bundle.threshold)
    return values, blocked, held


class Masks:
    """Threshold-independent parts of ``guard.decide``, vectorized."""

    def __init__(self, frame, probability):
        records = frame[[*AUTH_FEATURE_ORDER, "session_verified", *SEQUENCE_FEATURES]].to_dict("records")
        self.missing = ~np.isfinite(frame[[*AUTH_FEATURE_ORDER, *SEQUENCE_FEATURES]].to_numpy(float)).all(axis=1)
        self.takeover = np.array([takeover_pattern(r) for r in records])
        self.security = np.array([bool(guard.security_rules(r, r)) for r in records])
        self.hold = np.array([hold_first_low_value_attempt(r) for r in records])
        self.relief = np.array([guard.low_risk_repeat(r, r) for r in records])
        self.within = (frame.seq_velocity_excess.to_numpy() <= 0) & (probability < guard.CONFIDENT_PROBABILITY)
        self.velocity = frame.seq_velocity_excess.to_numpy() >= guard.VELOCITY_EXCESS
        self.risky = np.array([risky_authentication(r) for r in records])

    def actions(self, risk, threshold, *, guarded=True):
        if not guarded:
            raise ValueError("Unguarded policies use the existing RuleSignals path")
        early = ~self.missing & ~self.takeover & ~self.security & ~self.hold
        over = early & (risk >= threshold)
        relieved = over & self.relief
        block = ~self.missing & (self.takeover | self.security | (over & ~self.relief))
        allow_relief = relieved & self.within
        review = self.missing | (~self.missing & ~self.takeover & ~self.security & self.hold) | (relieved & ~self.within)
        rest = early & ~over
        review |= rest & (self.velocity | (risk >= FLAG_THRESHOLD) | self.risky)
        return block, review & ~block


def candidate_scores(model, frame):
    order = model.order
    x = frame[order].to_numpy(np.float32)
    probability = fraud_probability(model.xgb.predict(x, output_margin=True), model.probability)
    rules = RuleSignals.from_frame(frame[[*AUTH_FEATURE_ORDER, "session_verified"]])
    anomaly = normalize_anomaly_score(model.iso.score_samples(matrix(frame)), model.anomaly)
    return probability, blend(probability, anomaly, rules.score), rules


def policy_outcome(frame, block, review):
    y = frame.is_fraud.to_numpy(bool)
    amount = frame.amount.to_numpy(float)
    legit = ~y
    tp, fp = int((block & y).sum()), int((block & legit).sum())
    fn, tn = int((~block & y).sum()), int((~block & legit).sum())
    return {"rows": len(y), "fraud": int(y.sum()), "legitimate": int(legit.sum()),
            "block_tp": tp, "block_fp": fp, "block_fn": fn, "block_tn": tn,
            "review_fraud": int((review & y).sum()), "review_legitimate": int((review & legit).sum()),
            "allow_fraud": int((~block & ~review & y).sum()), "allow_legitimate": int((~block & ~review & legit).sum()),
            "block_recall": tp / max(y.sum(), 1), "intercept_recall": float(((block | review) & y).sum() / max(y.sum(), 1)),
            "block_precision": tp / max(tp + fp, 1), "fpr": fp / max(legit.sum(), 1), "fnr": fn / max(y.sum(), 1),
            "f1": 2 * tp / max(2 * tp + fp + fn, 1), "f2": 5 * tp / max(5 * tp + fp + 4 * fn, 1),
            "false_blocks_per_10k_legitimate": 1e4 * fp / max(legit.sum(), 1),
            "review_rate": float(review.mean()) if len(y) else 0.0, "block_rate": float(block.mean()) if len(y) else 0.0,
            "legitimate_review_rate": float((review & legit).sum() / max(legit.sum(), 1)),
            "fraud_amount_blocked": float(amount[block & y].sum() / max(amount[y].sum(), 1e-9)),
            "proxy_cost_usd": float(FALSE_BLOCK_COST * fp + amount[~block & y].sum())}


def ranking(frame, score, probability=None):
    y = frame.is_fraud.to_numpy(bool)
    out = {}
    if y.any() and (~y).any():
        out = {"ap": float(average_precision_score(y, score)), "roc_auc": float(roc_auc_score(y, score))}
    if probability is not None and len(y):
        out["brier"] = float(brier_score_loss(y, probability))
        bins = np.array_split(np.argsort(probability), min(10, len(y)))
        out["ece"] = float(sum(len(b) * abs(probability[b].mean() - y[b].mean()) for b in bins if len(b)) / len(y))
    return out


# --- Development -----------------------------------------------------------

def fit_candidate(data, weight, order, hb_alpha):
    syn, hb, tf, sim = (data[k] for k in ("synthetic", "handbook", "tabformer", "simulation"))
    parts = [syn["train"], hb["train"], tf["train"], sim["train"]]
    base = len(syn["train"])
    weights = np.concatenate([np.ones(len(syn["train"])), np.full(len(hb["train"]), hb_alpha * base / len(hb["train"])),
                              np.full(len(tf["train"]), weight * base / len(tf["train"])),
                              np.full(len(sim["train"]), weight * base / len(sim["train"]))])
    train = pd.concat(parts, ignore_index=True)
    config = joblib.load(BytesIO((PHASE4 / "frozen.joblib").read_bytes()))["xgb_config"]
    xgb = fit_xgb_order(train, weights, config, order)
    calibration = pd.concat([data[k]["calibration"] for k in data], ignore_index=True)
    cal_weights = np.concatenate([np.full(len(data[k]["calibration"]), 1 / len(data[k]["calibration"])) for k in data])
    probability = platt(xgb.predict(calibration[order].to_numpy(np.float32), output_margin=True), calibration.is_fraud,
                        cal_weights * len(calibration))
    legit = syn["train"].loc[syn["train"].is_fraud.eq(0)]
    iso_config = joblib.load(BytesIO((PHASE4 / "frozen.joblib").read_bytes()))["iso_config"]
    iso = IsolationForest(**iso_config, random_state=SEED, n_jobs=THREADS).fit(matrix(legit))
    p50, p99 = np.quantile(-iso.score_samples(matrix(legit)), [.5, .99])
    return SimpleNamespace(xgb=xgb, iso=iso, order=order, probability=probability,
                           anomaly={"p50": float(p50), "p99": float(p99)}, weight=weight, hb_alpha=hb_alpha)


def fit_xgb_order(rows, weights, config, order):
    from xgboost import XGBClassifier
    config = dict(config)
    factor = config.pop("weight_factor")
    y = rows.is_fraud.to_numpy()
    model = XGBClassifier(**config, n_jobs=THREADS, random_state=SEED, tree_method="hist", eval_metric="aucpr",
                          scale_pos_weight=factor * weights[y == 0].sum() / weights[y == 1].sum())
    model.fit(rows[order].to_numpy(np.float32), y, sample_weight=weights, verbose=False)
    return model


def reference_outcomes(existing, validation):
    output = {}
    for name, bundle in existing.items():
        output[name] = {}
        for domain, frame in validation.items():
            _, blocked, held = existing_actions(bundle, frame)
            output[name][domain] = {"overall": policy_outcome(frame, blocked, held),
                                    "by_type": by_type(frame, blocked, held)}
    return output


def by_type(frame, block, review, groups=None):
    groups = groups if groups is not None else frame.groupby("fraud_type").indices
    labels = frame.is_fraud.to_numpy()
    return {kind: {"rows": len(index), "blocked": int(block[index].sum()), "reviewed": int(review[index].sum()),
                   "fraud": int(labels[index].sum())}
            for kind, index in groups.items()}


def gates(outcome, references):
    """Predeclared development gates, in priority order."""
    sim_types = {k: v for k, v in outcome["simulation"]["by_type"].items() if k.startswith("F_")}
    serving = references["reference"]["simulation"]["by_type"]
    best_total = max(sum(v["blocked"] for k, v in references[m]["simulation"]["by_type"].items() if k.startswith("F_"))
                     for m in references)
    ceilings = {d: min(FPR_BUDGET, *(references[m][d]["overall"]["fpr"] for m in references))
                for d in ("synthetic", "handbook", "tabformer")}
    return {
        "G1_security": all(v["blocked"] >= serving[k]["blocked"] for k, v in sim_types.items())
                       and sum(v["blocked"] for v in sim_types.values()) >= best_total,
        "G2_false_blocks": all(outcome[d]["overall"]["fpr"] <= ceilings[d] for d in ceilings),
        "G3_handbook": outcome["handbook"]["overall"]["block_recall"]
                       >= references["phase4"]["handbook"]["overall"]["block_recall"],
        "G4_synthetic": outcome["synthetic"]["overall"]["block_recall"]
                        >= references["reference"]["synthetic"]["overall"]["block_recall"],
    }, ceilings


def legit_episode_blocks(outcome):
    return sum(v["blocked"] for k, v in outcome["simulation"]["by_type"].items() if k.startswith("L_"))


def mean_cost(outcome):
    return float(np.mean([outcome[d]["overall"]["proxy_cost_usd"] / outcome[d]["overall"]["rows"] * 1000
                          for d in ("synthetic", "handbook", "tabformer", "simulation")]))


def evaluate_variant(model, validation, references, *, guarded):
    prepared = {}
    for domain, frame in validation.items():
        probability, risk, rules = candidate_scores(model, frame)
        prepared[domain] = (frame, probability, risk, rules, Masks(frame, probability) if guarded else None,
                            frame.groupby("fraud_type").indices)
    trials = []
    for threshold in GRID:
        outcome = {}
        for domain, (frame, probability, risk, rules, masks, groups) in prepared.items():
            block, review = masks.actions(risk, threshold) if guarded else rules.actions(risk, threshold)
            outcome[domain] = {"overall": policy_outcome(frame, block, review),
                               "by_type": by_type(frame, block, review, groups)}
        passed, ceilings = gates(outcome, references)
        trials.append({"threshold": float(threshold), "gates": passed, "legit_episode_blocks": legit_episode_blocks(outcome),
                       "mean_cost_per_1000": mean_cost(outcome), "outcome": outcome})
    key = lambda t: (tuple(not t["gates"][g] for g in ("G1_security", "G2_false_blocks", "G3_handbook", "G4_synthetic")),  # noqa: E731
                     t["legit_episode_blocks"], t["mean_cost_per_1000"], -t["threshold"])
    best = min(trials, key=key)
    return best, ceilings, key


def develop(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = study_inputs()
    existing, _ = bundles()
    state4 = joblib.load(BytesIO((PHASE4 / "frozen.joblib").read_bytes()))
    existing["phase4"] = SimpleNamespace(xgb=state4["xgb"], iso=state4["iso"], order=AUTH_FEATURE_ORDER,
                                         probability=state4["probability"], anomaly=state4["anomaly"],
                                         threshold=state4["threshold"], version="8c5ee1a55585")
    data, fingerprints = development_data()
    validation = {d: data[d]["validation"] for d in data}
    print("development rows", {d: {k: len(v) for k, v in data[d].items()} for d in data}, flush=True)
    references = reference_outcomes(existing, validation)
    variants = {"A_phase4_guard": (SimpleNamespace(**vars(existing["phase4"]), weight=None, hb_alpha=None), True)}
    for hb_alpha in HB_ALPHAS:
        for weight in SIM_WEIGHTS:
            tag = f"w{weight}_hb{hb_alpha}"
            model = fit_candidate(data, weight, AUTH_FEATURE_ORDER, hb_alpha)
            variants[f"B_retrained_guard_{tag}"] = (model, True)
            variants[f"B0_retrained_unguarded_{tag}"] = (model, False)
            variants[f"D_sequence_model_guard_{tag}"] = (fit_candidate(data, weight, SEQ_ORDER, hb_alpha), True)
    complexity = {"A": 0, "B0": 1, "B": 2, "D": 3}
    summary, chosen = {}, None
    for name, (model, guarded) in variants.items():
        best, ceilings, key = evaluate_variant(model, validation, references, guarded=guarded)
        compatible = model.order == AUTH_FEATURE_ORDER
        summary[name] = {"threshold": best["threshold"], "gates": best["gates"], "compatible": compatible,
                         "legit_episode_blocks": best["legit_episode_blocks"],
                         "mean_cost_per_1000": best["mean_cost_per_1000"], "outcome": best["outcome"]}
        print(name, best["threshold"], best["gates"], best["legit_episode_blocks"], round(best["mean_cost_per_1000"], 1),
              flush=True)
        if compatible:   # G0: the serving feature contract (22/23 inputs) must be preserved
            rank = (*key(best)[:3], complexity[name.split("_")[0]])
            if chosen is None or rank < chosen[0]:
                chosen = (rank, name)
    name = chosen[1]
    model, guarded = variants[name]
    frozen = {"name": name, "guarded": guarded, "threshold": summary[name]["threshold"],
              "xgb": model.xgb, "iso": model.iso, "order": model.order, "probability": model.probability,
              "anomaly": model.anomaly, "weight": model.weight, "hb_alpha": model.hb_alpha,
              "ablations": {n: {"threshold": summary[n]["threshold"], "guarded": variants[n][1], "xgb": variants[n][0].xgb,
                                "iso": variants[n][0].iso, "order": variants[n][0].order,
                                "probability": variants[n][0].probability, "anomaly": variants[n][0].anomaly}
                            for n in variants if n != name}}
    payload = {"created_utc": datetime.now(timezone.utc).isoformat(), "fingerprints": fingerprints,
               "partitions": {d: {k: describe(v) for k, v in data[d].items()} for d in data},
               "references": references, "ceilings": ceilings, "variants": summary, "chosen": name,
               "guard_constants": guard_constants(), "sim_dev": SIM_DEV, "hb_alphas": HB_ALPHAS, "superseded": "phase5-20261119-dev-v1-superseded",
               "dependencies": {n: importlib.metadata.version(n) for n in ("numpy", "pandas", "scikit-learn", "xgboost")}}
    if study_inputs() != sources:
        raise RuntimeError("Experiment source changed during development")
    write_json(out / "development.json", payload)
    joblib.dump(frozen, out / "frozen.joblib", compress=3)
    write_json(out / "frozen.json", {"state_sha256": digest(out / "frozen.joblib"),
                                     "development_sha256": digest(out / "development.json"), "sources": sources})
    print(f"Frozen {name} at threshold {frozen['threshold']} in {out}", flush=True)


def guard_constants():
    return {k: getattr(guard, k) for k in ("PROBE_COUNT", "MIN_TRANSFER", "FANOUT_PRIOR_NEW_PAYEES", "VELOCITY_EXCESS",
                                           "CONFIDENT_PROBABILITY", "MIN_HISTORY")}


def describe(frame):
    return {"rows": len(frame), "fraud": int(frame.is_fraud.sum()), "customers": int(frame.user_id.nunique()),
            "start": str(frame.timestamp.min()), "end": str(frame.timestamp.max())}


def study_inputs():
    names = ["src/features.py", "src/risk_engine.py", "src/research_data.py", "src/model_evaluation.py",
             "src/phase4_study.py", "src/external_data.py", "src/synthetic.py", "app/schemas.py",
             "data/generate_dataset.py", *(f"src/phase5/{n}" for n in ("sequence.py", "decision.py", "simulation.py",
                                                                       "tabformer.py", "study.py"))]
    return {n: digest(ROOT / n) for n in names}


# --- Final evaluation ------------------------------------------------------

def final_sets():
    sets = {}
    raw = cohort(SYN_FINAL, "P5FINAL")
    frame = replay_with_sequence(raw)
    cutoff = pd.Timestamp(SYN_FINAL["start_date"], tz="UTC") + pd.Timedelta(days=FINAL_WARMUP_DAYS)
    sets["synthetic_fresh"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    shifted = raw.assign(amount=(raw.amount * AMOUNT_SHIFT).round(2))
    frame = replay_with_sequence(shifted)
    sets["synthetic_amount_shift"] = frame.loc[frame.timestamp.ge(cutoff)].reset_index(drop=True)
    tf_all = tabformer_sequence()
    tf_final = tf_all.loc[tf_all.user_id.map(tf_group).eq(0)]
    sets["tabformer_fresh_customers_2019"] = tf_final.loc[tf_final.timestamp.ge(TF_VAL_END)].reset_index(drop=True)
    sim_raw = simulate(**SIM_FINAL, final=True)
    sim = replay_with_sequence(sim_raw)
    sets["simulation_fresh"] = sim.loc[sim.fraud_type.ne("NONE")].reset_index(drop=True)
    sets["simulation_fresh_history"] = sim.loc[sim.fraud_type.eq("NONE")].reset_index(drop=True)
    sets["stress_original_known"] = stress_frame()
    sets["stress_variations_fresh"] = stress_variations(STRESS_VARIATION_SEED)
    hb_test = handbook_test(handbook_sequence())
    sets["handbook_previously_observed"] = hb_test.loc[hb_test.fraud_type.isin(HB_TRAIN_TYPES)].reset_index(drop=True)
    return sets, {"synthetic_fresh_sha256": fingerprint(raw), "simulation_fresh_sha256": fingerprint(sim_raw)}


def evaluate(args):
    out = args.output.resolve()
    lock = json.loads((out / "frozen.json").read_text(encoding="utf-8"))
    payload = (out / "frozen.joblib").read_bytes()
    if (lock["state_sha256"] != sha256(payload).hexdigest() or lock["sources"] != study_inputs()
            or lock["development_sha256"] != digest(out / "development.json")):
        raise RuntimeError("Frozen local experiment or code changed")
    frozen = joblib.load(BytesIO(payload))
    existing, _ = bundles()
    state4 = joblib.load(BytesIO((PHASE4 / "frozen.joblib").read_bytes()))
    existing["phase4"] = SimpleNamespace(xgb=state4["xgb"], iso=state4["iso"], order=AUTH_FEATURE_ORDER,
                                         probability=state4["probability"], anomaly=state4["anomaly"],
                                         threshold=state4["threshold"])
    with (out / "FINAL_EVALUATION_STARTED").open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(timezone.utc).isoformat() + "\n")
    sets, fingerprints = final_sets()
    candidates = {"phase5": frozen, **{f"ablation_{k}": v for k, v in frozen["ablations"].items()}}
    results, raw_actions = {}, {}
    for set_name, frame in sets.items():
        results[set_name], raw_actions[set_name] = {}, {}
        for name, bundle in existing.items():
            values, blocked, held = existing_actions(bundle, frame)
            results[set_name][name] = {**policy_outcome(frame, blocked, held), **ranking(frame, values["hybrid"]),
                                       "probability": ranking(frame, values["xgb"], values["xgb"]),
                                       "by_type": by_type(frame, blocked, held)}
            raw_actions[set_name][name] = (values["hybrid"], blocked)
        for name, item in candidates.items():
            model = SimpleNamespace(**{k: item[k] for k in ("xgb", "iso", "order", "probability", "anomaly")})
            probability, risk, rules = candidate_scores(model, frame)
            if item["guarded"]:
                block, review = Masks(frame, probability).actions(risk, item["threshold"])
            else:
                block, review = rules.actions(risk, item["threshold"])
            results[set_name][name] = {**policy_outcome(frame, block, review), **ranking(frame, risk),
                                       "probability": ranking(frame, probability, probability),
                                       "by_type": by_type(frame, block, review)}
            raw_actions[set_name][name] = (risk, block)
        print(set_name, {m: (r["block_tp"], r["block_fp"], r["review_fraud"], r["review_legitimate"])
                         for m, r in results[set_name].items() if not m.startswith("ablation")}, flush=True)
    intervals = {}
    for set_name in ("synthetic_fresh", "tabformer_fresh_customers_2019", "simulation_fresh", "synthetic_amount_shift"):
        frame = sets[set_name]
        intervals[set_name] = {f"phase5_vs_{m}": bootstrap(frame, raw_actions[set_name][m], raw_actions[set_name]["phase5"])
                               for m in ("reference", "phase3", "phase4")}
    resources = operational(frozen, sets["synthetic_fresh"])
    version = export_bundle(out / "candidate", frozen, results["synthetic_fresh"]["phase5"])
    write_json(out / "evaluation.json", {
        "fingerprints": fingerprints, "sets": {k: describe(v) for k, v in sets.items()}, "results": results,
        "bootstrap": intervals, "operational": resources, "candidate_version": version,
        "candidate_hashes": {n: digest(out / "candidate" / n) for n in (*FILES, MANIFEST, "phase5_guard.json")},
        "syn_final": SYN_FINAL, "sim_final": SIM_FINAL, "stress_variation_seed": STRESS_VARIATION_SEED,
        "amount_shift": AMOUNT_SHIFT})
    print(f"Phase 5 evaluation complete; candidate {version}", flush=True)


def bootstrap(frame, reference, candidate, draws=200):
    """Customer-cluster paired bootstrap of block recall, false-block rate and AP difference."""
    groups = list(frame.reset_index(drop=True).groupby("user_id", sort=False).indices.values())
    rng = np.random.default_rng(1909)
    y = frame.is_fraud.to_numpy(bool)
    rows = []
    for _ in range(draws):
        index = np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))])
        yy = y[index]
        if not (yy.any() and (~yy).any()):
            continue
        values = []
        for score, block in (reference, candidate):
            b = block[index]
            values.append([average_precision_score(yy, score[index]), (b & yy).sum() / yy.sum(),
                           1e4 * (b & ~yy).sum() / (~yy).sum()])
        rows.append(np.array(values[1]) - np.array(values[0]))
    low, high = np.quantile(rows, [.025, .975], axis=0)
    return {"valid_draws": len(rows), "clusters": len(groups),
            **{k: [float(a), float(b)] for k, a, b in zip(("ap", "block_recall", "false_blocks_per_10k"), low, high)}}


def operational(frozen, frame):
    """Per-event sequence state, model scoring and guard decision, measured one event at a time."""
    rows = frame.iloc[np.linspace(0, len(frame) - 1, 300, dtype=int)]
    model = SimpleNamespace(**{k: frozen[k] for k in ("xgb", "iso", "order", "probability", "anomaly")})
    timings, state = [], SequenceState()
    start_ts = pd.Timestamp("2030-01-01", tz="UTC")
    for i, row in enumerate(rows.to_dict("records")):
        begin = perf_counter()
        ts = start_ts + pd.Timedelta(minutes=i)
        seq = state.features(ts, row["amount"], "CARD_PRESENT", "D", f"M{i % 7}")
        state.record(ts, row["amount"], "CARD_PRESENT", "D", f"M{i % 7}", learn=True, features=seq)
        x = np.array([[row[f] for f in model.order]], dtype=np.float32)
        p = float(fraud_probability(model.xgb.predict(x, output_margin=True), model.probability)[0])
        anomaly = float(normalize_anomaly_score(model.iso.score_samples(x[:, :len(AUTH_FEATURE_ORDER)]), model.anomaly)[0])
        risk = float(blend(p, anomaly, rule_heuristic_score(row)[0]))
        guard.decide(row, {k: row[k] for k in SEQUENCE_FEATURES}, risk, p, frozen["threshold"])
        timings.append(1000 * (perf_counter() - begin))
    tracemalloc.start()
    guard.decide(row, {k: row[k] for k in SEQUENCE_FEATURES}, risk, p, frozen["threshold"])
    SequenceState().features(start_ts, 10.0, "CARD_PRESENT", "D", "M")
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    batch = frame.iloc[:20000]
    begin = perf_counter()
    probability, risk, _ = candidate_scores(model, batch)
    Masks(batch, probability).actions(risk, frozen["threshold"])
    batch_seconds = perf_counter() - begin
    return {"single_event_ms_p50": float(np.median(timings)), "single_event_ms_p95": float(np.quantile(timings, .95)),
            "guard_and_sequence_python_peak_bytes": peak, "batch_rows": len(batch),
            "batch_rows_per_second": len(batch) / batch_seconds}


def export_bundle(path, frozen, result):
    path.mkdir(exist_ok=False)
    if frozen["order"] != AUTH_FEATURE_ORDER:
        raise RuntimeError("Only contract-compatible candidates are exported as serving-format bundles")
    policy = {"block_threshold": frozen["threshold"], "false_block_cost_usd": FALSE_BLOCK_COST,
              "probability_calibration": frozen["probability"]}
    metrics = {"evaluation_scope": "Phase 5 fresh synthetic cohort (seed 880211) after 14-day warm-up, with guard",
               "holdout_rows": result["rows"], "automated_block": {"true_positives": result["block_tp"],
                                                                    "false_positives": result["block_fp"],
                                                                    "missed_fraud": result["block_fn"]}}
    for name, payload in (("decision_policy", policy), ("anomaly_calibration", frozen["anomaly"]),
                          ("metrics", metrics), ("feature_order", AUTH_FEATURE_ORDER),
                          ("phase5_guard", {"variant": frozen["name"], "guarded": frozen["guarded"],
                                            "threshold": frozen["threshold"], "constants": guard_constants(),
                                            "rules": guard.RULES, "sequence_features": SEQUENCE_FEATURES})):
        write_json(path / f"{name}.json", payload)
    joblib.dump(frozen["xgb"], path / "xgb_model.joblib")
    joblib.dump(frozen["iso"], path / "iso_forest.joblib")
    write_manifest(path)
    return load_artifacts(path)[1]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("develop", "evaluate"))
    cli.add_argument("--output", type=Path, required=True)
    arguments = cli.parse_args()
    {"develop": develop, "evaluate": evaluate}[arguments.action](arguments)
