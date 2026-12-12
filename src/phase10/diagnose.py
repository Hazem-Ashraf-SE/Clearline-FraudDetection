"""Phase 10 baseline reproduction, root-cause attribution and data-quality (shortcut) audit.

  python -m src.phase10.diagnose --output models/research/phase10-<date>

Reproduction re-runs the Phase 9 final seeds (audit only: nothing here selects a
variant). All root-cause and shortcut analyses use the *diagnosis* half (wallet groups
0-2) of the Phase 10 development simulation and the frozen Phase 5 training cohort;
none uses Phase 10 selection or final data.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
import xgboost

from src.features import AUTH_FEATURE_ORDER
from src.model_evaluation import RuleSignals
from src.phase5 import study as p5
from src.phase5 import simulation as v5
from src.phase5.simulation import DEV_RANGES, FINAL_RANGES
from src.phase8 import decision as g8
from src.phase8 import study as p8
from src.phase9 import combined
from src.phase9 import simulation as sim9
from src.phase9 import study as s9
from src.phase10 import study as st
from src.phase10.data import FEATURES, replay_v5
from src.research_data import DEVELOPMENT, cohort
from src.risk_engine import blend, fraud_probability, normalize_anomaly_score

PAIRS = (("F_CARD_TEST_SLOW_CONSTANT", "L_ARCADE_TOKENS"), ("F_SLOW_ADAPTIVE", "L_ARCADE_ADAPTIVE"),
         ("F_CARD_TEST_KNOWN_MERCHANT", "L_INAPP_MICRO"), ("F_CARD_TEST_SLOW", "L_INAPP_MICRO"))
CONTEXT_ONLY = ("hour", "day_of_week", "is_weekend", "is_late_night", "is_unusual_hour", "user_avg_amount",
                "seq_history_n", "txns_last_24h")
write_json = p5.write_json


def production_parts(frame, reference):
    x = frame[reference.order].to_numpy(np.float32)
    rules = RuleSignals.from_frame(frame[[*AUTH_FEATURE_ORDER, "session_verified"]])
    sup = fraud_probability(reference.xgb.predict(x, output_margin=True), reference.probability)
    ano = normalize_anomaly_score(reference.iso.score_samples(x), reference.anomaly)
    block, _ = rules.actions(blend(sup, ano, rules.score), reference.threshold)
    return {"supervised": sup, "anomaly": ano, "rules": rules.score}, block, rules


def component_necessity(frame, reference, kinds):
    """Blocks that remain when one blend component is replaced by its median on ordinary history."""
    parts, block, rules = production_parts(frame, reference)
    history = frame.fraud_type.eq("NONE").to_numpy()
    out = {}
    for name in parts:
        alt = {k: (np.full(len(frame), np.median(v[history])) if k == name else v) for k, v in parts.items()}
        kept = rules.override | ((blend(alt["supervised"], alt["anomaly"], alt["rules"]) >= reference.threshold)
                                 & ~rules.force_hold)
        out[name] = {k: int((kept & block & frame.fraud_type.eq(k).to_numpy()).sum()) for k in kinds}
    out["blocked"] = {k: int((block & frame.fraud_type.eq(k).to_numpy()).sum()) for k in kinds}
    out["rows"] = {k: int(frame.fraud_type.eq(k).sum()) for k in kinds}
    out["mean_components"] = {k: {n: float(v[frame.fraud_type.eq(k).to_numpy()].mean()) for n, v in parts.items()}
                              for k in kinds}
    return out


def contributions(frame, reference, kinds, top=8):
    x = frame[reference.order].to_numpy(np.float32)
    values = reference.xgb.get_booster().predict(xgboost.DMatrix(x), pred_contribs=True)[:, :-1]
    table = pd.DataFrame(values, columns=reference.order).assign(kind=frame.fraud_type.to_numpy())
    mean = table.groupby("kind").mean()
    out = {}
    for k in kinds:
        row = mean.loc[k].sort_values(key=np.abs, ascending=False)[:top]
        out[k] = {f: round(float(v), 3) for f, v in row.items()}
    return out


def separability(frame, pairs, features=FEATURES):
    out = {}
    for fraud, legit in pairs:
        part = frame.loc[frame.fraud_type.isin([fraud, legit])]
        if part.fraud_type.nunique() < 2:
            continue
        y = part.fraud_type.eq(fraud)
        auc = {f: float(roc_auc_score(y, part[f])) for f in features if part[f].nunique() > 1}
        best = sorted(auc.items(), key=lambda kv: -abs(kv[1] - .5))[:6]
        out[f"{fraud}_vs_{legit}"] = {"rows": [int(y.sum()), int((~y).sum())],
                                      "most_separating": {k: round(v, 3) for k, v in best}}
    return out


def twins(n_wallets, seed):
    """Controlled look-alike pairs: identical generator, label assigned by wallet parity.

    Constant $1 or $2 CNP at a known merchant, timing from the shared profiles. No
    observable can separate the labels, so any policy's block-rate difference is noise.
    """
    from src.phase10.simulation import PROFILES, gap
    rng = np.random.default_rng(seed)
    pool = [f"TW-M{k}" for k in range(4000)]
    events = []
    for index in range(n_wallets):
        w = v5.Wallet(f"TW-W{index:05d}", rng, pool)
        end = w.history((pd.Timestamp("2026-04-01", tz="UTC") + pd.Timedelta(days=int(rng.integers(0, 60))))
                        .to_pydatetime(), int(rng.integers(20, 41)))
        fraud = index % 2
        kind = "F_TWIN" if fraud else "L_TWIN"
        t, merchant, value = end + timedelta(hours=float(rng.uniform(8, 60))), rng.choice(w.merchants), float(
            rng.choice([1.0, 2.0]))
        profile = str(rng.choice(list(PROFILES)))
        for _ in range(rng.integers(4, 9)):
            w.add(t, value, "CARD_NOT_PRESENT", merchant=merchant, label=fraud, kind=kind)
            t += gap(rng, profile)
        events.extend(w.events)
    frame = pd.DataFrame(events).sort_values(["timestamp", "user_id"], kind="stable").reset_index(drop=True)
    frame["transaction_id"] = [f"TW-T{i:08d}" for i in range(len(frame))]
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True)
    return frame


def retime_daytime(raw):
    """Move every episode forward so it starts at local noon (gaps unchanged; history untouched)."""
    out = raw.copy()
    episode = out.fraud_type.ne("NONE")
    first = out.loc[episode].groupby("user_id").timestamp.min()
    shift = ((12 - first.dt.hour) % 24).astype(int)
    out.loc[episode, "timestamp"] = out.loc[episode, "timestamp"] + pd.to_timedelta(
        out.loc[episode, "user_id"].map(shift), unit="h")
    return out.sort_values(["timestamp", "user_id"], kind="stable").reset_index(drop=True)


def action_rates(frame, m, names=("production", "phase9")):
    out = st.systems(frame, m, {})
    kinds = sorted(k for k in frame.fraud_type.unique() if k != "NONE")
    return {n: {k: {"rows": int(frame.fraud_type.eq(k).sum()),
                    "blocked": int((out[n][0] & frame.fraud_type.eq(k).to_numpy()).sum()),
                    "reviewed": int((out[n][1] & frame.fraud_type.eq(k).to_numpy()).sum())} for k in kinds}
            for n in names}


def phase9_paths(frame, m, kinds):
    """First rule on the Phase 9 decision path per scenario (scalar guard)."""
    probability, risk, specialist = p8.scores(frame, m.main, SimpleNamespace(**m.item8["specialist"]))
    previous = g8.configure(**{k: m.item8[k] for k in p8.CONSTANT_KEYS})
    from src.phase7 import decision as g7
    fanout, g7.FANOUT_EXPOSURE = g7.FANOUT_EXPOSURE, 1.0
    F = [*AUTH_FEATURE_ORDER, "session_verified"]
    try:
        records = frame[FEATURES].to_dict("records")
        out = {}
        for kind in kinds:
            table = {}
            for i in np.flatnonzero(frame.fraud_type.eq(kind).to_numpy()):
                f = {k: records[i][k] for k in F}
                d = combined.decide(f, records[i], float(risk[i]), float(probability[i]), m.base["threshold"],
                                    float(specialist[i]), m.base["specialist_threshold"], m.base["review_floor"],
                                    m.base["components"])
                key = f"{d.action}:{d.rules[0] if d.rules else 'no_signal'}"
                table[key] = table.get(key, 0) + 1
            out[kind] = dict(sorted(table.items(), key=lambda kv: -kv[1]))
        return out
    finally:
        g8.configure(**previous)
        g7.FANOUT_EXPOSURE = fanout


def false_block_profile(frame, m, kinds):
    """Amounts, gaps, history and scores of Phase 9 false blocks on micro look-alikes."""
    out = st.systems(frame, m, {})
    block = out["phase9"][0]
    _, risk, p7_added, _, _ = st.phase9_run(frame, m)
    result = {}
    for kind in kinds:
        rows = frame.fraud_type.eq(kind).to_numpy() & block
        part = frame.loc[rows]
        result[kind] = {"false_blocks": int(rows.sum()), "from_s8_s8b": int((rows & p7_added).sum()),
                        "amount_quantiles": part.amount.quantile([.1, .5, .9]).round(2).tolist(),
                        "gap_minutes_quantiles": part.time_since_prev_txn_min.quantile([.1, .5, .9]).round(2).tolist(),
                        "history_n_median": float(part.seq_history_n.median()) if len(part) else None,
                        "known_merchant_share": float(part.seq_target_new.eq(0).mean()) if len(part) else None,
                        "main_risk_median": float(np.median(risk[rows])) if rows.any() else None,
                        "tiny_cnp_10m_median": float(part.seq_cnp_tiny_10m.median()) if len(part) else None}
    return result


def missing_age_path(raw, m):
    """Which features and decisions change when payee age is withheld (diagnosis half)."""
    full = replay_v5(raw)
    gone = replay_v5(raw.assign(recipient_age_days=""))
    changed = [c for c in FEATURES if (full[c].to_numpy() != gone[c].to_numpy()).any()]
    a, b = st.systems(full, m, {}), st.systems(gone, m, {})
    y = full.is_fraud.to_numpy(bool)
    out = {"features_changed": changed}
    for name in ("production", "phase8", "phase9"):
        allow_a, allow_b = ~a[name][0] & ~a[name][1], ~b[name][0] & ~b[name][1]
        newly = allow_b & ~allow_a & y
        out[name] = {"fraud_newly_allowed": int(newly.sum()),
                     "by_type": full.loc[newly].fraud_type.value_counts().to_dict()}
    _, risk_a, *_ = st.phase9_run(full, m)
    _, risk_b, *_ = st.phase9_run(gone, m)
    trans = full.seq_is_transfer.eq(1).to_numpy() & y
    out["main_risk_drop_fraud_transfers"] = float(np.median(risk_a[trans] - risk_b[trans])) if trans.any() else None
    imputed = st.phase9_run(st.recent_frame(gone), m)[1]
    out["main_risk_restored_by_recent_imputation"] = (float(np.median(imputed[trans] - risk_b[trans]))
                                                      if trans.any() else None)
    return out


def training_lookalikes():
    """Production training cohort: tiny repeated CNP attempts by label (shortcut evidence)."""
    frame = p8.replay_v4(cohort(DEVELOPMENT, "DEV"))
    tiny = (frame.channel.eq("CARD_NOT_PRESENT") if "channel" in frame else frame.seq_is_cnp.eq(1))
    repeat = tiny & frame.amount.le(5) & frame.txns_last_10min.ge(2)
    return {"rows": int(len(frame)), "tiny_repeat_cnp_fraud": int((repeat & frame.is_fraud.eq(1)).sum()),
            "tiny_repeat_cnp_legitimate": int((repeat & frame.is_fraud.eq(0)).sum()),
            "fraud_types": frame.loc[repeat].fraud_type.value_counts().to_dict()}


def shortcut_audit(frame):
    episodes = frame.loc[frame.fraud_type.ne("NONE")]
    y = episodes.is_fraud.eq(1)
    out = {}
    for f in CONTEXT_ONLY:
        if episodes[f].nunique() > 1:
            out[f] = round(float(roc_auc_score(y, episodes[f])), 3)
    return out


def reproduction(m):
    """Phase 9 final numbers from their recorded seeds (audit only)."""
    reported = json.loads((st.PHASE9 / "evaluation.json").read_text(encoding="utf-8"))["results"]
    raw = sim9.simulate(s9.SIM_FINAL["n_wallets"], s9.SIM_FINAL["seed"], s9.SIM_FINAL["prefix"],
                        (*sim9.DEV_KINDS, *sim9.FINAL_ONLY_V9), ranges=FINAL_RANGES, start=s9.SIM_FINAL["start"])
    rows = {}
    for label, source, key in (("full", raw, "simulation_fresh"),
                               ("no_recipient_age", raw.assign(recipient_age_days=""), "simulation_fresh_no_recipient_age")):
        frame = replay_v5(source)
        frame = frame.loc[frame.fraud_type.ne("NONE")].reset_index(drop=True)
        out = st.systems(frame, m, {})
        for name in ("production", "phase8", "phase9"):
            mine = p5.by_type(frame, out[name][0], out[name][1])
            theirs = reported[key][name]["by_type"]
            diff = {k: {"ours": v, "reported": {x: theirs[k][x] for x in ("rows", "blocked", "reviewed", "fraud")}}
                    for k, v in mine.items() if {x: theirs[k][x] for x in ("rows", "blocked", "reviewed", "fraud")} != v}
            allowed = int((~out[name][0] & ~out[name][1] & frame.is_fraud.to_numpy(bool)).sum())
            rows[f"{label}:{name}"] = {"identical_types": len(mine) - len(diff), "types": len(mine),
                                       "discrepancies": diff, "fraud_allowed": allowed,
                                       "reported_fraud_allowed": reported[key][name]["overall"]["fraud_allowed"]}
    return rows


def run(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    m = st.Models()
    audit = {"created_utc": datetime.now(timezone.utc).isoformat(), "reproduction": reproduction(m)}
    write_json(out / "baseline-audit.json", audit)
    print("reproduced", {k: (v["identical_types"], v["types"], v["fraud_allowed"], v["reported_fraud_allowed"])
                         for k, v in audit["reproduction"].items()}, flush=True)
    raw, frame = st.dev_simulation()
    groups = frame.user_id.map(p5.sim_group).isin(st.DIAGNOSIS_GROUPS)
    diag = frame.loc[groups].reset_index(drop=True)
    diag_raw = raw.loc[raw.user_id.map(p5.sim_group).isin(st.DIAGNOSIS_GROUPS)].reset_index(drop=True)
    kinds = sorted({k for pair in PAIRS for k in pair} | {"L_DIGITAL_HABIT", "F_LOW_FREQUENCY_TEST"})
    twin = replay_v5(twins(1600, 424243))
    twin_e = twin.loc[twin.fraud_type.ne("NONE")].reset_index(drop=True)
    retimed = replay_v5(retime_daytime(diag_raw))
    root = {
        "production_component_necessity": component_necessity(diag, m.reference, kinds),
        "production_feature_contributions": contributions(diag, m.reference, kinds),
        "separability_auc": separability(diag, PAIRS),
        "controlled_twins": {"rates": action_rates(twin_e, m), "separability": separability(
            twin_e, (("F_TWIN", "L_TWIN"),))},
        "training_cohort_lookalikes": training_lookalikes(),
        "phase9_paths": phase9_paths(diag, m, kinds),
        "phase9_micro_false_blocks": false_block_profile(diag, m, ("L_INAPP_MICRO", "L_ARCADE_TOKENS",
                                                                   "L_ARCADE_ADAPTIVE", "L_DIGITAL_HABIT")),
        "missing_recipient_age": missing_age_path(diag_raw, m),
        "shortcut_auc_context_only": shortcut_audit(diag),
        "retimed_daytime": {"original": action_rates(diag.loc[diag.fraud_type.ne("NONE")].reset_index(drop=True), m),
                            "retimed": action_rates(retimed.loc[retimed.fraud_type.ne("NONE")].reset_index(drop=True),
                                                    m)},
    }
    write_json(out / "root-cause.json", root)
    print("root cause written", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    run(cli.parse_args())
