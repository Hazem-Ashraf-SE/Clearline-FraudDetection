"""Isolated shadow-scoring service (separate process; never on the authorization path).

Run it with:
  FRAUD_SHADOW_BUNDLE=models/research/phase8-20261119/candidate FRAUD_SHADOW_INGEST_KEY=... \
  FRAUD_SHADOW_ANALYST_KEY=... python -m uvicorn src.phase8.shadow_service:app --port 8100 --workers 1

* ``POST /v1/events`` (ingest key) accepts a batch of at most 500 v1 events. It validates
  each one (Layer A), drops duplicates by ``event_id``, and enqueues the rest on a bounded
  queue. When the queue is full it answers 429 (backpressure); the production sender then
  drops and counts, never retries inline.
* One worker thread scores events in arrival order. Events older than the wallet's last
  event (out of event-time order) are counted and skipped, so they never rewrite history.
* Audit records keep: candidate action, rules, scores, guard version, serving action,
  latency. They keep no wallet, amount or identifier.
* ``GET /v1/metrics`` (analyst key) returns counters, lag and latency percentiles and the
  serving-vs-shadow matrix. ``GET /health`` carries no data.
* ``python -m src.phase8.shadow_service replay events.jsonl --bundle DIR`` replays a recorded
  event file deterministically, for investigations or validation.
"""
from collections import Counter, OrderedDict, deque
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
import json
import os
from pathlib import Path
import queue
import sys
import threading
from time import perf_counter
from types import SimpleNamespace

import joblib
import numpy as np
from fastapi import FastAPI, Header, HTTPException, Request

from src.features import AUTH_FEATURE_ORDER
from src.model_artifacts import load_artifacts
from src.phase5.sequence import TRANSFER_CHANNELS
from src.phase8 import decision as guard
from src.phase8.events import validate
from src.phase8.sequence import SequenceStateV4
from src.risk_engine import fraud_probability, score_transaction

REQUIRED = [*AUTH_FEATURE_ORDER, "session_verified"]


class Scorer:
    def __init__(self, directory, max_wallets=50_000, max_seen=200_000):
        directory = Path(directory)
        raw, self.version = load_artifacts(directory)
        self.config = json.loads((directory / "phase8_guard.json").read_text(encoding="utf-8"))
        payload = (directory / "phase8_specialist.joblib").read_bytes()
        if sha256(payload).hexdigest() != self.config["specialist_sha256"]:
            raise ValueError("Specialist integrity check failed")
        specialist = joblib.load(BytesIO(payload))
        self.specialist = SimpleNamespace(**specialist)
        self.order = json.loads(raw["feature_order.json"])
        self.xgb = joblib.load(BytesIO(raw["xgb_model.joblib"]))
        self.iso = joblib.load(BytesIO(raw["iso_forest.joblib"]))
        for model in (self.xgb, self.iso, self.specialist.xgb):
            model.set_params(n_jobs=1)
        self.policy = json.loads(raw["decision_policy.json"])
        self.calibration = json.loads(raw["anomaly_calibration.json"])
        guard.configure(**self.config["constants"])
        self.states, self.seen = OrderedDict(), OrderedDict()
        self.max_wallets, self.max_seen = max_wallets, max_seen
        self.counters = Counter()
        self.disagreement = Counter()
        self.latency, self.lag, self.records = deque(maxlen=5000), deque(maxlen=5000), deque(maxlen=1000)

    def duplicate(self, event_id):
        if event_id in self.seen:
            return True
        self.seen[event_id] = None
        if len(self.seen) > self.max_seen:
            self.seen.popitem(last=False)
        return False

    def score(self, event, received=None):
        begin = perf_counter()
        wallet = event["wallet"]
        state = self.states.pop(wallet, None) or SequenceStateV4()
        self.states[wallet] = state
        if len(self.states) > self.max_wallets:
            self.states.popitem(last=False)
            self.counters["wallet_evictions"] += 1
        if state.last is not None and event["event_time"] < state.last:
            self.counters["out_of_order"] += 1
            return None
        target = event["recipient"] if event["channel"] in TRANSFER_CHANNELS else (event["merchant"] or event["recipient"])
        args = (event["event_time"], event["amount"], event["channel"], event["device"], target)
        seq = state.features(*args, event["recipient_age_days"])
        features = event["features"]
        result = score_transaction(features, self.xgb, self.iso, self.order, policy=self.policy, calibration=self.calibration)
        row = np.array([[seq[f] if f in seq else features[f] for f in self.specialist.order]], dtype=np.float32)
        specialist = float(fraud_probability(self.specialist.xgb.predict(row, output_margin=True),
                                             self.specialist.probability)[0])
        decision = guard.decide({k: features[k] for k in REQUIRED}, seq, result.fraud_risk_score, result.ml_supervised_score,
                                self.config["threshold"], specialist, self.config["specialist_threshold"],
                                self.config["review_floor"])
        state.record(*args, learn=event["learn"], features=seq, recipient_age=event["recipient_age_days"])
        elapsed = 1000 * (perf_counter() - begin)
        record = {"guard_version": decision.version, "model_version": self.version, "action": decision.action,
                  "rules": decision.rules, "risk_score": round(float(result.fraud_risk_score), 4),
                  "fraud_probability": round(float(result.ml_supervised_score), 4),
                  "specialist_probability": round(specialist, 4), "serving_action": event["serving_action"],
                  "latency_ms": round(elapsed, 3)}
        self.records.append(record)
        self.latency.append(elapsed)
        if received is not None:
            self.lag.append(1000 * (perf_counter() - received))
        self.disagreement[(event["serving_action"], decision.action)] += 1
        self.counters["processed"] += 1
        return record

    def metrics(self):
        def pct(values):
            data = np.array(values) if values else np.array([0.0])
            return {q: float(np.percentile(data, q)) for q in (50, 95, 99)}
        matrix = {}
        for (serving, shadow), n in self.disagreement.items():
            matrix.setdefault(serving, {})[shadow] = n
        total = sum(self.disagreement.values())
        return {"model_version": self.version, "guard_version": guard.VERSION, **self.counters,
                "agreement_rate": (sum(n for (a, b), n in self.disagreement.items() if a == b) / total) if total else None,
                "serving_vs_shadow": matrix, "latency_ms": pct(self.latency), "lag_ms": pct(self.lag),
                "wallets_tracked": len(self.states)}


def create_app(directory=None, *, ingest_key=None, analyst_key=None, queue_size=None):
    directory = directory or os.environ["FRAUD_SHADOW_BUNDLE"]
    ingest_key = ingest_key or os.environ["FRAUD_SHADOW_INGEST_KEY"]
    analyst_key = analyst_key or os.environ["FRAUD_SHADOW_ANALYST_KEY"]
    if len(ingest_key) < 16 or len(analyst_key) < 16 or ingest_key == analyst_key:
        raise RuntimeError("Shadow service needs distinct ingest and analyst keys of at least 16 characters")
    scorer = Scorer(directory)
    work = queue.Queue(maxsize=queue_size or int(os.environ.get("FRAUD_SHADOW_SERVICE_QUEUE", "20000")))
    service = FastAPI(title="Isolated fraud shadow service", docs_url=None, redoc_url=None, openapi_url=None)
    service.state.scorer, service.state.queue = scorer, work

    def worker():
        while True:
            item = work.get()
            if item is None:
                return
            event, received = item
            try:
                scorer.score(event, received)
            except Exception:
                scorer.counters["failures"] += 1
            finally:
                work.task_done()

    thread = threading.Thread(target=worker, name="shadow-scorer", daemon=True)
    thread.start()
    service.state.drain = work.join

    @service.post("/v1/events", status_code=202)
    async def ingest(request: Request, x_shadow_key: str = Header(default="")):
        if not compare_digest(x_shadow_key, ingest_key):
            raise HTTPException(401, "Unauthorized")
        batch = await request.json()
        if not isinstance(batch, list) or len(batch) > 500:
            raise HTTPException(422, "Send a list of at most 500 events")
        accepted = 0
        received = perf_counter()
        for raw_event in batch:
            event, problem = validate(raw_event, REQUIRED)
            if problem:
                scorer.counters[f"invalid_{problem}"] += 1
                continue
            if scorer.duplicate(event["event_id"]):
                scorer.counters["duplicates"] += 1
                continue
            try:
                work.put_nowait((event, received))
                accepted += 1
            except queue.Full:
                scorer.counters["rejected_queue_full"] += 1
                raise HTTPException(429, "Shadow queue full", headers={"Retry-After": "1"}) from None
        scorer.counters["received"] += accepted
        return {"accepted": accepted}

    @service.get("/v1/metrics")
    def metrics(x_analyst_key: str = Header(default="")):
        if not compare_digest(x_analyst_key, analyst_key):
            raise HTTPException(401, "Unauthorized")
        return {**scorer.metrics(), "queue_depth": work.qsize()}

    @service.get("/health")
    def health():
        return {"status": "ok"}

    return service


def replay(path, bundle):
    scorer = Scorer(bundle)
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            event, problem = validate(json.loads(line), REQUIRED)
            if problem:
                scorer.counters[f"invalid_{problem}"] += 1
            elif not scorer.duplicate(event["event_id"]):
                scorer.score(event)
    return scorer.metrics()


def __getattr__(name):            # ``uvicorn src.phase8.shadow_service:app`` builds the app on first access
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)


if __name__ == "__main__" and len(sys.argv) >= 3 and sys.argv[1] == "replay":
    bundle = sys.argv[sys.argv.index("--bundle") + 1]
    print(json.dumps(replay(sys.argv[2], bundle), indent=2))
