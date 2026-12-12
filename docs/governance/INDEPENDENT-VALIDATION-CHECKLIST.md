# Independent validation checklist (Phase 9)

**Status: PENDING.** No reviewer independent of development has performed validation. The evidence tooling below re-derives the facts from disk; running it is **not** independent validation.

```powershell
.\.venv\Scripts\python.exe -m src.phase10.validate --out models/research/phase10-20261119/validation-evidence.json
.\.venv\Scripts\python.exe deploy/validate_shadow_recovery.py --evidence <file>
.\.venv\Scripts\python.exe -m src.phase9.validate --out models/research/phase9-20261119/validation-evidence.json
.\.venv\Scripts\python.exe -m src.phase9.study audit --output <new dir>
.\.venv\Scripts\python.exe deploy/validate_shadow_compose.py --evidence <file>
```

| # | Item | Evidence location | Automated check | Reviewer verdict |
| --- | --- | --- | --- | --- |
| 1 | Dataset provenance (Handbook, ULB/OpenML, TabFormer LFS) | Phase 4/5 reports; `validation-evidence.json` → `datasets` | Fingerprints recomputed | PENDING |
| 2 | Feature lineage (contract + v2–v4 sequence features, causal) | `src/features.py`, `src/phase5–8/sequence.py`; label-blind and prefix tests | Tests | PENDING |
| 3 | Model artifacts | Manifests; `validation-evidence.json` → `bundles` | Manifests verified | PENDING |
| 4 | Guard configuration and DSI | `DECISION-SYSTEM-REGISTRY.md`; `identity.py` | DSI recomputed | PENDING |
| 5 | Training reproducibility | Phase 5/6 `develop` commands with seeds | Not re-run by the tool (long) | PENDING |
| 6 | Leakage prevention | Customer-disjoint, time-aware splits; one-shot markers | Locks and markers verified | PENDING |
| 7 | Calibration | Phase 7 §13, Phase 9 report | — | PENDING |
| 8 | Known limitations | Phase 9 report §11 | — | PENDING |
| 9 | Stress and adversarial testing | Stress suites; simulated final-only scenarios | Tests and evaluation JSON | PENDING |
| 10 | False-positive performance | Per-type tables with Wilson intervals | — | PENDING |
| 11 | Operational failure behaviour | `compose-validation.json`; shadow and infrastructure tests | Compose run | PENDING |
| 12 | Conceptual soundness (rules, gates, cost assumptions) | Guard docstrings; gate definitions | — | PENDING |
| 13 | Data representativeness | **No real wallet data** | — | **Cannot pass until real data exists** |

Questions the reviewer should challenge:

- Phase 10:
  - the controlled-twin argument (one generator, label by parity) that slow card testing cannot be separated from look-alikes with current signals;
  - the R5 relief against F_HABIT_MERCHANT_ABUSE;
  - the friction cost of the worst-case missing-age policy;
  - development v1 superseded before final data.

- Development and final simulations share one generator family; unseen *types* are not unseen *distributions*.
- Selection-rule revisions were made during development (recorded as superseded runs).
- Cost assumptions ($8 per false block, $1.60 per review) are hypothetical.
