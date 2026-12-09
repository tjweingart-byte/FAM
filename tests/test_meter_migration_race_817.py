"""§817: two processes opening an old metering database at once both saw
`live_usd` missing and both added it; the second failed with "duplicate
column name" while `app` was being imported (Main's CI, PR #457's run,
`pytest -n auto`). A column another opener added first is the goal reached."""
from __future__ import annotations

import sqlite3
import threading

import pytest

import metering


def _old_schema(path):
    """Today's database less the three live columns: a deployment from
    before they were added."""
    metering.MeterStore(path)
    conn = sqlite3.connect(path)
    for column in ("live_calls", "live_cost", "live_usd"):
        conn.execute(f"ALTER TABLE usage DROP COLUMN {column}")
    conn.commit()
    conn.close()


def test_a_column_another_opener_added_is_not_an_error():
    assert metering._already_there(sqlite3.OperationalError("duplicate column name: live_usd"))
    assert metering._already_there(Exception('column "live_usd" of relation "usage" already exists'))
    assert not metering._already_there(sqlite3.OperationalError("database is locked"))


@pytest.mark.sqlite_file  # alters the SQLite file's columns by hand (§243)
def test_many_openers_of_an_old_database_at_once(tmp_path, monkeypatch):
    path = str(tmp_path / "metering.db")
    _old_schema(path)
    errors = []

    def open_one():
        try:
            metering.MeterStore(path)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=open_one) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(usage)")}
    assert {"live_calls", "live_cost", "live_usd"} <= cols


def test_a_stale_view_of_the_columns_still_opens(tmp_path, monkeypatch):
    # The exact interleaving: PRAGMA said the column was missing, yet it is
    # there when the ALTER runs.
    path = str(tmp_path / "metering.db")
    metering.MeterStore(path)
    import db as store_db

    real_connect = store_db.connect

    class Stale:
        def __init__(self, conn):
            object.__setattr__(self, "_c", conn)

        def __setattr__(self, name, value):
            setattr(self._c, name, value)

        def execute(self, sql, *a, **k):
            if sql.strip().upper().startswith("PRAGMA TABLE_INFO(USAGE)"):
                return iter([])
            return self._c.execute(sql, *a, **k)

        def __getattr__(self, name):
            return getattr(self._c, name)

        def __enter__(self):
            self._c.__enter__()
            return self

        def __exit__(self, *a):
            return self._c.__exit__(*a)

    monkeypatch.setattr(store_db, "connect", lambda *a, **k: Stale(real_connect(*a, **k)))
    metering.MeterStore(path)
