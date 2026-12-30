"""The ad agent's tables (§1006): clips, their numbers, problems and runs.

`/admin/ads` only. Nothing here belongs to a listener. What a clip's page
shows about its creator is one handle, kept so a person can ask permission
later; it is never sent to a model (every-agent.md "never" 9).

* `clips` - one row per reel somebody pasted, and what a person said about it.
* `readings` - its likes, comments and shares, one row each time somebody
  read them. Why a table: one reading cannot show whether a clip is rising.
  A number nobody recorded is empty, never 0.
* `problems` - the bank of problems FAM answers; the team adds to it.
* `runs` - each run's saved state (`run_budget.py`).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Optional

import db as store_db
import run_budget
from paths import data_path

#: The bank it starts with. The team adds the rest on the page.
PROBLEMS = (("screen-time", "Screen time"), ("time-to-keep-up", "Time to keep up"),
            ("news-overload", "News overload"))

#: A running run this quiet belongs to a process that died. Longer than any
#: one call may take (`ad_judge.MOST_SECONDS`), or a live run could be taken.
QUIET_SECONDS = 420.0
#: Finished runs are kept this long.
KEEP_RUNS_DAYS = 90

_CLIP = ("id", "platform", "url", "handle", "kind", "problem", "caption", "happens",
         "posted", "recreate_only", "exclusions", "words_cleared", "checked_by",
         "checked_at", "retired_at", "added_by", "added_at", "updated_at")
_READING = ("likes", "comments", "shares")


class Store:
    def __init__(self, path: Optional[str] = None) -> None:
        self.path = data_path("ADS_DB", "ads.db", path)
        self._local = threading.local()
        db = self._conn()
        db.execute(
            """CREATE TABLE IF NOT EXISTS clips (
                   id TEXT PRIMARY KEY, platform TEXT NOT NULL, url TEXT NOT NULL,
                   handle TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
                   problem TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '',
                   happens TEXT NOT NULL DEFAULT '', posted TEXT NOT NULL DEFAULT '',
                   recreate_only INTEGER NOT NULL DEFAULT 0,
                   exclusions TEXT NOT NULL DEFAULT '[]',
                   words_cleared TEXT NOT NULL DEFAULT '[]',
                   checked_by TEXT NOT NULL DEFAULT '',
                   checked_at REAL NOT NULL DEFAULT 0,
                   retired_at REAL NOT NULL DEFAULT 0,
                   added_by TEXT NOT NULL DEFAULT '',
                   added_at REAL NOT NULL, updated_at REAL NOT NULL)""")
        db.execute(
            """CREATE TABLE IF NOT EXISTS readings (
                   id INTEGER PRIMARY KEY AUTOINCREMENT, clip TEXT NOT NULL,
                   at REAL NOT NULL, likes INTEGER, comments INTEGER, shares INTEGER)""")
        db.execute("CREATE INDEX IF NOT EXISTS readings_clip ON readings(clip, at)")
        db.execute(
            """CREATE TABLE IF NOT EXISTS problems (
                   id TEXT PRIMARY KEY, name TEXT NOT NULL, added_at REAL NOT NULL)""")
        db.execute(
            """CREATE TABLE IF NOT EXISTS runs (
                   id TEXT PRIMARY KEY, started_at REAL NOT NULL, beat_at REAL NOT NULL,
                   status TEXT NOT NULL, claim TEXT NOT NULL DEFAULT '',
                   sittings INTEGER NOT NULL DEFAULT 1,
                   seconds REAL NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
                   earlier_seconds REAL NOT NULL DEFAULT 0,
                   earlier_tokens INTEGER NOT NULL DEFAULT 0,
                   note TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '{}')""")
        for pid, name in PROBLEMS:
            db.execute("INSERT OR IGNORE INTO problems (id, name, added_at) VALUES (?, ?, 0)",
                       (pid, name))

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = store_db.connect(self.path, timeout=5.0, isolation_level=None)
            store_db.use_wal(conn)
            self._local.conn = conn
        return conn

    # ------------------------------------------------------------------ clips

    def put_clip(self, clip: dict, now: float) -> None:
        """Write a whole clip row (`ad_candidates` decides what is in it)."""
        row = dict(clip, exclusions=json.dumps(clip.get("exclusions") or []),
                   words_cleared=json.dumps(clip.get("words_cleared") or []),
                   recreate_only=int(bool(clip.get("recreate_only"))), updated_at=now)
        row.setdefault("added_at", now)
        for name in _CLIP:
            row.setdefault(name, 0.0 if name.endswith("_at") else "")
        marks = ", ".join("?" for _ in _CLIP)
        sets = ", ".join(f"{c} = excluded.{c}" for c in _CLIP
                         if c not in ("id", "added_at", "added_by"))
        self._conn().execute(
            f"INSERT INTO clips ({', '.join(_CLIP)}) VALUES ({marks})"
            f" ON CONFLICT(id) DO UPDATE SET {sets}", tuple(row[c] for c in _CLIP))

    def add_reading(self, clip_id: str, at: float, likes: Optional[int],
                    comments: Optional[int], shares: Optional[int]) -> None:
        self._conn().execute(
            "INSERT INTO readings (clip, at, likes, comments, shares) VALUES (?, ?, ?, ?, ?)",
            (clip_id, at, likes, comments, shares))

    def clips(self, only: str = "") -> list[dict]:
        """Every clip with its readings, oldest reading first."""
        where, args = (" WHERE id = ?", (only,)) if only else ("", ())
        rows = self._conn().execute(
            f"SELECT {', '.join(_CLIP)} FROM clips{where} ORDER BY added_at DESC, id",
            args).fetchall()
        out = {}
        for r in rows:
            clip = dict(zip(_CLIP, r))
            clip["exclusions"] = json.loads(clip["exclusions"] or "[]")
            clip["words_cleared"] = json.loads(clip["words_cleared"] or "[]")
            clip["recreate_only"] = bool(clip["recreate_only"])
            clip["readings"] = []
            out[clip["id"]] = clip
        where, args = (" WHERE clip = ?", (only,)) if only else ("", ())
        for clip_id, at, *numbers in self._conn().execute(
                f"SELECT clip, at, likes, comments, shares FROM readings{where}"
                " ORDER BY at, id", args).fetchall():
            if clip_id in out:
                out[clip_id]["readings"].append(dict(zip(_READING, numbers), at=at))
        return list(out.values())

    def clip(self, clip_id: str) -> Optional[dict]:
        found = self.clips(clip_id)
        return found[0] if found else None

    # --------------------------------------------------------------- problems

    def problems(self) -> list[dict]:
        return [{"id": r[0], "name": r[1]} for r in self._conn().execute(
            "SELECT id, name FROM problems ORDER BY added_at, name").fetchall()]

    def add_problem(self, pid: str, name: str, now: float) -> None:
        self._conn().execute("INSERT OR IGNORE INTO problems (id, name, added_at)"
                             " VALUES (?, ?, ?)", (pid, name, now))

    # ------------------------------------------------------------------- runs

    _RUN = ("id", "started_at", "beat_at", "status", "claim", "sittings", "seconds",
            "tokens", "earlier_seconds", "earlier_tokens", "note", "state")

    def _run(self, row) -> Optional[dict]:
        if not row:
            return None
        out = dict(zip(self._RUN, row))
        out["state"] = json.loads(out["state"] or "{}")
        return out

    def latest_run(self, *statuses: str) -> Optional[dict]:
        where = f" WHERE status IN ({', '.join('?' for _ in statuses)})" if statuses else ""
        return self._run(self._conn().execute(
            f"SELECT {', '.join(self._RUN)} FROM runs{where}"
            " ORDER BY started_at DESC LIMIT 1", statuses).fetchone())

    def take_run(self, now: float, *, fresh: bool = False, ask_again: bool = False
                 ) -> tuple[Optional[dict], str]:
        """The run to carry on, claimed for exactly one caller, or a new one.
        `(None, why)` when there is nothing to do or somebody has it.

        A run cut off in the middle keeps its time and tokens: carrying it on
        is the same sitting. One that stopped at a limit starts a new sitting
        with a fresh hour, which is the next run (rule:ad-agent)."""
        rb, db = run_budget, self._conn()
        db.execute("BEGIN IMMEDIATE")
        try:
            marks = ", ".join("?" for _ in rb.UNFINISHED)
            held = self._run(db.execute(
                f"SELECT {', '.join(self._RUN)} FROM runs WHERE status IN ({marks})"
                " ORDER BY started_at DESC LIMIT 1", rb.UNFINISHED).fetchone())
            why = ""
            if held and held["status"] == rb.RUNNING and now - held["beat_at"] < QUIET_SECONDS:
                why = ("A run is already going. If its server died, it can be carried on "
                       f"{int(QUIET_SECONDS / 60)} minutes after it went quiet.")
            elif (held and not fresh and not ask_again
                    and held["status"] == rb.WAITING):
                why = held["note"]
            if why:
                db.execute("ROLLBACK")
                return None, why
            token = uuid.uuid4().hex
            if held and fresh:
                db.execute("UPDATE runs SET status = ?, claim = '' WHERE id = ?",
                           (rb.ABANDONED, held["id"]))
                held = None
            if held is None:
                held = {"id": uuid.uuid4().hex, "started_at": now, "status": rb.RUNNING,
                        "sittings": 1, "seconds": 0.0, "tokens": 0, "earlier_seconds": 0.0,
                        "earlier_tokens": 0, "note": "", "state": {}}
                db.execute("INSERT INTO runs (id, started_at, beat_at, status, claim)"
                           " VALUES (?, ?, ?, ?, ?)",
                           (held["id"], now, now, rb.RUNNING, token))
            else:
                if held["status"] == rb.STOPPED:
                    held["earlier_seconds"] += held["seconds"]
                    held["earlier_tokens"] += held["tokens"]
                    held["seconds"], held["tokens"] = 0.0, 0
                    held["sittings"] += 1
                if ask_again:
                    # The lost call stays paid for: it was sent.
                    for call in (held["state"].get("calls") or {}).values():
                        if call["state"] == rb.SENT:
                            call["state"] = rb.GIVEN_UP
                db.execute(
                    "UPDATE runs SET status = ?, claim = ?, beat_at = ?, sittings = ?,"
                    " seconds = ?, tokens = ?, earlier_seconds = ?, earlier_tokens = ?,"
                    " note = '', state = ? WHERE id = ?",
                    (rb.RUNNING, token, now, held["sittings"], held["seconds"], held["tokens"],
                     held["earlier_seconds"], held["earlier_tokens"],
                     json.dumps(held["state"]), held["id"]))
            db.execute("DELETE FROM runs WHERE started_at < ? AND id != ?",
                       (now - KEEP_RUNS_DAYS * 86400, held["id"]))
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
        held["claim"], held["beat_at"] = token, now
        return held, ""

    def save_run(self, run_id: str, token: str, *, status: str, state: dict,
                 seconds: float, tokens: int, note: str = "", now: float = 0.0) -> bool:
        """Write a run's state. False, and nothing written, when the claim is
        no longer the caller's."""
        done = self._conn().execute(
            "UPDATE runs SET status = ?, state = ?, seconds = ?, tokens = ?, note = ?,"
            " beat_at = ? WHERE id = ? AND claim = ?",
            (status, json.dumps(state), float(seconds), int(tokens), note,
             now or time.time(), run_id, token))
        return bool(done.rowcount)


_STORE: list = []
_LOCK = threading.Lock()


def exists() -> bool:
    """Whether there is a store to read, without creating one."""
    if _STORE:
        return True
    try:
        return store_db.has_tables(data_path("ADS_DB", "ads.db"))
    except Exception:  # noqa: BLE001
        return False


def store() -> Store:
    with _LOCK:
        if not _STORE:
            _STORE.append(Store())
        return _STORE[0]


def reset() -> None:
    with _LOCK:
        _STORE.clear()
