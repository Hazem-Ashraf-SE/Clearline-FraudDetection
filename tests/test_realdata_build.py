"""Small CSV fixtures exercise new-data causality without reopening completed studies."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
import pytest

from src.features import FEATURE_ORDER
from src.realdata import build


def paysim_rows():
    return pd.DataFrame({
        "step": [169, 169, 170, 193, 194],
        "type": ["TRANSFER", "CASH_OUT", "TRANSFER", "TRANSFER", "TRANSFER"],
        "amount": [10.0, 30.0, 50.0, 60.0, 80.0],
        "nameOrig": ["C1"] * 5,
        "nameDest": ["R1", "R1", "R1", "R2", "R2"],
        "isFraud": [0, 1, 0, 1, 0],
    })


def tabformer_rows():
    return pd.DataFrame({
        "User": [7] * 4, "Year": [2018] * 4, "Month": [1] * 4, "Day": [1] * 4,
        "Time": ["12:00", "12:00", "12:01", "12:02"],
        "Amount": ["$2.00", "$30.00", "$50.00", "$60.00"],
        "Use Chip": ["Swipe Transaction", "Online Transaction", "Online Transaction", "Online Transaction"],
        "Merchant Name": ["merchant1", "merchant1", "merchant1", "merchant2"],
        "Merchant State": ["CA"] * 4, "Is Fraud?": ["No", "Yes", "No", "Yes"],
    })


def run_builder(tmp_path, frame, builder):
    path = tmp_path / "input.csv"
    frame.to_csv(path, index=False)
    return builder(path)


def test_paysim_hour_buckets_do_not_fabricate_velocity_or_history(tmp_path):
    frame = run_builder(tmp_path, paysim_rows(), build.build_paysim)
    assert frame.txns_last_10min.eq(0).all()
    assert frame.txns_last_1h.eq(0).all()
    assert frame.time_since_prev_txn_min.eq(1440).all()
    assert frame.recent_small_purchase.eq(0).all()
    assert frame.txns_last_24h.tolist() == [0, 0, 2, 1, 1]
    assert frame.user_avg_amount.tolist()[:3] == [10, 30, 20]
    assert frame.is_recent_recipient.tolist()[:3] == [0, 0, 1]
    assert frame.is_new_recipient.tolist()[:3] == [1, 1, 0]
    assert frame.is_channel_switch.iloc[2] == 0  # last channel in the prior tied bucket is unknown
    assert np.diff(frame.event_time).tolist() == [0, 3600, 23 * 3600, 3600]


def test_paysim_unordered_source_is_sorted_before_recipient_history(tmp_path):
    rows = paysim_rows()
    expected = run_builder(tmp_path, rows, build.build_paysim)
    shuffled = run_builder(tmp_path, rows.iloc[[3, 0, 4, 1, 2]], build.build_paysim)
    assert_frame_equal(expected, shuffled)


@pytest.mark.parametrize("builder,make_rows,label", [
    (build.build_paysim, paysim_rows, "isFraud"),
    (build.build_tabformer, tabformer_rows, "Is Fraud?"),
])
def test_feature_history_is_label_independent_and_tie_order_independent(tmp_path, builder, make_rows, label):
    rows = make_rows()
    original = run_builder(tmp_path, rows, builder)
    flipped = rows.copy()
    flipped[label] = 1 - rows[label] if label == "isFraud" else rows[label].map({"No": "Yes", "Yes": "No"})
    result = run_builder(tmp_path, flipped, builder)
    assert_frame_equal(original[FEATURE_ORDER], result[FEATURE_ORDER])
    reordered = run_builder(tmp_path, rows.iloc[[1, 0, *range(2, len(rows))]], builder)
    assert_frame_equal(original[FEATURE_ORDER].sort_values("amount").reset_index(drop=True),
                       reordered[FEATURE_ORDER].sort_values("amount").reset_index(drop=True))
    prefix = run_builder(tmp_path, rows.iloc[:2], builder)
    assert_frame_equal(original.iloc[:2][FEATURE_ORDER], prefix[FEATURE_ORDER])


def test_tabformer_minute_ties_are_scored_before_recording(tmp_path):
    frame = run_builder(tmp_path, tabformer_rows(), build.build_tabformer)
    assert frame.txns_last_10min.tolist() == [0, 0, 2, 3]
    assert frame.user_avg_amount.tolist()[:3] == [2, 30, 16]
    assert frame.is_recent_recipient.tolist()[:3] == [0, 0, 1]
    assert frame.is_new_recipient.tolist()[:3] == [1, 1, 0]
    assert frame.is_channel_switch.iloc[2] == 0
    assert frame.recent_small_purchase.tolist() == [0, 0, 1, 1]
    assert np.diff(frame.event_time).tolist() == [0, 60, 60]
    for name in ("is_new_device", "is_new_ip", "recent_location_change"):
        assert frame[name].eq(0).all()


@pytest.mark.parametrize("column,value,message", [
    ("isFraud", 2, "fraud label"),
    ("isFraud", np.nan, "fraud label"),
    ("step", 0, "step"),
    ("step", 169.5, "step"),
    ("amount", np.inf, "amount"),
    ("amount", -1, "amount"),
    ("type", "UNKNOWN", "transaction type"),
    ("nameOrig", "", "identifier"),
])
def test_paysim_rejects_invalid_training_rows(tmp_path, column, value, message):
    rows = paysim_rows().astype(object)
    rows.loc[0, column] = value
    with pytest.raises(ValueError, match=message):
        run_builder(tmp_path, rows, build.build_paysim)


@pytest.mark.parametrize("column,value,message", [
    ("Is Fraud?", "unknown", "fraud label"),
    ("Is Fraud?", "", "fraud label"),
    ("Amount", "$inf", "amount"),
    ("User", 7.5, "user"),
    ("Use Chip", "UNKNOWN", "channel"),
    ("Merchant Name", "", "identifier"),
    ("Time", "25:00", "hour"),
    ("Time", "12:61", "minute"),
    ("Time", "n/a", "time"),
    ("Month", 1.5, "month"),
])
def test_tabformer_rejects_invalid_training_rows(tmp_path, column, value, message):
    rows = tabformer_rows().astype(object)
    rows.loc[0, column] = value
    with pytest.raises(ValueError, match=message):
        run_builder(tmp_path, rows, build.build_tabformer)


def test_nonpayments_do_not_enter_transaction_history(tmp_path):
    rows = paysim_rows()
    rows.loc[0, "type"] = "CASH_IN"
    rows.loc[1, "amount"] = 0
    frame = run_builder(tmp_path, rows, build.build_paysim)
    assert frame.amount.tolist() == [50, 60, 80]
    assert frame.txns_last_24h.iloc[0] == 0
    assert frame.is_recent_recipient.iloc[0] == 1  # deposit still established the recipient earlier
    rows = tabformer_rows()
    rows.loc[0, "Amount"] = "$-2.00"
    frame = run_builder(tmp_path, rows, build.build_tabformer)
    assert frame.amount.tolist() == [30, 50, 60]
    assert frame.recent_small_purchase.eq(0).all()


def test_split_boundaries_remain_chronological():
    assert build.paysim_split(np.array([168, 169, 480, 481, 600, 601])).tolist() == [
        "warmup", "train", "train", "validation", "validation", "test"]
    assert build.tabformer_split(np.array([2014, 2015, 2017, 2018, 2019])).tolist() == [
        "warmup", "train", "train", "validation", "test"]


def test_output_guard_preserves_existing_and_finished_research(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "ROOT", tmp_path)
    research = tmp_path / "models/research"
    with pytest.raises(ValueError, match="fresh directory"):
        build.prepare_output(tmp_path / "models")
    with pytest.raises(ValueError, match="fresh directory"):
        build.prepare_output(research)
    existing = research / "prior"
    existing.mkdir(parents=True)
    sentinel = existing / "features-tabformer.parquet"
    sentinel.write_bytes(b"unchanged evidence")
    with pytest.raises(FileExistsError, match="not empty"):
        build.prepare_output(existing)
    assert list(existing.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"unchanged evidence"
    (existing / "FINAL_EVALUATION_STARTED").write_text("frozen", encoding="utf-8")
    with pytest.raises(ValueError, match="immutable"):
        build.prepare_output(existing / "nested")
    fresh = build.prepare_output(research / "fresh")
    assert (fresh / "BUILD_STARTED").exists()
    with pytest.raises(FileExistsError):
        build.prepare_output(fresh)


def test_complete_fixture_build_writes_provenance_without_final_eligibility(tmp_path, monkeypatch):
    source_root = Path(build.__file__).resolve().parents[2]
    (tmp_path / "src/realdata").mkdir(parents=True)
    (tmp_path / "src/realdata/build.py").write_bytes(Path(build.__file__).read_bytes())
    (tmp_path / "src/features.py").write_bytes((source_root / "src/features.py").read_bytes())
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build, "__file__", str(tmp_path / "src/realdata/build.py"))
    pay, tab = tmp_path / "paysim.csv", tmp_path / "tabformer.csv"
    paysim_rows().to_csv(pay, index=False)
    tabformer_rows().to_csv(tab, index=False)
    monkeypatch.setattr(build, "PAYSIM", pay)
    monkeypatch.setattr(build, "TABFORMER", tab)
    out = tmp_path / "models/research/fixture"
    monkeypatch.setattr(sys, "argv", ["build", "--out", str(out)])
    build.main()
    manifest = json.loads((out / "build-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 2
    assert manifest["final_evaluation_eligible"] is False
    assert manifest["sources"]["paysim"]["sha256"] == build.digest(pay)
    assert manifest["sources"]["tabformer"]["sha256"] == build.digest(tab)
    assert manifest["feature_order"] == FEATURE_ORDER
    for name, value in manifest["files"].items():
        assert build.digest(out / name) == value
        assert "event_time" in pd.read_parquet(out / name).columns
    for name, value in manifest["code"].items():
        assert build.digest(tmp_path / name) == value
