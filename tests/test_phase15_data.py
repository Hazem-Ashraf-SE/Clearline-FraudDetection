"""Phase 15 wallet-data ingestion contract tests. Synthetic fixtures only: these prove the
pipeline's rules (quarantine, provenance, label honesty, drift), not model effectiveness."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets

import numpy as np
import pytest

from src.fraud_detection.data.ingest import ingest, split_valid
from src.fraud_detection.data.quality import drift_report, psi

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/wallet-extract-synthetic.json"   # invented rows; copy of the Phase 11 fixture
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def hexid():
    return secrets.token_hex(16)


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def row(rng, scale=1.0, day=0):
    event = START + timedelta(days=day, minutes=int(rng.integers(0, 1440)))
    return {"id": hexid(), "wallet_id": hexid(), "recipient_id": hexid(), "event_time": iso(event),
            "observed_at": iso(event + timedelta(seconds=int(rng.integers(0, 4)))),
            "cents": int(rng.lognormal(8, 1) * scale) + 1, "balance_cents": 500000, "currency": "USD"}


def extract(rows, kind="synthetic_fixture", **provenance):
    return {"provenance": {"kind": kind, "description": "Invented contract fixture", **provenance},
            "payments": rows, "auth_events": [], "auth_coverage": []}


def write(tmp_path, payload, name="extract.json"):
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_existing_fixture_ingests_as_contract_test_only(tmp_path):
    manifest, quality = ingest(FIXTURE, tmp_path / "out", "2026-06-01T00:00:00Z")
    assert manifest["evidence_status"] == "CONTRACT_TEST_ONLY"
    assert manifest["rows"] == {"payments": 4, "valid": 4, "quarantined": 0, "auth_events": 0}
    assert sum(quality["label_states"].values()) == 4
    # Rows without a confirmed outcome are never reported as legitimate.
    assert "confirmed_legitimate" not in quality["label_states"]
    assert quality["labelled_share"] == .25
    assert {p.name for p in (tmp_path / "out").iterdir()} == {"manifest.json", "quarantine.json", "quality.json", "valid-extract.json"}


def test_bad_rows_are_quarantined_by_reason_without_their_values(tmp_path):
    rng = np.random.default_rng(15)
    good = [row(rng) for _ in range(5)]
    named = row(rng) | {"wallet_id": "omar.hassan@example.com"}
    fractional = row(rng) | {"cents": 10.5}
    early = row(rng)
    early["observed_at"] = iso(datetime.fromisoformat(early["event_time"].replace("Z", "+00:00")) - timedelta(minutes=1))
    duplicate = dict(good[0])
    missing = row(rng)
    del missing["balance_cents"]
    payload = extract(good + [named, fractional, early, duplicate, missing])
    manifest, _ = ingest(write(tmp_path, payload), tmp_path / "out", "2026-06-01T00:00:00Z")
    assert manifest["rows"]["valid"] == 5 and manifest["rows"]["quarantined"] == 5
    reasons = manifest["quarantine_reasons"]
    assert reasons["identifier_not_pseudonymous"] == 1
    assert reasons["observation_before_event"] == 1
    assert reasons["duplicate_reference"] == 1
    assert sum(reasons.values()) == 5
    quarantine_text = (tmp_path / "out/quarantine.json").read_text()
    assert "omar.hassan" not in quarantine_text and good[0]["id"] not in quarantine_text
    assert all(set(entry) == {"row_sha256", "reason"} for entry in json.loads(quarantine_text))


def test_missing_signals_stay_missing(tmp_path):
    rng = np.random.default_rng(16)
    rows = [row(rng) for _ in range(3)]
    ingest(write(tmp_path, extract(rows)), tmp_path / "out", "2026-06-01T00:00:00Z")
    stored = json.loads((tmp_path / "out/valid-extract.json").read_text())["payments"]
    assert stored == rows                    # nothing filled in: no device, session or recipient age invented
    quality = json.loads((tmp_path / "out/quality.json").read_text())
    assert quality["completeness"]["device_id"] == 0 and quality["completeness"]["recipient_created_at"] == 0


def test_ingestion_never_overwrites_and_real_data_needs_authorization(tmp_path):
    path = write(tmp_path, extract([row(np.random.default_rng(17))]))
    ingest(path, tmp_path / "out", "2026-06-01T00:00:00Z")
    with pytest.raises(FileExistsError):
        ingest(path, tmp_path / "out", "2026-06-01T00:00:00Z")
    real = write(tmp_path, extract([], kind="authorized_real"), "real.json")
    with pytest.raises(ValueError):
        ingest(real, tmp_path / "real-out", "2026-06-01T00:00:00Z")
    with pytest.raises(ValueError):
        split_valid(extract([], kind="scraped"))


def test_authorized_real_manifest_records_reference_and_unvalidated_status(tmp_path):
    path = write(tmp_path, extract([row(np.random.default_rng(18))], kind="authorized_real", authorization_reference="DPA-TEST-0001"))
    manifest, _ = ingest(path, tmp_path / "out", "2026-06-01T00:00:00Z", operator="contract-test")
    assert manifest["authorization_reference"] == "DPA-TEST-0001"
    assert manifest["evidence_status"] == "AUTHORIZED_DATA_UNVALIDATED"
    assert len(manifest["input_sha256"]) == 64 and manifest["operator"] == "contract-test"


def test_drift_flags_shifted_amounts_and_not_identical_ones(tmp_path):
    rng = np.random.default_rng(19)
    reference = [row(rng) for _ in range(400)]
    same = [row(rng) for _ in range(400)]
    shifted = [row(rng, scale=20) for _ in range(400)]
    assert drift_report(reference, same)["log_amount"]["status"] == "stable"
    assert drift_report(reference, shifted)["log_amount"]["status"] == "investigate"
    assert psi(np.arange(5.0), np.arange(5.0)) is None        # too few rows: no verdict rather than a fake one
    manifest, _ = ingest(write(tmp_path, extract(shifted)), tmp_path / "out", "2026-06-01T00:00:00Z",
                         reference_path=write(tmp_path, extract(reference), "reference.json"))
    assert json.loads((tmp_path / "out/drift.json").read_text())["log_amount"]["status"] == "investigate"


def test_contract_document_lists_every_label_state_and_core_field():
    contract = json.loads((ROOT / "src/fraud_detection/data/contract.json").read_text())
    assert "confirmed_legitimate" in contract["label_states"] and "insufficiently_mature" in contract["label_states"]
    for field in ("id", "wallet_id", "recipient_id", "event_time", "observed_at", "cents", "currency", "balance_cents"):
        assert contract["payment_fields"][field]["required"] is True
