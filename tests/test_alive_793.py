"""§793: `/api/alive` answers when the server is jammed.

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
