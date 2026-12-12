"""Non-enforcing decision simulator: what alternative policies would have done (research only).

Each policy maps a payment to ALLOW, STEP_UP, HOLD or BLOCK using decision-time inputs only:
the recorded production decision (model decision + wallet-policy-2 rules), Phase 17 features and,
for the candidate policies, a research candidate's flag. Nothing here is enforced or imported by
serving code; production keeps wallet-policy-2.

Outcome assumptions (explicit, unverified, to be measured on real data):
* BLOCK and HOLD stop the payment (a hold is released only after review).
* STEP_UP stops an account-takeover attacker who lacks the customer's second factor, but NOT an
  authorized-push scam (the victim passes) and NOT a hijacked live session on the victim's own
  device (conservative). Genuine customers pass step-up with friction.
"""
import numpy as np

TAKEOVER = {"F_ato_failed_logins", "F_reset_takeover", "F_mule_fanout", "F_seasoned_mule", "F_ato_low_amount"}


def established(frame, min_payments=3, min_days=30):
    return ((np.expm1(frame["rel_n_prior"]) >= min_payments - 1e-9) & (frame["rel_age_days"] >= min_days)).to_numpy()


def clean_context(frame):
    """No sign of account takeover visible at decision time."""
    return ((frame["device_known"] == 1) & (frame["failed_auth_1h"].fillna(0) == 0)
            & (frame["reset_hours"].fillna(720) >= 24)).to_numpy()


def production(frame):
    status = frame["prod_status"].to_numpy()
    return np.where(status == "DECLINED", "BLOCK", np.where(status == "HELD", "HOLD", "ALLOW")).astype(object)


def amount_only_block(frame):
    """Production BLOCK that came from the model alone (no wallet rule, no locked session)."""
    return ((frame["prod_status"] == "DECLINED") & (frame["prod_model_decision"] == "BLOCK")
            & (frame["prod_rules"].map(len) == 0)).to_numpy()


def policies(frame, candidate_flag=None):
    base = production(frame)
    relax = amount_only_block(frame) & established(frame) & clean_context(frame)
    out = {"P0_production": base}
    p1 = base.copy()
    p1[relax] = "HOLD"
    out["P1_established_recipient_hold"] = p1
    p2 = base.copy()
    p2[relax] = "STEP_UP"
    out["P2_established_recipient_step_up"] = p2
    if candidate_flag is not None:
        p3 = base.copy()
        p3[(base == "ALLOW") & candidate_flag] = "HOLD"
        out["P3_production_plus_candidate_hold"] = p3
        p4 = p1.copy()
        p4[(p4 == "ALLOW") & candidate_flag] = "HOLD"
        out["P4_P1_plus_candidate_hold"] = p4
        p5 = p2.copy()
        p5[(p5 == "ALLOW") & candidate_flag] = "STEP_UP"
        out["P5_P2_plus_candidate_step_up"] = p5
    return out


def outcome(frame, actions):
    y = frame["label"].to_numpy() == 1
    scenario = frame["scenario"].to_numpy()
    takeover = np.isin(scenario, list(TAKEOVER))
    stopped = np.isin(actions, ["BLOCK", "HOLD"]) | ((actions == "STEP_UP") & takeover)
    cents = frame["cents"].to_numpy()
    legit = ~y
    return {
        "fraud_payments": int(y.sum()), "fraud_stopped": float(stopped[y].mean()) if y.any() else None,
        "fraud_value_lost": float(cents[y & ~stopped].sum() / max(cents[y].sum(), 1)),
        "legit_payments": int(legit.sum()),
        "legit_blocked": float((actions[legit] == "BLOCK").mean()), "legit_held": float((actions[legit] == "HOLD").mean()),
        "legit_step_up": float((actions[legit] == "STEP_UP").mean()),
        "legit_any_friction": float((actions[legit] != "ALLOW").mean()),
    }
