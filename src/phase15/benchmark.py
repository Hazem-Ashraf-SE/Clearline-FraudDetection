"""Phase 15 parity and end-to-end latency benchmark for FRAUD_FAST_INFERENCE.

  python -m src.phase15.benchmark --out models/research/phase15-20261121/benchmark.json

1. Scorer level: reference `score_transaction` vs `FastScorer` on 20,000 random valid wallet
   feature vectors; every `RiskResult` field compared; latency of both paths.
2. API level: two disposable uvicorn gateways (flag off / on) on loopback with a temporary
   database and throwaway keys; identical payload streams, sequential and 8-way concurrent;
   p50/p95/p99, throughput, error counts and response parity (volatile fields excluded).
No production database, credential or port is used; the servers are stopped afterwards.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import joblib
import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def scorer_level(n=20000):
    from src.fraud_detection.fast_scoring import FastScorer
    from src.model_artifacts import load_artifacts
    from src.risk_engine import score_transaction
    from tests.test_web_parity import random_vectors
    raw, version = load_artifacts(ROOT / "models")
    xgb, iso = joblib.load(BytesIO(raw["xgb_model.joblib"])), joblib.load(BytesIO(raw["iso_forest.joblib"]))
    order, policy = json.loads(raw["feature_order.json"]), json.loads(raw["decision_policy.json"])
    calibration = json.loads(raw["anomaly_calibration.json"])
    scorer = FastScorer(iso)
    rows = random_vectors(np.random.default_rng(1500), n)
    ref_t, fast_t, mismatched, decisions = [], [], 0, {}
    for row in rows:
        begin = time.perf_counter()
        a = score_transaction(row, xgb, iso, order, policy=policy, calibration=calibration)
        ref_t.append((time.perf_counter() - begin) * 1000)
        begin = time.perf_counter()
        b = scorer.score(row, xgb, order, policy=policy, calibration=calibration)
        fast_t.append((time.perf_counter() - begin) * 1000)
        mismatched += a.to_dict() != b.to_dict()
        decisions[a.decision] = decisions.get(a.decision, 0) + 1
    q = lambda v: {f"p{p}": float(np.percentile(v, p)) for p in (50, 95, 99)}  # noqa: E731
    return {"model_version": version, "rows": n, "result_mismatches": mismatched, "decision_mix": decisions,
            "boundary_rechecks": scorer.stats["boundary_rechecks"], "fast_failures": scorer.stats["fast_failures"],
            "reference_ms": q(ref_t), "fast_ms": q(fast_t)}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def payloads(n, prefix):
    from tests.test_phase15 import random_payloads
    return [p | {"user_id": f"{prefix}-{p['user_id']}", "transaction_id": f"{prefix}-{p['transaction_id']}"} for p in random_payloads(n)]


def run_gateway(enabled, workdir, n=600):
    port, key = free_port(), secrets.token_urlsafe(32)
    env = {k: v for k, v in os.environ.items() if not k.startswith("FRAUD_")}
    env.update(FRAUD_DB_PATH=str(workdir / f"gateway-{enabled}.db"), FRAUD_API_KEY=key,
               FRAUD_GATEWAY_REQUESTS_PER_MINUTE="1000000", PYTHONDONTWRITEBYTECODE="1")
    if enabled:
        env["FRAUD_FAST_INFERENCE"] = "1"
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
                               "--workers", "1", "--no-access-log", "--log-level", "warning"], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"X-API-Key": key}, timeout=30, trust_env=False) as client:
            for _ in range(150):
                try:
                    if client.get("/health").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.2)
            for p in payloads(30, "warm"):
                client.post("/score", json=p)
            sequential, bodies = [], []
            for p in payloads(n, "seq"):
                begin = time.perf_counter()
                response = client.post("/score", json=p)
                sequential.append((time.perf_counter() - begin) * 1000)
                bodies.append((response.status_code, {k: v for k, v in response.json().items()
                                                      if k not in ("latency_ms", "notification_id", "transaction_id")}))
            concurrent = payloads(n, "con")
            begin = time.perf_counter()
            with ThreadPoolExecutor(8) as pool:
                answers = list(pool.map(lambda p: client.post("/score", json=p), concurrent))
            codes = [a.status_code for a in answers]
            non_200 = Counter(f"{a.status_code} {a.json().get('detail')}" for a in answers if a.status_code != 200)
            wall = time.perf_counter() - begin
    finally:
        server.terminate()
        server.wait(timeout=30)
    q = {f"p{p}": float(np.percentile(sequential, p)) for p in (50, 95, 99)}
    return {"sequential_ms": q, "sequential_errors": sum(code != 200 for code, _ in bodies),
            "concurrent_requests": len(codes), "concurrent_errors": sum(c != 200 for c in codes),
            "concurrent_throughput_rps": len(codes) / wall, "concurrent_non_200": dict(non_200),
            "unique_users_concurrent": len({p["user_id"] for p in concurrent})}, bodies


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    result = {"scorer": scorer_level()}
    print("scorer", json.dumps(result["scorer"]), flush=True)
    with tempfile.TemporaryDirectory() as folder:
        reference, ref_bodies = run_gateway(False, Path(folder))
        fast, fast_bodies = run_gateway(True, Path(folder))
    result["api"] = {"reference": reference, "fast": fast,
                     "response_mismatches": sum(a != b for a, b in zip(ref_bodies, fast_bodies)), "responses_compared": len(ref_bodies)}
    args.out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print("api", json.dumps(result["api"]), flush=True)


if __name__ == "__main__":
    main()
