"""Phase 11 challenger study: partitions, one-shot final, frozen lock, authority and reproducibility."""
from hashlib import sha256
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from tests.archived_inputs import frozen_inputs_preserved, replay_root

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models/research/phase11-20261121"
pytestmark = pytest.mark.skipif(shutil.which("node") is None or not (OUT / "evaluation.json").exists(),
                                reason="needs Node.js and the Phase 11 study outputs")


def scenarios(path):
    return {json.loads(line)["scenario"] for line in path.read_text(encoding="utf-8").splitlines() if line}


def test_partitions_use_distinct_seeds_and_final_only_typologies_never_reach_development():
    from src.phase11 import study
    seeds = [*study.SPLITS.values(), *(seed for seed, _ in study.FINAL.values())]
    assert len(seeds) == len(set(seeds))
    from_dev = scenarios(OUT / "data/train.jsonl") | scenarios(OUT / "data/validation.jsonl")
    final_only = {"F_SLOW_SPLIT_DRAIN", "F_SAME_DEVICE_STEADY_THEFT", "L_LOAN_REPAYMENT", "L_HOLIDAY_SPENDING"}
    assert not from_dev & final_only
    assert final_only <= scenarios(OUT / "data/final_base_11101.jsonl")


def test_final_is_one_shot_and_frozen_sources_still_match():
    from src.phase11 import study
    assert (OUT / "FINAL_EVALUATION_STARTED").exists()
    lock = json.loads((OUT / "frozen.json").read_text(encoding="utf-8"))
    assert frozen_inputs_preserved(lock["sources"], study.sources(), ROOT)      # see tests/archived_inputs.py
    assert lock["frozen_sha256"] == sha256((OUT / "frozen/frozen.json").read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):
        (OUT / "FINAL_EVALUATION_STARTED").open("x")


def test_challenger_can_only_hold_and_never_lowers_a_production_block():
    from src.phase11.study import decide
    frozen = json.loads((OUT / "frozen/frozen.json").read_text(encoding="utf-8"))
    assert frozen["authority"].startswith("hold-only")
    data = {"prod": np.array([2, 2, 0, 1, 0]), "rules": [set()] * 5}
    rank = decide(data, np.array([0.0, .99, .99, 0.0, 0.0]), frozen["hold_threshold"], frozen["rules"])
    assert list(rank) == [2, 2, 1, 1, 0]


def test_development_split_regenerates_identically(tmp_path, monkeypatch):
    from src.phase11 import study
    lock = json.loads((OUT / "frozen.json").read_text(encoding="utf-8"))
    assert frozen_inputs_preserved(lock["sources"], study.sources(), ROOT)
    # Replay against the export the lock recorded (live, or archived after a deliberate model replacement).
    modules = ("sim11-export.mjs", "sim11.js", "features11.js", "policy.js", "risk.js")
    monkeypatch.setattr(study, "ROOT", replay_root(lock["sources"], ROOT, tmp_path / "replay", modules))
    study.export("validation", 11002, tmp_path / "validation.jsonl")
    assert (tmp_path / "validation.jsonl").read_bytes() == (OUT / "data/validation.jsonl").read_bytes()
