"""Remediation: the gateway write gate (FIFO admission for SQLite write transactions)."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import threading
import time

import pytest

from app.storage import GatewayStore, WriteGate


def test_writers_are_admitted_in_arrival_order():
    gate, order, started = WriteGate(), [], []
    first = threading.Event()

    def holder():
        with gate.admit(5):
            first.set()
            time.sleep(.3)
            order.append("holder")

    def waiter(k):
        started.append(k)
        with gate.admit(5):
            order.append(k)

    t0 = threading.Thread(target=holder)
    t0.start()
    first.wait()
    threads = []
    for k in range(8):
        t = threading.Thread(target=waiter, args=(k,))
        t.start()
        threads.append(t)
        time.sleep(.02)                  # arrive one after another while the holder still writes
    for t in [t0, *threads]:
        t.join()
    assert order == ["holder", *started]


def test_a_waiter_that_times_out_fails_like_a_locked_database_and_does_not_block_others():
    gate = WriteGate()
    release = threading.Event()

    def holder():
        with gate.admit(5):
            release.wait()

    t = threading.Thread(target=holder)
    t.start()
    time.sleep(.05)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        with gate.admit(.1):
            pass
    release.set()
    t.join()
    with gate.admit(.5):                 # the abandoned ticket left no residue
        pass


def test_32_concurrent_writers_all_commit_without_busy_errors(tmp_path):
    store = GatewayStore(tmp_path / "gateway.db")
    with store.connect(write=True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS gate_probe (k INTEGER PRIMARY KEY, n INTEGER)")
        db.execute("INSERT INTO gate_probe VALUES (1, 0)")

    def write(_):
        with store.connect(write=True, timeout=10) as db:
            n = db.execute("SELECT n FROM gate_probe WHERE k = 1").fetchone()[0]
            time.sleep(.01)              # a scoring-length transaction holding the write lock
            db.execute("UPDATE gate_probe SET n = ? WHERE k = 1", (n + 1,))
        return True

    with ThreadPoolExecutor(32) as pool:
        results = list(pool.map(write, range(320)))
    with store.connect() as db:
        assert db.execute("SELECT n FROM gate_probe").fetchone()[0] == 320       # no lost update
    assert all(results)


def test_the_gate_can_be_disabled_for_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_DB_WRITE_GATE", "0")
    assert GatewayStore(tmp_path / "off.db").write_gate is None
    monkeypatch.delenv("FRAUD_DB_WRITE_GATE")
    assert isinstance(GatewayStore(tmp_path / "on.db").write_gate, WriteGate)
