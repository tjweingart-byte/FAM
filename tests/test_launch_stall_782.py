"""§782: the app opened on blank screens because the server stopped answering.

The owner's recording (12.5) showed every picture blank, Explore on its
loading line, "Your playlists could not load" and an empty yourFAM; Render's
log for the same minute has no answered request for over two minutes, and
gaps of fifteen and thirty seconds inside single requests - the statement
limit and the wait for a free connection. Reproduced on Postgres: with one
store's writer lock held, a page of pictures (each minting a session, a
write under the accounts lock) took every request thread and connection, and
a read that noted the listener's visit waited ten seconds on the social
store's lock.

What is pinned here: a picture is given no identity and is read once; a
playlist's pictures are one read for six lengths; a visit is noted once a
minute and never waited for; a slow wait is recorded with who held what;
every request is timed by route; Pick up's reads are off the loop.
"""
from __future__ import annotations

import asyncio
import inspect
import os
import sqlite3
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import db  # noqa: E402
import picture_cache  # noqa: E402
import request_times  # noqa: E402
import social as social_mod  # noqa: E402
from cache import SqliteScriptCache  # noqa: E402

needs_postgres = pytest.mark.skipif(not db.enabled(),
                                    reason="no DATABASE_URL (CI's Postgres job sets one)")


@pytest.fixture(autouse=True)
def _clean():
    picture_cache.forget()
    request_times.reset()
    yield
    picture_cache.forget()
    request_times.reset()


# --- a picture is nobody's data ----------------------------------------------

def test_a_picture_is_given_no_session(monkeypatch):
    minted, read = [], []
    real_new, real_for = appmod.ACCOUNTS.new_session, appmod.ACCOUNTS.listener_for
    monkeypatch.setattr(appmod.ACCOUNTS, "new_session",
                        lambda *a, **k: (minted.append(1), real_new(*a, **k))[1])
    monkeypatch.setattr(appmod.ACCOUNTS, "listener_for",
                        lambda *a, **k: (read.append(1), real_for(*a, **k))[1])
    client = TestClient(appmod.app)
    for path in ("/api/thumb/sports?v=12", "/api/image/abc123.jpg"):
        res = client.get(path)
        assert "set-cookie" not in res.headers, path
    assert minted == [] and read == []
    # With a session already in the jar it is still not read for a picture.
    client.get("/api/auth/me")
    assert minted == [1]
    read.clear()
    client.get("/api/thumb/sports?v=12")
    assert read == []
    # Everything else is as it was: an API read without a session mints one.
    assert "set-cookie" in TestClient(appmod.app).get("/api/client-status").headers


def test_the_two_picture_handlers_read_no_listener():
    for handler in (appmod.thumb_image, appmod.stored_image):
        source = inspect.getsource(handler)
        assert "_listener(" not in source and "request" not in inspect.signature(handler).parameters


def test_a_pictures_bytes_are_read_once(monkeypatch):
    asked = []

    class Store:
        # The row as it is held (§800: bytes or a bucket pointer).
        def approved_blob(self, node_id):
            asked.append(node_id)
            return (b"webp-bytes", "image/webp") if node_id == "sports" else None

    monkeypatch.setattr(appmod.thumbnails_mod, "_exists", lambda: True)
    monkeypatch.setattr(appmod.thumbnails_mod, "store", lambda: Store())
    client = TestClient(appmod.app)
    for _ in range(3):
        res = client.get("/api/thumb/sports?v=7")
        assert res.status_code == 200 and res.content == b"webp-bytes"
        assert "immutable" in res.headers["cache-control"]
    assert asked == ["sports"]
    # Another version is another picture; no version asks the store each time.
    client.get("/api/thumb/sports?v=8")
    client.get("/api/thumb/sports")
    client.get("/api/thumb/sports")
    assert asked == ["sports"] * 4
    # A picture that is not there is a 404, remembered briefly.
    assert client.get("/api/thumb/nothing?v=1").status_code == 404
    assert client.get("/api/thumb/nothing?v=1").status_code == 404
    assert asked.count("nothing") == 1


def test_the_picture_cache_is_bounded_and_forgets(monkeypatch):
    monkeypatch.setenv("PICTURE_CACHE_MB", "1")
    reads = []

    def reader(name, size):
        return lambda: (reads.append(name), (b"x" * size, "image/jpeg"))[1]

    for i in range(12):
        picture_cache.get(("t", i), reader(i, 100_000))
    report = picture_cache.report()
    assert report["mb"] <= 1.0 and report["pictures"] < 12
    # The newest is kept, the oldest went.
    picture_cache.get(("t", 11), reader(11, 100_000))
    picture_cache.get(("t", 0), reader(0, 100_000))
    assert reads.count(11) == 1 and reads.count(0) == 2
    # One picture is never most of the room.
    picture_cache.get(("big",), reader("big", 600_000))
    picture_cache.get(("big",), reader("big", 600_000))
    assert reads.count("big") == 2
    # A kept answer ages out.
    monkeypatch.setattr(picture_cache, "KEEP_SECONDS", 0.0)
    picture_cache.get(("t", 11), reader(11, 100_000))
    assert reads.count(11) == 2
    picture_cache.forget()
    assert picture_cache.report()["pictures"] == 0
    monkeypatch.setenv("PICTURE_CACHE_MB", "0")
    picture_cache.get(("off",), reader("off", 10))
    picture_cache.get(("off",), reader("off", 10))
    assert reads.count("off") == 2


# --- a playlist's pictures: one read for six lengths -------------------------

class _CountingCache(SqliteScriptCache):
    def __init__(self, path):
        super().__init__(path)
        self.many, self.pairs = 0, 0

    def rows_many(self, keys):
        self.many += 1
        return super().rows_many(keys)

    def category_pair(self, key):
        self.pairs += 1
        return super().category_pair(key)


def test_a_question_written_at_no_length_is_one_read(tmp_path, monkeypatch):
    cache = _CountingCache(str(tmp_path / "c.db"))
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache)
    appmod._ANY_LENGTH_MEMO.clear()
    assert appmod._written_category_any("the history of the lighthouse") == ""
    assert (cache.many, cache.pairs) == (1, 0)
    # And it is remembered: a second card of the same question reads nothing.
    assert appmod._written_category_any("the history of the lighthouse") == ""
    assert (cache.many, cache.pairs) == (1, 0)


def test_a_written_question_is_found_at_whatever_length(tmp_path, monkeypatch):
    cache = _CountingCache(str(tmp_path / "c.db"))
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache)
    appmod._ANY_LENGTH_MEMO.clear()
    query = "why the tide comes in twice a day"
    key = appmod._browse_key(query, 3)
    assert key
    cache.put(key, ["The moon pulls the sea."], 3600, query, minutes=3,
              category="Science")
    assert key in appmod._written_keys_any(query)
    # Exactly what asking each length alone answered (§751).
    old = ""
    for at in appmod.STARTUP_LENGTHS:
        old = appmod._written_category(query, at)
        if old:
            break
    assert appmod._written_category_any(query) == old
    assert cache.many >= 1 and cache.pairs >= 1


def test_the_keys_are_the_browse_keys_and_say_nothing_in_the_log(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", SqliteScriptCache(str(tmp_path / "c.db")))
    appmod._ANY_LENGTH_MEMO.clear()
    with caplog.at_level("INFO", logger="script_generator"):
        appmod._written_category_any("a question nobody has asked before 781")
        appmod._today_title("a playlist's prompt for today 781", 1.5)
        appmod._today_hook("a playlist's prompt for today 781", 1.5)
        appmod._today_key("a playlist's prompt for today 781", 1.5)
    assert not [r for r in caplog.records if "SEARCH" in r.getMessage()]
    # The same key the writer's path derives.
    plan = appmod._validated_plan("a playlist's prompt for today 781", 1.5)
    assert appmod._today_key("a playlist's prompt for today 781", 1.5) == appmod._episode_key(plan)


def test_a_cache_with_no_batch_read_is_asked_as_before(monkeypatch):
    class Bare:
        def category_pair(self, key):
            return "", ""

    monkeypatch.setattr(appmod, "SCRIPT_CACHE", Bare())
    keys = appmod._written_keys_any("something asked of a plain cache")
    assert len(keys) == len(set(keys)) == len(appmod.STARTUP_LENGTHS)


# --- a visit is noted once a minute, and never waited for --------------------

class _Counting:
    def __init__(self, conn, seen):
        self.conn, self.seen = conn, seen

    def execute(self, sql, *args):
        if "INSERT INTO people" in sql:
            self.seen.append(sql)
        return self.conn.execute(sql, *args)

    def __getattr__(self, name):
        if name == "execute_if_free":
            raise AttributeError(name)
        return getattr(self.conn, name)


def test_a_visit_is_written_once_a_minute(tmp_path, monkeypatch):
    store = social_mod.SocialStore(str(tmp_path / "s.db"))
    writes: list = []
    real = store._conn
    monkeypatch.setattr(store, "_conn", lambda: _Counting(real(), writes))
    store.seen("ann")
    store.seen("ann")
    store.seen("ann")
    assert len(writes) == 1
    assert store.person("ann")["known"] is True
    store.seen("bob")
    assert len(writes) == 2
    # A minute on, it is written again.
    with social_mod._SEEN_LOCK:
        social_mod._SEEN_AT[(store.path, "ann")] -= social_mod.SEEN_EVERY_SECONDS + 1
    store.seen("ann")
    assert len(writes) == 3
    # A stated time is always written (a play's own, a test's).
    store.seen("ann", at=time.time())
    assert len(writes) == 4
    # Erased, the next visit writes the row again at once.
    store.forget("ann")
    store.seen("ann")
    assert len(writes) == 5 and store.person("ann")["known"] is True


def test_a_visit_that_could_not_be_written_is_tried_again(tmp_path, monkeypatch):
    store = social_mod.SocialStore(str(tmp_path / "s.db"))

    class Busy:
        def __init__(self, conn):
            self.conn = conn

        def execute_if_free(self, sql, params=()):
            return False

        def __getattr__(self, name):
            return getattr(self.conn, name)

    real = store._conn
    monkeypatch.setattr(store, "_conn", lambda: Busy(real()))
    store.seen("cy")
    assert (store.path, "cy") not in social_mod._SEEN_AT
    monkeypatch.setattr(store, "_conn", real)
    store.seen("cy")
    assert store.person("cy")["known"] is True


def test_the_feeds_impressions_are_never_waited_for():
    import topics

    source = inspect.getsource(topics.EventStore.record_impressions)
    assert "executemany_if_free" in source and "StoreBusy" in source


@needs_postgres
def test_a_write_that_never_waits_skips_a_held_store(tmp_path):
    import psycopg

    conn = db.connect(str(tmp_path / "busy.db"), isolation_level=None)
    conn.execute("CREATE TABLE IF NOT EXISTS t (n INTEGER)")
    assert conn.execute_if_free("INSERT INTO t (n) VALUES (?)", (1,)) is True
    other = psycopg.connect(db.url(), autocommit=True)
    try:
        other.execute("BEGIN")
        other.execute(conn._lock_sql)
        started = time.monotonic()
        assert conn.execute_if_free("INSERT INTO t (n) VALUES (?)", (2,)) is False
        assert conn.executemany_if_free("INSERT INTO t (n) VALUES (?)", [(3,), (4,)]) is False
        assert time.monotonic() - started < 2
        other.execute("ROLLBACK")
        assert conn.executemany_if_free("INSERT INTO t (n) VALUES (?)", [(3,), (4,)]) is True
    finally:
        other.close()
    assert [r[0] for r in conn.execute("SELECT n FROM t ORDER BY n").fetchall()] == [1, 3, 4]


@needs_postgres
def test_a_slow_wait_for_a_stores_lock_is_recorded(tmp_path, monkeypatch):
    import psycopg

    monkeypatch.setattr(db, "SLOW_WAIT_SECONDS", 0.2)
    conn = db.connect(str(tmp_path / "slow.db"), isolation_level=None)
    conn.execute("CREATE TABLE IF NOT EXISTS t (n INTEGER)")
    before = db.waits_report()["lock"]
    other = psycopg.connect(db.url(), autocommit=True)
    other.execute("BEGIN")
    other.execute(conn._lock_sql)
    threading.Timer(0.6, lambda: other.execute("ROLLBACK")).start()
    conn.execute("INSERT INTO t (n) VALUES (1)")
    other.close()
    report = db.waits_report()
    assert report["lock"] == before + 1
    last = report["recent"][-1]
    assert last["kind"] == "lock" and last["got_it"] is True and last["waited_s"] >= 0.2
    assert last["store"] == "slow" and "test_launch_stall_782.py" in last["waiter"]


# --- a slow wait says who held what ------------------------------------------

def test_a_wait_is_kept_with_its_holders_and_no_address(monkeypatch):
    before = dict(db.waits_report())
    db._note_wait("connection", "accounts_9112fb28", 30.0, False,
                  [{"store": "accounts", "held_s": 31.2, "background": False,
                    "thread": "AnyIO worker thread", "doing": "accounts.py:new_session:590"}])
    report = db.waits_report()
    assert report["connection"] == before["connection"] + 1
    assert report["failed"] == before["failed"] + 1
    last = report["recent"][-1]
    assert last["store"] == "accounts" and last["waited_s"] == 30.0 and last["got_it"] is False
    assert last["holders"][0]["doing"] == "accounts.py:new_session:590"
    # The store's name, never the schema's suffix or an address.
    assert "9112fb28" not in str(last)
    assert db._store_name("local_news_9112fb28") == "local_news" and db._store_name(None) == ""


def test_the_pool_times_a_wait_and_names_who_held_the_connections(monkeypatch):
    monkeypatch.setattr(db, "SLOW_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(db, "WAIT_SECONDS", 0.3)
    monkeypatch.setenv("DATABASE_MAX_CONNECTIONS", "2")
    pool = db._Pool()
    monkeypatch.setattr(pool, "_start_reaper", lambda: None)

    class FakePg:
        closed = False

        def execute(self, sql, *args):
            return None

        def close(self):
            self.closed = True

    def fake_open():
        slot = db._Slot(FakePg())
        with pool._cond:
            pool._all.add(slot)
        return slot

    monkeypatch.setattr(pool, "_open", fake_open)
    token = db._FOR_REQUEST.set(True)
    try:
        first, second = pool._take("accounts_ab12"), pool._take("social_ab12")
        first.schema, second.schema = "accounts_ab12", "social_ab12"
        before = db.waits_report()
        with pytest.raises(sqlite3.OperationalError, match="connections"):
            pool._take("mixes_ab12")
    finally:
        db._FOR_REQUEST.reset(token)
    report = db.waits_report()
    assert report["connection"] == before["connection"] + 1
    last = report["recent"][-1]
    assert last["got_it"] is False and last["store"] == "mixes" and last["for_request"] is True
    assert {h["store"] for h in last["holders"]} == {"accounts", "social"}
    assert all(h["held_s"] >= 0.0 for h in last["holders"])


def test_health_says_how_the_database_waited():
    source = inspect.getsource(db.report)
    assert "waits_report()" in source


# --- every request is timed --------------------------------------------------

def test_requests_are_timed_by_route_and_health_names_nobody():
    client = TestClient(appmod.app)
    client.get("/api/client-status")
    client.get("/api/thumb/sports?v=1")
    client.get("/api/thumb/world?v=1")
    report = request_times.report(limit=50)
    routes = {r["route"]: r for r in report["slowest_routes"]}
    assert routes["GET /api/client-status"]["count"] == 1
    # One row for the route, not one per picture.
    assert routes["GET /api/thumb/{node_id:path}"]["count"] == 2
    assert report["in_flight"] == 0
    body = client.get("/api/health").json()
    assert body["requests"]["slow_after_seconds"] == request_times.SLOW_SECONDS
    assert "slowest_routes" in body["requests"] and "pictures" in body
    assert "listener" not in str(body["requests"]) and "recent_slow" not in body["requests"]


def test_a_slow_request_is_kept_with_who_waited_for_the_admin_only(monkeypatch):
    monkeypatch.setattr(request_times, "SLOW_SECONDS", 0.0)
    token = request_times.begin("GET", "/api/mixes", "ios/1.0.0")
    assert request_times.report()["in_flight"] == 1
    assert request_times.admin_report()["in_flight"][0]["client"] == "ios/1.0.0"
    request_times.end(token, 200, "/api/mixes", "anon_someone")
    request_times.end(token, 200, "/api/mixes", "anon_someone")  # twice is once
    admin = request_times.admin_report()
    assert admin["recent_slow"][0]["listener"] == "anon_someone"
    assert admin["recent_slow"][0]["route"] == "GET /api/mixes"
    assert admin["routes"][0]["count"] == 1 and admin["routes"][0]["slow"] == 1
    assert "anon_someone" not in str(request_times.report())
    # The endpoint is an admin's.
    assert TestClient(appmod.app).get("/api/admin/requests").status_code == 404


def test_a_request_that_fails_is_counted():
    token = request_times.begin("GET", "/api/x/y/z/w")
    request_times.end(token, 0)
    row = request_times.admin_report()["routes"][0]
    assert row["route"] == "GET /api/x/y" and row["failed"] == 1


def test_an_app_says_what_its_launch_took(monkeypatch):
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    client = TestClient(appmod.app)
    res = client.post("/api/client/launch", headers={"X-FAM-Client": "ios/1.0.0"}, json={
        "total_ms": 1840,
        "steps": [{"name": "auth", "ms": 210, "ok": True},
                  {"name": "feed", "ms": 640, "ok": True, "from_kept": True},
                  {"name": "playlists", "ms": 9000000, "ok": False},
                  "not a step"]})
    assert res.status_code == 200 and res.json() == {"ok": True}
    kept = request_times.admin_report()["launches"][0]
    assert kept["total_ms"] == 1840 and kept["client"] == "ios/1.0.0" and kept["listener"]
    assert [s["name"] for s in kept["steps"]] == ["auth", "feed", "playlists"]
    assert kept["steps"][1]["from_kept"] is True and kept["steps"][2]["ms"] == 600_000
    summary = request_times.launches_report()
    assert summary == {"reported": 1, "median_ms": 1840, "p95_ms": 1840}
    # More than forty steps is refused, not kept.
    assert client.post("/api/client/launch", json={
        "total_ms": 1, "steps": [{"name": "x"}] * 41}).status_code == 422


# --- Pick up's reads are off the loop ----------------------------------------

def test_pick_up_reads_its_stores_on_a_request_thread():
    source = inspect.getsource(appmod.go_deeper)
    assert "run_in_threadpool(part_heard)" in source
    assert "run_in_threadpool(_blurbs_on_a_thread" in source
    assert "EVENTS.open_threads, user" in source and "run_in_threadpool(functools.partial(" in source
    # Nothing of the stores is called straight on the loop any more.
    body = source.split("def part_heard", 1)[1]
    loop_lines = [ln for ln in body.split("hidden, resume = await", 1)[1].splitlines()
                  if "SAVED.dismissed(" in ln or "SAVED.progress(" in ln]
    assert loop_lines == []


def test_a_blurb_that_waits_is_left_for_the_loop(monkeypatch):
    async def at_once(pipeline, query, minutes, context=""):
        return ("A title", "A line")

    async def waits(pipeline, query, minutes, context=""):
        await asyncio.sleep(0)
        return ("never", "here")

    async def breaks(pipeline, query, minutes, context=""):
        raise RuntimeError("no")

    rows = [{"query": "q", "minutes": 1.5}]
    monkeypatch.setattr(appmod, "_episode_blurb", at_once)
    assert appmod._blurbs_on_a_thread(object(), rows) == [("A title", "A line")]
    monkeypatch.setattr(appmod, "_episode_blurb", waits)
    assert appmod._blurbs_on_a_thread(object(), rows) == [None]
    monkeypatch.setattr(appmod, "_episode_blurb", breaks)
    assert appmod._blurbs_on_a_thread(object(), rows) == [None]


def test_pick_up_answers_as_it_did(monkeypatch):
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    body = TestClient(appmod.app).get("/api/godeeper").json()
    assert body == {"threads": [], "resume": [], "similar": []}
