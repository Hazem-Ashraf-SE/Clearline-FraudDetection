# Stress, concurrency, ordering and idempotency (Phase 16)

All results below were executed in this session on the local laptop (i7-12700H, Windows 11).

## Wallet ledger: concurrent connections (`web/concurrency16.test.js`, in `npm test`)

Four worker threads, each with its own connection to one SQLite file, used the same signed-in session.

| Check | Load | Result |
|---|---|---|
| Duplicate request keys | 10 keys × 4 workers, identical payloads | every replay returned the same payment ID and status; one row per key |
| Conflicting reuse | 5 keys × 4 different amounts | exactly one amount owns each key; all others got 409 |
| Unique transfers | 60 | no busy-database or other unexpected error |
| Money conservation | after 120 requests | total balance equals the single $1,000 credit; the sender lost exactly the approved sum; no balance negative |
| Drain race | 4 × $40 against a $50 balance, concurrently | at most one approved; never overdrawn |

**Ordering:** the ledger assigns time itself (`Date.now()` inside `BEGIN IMMEDIATE`), so a client cannot submit an out-of-order payment.

## FastAPI gateway: real uvicorn servers (`src/phase16/gateway_stress.py`)

Evidence: `models/research/phase16-20261121/gateway-stress.json`. Each path ran on a disposable gateway: one worker, a temporary database and throwaway keys.

| Check | Reference path | Fast path (`FRAUD_FAST_INFERENCE=1`) |
|---|---|---|
| Duplicate storm: 48 identical requests, 16 threads | 48 × 200, 1 distinct body, 1 stored event | same |
| Conflicting reuse: 16 requests, 4 amounts, one ID | 4 × 200 + 12 × 409, 1 stored event | same |
| Ordering: later, then earlier, then later timestamp | 200, 409, 200 | same |
| Malformed requests in the load (320) | 320 × 422 | 320 × 422 |
| Sustained load: 32 threads, 3,200 valid requests | 3,161 × 200, **39 × 503** | 3,196 × 200, **4 × 503** |
| Throughput | 47.8 req/s | 82.3 req/s |
| Latency of successful requests, p50 / p95 / p99 | 22.6 / 2,559 / 7,534 ms | 14.0 / 1,543 / 5,700 ms |
| Inference counters after the run | — | 3,200 scored, 0 boundary rechecks, 0 fast failures |

**The 503 responses (a measured weakness).**

- **What they are:** every 503 was `Database temporarily unavailable` with `Retry-After: 2`, reproduced separately (7 of 1,024 in a rerun). A request waited longer than the gateway's 10-second SQLite busy timeout, because one writer serves 32 concurrent clients.
- **Safety:** this is fail-closed. Nothing is approved, nothing is recorded, and the client is told to retry. It is not an inference failure.
- **Fast path:** it reduces the problem, because shorter transactions hold the lock for less time, but it does not remove it.
- **Capacity knee:** Phase 15's 8-way load produced no 5xx responses, so on this machine the limit is between 8 and 32 concurrent clients per gateway process.
- **Run status:** the stress run is recorded as `all_passed: false`. The criterion (no 503 at 32 threads) was not relaxed.
- **Remedy (not in scope):** a server database with row-level locking, or a queue in front of the single writer. Either changes the serving architecture, so it needs a separate decision.

## Tests added

- `tests/test_phase16.py`:
  - duplicates, conflicts and ordering on both paths against real servers;
  - an 8-thread load slice with no 5xx;
  - label honesty;
  - the simulation evidence invariants.
- `web/concurrency16.test.js` and `web/sim16.test.js`.
