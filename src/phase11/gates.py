"""Candidate governance gates. Reports evidence gaps; cannot enable or promote a model."""
GATES = {
    "offline": {
        "identity_verified": ("eq", True), "frozen_artifacts_unchanged": ("eq", True),
        "temporal_leakage_violations": ("max", 0), "unknown_labels_used_as_legitimate": ("max", 0),
        "regression_failures": ("max", 0), "parity_decision_flips": ("max", 0),
    },
    "controlled_shadow": {
        "shadow_default_off": ("eq", True), "shadow_enforced": ("eq", False),
        "shadow_payment_integrity_violations": ("max", 0), "failure_isolation_verified": ("eq", True),
        "admin_access_verified": ("eq", True), "critical_security_incidents": ("max", 0),
    },
    "restricted_pilot": {
        "provenance": ("eq", "authorized_real"), "independent_validation_signed": ("eq", True),
        "risk_approval_signed": ("eq", True), "thresholds_approved": ("eq", True),
        "shadow_days": ("min", 30), "mature_test_payments": ("min", 100000), "confirmed_test_fraud": ("min", 200),
        "recall": ("min", .90), "recall_ci95_lower": ("min", .85), "precision": ("min", .20),
        "false_positive_rate": ("max", .01), "review_rate": ("max", .02), "legitimate_disruption_rate": ("max", .01),
        "fraud_value_intercepted": ("min", .95), "p95_decision_latency_ms": ("max", 50), "p99_decision_latency_ms": ("max", 100),
        "scoring_failure_rate": ("max", .001), "missing_required_telemetry_rate": ("max", .01), "score_drift_psi": ("max", .20),
        "worst_critical_cohort_recall_drop": ("max", .05), "critical_security_incidents": ("max", 0),
        "payment_integrity_violations": ("max", 0), "unreviewed_backlog_over_sla": ("max", 0),
        "rollback_drill_passed": ("eq", True), "staffed_review_capacity_verified": ("eq", True),
    },
    "production": {
        "pilot_days": ("min", 90), "mature_pilot_payments": ("min", 1000000),
        "production_risk_approval_signed": ("eq", True), "legal_privacy_review_signed": ("eq", True),
        "operational_owner_signed": ("eq", True), "incident_response_drill_passed": ("eq", True),
    },
}


def assess(evidence, stage):
    """Stages inherit earlier gates. Missing/invalid evidence always fails closed."""
    if stage not in GATES:
        raise ValueError("Unknown deployment stage")
    checks = []
    for name, gates in GATES.items():
        for metric, (operator, threshold) in gates.items():
            value = evidence.get(metric)
            if operator == "eq":
                passed = type(value) is type(threshold) and value == threshold
            else:
                from math import isfinite
                valid = isinstance(value, (float, int)) and not isinstance(value, bool) and isfinite(value)
                passed = valid and (value <= threshold if operator == "max" else value >= threshold)
            checks.append({"stage": name, "metric": metric, "observed": value, "operator": operator,
                           "candidate_threshold": threshold, "passed": bool(passed)})
        if name == stage:
            break
    return {"stage": stage, "evidence_satisfies_candidate_gates": all(c["passed"] for c in checks),
            "promotion_authorized": False, "checks": checks,
            "notice": "Candidate thresholds require real-world validation and operational risk approval. This tool never promotes or configures a model."}
