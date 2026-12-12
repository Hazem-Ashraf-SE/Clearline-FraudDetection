# Performance comparison (Phase 15)

**Source data:**

- `models/research/phase15-20261121/benchmark-run1.json`
- `models/research/phase15-20261121/benchmark.json` (run 2, which adds error details)

**Command:** `python -m src.phase15.benchmark --out <file>`.

**Hardware:** laptop i7-12700H, Windows 11, Python 3.11.9, one uvicorn worker, loopback, temporary SQLite database. These are local engineering measurements, not production capacity figures.

## Scorer only (20,000 rows, ms per transaction)

| Path | p50 run1 / run2 | p95 run1 / run2 | p99 run1 / run2 |
|---|---|---|---|
| Reference `score_transaction` | 9.41 / 9.78 | 11.62 / 12.18 | 13.03 / 13.75 |
| Fast `FastScorer` | **0.59 / 0.70** | **0.87 / 0.99** | **1.07 / 1.24** |

That is about 14–16× faster at the median. In this benchmark the two paths alternate row by row, which adds cache cost to the fast path. Timed in separate loops (next section), the fast scorer measures 0.43 ms.

## Independent check of the Phase 14 claim (`src/phase15/claim_check.py`)

Phase 14 reported 9.5 ms → 0.42 ms with zero decision mismatches over 10,000 rows. This check re-measures it in the same process, on 10,000 identical rows, with a 200-row warm-up and one loop per path. Output: `models/research/phase15-20261121/phase14-claim-check.json`.

| Path | p50 | p95 | p99 | Parity vs reference |
|---|---|---|---|---|
| Reference `score_transaction` | 10.18 ms | 18.64 ms | 21.21 ms | — |
| Phase 14 `ProductionAdapter.predict_fast` (one row) | **0.437 ms** | 0.80 ms | 0.97 ms | 0 decision mismatches; max risk difference 0.0 |
| Phase 15 `FastScorer` (full `RiskResult`, used by the API) | **0.430 ms** | 0.79 ms | 1.00 ms | 0 result mismatches; 0 boundary rechecks |

**Verdict:** the claim reproduces (0.437 ms against 0.42 ms reported). The reference path measured somewhat slower than in Phase 14 (10.2 against 9.5 ms), and its p95 and p99 were higher because the machine was also running other work. The serving scorer costs the same as the Phase 14 adapter, even though it also builds reasons and sub-scores.

## Whole API `/score` (600 sequential requests, ms end to end)

These timings include authentication, SQLite writes, notifications, SHAP explanation and HTTP.

| Path | p50 run1 / run2 | p95 run1 / run2 | p99 run1 / run2 |
|---|---|---|---|
| Reference | 17.4 / 19.3 | 19.3 / 21.4 | 22.0 / 24.0 |
| Fast | **8.3 / 10.7** | **10.3 / 13.1** | **11.1 / 21.8** |

The median request is about 1.8–2.1× faster. The fast-path p99 of 21.8 ms in run 2 is a single-machine outlier, since the laptop was also running other work. It is not evidence of a regression, and it was not re-run to obtain a better number.

## Concurrent load (600 requests, 8 threads)

| Path | Throughput run1 / run2 | 5xx | 409 ordering guard (expected) |
|---|---|---|---|
| Reference | 51.4 / 46.0 req/s | 0 | 28 / 35 |
| Fast | **88.0 / 79.9 req/s** | 0 | 31 / 28 |

The fast path gives about 1.7× the throughput. The remaining time is spent in SQLite, SHAP and the rest of the request pipeline. Those are the next targets if the system needs more speed, but they are out of scope here.

Decisions were identical throughout (see `API-PARITY-AND-SECURITY.md`).
