"""Multi-challenger isolated shadow service with recovery controls (Phase 10). Never on the authorization path.

Extends the Phase 9 dual service (``src/phase9/dual_service.py``, unchanged) to N >= 2
challengers including guard generation 10, and adds operational recovery:

* **Crash restart.** A watchdog thread revives a dead worker. If the worker is stuck
  (queued work but no progress for ``FRAUD_SHADOW_STALL_SECONDS``) or has been revived
  more than ``MAX_REVIVALS`` times in 10 minutes, the process writes a checkpoint and
  exits with code 70, so the container restart policy restarts it. Docker restarts
  containers whose main process *exits*; it does not restart one an operator stopped
  or killed with ``docker kill`` (treated as a manual stop), nor an unhealthy one.
  The image therefore runs under ``init`` and the service exits on its own when unhealthy.
* **Checkpoint** (``FRAUD_SHADOW_STATE_DIR``): service and per-challenger counters,
  comparison counts and the most recent event IDs are written atomically as JSON (never
  pickle) every ``CHECKPOINT_EVERY`` events, every ``CHECKPOINT_SECONDS`` when anything
  changed, and at shutdown, and reloaded at start. A hard crash loses at most the last
  few seconds of counts.
  Counters continue across restarts and a re-sent event is still a duplicate.
  Per-wallet sequence state is **not** restored: it would be the largest file and the
  most sensitive. Wallets first seen after a restart are counted as cold state.
* **Dead letters**: an event that every challenger fails on is counted and its event ID
  (already pseudonymous) kept in a bounded list; it is not retried, because scoring is
  deterministic and a retry would fail the same way.
* **Graceful shutdown**: on SIGTERM the queue is drained for up to 5 seconds, then checkpointed.

* **Fault injection** for the recovery validation only: when
  ``FRAUD_SHADOW_FAULT_INJECTION=1`` (never set by Compose), ``POST /v1/fault/stall``
  (analyst key) blocks the worker so the watchdog path can be exercised in a real container.

Endpoints are those of Phase 9 (``/v1/events``, ``/v1/metrics``, ``/v1/comparison``,
``/health``, ``/ready``). The comparison adds serving-versus-challenger and pairwise
challenger agreement for any number of challengers.
"""
from collections import Counter, OrderedDict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
from itertools import combinations
import json
import os
from pathlib import Path
import queue
import threading
from time import monotonic, perf_counter, sleep
from types import SimpleNamespace

import joblib
import numpy as np
from fastapi import FastAPI, Header, HTTPException, Request

from src.model_artifacts import load_artifacts
from src.phase5.sequence import TRANSFER_CHANNELS
from src.phase8.events import validate
from src.phase9 import dual_service as dual9
from src.phase10 import policy
from src.phase10.identity import identity
from src.phase10.sequence import SequenceStateV5
from src.risk_engine import fraud_probability, score_transaction

REQUIRED = dual9.REQUIRED
CHECKPOINT_EVERY, CHECKPOINT_SECONDS, MAX_REVIVALS, SEEN_LIMIT, CHECKPOINT_SEEN = 200, 5.0, 3, 200_000, 50_000


class Challenger10(dual9.Challenger):
    """Guard generation 10 with its own state, DSI and counters (generations 7-9 use the Phase 9 class)."""

    def __init__(self, name, directory, max_wallets=50_000):    # noqa: super().__init__ knows generations 7-9 only
        directory = Path(directory)
        self.name = name
        self.dsi, document = identity(directory)
        self.generation = document["guard_generation"]
        raw, self.manifest_version = load_artifacts(directory)
        self.config = json.loads((directory / "phase10_guard.json").read_text(encoding="utf-8"))
        payload = (directory / "phase10_specialist.joblib").read_bytes()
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
        from src.phase7 import decision as guard7
        from src.phase8 import decision as guard
        guard.configure(**self.config["constants"])
        guard7.FANOUT_EXPOSURE = self.config.get("p7_fanout_exposure", 1.0)
        self.guard, self.state_class = guard, SequenceStateV5
        self.base = {"threshold": self.config["threshold"], "specialist_threshold": self.config["specialist_threshold"],
                     "review_floor": self.config["review_floor"], "components": self.config["components"]}
        self.options = self.config["options"]
        self.states, self.max_wallets = OrderedDict(), max_wallets
        self.counters = Counter()
        self.latency = deque(maxlen=5000)
        self.cold = False

    def scores(self, features, seq):
        result = score_transaction(features, self.xgb, self.iso, self.order, policy=self.policy,
                                   calibration=self.calibration)
        row = np.array([[seq[f] if f in seq else features[f] for f in self.specialist.order]], dtype=np.float32)
        specialist = float(fraud_probability(self.specialist.xgb.predict(row, output_margin=True),
                                             self.specialist.probability)[0])
        return result.fraud_risk_score, result.ml_supervised_score, specialist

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
        scores = self.scores(features, seq)
        recent = scores
        if seq["seq_recipient_age_known"] == 0 and self.options.get("missing_age", "none") != "none":
            recent = self.scores({**features, "is_recent_recipient": 1}, seq)
        decision = policy.decide({k: features[k] for k in REQUIRED}, seq, scores, recent, self.base, self.options)
        if (self.options.get("production_disagreement_review") and decision.action == "ALLOW"
                and event["serving_action"] == "BLOCK" and decision.rules != ["F1_missing_input"]):
            decision = self.guard.Decision("REVIEW", ["PD_production_disagreement_review"], policy.VERSION)
        state.record(*args, learn=event["learn"], features=seq, recipient_age=event["recipient_age_days"])
        self.latency.append(1000 * (perf_counter() - begin))
        self.counters["processed"] += 1
        self.counters[f"action_{decision.action}"] += 1
        family = decision.rules[0].split("_")[0] if decision.rules else "none"
        self.counters[f"rule_family_{family}"] += 1
        return decision.action


def load_challenger(name, directory):
    if (Path(directory) / "phase10_guard.json").exists():
        return Challenger10(name, directory)
    system = dual9.Challenger(name, directory)
    system.cold = False
    return system


def compare(serving, actions, names, comparison):
    if any(a is None for a in actions):
        comparison["challenger_missing"] += 1
        return
    comparison["all_agree" if all(a == serving for a in actions) else "any_disagreement"] += 1
    for name, action in zip(names, actions):
        comparison[f"serving_vs_{name}:{'agree' if action == serving else f'{serving}->{action}'}"] += 1
    for (a, x), (b, z) in combinations(zip(names, actions), 2):
        comparison[f"pair_{a}_{b}:{'agree' if x == z else f'{x}->{z}'}"] += 1
    comparison["tuple_" + "_".join([serving, *actions])] += 1


class Checkpoint:
    """Atomic JSON checkpoint of counters and recent event IDs (no wallet state, no pickle)."""

    def __init__(self, directory):
        self.path = Path(directory) / "shadow-checkpoint.json" if directory else None

    def load(self):
        if self.path is None or not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if data.get("schema") == 1 else None
        except (OSError, ValueError):
            return None

    def save(self, data):
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"schema": 1, **data}), encoding="utf-8")
        os.replace(temporary, self.path)


def create_app(challengers=None, *, ingest_key=None, analyst_key=None, queue_size=None, expires_at=None,
               state_dir=None, stall_seconds=None, exit_process=None):
    challengers = challengers or dual9.parse_challengers(os.environ["FRAUD_SHADOW_CHALLENGERS"])
    ingest_key = ingest_key or os.environ["FRAUD_SHADOW_INGEST_KEY"]
    analyst_key = analyst_key or os.environ["FRAUD_SHADOW_ANALYST_KEY"]
    expires_at = expires_at or os.environ.get("FRAUD_SHADOW_INGEST_KEY_EXPIRES_AT")
    expiry = datetime.fromisoformat(expires_at) if expires_at else None
    state_dir = state_dir if state_dir is not None else os.environ.get("FRAUD_SHADOW_STATE_DIR") or None
    stall = float(stall_seconds or os.environ.get("FRAUD_SHADOW_STALL_SECONDS", "60"))
    exit_process = exit_process or os._exit
    if len(ingest_key) < 16 or len(analyst_key) < 16 or ingest_key == analyst_key:
        raise RuntimeError("Shadow service needs distinct ingest and analyst keys of at least 16 characters")
    if len(challengers) < 2:
        raise RuntimeError("At least two challengers are required")
    systems = [load_challenger(name, path) for name, path in challengers]
    names = [s.name for s in systems]
    if len(set(names)) != len(names):
        raise RuntimeError("Challenger names must be unique")
    work = queue.Queue(maxsize=queue_size or int(os.environ.get("FRAUD_SHADOW_SERVICE_QUEUE", "20000")))
    counters, comparison, lag = Counter(), Counter(), deque(maxlen=5000)
    seen, lock, dead = OrderedDict(), threading.Lock(), deque(maxlen=500)
    checkpoint = Checkpoint(state_dir)
    restored = checkpoint.load()
    if restored:
        counters.update(restored["service"])
        comparison.update(restored["comparison"])
        for system in systems:
            saved = restored["challengers"].get(system.name, {})
            if saved.get("dsi") == system.dsi:          # never merge counters across decision systems
                system.counters.update(saved["counters"])
            else:
                counters["checkpoint_dsi_mismatch"] += 1
            system.cold = True
        for event_id in restored["seen"]:
            seen[event_id] = None
        dead.extend(restored.get("dead_letters", []))
        counters["restarts"] += 1
    state = SimpleNamespace(thread=None, progress=monotonic(), revivals=deque(), stalled=False, since=0, dirty=False,
                            saved_at=monotonic(), stall=threading.Event())
    faults_enabled = os.environ.get("FRAUD_SHADOW_FAULT_INJECTION") == "1"

    def snapshot():
        with lock:
            return {"saved_utc": datetime.now(timezone.utc).isoformat(), "service": dict(counters),
                    "comparison": dict(comparison), "seen": list(seen)[-CHECKPOINT_SEEN:], "dead_letters": list(dead),
                    "challengers": {s.name: {"dsi": s.dsi, "counters": dict(s.counters)} for s in systems}}

    def save():
        state.dirty, state.saved_at = False, monotonic()
        try:
            checkpoint.save(snapshot())
            counters["checkpoints_written"] += 1
        except OSError:
            counters["checkpoint_errors"] += 1

    def handle(event, received):
        actions = []
        for system in systems:
            if system.cold and event["wallet"] not in system.states:
                system.counters["cold_state_wallets"] += 1
            try:
                actions.append(system.score(event))
            except Exception:
                system.counters["failures"] += 1
                actions.append(None)
        if all(a is None for a in actions):
            if any(s.counters["out_of_order"] for s in systems) and not any(
                    s.counters["failures"] for s in systems):
                return
            counters["dead_letters"] += 1
            dead.append(event["event_id"])
            return
        compare(event["serving_action"], actions, names, comparison)
        lag.append(1000 * (perf_counter() - received))

    def worker():
        while True:
            item = work.get()
            try:
                if item is None:
                    return
                while state.stall.is_set():
                    sleep(.2)
                handle(*item)
                state.since += 1
                state.dirty = True
                if state.since >= CHECKPOINT_EVERY:
                    state.since = 0
                    save()
            except Exception:
                counters["worker_errors"] += 1
            finally:
                state.progress = monotonic()
                work.task_done()

    def ensure_worker():
        with lock:
            if state.thread is None or not state.thread.is_alive():
                if state.thread is not None:
                    counters["worker_restarts"] += 1
                    state.revivals.append(monotonic())
                state.thread = threading.Thread(target=worker, name="shadow-worker", daemon=True)
                state.progress = monotonic()
                state.thread.start()

    def watchdog_check():
        """One watchdog pass; returns True when the process must exit for a restart."""
        now = monotonic()
        while state.revivals and now - state.revivals[0] > 600:
            state.revivals.popleft()
        if state.thread is None or not state.thread.is_alive():
            ensure_worker()
        stuck = work.qsize() > 0 and now - state.progress > stall
        if stuck or len(state.revivals) > MAX_REVIVALS:
            state.stalled = True
            counters["watchdog_exits"] += 1
            save()
            return True
        if state.dirty and now - state.saved_at >= CHECKPOINT_SECONDS:
            save()
        return False

    def watchdog():
        while True:
            sleep(max(.5, min(2.0, stall / 4)))
            if watchdog_check():
                exit_process(70)
                return

    @asynccontextmanager
    async def lifespan(_):
        yield
        deadline = monotonic() + 5          # graceful shutdown: drain briefly, then checkpoint
        while work.unfinished_tasks and monotonic() < deadline:
            sleep(.05)
        save()

    ensure_worker()
    service = FastAPI(title="Multi-challenger fraud shadow service", docs_url=None, redoc_url=None, openapi_url=None,
                      lifespan=lifespan)
    service.state.queue, service.state.systems, service.state.drain = work, systems, work.join
    service.state.stop_worker = lambda: work.put(None)
    service.state.ensure_worker, service.state.watchdog_check, service.state.save = ensure_worker, watchdog_check, save
    threading.Thread(target=watchdog, name="shadow-watchdog", daemon=True).start()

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
            with lock:
                if event["event_id"] in seen:
                    counters["duplicates"] += 1
                    continue
                seen[event["event_id"]] = None
                if len(seen) > SEEN_LIMIT:
                    seen.popitem(last=False)
            try:
                work.put_nowait((event, received))
                accepted += 1
            except queue.Full:
                with lock:
                    seen.pop(event["event_id"], None)     # not accepted, so a retry is not a duplicate
                counters["rejected_queue_full"] += 1
                raise HTTPException(429, "Shadow queue full", headers={"Retry-After": "1"}) from None
        counters["received"] += accepted
        state.dirty = state.dirty or bool(accepted)
        return {"accepted": accepted}

    if faults_enabled:
        @service.post("/v1/fault/stall")
        def stall_worker(x_analyst_key: str = Header(default="")):
            authorised(x_analyst_key, analyst_key)
            state.stall.set()
            counters["fault_stall_injected"] += 1
            return {"stalled": True}

    def percentiles(values):
        data = np.array(values) if values else np.array([0.0])
        return {q: float(np.percentile(data, q)) for q in (50, 95, 99)}

    @service.get("/v1/metrics")
    def metrics(x_analyst_key: str = Header(default="")):
        authorised(x_analyst_key, analyst_key)
        return {"service": dict(counters), "queue_depth": work.qsize(), "lag_ms": percentiles(lag),
                "dead_letter_ids": list(dead)[-20:], "state_restored": False, "counters_restored": bool(restored),
                "challengers": {s.name: {"dsi": s.dsi, "guard_generation": s.generation, **s.counters,
                                         "latency_ms": percentiles(s.latency), "wallets_tracked": len(s.states)}
                                for s in systems}}

    @service.get("/v1/comparison")
    def comparison_view(x_analyst_key: str = Header(default="")):
        authorised(x_analyst_key, analyst_key)
        total = comparison["all_agree"] + comparison["any_disagreement"] + comparison["challenger_missing"]
        return {"order": names, "total": total,
                "categories": {k: {"count": v, "rate": v / total if total else None}
                               for k, v in comparison.items() if not k.startswith("tuple_")},
                "tuples": {k[6:]: v for k, v in comparison.items() if k.startswith("tuple_")},
                "note": "Agreement statistics only; correctness requires mature outcome labels."}

    @service.get("/health")
    def health():
        if state.stalled:
            raise HTTPException(503, "Worker stalled")
        return {"status": "ok"}

    @service.get("/ready")
    def ready():
        alive = state.thread is not None and state.thread.is_alive()
        if not alive or state.stalled:
            raise HTTPException(503, "Worker not running")
        return {"status": "ready", "challengers": [s.dsi for s in systems]}

    return service


def __getattr__(name):
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
