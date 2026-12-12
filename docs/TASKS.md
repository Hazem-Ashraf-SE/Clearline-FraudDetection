# Tasks

Statuses: TODO · IN PROGRESS · BLOCKED · DONE. Keep IDs stable when a task moves between agents.

2026-11-21 read-only model and dataset walkthrough completed. No task was claimed and the T-013 data dependency remains.

2026-11-21 default program file size verified at 4,376,485 bytes, including the serving bundle. No implementation task was claimed.

## Active

### T-029 · Replace the generated training data with PaySim + IBM TabFormer and remove overfitting: IN PROGRESS (training remediation authorized)
- **Objective:** Train the serving XGBoost and Isolation Forest on PaySim and IBM TabFormer with chronological splits and anti-overfitting controls. Promote with rollback and keep the whole system working.
- **Done (2026-11-22, Claude Code):**
  - `src/realdata/` (build, train, promote, wallet_compare).
  - Bundle `e4ce910fa0f5` promoted; `3c63142a5991` archived for rollback.
  - Version-pinned tests read the registry; registry identities recomputed; decision D-033.
- **Open:** two failing API tests record a real regression.
  - A card-testing burst is now approved.
  - The Omar takeover is blocked only by the takeover rule.
  - The owner chooses: keep, add a velocity rule, retrain hybrid, or roll back. Change those two tests only to match that decision; never loosen them otherwise.
- **Dashboard subtask (2026-11-22, Codex):** DONE. Undefined precision displays N/A with an explanation; zero blocks are explicit; block accuracy is compared to the block-nothing baseline; ranking and dataset metrics are separate. Owner explicitly limited this task to the dashboard first.
  - Validation: Node 54/54 (5 new metric tests), Vite build and current/rollback/missing-data component render checks passed. Browser visual verification stopped because the computer-use tool could not determine the active browser URL; no browser input was performed.
  - Production dist rebuilt. Model artifacts, policies, inference files, ledger and server unchanged. Existing detection-regression decision above stays open.
  - Integrity: `repo_check` 356 files, 0 problems; baseline hashes confirm only the 5 intended changed files and 3 new dashboard/helper/test files.
- **Current work (2026-11-22, Codex):** Owner requested diagnosis and complete repair of new-data training. Audit data preparation, selection/evaluation safeguards, promotion checks and regression behavior; preserve production/archive bundles and finished evidence.
- **Agent:** Codex.

### T-013 · Discriminating signals for slow card testing and a real-data four-challenger shadow: TODO (blocked on an authorized data feed)
- **Objective:**
  - Obtain an authorized processor feed with per-attempt authorization outcome, issuer decline code and merchant category code.
  - Make payee age mandatory for transfers.
  - Run the four-challenger shadow (D-P7 to D-P10) on mirrored traffic under an orchestrator.
  - Re-test S11 with decline-rate evidence.
  - Add session-security evidence before trusting R5.
- **Acceptance:** a candidate passes Phase 10 gates G1–G11 on real held-out data, with independent review.
- **Agent:** none.


### T-012 · Authorized real-data dual-shadow pilot and independent validation: TODO (blocked on data, owners, approvals)
- **Objective:**
  - Feed data contract v2 (issuer response code, authorization outcome, MCC, recipient age, device risk) to the dual shadow service on mirrored traffic, under an orchestrator with health-based restart.
  - Collect labels with measured maturity.
  - Separate constant-amount card testing from look-alikes using decline codes and MCC.
  - Fix missing-recipient-age degradation (G5).
  - Commission independent validation and a CBE legal review.
- **Acceptance:** a candidate passes G1–G10 of the Phase 9 report on real held-out data; the independent validation checklist is signed by a non-developer.
- **Agent:** none.

### T-005 · Authorized access to Kaggle-hosted datasets: BLOCKED
- **Objective:** Obtain authorized IEEE-CIS competition access. Public PaySim/BAF support simulated/synthetic algorithm research, not real repeated-payment validation.
- **Blocker (updated Phase13):** IEEE-CIS competition acceptance/authentication remains absent. Canonical public ULB, Elliptic, PaySim, BAF and selected IBM data are now accessible without credentials and were acquired. Never bypass competition/license gates or assume synthetic sources contain real behavior.
- **Agent:** none.

### T-006 · Put the project under Git and run hosted CI: IN PROGRESS (first commit and remote need the user's decision)
- **Objective:** a local repository plus the team remote, so agents can use branches, diffs and `.github/workflows/ci.yml`.
- **Status (2026-11-21, Phase 15):**
  - `git init -b main` done locally. Nothing is staged or committed, and there is no remote.
  - `.gitignore` hardened; `python -m src.phase15.repo_check` passes on the 281 trackable files.
- **Next:** with the user's permission, run `git add -A`, run `git status` to review, then make the first commit. Adding a remote or pushing needs separate approval.
- **Agent:** none.

## Done

- **T-028 · Refresh the full project README:** DONE (2026-11-22, Codex). Agent: none.
  - Expanded README.md with the wallet/reference architecture, PaySim and IBM TabFormer preparation/splits, XGBoost and Isolation Forest roles, current recorded metrics, decisions, explainability, setup, APIs, configuration, security, tests, repository map and limitations.
  - Verified current bundle `e4ce910fa0f5` from registry, hash-checked repository gate and checksum-checked Node export; the prior bundle is archived. No model/source/data changes in this session.
  - Validation: 34 local README links exist; fenced blocks, split counts, per-dataset metrics and feature count checked; Node metadata smoke check passed; `repo_check` checked 353 files with 0 problems. Full regression suites were not rerun for this documentation-only task.

- **T-027 · Fraud-detection remediation of the 12 verified weaknesses:** DONE (2026-11-21, Claude Code). Agent: none.
  - Write gate (503s eliminated in isolated stress).
  - History-maturity eligibility.
  - Independent simulator variants.
  - G1 gated candidate (better recall and disruption on untouched simulated data); D1 withdrawn.
  - Non-enforcing policy simulator; real-data evaluation gate.
  - Report: `docs/FRAUD-DETECTION-REMEDIATION-REPORT.md`; decision D-032.

- **T-026 · Phase 17 fraud intelligence research:** DONE (2026-11-21, Claude Code). Agent: none.
  - New simulator data, point-in-time features, 8 frozen candidates, one-shot evaluation.
  - No production change.
  - D1 offered for shadow use with a history gate.
  - Cold-start and merchant-friction failures documented.
  - Reports in `docs/phase17/`; decision D-031.

- **T-025 · Phase 16 wallet simulation, shadow validation and hardening:** DONE (2026-11-21, Claude Code). Agent: none.
  - `web/sim16.mjs`: 3 seeds × 80 customers on the real ledger.
  - Policy 2 stopped 77% of simulated fraud payments, against 60% for rollback policy 1. Legitimate disruption 0.46–0.91%.
  - Shadow never changed a decision; 0 feature-availability mismatches.
  - Gateway 503s at 32 concurrent clients (SQLite).
  - Reports in `docs/phase16/`; decision D-030. No model, policy, W1 or flag change.

- **T-024 · Phase 15 fast inference, wallet-data readiness and Git/CI hardening:** DONE (2026-11-21, Claude Code). Agent: none.
  - `FRAUD_FAST_INFERENCE` (default off) gives exact decision parity and about 2× faster API p50 locally. Not activated.
  - `src/fraud_detection/data/` ingestion, quarantine, quality and drift reports, and contract v3. Synthetic fixtures only.
  - Local Git (uncommitted), `.gitignore`, repository gate and CI step.
  - Reports in `docs/phase15/`; decision D-029.

- **T-023 · Phase 14 pretrained-model research and modernization:** DONE (2026-11-21, Claude Code). Agent: none.
  - Four named candidates plus a search: none is wallet-compatible.
  - SENTINEL benchmarked one-shot on ULB: no gain.
  - Added a registry, adapters, exact fast paths (about 20× faster single-row scoring) and a hashed cleanup.
  - Python 242/242 under three bundles; Node 40/40.
  - Reports: `docs/phase14/`.

### T-022 · Phase 13 external-data and algorithm reassessment: DONE (locally feasible scope)
- **Agent:** none.
- **Delivered:** Exactly10 requested reports in `docs/phase13/`; canonical public acquisitions and immutable manifests;115-source/10-report forensic inventory; native-schema adapters;5 external studies/90 final metric rows/301 saved fits; supervised8+MLP/anomaly5/OOF stack/fusion; leakage, shift, learning, shuffle, ablation, paired uncertainty, calibration/prevalence/customer/resource diagnostics. D-027.
- **Validation:** Final Python233/233 under serving, ci-candidate and Phase3; Node40/40; build passed;22 Phase13 focused tests; five refits reproducible (max1.26e-14);70 isolated resource probes; all476 protected baseline files unchanged, only4 shared workflow docs changed. `verification.json` passed.
- **Verdict:** No wallet-compatible improvement established; offline external nominees only. No robust strict capture gain at nonincreased FPR across paired95% intervals. Production/W1/frozen phases unchanged.
- **Restrictions / next:** Never rerun finished one-shot studies or alter locked sources/data. All public finals now inspected; ULB already retrospective. Restricted data/weights stay local. T-012/T-013 need an authorized compatible wallet feed/mature labels and independent approvals; IEEE-CIS authorization/Handbook data rights remain blocked.


- **T-021 · Phase 12 generalization recovery and independent validation:** DONE for locally feasible engineering (2026-11-21, Codex). Agent: none. New frozen-model diagnostics, leakage/duplicate/prevalence/calibration controls, explicit-missingness research adapter, new group/temporal data with sealed A/B finals, five baseline candidates, feature ablations/permutation, cluster intervals and offline JSON/native export parity. Nominee `dsi-phase12-6c2f692cc286aa00` rejected in selection and both final gain gates; remains offline. Node 40/40; Python 211/211 under serving, CI and Phase 3; browser/admin/build passed. Prior phases/sources/evidence unchanged. Full report `docs/AI-MODEL-PHASE12-GENERALIZATION-REPORT.md`; future data/approval blockers remain T-013/T-012.

- **T-020 · Phase 11 challenger and completion audit:** DONE for safe engineering (2026-11-21, Claude Code + Codex). Agent: none. Original one-shot evaluation preserved. Independent-generator fixed-model synthetic challenge: 62.45% recall, PR-AUC .747; archived W1 ablation 387 legitimate / 2 fraud reproduced. Added non-enforcing shadow monitor/admin view, W1 comparison candidates, causal real-data adapter and executable non-promoting gates. Node 36/36; Python 203/203 in each of three bundles; focused 25/25; browser/admin checked on disposable DB. Report section 14; evidence `models/research/phase11-readiness-20261121/`. Controlled shadow only; real-feed validation/sign-off stays with T-013/T-012.
- **T-019 · Wallet production-safety audit:** DONE (2026-11-21, Claude Code). Eleven findings with evidence, `wallet-policy-2`, telemetry, hold lifecycle, parity test, scenario suite and payment-security tests. Verdict: READY FOR CONTROLLED SHADOW EVALUATION. Calibration depends on T-013.
- **T-018 · Full review and wallet transfer policy:** DONE (2026-11-21, Claude Code). Found that the frozen model misses domestic new-device and cold-start transfers in the wallet. Added `wallet-policy-1` (D-022) with tests, plus the admin decision-rules card; Node 8/8.
- **T-017 · Administrator command center:** DONE (2026-11-21, Claude Code). Live overview, priority queue, customer profiles with wallet-wide session lock, filters and CSV export, signed SHAP bars, and an audit log of administrator actions; Node tests 4/4.
- **T-016 · Account-based wallets and administrator model dashboard:** DONE (2026-11-21). Roles, authenticated payments, visible live scoring, historical model evaluation, and isolated account-takeover exercise verified. The administrator and six customers were subsequently activated and all seven sign-ins passed. Agent: none.
- **T-015 · React wallet and JavaScript demo gateway:** DONE (2026-11-21). Runs at `127.0.0.1:8501` with its own ledger. Verified real demo-wallet transfers, hold and block decisions, SHAP, customer reports, case updates, repeatable scenario, persistence, and mobile layout. Agent: none.
- **T-014 · Phase 10 security recovery:** DONE (2026-11-19) for everything feasible without real data. `docs/AI-MODEL-PHASE10-SECURITY-RECOVERY-REPORT.md`; status EXPERIMENTAL (D-P10 fails G2, G3, G6, G11); shadow recovery verified in a real Compose run. Follow-up in T-013.
- **T-011 · Phase 9 institutional validation platform:** DONE (2026-11-19) for everything feasible without real data. `docs/AI-MODEL-PHASE9-INSTITUTIONAL-VALIDATION-REPORT.md`; verdict SHADOW-VALIDATION-PENDING; D-P9 is experimental; 1,932/1,932 tests passed. The real-data parts moved to T-012.
- **T-010 · Phase 8 bank-grade architecture:** DONE (2026-11-19) for everything feasible without real data. `docs/AI-MODEL-PHASE8-BANK-GRADE-FRAUD-REPORT.md`; isolated shadow service; D-P8 is experimental; 1,661/1,661 tests passed. The real-data parts moved to T-011.
- **T-009 · Phase 7 readiness:** DONE (2026-11-19). `docs/AI-MODEL-PHASE7-READINESS-REPORT.md`; candidate `72e3c98d7415` is for shadow mode; 1,310/1,310 tests passed.
- **T-007 · Shadow-mode integration:** DONE (2026-11-19). `app/shadow.py`, `FRAUD_SHADOW_GUARD_DIR`; decisions identical (tested).
- **T-008 · Phase 6 refinement:** DONE (2026-11-19). `docs/AI-MODEL-PHASE6-REFINEMENT-REPORT.md`; candidate `ab42fcb1bd97`, recommended for shadow mode.
- **T-004 · Phase 5 refinement:** DONE (2026-11-19). `docs/AI-MODEL-PHASE5-REFINEMENT-REPORT.md`, `models/research/phase5-20261119/`; candidate `903eb57c4af8` is experimental; 552/552 tests passed.
- **T-001 · Phase 3 validation and optimization:** DONE. `docs/AI-MODEL-VALIDATION-AND-OPTIMIZATION-REPORT.md`, `models/research/phase3-frozen/`.
- **T-002 · Phase 4 external datasets and generalization:** DONE. `docs/AI-MODEL-PHASE4-REFINEMENT-REPORT.md`, `models/research/phase4-20261119/`; candidate `8c5ee1a55585` is experimental.
- **T-003 · Multi-agent memory and handoff system:** DONE (2026-11-19). `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.gemini/settings.json`, `docs/{STATE,HANDOFF,TASKS,DECISIONS}.md`, and the repository-map section of `docs/architecture.md`.
