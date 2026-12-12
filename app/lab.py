"""Analyst-only read-only scoring for synthetic model comparisons."""
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from typing import Literal
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.schemas import SyntheticPayment
from app.security import analyst_only
from src.risk_engine import MODEL_DIR
from src.synthetic import counterfactual_features

ModelName = Literal["reference", "full", "ci"]


class Comparison(BaseModel):
    models: list[ModelName] = Field(min_length=1, max_length=3)
    original: SyntheticPayment
    modified: SyntheticPayment | None = None


def evaluation(metrics):
    scores = metrics["automated_block"]
    tp, fp, fn = (scores[key] for key in ("true_positives", "false_positives", "missed_fraud"))
    rows = metrics["holdout_rows"]
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in (rows, tp, fp, fn)):
        raise ValueError("Invalid evaluation counts")
    tn = rows - tp - fp - fn
    if tn < 0:
        raise ValueError("Evaluation counts exceed holdout rows")
    def ratio(numerator, denominator):
        return numerator / denominator if denominator else None
    return {
        "holdout_rows": metrics["holdout_rows"], "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "false_positive_rate": ratio(fp, fp + tn), "false_negative_rate": ratio(fn, fn + tp),
        # Bundles trained on mixed-currency open data (PaySim units + TabFormer USD) record no single cost.
        "estimated_cost_usd": scores.get("estimated_cost_usd"), **metrics["xgboost"],
    }


def create_lab_router(load_models, model_details):
    router = APIRouter(prefix="/analyst/lab", dependencies=[Depends(analyst_only)])
    mutex = Lock()

    def model(app, name):
        with mutex:
            cache = app.state.lab_models
            if name not in cache:
                path = {
                    "reference": Path(os.environ.get("FRAUD_MODEL_DIR", MODEL_DIR)),
                    "full": Path(os.environ.get("FRAUD_LAB_FULL_MODEL_DIR", MODEL_DIR / "candidate")),
                    "ci": Path(os.environ.get("FRAUD_LAB_CI_MODEL_DIR", MODEL_DIR / "ci-candidate")),
                }[name]
                candidate = SimpleNamespace()
                try:
                    load_models(candidate, path)
                    candidate.evaluation = evaluation(candidate.metrics)
                except Exception:
                    raise HTTPException(503, f"The {name} model bundle is unavailable or invalid") from None
                cache[name] = candidate
            return cache[name]

    @router.get("/models")
    def models(request: Request, response: Response):
        report = []
        for name in ("reference", "full", "ci"):
            try:
                bundle = model(request.app, name)
                report.append({"name": name, "ready": True, "version": bundle.model_version,
                               "evaluation": bundle.evaluation})
            except HTTPException:
                report.append({"name": name, "ready": False})
        response.headers["Cache-Control"] = "no-store"
        return report

    @router.post("/what-if")
    def what_if(body: Comparison, request: Request, response: Response):
        if len(set(body.models)) != len(body.models):
            raise HTTPException(422, "Select distinct model bundles")
        original = counterfactual_features(body.original)
        modified = counterfactual_features(body.modified) if body.modified else None
        result = []
        for name in body.models:
            selected = model(request.app, name)
            try:
                result.append({
                    "model": name, "version": selected.model_version,
                    "original": model_details(selected, original, include_factors=True, channel=body.original.channel),
                    "modified": model_details(selected, modified, include_factors=True, channel=body.modified.channel) if modified else None,
                })
            except (RuntimeError, ValueError):
                raise HTTPException(503, f"The {name} model could not score this scenario") from None
        response.headers["Cache-Control"] = "no-store"
        return {"mode": "synthetic_counterfactual", "results": result}

    return router
