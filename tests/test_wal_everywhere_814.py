"""§814: every SQLite store switches to WAL through `db.use_wal`, and Main's
CI stops failing at random on "database is locked".

CI on Main, 12.8: three of the eight-core test job's workers failed while
collecting `tests/test_account_management.py` - `import app` builds the
script cache, and `SqliteScriptCache._conn` ran `PRAGMA journal_mode=WAL` on
the one default `scripts.db` every worker opens together. On a fresh file
that switch needs an exclusive lock, and SQLite refuses it at once with
"database is locked", without waiting out the connection's timeout. §721
built `db.use_wal` for exactly this and moved two stores onto it; the other
thirty-two still issued the bare pragma. Production has the same race: the
uvicorn workers sharing one file boot together.

The guard is derived, not listed: it reads every module, so a store added
tomorrow is covered without anyone remembering to add it here.
"""
from __future__ import annotations

import multiprocessing
import pathlib
import re
import sqlite3

import db

ROOT = pathlib.Path(__file__).resolve().parent.parent
BARE = re.compile(r"""execute\(\s*["']PRAGMA\s+journal_mode\s*=\s*WAL["']""", re.I)


def test_no_store_switches_to_wal_by_hand():
    found = []
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if rel.parts[0] in ("tests", ".venv", "venv", "node_modules") or rel == pathlib.Path("db.py"):
            continue
        for n, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            if BARE.search(line):
                found.append(f"{rel}:{n}")
    assert found == [], ("switch to WAL with store_db.use_wal(conn) (§721, §814): "
                         + ", ".join(found))


def _open(path, barrier):
    barrier.wait()
    conn = sqlite3.connect(path, timeout=5.0, isolation_level=None)
    db.use_wal(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS t (x)")


def test_many_processes_open_one_fresh_store_as_the_suite_does(tmp_path):
    """Separate processes, as xdist's workers are: `use_wal`'s lock is per
    process, so across processes the retry alone must carry it."""
    ctx = multiprocessing.get_context("spawn")
    for trial in range(3):
        path = str(tmp_path / f"scripts-{trial}.db")
        barrier = ctx.Barrier(6)
        procs = [ctx.Process(target=_open, args=(path, barrier)) for _ in range(6)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(60)
        assert [p.exitcode for p in procs] == [0] * 6
        mode = sqlite3.connect(path).execute("PRAGMA journal_mode").fetchone()[0]
        assert mode == "wal"
