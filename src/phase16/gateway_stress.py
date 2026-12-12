"""Phase 16 gateway stress, idempotency and ordering test against real uvicorn servers.

  python -m src.phase16.gateway_stress --out models/research/phase16-20261121/gateway-stress.json

For each inference path (FRAUD_FAST_INFERENCE off, then on) a disposable gateway is started on a
free loopback port with a temporary database and throwaway keys, then:

1. duplicate storm   48 identical requests (same transaction ID) from 16 threads: one stored event,
                     every answer identical.
2. conflicting reuse 16 threads reuse one transaction ID with 4 different amounts: one fingerprint
                     wins, the rest get 409, no 5xx.
3. ordering          an earlier timestamp after a later one for the same user gets 409.
4. sustained load    32 threads, 3,200 valid requests from 320 users (each user's requests in time
                     order on one thread) mixed with 320 malformed requests: latency quantiles,
                     throughput, status histogram; malformed must be 422, never 5xx.
5. counters          /analyst/inference after the run (fast path: fast_failures must be 0).
No production database, port or credential is used.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CHANNELS = ("CARD_PRESENT", "CARD_NOT_PRESENT", "UPI_WALLET", "WIRE_TRANSFER")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def payload(user, i, rng, minute=None):
    minute = i * 9 + int(rng.integers(0, 5)) if minute is None else minute
    body = {"transaction_id": f"{user}-T{i}", "user_id": user, "amount": round(float(rng.uniform(3, 400)), 2),
            "channel": CHANNELS[int(rng.integers(0, 4))], "country": "EG", "merchant_id": f"M{int(rng.integers(0, 20))}",
            "device_id": f"D-{user}", "timestamp": f"2026-04-{1 + minute // 1440:02d}T{(minute // 60) % 24:02d}:{minute % 60:02d}:00Z"}
    if body["channel"] in ("UPI_WALLET", "WIRE_TRANSFER"):
        body.update(recipient_id=f"R{int(rng.integers(0, 30))}", recipient_age_days=int(rng.integers(0, 500)))
    return body


MALFORMED = ({"user_id": "bad", "amount": -5, "channel": "UPI_WALLET", "country": "EG", "merchant_id": "M", "device_id": "D"},
             {"user_id": "bad", "amount": 10, "channel": "UPI_WALLET", "country": "Egypt", "merchant_id": "M", "device_id": "D"},
             {"user_id": "bad", "amount": 10, "country": "EG", "merchant_id": "M", "device_id": "D"},
             {"user_id": "bad", "amount": 10, "channel": "UPI_WALLET", "country": "EG", "merchant_id": "M", "device_id": "D",
              "recipient_age_days": 3})


class Gateway:
    def __init__(self, fast, folder, extra_env=None):
        self.port, self.key, self.analyst = free_port(), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.db = Path(folder) / f"gateway-{int(fast)}.db"
        env = {k: v for k, v in os.environ.items() if not k.startswith("FRAUD_")}
        env.update(FRAUD_DB_PATH=str(self.db), FRAUD_API_KEY=self.key, FRAUD_ANALYST_API_KEY=self.analyst,
                   FRAUD_GATEWAY_REQUESTS_PER_MINUTE="10000000", FRAUD_ANALYST_REQUESTS_PER_MINUTE="10000", PYTHONDONTWRITEBYTECODE="1")
        if fast:
            env["FRAUD_FAST_INFERENCE"] = "1"
        env.update(extra_env or {})
        self.process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port",
                                         str(self.port), "--workers", "1", "--no-access-log", "--log-level", "warning"],
                                        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", headers={"X-API-Key": self.key}, timeout=60,
                                   trust_env=False, limits=httpx.Limits(max_connections=64, max_keepalive_connections=64))
        for _ in range(200):
            try:
                if self.client.get("/health").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(.2)
        raise RuntimeError("gateway did not become ready")

    def close(self):
        self.client.close()
        self.process.terminate()
        self.process.wait(timeout=30)

    def events(self, user):
        with sqlite3.connect(self.db) as db:
            return db.execute("SELECT COUNT(*) FROM events WHERE user_id = ?", (user,)).fetchone()[0]


def duplicate_storm(gw, rng):
    body = payload("dup-user", 1, rng)
    with ThreadPoolExecutor(16) as pool:
        answers = list(pool.map(lambda _: gw.client.post("/score", json=body), range(48)))
    texts = {a.text for a in answers if a.status_code == 200}
    return {"requests": 48, "statuses": dict(Counter(a.status_code for a in answers)), "distinct_bodies": len(texts),
            "stored_events": gw.events("dup-user"), "passed": all(a.status_code == 200 for a in answers) and len(texts) == 1
            and gw.events("dup-user") == 1}


def conflicting_reuse(gw, rng):
    base = payload("conflict-user", 1, rng)
    bodies = [base | {"amount": 10 + k} for k in range(4)] * 4
    with ThreadPoolExecutor(16) as pool:
        answers = list(pool.map(lambda b: (b["amount"], gw.client.post("/score", json=b)), bodies))
    winners = {amount for amount, a in answers if a.status_code == 200}
    statuses = Counter(a.status_code for _, a in answers)
    return {"requests": len(bodies), "statuses": dict(statuses), "winning_amounts": len(winners), "stored_events": gw.events("conflict-user"),
            "passed": len(winners) == 1 and set(statuses) <= {200, 409} and statuses[200] == 4 and gw.events("conflict-user") == 1}


def ordering(gw, rng):
    later, earlier, after = (payload("order-user", i, rng, minute=m) for i, m in ((1, 600), (2, 540), (3, 660)))
    codes = [gw.client.post("/score", json=b).status_code for b in (later, earlier, after)]
    return {"statuses": codes, "passed": codes == [200, 409, 200]}


def sustained(gw, rng, users=320, per_user=10, threads=32):
    streams = [[payload(f"load-{u}", i, rng) for i in range(per_user)] for u in range(users)]
    for k in range(users):                                  # one malformed request per user stream
        streams[k].insert(int(rng.integers(0, per_user)), MALFORMED[k % len(MALFORMED)])
    lanes = [[] for _ in range(threads)]
    for u, stream in enumerate(streams):
        lanes[u % threads].extend(stream)

    def drive(lane):
        out = []
        for body in lane:
            begin = time.perf_counter()
            response = gw.client.post("/score", json=body)
            out.append((body is MALFORMED[0] or body in MALFORMED, response.status_code, (time.perf_counter() - begin) * 1000))
        return out

    begin = time.perf_counter()
    with ThreadPoolExecutor(threads) as pool:
        results = [r for lane in pool.map(drive, lanes) for r in lane]
    wall = time.perf_counter() - begin
    valid = [r for r in results if not r[0]]
    malformed = [r for r in results if r[0]]
    latency = np.array([ms for _, code, ms in valid if code == 200])
    return {"threads": threads, "valid_requests": len(valid), "malformed_requests": len(malformed), "wall_seconds": wall,
            "throughput_rps": len(results) / wall, "valid_statuses": dict(Counter(c for _, c, _ in valid)),
            "malformed_statuses": dict(Counter(c for _, c, _ in malformed)),
            "latency_ms": {f"p{p}": float(np.percentile(latency, p)) for p in (50, 95, 99)} | {"max": float(latency.max())},
            "server_errors": sum(c >= 500 for _, c, _ in results),
            "passed": all(c == 200 for _, c, _ in valid) and all(c == 422 for _, c, _ in malformed)}


def run(fast, folder, extra_env=None):
    rng = np.random.default_rng(1616)
    gw = Gateway(fast, folder, extra_env)
    try:
        result = {"duplicate_storm": duplicate_storm(gw, rng), "conflicting_reuse": conflicting_reuse(gw, rng),
                  "ordering": ordering(gw, rng), "sustained": sustained(gw, rng)}
        result["inference"] = gw.client.get("/analyst/inference", headers={"X-Analyst-Key": gw.analyst}).json()
        result["health"] = gw.client.get("/health").json()
    finally:
        gw.close()
    return result


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--write-gate", choices=("default", "on", "off"), default="default",
                     help="FRAUD_DB_WRITE_GATE for the disposable gateways (remediation before/after comparison)")
    args = cli.parse_args()
    extra = {"on": {"FRAUD_DB_WRITE_GATE": "1"}, "off": {"FRAUD_DB_WRITE_GATE": "0"}}.get(args.write_gate, {})
    with tempfile.TemporaryDirectory() as folder:
        report = {"reference": run(False, folder, extra), "fast": run(True, folder, extra), "write_gate": args.write_gate}
    report["all_passed"] = all(section["passed"] for path in ("reference", "fast") for name, section in report[path].items()
                               if isinstance(section, dict) and "passed" in section)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=1)
    print(json.dumps({path: {k: (v.get("passed"), v.get("statuses") or v.get("valid_statuses")) for k, v in report[path].items()
                             if isinstance(v, dict) and "passed" in v} for path in ("reference", "fast")}, indent=1))
    print("all_passed", report["all_passed"])


if __name__ == "__main__":
    main()
