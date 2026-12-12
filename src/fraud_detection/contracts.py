"""Contracts shared by every model adapter.

A model is only usable where its *domain* matches the input: the production bundle scores
wallet authorization features, an external pretrained model scores only the dataset schema
it was trained on. Missing or non-finite inputs are errors, never silently imputed.
"""
from dataclasses import dataclass, field
import math
from typing import Mapping, Protocol, Sequence

import numpy as np


class SchemaError(ValueError):
    """The input does not satisfy the model's feature contract."""


class InferenceError(RuntimeError):
    """Scoring failed. Callers must treat this as 'no decision', never as ALLOW."""


@dataclass(frozen=True)
class FeatureSchema:
    domain: str                      # e.g. "wallet-authorization-22", "ulb-pca-30"
    inputs: tuple                    # raw input fields the adapter needs, in order
    description: str = ""

    def validate(self, row: Mapping, domain: str) -> None:
        if domain != self.domain:
            raise SchemaError(f"Model domain {self.domain!r} cannot score {domain!r} inputs")
        missing = [name for name in self.inputs if name not in row]
        if missing:
            raise SchemaError(f"Missing inputs: {', '.join(missing[:5])}")
        bad = [name for name in self.inputs if not _finite(row[name])]
        if bad:
            raise SchemaError(f"Non-finite inputs: {', '.join(bad[:5])}")


def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class ModelOutput:
    model_id: str
    probability: np.ndarray          # model probability (calibration stated by the adapter)
    recommendation: list             # adapter-level recommendation per row: "ALLOW" | "REVIEW" | "BLOCK"
    calibrated: bool
    details: dict = field(default_factory=dict)


class ModelAdapter(Protocol):
    model_id: str
    schema: FeatureSchema
    status: str                      # production | candidate-offline | research | rollback

    def predict(self, rows: Sequence[Mapping]) -> ModelOutput: ...
