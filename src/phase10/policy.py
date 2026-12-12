"""Guard v6 (`guard-6.0`): the Phase 9 decision system plus evidence-scoped Phase 10 layers.

The base is unchanged: ``src.phase9.combined.decide`` with the Phase 9 frozen components
(Phase 8 guard plus Phase 7 S8/S8B). Phase 10 layers are switchable for ablation:

* ``missing_age`` ("none" | "sensitivity" | "worst_case"): the transfer's payee age is
  missing. The base guard already treats an unknown payee as young, but the model input
  ``is_recent_recipient`` is 0 when the age is missing, so absence lowered model risk.
  The decision is evaluated twice, with the model scored as if the payee were recent and
  as given. "sensitivity" keeps the decision when both agree and otherwise takes the
  milder one, raised to at least REVIEW. "worst_case" takes the more severe one. Nothing
  is assumed about the unknown value; only decision-relevant uncertainty costs friction.
* ``sustained_tiny`` (int K or 0): S11 BLOCKs a card-not-present attempt of at most $5
  after at least K earlier tiny CNP attempts in 30 minutes with velocity above the
  matured baseline. It targets slow card testing, which never reaches S10's 2-minute
  cadence.
* ``micro_relationship`` (int M or 0): R5 caps a BLOCK of a tiny CNP attempt to REVIEW
  when the merchant has at least M admitted tiny purchases older than 24 hours and the
  session is familiar. Account takeover still blocks; R5 never allows.
* ``known_merchant_review`` (float risk or 0.0 = off): R6 reviews instead of blocking
  the Phase 7 S8/S8B additions at a known merchant in a familiar session when main risk
  is below the given value.

Precedence: missing-age resolution, then S11 may add a BLOCK, then R6 and R5 may cap a
BLOCK to REVIEW. No layer can produce ALLOW from REVIEW or BLOCK.
"""
import numpy as np

from src.phase8 import decision as g8
from src.phase9 import combined

VERSION = "guard-6.0"
TINY = 5.0
S11_EXCESS = 1
RANK = {"ALLOW": 0, "REVIEW": 1, "BLOCK": 2}
RULES = {
    "M1_missing_age_sensitive": "Payee age missing and the decision depends on it",
    "M2_missing_age_worst_case": "Payee age missing; the more severe decision is used",
    "S11_sustained_tiny_cnp": "Sustained tiny card-not-present attempts above the wallet's baseline",
    "R5_micro_relationship": "Established micro-purchase relationship with this merchant; reviewed, not blocked",
    "R6_known_merchant_variation_review": "Varying tiny amounts at a known merchant without model corroboration",
}
DEFAULT = {"missing_age": "none", "sustained_tiny": 0, "micro_relationship": 0, "known_merchant_review": 0.0}


def _tiny_cnp(f, s):
    return bool(s["seq_is_cnp"] and f["amount"] <= TINY)


def _resolve(given, recent, mode):
    if mode == "worst_case":
        chosen = max(given, recent, key=lambda d: RANK[d.action])
        if chosen.action != given.action:
            return g8.Decision(chosen.action, [*chosen.rules, "M2_missing_age_worst_case"], VERSION)
        return given
    if given.action == recent.action:
        return given
    milder = min(given, recent, key=lambda d: RANK[d.action])
    if milder.action == "ALLOW":
        return g8.Decision("REVIEW", ["M1_missing_age_sensitive"], VERSION)
    return g8.Decision(milder.action, [*milder.rules, "M1_missing_age_sensitive"], VERSION)


def decide(f, s, scores, scores_recent, base, options):
    """``scores`` = (risk, probability, specialist); ``scores_recent`` the same with the payee scored as recent.

    ``base`` = dict(threshold, specialist_threshold, review_floor, components) of the Phase 9 system.
    """
    def run(sc):
        risk, probability, specialist = sc
        return combined.decide(f, s, risk, probability, base["threshold"], specialist, base["specialist_threshold"],
                               base["review_floor"], base["components"])

    o = {**DEFAULT, **options}
    d = run(scores)
    if o["missing_age"] != "none" and s["seq_recipient_age_known"] == 0 and d.rules != ["F1_missing_input"]:
        d = _resolve(d, run(scores_recent), o["missing_age"])
    if d.rules == ["F1_missing_input"]:
        return d
    tiny = _tiny_cnp(f, s)
    if (o["sustained_tiny"] and d.action != "BLOCK" and tiny and s["seq_cnp_tiny_30m"] >= o["sustained_tiny"]
            and s["seq_velocity_excess"] >= S11_EXCESS):
        d = g8.Decision("BLOCK", ["S11_sustained_tiny_cnp"], VERSION)
    familiar = g8.familiar_context(f)
    if (d.action == "BLOCK" and d.rules and d.rules[0].startswith(("P7_S8_", "P7_S8B_")) and familiar
            and not s["seq_target_new"] and scores[0] < o["known_merchant_review"]):
        d = g8.Decision("REVIEW", ["R6_known_merchant_variation_review"], VERSION)
    if (d.action == "BLOCK" and o["micro_relationship"] and tiny and familiar and d.rules != ["takeover_override"]
            and s["seq_micro_relationship"] >= o["micro_relationship"]):
        d = g8.Decision("REVIEW", [*d.rules, "R5_micro_relationship"], VERSION)
    return d


class Layers:
    """Vectorized ``decide`` on top of Phase 9 outputs (parity is tested)."""

    def __init__(self, frame, records, takeover):
        self.tiny = (frame.seq_is_cnp.to_numpy() == 1) & (frame.amount.to_numpy(float) <= TINY)
        self.tiny30 = frame.seq_cnp_tiny_30m.to_numpy()
        self.excess = frame.seq_velocity_excess.to_numpy()
        self.familiar = np.array([g8.familiar_context(r) for r in records], bool)
        self.known_target = frame.seq_target_new.to_numpy() == 0
        self.micro = frame.seq_micro_relationship.to_numpy()
        self.age_missing = frame.seq_recipient_age_known.to_numpy() == 0
        self.takeover = takeover

    def apply(self, given, recent, p7_added, risk, missing, options):
        """``given``/``recent`` = (block, review) of Phase 9 under the two scorings; ``p7_added`` = S8/S8B additions."""
        o = {**DEFAULT, **options}
        block, review = given[0].copy(), given[1].copy()
        if o["missing_age"] != "none":
            rank_g = np.where(given[0], 2, np.where(given[1], 1, 0))
            rank_r = np.where(recent[0], 2, np.where(recent[1], 1, 0))
            if o["missing_age"] == "worst_case":
                rank = np.maximum(rank_g, rank_r)
            else:
                rank = np.where(rank_g == rank_r, rank_g, np.maximum(np.minimum(rank_g, rank_r), 1))
            rank = np.where(self.age_missing & ~missing, rank, rank_g)
            block, review = rank == 2, rank == 1
        live = ~missing
        if o["sustained_tiny"]:
            add = live & ~block & self.tiny & (self.tiny30 >= o["sustained_tiny"]) & (self.excess >= S11_EXCESS)
            block |= add
            review &= ~add
            p7_added = p7_added & ~add
        km = live & block & p7_added & self.familiar & self.known_target & (risk < o["known_merchant_review"])
        block &= ~km
        review |= km
        if o["micro_relationship"]:
            cap = (live & block & self.tiny & self.familiar & ~self.takeover
                   & (self.micro >= o["micro_relationship"]))
            block &= ~cap
            review |= cap
        return block, review
