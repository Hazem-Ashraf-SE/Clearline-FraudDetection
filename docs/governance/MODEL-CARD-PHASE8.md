# Model governance pack: inventory, model card and validation record (Phase 8)

Structured proportionately after PRA SS1/23's five principles and the NIST AI RMF functions (Govern, Map, Measure, Manage). **Neither is binding on this project** (see the research benchmark §2). Automated tests in this repository are developer verification. **They are not independent validation.**

## 1. Model and decision-system inventory

| ID | Component | Role | Status | Owner (to assign) | Identity |
| --- | --- | --- | --- | --- | --- |
| M-PROD | Serving bundle (XGBoost + Isolation Forest + rules, `src/risk_engine.py`) | **Authorizes payments** | Production | Fraud model owner | Manifest version `3c63142a5991`; XGBoost `06175f9b…23ea`, Isolation Forest `d02ca308…36e1` |
| M-P5 | Retrained XGBoost and Isolation Forest (23 features) | Main model of candidates P5–P8 | Research | Fraud data science | Phase 5 bundle `903eb57c4af8`; XGBoost `ae1b09ab…d2d9` |
| M-SPEC6 | Sequence specialist XGBoost (23 + 18 v2 features) | Second-opinion score in guards v2–v4 | Research | Fraud data science | `phase7_specialist.joblib` / `phase8_specialist.joblib` `88cd0d5c…` |
| D-P7 | Guard v3 + M-P5 + M-SPEC6 | Shadow candidate | Shadow (in-process) | Fraud strategy | Manifest `72e3c98d7415`, guard `571bb654…` |
| **D-P8** | **Guard v4 (`guard-4.0`) + M-P5 + M-SPEC6** | **Challenger for the isolated shadow service** | Research / shadow | Fraud strategy | Manifest `72e3c98d7415` (same models); **decision-system ID `d0fd69746b53`**; guard `4feb4f9b…` |
| **D-P9** | Guard `guard-5.0` (4.0 + Phase 7 S8/S8B) + M-P5 + M-SPEC6 | Experimental (fails G1, G3, G5, G6) | Research | Fraud strategy | DSI `dsi-c7803bc360cd4b39` (see `DECISION-SYSTEM-REGISTRY.md`) |
| **D-P10** | Guard `guard-6.0` (5.0 + worst-case missing payee age + R5 micro relationship) + M-P5 + M-SPEC6 | Experimental (fails Phase 10 G2, G3, G6, G11) | Research / four-challenger shadow | Fraud strategy | DSI `dsi-2972bdfbc4363743`; limitations in the Phase 10 report §16 |
| G-PROTO | Relationship graph features (`src/phase8/graph.py`) | Prototype, **not used** | Unvalidated | — | Source file hash in the Phase 8 lock |

**Version identity finding.** The serving-format manifest version (`load_artifacts`) hashes only the six serving files. D-P7 and D-P8 therefore share `72e3c98d7415`, although their decision logic differs. For governance, a decision system must be identified by the decision-system ID: SHA-256 over `artifact_hashes.json`, the guard JSON and the specialist, truncated to 12 hex characters. The shadow service reports the guard version (`guard-4.0`) on every record. Since Phase 9 this 12-character ID is superseded by the full Decision System Identity (`src/phase9/identity.py`); the canonical DSIs are listed in `DECISION-SYSTEM-REGISTRY.md`.

## 2. Model card: D-P8

| Field | Content |
| --- | --- |
| Intended use | Pre-authorization fraud *recommendation* (ALLOW / REVIEW / BLOCK) for the simulated wallet, evaluated **only in shadow**. Not approved to affect payments. |
| Out of scope | AML or sanctions screening; APP-scam or social-engineering detection (no scam reports); card-network enumeration (no network data); any real-customer decision. |
| Inputs | The 23 production contract features plus v4 sequence features derived from fields already in the API (amount, time, channel, device, merchant or recipient ID, `recipient_age_days`). No new personal data. Identifiers are pseudonymised (HMAC) before reaching the shadow service. |
| Training data | M-P5: Phase 3 synthetic development cohort, Handbook (simulated) development customers, TabFormer (synthetic) development customers, Phase 5 simulation. M-SPEC6: the same domains (Phase 6). **No real wallet data.** Provenance and checksums are in the Phase 4–6 reports. |
| Selection | Predeclared gates and friction-aware cost on development data only (`development.json`); two recorded iterations (v1 superseded). |
| Final evidence | One fresh evaluation (`evaluation.json`): new synthetic seed 1300853, TabFormer hash group 5, simulation seed 115249 with 6 unseen types, stress seed 20300303. |
| Known limitations | Slow card testing reviewed, not blocked (6/527 blocked). Known-merchant card testing 204/534, against production's 396. Constant-$1 legitimate arcade purchases falsely blocked 96/446. Established new billers falsely blocked 152/252. Handbook trusted-session 26/206. Probabilities are mis-calibrated under shift. |
| Fairness | No protected attributes exist in the data; disparate impact cannot be assessed (gap). |
| Explainability | `decision.explain()` gives the rules on the actual path, the inputs those rules read, and scores. The customer message is generic and exposes no thresholds. |

## 3. Separation of functions

| Function | What exists | Who must perform it |
| --- | --- | --- |
| Development | `src/phase8/study.py develop` | Model developers |
| Selection | Lexicographic predeclared gates in `development.json`, frozen in `frozen.json` with source hashes | Model developers; the selection rule is documented in advance |
| **Independent validation** | **Not performed.** Readiness: the `develop` and `evaluate` commands are deterministic from the seeds; the locks verify the source hashes; the evidence JSON holds every trial. | A validator **independent of development** must re-run and challenge: data representativeness, gate design, the shared generator between development and final data, and look-alike scenarios |
| Deployment approval | None granted. `governance.promotion_verdict()` maps gate results to the *highest permissible* recommendation only. | Model risk committee or accountable executive |

## 4. Validation readiness checklist

| Item | State |
| --- | --- |
| Reproducible from a clean checkout | Yes, given the external data downloads (Phase 4/5 reports) and the commands in the Phase 8 report §13 |
| Locked inputs and artifacts | `frozen.json` source hashes; bundle manifest; specialist SHA-256 in the guard JSON |
| One-shot final evaluation | `FINAL_EVALUATION_STARTED` marker |
| Development history including failures | `phase8-20261119-dev-v1-superseded/`; every trial in `development.json` |
| Data representativeness | **Fails:** no real wallet data |
| Outcome labels | **Fails:** simulated labels only; label-maturity controls (`governance.label_status`) exist but have no data |
| Conceptual soundness review | Pending (independent) |
| Ongoing monitoring | PSI utility (`governance.psi`), shadow metrics; **thresholds not yet calibrated on live data** |

## 5. Change management, rollback, retirement, incidents

- **Change:** any change to a guard constant, threshold or model means a new research directory, fresh final data and a new decision-system ID. Phase directories are never edited in place (`AGENTS.md`).
- **Rollback:** production never loads candidates. For shadow, unset `FRAUD_SHADOW_URL` or `FRAUD_SHADOW_GUARD_DIR` and restart; serving is unaffected by design (tested).
- **Retirement:** a superseded candidate stays on disk with its evidence, for audit. Its shadow configuration is removed.
- **Incidents:** shadow failures are counted (`failures`, `dropped_*`) and never block payments. A production model incident follows the existing fail-closed path (HTTP 503 on scoring failure). An incident runbook with owners is **missing** (gap).
