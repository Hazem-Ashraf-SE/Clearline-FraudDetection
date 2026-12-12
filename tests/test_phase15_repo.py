"""Phase 15 repository gate: the rules must catch what they claim to catch."""
import json
from pathlib import Path
import shutil

import pytest

from src.phase15 import repo_check

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("path", [".env", "config/.env.production", "data/clearline.db", "data/x.db-wal", "secrets/api.txt",
                                  "data/external/ulb/creditcard.csv", "models/research/phase15-20261121/benchmark.json",
                                  "data/backups/a.db", "data/private/extract.json", "kaggle.json", "deploy/tls.key"])
def test_forbidden_paths_are_caught(path):
    assert repo_check.FORBIDDEN.search(path)


@pytest.mark.parametrize("path", ["models/xgb_model.joblib", "tests/fixtures/wallet-extract-synthetic.json", "data/users.csv",
                                  "src/phase15/repo_check.py", "docs/phase15/ROLLBACK-PLAN.md"])
def test_intended_paths_are_allowed(path):
    assert not repo_check.FORBIDDEN.search(path)


def planted(name):
    samples = {
        "private_key": b"-----BEGIN RSA " + b"PRIVATE KEY-----",   # split so this file is not itself a finding
        "aws_access_key": b"id = AKIA" + b"ABCDEFGHIJKLMNOP",
        "github_token": b"ghp_" + b"a" * 36,
        "anthropic_or_openai_key": b"sk-ant-" + b"b" * 40,
        "assigned_secret": b"api_key = '" + b"Zq8" * 10 + b"'",
    }
    return samples[name]


@pytest.mark.parametrize("name", ["private_key", "aws_access_key", "github_token", "anthropic_or_openai_key", "assigned_secret"])
def test_secret_rules_catch_planted_values(name):
    content = planted(name)
    match = repo_check.SECRET_RULES[name].search(content)
    assert match and not repo_check.FIXTURE_MARKER.search(match.group(0))


def test_fixture_marked_values_are_not_secrets():
    match = repo_check.SECRET_RULES["assigned_secret"].search(b"password: 'replacement-fixture-password'")
    assert match and repo_check.FIXTURE_MARKER.search(match.group(0))


def test_lock_covers_every_pinned_file_and_detects_tampering(tmp_path, monkeypatch):
    locked = json.loads(repo_check.LOCK.read_text(encoding="utf-8"))
    assert locked["production_version"] == repo_check.PRODUCTION_VERSION
    assert set(repo_check.pinned_files()) <= set(locked["files"])
    assert "src/risk_engine.py" in locked["files"] and "models/xgb_model.joblib" in locked["files"]
    assert repo_check.check_lock() == []
    # Tampering, simulated on a copy so no protected file is touched.
    copy = tmp_path / "repo"
    for relative in locked["files"]:
        (copy / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, copy / relative)
    (copy / "configs").mkdir(exist_ok=True)
    shutil.copyfile(repo_check.LOCK, copy / "configs/protected-files.lock.json")
    (copy / "src/risk_engine.py").write_text("# changed\n", encoding="utf-8")
    monkeypatch.setattr(repo_check, "ROOT", copy)
    monkeypatch.setattr(repo_check, "LOCK", copy / "configs/protected-files.lock.json")
    assert ("protected_file_changed", "src/risk_engine.py") in repo_check.check_lock()


def test_model_registry_and_fast_flag_gates_pass_on_this_tree():
    assert repo_check.check_model() == []
    assert repo_check.check_registry() == []
    assert repo_check.check_fast_flag() == []


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="not a Git checkout")
def test_whole_repository_gate_passes():
    result = repo_check.run()
    assert result["problems"] == [], result["problems"]
