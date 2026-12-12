# Phase13 dataset compatibility

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Verdict

No acquired source supports direct training of the full32-feature wallet challenger. Amount is often authentic but currency and target meaning differ; PCA columns are not recoverable wallet behavior. No cross-dataset transfer or pooled target is scientifically justified. No domain adaptation was trained. Use B (external algorithm comparison); A (direct wallet training) is unavailable; C (transfer/pretraining) remains an unvalidated hypothesis.

| Wallet feature | ULB | Elliptic | BAF | PaySim | AMLworld |
| --- | --- | --- | --- | --- | --- |
| amount | DIRECT_NATIVE_AMOUNT; wallet currency/authorization meaning unvalidated | UNAVAILABLE | UNAVAILABLE | DIRECT_NATIVE_AMOUNT; wallet currency/authorization meaning unvalidated | DIRECT_NATIVE_AMOUNT; wallet currency/authorization meaning unvalidated |
| hour | ASSUMPTION_ONLY; relative/coarse time has no absolute clock anchor | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY; relative/coarse time has no absolute clock anchor | DERIVABLE_TIMESTAMP; timezone/operating-hour assumption |
| is_late_night | ASSUMPTION_ONLY; relative/coarse time has no absolute clock anchor | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY; relative/coarse time has no absolute clock anchor | DERIVABLE_TIMESTAMP; timezone/operating-hour assumption |
| time_since_prev_txn_min | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| txns_last_10min | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| txns_last_1h | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| txns_last_24h | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| user_avg_amount | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| amount_over_user_avg | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| amount_zscore | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| is_new_device | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| is_new_recipient | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| is_recent_recipient | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| log_amount | DERIVABLE_CURRENT_VALUE; native units only | UNAVAILABLE | UNAVAILABLE | DERIVABLE_CURRENT_VALUE; native units only | DERIVABLE_CURRENT_VALUE; native units only |
| balance_share | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | CONTAMINATED/EXCLUDED; publisher fraud-cancellation balance warning | UNAVAILABLE |
| log_balance | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | CONTAMINATED/EXCLUDED; publisher fraud-cancellation balance warning | UNAVAILABLE |
| trusted_payments | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY; observed past activity is not verified trusted history | ASSUMPTION_ONLY; observed past activity is not verified trusted history |
| cold_start | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY; observed past activity is not verified trusted history | ASSUMPTION_ONLY; observed past activity is not verified trusted history |
| max_ratio | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| recipient_mature | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY; observed past activity is not verified trusted history | ASSUMPTION_ONLY; observed past activity is not verified trusted history |
| recipient_prior_payments | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| minutes_since_first_to_recipient | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| recipient_age_days | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| recipient_age_known | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| device_known_days | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| dormancy_days | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY; observed past activity is not verified trusted history | ASSUMPTION_ONLY; observed past activity is not verified trusted history |
| new_recipients_1h | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | ASSUMPTION_ONLY for sub-hour features; hourly origin/recipient history otherwise derivable from full raw stream | DERIVABLE_FULL_OBSERVED_SIMULATOR_HISTORY; label-safe maturation/ordering needed |
| new_recipient_exposure_1h_share | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | CONTAMINATED/EXCLUDED; publisher fraud-cancellation balance warning | UNAVAILABLE |
| auth_telemetry | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| failed_before_session | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| credential_reset_hours | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| session_age_minutes | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |

## Causal and semantic restrictions

Full raw histories can support some observed simulator aggregates in IBM/PaySim; a sampled row stream cannot reconstruct them. Trusted history requires verified pre-decision eligibility rather than retrospective fraud labels. PaySim's coarse step cannot yield ten-minute velocity or session age. Its four balances are excluded under the publisher warning. IBM account IDs are qualified by bank, not incorrectly merged by account string alone. Amounts are never converted using invented FX. BAF device OS is not device identity; application session length is not wallet session age. Elliptic transaction IDs are not customers. No missing age, MFA, ownership, credential reset, balance or device telemetry is manufactured.

Reference serving uses22 features; auth-aware legacy experiments23; Phase11 uses32; Phase12 research38. They are different contracts, not interchangeable model versions. External adapters explicitly reject wrong/reordered schema. `feature-compatibility.json` is the machine-readable32-field audit.
