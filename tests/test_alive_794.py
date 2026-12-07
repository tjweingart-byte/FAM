"""§794: `/api/alive` answers when the server is jammed.

On 12.7 production (familiarize.net) took every connection and answered
nothing for minutes, `/api/health` included: health reads every store on a
worker thread, so a server whose threads are all waiting cannot say so. The
phone said "No internet connection". `/api/alive` is answered on the event
loop from memory - no thread, no database, no identity - so the next jam
says what the requests in flight are waiting on.
"""
from __future__ import annotations

import asyncio
import os
import sys

import anyio.to_thread
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import db as db_mod  # noqa: E402


def test_alive_needs_no_thread_and_no_database(monkeypatch):
    def no_threads(*a, **k):
        raise AssertionError("/api/alive used a thread")

    monkeypatch.setattr(anyio.to_thread, "run_sync", no_threads)
    monkeypatch.setattr(asyncio.BaseEventLoop, "run_in_executor", no_threads)
    monkeypatch.setattr(db_mod, "connect", no_threads)
    res = TestClient(appmod.app).get("/api/alive")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "alive"
    assert {"in_flight", "oldest_in_flight_seconds"} <= set(body["requests"])
    assert set(body["threads"]) == {"request_threads", "worker_threads"}
    assert "max" in body["threads"]["request_threads"]
    assert "top" in body["slow_stacks"]
    assert "commit" in body["build"]


def test_alive_mints_no_session():
    res = TestClient(appmod.app).get("/api/alive")
    assert "set-cookie" not in {k.lower() for k in res.headers}
    assert "/api/alive" in appmod.MACHINE_PATHS
    assert "/api/alive" in appmod.WAITLIST_OPEN_PATHS


# -- a re-ask while the first is building shares its build ------------------

def _scope(path="/api/v1/myfam", token="tok", query=b"minutes=1.5"):
    return {"type": "http", "method": "GET", "path": path, "query_string": query,
            "headers": [(b"authorization", f"Bearer {token}".encode())]}


def _run_two(inner, first, second):
    async def go():
        wrapped = appmod.coalesce_reads(inner)
        sent = ([], [])

        async def receive():
            return {"type": "http.request", "body": b""}

        def sender(i):
            async def send(m):
                sent[i].append(m)
            return send
        await asyncio.gather(wrapped(first, receive, sender(0)),
                             wrapped(second, receive, sender(1)))
        return sent
    return asyncio.run(go())


def _slow_app(calls, fail_first=False):
    async def inner(scope, receive, send):
        calls.append(scope["path"])
        await asyncio.sleep(0.05)
        if fail_first and len(calls) == 1:
            raise RuntimeError("boom")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"page"})
    return inner


def test_a_reask_while_building_waits_on_the_same_build():
    calls = []
    a, b = _run_two(_slow_app(calls), _scope(), _scope())
    assert len(calls) == 1
    assert a == b and a[-1]["body"] == b"page"
    assert appmod._READS_IN_FLIGHT == {}


def test_other_sessions_and_other_reads_build_their_own():
    calls = []
    _run_two(_slow_app(calls), _scope(token="one"), _scope(token="two"))
    assert len(calls) == 2
    calls.clear()
    _run_two(_slow_app(calls), _scope(), _scope(query=b"minutes=3"))
    assert len(calls) == 2
    calls.clear()
    # Not a coalesced read: a search is never shared.
    _run_two(_slow_app(calls), _scope("/api/v1/script"), _scope("/api/v1/script"))
    assert len(calls) == 2


def test_a_failed_first_build_lets_the_reask_build():
    import pytest
    calls = []
    with pytest.raises(RuntimeError):
        _run_two(_slow_app(calls, fail_first=True), _scope(), _scope())
    assert len(calls) == 2
    assert appmod._READS_IN_FLIGHT == {}


def test_the_reads_the_iphone_reasks_are_coalesced():
    import re
    swift = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "ios/FAM/FAM/API.swift")).read()
    block = swift.split("static let timedReads", 1)[1].split("]", 1)[0]
    names = set(re.findall(r'"([^"]+)"', block))
    assert names - {"health", "client-status", "notifications"} <= appmod.COALESCED_READS
