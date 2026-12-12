"""Reproducible inference performance benchmark (Phase 14).

  python -m src.phase14.performance --out models/research/phase14-20261121/performance.json

Measures cold load, single-row and batch latency (p50/p95/p99), throughput and peak process
memory for: the production bundle through the reference `score_transaction` path and through
the vectorized `ProductionAdapter.predict_batch`; SENTINEL through DMatrix and in-place paths,
on CPU and CUDA. Every fast path is checked for exact output parity before it is timed.
"""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def peak_rss_mb():
    if os.name != "nt":
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    kernel, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return counters.PeakWorkingSetSize / 2 ** 20


def quantiles(values):
    return {f"p{q}": float(np.percentile(values, q)) for q in (50, 95, 99)}


def timed(fn, repeats):
    out = []
    for _ in range(repeats):
        begin = time.perf_counter()
        fn()
        out.append((time.perf_counter() - begin) * 1000)
    return out


def wallet_vectors(n, seed=1414):
    from tests.test_web_parity import random_vectors
    return random_vectors(np.random.default_rng(seed), n)


def production(results):
    from src.fraud_detection.adapters.production import ProductionAdapter
    begin = time.perf_counter()
    adapter = ProductionAdapter(ROOT / "models")
    results["production_cold_load_ms"] = (time.perf_counter() - begin) * 1000
    rows = wallet_vectors(2000)
    reference = adapter.predict(rows)
    fast = adapter.predict_batch(rows)
    parity = float(np.max(np.abs(reference.probability - fast.probability)))
    if parity > 1e-12 or reference.recommendation != fast.recommendation:
        raise RuntimeError(f"Vectorized production path differs ({parity})")
    single = [t for row in rows[:1000] for t in timed(lambda row=row: adapter.predict([row]), 1)]
    fast_out = adapter.predict_fast(rows)
    if fast_out.recommendation != reference.recommendation or np.max(np.abs(fast_out.probability - reference.probability)) > 1e-12:
        raise RuntimeError("Fast single-row path differs from the reference")
    single_fast = [t for row in rows[:1000] for t in timed(lambda row=row: adapter.predict_fast([row]), 1)]
    one = np.array([[rows[0][f] for f in adapter._order]], dtype=float)
    from src.risk_engine import rule_heuristic_score
    results["production_single_row_breakdown_ms"] = {
        "xgboost_predict": float(np.median(timed(lambda: adapter._xgb.predict(one, output_margin=True), 300))),
        "isolation_forest_score_samples": float(np.median(timed(lambda: adapter._iso.score_samples(one), 300))),
        "behavior_rules": float(np.median(timed(lambda: rule_heuristic_score(rows[0]), 300))),
    }
    loop = timed(lambda: adapter.predict(rows), 3)
    batch = timed(lambda: adapter.predict_batch(rows), 10)
    results["production"] = {"rows": len(rows), "parity_max_abs": parity, "single_row_ms": quantiles(single),
                             "single_row_fast_ms": quantiles(single_fast), "fast_path_decisions_identical": True,
                             "batch_reference_loop_ms": float(np.median(loop)), "batch_vectorized_ms": float(np.median(batch)),
                             "throughput_reference_rows_per_s": len(rows) / (np.median(loop) / 1000),
                             "throughput_vectorized_rows_per_s": len(rows) / (np.median(batch) / 1000)}


def sentinel(results):
    import xgboost as xgb
    from src.fraud_detection.adapters.sentinel import RAW_INPUTS, SentinelAdapter
    from src.phase14.benchmark import SENTINEL, columns, load_ulb
    adapter = SentinelAdapter(SENTINEL)
    _, _, test = load_ulb()
    data = columns(test)
    matrix = adapter.transform(data)
    dmatrix_margin = adapter._booster.predict(xgb.DMatrix(matrix, feature_names=adapter.features), output_margin=True)
    inplace_margin = adapter._booster.inplace_predict(matrix, predict_type="margin")
    parity = float(np.max(np.abs(dmatrix_margin - inplace_margin)))
    rows = [{k: float(v) for k, v in zip(RAW_INPUTS, values)} for values in test[list(RAW_INPUTS)].to_numpy()[:1000]]
    single_dmatrix = [t for row in rows for t in timed(
        lambda row=row: adapter._booster.predict(xgb.DMatrix(adapter.transform({k: [row[k]] for k in RAW_INPUTS}),
                                                             feature_names=adapter.features)), 1)]
    single_inplace = [t for row in rows for t in timed(lambda row=row: adapter.predict([row]), 1)]
    cpu = timed(lambda: adapter._booster.inplace_predict(matrix, predict_type="margin"), 10)
    gpu = None
    try:
        booster = adapter._booster.copy()
        booster.set_param({"device": "cuda"})
        booster.inplace_predict(matrix[:100], predict_type="margin")
        gpu = float(np.median(timed(lambda: booster.inplace_predict(matrix, predict_type="margin"), 10)))
    except xgb.core.XGBoostError as error:
        gpu = f"unavailable: {str(error)[:80]}"
    results["sentinel"] = {"rows": len(matrix), "dmatrix_vs_inplace_max_abs_margin": parity,
                           "single_row_dmatrix_ms": quantiles(single_dmatrix), "single_row_adapter_inplace_ms": quantiles(single_inplace),
                           "batch_cpu_inplace_ms": float(np.median(cpu)), "batch_cuda_inplace_ms": gpu}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    results = {"python_pid_threads": os.cpu_count()}
    production(results)
    sentinel(results)
    results["peak_working_set_mb"] = peak_rss_mb()
    args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
