# Wallet data readiness (Phase 15)

**Status: the pipeline is ready, but no real data has been used.** No real wallet or processor data was connected, requested or used. Every number produced in this phase comes from invented fixtures that test the pipeline's rules. These numbers are not evidence of model effectiveness.

## Architecture

```
authorized extract (JSON, read-only role, pseudonymous IDs)       data/private/  (git-ignored)
        │
        ▼
src.fraud_detection.data.ingest      ← reuses Phase 11 validate_extract row by row
   ├─ provenance gate: synthetic_fixture | authorized_real (+ authorization reference)
   ├─ row-level validation → valid rows | quarantine (reason code + row SHA-256, no values)
   ├─ quality report (src.fraud_detection.data.quality, aggregates only)
   ├─ drift vs a reference extract (PSI + missingness)
   └─ manifest (input SHA-256, provenance, operator, ingested_at, retain_until, counts)
        │   new output directory per run, files created exclusively (no overwrite)
        ▼
src.phase11.real_validation.build_cases / evaluate_rows   (existing: chronological split,
        60-day embargo, label maturity, causal history, shadow scoring only)
```

The existing Phase 9 contract (`src/phase9/data_contract.py`) and Phase 11 adapter (`src/phase11/real_validation.py`) are reused unchanged. The new layer adds what they lacked:

- quarantine instead of all-or-nothing rejection;
- a provenance and retention manifest;
- quality and drift reports;
- a machine-readable contract (`src/fraud_detection/data/contract.json`).

## Signal readiness

| Signal | Needed at decision time | Contract handling |
|---|---|---|
| Amount, currency, balance before payment | yes (critical) | integer minor units; non-USD needs an FX quote observed before the event |
| Wallet history (velocity, typical amount) | yes | built causally by `build_cases` from earlier rows only |
| Recipient history and recipient creation time | yes (critical) | `recipient_created_at` + `recipient_observed_at`; if missing, treated as young (conservative), never as established |
| Device and session | important | `device_id`, `session_started_at` / `session_observed_at`, `session_verified`; missing stays null |
| Authentication events | important | only inside declared `auth_coverage` intervals; outside them telemetry is UNKNOWN |
| Delayed signals | n/a | each field carries its observation time; a value observed after `event_time` is not used for that payment |
| Outcomes | label only | each has `known_at`; states: confirmed_fraud, confirmed_legitimate, pending_investigation, unresolved, insufficiently_mature |

**No signal is fabricated.** Missing values stay missing; `test_missing_signals_stay_missing` checks that no field is added. **Unreported fraud is never treated as legitimate.** A payment without a confirmed outcome is `unresolved` or `insufficiently_mature` and is excluded from performance. On the fixture, 3 of 4 rows are unlabelled, so `labelled_share` = 0.25.

## Running it on an authorized extract

```powershell
.\.venv\Scripts\python.exe -m src.fraud_detection.data.ingest --input data/private/<extract>.json --out-dir data/private/ingest-<date> --as-of 2026-11-21T00:00:00Z --reference data/private/<previous>.json
```

The command refuses `authorized_real` input without an authorization reference, and it refuses to reuse an output directory.

## Still blocked (T-012 / T-013)

- A data-sharing authorization from a wallet or processor, with a named reference.
- Pre-decision balance, FX, recipient-creation and session observations, from the processor's own logs.
- Confirmed outcomes old enough to pass the 60-day maturity window. That window is itself an assumption, to be measured from real resolution times.
- Measured fraud prevalence. Until it exists, no threshold or model change may be proposed from wallet data.
