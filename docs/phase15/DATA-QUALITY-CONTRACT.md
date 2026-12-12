# Data quality contract (Phase 15)

The machine-readable form is `src/fraud_detection/data/contract.json` (`wallet-extract-v3`). It builds on Phase 9 v2 and the Phase 11 minimized extract. It is enforced by `src/fraud_detection/data/ingest.py`, with tests in `tests/test_phase15_data.py`.

## Rules

1. Identifiers are opaque HMAC pseudonyms (16–64 hex). Names, phones, emails, addresses and raw IPs are rejected.
2. Every timestamp carries a timezone. Every decision-time field carries the time it became observable.
3. A value is usable for a payment only if it was observed before that payment's `event_time`.
4. Labels never become features. Unreported outcomes are UNKNOWN, never legitimate.
5. Money is integer minor units. Non-USD amounts need a point-in-time FX quote.
6. Missing stays missing (null). No default that looks like an observation may be filled in.

## Row-level quarantine

A failing row is moved to `quarantine.json` as `{row_sha256, reason}`, and the rest of the extract proceeds. Provenance, authentication-event and coverage errors still reject the whole extract, because they affect every row.

| Reason code | Cause |
|---|---|
| `identifier_not_pseudonymous` | ID is not opaque hex |
| `unexpected_field` | field outside the minimized schema |
| `duplicate_reference` | payment ID repeated |
| `invalid_money` | non-integer, non-positive or malformed minor units |
| `invalid_or_future_fx` | missing FX for non-USD, or quote observed after the event |
| `timestamp_without_timezone` | naive timestamp |
| `observation_before_event` | `observed_at` < `event_time` |
| `outcome_without_known_at`, `outcome_before_event` | outcome timing impossible or missing |
| `future_or_unobserved_entity_time` | entity time (recipient, session) observed after the payment, or no observation time |
| `unsupported_payment_type`, `invalid_v2_field`, `invalid_session_flag`, `invalid_cohort`, `invalid_currency` | value outside the contract |
| `missing_field_<name>` | required field absent |

## Quality report (`quality.json`, aggregates only)

- completeness of each optional signal;
- observation delay p50/p95/p99, and the share delayed by more than 5 s;
- share of wallets with authentication-log coverage;
- currency mix and monthly volume;
- point-in-time label states and `labelled_share`, with unknown, pending and immature outcomes kept separate.

## Drift (`drift.json`, needs `--reference`)

- **Population stability index** against the reference extract for log amount, balance share, recipient age and hour of day: below 0.1 is `stable`, 0.1–0.25 is `watch`, 0.25 or more is `investigate`.
- **Missingness:** a change of 10 points or more in a field's missing rate is `investigate`.
- **Small samples:** fewer than 20 rows gives no verdict (`null`) rather than a misleading one.

These are label-free monitoring signals, not performance measures.

## Provenance and access (`manifest.json`)

The manifest records:

- the input SHA-256 and size;
- the provenance kind and authorization reference;
- the operator;
- `ingested_at`, `retain_until` (default 395 days) and `as_of`;
- row counts and quarantine reason counts.

**Evidence status** is `CONTRACT_TEST_ONLY` for synthetic fixtures and `AUTHORIZED_DATA_UNVALIDATED` for real extracts until a reviewed evaluation exists.

**Access:** extracts live under `data/private/`, which Git ignores and `repo_check` forbids. Outputs are written to a new directory with exclusive-create files. No step writes to a database or a network destination.

## Chronological partitioning

This is unchanged from Phase 11 (`build_cases`):

- **Train:** events before cutoff minus 60 days, with labels known by the cutoff.
- **Embargo:** the 60 days before the cutoff, excluded.
- **Test:** events from the cutoff onward, with labels known by `as_of`.
- **Eligibility:** only mature, confirmed labels count.
