# API reference

Open [Swagger UI](http://127.0.0.1:8000/docs) or use the runtime `/openapi.json`. JSON amounts represent USD with up to two decimal places. UTC is the default for offsets omitted from timestamps. Use opaque session references from the simulated identity gateway. Never send a password, session cookie, or another credential as a device or session reference.

| Method and route | Credential | Result |
| --- | --- | --- |
| `GET /health` | Public | HTTP 200 when models are ready. HTTP 503 while fraud scoring is unavailable |
| `POST /wallets` | Gateway | Enroll a simulated wallet, set opening balance and time zone, and return the owner token once |
| `POST /wallets/{user_id}/logins` | Gateway | Record session metadata and return suspicious-login signals |
| `POST /wallets/{user_id}/auth-failures` | Gateway | Record an idempotent failed authentication event using the caller's `event_id` |
| `POST /score` | Gateway | Evaluate and authorize a transaction, or decline a frozen or revoked session |
| `GET /wallets/{user_id}` | Owner | Balance, time zone, monitoring state, and inbox |
| `GET /wallets/{user_id}/activity` | Owner | Recent transactions, session statuses, and customer-visible security activity |
| `POST /wallets/{user_id}/payments` | Owner | Submit an idempotent simulated payment using a recorded verified session |
| `POST /wallets/{user_id}/notifications/{notification_id}/verify` | Owner | Record `was_this_you` as true or false |
| `GET /events` | Analyst | Recent scores, status, explanation, signed SHAP contributions, and masked context. Supports `user_id` and `limit` |
| `GET /analyst/wallets/{user_id}` | Analyst | Customer behavior summary, masked sessions, and investigation audit log |
| `GET /analyst/investigations` | Analyst | Pending and blocked cases, status, and customer response |
| `GET /analyst/monitor` | Analyst | Filtered persisted statistics, timeline, case outcomes and paginated transactions |
| `GET /analyst/events/{event_id}` | Analyst | Scored evidence, prior suspicious events, login timing and audit timeline |
| `GET /analyst/lab/models` | Analyst | Explicit model availability, version and synthetic evaluation |
| `POST /analyst/lab/what-if` | Analyst | Model scores for one or two synthetic inputs without ledger writes |
| `PUT /analyst/investigations/{event_id}` | Analyst | Set `OPEN`, `INVESTIGATING`, `AWAITING_CUSTOMER`, `CONFIRMED_SUSPICIOUS`, `RESOLVED`, or `FALSE_POSITIVE`, with an audit note |
| `POST /analyst/wallets/{user_id}/sessions/{session_id}/revoke` | Analyst | Revoke the session permanently and record the reason once |

Use `X-API-Key` for gateway calls, `X-Analyst-Key` for analyst calls, and `X-Wallet-Token` for owner calls. Set distinct gateway and analyst credentials in role-separated mode. For backward compatibility, a gateway credential can read `/events` when no analyst key is configured. The keyless demo accepts local peers when both service credentials are absent. `FRAUD_REQUIRE_AUTH=1` requires both service credentials and disables local fallback. Expired keys return the same 401 as invalid keys. Owner endpoints always require the wallet token. [Credential setup](security.md#optional-authenticated-mode).

### Scoring and error handling

Send `user_id`, `amount`, `channel`, `country`, `merchant_id`, and `device_id`. Enrolled wallets require a recorded `session_id` and a stable `transaction_id` before debiting. Timestamp, IP, and recipient fields are optional. Score-only clients can continue to omit a stable reference. For owner payments send reference, session, amount, channel, and beneficiary. The server reads identity context from the session and returns a customer-safe result.

For an enrolled wallet, treat a successful response with `payment_status=APPROVED` as authorization. Other statuses are `HELD`, `DECLINED`, and `INSUFFICIENT_FUNDS`. Case updates leave the payment status unchanged. `notification_id` indicates a durable alert record, which the inbox worker may still be delivering. Session denials are returned without scores. A duplicate request returns the original result, including the balance at that decision. Fetch the wallet for the current balance.

Legacy score-only requests can return `APPROVED` as their simulated decision. A null `wallet_balance` identifies this mode. Only an enrolled wallet has a balance and a debit.

HTTP 401 identifies invalid or missing credentials, 404 a missing record, 409 a conflicting ID or invalid state transition, 413 an oversized body, 422 invalid fields, 429 a rate limit, and 503 a temporarily unavailable model or database. Retry recoverable failures with the same transaction ID and respect `Retry-After` when supplied.

Validation errors include the field location, message, and error type. Submitted values are omitted from the response.

Mutating request bodies are limited to 16 KiB and five seconds of receive time. A body timeout returns HTTP 408. For monitoring use `from_time`, `to_time` (exclusive), `wallet_id`, `search`, `decision`, `risk_level`, `case_status`, `min_amount`, `max_amount`, `page`, and `limit`. Model comparison accepts only the `reference`, `full`, and `ci` aliases.
