"""Every store's connection: SQLite as before, or Postgres when DATABASE_URL is set.

Option B (PROBLEMS.md §243). FAM's stores were written against `sqlite3`, one
file each, and a service with a disk runs as one instance on Render - so the
data had to move to a database server before FAM could run on more than one.
This module is the whole of that move as far as a store is concerned: a store
asks `db.connect(path)` where it used to ask `sqlite3.connect(path)`, and gets

* **with no `DATABASE_URL`** - exactly `sqlite3.connect(path, ...)`. Nothing
  changes for a laptop, a test run or a deployment that has not moved.
* **with `DATABASE_URL`** - a connection to Postgres that answers like a
  sqlite3 connection for the subset of SQLite FAM uses, so the 600-odd
  queries in the stores did not have to be rewritten (measured on a trial
  port: 3,513 of 4,063 tests passed before any store changed, §241's
  analysis). What does not translate is fixed in the store, in SQL both
  databases accept, so the two never drift.

How a store maps onto Postgres:

* **One schema per store file**, named after the file and the directory it
  is in (`messages_<8 hex>`): three pairs of stores reuse a table name
  (`reports`, `items`, `spend`), so one namespace would not hold them, and a
  test's temporary directory gets its own schemas for free.
* **One pool of connections per process** (`DATABASE_MAX_CONNECTIONS`, 20 by
  default), shared by every store: a statement borrows one, switches its
  `search_path` to the store's schema if it was elsewhere, and gives it
  back. A transaction keeps its connection until it ends. Per-thread
  connections would have been one per store per thread - over a thousand
  for one instance, and never closed when a short-lived thread ended.
* **SQLite's rules for writing, kept.** SQLite lets one writer at a time
  into a file; here every write to a store's schema holds that store's
  advisory lock until it commits. That is what keeps a check-then-spend
  inside `BEGIN IMMEDIATE` from spending twice, and message ids committing
  in the order they were handed out (the client's cursor is an id). A
  statement that fails inside a transaction is undone alone, under a
  savepoint, and the transaction carries on - as in SQLite, where Postgres
  would abandon the whole transaction. A store opened without
  `isolation_level=None` gets sqlite3's implicit transaction: its writes are
  one transaction until it commits.

**Staging reaches its own database and nothing else** (`zero-spend-staging`,
amended at the owner's direction, §243). The network guard patches Python's
sockets, and libpq opens its own, so the guard cannot see this connection;
the rule is enforced here instead, on every way this module connects: on a
zero-spend deployment every host libpq could be sent to - read from the
whole connection string and the PG* environment, as libpq reads them - must
be a private or loopback address (Render's private network), and a string
that does not say where it goes (`service=`, `hostaddr=`) is refused.
"""
from __future__ import annotations

import asyncio
import collections
import contextvars
import hashlib
import ipaddress
import logging
import os
import re
import socket
import sqlite3
import threading
import time
import weakref
from functools import lru_cache
from typing import Optional
from urllib.parse import unquote, urlparse

log = logging.getLogger("fam.db")

#: Every Postgres connection opened, for `/api/health` (count only).
_OPENED = [0]
#: Schemas known to have tables (`has_tables`); a yes never turns into a no.
_CREATED: set = set()
#: (schema, table) pairs whose `minutes` column `_float_minutes` has seen.
_FLOAT_MINUTES: set = set()
_CREATE_TABLE = re.compile(r"\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.I)
#: Schemas this process has created (or found), so CREATE SCHEMA runs once.
_SCHEMAS: set = set()
#: schema -> the directory of the store file it was opened for, so the test
#: suite can drop what one test made (`drop_schemas_under`, §604).
_DIRS: dict = {}
#: Every `Connection` still reachable, so a schema something can still use is
#: never dropped (`drop_schemas_under`).
_LIVE: "weakref.WeakSet" = weakref.WeakSet()
_LIVE_LOCK = threading.Lock()
#: Idle connections kept open beyond this many are closed.
IDLE_KEPT = 8
#: How often the pool looks for connections idle past `idle_seconds()` (§574).
REAP_EVERY_SECONDS = 60.0
#: Whether the work on this context is a request somebody sent (§574). Set by
#: `app.carry_the_session` for every HTTP request, and copied by
#: `asyncio.to_thread` and the request's threadpool; anything else - an
#: edition, a sweep, Keith's rounds, a thread a loop started - is background
#: and shares `background_connections()`.
_FOR_REQUEST: contextvars.ContextVar = contextvars.ContextVar(
    "fam_db_for_request", default=False)
#: How long a statement waits for a free connection before it fails.
WAIT_SECONDS = 30.0
#: How long a write waits for its store's lock: SQLite's busy timeout.
LOCK_TIMEOUT = "10s"


def max_connections() -> int:
    try:
        return max(2, int(os.environ.get("DATABASE_MAX_CONNECTIONS") or 20))
    except ValueError:
        return 20


def idle_seconds() -> float:
    """An idle server connection unused this long is closed (§574): each one
    is a Postgres process holding memory on the database, busy or not. Keep
    it under the server's `idle_session_timeout` (POSTGRES.md), so FAM hangs
    up first. 0 keeps them all."""
    try:
        return max(0.0, float(os.environ.get("DATABASE_IDLE_SECONDS") or 300))
    except ValueError:
        return 300.0


def background_connections() -> int:
    """Most connections background work holds at once (§574), so an edition
    or a sweep never fills the pool a listener's request draws from."""
    try:
        wanted = int(os.environ.get("DATABASE_BACKGROUND_CONNECTIONS") or 4)
    except ValueError:
        wanted = 4
    return max(1, min(wanted, max_connections() - 1))


def statement_seconds(background: bool = False) -> float:
    """How long one statement may run before the database cancels it (§762).

    There was none: a statement the database could not answer held its
    connection, and whoever asked, until it did. A request somebody sent is
    cut at `DATABASE_STATEMENT_SECONDS` (15) - the listener stopped waiting
    long before, and the connection goes back to somebody it can serve.
    Everything else (boot, an edition, a sweep) gets
    `DATABASE_BACKGROUND_STATEMENT_SECONDS` (300): long enough for a purge
    or an index made at boot, short enough that nothing waits for ever.
    0 is no limit. A cancelled statement reads as `sqlite3.OperationalError`,
    which every store already answers as "could not read"."""
    name, default = (("DATABASE_BACKGROUND_STATEMENT_SECONDS", 300.0) if background
                     else ("DATABASE_STATEMENT_SECONDS", 15.0))
    try:
        return max(0.0, float(os.environ.get(name) or default))
    except ValueError:
        return default


def for_request() -> contextvars.Token:
    """Mark this context as serving a request (`app.carry_the_session`)."""
    return _FOR_REQUEST.set(True)


def end_request(token: contextvars.Token) -> None:
    _FOR_REQUEST.reset(token)


def _on_event_loop() -> bool:
    """Whether this thread runs an event loop: a wait there would stop every
    request with it, so the background share never makes it wait."""
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def url() -> str:
    return (os.environ.get("DATABASE_URL") or "").strip()


def enabled() -> bool:
    """Whether stores live in Postgres in this process."""
    return bool(url())


def addresses(dsn: str) -> list[tuple[str, int]]:
    """Every (host, port) libpq could connect to for this string, read the way
    libpq reads it: the URL or key=value form, `?host=` in a URL, and the
    PGHOST/PGPORT environment when the string leaves them out. An empty host
    is libpq's local socket. A string that does not say where it goes -
    `hostaddr=` (connects past the host name) or `service=` (a file names
    it) - raises `DatabaseRefused`."""
    from psycopg.conninfo import conninfo_to_dict

    try:
        params = conninfo_to_dict((dsn or "").strip())
    except Exception as exc:  # noqa: BLE001 - psycopg's ProgrammingError
        raise DatabaseRefused(f"DATABASE_URL could not be read: {exc}") from exc
    for key, env in (("hostaddr", "PGHOSTADDR"), ("service", "PGSERVICE"),
                     ("servicefile", "PGSERVICEFILE")):
        if params.get(key) or os.environ.get(env):
            raise DatabaseRefused(
                f"DATABASE_URL may not use {key} ({env}): it would decide the "
                f"address somewhere this check cannot see")
    hosts = str(params.get("host") or os.environ.get("PGHOST") or "").split(",")
    ports = str(params.get("port") or os.environ.get("PGPORT") or "5432").split(",")
    out = []
    for i, host in enumerate(hosts):
        port = ports[i] if i < len(ports) else ports[-1]
        out.append((host.strip(), int(port.strip() or 5432)))
    return out


def host_of(dsn: str) -> tuple[str, int]:
    """(host, port) of the first address, ("", 0) for no string."""
    if not (dsn or "").strip():
        return "", 0
    try:
        return addresses(dsn)[0]
    except DatabaseRefused:
        return "", 0


def _resolves_private(host: str) -> bool:
    """A Unix socket, loopback, or a name every address of which is private."""
    if not host or host.startswith("/"):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    addresses_ = {info[4][0] for info in infos}
    for raw in addresses_:
        ip = ipaddress.ip_address(raw.split("%", 1)[0])
        if not (ip.is_private or ip.is_loopback):
            return False
    return bool(addresses_)


class DatabaseRefused(RuntimeError):
    """Staging was pointed at a database it may not reach."""


def check_staging_address(dsn: Optional[str] = None) -> None:
    """Raise unless every address a zero-spend deployment's database string
    could reach is private (§243). Called before every connection."""
    import spend_guard

    if not spend_guard.enabled():
        return
    for host, _ in addresses(dsn if dsn is not None else url()):
        if not _resolves_private(host):
            raise DatabaseRefused(
                f"zero spend: staging may reach only its own database on the "
                f"private network, and {host} is not private. Wire DATABASE_URL "
                f"from the staging database (render.yaml), never a public address.")


def raw_connect(**kwargs):
    """A psycopg connection outside the pool (the admin tracker's read-only
    queries), after the same address check every pooled one passes."""
    import psycopg

    check_staging_address()
    kwargs.setdefault("connect_timeout", 10)
    return psycopg.connect(url(), **kwargs)


def schema_for(path: str) -> str:
    """The Postgres schema a store file maps to."""
    path = os.path.abspath(str(path))
    stem = re.sub(r"[^a-z0-9]+", "_", os.path.splitext(os.path.basename(path))[0].lower())
    where = hashlib.sha1(os.path.dirname(path).encode()).hexdigest()[:8]
    return f"{stem or 'store'}_{where}"


# --------------------------------------------------------------- the dialect

class Row(tuple):
    """A row that answers row[0] and row["name"], like sqlite3.Row."""

    def __new__(cls, values, names):
        obj = super().__new__(cls, values)
        obj._names = names
        return obj

    def __getitem__(self, key):
        if isinstance(key, str):
            return tuple.__getitem__(self, self._names.index(key))
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._names)


def _row_factory(cursor):
    names = [c.name for c in (cursor.description or [])]
    return lambda values: Row(values, names)


_INSERT_INTO = re.compile(r"^\s*INSERT\s+OR\s+(IGNORE|REPLACE)\s+INTO\s+(\w+)\s*(?:\(([^)]*)\))?",
                          re.I | re.S)


@lru_cache(maxsize=8192)
def _scalar_max_min(s: str) -> str:
    """MAX/MIN with two or more arguments are SQLite's scalar greatest/least.

    Scanned with a depth count, not a regex: an argument is often itself a
    call (`MAX(?, CASE ... END)`, `MAX(expires, COALESCE(a, b))`)."""
    out, i = [], 0
    pattern = re.compile(r"\b(MAX|MIN)\(", re.I)
    while True:
        m = pattern.search(s, i)
        if not m:
            out.append(s[i:])
            return "".join(out)
        depth, j, commas, quote = 1, m.end(), 0, False
        while j < len(s) and depth:
            c = s[j]
            if c == "'":
                quote = not quote
            elif not quote:
                if c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                elif c == "," and depth == 1:
                    commas += 1
            j += 1
        name = m.group(1).upper()
        out.append(s[i:m.start()])
        if commas:
            out.append(("GREATEST(" if name == "MAX" else "LEAST(")
                       + _scalar_max_min(s[m.end():j - 1]) + ")")
        else:
            out.append(s[m.start():m.end()] + _scalar_max_min(s[m.end():j - 1]) + ")")
        i = j


def _outside_literals(s: str, change) -> str:
    """Apply `change` to the SQL between single-quoted literals only."""
    parts = re.split(r"('(?:[^']|'')*')", s)
    return "".join(part if i % 2 else change(part) for i, part in enumerate(parts))


def translate(sql: str, named: bool = False) -> tuple[str, str, str, tuple]:
    """(postgres sql, kind, table, columns) for one SQLite statement.

    `kind` is "" or "replace" (an INSERT OR REPLACE, which needs the table's
    primary key to become an upsert - done at execute time) or "skip" (a
    statement with no Postgres meaning, such as most PRAGMAs).
    """
    s = sql
    info = re.match(r"\s*PRAGMA\s+table_info\((\w+)\)", s, re.I)
    if info:
        return (("SELECT ordinal_position - 1 AS cid, column_name AS name,"
                 " data_type AS type, (is_nullable = 'NO')::int AS notnull,"
                 " column_default AS dflt_value, 0 AS pk"
                 " FROM information_schema.columns WHERE table_schema = current_schema()"
                 " AND table_name = '%s' ORDER BY ordinal_position" % info.group(1).lower()),
                "", "", ())
    if re.match(r"\s*PRAGMA\b", s, re.I):
        return "", "skip", "", ()
    kind, table, columns = "", "", ()
    m = _INSERT_INTO.match(s)
    if m:
        kind = "ignore" if m.group(1).upper() == "IGNORE" else "replace"
        table = m.group(2)
        columns = tuple(c.strip() for c in (m.group(3) or "").split(",") if c.strip())
        s = re.sub(r"\bINSERT\s+OR\s+(IGNORE|REPLACE)\b", "INSERT", s, count=1, flags=re.I)
    # Types. An INTEGER PRIMARY KEY is SQLite's row id: it numbers itself.
    s = re.sub(r"\bINTEGER\s+PRIMARY\s+KEY(\s+AUTOINCREMENT)?\b",
               "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY", s, flags=re.I)
    # REAL is a 4-byte float in Postgres: an epoch timestamp would lose minutes.
    s = re.sub(r"\bREAL\b", "DOUBLE PRECISION", s)
    # An episode's length is a half minute at the standard minute and a half
    # (§332). SQLite's INTEGER keeps 1.5 as written; a Postgres BIGINT would
    # round it to 2 - another episode's key. `_float_minutes` upgrades the
    # tables made before.
    s = re.sub(r"\bminutes(\s+)INTEGER\b", r"minutes\1DOUBLE PRECISION", s, flags=re.I)
    s = re.sub(r"\bINTEGER\b", "BIGINT", s)
    s = re.sub(r"\bBLOB\b", "BYTEA", s)
    # SQLite's LIKE ignores case for ASCII; Postgres' does not. Never inside
    # a string literal: 'I like it' is text.
    s = _outside_literals(s, lambda t: re.sub(r"\bNOT\s+LIKE\b", "NOT ILIKE", t, flags=re.I))
    s = _outside_literals(s, lambda t: re.sub(r"(?<!NOT )\bLIKE\b", "ILIKE", t, flags=re.I))
    if re.match(r"\s*CREATE\b", s, re.I):
        # A column declared NOCASE: Postgres has no such collation, and the
        # stores only sort by it, which the ORDER BY rewrite below covers.
        s = re.sub(r"\s+COLLATE\s+NOCASE\b", "", s, flags=re.I)
    s = _outside_literals(s, lambda t: re.sub(
        r"([\w.]+)\s+COLLATE\s+NOCASE\b", r"lower(\1)", t, flags=re.I))
    # Two-argument MAX/MIN are SQLite's scalar greatest/least.
    s = _scalar_max_min(s)
    s = re.sub(r"\bBEGIN\s+(IMMEDIATE|EXCLUSIVE|DEFERRED)\b", "BEGIN", s, flags=re.I)
    # instr(haystack, needle) is strpos in Postgres; a blob literal is bytea.
    s = re.sub(r"\binstr\(", "strpos(", s, flags=re.I)
    s = re.sub(r"\b[xX]'([0-9A-Fa-f]*)'", r"'\\x\1'::bytea", s)
    # The one SQLite date function in use (the admin tracker's sign-ups).
    s = re.sub(r"\bdate\(([^(),]+),\s*'unixepoch'\)",
               r"to_char(to_timestamp(\1) AT TIME ZONE 'UTC', 'YYYY-MM-DD')", s, flags=re.I)
    # Placeholders: `?`, or `:name` when the parameters are a dict (psycopg's
    # are %s and %(name)s). Only then: a colon in a string literal is text.
    s = s.replace("%", "%%")
    if named:
        s = _outside_literals(s, lambda t: re.sub(r"(?<![:\w]):([A-Za-z_]\w*)", r"%(\1)s", t))
    s = _outside_literals(s, lambda t: t.replace("?", "%s"))
    if kind == "ignore":
        s = s.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    return s, kind, table, columns


def _sqlite_error(exc: Exception) -> Exception:
    import psycopg
    from psycopg import errors as pgerr

    if isinstance(exc, pgerr.IntegrityError):
        out = sqlite3.IntegrityError(str(exc))
    elif isinstance(exc, pgerr.LockNotAvailable):
        out = sqlite3.OperationalError(f"database is locked ({exc})")
    elif isinstance(exc, (pgerr.DuplicateColumn, pgerr.DuplicateTable, pgerr.DuplicateObject,
                          pgerr.UndefinedColumn, pgerr.UndefinedTable, pgerr.SyntaxError,
                          psycopg.OperationalError)):
        out = sqlite3.OperationalError(str(exc))
    else:
        out = sqlite3.DatabaseError(str(exc))
    out.__cause__ = exc
    return out


class Cursor:
    """A statement's result, read in full before its connection went back to
    the pool - so it can be read on any thread, at any time, like sqlite3's."""

    def __init__(self, rows=None, description=None, rowcount: int = -1, lastrowid=None):
        self._rows = list(rows or [])
        self._at = 0
        self.description = description
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    @classmethod
    def read(cls, cur, returning: bool = False) -> "Cursor":
        if returning:
            # The id an INSERT made, read from its own RETURNING - never the
            # session's lastval(), which a pooled connection shares.
            got = cur.fetchall() if cur.description else []
            return cls(rowcount=cur.rowcount, lastrowid=got[-1][0] if got else None)
        rows = cur.fetchall() if cur.description else []
        return cls(rows, cur.description, cur.rowcount)

    def fetchone(self):
        if self._at >= len(self._rows):
            return None
        self._at += 1
        return self._rows[self._at - 1]

    def fetchall(self):
        out, self._at = self._rows[self._at:], len(self._rows)
        return out

    def fetchmany(self, size: int = 1):
        out = self._rows[self._at:self._at + size]
        self._at += len(out)
        return out

    def __iter__(self):
        return iter(self.fetchall())


def _number_loader():
    """SUM and AVG over integers are NUMERIC in Postgres, which psycopg reads
    as Decimal; SQLite answered int or float, and `Decimal + float` raises."""
    from psycopg.types.numeric import NumericLoader

    class Number(NumericLoader):
        def load(self, data):
            value = super().load(data)
            if not value.is_finite():
                return float(value)
            return int(value) if value == value.to_integral_value() else float(value)

    return Number


class StoreBusy(sqlite3.OperationalError):
    """`Connection.execute_if_free` found the store's writer lock taken."""


#: A wait for a connection or for a store's writer lock this long is
#: recorded (§782): who waited, how long, and who held what at that moment.
SLOW_WAIT_SECONDS = 1.0
#: The most recent waits kept, and the holders named in each.
WAITS_KEPT = 40
HOLDERS_SHOWN = 8
_WAITS: "collections.deque" = collections.deque(maxlen=WAITS_KEPT)
_WAIT_COUNTS = {"connection": 0, "lock": 0, "failed": 0}
_WAITS_LOCK = threading.Lock()


def _store_name(schema: Optional[str]) -> str:
    """`accounts_9112fb28` -> `accounts`: the store, never the address."""
    return (schema or "").rsplit("_", 1)[0] if schema else ""


def _where(ident) -> str:
    """The innermost frames of FAM's own code a thread is in, for a wait's
    record: `app.py:list_mixes:9310 < mixes.py:list_for_user:412`."""
    import sys as _sys

    frame = _sys._current_frames().get(ident)
    here = os.path.dirname(os.path.abspath(__file__))
    found = []
    while frame is not None and len(found) < 3:
        path = frame.f_code.co_filename
        if path.startswith(here) and os.path.basename(path) != "db.py":
            found.append(f"{os.path.basename(path)}:{frame.f_code.co_name}:{frame.f_lineno}")
        frame = frame.f_back
    return " < ".join(found)


def _note_wait(kind: str, schema: Optional[str], seconds: float, got: bool,
               holders: list) -> None:
    """One slow wait, kept for `/api/health` and said once in the log."""
    row = {"at": time.time(), "kind": kind, "store": _store_name(schema),
           "waited_s": round(seconds, 1), "got_it": got,
           "for_request": bool(_FOR_REQUEST.get()),
           "waiter": _where(threading.get_ident()), "holders": holders}
    with _WAITS_LOCK:
        _WAIT_COUNTS[kind] = _WAIT_COUNTS.get(kind, 0) + 1
        if not got:
            _WAIT_COUNTS["failed"] += 1
        _WAITS.append(row)
    log.warning("database wait: %.1fs for a %s on %s (%s); held by %s",
                seconds, kind, row["store"] or "any store",
                "got it" if got else "gave up",
                "; ".join(f"{h['store']} {h['held_s']}s {h['doing']}" for h in holders[:4])
                or "nobody in this process")


def waits_report() -> dict:
    """`database.waits` in `/api/health` (§782): how often a statement waited
    over `SLOW_WAIT_SECONDS` for a connection or a store's lock since boot,
    and the last few with who held what. Store and function names only."""
    with _WAITS_LOCK:
        return {"slow_after_seconds": SLOW_WAIT_SECONDS, **_WAIT_COUNTS,
                "recent": list(_WAITS)[-12:]}


class _Slot:
    """One pooled server connection and the schema its search_path names."""

    def __init__(self, pg):
        self.pg = pg
        self.schema: Optional[str] = None
        #: The statement_timeout it was last set to, in ms (None: never set).
        self.timeout_ms: Optional[int] = None
        self.last_used = time.monotonic()
        #: The thread holding it, and whether it counts against the
        #: background share, while it is out of the pool.
        self.owner: Optional[int] = None
        self.background = False
        #: When it went out (monotonic), for `waits_report` (§782).
        self.lent_at = 0.0
        #: `close_all` ran while it was out: closed when it comes back,
        #: never under the thread still using it.
        self.retired = False


class _Pool:
    def __init__(self):
        self._cond = threading.Condition()
        self._idle: list[_Slot] = []
        self._all: set = set()
        self._count = 0
        #: Slots out of the pool on background work (§574).
        self._background: set = set()
        self._reaper: Optional[threading.Thread] = None
        self._closed_idle = 0

    def _open(self) -> _Slot:
        import psycopg

        check_staging_address()
        pg = psycopg.connect(url(), autocommit=True, row_factory=_row_factory,
                             prepare_threshold=None, connect_timeout=10,
                             application_name=APPLICATION_NAME)
        pg.adapters.register_loader("numeric", _number_loader())
        pg.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
        with _LOCK:
            _OPENED[0] += 1
        slot = _Slot(pg)
        with self._cond:
            self._all.add(slot)
        self._start_reaper()
        return slot

    def acquire(self, schema: Optional[str]) -> _Slot:
        """A connection whose search_path is `schema` (None: any)."""
        import psycopg

        for attempt in (1, 2):
            slot = self._take(schema)
            try:
                # A request's statements are cut short; boot and background
                # work get longer (§762). Sent only when it changes hands.
                limit = int(statement_seconds(not _FOR_REQUEST.get()) * 1000)
                if slot.timeout_ms != limit:
                    slot.pg.execute(f"SET statement_timeout = {limit}")
                    slot.timeout_ms = limit
                if schema is not None and slot.schema != schema:
                    if schema not in _SCHEMAS:
                        try:
                            slot.pg.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
                        except psycopg.errors.UniqueViolation:
                            pass  # another process created it in the same moment
                        _SCHEMAS.add(schema)
                    slot.pg.execute(f'SET search_path TO "{schema}"')
                    slot.schema = schema
                return slot
            except psycopg.OperationalError as exc:
                # An idle connection the server dropped (a restart, a
                # failover): thrown away, and a fresh one tried once.
                self.discard(slot)
                if attempt == 2:
                    raise _sqlite_error(exc) from exc
        raise AssertionError("unreachable")

    def _take(self, schema: Optional[str]) -> _Slot:
        began = time.monotonic()
        try:
            slot = self._take_one(schema)
        except sqlite3.OperationalError:
            _note_wait("connection", schema, time.monotonic() - began, False, self._holders())
            raise
        waited = time.monotonic() - began
        if waited >= SLOW_WAIT_SECONDS:
            _note_wait("connection", schema, waited, True, self._holders(but=slot))
        return slot

    def _holders(self, but: Optional[_Slot] = None) -> list:
        """Who has the connections that are out, longest first (§782)."""
        now = time.monotonic()
        names = {t.ident: t.name for t in threading.enumerate()}
        with self._cond:
            out = [s for s in self._all if s.owner is not None and s is not but]
        rows = [{"store": _store_name(s.schema), "held_s": round(now - s.lent_at, 1),
                 "background": bool(s.background),
                 "thread": names.get(s.owner, str(s.owner)),
                 "doing": _where(s.owner)} for s in out]
        return sorted(rows, key=lambda r: -r["held_s"])[:HOLDERS_SHOWN]

    def _take_one(self, schema: Optional[str]) -> _Slot:
        deadline = time.monotonic() + WAIT_SECONDS
        background = not _FOR_REQUEST.get() and not _on_event_loop()
        me = threading.get_ident()
        with self._cond:
            while True:
                # A background thread already holding a connection (a
                # transaction reading another store) is never made to wait
                # on its own share: that would wait on itself.
                capped = (background and len(self._background) >= background_connections()
                          and not any(s.owner == me for s in self._background))
                if not capped:
                    for i in range(len(self._idle) - 1, -1, -1):
                        if schema is None or self._idle[i].schema == schema:
                            return self._lend(self._idle.pop(i), background, me)
                    if self._idle:
                        return self._lend(self._idle.pop(), background, me)
                    if self._count < max_connections():
                        self._count += 1
                        break
                left = deadline - time.monotonic()
                if left <= 0:
                    if capped:
                        raise sqlite3.OperationalError(
                            f"database is locked: background work holds all "
                            f"{background_connections()} of its connections "
                            f"(DATABASE_BACKGROUND_CONNECTIONS)")
                    raise sqlite3.OperationalError(
                        f"database is locked: all {max_connections()} connections "
                        f"are in use (DATABASE_MAX_CONNECTIONS)")
                self._cond.wait(left)
        try:
            slot = self._open()
        except Exception:
            with self._cond:
                self._count -= 1
                self._cond.notify()
            raise
        with self._cond:
            return self._lend(slot, background, me)

    def _lend(self, slot: _Slot, background: bool, me: int) -> _Slot:
        """Under the lock: `slot` goes out to thread `me`."""
        slot.owner, slot.background = me, background
        slot.lent_at = time.monotonic()
        if background:
            self._background.add(slot)
        return slot

    def release(self, slot: _Slot) -> None:
        from psycopg.pq import TransactionStatus

        try:
            if slot.pg.closed or slot.retired:
                return self.discard(slot)
            if slot.pg.info.transaction_status != TransactionStatus.IDLE:
                slot.pg.execute("ROLLBACK")
        except Exception:  # noqa: BLE001 - a broken connection is not kept
            return self.discard(slot)
        surplus = []
        with self._cond:
            self._background.discard(slot)
            slot.owner, slot.background = None, False
            slot.last_used = time.monotonic()
            if slot.retired:  # `close_all` ran since the look above
                surplus.append(slot)
            else:
                self._idle.append(slot)
            if len(self._idle) > IDLE_KEPT:
                surplus.append(self._idle.pop(0))
            surplus += self._stale_locked(slot.last_used)
            for old in surplus:
                if old in self._all:
                    self._all.discard(old)
                    self._count -= 1
            self._cond.notify_all()
        _close(surplus)

    def _stale_locked(self, now: float) -> list:
        """Under the lock: take out the idle slots unused for `idle_seconds()`,
        (§574)."""
        limit = idle_seconds()
        if not limit or not self._idle:
            return []
        # None is kept back: a connection left open past this could be the
        # one the server's own `idle_session_timeout` closes, and the next
        # statement on it would fail. Dialling again costs milliseconds.
        stale = [s for s in self._idle if now - s.last_used >= limit]
        if stale:
            self._idle = [s for s in self._idle if s not in stale]
            self._closed_idle += len(stale)
        return stale

    def close_idle(self, now: Optional[float] = None) -> int:
        """Close the connections idle past `idle_seconds()`; how many."""
        with self._cond:
            stale = self._stale_locked(time.monotonic() if now is None else now)
            for old in stale:
                self._count -= 1
                self._all.discard(old)
            if stale:
                self._cond.notify_all()
        _close(stale)
        return len(stale)

    def _start_reaper(self) -> None:
        """A quiet server still hangs up: nothing has to come through the
        pool for idle connections to close."""
        with self._cond:
            if self._reaper is not None and self._reaper.is_alive():
                return
            self._reaper = threading.Thread(target=self._reap, name="db-idle",
                                            daemon=True)
            self._reaper.start()

    def _reap(self) -> None:
        while True:
            time.sleep(REAP_EVERY_SECONDS)
            try:
                self.close_idle()
            except Exception:  # noqa: BLE001 - the reaper never stops
                log.exception("closing idle connections failed")

    def discard(self, slot: _Slot) -> None:
        try:
            slot.pg.close()
        except Exception:  # noqa: BLE001
            pass
        with self._cond:
            self._background.discard(slot)
            if slot in self._all:
                self._all.discard(slot)
                self._count -= 1
            self._cond.notify_all()

    def close_all(self) -> int:
        """Close the idle connections now and every lent one as it comes
        back (§604): closing a connection another thread is mid-statement on
        failed that statement ("got no result from the query"), and zeroing
        the counts while slots were out let the pool's books drift."""
        with self._cond:
            idle, self._idle = self._idle, []
            for slot in idle:
                self._all.discard(slot)
                self._count -= 1
            lent = list(self._all)
            for slot in lent:
                slot.retired = True
            self._cond.notify_all()
        _close(idle)
        return len(idle) + len(lent)

    def stats(self) -> dict:
        with self._cond:
            return {"open": self._count, "idle": len(self._idle), "max": max_connections(),
                    "background_busy": len(self._background),
                    "background_max": background_connections(),
                    "idle_seconds": idle_seconds(), "closed_idle": self._closed_idle,
                    "statement_seconds": statement_seconds(),
                    "background_statement_seconds": statement_seconds(True)}


def _close(slots) -> None:
    for slot in slots:
        try:
            slot.pg.close()
        except Exception:  # noqa: BLE001
            pass


#: What FAM's connections call themselves on the server, so
#: `pg_stat_activity` tells them from a shell or the copy tool's (§574).
APPLICATION_NAME = "fam"

_LOCK = threading.Lock()
_POOL = _Pool()
#: (schema, table) -> the columns an INSERT OR REPLACE conflicts on.
_KEYS: dict = {}
#: (schema, table) -> the self-numbering column, or "" for none.
_IDENTITY: dict = {}

_VERB = re.compile(r"\s*(\w+)")
_DML = {"INSERT", "UPDATE", "DELETE", "REPLACE"}
#: sqlite3 opens its implicit transaction on these only, never on DDL.
_WRITES = _DML | {"CREATE", "ALTER", "DROP"}


def _verb(sql: str) -> str:
    m = _VERB.match(sql)
    word = m.group(1).upper() if m else ""
    if word == "END":
        return "COMMIT"
    if word == "WITH" and re.search(r"\b(INSERT|UPDATE|DELETE)\b", sql, re.I):
        return "INSERT"
    if word == "ROLLBACK" and re.match(r"\s*ROLLBACK\s+(TRANSACTION\s+)?TO\b", sql, re.I):
        return "SAVEPOINT"
    return word


class Connection:
    """Enough of sqlite3.Connection for FAM's stores, over the pool.

    Holds no server connection between statements, except while a
    transaction is open, so a store may keep it, open one per call, or drop
    it on a thread that ends: nothing leaks."""

    def __init__(self, schema: str, implicit: bool = False):
        self.schema = schema
        with _LIVE_LOCK:
            _LIVE.add(self)
        self.row_factory = None  # rows answer by index and by name already
        # sqlite3's default isolation: a write opens a transaction that stays
        # open until commit. `isolation_level=None` (most stores) is autocommit.
        self._implicit = implicit
        self._held: Optional[_Slot] = None
        self._lock_sql = ("SELECT pg_advisory_xact_lock(%d)" % int.from_bytes(
            hashlib.sha1(schema.encode()).digest()[:8], "big", signed=True))

    # ---------------------------------------------------- the transaction

    def _begin(self) -> None:
        import psycopg

        if self._held is not None:
            raise sqlite3.OperationalError("cannot start a transaction within a transaction")
        slot = _POOL.acquire(self.schema)
        try:
            # The store's writer lock, taken at BEGIN as SQLite's IMMEDIATE
            # takes it: a transaction reads what it will write under it.
            self._lock(slot)
        except BaseException:
            _POOL.release(slot)
            raise
        self._held = slot

    def executemany_if_free(self, sql: str, seq) -> bool:
        """`execute_if_free` for a batch of rows."""
        return self.execute_if_free(sql, list(seq), many=True)

    def execute_if_free(self, sql: str, params=(), many: bool = False) -> bool:
        """A lone write that never waits for the store's lock (§782): run
        now if no other writer holds it, else skipped - False. For a write a
        read makes in passing (a listener's `last_seen`), where waiting ten
        seconds for the lock made the read ten seconds long. Only outside a
        transaction, on a store that commits each statement."""
        if self._held is not None or self._implicit:
            self._statement(sql, params, many=many)
            return True
        self._only_if_free = True
        try:
            self._statement(sql, params, many=many)
            return True
        except StoreBusy:
            return False
        finally:
            self._only_if_free = False

    def _lock(self, slot: _Slot) -> None:
        """BEGIN and this store's writer lock, with a slow wait recorded
        (§782): which store, how long, and who else was holding connections."""
        import psycopg

        if getattr(self, "_only_if_free", False):
            # `execute_if_free`: take the lock only if nobody has it.
            try:
                slot.pg.execute("BEGIN")
                free = slot.pg.execute(
                    self._lock_sql.replace("pg_advisory_xact_lock",
                                           "pg_try_advisory_xact_lock")).fetchone()
            except psycopg.Error as exc:
                raise _sqlite_error(exc) from exc
            if not (free and free[0]):
                raise StoreBusy("database is locked: the store is being written")
            return
        began = time.monotonic()
        try:
            slot.pg.execute("BEGIN; " + self._lock_sql)
        except psycopg.Error as exc:
            _note_wait("lock", self.schema, time.monotonic() - began, False,
                       _POOL._holders(but=slot))
            raise _sqlite_error(exc) from exc
        waited = time.monotonic() - began
        if waited >= SLOW_WAIT_SECONDS:
            _note_wait("lock", self.schema, waited, True, _POOL._holders(but=slot))

    def _end(self, statement: str) -> None:
        import psycopg
        from psycopg.pq import TransactionStatus

        slot, self._held = self._held, None
        if slot is None:
            return
        try:
            if statement == "COMMIT" and \
                    slot.pg.info.transaction_status == TransactionStatus.INERROR:
                slot.pg.execute("ROLLBACK")
                raise sqlite3.OperationalError(
                    "the transaction had failed and was rolled back, not committed")
            slot.pg.execute(statement)
        except psycopg.Error as exc:
            raise _sqlite_error(exc) from exc
        finally:
            _POOL.release(slot)

    def commit(self):
        self._end("COMMIT")

    def rollback(self):
        self._end("ROLLBACK")

    @property
    def in_transaction(self) -> bool:
        return self._held is not None

    # sqlite3's `with conn:` is a transaction, not a close.
    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        self._end("ROLLBACK" if kind else "COMMIT")
        return False

    def close(self):
        # sqlite3 discards what a closed connection had not committed.
        self._end("ROLLBACK")

    def __del__(self):
        try:
            if self._held is not None:
                self._end("ROLLBACK")
        except Exception:  # noqa: BLE001 - a collector cannot report
            pass

    # ------------------------------------------------------- statements

    def _index_columns(self, slot: _Slot, table: str) -> tuple:
        """The columns of the table's primary key (or first unique index):
        what an INSERT OR REPLACE conflicts on."""
        cached = _KEYS.get((self.schema, table))
        if cached is not None:
            return cached
        rows = slot.pg.execute(
            "SELECT i.indexrelid, a.attname FROM pg_index i JOIN pg_attribute a"
            " ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)"
            " WHERE i.indrelid = %s::regclass AND (i.indisprimary OR i.indisunique)"
            " ORDER BY i.indisprimary DESC, i.indexrelid",
            (f'"{self.schema}".{table.lower()}',)).fetchall()
        first = rows[0][0] if rows else None
        key = tuple(r[1] for r in rows if r[0] == first)
        if key:
            _KEYS[(self.schema, table)] = key
        return key

    def _identity(self, slot: _Slot, table: str) -> str:
        cached = _IDENTITY.get((self.schema, table))
        if cached is not None:
            return cached
        rows = slot.pg.execute(
            "SELECT column_name, is_identity FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND table_name = %s",
            (table.lower(),)).fetchall()
        found = next((r[0] for r in rows if r[1] == "YES"), "")
        if rows:  # only a table that exists is remembered
            _IDENTITY[(self.schema, table)] = found
        return found

    def _name_columns(self, slot: _Slot, sql: str, table: str, columns: tuple):
        """An INSERT with no column list gets the table's own, in order."""
        if columns:
            return sql, columns
        columns = tuple(r[0] for r in slot.pg.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema ="
            " current_schema() AND table_name = %s ORDER BY ordinal_position",
            (table.lower(),)).fetchall())
        sql = re.sub(r"(INSERT\s+INTO\s+" + re.escape(table) + r")\s+VALUES",
                     r"\1 (" + ", ".join(columns) + ") VALUES", sql, count=1, flags=re.I)
        return sql, columns

    def _replace(self, slot: _Slot, sql: str, table: str, columns: tuple) -> str:
        """SQLite's INSERT OR REPLACE as an upsert on the table's key."""
        sql, columns = self._name_columns(slot, sql, table, columns)
        key = self._index_columns(slot, table)
        if not key:
            return sql
        updates = [c for c in columns if c not in key]
        target = ", ".join(key)
        # The target gets an alias, so a table that is itself called
        # `excluded` (local news has one) cannot collide with EXCLUDED.
        sql = re.sub(r"(INSERT\s+INTO\s+" + re.escape(table) + r")(\s*\()",
                     r"\1 AS fam_row\2", sql, count=1, flags=re.I)
        if not updates:
            return sql.rstrip().rstrip(";") + f" ON CONFLICT ({target}) DO NOTHING"
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in updates)
        return sql.rstrip().rstrip(";") + f" ON CONFLICT ({target}) DO UPDATE SET {sets}"

    def _run(self, slot: _Slot, sql: str, pg_sql: str, kind: str, table: str,
             columns: tuple, args, many: bool = False) -> Cursor:
        import psycopg

        try:
            if kind == "replace":
                pg_sql = self._replace(slot, pg_sql, table, columns)
            if many:
                with slot.pg.cursor() as cur:
                    cur.executemany(pg_sql, args)
                    return Cursor(rowcount=cur.rowcount)
            returning = False
            into = re.match(r"\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+(\w+)", sql, re.I)
            if into and not re.search(r"\bRETURNING\b", pg_sql, re.I):
                ident = self._identity(slot, into.group(1))
                if ident:
                    pg_sql = pg_sql.rstrip().rstrip(";") + f" RETURNING {ident}"
                    returning = True
            out = Cursor.read(slot.pg.execute(pg_sql, args), returning)
            made = _CREATE_TABLE.match(sql)
            if made:
                self._float_minutes(slot, made.group(1))
            return out
        except psycopg.Error as exc:
            raise _sqlite_error(exc) from exc

    def _float_minutes(self, slot: _Slot, table: str) -> None:
        """A `minutes` column made BIGINT before §332 becomes DOUBLE PRECISION.

        Asked each time a store says CREATE TABLE IF NOT EXISTS, which is how
        every store opens; once per table per process, and a catalogue read
        unless there is something to change. Whole lengths keep their values."""
        if (self.schema, table) in _FLOAT_MINUTES:
            return
        found = slot.pg.execute(
            "SELECT data_type FROM information_schema.columns WHERE table_schema ="
            " current_schema() AND table_name = %s AND column_name = 'minutes'",
            (table.lower(),)).fetchone()
        if found and found[0] in ("bigint", "integer", "smallint"):
            slot.pg.execute(f"ALTER TABLE {table} ALTER COLUMN minutes TYPE DOUBLE PRECISION")
        _FLOAT_MINUTES.add((self.schema, table))

    def _statement(self, sql: str, params, many: bool = False) -> Cursor:
        import psycopg

        named = (bool(params) and isinstance(params[0], dict)) if many else isinstance(params, dict)
        pg_sql, kind, table, columns = translate(sql, named)
        if kind == "skip":
            return Cursor()
        verb = _verb(sql)
        if verb == "BEGIN":
            self._begin()
            return Cursor()
        if verb in ("COMMIT", "ROLLBACK"):
            self._end(verb)
            return Cursor()
        if many:
            args = [p if isinstance(p, dict) else tuple(p) for p in params]
        else:
            args = params if isinstance(params, dict) else tuple(params or ())
        write = verb in _WRITES

        if self._held is None and not write:
            slot = _POOL.acquire(self.schema)
            try:
                return self._run(slot, sql, pg_sql, kind, table, columns, args, many)
            finally:
                _POOL.release(slot)

        if self._held is None and (not self._implicit or verb not in _DML):
            # A write on its own: its own transaction, under the store's lock,
            # so ids are committed in the order they were handed out.
            slot = _POOL.acquire(self.schema)
            try:
                self._lock(slot)
                out = self._run(slot, sql, pg_sql, kind, table, columns, args, many)
                try:
                    slot.pg.execute("COMMIT")
                except psycopg.Error as exc:
                    raise _sqlite_error(exc) from exc
                return out
            finally:
                _POOL.release(slot)  # rolls back whatever did not commit

        if self._held is None:
            self._begin()  # sqlite3's implicit transaction, until commit
        slot = self._held
        if not write:
            return self._run(slot, sql, pg_sql, kind, table, columns, args, many)
        # A failed write is undone alone and the transaction carries on, as in
        # SQLite; Postgres would otherwise abandon all of it.
        try:
            slot.pg.execute("SAVEPOINT fam_statement")
        except psycopg.Error as exc:
            raise _sqlite_error(exc) from exc
        try:
            out = self._run(slot, sql, pg_sql, kind, table, columns, args, many)
        except Exception:
            try:
                slot.pg.execute("ROLLBACK TO SAVEPOINT fam_statement")
            except psycopg.Error:
                pass
            raise
        try:
            slot.pg.execute("RELEASE SAVEPOINT fam_statement")
        except psycopg.Error as exc:
            raise _sqlite_error(exc) from exc
        return out

    def execute(self, sql, params=()):
        return self._statement(sql, params)

    def executemany(self, sql, seq):
        return self._statement(sql, list(seq), many=True)

    def executescript(self, script: str):
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)
        return Cursor()


def connect(path, *args, **kwargs):
    """`sqlite3.connect(path, ...)`, or the same store in Postgres."""
    dsn = url()
    path = str(path)
    if not dsn or path == ":memory:" or path.startswith("file:"):
        return sqlite3.connect(path, *args, **kwargs)
    check_staging_address(dsn)
    # sqlite3's default isolation_level is "" (implicit transactions); the
    # stores that pass None asked for autocommit.
    isolation = kwargs.get("isolation_level", args[1] if len(args) > 1 else "")
    schema = schema_for(path)
    _DIRS.setdefault(schema, os.path.dirname(os.path.abspath(path)))
    return Connection(schema, implicit=isolation is not None)


#: One process-wide lock for switching a SQLite file into WAL (§721).
_WAL_LOCK = threading.Lock()
#: How many times a switch refused as "locked" is tried, and the first wait.
WAL_TRIES = 6
WAL_FIRST_WAIT = 0.02


def use_wal(conn) -> None:
    """Put a SQLite store in WAL mode, safely from any number of threads.

    `PRAGMA journal_mode=WAL` on every connection was the pattern, and on a
    brand-new file the switch needs an exclusive lock that SQLite may refuse
    at once with "database is locked" - without waiting out the connection's
    timeout - when another connection opened in the same instant. Two threads
    opening the agents' store together failed that way on CI (§721). WAL is
    kept in the file, so it is read first (a read needs no exclusive lock)
    and switched only when it is not already on: under one lock for the
    process, retried briefly when refused. Postgres connections have no
    journal mode and are left alone."""
    if not isinstance(conn, sqlite3.Connection):
        return
    try:
        row = conn.execute("PRAGMA journal_mode").fetchone()
        if row and str(row[0]).lower() == "wal":
            return
    except sqlite3.OperationalError:
        pass                      # asked again under the lock below
    with _WAL_LOCK:
        wait = WAL_FIRST_WAIT
        for attempt in range(WAL_TRIES):
            try:
                row = conn.execute("PRAGMA journal_mode").fetchone()
                if row and str(row[0]).lower() == "wal":
                    return
                conn.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or attempt == WAL_TRIES - 1:
                    raise
                time.sleep(wait)
                wait *= 2


def close_all() -> int:
    """Close every Postgres connection this process holds: the idle ones
    now, and each one a thread still holds when it gives it back (§604).

    `tests/conftest.py` calls this after each test. Returns how many were
    closed or will be."""
    return _POOL.close_all()


def drop_schemas_under(directory: str) -> int:
    """Drop the schemas of every store opened under `directory`, and forget
    what this process remembered about them. How many were dropped.

    For the test suite (§604): each test makes its stores in a directory of
    its own, about fifteen schemas a test, and a run of seven thousand tests
    left a hundred thousand of them - so everything that walks the catalogue
    (the health check's sizes, `pg_database_size`) got slower test by test.
    A schema a live `Connection` still names is kept: something can still
    use it. Never raises: one a straggling thread locks is left behind."""
    if not enabled():
        return 0
    import psycopg

    root = os.path.abspath(str(directory))
    with _LIVE_LOCK:
        # A store something still holds - a module reloaded inside a test
        # keeps its stores for the rest of the run - keeps its schema.
        held = {conn.schema for conn in list(_LIVE)}
    names = sorted(s for s, d in list(_DIRS.items())
                   if (d == root or d.startswith(root + os.sep)) and s not in held)
    if not names:
        return 0
    dropped = 0
    try:
        slot = _POOL.acquire(None)
    except (sqlite3.Error, psycopg.Error, DatabaseRefused):
        return 0
    try:
        # Briefly: a lock held past this is a thread the test left running.
        slot.pg.execute("SET lock_timeout = '2s'")
        for name in names:
            try:
                slot.pg.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
                dropped += 1
            except psycopg.Error as exc:
                log.warning("left schema %s: %s", name, exc)
                continue
            _forget_schema(name)
        slot.pg.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
        slot.schema = None
    except psycopg.Error:
        pass  # the pool throws a broken connection away on release
    finally:
        _POOL.release(slot)
    return dropped


def drop_schema(path: str) -> bool:
    """Drop one store's schema and everything in it - for a store that no
    longer lives here (`gdelt.drop_database_copy`, §763). True when dropped.
    The caller answers for nothing reading it; never raises."""
    if not enabled():
        return False
    import psycopg

    name = schema_for(path)
    try:
        slot = _POOL.acquire(None)
    except (sqlite3.Error, psycopg.Error, DatabaseRefused):
        return False
    try:
        slot.pg.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
        slot.schema = None
    except psycopg.Error as exc:
        log.warning("left schema %s: %s", name, exc)
        return False
    finally:
        _POOL.release(slot)
    _forget_schema(name)
    return True


def _forget_schema(name: str) -> None:
    _DIRS.pop(name, None)
    _SCHEMAS.discard(name)
    _CREATED.discard(name)
    for memo in (_KEYS, _IDENTITY):
        for key in [k for k in memo if k[0] == name]:
            memo.pop(key, None)
    for key in [k for k in _FLOAT_MINUTES if k[0] == name]:
        _FLOAT_MINUTES.discard(key)


def has_tables(path: str) -> bool:
    """Whether a store has been created yet: its file, or its schema."""
    if not enabled():
        return os.path.exists(str(path))
    schema = schema_for(path)
    if schema in _CREATED:
        return True  # tables are never dropped, so a yes is kept
    import psycopg

    try:
        slot = _POOL.acquire(None)
    except (sqlite3.Error, psycopg.Error, DatabaseRefused):
        return False
    try:
        found = bool(slot.pg.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = %s LIMIT 1",
            (schema,)).fetchone())
    except psycopg.Error:
        return False
    finally:
        _POOL.release(slot)
    if found:
        _CREATED.add(schema)
    return found


#: (when, result) of the last probe, so a busy health check asks once a while.
_PROBED: list = [0.0, None]
PROBE_SECONDS = 10.0


def probe() -> dict:
    """A real query, not a configuration read (verify-not-inspect): whether
    the database answers, how fast, and whether this role may create tables."""
    now = time.monotonic()
    if _PROBED[1] is not None and now - _PROBED[0] < PROBE_SECONDS:
        return _PROBED[1]
    started = time.monotonic()
    try:
        slot = _POOL.acquire(None)
        try:
            can_create = bool(slot.pg.execute(
                "SELECT has_database_privilege(current_database(), 'CREATE')").fetchone()[0])
        finally:
            _POOL.release(slot)
        result = {"reachable": True, "can_create": can_create,
                  "ms": round((time.monotonic() - started) * 1000, 1)}
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        result = {"reachable": False, "error": str(exc)[:200]}
    _PROBED[:] = [now, result]
    return result


#: (when, result) of the last size reading: summing every relation walks the
#: catalogue, so a busy health check measures once every five minutes.
_SIZED: list = [0.0, None]
SIZE_SECONDS = 300.0

_SCHEMA_SIZES = (
    "SELECT n.nspname, COALESCE(SUM(pg_total_relation_size(c.oid)), 0)"
    " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
    " WHERE c.relkind IN ('r', 'm')"
    " AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
    " AND n.nspname NOT LIKE 'pg_toast%'"
    " GROUP BY n.nspname")


#: How many tables `sizes()` names (§763).
TABLES_REPORTED = 15

_TABLE_SIZES = (
    "SELECT schemaname, relname, pg_total_relation_size(relid),"
    " n_live_tup, n_dead_tup FROM pg_stat_user_tables"
    " ORDER BY pg_total_relation_size(relid) DESC LIMIT %d" % TABLES_REPORTED)


def _table_rows(rows) -> list:
    """`_TABLE_SIZES` as health reports it. `dead_pct` is the share of a
    table's rows that are deleted but still on disk: a high one on a big
    table is space `tools/db_compact.py` can hand back."""
    out = []
    for schema, table, size, live, dead in rows:
        live, dead = int(live or 0), int(dead or 0)
        out.append({"store": str(schema), "table": str(table),
                    "mb": round(int(size or 0) / 1048576, 1),
                    "rows": live, "dead_rows": dead,
                    "dead_pct": round(100.0 * dead / (live + dead), 1)
                    if live + dead else 0.0})
    return out


def sizes() -> dict:
    """What the database holds, as the database measures it (§252): the
    whole database, and each schema - one per store - with its indexes and
    TOAST. For `/api/health`, so a plan is chosen from real numbers."""
    now = time.monotonic()
    if _SIZED[1] is not None and now - _SIZED[0] < SIZE_SECONDS:
        return _SIZED[1]
    try:
        slot = _POOL.acquire(None)
        try:
            total = int(slot.pg.execute(
                "SELECT pg_database_size(current_database())").fetchone()[0])
            rows = slot.pg.execute(_SCHEMA_SIZES).fetchall()
            tables = slot.pg.execute(_TABLE_SIZES).fetchall()
        finally:
            _POOL.release(slot)
        result = {"total_bytes": total,
                  "schemas": {str(r[0]): int(r[1]) for r in rows},
                  "tables": _table_rows(tables)}
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        result = {"error": str(exc)[:200]}
    _SIZED[:] = [now, result]
    return result


def allow_empty() -> bool:
    """`DATABASE_ALLOW_EMPTY=1`: start on a Postgres that holds none of the
    accounts on the disk, on purpose (§254) - a staging database meant to
    start clean. Never the default: an empty database beside a full disk is
    what a copy that never ran looks like."""
    return (os.environ.get("DATABASE_ALLOW_EMPTY") or "").strip().lower() in (
        "1", "true", "yes", "on")


def _read_only(path: str) -> sqlite3.Connection:
    """The file as it stands, with nothing written beside it: `mode=ro` alone
    still creates `-wal`/`-shm` files next to a WAL database. `immutable`
    reads the last checkpoint - right here, where nothing writes the file
    while the stores live in Postgres."""
    return sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True, timeout=2.0)


def file_has_rows(path: str) -> Optional[bool]:
    """Whether the SQLite file at `path` holds any row in any table, read
    without writing to it. None when there is no such file or it cannot be
    read - which the caller treats as nothing to compare."""
    if not path or not os.path.isfile(path):
        return None
    try:
        conn = _read_only(path)
        try:
            names = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%'")]
            return any(conn.execute(f'SELECT 1 FROM "{n}" LIMIT 1').fetchone()
                       for n in names)
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def schema_has_rows(schema: str) -> bool:
    """Whether any table in this store's Postgres schema holds a row."""
    slot = _POOL.acquire(None)
    try:
        names = [r[0] for r in slot.pg.execute(
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = %s AND table_type = 'BASE TABLE'",
            (schema,)).fetchall()]
        return any(slot.pg.execute(f'SELECT 1 FROM "{schema}"."{n}" LIMIT 1').fetchone()
                   for n in names)
    finally:
        _POOL.release(slot)


#: How many of the disk's accounts are looked for in Postgres.
ACCOUNT_SAMPLE = 200


def accounts_missing(path: str, schema: str) -> bool:
    """True when the disk's `accounts` table has accounts and *none* of them
    (up to ACCOUNT_SAMPLE) is in Postgres (§254).

    By identity, not emptiness: a server pointed at an uncopied database
    fills its schema within one request - a session for every visitor, an
    account for anyone who signs up - so "any row" stops meaning "copied"
    at once. And not one account either: any one of them may be deleted
    later, which a deployment must allow; all of them gone is the copy that
    never ran."""
    if not path or not os.path.isfile(path):
        return False
    try:
        conn = _read_only(path)
        try:
            ids = [r[0] for r in conn.execute(
                f"SELECT user_id FROM accounts ORDER BY created LIMIT {ACCOUNT_SAMPLE}")]
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    if not ids:
        return False
    slot = _POOL.acquire(None)
    try:
        present = slot.pg.execute(
            "SELECT 1 FROM information_schema.tables"
            " WHERE table_schema = %s AND table_name = 'accounts'", (schema,)).fetchone()
        if not present:
            return True
        found = slot.pg.execute(
            f'SELECT COUNT(*) FROM "{schema}".accounts WHERE user_id = ANY(%s)',
            (ids,)).fetchone()[0]
    finally:
        _POOL.release(slot)
    return int(found) == 0


def uncopied(stores) -> list[str]:
    """The names of the stores - `(name, path, schema)` - whose file on the
    disk holds rows while their Postgres schema holds none (§254).

    What `DATABASE_URL` set before `tools/sqlite_to_postgres.py --yes` looks
    like: the server finds empty schemas, makes its tables, and every
    listener's account seems gone - though the file beside it is untouched.
    """
    found = []
    for name, path, schema in stores:
        if file_has_rows(path) and not schema_has_rows(schema):
            found.append(name)
    return found


def report() -> dict:
    """For `/api/health`: where the stores live, never the address itself."""
    if not enabled():
        return {"backend": "sqlite"}
    try:
        private = all(_resolves_private(h) for h, _ in addresses(url()))
    except DatabaseRefused:
        private = False
    return {"backend": "postgres", "private": private,
            "connections_opened": _OPENED[0], "pool": _POOL.stats(),
            "waits": waits_report(), **probe()}


def server_connections() -> Optional[dict]:
    """Who holds connections on the database server, for Keith (§574):
    every client connection by state (`active`, `idle`, ...), how many are
    FAM's (`APPLICATION_NAME`) and how many of those sit idle, the server's
    `max_connections`, and this process's pool. None without Postgres, or
    when the server does not answer. Reads only; never raises."""
    if not enabled():
        return None
    try:
        slot = _POOL.acquire(None)
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the database's connections: %s", exc)
        return None
    try:
        rows = slot.pg.execute(
            "SELECT COALESCE(state, 'unknown'), application_name = %s, count(*)"
            " FROM pg_stat_activity WHERE datname = current_database()"
            " AND backend_type = 'client backend' GROUP BY 1, 2",
            (APPLICATION_NAME,)).fetchall()
        limit = slot.pg.execute("SHOW max_connections").fetchone()[0]
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the database's connections: %s", exc)
        return None
    finally:
        _POOL.release(slot)
    by_state: dict = {}
    fam = fam_idle = 0
    for state, ours, n in rows:
        n = int(n)
        by_state[state] = by_state.get(state, 0) + n
        if ours:
            fam += n
            if state == "idle":
                fam_idle += n
    return {"total": sum(by_state.values()), "by_state": by_state,
            "fam": fam, "fam_idle": fam_idle, "others": sum(by_state.values()) - fam,
            "max_connections": int(limit), "pool": _POOL.stats()}
