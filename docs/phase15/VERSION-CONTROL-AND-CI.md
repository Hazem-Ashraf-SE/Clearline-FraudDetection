# Version control and CI (Phase 15)

## Local Git

`git init -b main` was run in the project folder on 2026-11-21. This created `.git/` and nothing else:

- no files are staged or committed;
- no remote is configured (`git remote -v` is empty);
- nothing was pushed or published.

A first commit needs the owner's explicit approval.

The working tree contains 281 files that Git would track. The largest is `models/iso_forest.joblib` (3.3 MB). The production bundle is tracked on purpose so a checkout runs. Everything else of size or sensitivity is ignored.

## `.gitignore` additions (Phase 15)

- `data/backups/`, `data/private/`;
- `*.db`, `*.db-shm`, `*.db-wal`, `*.sqlite`, `*.sqlite3`;
- `*.pem`, `*.key`, `*.p12`, `*.pfx`, `kaggle.json`, `.kaggle/`;
- `.claude/settings.local.json`, `.claude/worktrees/`;
- coverage and linter caches, `*.tmp`, `Thumbs.db`.

These join the earlier rules for:

- `.env*`, `secrets/`, `.venv`, `node_modules`, `dist`;
- `models/research/`, the candidate bundles, `data/external/`, `security-reports/raw/`;
- generated datasets.

Verified with `git check-ignore`: the live wallet database, its backup, external data, research outputs and `.venv` are all ignored.

**Must stay local, never committed:**

- third-party datasets in `data/external/` (licensed);
- research evidence in `models/research/`, including one-shot evaluations;
- wallet databases and backups;
- any future `data/private/` extract.

## Repository gate: `python -m src.phase15.repo_check`

| Check | Fails when |
|---|---|
| Secrets | a private key, AWS, GitHub, Slack, Anthropic or OpenAI key, Kaggle credential, or a long secret assigned to `api_key`, `secret_key`, `password` or `token` appears in any file Git would track. Values marked `fixture`, `test-`, `example`, `placeholder` or `dummy` are allowed. Findings print the path and rule name only. |
| Forbidden paths | a database, env file, key file, external data, research output, private extract or backup is trackable |
| Size | any trackable file exceeds 5 MB |
| Model identity | `models/` does not load through the hash-checked loader as `3c63142a5991` |
| Registry | `configs/model-registry.json` does not have exactly one production entry, for that version |
| Protected files | any of 65 pinned files differs from `configs/protected-files.lock.json`, or a pinned file is not in the lock. The pinned files are the study modules, the locked web inputs, `risk_engine`, `features`, `schemas`, the production bundle and the web serving model. |
| Fast flag | a compose file, Dockerfile, devcontainer or workflow sets `FRAUD_FAST_INFERENCE=1` |

The lock was written once in this session, after the check above found all 65 files byte-identical to the Phase 15 start baseline (`models/research/phase15-20261121/baseline-hashes.json`). `--write-lock` regenerates it. That is a deliberate, reviewed act and is never part of CI.

The gate has its own tests (`tests/test_phase15_repo.py`):

- planted secrets of each kind are detected;
- forbidden and allowed paths are classified correctly;
- tampering with a copy of `src/risk_engine.py` is detected;
- the whole-tree gate passes.

## CI (`.github/workflows/ci.yml`)

Existing steps (kept):

- gitleaks over the tree and history;
- semgrep;
- Node test and build;
- pip-audit;
- pytest on the bundled model;
- synthetic training, then pytest on the new bundle.

Added steps:

- **Repository gate:** `python -m src.phase15.repo_check`, before the test step.
- **Phase 15 tests:** fast-path parity, failure semantics, ingestion contract and repository gate run inside the existing `pytest tests/` step. The flag is default-off, and `tests/conftest.py` clears it between tests.

The workflow is not active, because no remote exists. It was checked as valid YAML; it has not run on GitHub.
