# Phase 15 final report: production inference optimization, wallet data readiness and engineering hardening

**Date:** 2026-11-21. **Agent:** Claude Code. **Task:** T-024. **Decision:** D-029.

## Outcome

| Objective | Result |
|---|---|
| Fast inference in FastAPI behind a flag | Done. `FRAUD_FAST_INFERENCE=1`; **default off; not activated anywhere.** |
| Preserve model, policies, W1, financial behaviour and rollback | Preserved. 65 pinned files and the production bundle are byte-identical to the start-of-phase baseline. Decisions are identical on both paths. |
| Readiness for genuine wallet data | Ingestion, quarantine, manifest, quality and drift layer, plus contract v3. **No real data was used**; synthetic fixtures were used for contract tests only. |
| Git and CI readiness | Local `git init` (no commit, no remote). Hardened `.gitignore`. A repository gate wired into CI. |
| No new ML experiments | None were run. No training, tuning, threshold or policy change. |

## Stage 1: baseline (start of session)

- **Identity:** model `3c63142a5991`; production DSI `dsi-da96871511b9fd3a`; Node policies and the Phase 11 shadow unchanged; W1 active.
- **Tests:** Node 40/40; Python 242 passed; Phase 13 `FROZEN_INPUTS_OK`.
- **Hash snapshot:** 2,335 files (`models/research/phase15-20261121/baseline-hashes.json`, `baseline-tests.txt`).

## Stage 2: fast inference

See `FAST-INFERENCE-INTEGRATION.md`, `API-PARITY-AND-SECURITY.md` and `PERFORMANCE-COMPARISON.md`.

**Parity:**

- Scorer: 0 mismatches in 20,000 rows, in two runs, with 1 boundary recheck.
- Real-server API: 0 mismatches in 600 responses.
- In-process API (Omar plus 300 payloads): identical apart from volatile IDs and latency.
- The parity tests also pass under the `ci-candidate` and Phase 3 bundles.

**Phase 14 claim, checked independently (`src/phase15/claim_check.py`, 10,000 rows):**

- Reference: 10.18 ms; `predict_fast`: 0.437 ms (claimed 9.5 → 0.42 ms).
- 0 decision mismatches.
- The API's `FastScorer` measured 0.430 ms with 0 result mismatches.

**Latency (local laptop):**

- Scorer p50: 9.4 → 0.6 ms in the alternating benchmark, or 0.43 ms in separate loops.
- API `/score` p50: 17–19 → 8–11 ms.
- Concurrent throughput: 46–51 → 80–88 req/s.
- No 5xx responses. The only non-200 responses are the existing 409 ordering guard, triggered by deliberately out-of-order concurrent load.

**Failure handling:**

- Failures never approve.
- A runtime evaluator error uses the identical sklearn control (counted).
- A start-up error fails closed (503).
- Non-finite input raises the same error as the reference.

**Observability:** the analyst-only `GET /analyst/inference` returns counters and latency, with no transaction data.

## Stage 3: wallet data

See `WALLET-DATA-READINESS.md` and `DATA-QUALITY-CONTRACT.md`.

- **Module:** `src/fraud_detection/data/` (`ingest.py`, `quality.py`, `contract.json`).
- **Reuse:** the Phase 9 and Phase 11 contracts, unchanged.
- **Validation:** row-level, with reason codes. Quarantine stores only hashes.
- **Manifest:** provenance, authorization reference, retention, operator and counts.
- **Reports:**
  - quality: completeness, observation delay, auth coverage, currency, volume, point-in-time label states;
  - drift: PSI and missingness.
- **Rules:** no signal is fabricated; unreported outcomes stay unknown. The CLI refuses real data without an authorization reference and never overwrites earlier output.

## Stage 4: version control and CI

See `VERSION-CONTROL-AND-CI.md`.

- **Git:** local repository on `main`, nothing committed, no remote, nothing pushed.
- **Tracked set:** 289 files would be tracked (they include this phase's new files), all under 5 MB. Databases, backups, external data, research evidence, keys and env files are ignored.
- **Repository gate:** `python -m src.phase15.repo_check` checks:
  - secrets;
  - forbidden paths;
  - file size;
  - model identity through the hash-checked loader;
  - a single production registry entry;
  - the 65-file protected lock;
  - that the fast flag is not enabled.
- **CI:** the gate runs before pytest. The workflow is valid YAML but has not run on GitHub, because there is no remote.

## Stage 5: validation (executed in this session)

| Check | Result |
|---|---|
| Python, full suite, serving bundle | 281 passed (242 earlier + 39 new) |
| Python, full suite, `models/ci-candidate` | 281 passed (final run) |
| Python, full suite, `phase3-frozen/candidate` | 281 passed (final run) |
| Node wallet suite | 40/40 passed |
| Vite build | passed |
| Phase 13 `verify` | `FROZEN_INPUTS_OK` |
| Repository gate | 0 problems |
| Hash diff vs baseline (`hash-diff.json`) | 0 removed. 9 changed, all intended: `.dockerignore`, CI, `.gitignore`, AGENTS, `app/main.py`, DECISIONS, TASKS, `tests/conftest.py`, `tests/test_phase14.py`. No pinned file or bundle changed. |

**Failure found and fixed during validation.** On the first full run, `test_api_responses_are_identical_with_the_flag_on_and_off` failed under the `ci-candidate` and Phase 3 bundles (280/281 each). The test hardcoded the production model version and read the bundle from a fixed path. It now resolves the bundle exactly as the app does, and it checks the Omar BLOCK only for the production bundle. The serving code was not changed. After the fix the file passed 7/7 under each bundle; the full-suite re-run is recorded below.

### Final full-suite run

After the fix:

- 281 passed under each of the serving, `ci-candidate` and Phase 3 bundles (79 library or fixture warnings each);
- repository gate: 0 problems.

Node 40/40, the build and Phase 13 `verify` passed in the same session, before the test-only fix. That fix touched no Node or frontend file.

## Not done, and why

- **The flag is not enabled in any environment.** Activation needs explicit approval (`ROLLBACK-PLAN.md`).
- **No first Git commit and no remote.** Both need the owner's permission (T-006).
- **No real wallet data.** It needs an authorization (T-012 / T-013). The quality and drift numbers in tests come from invented rows and are not evidence of model effectiveness.
- **No production restart, deployment, model promotion or live-decision change.**

## Exact local commands

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_phase15.py tests/test_phase15_data.py tests/test_phase15_repo.py
.\.venv\Scripts\python.exe -m src.phase15.repo_check
.\.venv\Scripts\python.exe -m src.phase15.claim_check --out models/research/phase15-20261121/phase14-claim-check-<run>.json
.\.venv\Scripts\python.exe -m src.phase15.benchmark --out models/research/phase15-20261121/benchmark-<run>.json
.\.venv\Scripts\python.exe -m src.fraud_detection.data.ingest --input tests/fixtures/wallet-extract-synthetic.json --out-dir $env:TEMP\ingest-demo --as-of 2026-06-01T00:00:00Z
.\.venv\Scripts\python.exe -m src.phase14.inventory compare --before models/research/phase15-20261121/baseline-hashes.json --out models/research/phase15-20261121/hash-diff-<run>.json
npm test; npm run build
```
