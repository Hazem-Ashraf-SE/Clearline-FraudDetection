# Advanced development plan

The starting point is a single-host FastAPI and SQLite gateway with a Streamlit customer and analyst workspace. Model ordering, the bundled weights, the authorized debit path, and the original Omar script are the regression reference. Baseline on Windows Python 3.11 was **31 passed in 9.18 seconds**.

| Request | Initial status | Implementation priority |
| --- | --- | --- |
| A1 Wallet overview | Partially implemented | 1. Add ledger totals with an opening-credit basis and pending funds policy. |
| A2 Interactive payments | Missing | 1. Reuse the authorization transaction with an owner token and a recorded verified session. |
| A3 Transaction details | Partially implemented | 1. Persist beneficiary context and expose customer-safe decisions and linked alerts. |
| A4 Security center | Partially implemented | 1. Organize activity, recognized devices, freezes, revocations, and next steps. |
| A5 Responsive customer flow | Requires refactoring | 1. Surface urgent alerts before stacked cards and use compact payment details. |
| B1 Executive overview | Partially implemented | 2. Derive workflow statistics and trends from SQLite. |
| B2 Transaction feed | Partially implemented | 2. Add bounded server-side filters, search, and pagination. |
| B3 Detailed investigation | Partially implemented | 2. Combine evidence, customer response, masked context, and audit history. |
| B4 Investigation lifecycle | Requires refactoring | 2. Migrate the status constraint while preserving cases and audit records. |
| B5 Visual analytics | Partially implemented | 2. Add risk, amount, feature, and investigation distributions. |
| C1 Scripted scenarios | Partially implemented | 3. Preserve Omar and add explicit synthetic presets that call the gateway. |
| C2 Manual synthetic builder | Missing | 3. Keep identity attestations behind gateway authorization. |
| C3 Simulation results and timeline | Partially implemented | 3. Display actual API results and persisted outcomes. |
| C4 Replay, comparison, and reset | Missing | 3. Use independent wallet references. Clear lab workspace state with confirmation and retain the immutable simulation ledger. |
| D1 Explicit model comparison | Partially implemented | 3. Load trusted local candidates on demand in the read-only lab. |
| D2 Explainability dashboard | Partially implemented | 3. Separate the three risk inputs, signed TreeSHAP, and policy reasons. |
| D3 Read-only what-if analysis | Missing | 3. Construct isolated history, recompute features, and skip the wallet writer. |
| D4 Held-out metrics and calibration | Partially implemented | 3. Derive policy precision, recall, F1, confusion matrix, and error rates from recorded evaluation data. |
| E Behavior analysis | Partially implemented | 4. Retain validated model features and add causal session and recent-decision evidence without changing the reference predictor. |
| F Financial, security, and failure guarantees | Already implemented | 4. Extend regression coverage to new entry points and measure local performance. |
| G Product design and navigation | Requires refactoring | 1–3. Use a shared Streamlit theme, clear task-based navigation, and responsive layouts. |
| H Guided Omar and one-click mode | Partially implemented | 5. Add a staged flow using the existing script's inputs and HTTP endpoints. |
| I Automated testing and measured performance | Partially implemented | 4–5. Verify browser interactions, Docker, regression configurations, and bounded local load. |
| J Delivery documentation | Partially implemented | 5. Update diagrams, API, model and simulation guidance, tests, demo, and limitations. |

The current database and synchronous authorization suit a bounded local demonstration. A broker or framework replacement would add work without addressing the missing product workflows. Schema changes will be additive apart from the investigation constraint migration. The previous compatibility tests and exact $1,900/$1,897 Omar sequence remain acceptance gates.
