# API parity and security (Phase 15)

All numbers below were measured in this session on the local machine (i7-12700H, Windows 11, Python 3.11.9) against production bundle `3c63142a5991`.

## Decision and response parity

| Check | Rows | Result |
|---|---|---|
| Scorer: every `RiskResult` field, reference vs fast (`src/phase15/benchmark.py`) | 20,000 random valid vectors (BLOCK 9,964 / ALLOW 8,975 / FLAG 1,061) | **0 mismatches**, 1 boundary recheck, 0 fast failures. Two independent runs. |
| Scorer unit test (`test_fast_scorer_is_identical_…`) | 4,000 | 0 mismatches |
| Boundary guard with a +1e-13 perturbation injected into the fast score | 3,000 | 0 mismatches after the guard |
| Whole API response, flag off vs on, in process (`test_api_responses_are_identical_…`) | Omar scenario + 300 random payloads | identical except `latency_ms`, `notification_id`, `transaction_id` (volatile by design) |
| Whole API response, two real uvicorn servers (benchmark) | 600 sequential | **0 mismatches**, 0 errors on either path |

Tolerance: decisions, reasons, displayed risk (4 decimals) and every response field must be equal. Only the anomaly sub-score may differ, by at most 3.3e-16. The boundary guard ensures that difference cannot reach any output.

## Contract and security

- `/health` returns exactly `{"status","tracked_users","model_loaded"}`; unchanged and tested.
- `/score` request and response schemas (`app/schemas.py`, pinned) are unchanged.
- `/analyst/inference` needs the analyst key. It returns 401 with no key and with the gateway key (tested). It is `no-store` and returns no transaction data.
- Authorization, payment enforcement, rate limits, idempotency and the ordering guard are untouched. The scorer is called at the same point, with the same inputs.
- The shadow-mode guards (`tests/test_shadow.py`, `tests/test_phase8_infra.py`) still pass.

## Failure injection

| Injection | Expected | Observed (test) |
|---|---|---|
| NaN feature | same `ValueError` as reference | pass (`test_failure_semantics_match_the_reference`) |
| Array evaluator raises | reference evaluator used, `fast_failures` += 1, same result | pass |
| `FastScorer` constructor raises at start-up | `model_ready=False`, `/score` 503 | pass (`test_fast_path_start_failure_fails_closed`) |

## Concurrency

- **In process:** 80 concurrent requests on the fast path (distinct users, 8 threads): all 200, and the scorer counted exactly 80. Value parity is covered by the sequential tests above.
- **Real servers:** 600 requests across 8 threads per path. Non-200 responses were 35 (reference) and 28 (fast), every one `409 Transaction timestamp predates the latest attempt for this user`.

The load generator sends 25 users' payments concurrently, so some arrive after a later timestamp for the same user. The gateway then applies its existing ordering guard. This is expected behaviour, not an error. There were no 5xx responses and no other error types.
