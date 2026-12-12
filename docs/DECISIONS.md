# Decision log

Significant technical decisions only. Newest last.

### D-001 · Keep the bundled model serving across research phases (2026-11-19)
- **Problem:** Research candidates beat the serving model on some metrics but regress on others.
- **Decision:** Production stays `models/` version `3c63142a5991`. Candidates live under `models/research/` and are loaded only through `FRAUD_MODEL_DIR` or the lab, for comparison.
- **Reason:** A candidate is promoted only after passing every security and quality gate, with explicit user approval.
- **Consequence:** Every phase has to compare against the same frozen reference.

### D-002 · Freeze-then-evaluate-once research protocol (Phase 3)
- **Problem:** Selecting thresholds or models on final labels inflates results.
- **Decision:** `develop` writes a frozen state plus source hashes. `evaluate` verifies them, writes an exclusive `FINAL_EVALUATION_STARTED` marker, then scores new data once.
- **Consequence:** Earlier phases' final cohorts can no longer serve as untouched tests. Each new phase needs new final data.

### D-003 · External data only from directly accessible, licensed sources (Phase 4)
- **Problem:** The most relevant datasets (IEEE-CIS, PaySim, Sparkov, BAF) need a Kaggle login.
- **Decision:** Use the Fraud Detection Handbook (official GitHub) and ULB (OpenML). Use no mirrors; downloaded pickles go only through an allow-listed unpickler; PCA features are never mapped onto wallet features.
- **Consequence:** No legitimate high-velocity behaviour exists in the available data (tracked as T-005).

### D-004 · Non-regression false-block ceiling for candidate thresholds (Phase 4 v2)
- **Problem:** A cost objective dominated by missed-fraud amounts chose thresholds that raised synthetic false blocks.
- **Decision:** In each validation domain, a candidate's false-block rate may not exceed the lowest rate among the existing bundles.
- **Consequence:** Fewer false blocks, but lower recall and more review holds. This caused the Phase 4 stress regression (addressed in T-004).

### D-005 · Repository-based multi-agent memory (2026-11-19)
- **Problem:** Claude Code, Codex and Antigravity work in separate sessions with no shared history.
- **Decision:** `AGENTS.md` is canonical. `CLAUDE.md` imports it (`@AGENTS.md`). Codex reads it natively. Antigravity loads `AGENTS.md` and `GEMINI.md` as directory rules, so `GEMINI.md` holds no rules. `.gemini/settings.json` adds `AGENTS.md` for Gemini CLI. State lives in `docs/STATE.md`, `HANDOFF.md` and `TASKS.md`.
- **Consequence:** The architecture document stays `docs/architecture.md`, because on Windows `ARCHITECTURE.md` would be the same file.

### D-006 · Sequence-aware decision guard in front of the score threshold (Phase 5)
- **Problem:** Burst fraud was caught only incidentally by model probability. Legitimate bursts were blocked because no data contained them, and the anomaly score saturated.
- **Decision:** Fixed, explainable rules: S1 probe-then-new-payee, S2 new-payee fan-out, and S3/S4 velocity above the wallet's own baseline. R1 relief routes familiar repeats to known targets to REVIEW instead of BLOCK. Missing input falls back to REVIEW. The constants are threat-model choices, never fitted.
- **Consequence:** Burst false blocks fell to about zero, but review load rose and S1/S2 cause collateral on legitimate new-payee payments. Not integrated into serving (T-007).

### D-007 · Contract compatibility is a hard selection gate (Phase 5)
- **Problem:** Adding sequence features to the model (variant D) needs a new feature contract that the app cannot load.
- **Decision:** Candidates must keep the 22/23-feature model contract. Sequence features feed only the guard layer.
- **Consequence:** The better-ranking D variant is reported but not selectable until the serving contract is deliberately versioned.

### D-008 · Corroborated specialist and two-signal takeover rule (Phase 6)
- **Problem:** Phase 5 lost Handbook detection, and S5/S7-style rules created large false-block and review loads.
- **Decision:** A sequence-aware specialist blocks only when corroborated (main risk ≥ .45 or a 72-hour spike); otherwise it reviews. S5 needs two of: new country, unverified session, failed authentication. S7 needs the specialist ≥ .3. S6 applies to transfers only.
- **Consequence:** False blocks fell sharply (TabFormer 2 vs 381 for serving), but Handbook detection is only partly recovered.

### D-009 · Shadow mode before any guarded serving (2026-11-19)
- **Problem:** The guard needs real-traffic evidence before it may affect decisions.
- **Decision:** `app/shadow.py` is off by default, loads only manifest-verified bytes, keeps audit-only records, swallows its own failures, and is skipped when serving is unavailable.
- **Consequence:** Sequence state is in memory only. Promotion still requires explicit user approval and fresh-label validation.

### D-010 · Beneficiary maturity and exposure decide fan-out blocks (Phase 7)
- **Problem:** Legitimate multi-recipient payments (donations) were blocked as fan-out.
- **Decision:** S2 blocks only with a young or unknown-age new payee, 60-minute new-payee exposure ≥ 1× usual, or an unfamiliar context. Otherwise S2R reviews, and no score may block.
- **Consequence:** Donation false blocks fell 61% with no new allowed fraud. Small fan-out to aged mule accounts moves from block to review.

### D-011 · Velocity baselines count only matured bursts (Phase 7)
- **Problem:** An attack's admitted attempts raised the baseline during the attack.
- **Decision:** The baseline counts bursts that ended more than 10 minutes earlier.
- **Consequence:** Velocity-relative rules (S3, S4, S8, S8B) see ongoing bursts; habitual high-frequency customers keep their relief.

### D-012 · Shadow evaluation off the request path, and as a separate replica in production (Phase 7)
- **Problem:** Inline shadow added +16.6 ms p50 and +53 ms p95. A background thread in the same process still competes for the CPU and the interpreter lock.
- **Decision:** In-process shadow uses a bounded single-worker queue (drop-and-count) and single-threaded predictions. Production shadow should run as a separate replica on mirrored traffic.
- **Consequence:** In-process shadow is for development and pilot use only.

### D-013 · Isolated, pseudonymised shadow service replaces in-process shadow for pilots (Phase 8)
- **Problem:** In-process shadow cost +9.5 to +16.6 ms p50 on serving.
- **Decision:** Production copies v1 events (HMAC-pseudonymised identifiers) through a bounded, non-blocking, drop-and-count transport to a separate shadow service with dedupe, event-time ordering, backpressure and identity-free audit records.
- **Consequence:** Measured overhead is about +0.3–0.8 ms p50 and none when the service is down. Events can be lost under load, by design; shadow metrics are therefore approximate.

### D-014 · Decision-system identity is separate from the model manifest (Phase 8)
- **Problem:** The manifest version hashes model files only, so D-P7 and D-P8 share `72e3c98d7415`.
- **Decision:** Identify a decision system by SHA-256 over the manifest, the guard configuration and the specialist (12 hex characters), and report the guard version on every record.
- **Consequence:** Governance records cite both IDs.

### D-015 · Relationship features stay a prototype until real cross-wallet data exists (Phase 8)
- **Problem:** The synthetic data routes legitimate transfers to 8 shared payees, and the simulated recipients are all unique.
- **Decision:** `src/phase8/graph.py` is implemented and tested but excluded from decisions.
- **Consequence:** Mule and network fraud remain undetectable; a real wallet-to-wallet graph is required.

### D-016 · Decision System Identity is the unit of governance (Phase 9)
- **Problem:** The manifest version cannot tell D-P7, D-P8 and D-P9 apart.
- **Decision:** The DSI is SHA-256 over all bundle files, the feature schema, guard and sequence source files, thresholds, constants, components and scoring dependency versions. Every shadow and validation record cites it.
- **Consequence:** The shadow image pins the same scoring libraries as development, so DSIs match across environments (verified in the container).

### D-017 · Selective combination by measured per-type deficit, never blanket union or intersection (Phase 9)
- **Problem:** Phase 7 and Phase 8 have complementary per-type strengths.
- **Decision:** Switchable components that can only upgrade decisions, selected by total per-type block deficit against production, then cost. Disagreement review was tested and added nothing.
- **Consequence:** Slow card testing is restored, but variation-based S8/S8B bring back in-app collateral. Constant-amount look-alikes need new signals.

### D-018 · Shadow deployment must be exercised before any shadow claim (Phase 9)
- **Problem:** The Phase 8 Compose profile had never run, and in fact did not build or start.
- **Decision:** `deploy/validate_shadow_compose.py` builds, runs and fault-injects the real profile, and writes evidence.
- **Consequence:** Two blocking defects were found and fixed. Container auto-restart after a kill is still unproven; production needs an orchestrator.

### D-019 · The serving model's slow card-testing "protection" is a training shortcut, not a target (Phase 10)
- **Problem:** Production blocked 377/521 slow constant-amount tests; the challengers blocked 5/521.
- **Evidence:** Production's supervised score is necessary for every such block. Its training cohort has 716 tiny-repeat CNP rows, all fraud and none legitimate. On controlled twins it blocks fraud and legitimate rows at the same rate (59.2% against 58.7%).
- **Decision:** Do not copy production's blocks or chase its block count. Measure fraud allowed, fraud reviewed and legitimate friction together. Restore blocking only with a discriminating signal (issuer decline codes, authorization outcomes).

### D-020 · Selection eligibility mirrors the final friction gate; missing signals are selection domains (Phase 10)
- **Problem:** Development v1 bought fraud reduction with reviews (legitimate reviews 1,939 → 5,543), and its missing-age options were never exercised.
- **Decision:** Eligibility requires legitimate blocks ≤ the incumbent and legitimate reviews ≤ 1.1 × the incumbent. Every critical-signal policy is selected on a copy of the selection data with that signal withheld.
- **Consequence:** Development v1 was superseded before final data existed. The frozen D-P10 is worst-case missing payee age plus R5.

### D-021 · Shadow recovery: in-process watchdog, init and JSON checkpoint; no orchestrator yet (Phase 10)
- **Problem:** Docker does not restart a container after `docker kill` or `docker stop` (operator stops), nor when it is unhealthy.
- **Decision:**
  - The service runs under `init` with `restart: unless-stopped`.
  - A watchdog revives a dead worker; when the worker is stuck, the service exits with code 70 so the restart policy restarts it.
  - Counters and recent event IDs are checkpointed as JSON, never pickle.
  - Per-wallet state is not persisted, because it is sensitive; affected wallets are counted.
- **Consequence:** Crash, exit and stall recover in about 7 s (real Compose run). Operator stops and crash loops still need an orchestrator.

### D-022 · Standalone JavaScript demo with a separate ledger (2026-11-21)
- **Problem:** The demo needs a wallet-first browser experience and a JavaScript runtime for both the UI and live transfers.
- **Decision:** Serve React and the local wallet API from Node.js. Use Node SQLite for atomic debit, credit, and alert records. Export the trusted reference tree ensembles to checksummed JSON and calculate the same scores and signed TreeSHAP in JavaScript. Changes to frozen research inputs are outside this migration.
- **Consequence:** Python and Docker are unnecessary for starting the interactive demo. The reference APIs, research tools, and their ledger stay available separately. Clearline serves local synthetic wallets and analyst views within each browser workspace. It does not import the historical Python ledger.

### D-023 · Named accounts and protected model evidence (2026-11-21)
- **Problem:** A browser workspace with a shared account picker cannot represent authenticated personal wallets or staff-only operations.
- **Decision:** Use individually authenticated wallet accounts and a reserved administrator created from a masked terminal prompt. Scope wallet reads and payment ownership to the server session. Keep real scoring and SHAP in the live authorization path, with historical model metrics available only to the administrator. Use a rollback savepoint for scenario inputs.
- **Consequence:** Preserves previous stored rows while removing their anonymous entry point. Six explicitly provisioned users need a privately chosen password. Live financial balances are local ledger balances and historical accuracy is based on a synthetic holdout.

### D-022 · Wallet transfer policy on top of the frozen model (T-018, 2026-11-21)
- **Problem:** In the Clearline wallet every sign-in is domestic, but the frozen model learned takeover only from foreign sign-ins. Measured with the app's own scorer:
  - a $5,000 transfer (100 times the usual amount) from a new device to a 2-day-old account scored 0.38, below the 0.455 block line;
  - a first transfer has no baseline, because its amount is its own average.
- **Decision:** `web/policy.js` (`wallet-policy-1`) adds new-recipient controls after the model: W1 new-wallet limit, W2 balance drain, W3 amount spike (blocked with a new device or an account under 7 days old), W4 new-device large transfer, W5 new-recipient fan-out.
  - It only raises decisions and never changes the model score, so the export still matches the Python reference.
  - The limits are design choices that were not fitted to labels, and must be recalibrated on real data.
- **Consequence:** The serving model (`3c63142a5991`) and every pinned Python file are unchanged. Every decision records which policy rules fired.

### D-023 · wallet-policy-2: holds only, matured recipients, authentication telemetry, audited hold resolution (T-019, 2026-11-21)
- **Problem:**
  - v1 hard-blocked legitimate customers through uncalibrated rules (109/400 legitimate device-upgrade payments on synthetic seed 202).
  - A $1 probe made a mule "known".
  - W2 fired on unpayable transfers and W5 on every split bill.
  - The sign-in country was fabricated as EG, and failed sign-ins and password resets were unused.
  - Held payments had no resolution path.
- **Decision:**
  - Wallet-policy rules only HOLD; the model and locked sessions BLOCK.
  - A recipient is trusted only after an approved payment at least 24 hours old.
  - W2 needs a covering positive balance; W5 needs $150 of exposure.
  - W6 uses failed sign-ins before the session; W7 a password reset within 24 hours (activation excluded).
  - An unobserved country is unknown and never "new".
  - Administrators release (with balance and sign-in re-checked in one transaction) or reject holds. Both are one-way and audited, and a customer-reported payment cannot be released.
  - Any failure in scoring or the policy rolls back the payment.
- **Rollback:** `CLEARLINE_POLICY=wallet-policy-1`.
- **Evidence:** `docs/AI-MODEL-PHASE10-SECURITY-RECOVERY-REPORT.md` Part B; `models/research/wallet-audit-20261121/`.
- **Limits remain provisional** until calibrated on real outcomes.

### D-024 · Phase 11 wallet challenger: hold-only shadow, features shared between training and serving (T-020, 2026-11-21)
- **Problem:** The frozen model intercepts about 15% of synthetic wallet fraud. It learned takeover only from foreign sign-ins, depends on burst artifacts, and receives no balance, relationship, authentication or recipient-exposure signals. The rule layer (wallet-policy-2) holds about 31% of legitimate payments.
- **Decision:**
  - An isolated XGBoost challenger on 32 wallet features (`web/features11.js`). The same JavaScript code builds training rows and shadow scores.
  - Trained and selected on separate synthetic seeds (dev v1 and v2 superseded before any final data); evaluated once on 5 final sets, including a shift set and an adversarial aged-mule set.
  - Authority: **hold only**. Blocking stays with the frozen model and locked sessions.
  - Integrated as an **opt-in shadow** (`CLEARLINE_CHALLENGER=shadow`): recorded, never enforced, failure-isolated.
- **Evidence (synthetic):** fraud interception 97.4% against v2's 75.8%; legitimate holds 18.1% against 31.3%; same legitimate blocks; worse on two unseen legitimate typologies and against aged mules. Parity maximum 7e-8.
- **Consequence:**
  - The live policy is unchanged. Removing W1 is recommended (2 unique fraud intercepts against 387 unique legitimate holds), but it is not applied; any change would be wallet-policy-3.
  - Promotion needs real labels, a shadow comparison on real traffic and independent validation.

### D-025 · Phase 11 completion: fixed-model challenge, minimized audit monitor and offline contract adapter (T-020, 2026-11-21)
- **Problem:** Synthetic PR-AUC and final interception do not establish generalization; shadow records lacked complete comparison/outcome monitoring and real-data validation was only a plan.
- **Decision:** Preserve the original one-shot final and every frozen source. Use a new independent generator with a prewritten plan and no tuning; retain exploratory feature occlusion/permutation separately. The 3,500-row challenge yields 62.45% interception, PR-AUC .747, and important unseen-pattern misses. This is developer-authored synthetic evidence, not external validation.
- **Engineering:** Minimized shadow metadata stays in the existing risk audit; current outcomes are joined read-only. Administrator metrics distinguish raw from model-preserving recommendations. Node identities cover runtime, sources, model bytes and selected policy separately from the reference DSI. Legacy identities remain explicitly unknown. W1 alternatives are versioned, opt-in comparisons absent from live policy selection. The offline adapter uses Phase 9 label states, mature confirmed labels, causal history/telemetry/FX and a temporal embargo; unknown outcomes are never negative labels.
- **Gates:** Measurable candidate thresholds in `src/phase11/gates.py` fail closed on missing evidence and never authorize promotion. Real outcomes, independent review, risk approval and operational proof remain mandatory. No dependencies, live financial behavior, frozen artifact or production database were changed.
- **Verdict/rollback:** Ready for supervised controlled shadow only; not pilot/production. Unset shadow/W1 flags and restart the demo/staging process; retain all audit and financial history. See the Phase 11 report section 14 and `models/research/phase11-readiness-20261121/`.

### D-026 · Phase 12 fixed-protocol offline generalization study (T-021, 2026-11-21)
- **Evidence before candidate development:** Frozen Phase 11 training/validation/challenge PR-AUC .9976/.9884/.7471. Challenge calibration ECE .3207; 1,000 conflicting feature vectors require at least 1,000 classification errors in that finite fixture. Seed separation did not establish customer or temporal independence. Label-shuffling controls generalized around prevalence rather than near-perfect accuracy.
- **Decision:** Preserve every Phase 11 source, model and inspected evaluation. New Phase 12 modules only; shared frozen feature extraction is reused. New feature adapter makes partial authentication/device availability explicit, without fabricated verification. Compare regularized logistic baselines and shallow XGBoost, full and age-ablated, using separate customer/recipient groups and strictly ordered train/selection/calibration/final periods.
- **Integrity:** Write protocol/source hashes first; prepare and hash final datasets before selection; development cannot read final labels. Fixed Platt calibration, fixed threshold grid and explicit friction/recall/value eligibility. If no configuration qualifies, freeze a rejected diagnostic nominee rather than call it an improvement. A final is one-shot. Abstentions count as holds in conservative comparisons, so missingness is never free detection or free workload.
- **Authority:** Phase 12 remains offline and is absent from wallet imports and live policy flags. No promotion path, no production or Phase 11 model replacement, no W1 removal, no new dependency. Real data and external validation remain unavailable.
- **Final outcome:** New nominee `dsi-phase12-6c2f692cc286aa00` (full shallow XGBoost, threshold .70) was rejected by predeclared selection constraints and failed both sealed final gain gates. Independent B: raw recall 24.55% / disruption 12.05%; conservative abstention-as-review recall/disruption both 77.44%. No reliable gain, no integration or promotion. Node 40/40 and Python 211/211 in all three bundles; evidence/report preserve the rejection.

### D-027 · Phase 13 canonical external benchmarks and isolated optional dependencies (T-022, 2026-11-21)
- **Evidence:** Current canonical Kaggle public download API returns ZIP/HTTP 200 without authentication for ULB, Elliptic, PaySim and BAF. This supersedes earlier access observations, not publisher license terms. IEEE-CIS competition authorization remains absent. Publisher metadata/license snapshots are preserved; no mirror or credential is used.
- **Scope:** Non-commercial local university research, no raw/adapted data redistribution, no commercial deployment. Elliptic NC-ND and conflicting BAF NC-SA/NC-ND notices are handled within the stricter local-only scope. Study true raw schemas; never invent wallet mappings. ULB was previously inspected and must be marked retrospective; new datasets get separate sealed model-selection holdouts.
- **Dependencies:** LightGBM 4.6.0 and CatBoost 1.2.8 are explicitly requested benchmark comparators. Install pinned wheels from PyPI into the fresh Phase13 research `runtime/` with `--no-deps`; keep the serving venv and requirements unchanged. Existing NumPy/SciPy/sklearn support the other classical, neural and anomaly baselines. No downloaded model code/pickle is executed.
- **Outputs:** The user explicitly requests ten PHASE13 Markdown deliverables; put exactly those in `docs/phase13/` instead of the default single per-phase report. This follows the user's requested filenames without an extra report. All new scoring remains offline; no policy, W1, production or frozen archive change.

- **D-027 execution detail:** CatBoost requires six; pin six 1.17.0 in the same isolated runtime. IBM selected endpoint returns the expected 475,664,283-byte CSV despite download filename; preserve original bytes and failed ZIP log, validate with CSV parsing separately. Chronological early stopping is used for MLP/autoencoder only; boosting uses fixed bounded iteration counts to avoid random holdout leakage.

- **D-027 completed evidence/selection:** All five native-schema studies finished once under protocol-v2 (attempt1 JSON NaN failure preserved with its source snapshot before any final scoring). ULB preselected XGB AP.7048 is retrospective; Elliptic preselected CatBoost AP.6359 versus CV.9798 shows temporal instability. BAF/PaySim/IBM are not real-observed wallet validation. No universal best algorithm, proven anomaly/hybrid capture gain or compatible wallet nominee. Retain governed production/W1 unchanged; all301 fits remain local external research. All476 protected prior files unchanged; Python233 each x3, Node40, build and integrity passed. Public final evidence is inspected; do not reuse it for selection or rerun the final markers. Source/data/model/runtime checks and report hashes in verification.json; broader delivery seal in completion-manifest.json. Future work requires mature authorized wallet data and independent approval, not promotion from external AP.

### D-028 · Pretrained models: none replace production; model access goes through a verified registry (T-023, 2026-11-21)
- **Problem:** The brief asked to replace the frozen model with the strongest pretrained candidate.
- **Evidence:**
  - ApexFi: pickle artifacts and IEEE-CIS inputs.
  - IBM: encoders not shipped; unmaintained; trained on the local TabFormer data.
  - NVIDIA: no weights; needs a GPU with at least 32 GB.
  - SENTINEL: safe JSON, MIT, but ULB PCA inputs.
  - None can score wallet transfers. SENTINEL, re-scored on its own test period, was indistinguishable from a repository-standard retrain (PR-AUC 0.790 against 0.797/0.805; every interval includes 0).
- **Decision:**
  - Keep `3c63142a5991`.
  - Register SENTINEL as `candidate-offline` in `configs/model-registry.json`.
  - Add `src/fraud_detection` (contracts, registry, inference, adapters, exact fast paths) without touching hash-pinned modules or serving.
- **Consequence:**
  - Any future replacement must meet the acceptance criteria in `docs/phase14/MODEL-SELECTION-DECISION.md` on real wallet outcomes.
  - Switching the gateway to the fast path is offered but not applied.

### D-029 · Fast inference behind a default-off flag; data ingestion layer; local Git and a repository gate (T-024, 2026-11-21)
- **Problem:** Phase 15 asked for:
  - the verified fast inference path in FastAPI without changing decisions or controls;
  - readiness for authorized wallet data;
  - Git and CI hardening.
- **Decision:**
  - `FRAUD_FAST_INFERENCE=1` selects `src/fraud_detection/fast_scoring.FastScorer`; unset keeps the reference path.
    - A boundary guard re-scores with sklearn within 1e-9 of the block threshold, the 0.45 floor or a 4th-decimal rounding edge.
    - A runtime evaluator error uses the identical sklearn control (counted).
    - A start-up error fails closed (503).
    - The Phase 14 test that forbade any `fraud_detection` import in `app/` is narrowed to this single import (an intentional contract change).
  - Wallet ingestion lives in `src/fraud_detection/data/`. It reuses the Phase 9/11 contracts unchanged and adds row-level quarantine (hash and reason only), a manifest, quality and drift reports, and `contract.json`. Contract-test fixtures live in `tests/fixtures/`.
  - Local `git init -b main` only: no commit, remote or push without the owner's approval.
  - `src/phase15/repo_check.py` gates secrets, forbidden paths, size, model identity, registry, 65 pinned files (`configs/protected-files.lock.json`) and the default-off flag. It runs in CI before pytest.
- **Consequence:**
  - Decisions are identical on both paths: 0 of 20,000 scorer mismatches and 0 of 600 API mismatches, in two runs. API p50 is about 2× faster and throughput about 1.7× higher (local).
  - Changing a pinned file now needs a deliberate `--write-lock`.
  - Enabling the flag in a live environment needs explicit approval (`docs/phase15/ROLLBACK-PLAN.md`).

### D-030 · Phase 16 simulation drives the real ledger; findings recorded, no control changed (T-025, 2026-11-21)
- **Problem:** Phase 16 asked for realistic wallet simulation, shadow validation, stress testing and data-quality checks, without changing the model, policy, W1 or the fast-inference flag. No written Phase 16 specification exists beyond the user's nine priorities.
- **Decision:**
  - `web/sim16.mjs` drives the **unmodified** `web/ledger.js` through its public functions under a process-local simulated clock, rather than re-implementing decisions. Each seed runs three disposable databases (policy 2 with shadows, policy 2 without, rollback policy 1).
  - Generated labels stay separate from the exported extract (`truth.json`).
  - Evidence directories and files are write-once.
- **Findings, kept as findings (no control changed):**
  - Normal-looking fraud (moderate scams, seasoned mules) passes.
  - The model's amount cliff (about 8× → 15×) declines large legitimate payments.
  - The gateway sheds load with 503 (SQLite lock timeout) at 32 concurrent clients.
  - The W1-selective shadow candidate matched interception with less friction, as simulation evidence only.
- **Consequence:**
  - Any policy, recourse (hold instead of decline), W1 or storage change needs real shadow evidence and approval.
  - The pilot evidence list is in `docs/phase16/PHASE16-FINAL-REPORT.md`.

### D-031 · Phase 17 candidates stay research and shadow only; D1 is the primary shadow candidate (T-026, 2026-11-21)
- **Problem:** Phase 17 asked for materially better fraud intelligence (behavioral, recipient, temporal) without touching production.
- **Evidence:** Simulation only: `web/sim17.mjs` on the real ledger, with development, held-out and stress seeds, a one-shot evaluation and JSON artifacts. What the gains really consist of:
  - Refitting production's own 22 features (B) reaches 0.978 PR-AUC against 0.834, so most of the gain is fitting the simulator.
  - Real, explainable gains:
    - relationship history: large-known false declines 92% → 0%;
    - device age and novelty: seasoned-mule takeovers 0% → 100%.
  - Moderate-scam detection is a generator-parameter artifact.
  - Network and temporal features show no independent value.
  - Every candidate fails cold start: 56–96% of legitimate payments flagged in week 0.
  - The XGBoost models break when a trained-on signal is missing.
  - Friction moves to new merchants.
- **Decision:**
  - No production change.
  - D1 (single-wallet XGBoost) is the primary shadow candidate; C and E-LR are comparators.
  - All shadow use needs a history-maturity gate and real data.
  - No LightGBM or CatBoost (no new dependency).
- **Consequence:**
  - The real-wallet superiority gate stays blocked (T-012/T-013).
  - Any policy alternative (hold instead of decline for established relationships, step-up verification) needs independent review.

### D-032 · Remediation: FIFO write gate in the gateway; G1 gated replaces D1 as the shadow candidate (T-027, 2026-11-21)
- **Problem:** Twelve verified weaknesses from Phases 13-17, including gateway 503s under load and the cold-start and merchant failures.
- **Decision:**
  - `app/storage.py` gets an in-process FIFO `WriteGate` for write transactions.
    - It is on by default and does not change decisions, ordering or idempotency.
    - Rollback: `FRAUD_DB_WRITE_GATE=0`.
    - Measured: 503s 42/7 → 0/0; p99 7.95/6.29 s → 1.18/0.68 s; reference throughput −21%.
  - Research candidates are retrained on a fresh, independently varied simulator (late joiners, merchants), with history-maturity eligibility chosen on development data. Evaluated once.
  - G1 (single-wallet XGBoost, gated) improves recall 0.774 → 0.927 while disruption falls 1.26% → 1.16% (simulation).
  - Phase 17 D1 is withdrawn: 24–29% disruption on the new variants.
  - Alternative policies exist only in the non-enforcing simulator (`src/remediation/policy_sim.py`).
  - Real-data evaluation goes through `src/remediation/real_eval.py`, which synthetic data cannot pass.
- **Consequence:**
  - No production model, policy, W1 or threshold change.
  - Policy alternatives, the fast flag, multi-worker storage, and any real-data use need authorization.
  - Report: `docs/FRAUD-DETECTION-REMEDIATION-REPORT.md`.

### D-033 · Production model replaced by one trained on PaySim + IBM TabFormer (T-029, 2026-11-22)
- **Problem:** The serving model `3c63142a5991` learned the project's own generated data. It scored average precision 0.992 on its synthetic holdout but 0.020 on the PaySim + TabFormer test split (PaySim 0.064, TabFormer 0.0059). There it stopped no PaySim fraud and made 3,314 false blocks (block precision 1.8%). The owner asked to replace the generated training data with PaySim and IBM TabFormer and to remove the overfitting.
- **Decision:**
  - **Features:** `src/realdata/build.py` converts both datasets into the unchanged 22-feature serving contract with the project's own causal `UserStateStore`. Device, IP and location-change features stay neutral because neither dataset records them. PaySim labels are used for TRANSFER and CASH_OUT only, the only kinds with fraud.
  - **Chronological splits:** PaySim steps ≤168 warm-up, ≤480 train, ≤600 validation, rest test. TabFormer 2014 warm-up, 2015–2017 train, 2018 validation, 2019 test.
  - **Anti-overfitting controls:**
    - early stopping on validation;
    - a small depth grid with the simplest model within 0.005 of the best;
    - a refit with exactly the chosen number of trees;
    - Platt calibration on validation;
    - Isolation Forest trained on legitimate training rows only;
    - a score block threshold only if validation block precision reaches 80%. None did, so the threshold is 1.0: no automatic block by score.
  - **Selection:** run 1, depth 6 with 5 trees (`e4ce910fa0f5`), on validation. Run 2 (per-dataset early stopping, depth 4, 14 trees) scored 0.157 against 0.171 and was not chosen. Run 1's test results had been seen before run 2 was trained; `training-report.json` discloses this in `protocol_note`.
  - **Promotion:** through `src/realdata/promote.py`.
    - The old bundle and its wallet export are archived byte for byte in `models/archive/3c63142a5991/`.
    - Registry: production `e4ce910fa0f5` (`dsi-0c37ca6cf9bb7b69`), rollback `3c63142a5991` (`dsi-da96871511b9fd3a`, reproduced exactly from the archive).
    - The protected lock was re-locked deliberately for the new version.
  - **Tests:**
    - version pins read the registry;
    - Phase 11 and 12 reproducibility tests replay the archived export (`tests/archived_inputs.py`);
    - the wallet exercise keeps exact scores per model version;
    - the analyst lab accepts bundles without a single-currency cost, since PaySim units and TabFormer dollars cannot be summed.
- **Evidence:** `models/research/realdata-20261122/` contains the feature tables, the build and training reports, run 2, `selection.json`, and the before and after wallet simulations (seed 1841) with their comparison.
- **Consequence:**
  - **Not overfit, but modest power:** train, validation and test agree (PaySim 0.207 / 0.252 / 0.316; TabFormer 0.086 / 0.089 / 0.084), but ranking power on these datasets is modest. On test, the 0.45 hold line stops 7.9% of fraud while disrupting 0.027% of legitimate payments.
  - **Regression:** without device, IP or session data, or labelled card-testing bursts, the model recognises neither pattern by itself.
    - The API now approves six $1.50 payments in six seconds (risk 0.35; the old model blocked at 0.88).
    - The Omar takeover transfer is blocked by the takeover rule alone (supervised score 0.04, previously 0.999).
    - `test_velocity_burst_escalates` and `test_omar_flow_and_customer_verification` fail until the owner chooses one of: keep the model, add a deterministic velocity rule, retrain with the generated typologies added, or roll back.
  - **Wallet simulation** (seed 1841, simulation only):
    - fraud stopped 78.1% before and after; fraud value lost 2.2% both times;
    - legitimate disruption 1.32% → 1.10%;
    - every stop is now a hold: declines fell from 66 fraud and 11 legitimate payments to none.
  - **Rollback:**
    1. `python -m src.realdata.promote --rollback models/archive/3c63142a5991`
    2. `python -m src.phase15.repo_check --write-lock`, a deliberate re-lock for the restored version
    3. Restart the wallet and the API. Running processes keep the model they loaded at start-up.
