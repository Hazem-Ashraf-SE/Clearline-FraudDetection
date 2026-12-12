"""Continuous-improvement controls (Layer I): label quality, drift and promotion gating.

None of these learn online. They decide which outcomes may become training labels and
whether a candidate may be *proposed* for promotion. Approval is a separate human step.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

LABEL_SOURCES = {"chargeback": 3, "customer_confirmed": 2, "analyst_confirmed": 1, "analyst_suspected": 0}
MATURITY = timedelta(days=60)


@dataclass(frozen=True)
class OutcomeRecord:
    event_time: datetime
    source: str
    fraud: bool
    recorded_at: datetime
    second_review: bool = False      # an independent analyst confirmed the first analyst's conclusion


def label_status(record, now):
    """'trusted', 'provisional' or 'excluded'. Analyst conclusions alone are never trusted labels."""
    if record.source not in LABEL_SOURCES or record.recorded_at < record.event_time:
        return "excluded"
    mature = now - record.event_time >= MATURITY
    if record.source in ("chargeback", "customer_confirmed"):
        return "trusted" if mature else "provisional"
    if record.source == "analyst_confirmed" and record.second_review and mature:
        return "trusted"
    return "provisional"


def resolve(records, now):
    """Strongest trusted outcome per event; conflicting trusted outcomes are excluded for manual review."""
    trusted = [r for r in records if label_status(r, now) == "trusted"]
    if not trusted:
        return None
    if len({r.fraud for r in trusted}) > 1:
        return "conflict"
    return max(trusted, key=lambda r: LABEL_SOURCES[r.source]).fraud


def psi(reference, current, bins=10):
    """Population stability index with reference-decile bins (smoothed)."""
    reference, current = np.asarray(reference, float), np.asarray(current, float)
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    edges[0], edges[-1] = -np.inf, np.inf
    a = np.histogram(reference, edges)[0] + .5
    b = np.histogram(current, edges)[0] + .5
    a, b = a / a.sum(), b / b.sum()
    return float(np.sum((b - a) * np.log(b / a)))


def drift_status(value):
    return "stable" if value < .1 else "watch" if value < .25 else "investigate"


REQUIRED_GATES = ("security", "card_testing", "legitimate_payments", "customer_friction", "trusted_session",
                  "generalization", "governance", "infrastructure", "real_data", "regulatory")


def promotion_verdict(gates):
    """Map gate results to the highest permissible recommendation. Missing gates count as failed."""
    failed = [g for g in REQUIRED_GATES if not gates.get(g, False)]
    critical = {"security", "infrastructure", "governance"}
    if critical & set(failed):
        return "EXPERIMENTAL", failed
    if failed == ["real_data"] or failed == ["real_data", "regulatory"]:
        return "SHADOW_MODE", failed
    if failed:
        return "SHADOW_MODE" if "real_data" in failed else "EXPERIMENTAL", failed
    return "STAGING_CANDIDATE (requires independent validation and approval)", failed
