"""§788: one slow request made every page read the watcher's whole table.

`watch._snapshot` reused what it held only for a caller within twenty
seconds of the clock that built it - on either side. A request that had been
running for 25 seconds therefore rebuilt it stamped 25 seconds ago; the next
request found that stale and rebuilt it; and the two took turns, every call
of `events_for` a read of the whole table. Production's own report (12.5,
the minutes after a deploy): `/api/mixes` a median of 192 seconds,
`/api/myfam` 75 to 195, twelve request threads at once inside
`WatchStore.remembered`. The iPhone's retries (build 18) fed it.
"""
from __future__ import annotations

import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import watch  # noqa: E402


class _Counting(watch.WatchStore):
    def __init__(self, path):
        super().__init__(path)
        self.reads = 0
        self.gate = None

    def remembered(self, since):
        self.reads += 1
        if self.gate is not None:
            self.gate.wait(5)
        return super().remembered(since)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(watch, "enabled", lambda: True)
    held = _Counting(str(tmp_path / "w.db"))
    watch.reset(held)
    yield held
    watch.reset()


def test_a_request_behind_the_clock_reads_what_is_held(store):
    now = time.time()
    watch.events_for("Eagles", now)
    assert store.reads == 1
    # A request that began 25 seconds ago, and one that began two minutes ago.
    for behind in (25.0, 120.0):
        watch.events_for("Eagles", now - behind)
        watch.alive("Eagles", now - behind)
    assert store.reads == 1
    # ...and the request after it, on the present clock, reads it too.
    watch.events_for("Eagles", now + 1)
    assert store.reads == 1


def test_old_and_new_requests_no_longer_take_turns(store):
    now = time.time()
    for i in range(50):
        watch.events_for("Eagles", now + 0.01 * i)
        watch.events_for("Eagles", now - 30)
    assert store.reads == 1


def test_it_is_still_rebuilt_once_its_time_is_up(store):
    now = time.time()
    watch.events_for("Eagles", now)
    watch.events_for("Eagles", now + watch.SNAPSHOT_SECONDS - 1)
    assert store.reads == 1
    watch.events_for("Eagles", now + watch.SNAPSHOT_SECONDS + 1)
    assert store.reads == 2


def test_a_cold_start_is_one_read_however_many_ask(store):
    store.gate = threading.Event()
    now = time.time()
    threads = [threading.Thread(target=watch.events_for, args=("Eagles", now))
               for _ in range(8)]
    for t in threads:
        t.start()
    time.sleep(0.2)
    store.gate.set()
    for t in threads:
        t.join(5)
    assert store.reads == 1


def test_nobody_waits_for_a_rebuild_with_an_older_one_in_hand(store):
    now = time.time()
    first = watch._snapshot(now)
    store.gate = threading.Event()
    later = now + watch.SNAPSHOT_SECONDS + 1
    builder = threading.Thread(target=watch._snapshot, args=(later,))
    builder.start()
    time.sleep(0.2)
    started = time.monotonic()
    assert watch._snapshot(later) is first
    assert time.monotonic() - started < 1
    store.gate.set()
    builder.join(5)
    assert watch._snapshot(later) is not first and store.reads == 2
