"""History-maturity eligibility for research and shadow scoring (non-enforcing).

A wallet is MATURE for a payment only when, at decision time, it has enough observed approved
payments, they span enough days, and the history-dependent features exist. Otherwise it is NEW
(no observed approved payment) or SPARSE. Ineligible payments keep the production decision: the
research candidate never scores them. Thresholds are chosen on development data only.
"""
from dataclasses import asdict, dataclass

import numpy as np

KEY_FEATURES = ("amt_vs_median", "hour_dev", "device_known")
TOLERANCE = .002      # absolute slack when comparing legitimate flag rates on the same payments


@dataclass(frozen=True)
class Eligibility:
    min_payments: int
    min_span_days: float

    def tiers(self, frame):
        count, span = frame["hist_count"].to_numpy(), frame["hist_span_days"].to_numpy()
        complete = ~frame[list(KEY_FEATURES)].isna().any(axis=1).to_numpy()
        mature = (count >= self.min_payments) & (span >= self.min_span_days) & complete
        return np.where(count == 0, "new", np.where(mature, "mature", "sparse"))

    def to_dict(self):
        return asdict(self)


GRID = [Eligibility(n, d) for n in (3, 5, 8, 12, 20) for d in (7, 14, 21, 28)]


def choose(frame, flagged, production_flagged):
    """Most permissive rule (largest eligible share) under which the candidate flags no more
    legitimate payments than production does on the SAME eligible payments (+ TOLERANCE).
    Returns (rule or None, table of every grid point)."""
    legit = frame["label"].to_numpy() == 0
    table, best = [], None
    for rule in GRID:
        mature = rule.tiers(frame) == "mature"
        rows = mature & legit
        cand = float(flagged[rows].mean()) if rows.any() else float("nan")
        prod = float(production_flagged[rows].mean()) if rows.any() else float("nan")
        share = float(mature.mean())
        ok = rows.any() and cand <= prod + TOLERANCE
        table.append({**rule.to_dict(), "eligible_share": share, "candidate_legit_flag_rate": cand,
                      "production_legit_flag_rate_on_same": prod, "accepted": bool(ok)})
        if ok and (best is None or share > best[1]):
            best = (rule, share)
    return (best[0] if best else None), table
