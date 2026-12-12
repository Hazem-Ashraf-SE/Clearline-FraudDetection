"""Phase 12 research integrity, export parity and statistical safeguards."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import numpy as np
import pytest

from src.phase12.audit import contradictions
from src.phase12.metrics import actions, cluster_intervals, metrics
from src.phase12.models import ResearchModel, calibrate, exported_probability, load_document, uncertain

from tests.archived_inputs import frozen_inputs_preserved

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models/research/phase12-20261121/study"


def run_node(payload):
    result = subprocess.run(["node", "web/phase12-parity.mjs"], input=json.dumps(payload), text=True,
                            capture_output=True, check=True, cwd=ROOT)
    return json.loads(result.stdout)


@pytest.mark.parametrize("name", ["logistic_full", "xgb_full"])
def test_research_python_node_export_parity_and_tamper_refusal(tmp_path, name):
    from src.phase12.study import features
    features = features(); x = np.random.default_rng(1205).normal(size=(512, len(features)))
    x[:, 32:36] = 1; x[:, 37] = 1
    y = (x[:, 0] > 0).astype(int)
    model = ResearchModel(name, features).fit(x, y)
    document = {**model.export(), "platt": [1., 0.], "threshold": .5, "version": "fixture-phase12"}
    if name.startswith("xgb"):
        assert any(any(child != -1 for child in tree[0]) for tree in document["xgb"])
    raw = json.dumps(document).encode(); (tmp_path / "candidate.json").write_bytes(raw)
    (tmp_path / "manifest.json").write_text(json.dumps({"candidate_sha256": sha256(raw).hexdigest(), "dsi": "fixture-dsi"}))
    assert load_document(tmp_path) == document
    native = calibrate(model.probability(x), document["platt"])
    python = exported_probability(document, x)
    node = run_node({"directory": str(tmp_path), "vectors": x.tolist()})
    assert np.max(np.abs(native-python)) < 1e-5
    assert np.max(np.abs(python - [r["probability"] for r in node])) < 1e-5
    assert all(r["enforced"] is False for r in node)
    (tmp_path / "candidate.json").write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        load_document(tmp_path)
    with pytest.raises(subprocess.CalledProcessError):
        run_node({"directory": str(tmp_path), "vectors": x[:1].tolist()})


def test_metrics_unknowns_never_become_legitimate_and_prevalence_changes_precision():
    rows = [{"label": y, "cents": 1000, "group": str(i // 2), "prod": "ALLOW"} for i, y in enumerate([1,0,1,0])]
    rank = np.array([1,1,1,0])
    assert metrics(rows, rank)["precision"] == pytest.approx(2/3)
    shifted = metrics(rows, rank, prevalence=.01)
    assert shifted["recall"] == 1 and shifted["false_positive_rate"] == .5 and shifted["precision"] < .02
    rows[0]["label"] = None
    with pytest.raises(ValueError, match="confirmed"):
        metrics(rows, rank)


def test_cluster_intervals_are_paired_and_deterministic():
    rows = [{"label": y, "cents": 1000, "group": str(i//2)} for i,y in enumerate([1,0]*8)]
    a = np.array([1,0]*8)
    ci = cluster_intervals(rows, a, repetitions=20, comparator=a)
    assert ci["clusters"] == 8 and ci["ci95"]["recall"] == [0,0]
    assert ci == cluster_intervals(rows, a, repetitions=20, comparator=a)


def test_identical_observables_cannot_identify_opposing_intents():
    assert contradictions([{"x":[1,2],"label":0}, {"x":[1,2],"label":1}])["minimum_errors_on_this_fixture"] == 1


def test_authority_and_uncertainty_never_erase_a_production_block():
    rows = [{"prod":"BLOCK"}, {"prod":"FLAG"}, {"prod":"ALLOW"}]
    assert list(actions(rows, [0,0,1], .5)) == [2,1,1]
    x = np.ones((3,38)); x[0,33] = 0
    assert list(uncertain(x, [.1,.5,.9])) == [True,True,False]


@pytest.mark.skipif(not (OUT / "evaluation.json").exists(), reason="Phase12 one-shot evaluation not executed yet")
def test_phase12_seal_model_source_hashes_and_non_promotion():
    from src.phase12.study import digest, sources
    protocol = json.loads((OUT / "protocol.json").read_text())          # the checks of study.verify, allowing a
    assert frozen_inputs_preserved(protocol["sources"], sources(), ROOT)  # deliberately replaced, archived export
    for split, item in json.loads((OUT / "data-manifest.json").read_text()).items():
        assert digest(OUT / "data" / f"{split}.jsonl") == item["sha256"]
    frozen = json.loads((OUT / "frozen.json").read_text())
    assert digest(OUT / "candidate/candidate.json") == frozen["candidate_sha256"]
    assert digest(OUT / "candidate/manifest.json") == frozen["manifest_sha256"]
    assert (OUT / "FINAL_EVALUATION_STARTED").exists()
    with pytest.raises(FileExistsError):
        (OUT / "FINAL_EVALUATION_STARTED").open("x")
    result = json.loads((OUT / "evaluation.json").read_text())
    assert result["verdict"]["promotion_authorized"] is False
    assert result["verdict"]["real_data"] is False
    for data in result["results"].values():
        assert data["integrity"]["customer_overlap"] == 0 and data["integrity"]["recipient_overlap"] == 0


@pytest.mark.skipif(not (OUT / "evaluation.json").exists(), reason="Phase12 candidate not frozen yet")
def test_actual_phase12_frozen_candidate_parity_and_development_refusal(monkeypatch):
    from src.phase12 import study
    document = load_document(OUT / "candidate")
    rows = [json.loads(line) for line in (OUT / "data/calibration.jsonl").read_text().splitlines()[:1500]]
    x = np.array([r["x"] for r in rows])
    python = exported_probability(document, x)
    node = run_node({"directory": str(OUT / "candidate"), "vectors": x.tolist()})
    js = np.array([r["probability"] for r in node])
    gap = float(np.max(np.abs(python-js)))
    flips = int(((python >= document["threshold"]) != (js >= document["threshold"])).sum())
    print("phase12 probability gap", gap, "threshold flips", flips, "vectors", len(rows))
    assert gap < 1e-5 and flips == 0
    protocol = json.loads((OUT / "protocol.json").read_text())
    assert frozen_inputs_preserved(protocol["sources"], study.sources(), ROOT)
    assert (OUT / "FINAL_EVALUATION_STARTED").exists()          # so develop() cannot get past its refusal
    # The recorded sources stand in only when the sole difference is the archived export (tests/archived_inputs.py).
    monkeypatch.setattr(study, "sources", lambda: protocol["sources"])
    with pytest.raises(RuntimeError, match="forbidden"):
        study.develop(OUT)
