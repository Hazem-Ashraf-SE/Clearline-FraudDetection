"""Inference service: domain/schema validation, single and batch scoring, latency, fail-closed errors."""
from collections import deque
from time import perf_counter

import numpy as np

from src.fraud_detection.contracts import InferenceError, SchemaError


class InferenceService:
    def __init__(self, adapter, *, window=5000):
        self.adapter = adapter
        self._latency = deque(maxlen=window)
        self.errors = 0

    def score(self, rows, domain):
        """Score a batch. Any failure raises InferenceError: the caller must not treat it as ALLOW."""
        begin = perf_counter()
        try:
            for row in rows:
                self.adapter.schema.validate(row, domain)
            output = self.adapter.predict(rows)
        except (SchemaError, InferenceError) as error:
            self.errors += 1
            raise InferenceError(str(error)) from None
        except Exception as error:                      # unexpected model failure: never fail open
            self.errors += 1
            raise InferenceError(f"Unexpected scoring failure ({type(error).__name__})") from None
        self._latency.append((perf_counter() - begin) * 1000 / max(len(rows), 1))
        return output

    def score_one(self, row, domain):
        return self.score([row], domain)

    def latency_ms(self):
        data = np.array(self._latency) if self._latency else np.array([0.0])
        return {f"p{q}": float(np.percentile(data, q)) for q in (50, 95, 99)}
