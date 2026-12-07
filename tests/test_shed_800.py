"""§800: what one launch costs, kept and limited.

* A saturated server turns a new read away at once, in the "slow down"
  the apps already honour (429, `X-FAM-Refused-By: pace`, `Retry-After`),
  instead of queuing it behind everyone else's.
* Each route is charged the processor it used (`request_times`).
* A listener's history reads are kept until they do something new.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import request_times  # noqa: E402
import topics as T  # noqa: E402


def _scope(path="/api/v1/myfam", token="tok"):
    return {"type": "http", "method": "GET", "path": path, "query_string": b"",
            "headers": [(b"authorization", f"Bearer {token}".encode())]}


def _run(scope, inner):
    async def go():
        sent = []

        async def receive():
            return {"type": "http.request", "body": b""}

        async def send(m):
            sent.append(m)
        await appmod.coalesce_reads(inner)(scope, receive, send)
        return sent
    return asyncio.run(go())


def _inner(calls):
    async def inner(scope, receive, send):
        calls.append(scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"page"})
    return inner


def test_a_saturated_server_says_slow_down_at_once(monkeypatch):
    monkeypatch.setattr(appmod, "_saturated", lambda: "request-threads")
    before = appmod._SHED["count"]  # noqa: SLF001
    calls = []
    sent = _run(_scope(), _inner(calls))
    assert calls == []
    start = sent[0]
    assert start["status"] == 429
    headers = dict(start["headers"])
    assert headers[b"x-fam-refused-by"] == b"pace"
    assert int(headers[b"retry-after"]) >= 1
    assert b"Slow down" in sent[1]["body"]
    assert appmod._SHED["count"] == before + 1  # noqa: SLF001


def test_an_idle_server_serves(monkeypatch):
    assert appmod._saturated() == ""  # noqa: SLF001
    calls = []
    sent = _run(_scope(), _inner(calls))
    assert calls == ["/api/v1/myfam"] and sent[0]["status"] == 200


def test_only_the_shared_reads_are_ever_turned_away(monkeypatch):
    monkeypatch.setattr(appmod, "_saturated", lambda: "reads")
    for path in ("/api/v1/script", "/api/health", "/api/alive", "/api/v1/audio"):
        calls = []
        _run(_scope(path), _inner(calls))
        assert calls == [path], path


def test_the_apps_wait_and_ask_again_on_a_pace_refusal():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    swift = open(os.path.join(root, "ios/FAM/FAM/API.swift")).read()
    assert 'by == "pace"' in swift and "Retry-After" in swift
    web = open(os.path.join(root, "static/index.html")).read()
    assert 'res.headers.get("X-FAM-Refused-By") === "pace"' in web


def test_each_route_is_charged_its_processor():
    request_times.reset()
    token = request_times.begin("GET", "/api/heavy")
    end = time.process_time() + 0.03
    while time.process_time() < end:
        pass
    request_times.end(token, 200, "/api/heavy")
    token = request_times.begin("GET", "/api/light")
    request_times.end(token, 200, "/api/light")
    cpu = request_times.report()["cpu"]
    by = {r["route"]: r for r in cpu["heaviest_routes"]}
    assert by["GET /api/heavy"]["cpu_total_ms"] >= 25
    assert by["GET /api/light"]["cpu_total_ms"] < by["GET /api/heavy"]["cpu_total_ms"]
    assert cpu["heaviest_routes"][0]["route"] == "GET /api/heavy"
    request_times.reset()


def test_a_listeners_reads_are_kept_until_they_do_something(tmp_path, monkeypatch):
    store = T.EventStore(str(tmp_path / "events.db"))
    store.record(T.Event("ann", "play", "t1", "the Fed", (), time.time() - 60))
    reads = []
    real = T.EventStore.for_user.__wrapped__
    monkeypatch.setattr(T.EventStore, "for_user",
                        T._per_listener(lambda self, u, *a, **k: reads.append(u) or real(self, u, *a, **k)))  # noqa: SLF001
    assert len(store.for_user("ann")) == 1
    assert len(store.for_user("ann")) == 1 and reads == ["ann"]
    # Somebody else's listening leaves ann's kept read alone.
    store.record(T.Event("bob", "play", "t2", "the Lakers", (), time.time()))
    store.for_user("ann")
    assert reads == ["ann"]
    # Her own drops it at once.
    store.record(T.Event("ann", "complete", "t1", "the Fed", (), time.time()))
    assert len(store.for_user("ann")) == 2 and reads == ["ann", "ann"]
    # A copy: editing the answer edits nothing kept.
    store.for_user("ann").clear()
    assert len(store.for_user("ann")) == 2


def test_a_kept_read_lasts_a_minute_at_most(tmp_path, monkeypatch):
    store = T.EventStore(str(tmp_path / "events.db"))
    store.record(T.Event("ann", "play", "t1", "the Fed", (), time.time() - 60))
    store.for_user("ann")
    monkeypatch.setattr(T, "LISTENER_READ_SECONDS", 0.0)
    # Written behind this process's back (another instance): seen at once
    # once the kept read is past its time.
    store._conn().execute(  # noqa: SLF001
        "INSERT INTO events (user_id, kind, topic_id, text, tags, at, thread, section, algo)"
        " VALUES ('ann', 'play', 't9', 'x', '', ?, '', '', '')", (time.time(),))
    assert len(store.for_user("ann")) == 2
