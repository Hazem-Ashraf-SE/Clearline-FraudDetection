"""Guard v5 (`guard-5.0`): Phase 8 guard plus selectively re-admitted Phase 7 components.

Root cause of the Phase 8 trade-off (Phase 9 baseline audit): Phase 8 removed Phase 7's
S8 (10-minute window, amount variation) and S8B (model-corroborated early burst) when
it introduced the 2-minute-cadence S10. Slow card testing (50-150 s gaps) has no 2-minute
cadence, so it lost S8's protection; known-merchant testing lost S8B.

Each component is switchable, so its contribution can be ablated:

* ``s8_variation``: BLOCK when Phase 7's S8 condition holds (CNP <= $5, >= 4 earlier tiny
  CNP attempts in 10 minutes, amount CV >= .15, no duplicate, velocity >= 3 above baseline).
* ``s8b_corroborated``: BLOCK when Phase 7's early-burst condition holds and main risk >= .7.
* ``disagreement_review``: when Phase 7's full decision is BLOCK and Phase 8's is ALLOW,
  return REVIEW. Disagreement is uncertainty, not evidence of fraud.

The precedence is explicit: any Phase 8 BLOCK stands, the S8 components may upgrade a
Phase 8 ALLOW or REVIEW to BLOCK, and disagreement review may only upgrade ALLOW to REVIEW.
No component can downgrade a Phase 8 BLOCK.
"""
import numpy as np

from src.phase7 import decision as g7
from src.phase8 import decision as g8

VERSION = "guard-5.0"
COMPONENTS = ("s8_variation", "s8b_corroborated", "disagreement_review")
EARLY_RISK = .7


def decide(f, s, risk, probability, threshold, specialist, specialist_threshold, review_floor, components):
    d8 = g8.decide(f, s, risk, probability, threshold, specialist, specialist_threshold, review_floor)
    if d8.action == "BLOCK" or d8.rules == ["F1_missing_input"]:
        return d8
    if components.get("s8_variation") and "S8_cnp_micro_burst" in g7.blocking_rules(f, s):
        return g8.Decision("BLOCK", ["P7_S8_cnp_micro_burst"], VERSION)
    if components.get("s8b_corroborated") and g7.early_micro_burst(f, s) and risk >= EARLY_RISK:
        return g8.Decision("BLOCK", ["P7_S8B_cnp_micro_burst_corroborated"], VERSION)
    if components.get("disagreement_review") and d8.action == "ALLOW":
        d7 = g7.decide(f, s, risk, probability, threshold, specialist, specialist_threshold, review_floor)
        if d7.action == "BLOCK":
            return g8.Decision("REVIEW", ["P7_P8_disagreement_review"], VERSION)
    return d8


def combine(p8_block, p8_review, p7_block, s8_mask, early_mask, risk, missing, components):
    """Vectorized ``decide`` given both guards' actions (parity is tested)."""
    block, review = p8_block.copy(), p8_review.copy()
    open_ = ~block & ~missing
    if components.get("s8_variation"):
        add = open_ & s8_mask
        block |= add
        review &= ~add
        open_ &= ~add
    if components.get("s8b_corroborated"):
        add = open_ & early_mask & (risk >= EARLY_RISK)
        block |= add
        review &= ~add
        open_ &= ~add
    if components.get("disagreement_review"):
        review |= open_ & ~review & p7_block
    return block, review


def masks(records):
    return (np.array(["S8_cnp_micro_burst" in g7.blocking_rules(r, r) for r in records], bool),
            np.array([g7.early_micro_burst(r, r) for r in records], bool))
