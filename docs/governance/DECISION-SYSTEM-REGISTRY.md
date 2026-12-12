# Decision System Registry

A **Decision System Identity (DSI)** is computed by `src/phase9/identity.py`. It hashes every bundle file, the feature schema, the guard implementation and sequence-feature source files, thresholds, calibration, guard constants and components, and the scoring dependency versions. The manifest version identifies the model files only.

Recompute every DSI with `python -m src.phase10.validate --out <file>` (generation 10 uses `src/phase10/identity.py`; older bundles keep their Phase 9 DSIs). Any change to code, configuration, artifact or dependency changes the DSI.

The DSIs below were recomputed on 19 November 2026 with numpy 1.26.4, scikit-learn 1.6.1, xgboost 2.1.4, joblib 1.4.2 and pandas 2.2.3.

| System | DSI | Manifest version | Guard | Status | Authorizes payments |
| --- | --- | --- | --- | --- | --- |
| Production (`models/`) | `dsi-da96871511b9fd3a` | `3c63142a5991` | `risk_engine` (no sequence guard) | **Production** | **Yes** |
| D-P7 (`phase7-20261119/candidate`) | `dsi-b8f0daf9025d99df` | `72e3c98d7415` | guard v3 | Challenger 1 in the dual shadow service | No |
| D-P8 (`phase8-20261119/candidate`) | `dsi-d3624817da1b7ebe` | `72e3c98d7415` | `guard-4.0` | Challenger 2 in the dual shadow service | No |
| D-P9 (`phase9-20261119/candidate`) | `dsi-c7803bc360cd4b39` | `72e3c98d7415` | `guard-5.0` (= 4.0 + Phase 7 S8 + S8B) | Experimental; fails Phase 9 G1, G3, G5, G6 | No |
| D-P10 (`phase10-20261119/candidate`) | `dsi-2972bdfbc4363743` | `72e3c98d7415` | `guard-6.0` (= 5.0 + worst-case missing payee age + R5 micro relationship) | Experimental; fails Phase 10 G2, G3, G6, G11 | No |

D-P7, D-P8, D-P9 and D-P10 share a manifest version, because their models are identical. **Only the DSI distinguishes them.** Shadow and validation records must cite the DSI.

The Phase 10 shadow service (`src/phase10/service.py`, Compose `shadow` profile) runs D-P7, D-P8, D-P9 and D-P10 as challengers. It never affects serving.

**Phase 11 wallet challenger** (not a serving bundle): `phase11-7d3aea78656a`.
- Export: `models/research/phase11-20261121/challenger/challenger-model.json`, checksummed.
- Status: hold-only research shadow. Off by default; `CLEARLINE_CHALLENGER=shadow` records it next to live decisions. Never enforced.
- Evidence: `docs/AI-MODEL-PHASE11-INTELLIGENCE-REPORT.md`.

**Promotion record:** none. No system other than production has been approved for any decision that affects payments.

2026-11-21 Phase 11 completion adds separate **Node wallet** identities (Node 24.12.0). They are not the reference Python DSIs above. `web/shadow-monitor.js` hashes runtime, tree export, scoring/feature and ledger/session sources, authentication source and the selected wallet policy. Challenger identity also hashes its export, scorer, feature extractor and monitoring/candidate sources.

| Node system | Identity | Role |
| --- | --- | --- |
| wallet-policy-2 | `dsi-wallet-b2c18f74b717e350` | Existing live decision behavior |
| wallet-policy-1 | `dsi-wallet-a169563749b7caa9` | Existing rollback policy |
| Phase 11 | `dsi-wallet-challenger-708f3ec07d0bc414` | Off-by-default non-enforcing comparison |

Recompute the Node identities with `/health` on an approved demo/staging instance, or import `productionIdentity`/`identifyProduction` from `web/shadow-monitor.js` and `loadChallenger` from `web/challenger.js` without opening a database. Code/runtime changes change these values. Older records show `legacy_unrecorded`; they are never relabelled with a current identity. W1 disabled/selective versions are comparison candidates only and are not accepted by the live policy allow-list. No promotion was authorized (D-025).

**Phase 12 offline research nominee (2026-11-21, T-021 / D-026):** `dsi-phase12-6c2f692cc286aa00`, with Node validation runtime supplement `dsi-phase12-node-1e725de289157d30` on Node 24.12.0. JSON manifest: `models/research/phase12-20261121/study/candidate/manifest.json`; source/data/protocol locks and one-shot final marker are in `study/`. Status **REJECTED_IN_SELECTION / OFFLINE_RESEARCH_ONLY**; both sealed final gain gates failed. Never imported by wallet/server or accepted by a live policy flag. No promotion authorized. Existing production, policy-2 and Phase11 identities above were recomputed unchanged. See `AI-MODEL-PHASE12-GENERALIZATION-REPORT.md`.
