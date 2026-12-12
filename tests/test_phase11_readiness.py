"""Synthetic fixtures for the read-only real-feed adapter, maturity and leakage checks."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import pytest

from src.phase11.real_validation import build_cases, normalize, validate_extract, validate_file

ROOT = Path(__file__).resolve().parents[1]
opaque = lambda value: sha256(value.encode()).hexdigest()[:32]


def payment(key, time, **overrides):
    return {"id": opaque(key), "wallet_id": opaque("wallet"), "recipient_id": opaque("recipient"),
            "device_id": opaque("device"), "event_time": time, "observed_at": time, "cents": 1000, "balance_cents": 100000,
            "currency": "USD", "session_verified": True, "authorization_outcome": "APPROVED", "authorization_known_at": time,
            "cohort": "consumer", **overrides}


def fixture():
    return {"provenance": {"kind": "synthetic_fixture", "description": "Invented fixture only; no real customer outcomes"},
            "payments": [
                payment("train", "2026-01-01T12:00:00Z", outcomes=[{"kind": "confirmed_fraud", "known_at": "2026-03-05T00:00:00Z"}]),
                payment("unknown", "2026-01-02T12:00:00Z"),
                payment("test", "2026-07-01T12:00:00Z", outcomes=[{"kind": "confirmed_legitimate", "known_at": "2026-09-05T00:00:00Z"}],
                        recipient_created_at="2025-01-01T00:00:00Z", recipient_observed_at="2026-07-01T11:00:00Z",
                        session_started_at="2026-07-01T11:00:00Z", session_observed_at="2026-07-01T11:00:00Z"),
                payment("immature", "2026-10-30T12:00:00Z", outcomes=[{"kind": "confirmed_fraud", "known_at": "2026-10-31T00:00:00Z"}]),
            ], "auth_events": [], "auth_coverage": []}


def build(extract):
    return build_cases(extract, "2026-07-01T00:00:00Z", "2026-11-01T00:00:00Z")


def test_mature_labels_only_unknowns_never_become_legitimate():
    cases, meta, quality = build(fixture())
    assert [r["label"] for r in meta] == [1, None, 0, None]
    assert [r["partition"] for r in meta] == ["train", "train", "test", "test"]
    assert quality["eligible_labels"] == 2
    assert meta[1]["label_state"] == "unresolved" and not meta[1]["eligible"]
    assert meta[-1]["label_state"] == "confirmed_fraud" and not meta[-1]["mature"]
    assert len(cases) == 4


def test_future_labels_and_conflicting_disputes_are_excluded():
    extract = fixture()
    extract["payments"][0]["outcomes"] = [{"kind": "confirmed_fraud", "known_at": "2026-08-01T00:00:00Z"}]
    extract["payments"][2]["outcomes"].append({"kind": "chargeback", "known_at": "2026-09-10T00:00:00Z"})
    _, meta, _ = build(extract)
    assert meta[0]["label"] is None  # training cannot see labels known after cutoff
    assert meta[2]["label_state"] == "unresolved" and meta[2]["label"] is None


def test_history_is_strictly_point_in_time_and_never_uses_final_labels():
    extract = fixture()
    future = payment("future", "2026-08-01T00:00:00Z")
    equal = payment("equal-time", "2026-07-01T12:00:00Z")
    late = payment("late", "2026-06-01T00:00:00Z", observed_at="2026-07-02T00:00:00Z")
    extract["payments"] += [future, equal, late]
    cases, _, quality = build(extract)
    row = next(r for r in cases if r["reference"] == opaque("test"))
    assert len(row["history"]) == 2
    assert all(h["at"] < row["payment"]["at"] for h in row["history"])
    # A later fraud label cannot retrospectively remove historical approved activity.
    assert row["history"][0]["learn"] == 1
    assert quality["late_events_not_scored"] == 1
    changed = deepcopy(extract)
    changed["payments"][0]["outcomes"] = []
    assert build(changed)[0] == cases


def test_authorization_outcomes_only_affect_history_when_known_before_payment():
    extract = fixture()
    extract["payments"][0]["authorization_known_at"] = "2026-08-01T00:00:00Z"
    cases, _, _ = build(extract)
    row = next(r for r in cases if r["reference"] == opaque("test"))
    assert row["history"][0]["learn"] == 0


def test_telemetry_availability_and_future_auth_are_explicit():
    extract = fixture()
    extract["auth_coverage"] = [{"wallet_id": opaque("wallet"), "start": "2026-05-01T00:00:00Z",
                                  "end": "2026-07-01T12:00:00Z", "known_at": "2026-07-01T12:00:00Z"}]
    for time, kind, observed in [("2026-07-01T10:30:00Z", "failure", "2026-07-01T10:30:00Z"),
                                 ("2026-07-01T10:40:00Z", "failure", "2026-07-02T10:40:00Z"),
                                 ("2026-07-01T10:00:00Z", "password_reset", "2026-07-01T10:00:00Z"),
                                 ("2026-07-02T10:00:00Z", "password_reset", "2026-07-02T10:00:00Z")]:
        extract["auth_events"].append({"wallet_id": opaque("wallet"), "event_time": time, "observed_at": observed, "kind": kind})
    cases, _, _ = build(extract)
    row = next(r for r in cases if r["reference"] == opaque("test"))
    assert row["context"]["auth"] == {"failedBeforeSession": 1, "credentialChangeHours": 2, "sessionAgeMinutes": 60}
    assert cases[0]["context"]["auth"] == {}
    extract["payments"][2]["recipient_observed_at"] = "2026-07-02T00:00:00Z"
    row = next(r for r in build(extract)[0] if r["reference"] == opaque("test"))
    assert row["context"]["recipientAge"] is None


def test_fx_normalization_is_decimal_causal_and_consistent_for_history():
    row = payment("fx", "2026-01-01T00:00:00Z", currency="EGP", cents=105, balance_cents=10000,
                  fx={"usd_per_unit": "0.02", "effective_at": "2025-12-31T00:00:00Z", "known_at": "2025-12-31T00:00:00Z"})
    assert normalize(row) == (2, 200)
    row["fx"]["known_at"] = "2026-01-02T00:00:00Z"
    with pytest.raises(ValueError, match="Future FX"):
        normalize(row)
    del row["fx"]
    with pytest.raises(ValueError, match="FX quote"):
        normalize(row)


def test_partial_auth_coverage_never_imputes_an_unobserved_reset_as_safe():
    extract = fixture()
    extract["auth_coverage"] = [{"wallet_id": opaque("wallet"), "start": "2026-07-01T00:00:00Z",
                                  "end": "2026-07-01T12:00:00Z", "known_at": "2026-07-01T12:00:00Z"}]
    row = next(r for r in build(extract)[0] if r["reference"] == opaque("test"))
    assert row["context"]["auth"]["failedBeforeSession"] == 0
    assert row["context"]["auth"]["credentialChangeHours"] == -1


@pytest.mark.parametrize("mutation", [
    lambda e: e["payments"][0].update(email="private@example.invalid"),
    lambda e: e["payments"][0].update(wallet_id="raw-customer-name"),
    lambda e: e["payments"][0].update(cents=1.5),
    lambda e: e["payments"][0].update(cents=True),
    lambda e: e["payments"].append(deepcopy(e["payments"][0])),
    lambda e: e["payments"][0].update(event_time="2026-01-01T12:00:00"),
    lambda e: e["provenance"].update(kind="authorized_real"),
    lambda e: e["payments"][0].update(merchant_category_code="bad"),
    lambda e: e["payments"][0].update(payment_type="card"),
])
def test_rejects_pii_invalid_schema_and_unattested_sources(mutation):
    extract = fixture(); mutation(extract)
    with pytest.raises(ValueError):
        validate_extract(extract)


def test_end_to_end_uses_frozen_js_features_and_keeps_unknowns_out_of_metrics(tmp_path):
    source, out = tmp_path / "fixture.json", tmp_path / "report.json"
    source.write_text(json.dumps(fixture()))
    report = validate_file(source, out, "2026-07-01T00:00:00Z", "2026-11-01T00:00:00Z")
    assert report["provenance_kind"] == "synthetic_fixture"
    assert report["partitions"]["train"]["eligible"] == 1
    assert report["partitions"]["test"]["eligible"] == 1
    assert report["partitions"]["test"]["excluded"] == 1
    assert all(len(r["x"]) == 32 and r["enforced"] is False for r in report["rows"])
    assert all(r["productionIdentity"].startswith("dsi-wallet-") for r in report["rows"])
    with pytest.raises(FileExistsError):
        validate_file(source, out, "2026-07-01T00:00:00Z", "2026-11-01T00:00:00Z")


def test_deployment_gates_fail_closed_and_never_promote():
    from src.phase11.gates import GATES, assess
    assert not assess({}, "restricted_pilot")["evidence_satisfies_candidate_gates"]
    evidence = {key: threshold for gates in GATES.values() for key, (_, threshold) in gates.items()}
    result = assess(evidence, "production")
    assert result["evidence_satisfies_candidate_gates"] and not result["promotion_authorized"]
    evidence["provenance"] = "synthetic_fixture"
    assert not assess(evidence, "restricted_pilot")["evidence_satisfies_candidate_gates"]
    evidence["regression_failures"] = float("nan")
    assert not assess(evidence, "offline")["evidence_satisfies_candidate_gates"]
