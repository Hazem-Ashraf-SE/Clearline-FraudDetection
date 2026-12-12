"""Dual-challenger isolated shadow service (Phase 9). Never on the authorization path.

Configuration (environment):
  FRAUD_SHADOW_CHALLENGERS   "p7=/bundles/phase7,p8=/bundles/phase8" (name=bundle pairs, in order)
  FRAUD_SHADOW_INGEST_KEY, FRAUD_SHADOW_ANALYST_KEY   distinct, at least 16 characters
  FRAUD_SHADOW_INGEST_KEY_EXPIRES_AT                  optional ISO-8601 instant; later requests get 401
  FRAUD_SHADOW_SERVICE_QUEUE                          bounded queue size (default 20000)

Every accepted v1 event (``src/phase8/events.py``) is scored by every challenger on the
**same event and the same decision-time context**. Each challenger keeps its own
bounded per-wallet state, its own Decision System Identity, and its own failure
counter. One challenger failing never stops the other. The comparison records each
(serving, challenger 1, challenger 2) action triple in named categories, as counts.
Disagreement is not evidence of correctness; outcomes are joined later.

Endpoints: POST /v1/events (ingest key; 429 when full), GET /v1/metrics and
GET /v1/comparison (analyst key; aggregates only), GET /health (liveness),
GET /ready (models loaded and worker alive).
"""
from collections import Counter, OrderedDict, deque
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
import json
import os
from pathlib import Path
import queue
import threading
from time import perf_counter
from types import SimpleNamespace

import joblib
import numpy as np
from fastapi import FastAPI, Header, HTTPException, Request

from src.features import AUTH_FEATURE_ORDER
from src.model_artifacts import load_artifacts
from src.phase5.sequence import TRANSFER_CHANNELS
from src.phase8.events import validate
from src.phase9.identity import identity
from src.risk_engine import fraud_probability, score_transaction

REQUIRED = [*AUTH_FEATURE_ORDER, "session_verified"]


class Challenger:
    """One decision system (guard generation 7, 8 or 9) with its own state."""

    def __init__(self, name, directory, max_wallets=50_000):
        directory = Path(directory)
        self.name = name
        self.dsi, document = identity(directory)
        self.generation = document["guard_generation"]
        raw, self.manifest_version = load_artifacts(directory)
        guard_file = {7: "phase7_guard.json", 8: "phase8_guard.json", 9: "phase9_guard.json"}[self.generation]
        self.config = json.loads((directory / guard_file).read_text(encoding="utf-8"))
        specialist_file = next(p for p in directory.iterdir() if p.name.endswith("_specialist.joblib"))
        payload = specialist_file.read_bytes()
        if sha256(payload).hexdigest() != self.config["specialist_sha256"]:
            raise ValueError(f"{name}: specialist integrity check failed")
        self.specialist = SimpleNamespace(**joblib.load(BytesIO(payload)))
        self.order = json.loads(raw["feature_order.json"])
        self.xgb = joblib.load(BytesIO(raw["xgb_model.joblib"]))
        self.iso = joblib.load(BytesIO(raw["iso_forest.joblib"]))
        for model in (self.xgb, self.iso, self.specialist.xgb):
            model.set_params(n_jobs=1)
        self.policy = json.loads(raw["decision_policy.json"])
        self.calibration = json.loads(raw["anomaly_calibration.json"])
        if self.generation == 7:
            from src.phase7 import decision as guard
            from src.phase7.sequence import SequenceStateV3 as state
            guard.FANOUT_EXPOSURE = self.config.get("fanout_exposure", guard.FANOUT_EXPOSURE)
        else:
            from src.phase8 import decision as guard
            from src.phase8.sequence import SequenceStateV4 as state
            guard.configure(**self.config["constants"])
            if self.generation == 9:
                from src.phase7 import decision as guard7
                guard7.FANOUT_EXPOSURE = self.config.get("p7_fanout_exposure", 1.0)
        self.guard, self.state_class = guard, state
        self.states, self.max_wallets = OrderedDict(), max_wallets
        self.counters = Counter()
        self.latency = deque(maxlen=5000)

    def decide(self, f, seq, risk, probability, specialist):
        args = (f, seq, risk, probability, self.config["threshold"], specialist, self.config["specialist_threshold"],
                self.config["review_floor"])
        if self.generation == 9:
            from src.phase9 import combined
            return combined.decide(*args, self.config["components"])
        return self.guard.decide(*args)

    def score(self, event):
        begin = perf_counter()
        wallet = event["wallet"]
        state = self.states.pop(wallet, None) or self.state_class()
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
        result = score_transaction(features, self.xgb, self.iso, self.order, policy=self.policy,
                                   calibration=self.calibration)
        row = np.array([[seq[f] if f in seq else features[f] for f in self.specialist.order]], dtype=np.float32)
        specialist = float(fraud_probability(self.specialist.xgb.predict(row, output_margin=True),
                                             self.specialist.probability)[0])
        decision = self.decide({k: features[k] for k in REQUIRED}, seq, result.fraud_risk_score,
                               result.ml_supervised_score, specialist)
        state.record(*args, learn=event["learn"], features=seq, recipient_age=event["recipient_age_days"])
        self.latency.append(1000 * (perf_counter() - begin))
        self.counters["processed"] += 1
        self.counters[f"action_{decision.action}"] += 1
        family = decision.rules[0].split("_")[0] if decision.rules else "none"
        self.counters[f"rule_family_{family}"] += 1
        return decision.action


def category(serving, first, second):
    if first is None or second is None:
        return "challenger_missing"
    if serving == first == second:
        return "all_agree"
    if serving == "BLOCK" and first == second == "ALLOW":
        return "production_blocks_both_challengers_allow"
    if serving == "ALLOW" and "BLOCK" in (first, second):
        return "production_allows_a_challenger_blocks"
    if first == "BLOCK" and second == "REVIEW":
        return "first_blocks_second_reviews"
    if second == "BLOCK" and first == "REVIEW":
        return "second_blocks_first_reviews"
    return "other_disagreement"


def parse_challengers(text):
    return [tuple(item.split("=", 1)) for item in text.split(",") if item.strip()]


def create_app(challengers=None, *, ingest_key=None, analyst_key=None, queue_size=None, expires_at=None):
    challengers = challengers or parse_challengers(os.environ["FRAUD_SHADOW_CHALLENGERS"])
    ingest_key = ingest_key or os.environ["FRAUD_SHADOW_INGEST_KEY"]
    analyst_key = analyst_key or os.environ["FRAUD_SHADOW_ANALYST_KEY"]
    expires_at = expires_at or os.environ.get("FRAUD_SHADOW_INGEST_KEY_EXPIRES_AT")
    expiry = datetime.fromisoformat(expires_at) if expires_at else None
    if len(ingest_key) < 16 or len(analyst_key) < 16 or ingest_key == analyst_key:
        raise RuntimeError("Shadow service needs distinct ingest and analyst keys of at least 16 characters")
    if len(challengers) != 2:
        raise RuntimeError("Exactly two challengers are required")
    systems = [Challenger(name, path) for name, path in challengers]
    work = queue.Queue(maxsize=queue_size or int(os.environ.get("FRAUD_SHADOW_SERVICE_QUEUE", "20000")))
    counters, comparison, lag = Counter(), Counter(), deque(maxlen=5000)
    seen, lock = OrderedDict(), threading.Lock()
    service = FastAPI(title="Dual-challenger fraud shadow service", docs_url=None, redoc_url=None, openapi_url=None)

    def handle(event, received):
        actions = []
        for system in systems:
            try:
                actions.append(system.score(event))
            except Exception:
                system.counters["failures"] += 1
                actions.append(None)
        if all(a is None for a in actions) and any(s.counters["out_of_order"] for s in systems):
            return
        comparison[category(event["serving_action"], *actions)] += 1
        comparison[f"triple_{event['serving_action']}_{actions[0]}_{actions[1]}"] += 1
        lag.append(1000 * (perf_counter() - received))

    def worker():
        while True:
            item = work.get()
            try:
                if item is None:
                    return
                handle(*item)
            except Exception:
                counters["worker_errors"] += 1
            finally:
                work.task_done()

    state = SimpleNamespace(thread=None)

    def ensure_worker():
        with lock:
            if state.thread is None or not state.thread.is_alive():
                if state.thread is not None:
                    counters["worker_restarts"] += 1
                state.thread = threading.Thread(target=worker, name="dual-shadow", daemon=True)
                state.thread.start()

    ensure_worker()
    service.state.queue, service.state.systems, service.state.drain = work, systems, work.join
    service.state.stop_worker = lambda: work.put(None)
    service.state.ensure_worker = ensure_worker

    def authorised(given, expected, *, ingest=False):
        if not compare_digest(given, expected):
            raise HTTPException(401, "Unauthorized")
        if ingest and expiry is not None and datetime.now(timezone.utc) >= expiry:
            counters["rejected_expired_credential"] += 1
            raise HTTPException(401, "Credential expired")

    @service.post("/v1/events", status_code=202)
    async def ingest(request: Request, x_shadow_key: str = Header(default="")):
        authorised(x_shadow_key, ingest_key, ingest=True)
        ensure_worker()
        batch = await request.json()
        if not isinstance(batch, list) or len(batch) > 500:
            raise HTTPException(422, "Send a list of at most 500 events")
        accepted, received = 0, perf_counter()
        for raw_event in batch:
            event, problem = validate(raw_event, REQUIRED)
            if problem:
                counters[f"invalid_{problem}"] += 1
                continue
            if event["event_id"] in seen:
                counters["duplicates"] += 1
                continue
            seen[event["event_id"]] = None
            if len(seen) > 200_000:
                seen.popitem(last=False)
            try:
                work.put_nowait((event, received))
                accepted += 1
            except queue.Full:
                counters["rejected_queue_full"] += 1
                raise HTTPException(429, "Shadow queue full", headers={"Retry-After": "1"}) from None
        counters["received"] += accepted
        return {"accepted": accepted}

    def percentiles(values):
        data = np.array(values) if values else np.array([0.0])
        return {q: float(np.percentile(data, q)) for q in (50, 95, 99)}

    @service.get("/v1/metrics")
    def metrics(x_analyst_key: str = Header(default="")):
        authorised(x_analyst_key, analyst_key)
        return {"service": dict(counters), "queue_depth": work.qsize(), "lag_ms": percentiles(lag),
                "challengers": {s.name: {"dsi": s.dsi, "guard_generation": s.generation, **s.counters,
                                         "latency_ms": percentiles(s.latency), "wallets_tracked": len(s.states)}
                                for s in systems}}

    @service.get("/v1/comparison")
    def compare(x_analyst_key: str = Header(default="")):
        authorised(x_analyst_key, analyst_key)
        total = sum(v for k, v in comparison.items() if not k.startswith("triple_"))
        return {"order": [s.name for s in systems], "total": total,
                "categories": {k: {"count": v, "rate": v / total if total else None}
                               for k, v in comparison.items() if not k.startswith("triple_")},
                "triples": {k[7:]: v for k, v in comparison.items() if k.startswith("triple_")},
                "note": "Agreement statistics only; correctness requires mature outcome labels."}

    @service.get("/health")
    def health():
        return {"status": "ok"}

    @service.get("/ready")
    def ready():
        alive = state.thread is not None and state.thread.is_alive()
        if not alive:
            raise HTTPException(503, "Worker not running")
        return {"status": "ready", "challengers": [s.dsi for s in systems]}

    return service


def __getattr__(name):
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
