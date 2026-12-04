"""§721: two tests that failed on CI at random, each traced to a real race.

1. The agents' task store: two threads opening it at once on a fresh file
   failed with "database is locked" (switching to WAL on every connection)
   and could build two stores. `db.use_wal` and a lock in `tasks.store`.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from agents import tasks  # noqa: E402


def _together(n, fn):
    errors, out = [], []
    start = threading.Barrier(n)

    def run():
        start.wait()
        try:
            out.append(fn())
        except Exception as exc:  # noqa: BLE001 - the test reports it
            errors.append(repr(exc))
    threads = [threading.Thread(target=run) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    return errors, out


def test_many_threads_open_a_fresh_task_store_as_one(tmp_path, monkeypatch):
    for trial in range(10):
        monkeypatch.setenv("AGENTS_DB", str(tmp_path / f"agents-{trial}.db"))
        tasks.reset(None)
        errors, made = _together(8, lambda: (tasks.store(), tasks.store().held())[0])
        assert errors == []
        assert len({id(s) for s in made}) == 1
    tasks.reset(None)


def test_use_wal_from_many_fresh_connections_at_once(tmp_path):
    for trial in range(10):
        path = str(tmp_path / f"w-{trial}.db")

        def open_one(path=path):
            conn = sqlite3.connect(path, timeout=10, isolation_level=None)
            db.use_wal(conn)
            conn.execute("CREATE TABLE IF NOT EXISTS t (x)")
            return conn.execute("PRAGMA journal_mode").fetchone()[0]
        errors, modes = _together(8, open_one)
        assert errors == []
        assert set(modes) == {"wal"}


def test_use_wal_leaves_a_connection_that_is_not_sqlite_alone():
    db.use_wal(object())


# 2. The phone sign-up whose account read back as missing on CI. Not
#    reproduced in 60+ local runs; the server now says what each connection
#    saw when it happens, so the next failure names its cause.
def test_a_missing_account_after_signup_is_logged_with_what_each_connection_sees(
        monkeypatch, caplog):
    import accounts as accounts_mod
    import app as appmod
    from fastapi.testclient import TestClient

    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    real = appmod.ACCOUNTS.listener_of
    calls = {"n": 0}

    def flaky(user_id):
        calls["n"] += 1
        # The handler's re-read (the second call) comes back empty, as on CI.
        return accounts_mod.Listener(user_id) if calls["n"] == 2 else real(user_id)
    monkeypatch.setattr(appmod.ACCOUNTS, "listener_of", flaky)
    with TestClient(appmod.app) as c:
        r = c.post("/api/auth/signup",
                   json={"phone": "+1 415 555 0142", "password": "password12"})
    assert r.status_code == 200
    said = [rec.getMessage() for rec in caplog.records
            if "read back as missing" in rec.getMessage()]
    assert said, "the missing account was not logged"
    assert '"this_connection": 1' in said[0] and '"fresh_connection": 1' in said[0]


def test_why_missing_says_what_a_fresh_connection_sees(tmp_path):
    import accounts as accounts_mod

    store = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    _token, user = store.new_session()
    assert store.why_missing(user)["fresh_connection"] == 0
    store.sign_up_phone(user, "+1 415 555 0142", "password12")
    got = store.why_missing(user)
    assert (got["this_connection"], got["fresh_connection"]) == (1, 1)
    # A file's journal mode; the stores in Postgres have none to report.
    assert got.get("journal_mode", "wal") == "wal"
