# Performance benchmark (Phase 14)

## Setup

- **Hardware:** Intel i7-12700H (20 threads); 15.6 GB RAM; NVIDIA RTX 4050 Laptop GPU, 6 GB, driver 617.42. **Not an RTX 5060.**
- **Software:** Windows 11; Python 3.11.9; xgboost 2.1.4; scikit-learn 1.6.1; Node 24.12.0.

**Reproduce:**

```powershell
.\.venv\Scripts\python.exe -m src.phase14.performance --out models/research/phase14-20261121/performance.json
```

```powershell
node web/latency-bench.mjs
```

Every fast path below is checked for identical output against its reference before it is timed. On 10,000 random wallet vectors (`tests/test_phase14.py`), there were 0 risk-score and 0 decision mismatches.

## Production model, Python (2,000 random valid wallet feature vectors)

| Path | p50 | p95 | p99 | Throughput |
| --- | --- | --- | --- | --- |
| Reference `score_transaction` (one row at a time, used by the FastAPI gateway) | 9.51 ms | 11.51 ms | 12.74 ms | 105 rows/s |
| **Fast single-row path**, `ProductionAdapter.predict_fast` (array IsolationForest) | **0.42 ms** | 0.56 ms | 0.68 ms | — |
| **Vectorized batch**, `ProductionAdapter.predict_batch` (2,000 rows) | 40.3 ms per batch | — | — | **49,600 rows/s** |

**Where the time goes in one reference call** (median):

| Step | Time |
| --- | --- |
| XGBoost | 0.14 ms |
| **IsolationForest `score_samples`** | **8.50 ms** |
| Behaviour rules | 0.002 ms |

`src/fraud_detection/anomaly.py` evaluates the same fitted forest from its tree arrays. It matches scikit-learn to within 3.3e-16 and takes 0.14 ms.

**Other measurements:**

- Cold load (hash check plus joblib load of the trusted bundle): 1.25 s.
- Peak working set of the benchmark process: 431 MB.

## SENTINEL (56,962 ULB test rows)

| Path | p50 | p95 | p99 |
| --- | --- | --- | --- |
| Single row with `DMatrix` | 4.36 ms | 4.68 ms | 4.91 ms |
| **Single row with in-place prediction** (identical margins) | **0.16 ms** | 0.24 ms | 0.35 ms |
| Batch, CPU in-place | 138 ms (412,000 rows/s) | — | — |
| Batch, CUDA | 88 ms | — | — |

Cold load: 121 ms.

## Node wallet decision (frozen model plus wallet policy)

| Configuration | p50 | p95 | p99 |
| --- | --- | --- | --- |
| Model and policy | 0.086 ms | 0.146 ms | 0.253 ms |
| With the Phase 11 shadow | 0.159 ms | 0.230 ms | 0.362 ms |

## GPU

The GPU helps only for large offline batches: 1.6× faster on 57,000 rows, after a data copy that XGBoost warns about. For single transactions, transfer overhead dominates, so **serving should stay on CPU**. No GPU work is enabled by default.

## Not changed

The FastAPI gateway still uses the pinned `risk_engine.score_transaction`. Its 9.5 ms is dominated by scikit-learn per-call overhead. Switching the gateway to `predict_fast` would cut that to about 0.4 ms, but it is a change to the serving path and needs approval. It is documented, not applied.
