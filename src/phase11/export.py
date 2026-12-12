"""Export the frozen Phase 11 challenger for the Node.js wallet (shadow only).

  python -m src.phase11.export --output models/research/phase11-20261121

Writes ``challenger/challenger-model.json`` and its ``.sha256``. Refuses to run before the
one-shot final evaluation exists, so the exported model is exactly the evaluated one.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from xgboost import XGBClassifier


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--output", type=Path, required=True)
    out = cli.parse_args().output.resolve()
    if not (out / "evaluation.json").exists():
        raise RuntimeError("Run the final evaluation first")
    frozen = json.loads((out / "frozen" / "frozen.json").read_text(encoding="utf-8"))
    path = out / "frozen" / "challenger.ubj"
    if sha256(path.read_bytes()).hexdigest() != frozen["model_sha256"]:
        raise RuntimeError("Challenger model changed")
    model = XGBClassifier()
    model.load_model(path)
    learner = json.loads(bytes(model.get_booster().save_raw(raw_format="json")))["learner"]
    assert learner["objective"]["name"] == "binary:logistic"
    base = float(learner["learner_model_param"]["base_score"])
    trees = [[tree[key] for key in ("left_children", "right_children", "split_indices", "split_conditions")]
             for tree in learner["gradient_booster"]["model"]["trees"]]
    document = {"version": "phase11-" + frozen["model_sha256"][:12], "features": frozen["features"], "base": float(np.log(base / (1 - base))),
                "platt": frozen["platt"], "hold_threshold": frozen["hold_threshold"], "authority": frozen["authority"], "xgb": trees}
    raw = json.dumps(document, separators=(",", ":"), allow_nan=False).encode()
    destination = out / "challenger" / "challenger-model.json"
    destination.parent.mkdir(exist_ok=True)
    destination.write_bytes(raw)
    destination.with_suffix(".sha256").write_text(sha256(raw).hexdigest() + "\n", encoding="ascii")
    print(document["version"], len(trees), "trees")


if __name__ == "__main__":
    main()
