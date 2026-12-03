"""§760: a statement the database cannot answer is cancelled.

Nothing stopped one: it held its connection, and the listener who asked,
until it finished. A request somebody sent is cut at
`DATABASE_STATEMENT_SECONDS`; boot and background work get
`DATABASE_BACKGROUND_STATEMENT_SECONDS`. The limit is sent to a connection
only when it changes hands between the two.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakePg:
    closed = False

    def __init__(self):
        self.sent = []

    def execute(self, sql, *args):
        self.sent.append(sql)

    def close(self):
        self.closed = True


@pytest.fixture
def pool(monkeypatch):
    p = db._Pool()
    monkeypatch.setattr(p, "_start_reaper", lambda: None)
    monkeypatch.setattr(p, "release", lambda slot: (
        p._background.discard(slot), p._idle.append(slot)))

    def fake_open():
        slot = db._Slot(FakePg())
        with p._cond:
            p._all.add(slot)
        return slot

    monkeypatch.setattr(p, "_open", fake_open)
    return p


def test_the_defaults_and_the_settings(monkeypatch):
    monkeypatch.delenv("DATABASE_STATEMENT_SECONDS", raising=False)
    monkeypatch.delenv("DATABASE_BACKGROUND_STATEMENT_SECONDS", raising=False)
    assert db.statement_seconds() == 15.0 and db.statement_seconds(True) == 300.0
    monkeypatch.setenv("DATABASE_STATEMENT_SECONDS", "4")
    monkeypatch.setenv("DATABASE_BACKGROUND_STATEMENT_SECONDS", "0")
    assert db.statement_seconds() == 4.0 and db.statement_seconds(True) == 0.0
    monkeypatch.setenv("DATABASE_STATEMENT_SECONDS", "soon")
    assert db.statement_seconds() == 15.0


def test_a_connection_is_told_its_limit_only_when_it_changes_hands(pool):
    token = db.for_request()
    try:
        slot = pool.acquire(None)
        assert slot.pg.sent == ["SET statement_timeout = 15000"]
        pool.release(slot)
        assert pool.acquire(None) is slot and len(slot.pg.sent) == 1
        pool.release(slot)
    finally:
        db.end_request(token)
    # The same connection, now on background work: the longer limit. (The
    # suite marks every test as a request, so background is said outright.)
    token = db._FOR_REQUEST.set(False)
    try:
        again = pool.acquire(None)
    finally:
        db._FOR_REQUEST.reset(token)
    assert again is slot and slot.pg.sent[-1] == "SET statement_timeout = 300000"
    assert len(slot.pg.sent) == 2


def test_health_says_both_limits():
    stats = db._Pool().stats()
    assert stats["statement_seconds"] == db.statement_seconds()
    assert stats["background_statement_seconds"] == db.statement_seconds(True)


def test_the_settings_are_where_they_are_copied():
    with open(os.path.join(ROOT, ".env.example")) as f:
        example = f.read()
    assert "# DATABASE_STATEMENT_SECONDS=15" in example
    assert "# DATABASE_BACKGROUND_STATEMENT_SECONDS=300" in example
    with open(os.path.join(ROOT, "POSTGRES.md")) as f:
        doc = f.read()
    assert "DATABASE_STATEMENT_SECONDS" in doc and "(§760)" in doc


needs_postgres = pytest.mark.skipif(not db.enabled(),
                                    reason="no DATABASE_URL (CI's Postgres job sets one)")


@needs_postgres
def test_a_request_statement_is_really_cancelled(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_STATEMENT_SECONDS", "0.3")
    conn = db.connect(str(tmp_path / "t.db"), isolation_level=None)
    conn.execute("CREATE TABLE IF NOT EXISTS t (n INTEGER)")
    token = db.for_request()
    try:
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="statement timeout"):
            conn.execute("SELECT pg_sleep(5)")
        assert time.monotonic() - started < 3
        # The connection is still good for the next statement.
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
    finally:
        db.end_request(token)
    # Background work on the same pool is not held to a request's limit.
    token = db._FOR_REQUEST.set(False)
    try:
        assert conn.execute("SELECT pg_sleep(0.6)").fetchone() is not None
    finally:
        db._FOR_REQUEST.reset(token)
