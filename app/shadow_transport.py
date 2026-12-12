"""Bounded, non-blocking event copy to the isolated shadow service (off unless configured).

Enabled only when both ``FRAUD_SHADOW_URL`` and ``FRAUD_SHADOW_PSEUDONYM_KEY`` (at least
32 characters) are set, plus ``FRAUD_SHADOW_INGEST_KEY``. The authorization path only
builds a pseudonymised event and does a non-blocking ``put`` on a bounded queue. One
daemon thread batches and POSTs events with a short timeout. A full queue, an HTTP
error, a timeout or 429 backpressure drops the event and counts it; nothing is retried
inline and nothing can change a serving decision.
"""
import logging
import os
import queue
import threading
from time import perf_counter

logger = logging.getLogger("fraud.shadow.transport")
SERVING = {"ALLOW": "ALLOW", "FLAG": "REVIEW", "BLOCK": "BLOCK"}


class Transport:
    def __init__(self, url, key, ingest_key, *, queue_size=10_000, batch=100, timeout=.5):
        self.url, self.key, self.ingest_key = url.rstrip("/") + "/v1/events", key.encode(), ingest_key
        self.events = queue.Queue(maxsize=queue_size)
        self.batch, self.timeout = batch, timeout
        self.counters = {"queued": 0, "sent": 0, "dropped_queue_full": 0, "dropped_send_failure": 0,
                         "dropped_backpressure": 0, "build_failures": 0}
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="shadow-transport", daemon=True)
        self.thread.start()

    def submit(self, txn, ts, transaction_id, features, decision, learned):
        from src.phase8.events import build_event     # imported only when the transport is enabled
        try:
            event = build_event(self.key, user_id=txn.user_id, transaction_id=transaction_id, ts=ts, amount=txn.amount,
                                channel=txn.channel, device_id=txn.device_id, merchant_id=txn.merchant_id,
                                recipient_id=txn.recipient_id, recipient_age_days=txn.recipient_age_days,
                                features=features, serving_action=SERVING[decision], learn=learned)
        except Exception:
            self.counters["build_failures"] += 1
            return False
        try:
            self.events.put_nowait(event)
            self.counters["queued"] += 1
            return True
        except queue.Full:
            self.counters["dropped_queue_full"] += 1
            return False

    def _post(self, batch):
        """Standard-library HTTP so the production image needs no extra dependency."""
        import json
        from urllib import error, request
        body = json.dumps(batch).encode()
        call = request.Request(self.url, data=body, method="POST",
                               headers={"Content-Type": "application/json", "X-Shadow-Key": self.ingest_key})
        try:
            with request.urlopen(call, timeout=self.timeout) as reply:
                return reply.status
        except error.HTTPError as failure:
            return failure.code

    def _run(self):
        while not (self.stop.is_set() and self.events.empty()):
            try:
                batch = [self.events.get(timeout=.1)]
            except queue.Empty:
                continue
            while len(batch) < self.batch:
                try:
                    batch.append(self.events.get_nowait())
                except queue.Empty:
                    break
            try:
                status = self._post(batch)
                if status == 429:
                    self.counters["dropped_backpressure"] += len(batch)
                elif status >= 400:
                    self.counters["dropped_send_failure"] += len(batch)
                else:
                    self.counters["sent"] += len(batch)
            except Exception:                   # timeouts, refused connections, DNS: drop and count
                self.counters["dropped_send_failure"] += len(batch)

    def close(self, wait=2.0):
        self.stop.set()
        self.thread.join(timeout=wait)


def load(state):
    state.shadow_transport = None
    url, key, ingest = (os.environ.get(n) for n in ("FRAUD_SHADOW_URL", "FRAUD_SHADOW_PSEUDONYM_KEY",
                                                     "FRAUD_SHADOW_INGEST_KEY"))
    if not (url and key and ingest):
        return
    if len(key) < 32:
        logger.error("Shadow transport disabled: pseudonymisation key too short")
        return
    state.shadow_transport = Transport(url, key, ingest, queue_size=int(os.environ.get("FRAUD_SHADOW_QUEUE", "10000")))


def submit(state, txn, ts, transaction_id, features, decision, learned):
    transport = getattr(state, "shadow_transport", None)
    if transport is None:
        return False
    try:
        return transport.submit(txn, ts, transaction_id, features, decision, learned)
    except Exception:
        return False


def close(state):
    transport = getattr(state, "shadow_transport", None)
    if transport is not None:
        transport.close()


def counters(state):
    transport = getattr(state, "shadow_transport", None)
    return dict(transport.counters, queue_depth=transport.events.qsize()) if transport else {"enabled": False}
