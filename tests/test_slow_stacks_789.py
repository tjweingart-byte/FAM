"""§789: the server says what it was doing while a request was slow.

After §782 and §788 the playlists still took 135 seconds on production with
no lock waited for, a quick database and four requests in flight, and a test
account's took 0.08 seconds here. `slow_stacks` counts where each thread is
while any request has been in flight over two seconds, so health names the
code instead of anyone guessing at it a third time.
"""
from __future__ import annotations

import os
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import request_times  # noqa: E402
import slow_stacks  # noqa: E402


@pytest.fixture(autouse=True)
def _clean():
    slow_stacks.reset()
    request_times.reset()
    yield
    slow_stacks.reset()
    request_times.reset()


def _busy_in_fam_code(stop):
    # A thread that is inside FAM code and waiting, as a slow read is.
    request_times._LOCK  # noqa: B018 - only so the frame is plainly here
    while not stop.is_set():
        time.sleep(0.01)


def test_a_look_names_the_code_a_thread_is_in():
    stop = threading.Event()
    worker = threading.Thread(target=_busy_in_fam_code, args=(stop,), name="a worker")
    worker.start()
    try:
        time.sleep(0.05)
        assert slow_stacks.look() >= 1
    finally:
        stop.set()
        worker.join(5)
    report = slow_stacks.report()
    assert report["looks"] == 1 and report["seconds_watched"] == slow_stacks.EVERY_SECONDS
    mine = [row for row in report["top"] if "test_slow_stacks_789.py:_busy_in_fam_code" in row["where"]]
    assert mine and mine[0]["seen"] == 1 and mine[0]["share"] == 1.0
    # A thread, not the event loop; and the innermost frame is said when it
    # is not FAM's own (here it sleeps), which tells waiting from working.
    assert mine[0]["where"].startswith("thread: ")


def test_a_thread_in_no_fam_code_is_not_counted():
    stop = threading.Event()
    idle = threading.Thread(target=stop.wait, args=(5,))
    idle.start()
    try:
        before = slow_stacks.look()
        report = slow_stacks.report()
    finally:
        stop.set()
        idle.join(5)
    assert all("threading.py" not in row["where"].split(" < ")[-1] for row in report["top"])
    assert before == len(report["top"])


def test_the_looking_thread_never_counts_itself():
    slow_stacks.look()
    assert not [row for row in slow_stacks.report()["top"] if "slow_stacks.py" in row["where"]]


def test_it_only_looks_while_a_request_is_old(monkeypatch):
    monkeypatch.setattr(slow_stacks, "AFTER_SECONDS", 0.1)
    monkeypatch.setattr(slow_stacks, "EVERY_SECONDS", 0.02)
    age = [0.0]
    monkeypatch.setattr(slow_stacks, "_OLDEST", [lambda: age[0]])
    looked = []
    monkeypatch.setattr(slow_stacks, "look", lambda: looked.append(1) or 0)
    naps = []

    class Stop(Exception):
        pass

    def nap(seconds):
        naps.append(seconds)
        if len(naps) == 2:
            age[0] = 5.0
        if len(naps) >= 5:
            raise Stop

    monkeypatch.setattr(slow_stacks.time, "sleep", nap)
    with pytest.raises(BaseException):
        try:
            slow_stacks._run()
        except Stop:
            raise KeyboardInterrupt from None
    # Two idle naps of a second, then looks at the short interval. The last
    # nap is the five-second back-off that swallowed the stop.
    assert naps[:2] == [1.0, 1.0] and naps[2:4] == [0.02, 0.02] and len(looked) >= 2


def test_the_oldest_request_is_what_starts_it():
    assert request_times.oldest() == 0.0
    token = request_times.begin("GET", "/api/mixes")
    time.sleep(0.05)
    assert 0.04 < request_times.oldest() < 2
    request_times.end(token, 200)
    assert request_times.oldest() == 0.0


def test_the_stacks_remembered_are_bounded():
    with slow_stacks._LOCK:
        for i in range(2 * slow_stacks.KEPT + 5):
            slow_stacks._STACKS[f"thread: x.py:f:{i}"] = 1 + (i % 7)
    slow_stacks.look()
    with slow_stacks._LOCK:
        assert len(slow_stacks._STACKS) <= slow_stacks.KEPT + 50


def test_off_is_off(monkeypatch):
    monkeypatch.setenv("SLOW_STACKS", "0")
    assert slow_stacks.enabled() is False and slow_stacks.report()["enabled"] is False
    started = list(slow_stacks._STARTED)
    monkeypatch.setattr(slow_stacks, "_STARTED", [False])
    slow_stacks.start(lambda: 99.0)
    assert slow_stacks._STARTED == [False]
    assert started is not None


def test_health_carries_it_and_names_nobody():
    import app as appmod

    body = TestClient(appmod.app).get("/api/health").json()
    report = body["slow_stacks"]
    assert set(report) == {"enabled", "after_seconds", "looks", "seconds_watched", "top"}
    assert "listener" not in str(report) and "anon_" not in str(report)
