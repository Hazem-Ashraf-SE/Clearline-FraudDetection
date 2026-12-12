"""Train/test isolation and fail-closed research protocol regressions."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.features import FEATURE_ORDER
from src.realdata import protocol, train


def features():
    rows = []
    for dataset in protocol.DATASETS:
        for split, start, count in (("warmup", 0, 2), ("train", 10, 12), ("validation", 100, 12), ("test", 200, 4)):
            for time in range(start, start + count):
                for label in (0, 1):
                    row = dict.fromkeys(FEATURE_ORDER, 0.0)
                    row.update(amount=10 + time + label * 100, hour=time % 24,
                               user_avg_amount=20 + time, amount_over_user_avg=1 + label,
                               label=label, dataset=dataset, split=split, event_time=time,
                               period=time, kind="TRANSFER" if dataset == "paysim" else "CARD_PRESENT")
                    rows.append(row)
    return pd.DataFrame(rows)


@pytest.fixture
def research(tmp_path, monkeypatch):
    original = protocol.ROOT
    monkeypatch.setattr(protocol, "ROOT", tmp_path)
    for name in ("src/realdata/train.py", "src/realdata/protocol.py", "src/features.py", "src/risk_engine.py"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((original / name).read_bytes())
    directory = tmp_path / "models/research/data-20261122"
    directory.mkdir(parents=True)
    frame = features()
    sources, files = {}, {}
    for name in protocol.DATASETS:
        raw = tmp_path / f"{name}.csv"
        raw.write_text(f"fixture {name}", encoding="utf-8")
        sources[name] = {"path": raw.name, "sha256": protocol.digest(raw), "bytes": raw.stat().st_size}
        target = directory / f"features-{name}.parquet"
        frame[frame.dataset.eq(name)].to_parquet(target, index=False)
        files[target.name] = protocol.digest(target)
    manifest = {"schema_version": 2, "feature_order": FEATURE_ORDER, "sources": sources,
                "files": files, "final_evaluation_eligible": False}
    protocol.write_new(directory / "build-manifest.json", manifest)
    return directory, frame, manifest


def test_development_partitions_keep_time_ties_and_are_disjoint():
    frame = features().query("split in ['train', 'validation']").sample(frac=1, random_state=4).reset_index(drop=True)
    partitions = train.development_partitions(frame)
    assert np.vstack(list(partitions.values())).sum(axis=0).tolist() == [1] * len(frame)
    for dataset in protocol.DATASETS:
        previous = -1
        for name in ("train", "tune", "calibration", "policy"):
            times = frame.event_time[partitions[name] & frame.dataset.eq(dataset)]
            assert times.min() > previous
            previous = times.max()
        for _, group in frame[frame.dataset.eq(dataset)].groupby("event_time"):
            assert sum(mask[group.index].any() for mask in partitions.values()) == 1


@pytest.mark.parametrize("problem", ["time_overlap", "single_class", "nan", "unexpected_signal", "test_rows"])
def test_invalid_development_input_fails_before_fit(problem):
    frame = features().query("split in ['train', 'validation']").reset_index(drop=True)
    if problem == "time_overlap":
        frame.loc[frame.split.eq("train"), "event_time"] = 100
    elif problem == "single_class":
        frame.loc[frame.split.eq("validation"), "label"] = 0
    elif problem == "nan":
        frame.loc[0, "amount"] = np.nan
    elif problem == "unexpected_signal":
        frame.loc[0, "is_new_device"] = 1
    else:
        frame.loc[0, "split"] = "test"
    with pytest.raises(ValueError):
        train.development_partitions(frame)


def test_default_loader_excludes_test_labels(research):
    directory, _, _ = research
    loaded = train.load(directory)
    assert set(loaded.split) == {"train", "validation"}
    assert loaded.event_time.max() < 200


def test_manifest_detects_data_and_raw_tampering(research):
    directory, _, _ = research
    protocol.read_manifest(directory)
    raw = protocol.ROOT / "paysim.csv"
    raw.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="Raw source integrity"):
        protocol.read_manifest(directory)


def test_manifest_requires_fresh_v2_build(research):
    directory, _, _ = research
    (directory / "build-manifest.json").unlink()
    with pytest.raises(ValueError, match="Rebuild"):
        protocol.read_manifest(directory)


def test_output_must_be_new_research_and_cannot_nest_finished_study(research):
    directory, _, _ = research
    for bad in (protocol.ROOT / "models", protocol.ROOT / "models/archive/new", protocol.ROOT / "outside"):
        with pytest.raises(ValueError, match="research"):
            protocol.reserve_run(directory, bad, "abc")
    out = protocol.ROOT / "models/research/run-20261122"
    protocol.reserve_run(directory, out, "abc")
    with pytest.raises(ValueError):
        protocol.reserve_run(directory, out / "retry", "abc")
    with pytest.raises(ValueError):
        protocol.reserve_run(directory, out, "abc")


def test_inspected_or_claimed_sources_cannot_be_final_again(research):
    directory, _, manifest = research
    _, fingerprint = protocol.read_manifest(directory)
    with pytest.raises(ValueError, match="not certified untouched"):
        protocol.require_fresh_final(manifest, fingerprint)
    manifest["final_evaluation_eligible"] = True
    previous = protocol.ROOT / "models/research/previous"
    previous.mkdir()
    protocol.write_new(previous / "FINAL_EVALUATION_STARTED", {
        "data_fingerprint": "another feature encoding", "source_hashes": {"paysim": manifest["sources"]["paysim"]["sha256"]}})
    with pytest.raises(ValueError, match="already started"):
        protocol.require_fresh_final(manifest, fingerprint)


def test_final_marker_requires_unchanged_frozen_artifacts(research):
    directory, _, manifest = research
    manifest["final_evaluation_eligible"] = True
    (directory / "build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _, fingerprint = protocol.read_manifest(directory)
    out = protocol.reserve_run(directory, protocol.ROOT / "models/research/run", fingerprint)
    for name in protocol.ARTIFACTS:
        (out / "bundle" / name).write_bytes(b"trusted local fixture bytes")
    protocol.freeze(out, directory, manifest, fingerprint, {})
    (out / "bundle/decision_policy.json").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Candidate changed"):
        protocol.begin_final(out, directory, manifest, fingerprint)
    assert not (out / "FINAL_EVALUATION_STARTED").exists()


def test_final_claim_is_one_shot_even_in_another_output(research):
    directory, _, manifest = research
    manifest["final_evaluation_eligible"] = True
    (directory / "build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _, fingerprint = protocol.read_manifest(directory)
    out = protocol.reserve_run(directory, protocol.ROOT / "models/research/run", fingerprint)
    for name in protocol.ARTIFACTS:
        (out / "bundle" / name).write_bytes(b"fixture")
    protocol.freeze(out, directory, manifest, fingerprint, {})
    marker = protocol.begin_final(out, directory, manifest, fingerprint)
    assert marker["frozen_sha256"] == protocol.digest(out / "frozen.json")
    assert (directory / "FINAL_EVALUATION_STARTED").is_file()
    with pytest.raises(ValueError, match="already started"):
        protocol.require_fresh_final(manifest, fingerprint)


def test_training_smoke_never_loads_test_and_marks_bundle_unpromotable(research, monkeypatch):
    directory, _, _ = research
    out = protocol.ROOT / "models/research/run"
    monkeypatch.setattr(train, "GRID", [dict(train.GRID[0], min_child_weight=1)])
    monkeypatch.setattr(train, "MAX_ROUNDS", 5)
    monkeypatch.setattr(train, "PATIENCE", 2)
    original_load = train.load
    requested = []

    def guarded_load(path, splits=("train", "validation")):
        requested.append(splits)
        assert "test" not in splits
        return original_load(path, splits)

    monkeypatch.setattr(train, "load", guarded_load)
    train.main(["--data", str(directory), "--out", str(out)])
    assert requested == [("train", "validation")]
    report = json.loads((out / "training-report.json").read_text())
    metrics = json.loads((out / "bundle/metrics.json").read_text())
    assert metrics["evaluation_scope"] == "development_policy"
    assert metrics["promotion_eligible"] is False
    assert not report["final_evaluation_performed"]
    assert set(report["rows"]) == {"train", "tune", "calibration", "policy"}
    assert "validation_cost_usd" not in json.loads((out / "bundle/decision_policy.json").read_text())
    assert (out / "frozen.json").is_file()
    assert not (out / "FINAL_EVALUATION_STARTED").exists()


def test_final_flag_rejects_exposed_data_before_loading(research, monkeypatch):
    directory, _, _ = research
    monkeypatch.setattr(train, "load", lambda *args, **kwargs: pytest.fail("must reject before data access"))
    with pytest.raises(ValueError, match="not certified untouched"):
        train.main(["--data", str(directory), "--evaluate-final"])
