# Project audit (Phase 14, 2026-11-21)

## Baseline verified at session start

| Item | Value |
| --- | --- |
| Git | No repository (`git status` fails), so changes are tracked by SHA-256 snapshot: 2,312 files in `models/research/phase14-20261121/baseline-hashes.json` |
| Node tests | **40/40** passed |
| Python tests (serving bundle) | **233/233** passed |
| Decision-system identities | Match the registry: production `dsi-da96871511b9fd3a` (manifest `3c63142a5991`); Node policy 2, rollback policy 1 and the Phase 11 shadow as listed in HANDOFF |
| Hardware | i7-12700H, 15.6 GB RAM, **RTX 4050 Laptop 6 GB** (not an RTX 5060), CUDA usable by XGBoost |
| Software | Python 3.11.9, xgboost 2.1.4, scikit-learn 1.6.1, Node 24.12.0. LightGBM, CatBoost, PyTorch and ONNX Runtime are **not** installed in the project environment. |

## Execution map

```text
Browser ──► web/server.js (Node, :8501) ──► web/ledger.js ──► risk.js (frozen trees) ─► policy.js (wallet-policy-2) ─► SQLite ledger
                                                  └─► challenger.js (Phase 11 shadow, opt-in, never enforced)
HTTP client ─► app/main.py (FastAPI, :8000) ─► src/features.py ─► src/risk_engine.py (models/ via hash-checked loader) ─► SQLite
                     └─► app/shadow_transport.py ─► src/phase10/service.py (isolated shadow, Docker profile, opt-in)
Research: src/phase4_study.py, src/phase5..13 (one-shot, frozen locks) → models/research/<phase>/
New:      src/fraud_detection (adapters, registry, inference) → configs/model-registry.json; src/phase14 tools
```

## Findings

| # | Severity | Finding | Action |
| --- | --- | --- | --- |
| 1 | High (product) | No public pretrained model can score wallet transfers. Every candidate is tied to the schema of its training dataset. | Recorded (MODEL-COMPATIBILITY-MATRIX.md). Production kept. |
| 2 | Medium (performance) | The FastAPI reference path spends 8.5 of 9.5 ms per transaction in scikit-learn IsolationForest call overhead. | Exact fast path added (0.42 ms). The serving switch is left for approval. |
| 3 | Medium (correctness, found and fixed) | My first vectorized path calibrated float32 margins and moved 1 of 400 risks in the 4th decimal. | Fixed by casting to float64 to match the reference. A test now checks 400 rows; 10,000 were checked manually: 0 mismatches. |
| 4 | Low (hygiene) | `dashboard/` held only bytecode of a removed Streamlit app; a launch entry pointed at it. | Removed and fixed (PROJECT-CLEANUP-REPORT.md). |
| 5 | Low (docs) | Historical reports link to `dashboard/app.py`, which is gone. | Kept as historical audit evidence; listed for review. |
| 6 | Info | The Python/Node scoring duplication is necessary (no Python in the wallet) and parity-tested. | No change. |
| 7 | Info | Unsafe serialization: production joblib is loaded only after a hash check of trusted local files. External pickle (ApexFi) was not loaded. SENTINEL is JSON only. | No change needed. |
| 8 | Info | Hash-pinned modules make in-place restructuring unsafe. | Wrapped behind new interfaces instead (ARCHITECTURE-IMPROVEMENTS.md). |
| 9 | Info | No Git repository, so there is no branch or diff history. | T-006 still needs your decision. |

**Searched for and not found:**

- leakage in the new benchmark: the protocol came first, training data is only SENTINEL's train rows, and calibration and threshold use validation only;
- failures that could approve a payment, in the new code: `InferenceService` always raises.

Earlier phases' leakage findings are in their own reports.
