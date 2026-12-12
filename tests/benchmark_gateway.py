"""Measure actual enrolled payments on a disposable local gateway."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Thread
from time import perf_counter, sleep
from urllib.parse import urlsplit
from uuid import uuid4
import json
import os
import sqlite3

import httpx
import numpy as np


def benchmark(api_url, database):
    key = os.environ.get("FRAUD_API_KEY")
    with httpx.Client(base_url=api_url, headers={"X-API-Key": key} if key else {}, timeout=20, trust_env=False) as client:
        prefix = "BENCH-" + uuid4().hex[:10]
        at = datetime.now(timezone.utc)
        payloads = []
        for n in range(121):
            user = f"{prefix}-{n}"
            client.post("/wallets", json={
                "user_id": user, "opening_balance": 100, "home_country": "EG", "timezone": "Africa/Cairo",
            }).raise_for_status()
            client.post(f"/wallets/{user}/logins", json={
                "session_id": "known", "device_id": "synthetic-phone", "country": "EG", "ip_address": "192.0.2.10",
                "verified": True, "timestamp": (at - timedelta(minutes=1)).isoformat(),
            }).raise_for_status()
            payloads.append({
                "user_id": user, "session_id": "known", "transaction_id": "single-purchase",
                "amount": 32, "channel": "CARD_PRESENT", "country": "EG", "device_id": "synthetic-phone",
                "merchant_id": "synthetic-shop",
            })

        def score(payload):
            start = perf_counter()
            response = client.post("/score", json=payload)
            response.raise_for_status()
            return (perf_counter() - start) * 1000, response.json()["payment_status"]

        def stats(values, elapsed):
            median, tail = np.percentile([value[0] for value in values], [50, 95])
            return {"requests": len(values), "approved": sum(value[1] == "APPROVED" for value in values),
                    "p50_ms": round(float(median), 2), "p95_ms": round(float(tail), 2),
                    "requests_per_second": round(len(values) / elapsed, 2)}

        start = perf_counter()
        sequential = [score(row) for row in payloads[:80]]
        result = {"sequential": stats(sequential, perf_counter() - start)}
        start = perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            concurrent = list(pool.map(score, payloads[80:120]))
        result["four_workers"] = stats(concurrent, perf_counter() - start)
        if database:
            locked = Event()

            def hold_writer():
                db = sqlite3.connect(database)
                try:
                    db.execute("BEGIN IMMEDIATE")
                    locked.set()
                    sleep(.15)
                    db.rollback()
                finally:
                    db.close()

            thread = Thread(target=hold_writer)
            thread.start()
            try:
                if not locked.wait(timeout=5):
                    raise RuntimeError("Could not open the isolated SQLite write transaction")
                milliseconds, status = score(payloads[-1])
                result["controlled_write_contention"] = {"hold_ms": 150, "response_ms": round(milliseconds, 2),
                                                          "status": status}
            finally:
                thread.join(timeout=5)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--database", type=Path, help="SQLite path for an isolated contention check")
    parser.add_argument("--disposable-wallets", required=True, action="store_true",
                        help="Confirm the target is a disposable synthetic gateway")
    arguments = parser.parse_args()
    target = urlsplit(arguments.api)
    if target.scheme not in {"http", "https"} or target.hostname not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("Use an isolated loopback API")
    benchmark(arguments.api, arguments.database)
