"""§742: the screens that read once per conversation or per card.

The owner (12.3): "now look at other screens that load slowly". Measured on
Postgres with a realistic listener (50 conversations): the Messages list,
yourFAM's profile and dailyFAM's faces row each counted every conversation's
unread messages with three statements of their own (195, 179 and 162
statements a request), the notifications poll and the Messages list read
each unfollowed person one at a time, and dailyFAM's rails asked the cache
about each "Start here" card at six lengths, one read each. Each is now one
read for the lot, with the same answers."""
from __future__ import annotations

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import messages as messages_mod  # noqa: E402
import social as social_mod  # noqa: E402


class _Counting:
    """A connection that counts what it is asked."""

    def __init__(self, conn, seen):
        self.conn, self.seen = conn, seen

    def execute(self, sql, *args):
        if not sql.lstrip().upper().startswith("PRAGMA"):
            self.seen.append(sql)
        return self.conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self.conn, name)


def _counting(store, monkeypatch):
    seen: list = []
    real = store._conn
    monkeypatch.setattr(store, "_conn", lambda: _Counting(real(), seen))
    return seen


@pytest.fixture
def store(tmp_path):
    return messages_mod.MessageStore(str(tmp_path / "m.db"))


def _talk(store, me="me", n=12):
    """`n` conversations, some read, one deleted, and two groups."""
    t = 1000.0
    for i in range(n):
        other = f"p{i}"
        for j in range(3):
            t += 1
            store.send(other, me, text=f"hi {j}", at=t)
        t += 1
        store.send(me, other, text="hello", at=t)
        if i % 3 == 0:
            store.mark_read(me, other, at=t - 1.5)
    store.clear(me, "p1")
    t += 1
    store.send("p1", me, text="after the delete", at=t)
    g1 = store.create_group("p2", [me, "p3", "p4"])["id"]
    g2 = store.create_group(me, ["p5", "p6"])["id"]
    for gid, sender in ((g1, "p3"), (g1, "p4"), (g1, me), (g2, "p5"), (g2, "p6")):
        t += 1
        store.send(sender, gid, text="in the group", at=t)
    return g1, g2


def test_every_threads_unread_is_what_unread_in_says(store):
    g1, g2 = _talk(store)
    rows = store.inbox("me")
    assert rows and any(r["group"] for r in rows)
    for row in rows:
        assert row["unread"] == store.unread_in("me", row["thread"]), row["thread"]
    assert sum(r["unread"] for r in rows) == store.unread_total("me")
    # Something to compare: read and unread threads, a delete, groups.
    assert len({r["unread"] for r in rows}) > 1 and store.unread_total("me") > 10
    assert any(r["group"] and r["unread"] for r in rows)
    # Without somebody apart, as the Messages list asks when blocks exist.
    apart = {"p3"}
    by = store.unread_by_thread("me", exclude_senders=apart)
    for gid in (g1, g2):
        assert by.get(gid, 0) == store.unread_in("me", gid, exclude_senders=apart)


def test_the_inbox_reads_the_same_whatever_the_number_of_conversations(store, monkeypatch):
    _talk(store, n=3)
    seen = _counting(store, monkeypatch)
    store.inbox("me")
    few = len(seen)
    _talk(store, me="me", n=30)
    seen.clear()
    store.inbox("me")
    assert len(seen) == few <= 3, seen


def test_people_many_answers_as_person_does(tmp_path, monkeypatch):
    social = social_mod.SocialStore(str(tmp_path / "s.db"))
    social.seen("a", at=10.0)
    social.seen("b", at=20.0)
    many = social.people_many(["a", "b", "never", "a", ""])
    assert set(many) == {"a", "b", "never"}
    for uid in ("a", "b", "never"):
        assert many[uid] == social.person(uid)
    assert many["never"]["known"] is False
    seen = _counting(social, monkeypatch)
    social.people_many([f"x{i}" for i in range(social.PEOPLE_CHUNK + 3)])
    assert len(seen) == 2  # one statement per chunk


def test_the_messages_list_and_the_poll_read_strangers_together():
    import inspect

    import app as appmod
    inbox = inspect.getsource(appmod.messages_inbox)
    assert "SOCIAL.people_many(others)" in inbox
    assert "MESSAGES.unread_in(" not in inbox
    assert "MESSAGES.unread_by_thread(user, exclude_senders=apart)" in inbox
    poll = inspect.getsource(appmod.notifications)
    assert "SOCIAL.people_many(strangers)" in poll


def test_start_here_cards_are_looked_up_in_one_read(monkeypatch):
    import app as appmod
    import startup

    asked = []

    class Cache:
        def rows_many(self, keys):
            asked.append(list(keys))
            return {}

    monkeypatch.setattr(appmod, "SCRIPT_CACHE", Cache())
    monkeypatch.setattr(appmod, "_browse_key", lambda q, at: f"{q}|{at}")
    tiles = [{"id": startup.ID_PREFIX + str(i), "query": f"q{i}"} for i in range(4)]
    tiles.append({"id": startup.ID_PREFIX + "x", "query": "cached one", "cached": True})
    probes = appmod._startup_probes(tiles)
    assert len(asked) == 1 and len(asked[0]) == 4 * len(appmod.STARTUP_LENGTHS)
    # Nothing written: every probe answers from what was read, asking nothing more.
    assert all(appmod._startup_written_at(t, probes) == 0 for t in tiles[:4])
    assert len(asked) == 1
