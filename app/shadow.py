"""Shadow-mode evaluation of a research decision guard (off unless configured).

Set ``FRAUD_SHADOW_GUARD_DIR`` to a hash-checked research bundle that contains
``phase7_guard.json`` (guard v3) or ``phase6_guard.json`` (guard v2), plus the
specialist it names. For every scored payment, the service also computes the
candidate decision and keeps an audit record: candidate action, rule IDs,
scores, threshold, version, the serving action, and latency. The record holds
no amount, identifier or other customer data.

Shadow output never changes the authorization, the response or the ledger,
and any shadow failure is counted, logged and ignored. Memory is bounded:

* per-wallet sequence state lives in an LRU map of at most
  ``FRAUD_SHADOW_MAX_WALLETS`` wallets (default 50,000); evicted wallets restart
  from a cold history;
* the most recent 1,000 records and 5,000 latency samples are kept;
* evaluation runs off the request path on one background worker (which keeps
  per-wallet order) with a bounded queue of ``FRAUD_SHADOW_QUEUE`` items (default
  10,000). When the queue is full the item is dropped and counted, never awaited.
  Phase 7 measured +16.6 ms p50 and +53 ms p95 when shadow ran inline.

State is held in process memory and resets on restart. Nothing is persisted, so
there is no retention or access policy to enforce beyond the analyst-only
summary route.
"""
from collections import Counter, OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from threading import BoundedSemaphore, Lock
from time import perf_counter
from types import SimpleNamespace

import joblib
import numpy as np

from src.features import AUTH_FEATURE_ORDER, FEATURE_ORDER
from src.model_artifacts import load_artifacts
from src.risk_engine import fraud_probability, score_transaction

logger = logging.getLogger("fraud.shadow")
SERVING_ACTIONS = {"ALLOW": "ALLOW", "FLAG": "REVIEW", "BLOCK": "BLOCK"}


class ShadowGuard:
    def __init__(self, directory, max_wallets=50_000, queue_size=10_000):
        from src.phase5.sequence import target_of

        directory = Path(directory)
        raw, self.version = load_artifacts(directory)
        self.order = json.loads(raw["feature_order.json"])
        if self.order not in (FEATURE_ORDER, AUTH_FEATURE_ORDER):
            raise ValueError("Shadow bundle must use the serving feature contract")
        if (directory / "phase7_guard.json").exists():
            from src.phase7 import decision as guard
            from src.phase7.sequence import SEQUENCE_FEATURES_V3 as names, SequenceStateV3 as state_class
            self.config, self.guard_version, specialist_file = (
                json.loads((directory / "phase7_guard.json").read_text(encoding="utf-8")), 7, "phase7_specialist.joblib")
        else:
            from src.phase6 import decision as guard
            from src.phase6.sequence import SEQUENCE_FEATURES_V2 as names, SequenceStateV2 as state_class
            self.config, self.guard_version, specialist_file = (
                json.loads((directory / "phase6_guard.json").read_text(encoding="utf-8")), 6, "phase6_specialist.joblib")
        self.xgb = joblib.load(BytesIO(raw["xgb_model.joblib"]))     # bytes that passed the manifest check
        self.iso = joblib.load(BytesIO(raw["iso_forest.joblib"]))
        self.policy = json.loads(raw["decision_policy.json"])
        self.calibration = json.loads(raw["anomaly_calibration.json"])
        self.specialist = None
        if self.config.get("specialist_threshold") is not None:
            payload = (directory / specialist_file).read_bytes()
            if sha256(payload).hexdigest() != self.config["specialist_sha256"]:
                raise ValueError("Shadow specialist integrity check failed")
            loaded = joblib.load(BytesIO(payload))
            order = loaded.get("order") or self.config.get("specialist_feature_order")
            self.specialist = SimpleNamespace(xgb=loaded["xgb"], probability=loaded["probability"], order=order)
        elif self.guard_version == 7:
            raise ValueError("Guard v3 requires a specialist")
        # One thread per shadow prediction, so shadow never oversubscribes the CPU used by serving.
        for model in (self.xgb, self.specialist.xgb if self.specialist else None):
            if model is not None:
                model.set_params(n_jobs=1)
        self.iso.set_params(n_jobs=1)
        self.guard, self.names, self.state_class, self.target_of = guard, names, state_class, target_of
        self.max_wallets = max_wallets
        self.states, self.lock = OrderedDict(), Lock()
        self.records, self.latency = deque(maxlen=1000), deque(maxlen=5000)
        self.disagreement, self.evictions, self.failures, self.dropped = Counter(), 0, 0, 0
        self.slots = BoundedSemaphore(queue_size)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fraud-shadow")

    def submit(self, txn, ts, features, *, learn, serving_action):
        if not self.slots.acquire(blocking=False):
            self.dropped += 1
            return None
        snapshot = dict(features)          # the serving path may not mutate what shadow reads

        def run():
            try:
                self.observe(txn, ts, snapshot, learn=learn, serving_action=serving_action)
            except Exception as error:
                self.failures += 1
                logger.error("Shadow decision failed (%s)", type(error).__name__)
            finally:
                self.slots.release()
        return self.worker.submit(run)

    def close(self):
        self.worker.shutdown(wait=True)

    def _state(self, user_id):
        state = self.states.pop(user_id, None) or self.state_class()
        self.states[user_id] = state
        if len(self.states) > self.max_wallets:
            self.states.popitem(last=False)
            self.evictions += 1
        return state

    def observe(self, txn, ts, features, *, learn, serving_action=None):
        begin = perf_counter()
        with self.lock:
            state = self._state(txn.user_id)
            target = self.target_of(txn.channel, txn.recipient_id, txn.merchant_id)
            age = txn.recipient_age_days if txn.recipient_id else None
            args = (ts, float(txn.amount), txn.channel, txn.device_id, target)
            seq = state.features(*args, age) if self.guard_version == 7 else state.features(*args)
            result = score_transaction(features, self.xgb, self.iso, self.order, policy=self.policy,
                                       calibration=self.calibration)
            specialist = None
            if self.specialist is not None:
                row = np.array([[seq[f] if f in seq else features[f] for f in self.specialist.order]], dtype=np.float32)
                specialist = float(fraud_probability(self.specialist.xgb.predict(row, output_margin=True),
                                                     self.specialist.probability)[0])
            f = {k: features[k] for k in (*AUTH_FEATURE_ORDER, "session_verified")}
            if self.guard_version == 7:
                decision = self.guard.decide(f, seq, result.fraud_risk_score, result.ml_supervised_score,
                                             self.config["threshold"], specialist, self.config["specialist_threshold"],
                                             self.config["review_floor"])
                state.record(*args, learn=learn, features=seq, recipient_age=age)
            else:
                decision = self.guard.decide(f, seq, result.fraud_risk_score, result.ml_supervised_score,
                                             self.config["threshold"], specialist, self.config.get("specialist_threshold"))
                state.record(*args, learn=learn, features=seq)
            serving = SERVING_ACTIONS.get(serving_action, serving_action)
            elapsed = 1000 * (perf_counter() - begin)
            record = {"model_version": self.version, "guard_version": self.guard_version, "action": decision.action,
                      "rules": list(decision.rules), "risk_score": round(float(result.fraud_risk_score), 4),
                      "fraud_probability": round(float(result.ml_supervised_score), 4),
                      "threshold": self.config["threshold"], "serving_action": serving, "latency_ms": round(elapsed, 3)}
            if specialist is not None:
                record["specialist_probability"] = round(specialist, 4)
            self.records.append(record)
            self.latency.append(elapsed)
            self.disagreement[(serving, decision.action)] += 1
        logger.info("shadow_decision %s", json.dumps(record, sort_keys=True))
        return record

    def summary(self):
        with self.lock:
            latency = np.array(self.latency) if self.latency else np.array([0.0])
            matrix = {}
            for (serving, candidate), count in self.disagreement.items():
                matrix.setdefault(str(serving), {})[candidate] = count
            total = sum(self.disagreement.values())
            agree = sum(n for (a, b), n in self.disagreement.items() if a == b)
            return {"enabled": True, "model_version": self.version, "guard_version": self.guard_version,
                    "decisions": total, "agreement_rate": agree / total if total else None,
                    "serving_vs_shadow": matrix, "failures": self.failures, "dropped": self.dropped,
                    "wallets_tracked": len(self.states),
                    "wallet_evictions": self.evictions,
                    "latency_ms": {"p50": float(np.percentile(latency, 50)), "p95": float(np.percentile(latency, 95)),
                                   "p99": float(np.percentile(latency, 99))}}


def load(state, directory):
    state.shadow = None
    if not directory:
        return
    try:
        state.shadow = ShadowGuard(directory, int(os.environ.get("FRAUD_SHADOW_MAX_WALLETS", "50000")),
                                   int(os.environ.get("FRAUD_SHADOW_QUEUE", "10000")))
    except Exception as error:  # shadow must never prevent serving
        logger.error("Shadow guard unavailable (%s)", type(error).__name__)


def observe(state, txn, ts, features, *, learn, serving_action=None):
    """Queue a shadow evaluation; returns immediately and never raises into serving."""
    shadow = getattr(state, "shadow", None)
    if shadow is None:
        return None
    try:
        return shadow.submit(txn, ts, features, learn=learn, serving_action=serving_action)
    except Exception as error:
        shadow.failures += 1
        logger.error("Shadow submission failed (%s)", type(error).__name__)
        return None


def close(state):
    shadow = getattr(state, "shadow", None)
    if shadow is not None:
        shadow.close()


def summary(state):
    shadow = getattr(state, "shadow", None)
    return shadow.summary() if shadow is not None else {"enabled": False}
