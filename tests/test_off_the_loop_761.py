"""§761: the app itself was slow - every screen, not the episodes.

The owner (12.3), with screenshots of Messages, yourFAM and Playlists stuck
on "Loading…" and fam-db at 97% of its memory. One thread serves every
request, and it was doing the database's waiting itself: every request sent
a session write that took the accounts store's writer lock, the handlers
behind those screens ran every read on the loop, and three background jobs
read far more than they used. Pinned here:

* a session in use sends no write until its hour is up;
* the session read, and the handlers behind the stuck screens, run on a
  request thread - and nothing under them needs the loop;
* the Messages list counts unread once and its badge is that count;
* a group's members are answered from the graph already read;
* an idle notifications poll does not read the follow graph;
* a playlist's rows read today's titles and lines in one statement;
* the faces row reads the unread counts, never the whole inbox;
* the watcher's window of headlines is read once and answers as the copy
  does; voice-ahead picks its episode on a thread.
"""
from __future__ import annotations

import ast
import asyncio
import inspect
import os
import re
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts as accounts_mod  # noqa: E402
import cache as cache_mod  # noqa: E402
import gdelt  # noqa: E402
import messages as messages_mod  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Counting:
    def __init__(self, conn, seen):
        self.conn, self.seen = conn, seen

    def execute(self, sql, *args):
        if not sql.lstrip().upper().startswith("PRAGMA"):
            self.seen.append(" ".join(sql.split()))
        return self.conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self.conn, name)


def _counting(store, monkeypatch):
    seen: list = []
    real = store._conn
    monkeypatch.setattr(store, "_conn", lambda: _Counting(real(), seen))
    return seen


# ------------------------------------------------------------- the session

def test_a_session_in_use_sends_no_write_until_its_hour_is_up(tmp_path, monkeypatch):
    store = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    token, user = store.new_session(at=1000.0)
    seen = _counting(store, monkeypatch)
    for at in (1001.0, 1500.0, 1000.0 + accounts_mod.SESSION_REFRESH_SECONDS - 1):
        assert store.listener_for(token, at=at).user_id == user
    assert len(seen) == 3 and not any(s.startswith("UPDATE") for s in seen), seen
    # Past the hour it is written once, and that write is the next hour's start.
    late = 1000.0 + accounts_mod.SESSION_REFRESH_SECONDS + 5
    assert store.listener_for(token, at=late).user_id == user
    assert sum(s.startswith("UPDATE") for s in seen) == 1
    assert store.listener_for(token, at=late + 10).user_id == user
    assert sum(s.startswith("UPDATE") for s in seen) == 1
    # And it slid: the session outlives its first expiry.
    first_expiry = 1000.0 + accounts_mod.SESSION_TTL
    assert store.listener_for(token, at=first_expiry + 1) is not None


def test_the_session_is_read_on_a_request_thread():
    import app as appmod

    source = inspect.getsource(appmod.carry_the_session)
    assert "await run_in_threadpool(ACCOUNTS.listener_for, token)" in source
    assert "await run_in_threadpool(ACCOUNTS.new_session)" in source
    assert "ACCOUNTS.listener_for(token) if token" not in source


# ------------------------------------------------- handlers off the loop

#: The handlers behind the screens in the owner's screenshots and the app's
#: open: each must stay off the loop.
OFF = ("messages_inbox", "notifications", "bank", "list_mixes", "fresh_mixes",
       "profile", "circle", "friends_read", "friends_joined", "read_preferences")


def _app_tree():
    with open(os.path.join(ROOT, "app.py")) as f:
        source = f.read()
    return source, ast.parse(source)


def test_the_stuck_screens_handlers_run_off_the_loop():
    import app as appmod

    for name in OFF:
        handler = getattr(appmod, name)
        assert getattr(handler, "off_the_loop", False), name
        # Still a coroutine function with the handler's own parameters.
        assert asyncio.iscoroutinefunction(handler), name
        assert "request" in inspect.signature(handler).parameters, name


def test_nothing_under_an_off_the_loop_handler_needs_the_loop():
    source, tree = _app_tree()
    funcs = {n.name: n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    loopy = re.compile(r"asyncio\.(create_task|get_running_loop|get_event_loop|"
                       r"ensure_future|run_coroutine_threadsafe)|\.create_task\(")

    def reach(name, seen):
        if name in seen or name not in funcs:
            return seen
        seen.add(name)
        for call in ast.walk(funcs[name]):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                reach(call.func.id, seen)
        return seen

    marked = [n for n in funcs.values() if isinstance(n, ast.FunctionDef) and any(
        isinstance(d, ast.Name) and d.id == "off_the_loop" for d in n.decorator_list)]
    assert {n.name for n in marked} >= set(OFF)
    for node in marked:
        assert not any(isinstance(x, (ast.Await, ast.AsyncWith, ast.AsyncFor))
                       for x in ast.walk(node)), node.name
        for under in reach(node.name, set()):
            if under == "off_the_loop":
                continue
            assert not isinstance(funcs[under], ast.AsyncFunctionDef), (node.name, under)
            assert not loopy.search(ast.get_source_segment(source, funcs[under]) or ""), \
                (node.name, under)


def test_off_the_loop_runs_the_body_on_another_thread_with_the_context():
    import contextvars

    import app as appmod

    who = contextvars.ContextVar("who", default="nobody")

    @appmod.off_the_loop
    def body(x, y=2):
        """Doc."""
        return threading.get_ident(), who.get(), x + y

    async def go():
        who.set("me")
        return threading.get_ident(), await body(1, y=4)

    loop_thread, (ran_on, seen, total) = asyncio.run(go())
    assert ran_on != loop_thread and seen == "me" and total == 5
    assert body.__name__ == "body" and body.__doc__ == "Doc."


def test_auth_me_reads_its_stores_off_the_loop_and_wakes_on_it():
    import app as appmod

    source = inspect.getsource(appmod.auth_me)
    assert "_wake_for(listener)" in source
    # The first-open stamp (§922) is a store write too, so it rides in the
    # same threadpool call as the reads, ahead of them.
    assert "await run_in_threadpool(_auth_me_opened, listener, opened)" in source
    opened = inspect.getsource(appmod._auth_me_opened)
    assert "_first_run(" in opened and "return _auth_me_body(listener)" in opened
    assert "_first_run(" not in source.split("def _auth_me_opened")[0]
    for body in (opened, inspect.getsource(appmod._auth_me_body)):
        assert "_wake_for" not in body


# ------------------------------------------------------------- messages

@pytest.fixture
def store(tmp_path):
    return messages_mod.MessageStore(str(tmp_path / "m.db"))


def _talk(store, me="me", n=12):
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
    # Other people's conversations, which are nobody's business here.
    for i in range(6):
        t += 1
        store.send(f"x{i}", f"y{i}", text="elsewhere", at=t)
    g3 = store.create_group("x0", ["x1", "x2"])["id"]
    store.send("x1", g3, text="not mine", at=t + 1)
    return g1, g2


def test_the_inbox_given_the_counts_reads_once_and_agrees(store, monkeypatch):
    _talk(store)
    plain = store.inbox("me")
    assert len(plain) == 14 and not any(r["with"].startswith(("x", "y")) for r in plain)
    counts = store.unread_by_thread("me")
    seen = _counting(store, monkeypatch)
    given = store.inbox("me", unread=counts)
    assert given == plain and len(seen) == 1, seen
    # The badge is the sum of the same counts, with or without people apart.
    assert sum(counts.values()) == store.unread_total("me") > 10
    apart = {"p3", "p7"}
    assert (sum(store.unread_by_thread("me", exclude_senders=apart).values())
            == store.unread_total("me", exclude_senders=apart))


def test_the_counts_are_what_each_thread_says(store):
    g1, g2 = _talk(store)
    counts = store.unread_by_thread("me")
    for row in store.inbox("me"):
        assert counts.get(row["thread"], 0) == store.unread_in("me", row["thread"])
    # A member reads a group from when they joined; a stranger reads nothing.
    assert store.unread_by_thread("nobody") == {} and store.inbox("nobody") == []
    assert store.unread_total("x2") == sum(store.unread_by_thread("x2").values()) > 0


def test_the_messages_queries_are_told_whose_messages_to_read(store):
    source = inspect.getsource(messages_mod.MessageStore)
    assert source.count("+ _TO_ME +") == 2          # by thread, and the badge
    assert "x.thread IN (" in inspect.getsource(messages_mod.MessageStore.inbox)
    # Read from the source, not the catalogue: CI runs this on Postgres too.
    assert "CREATE INDEX IF NOT EXISTS messages_sender" in source


def test_the_messages_list_counts_once_and_asks_about_no_member_alone():
    import app as appmod

    inbox = inspect.getsource(appmod.messages_inbox)
    assert inbox.count("MESSAGES.unread_by_thread(") == 1
    assert "MESSAGES.inbox(user, unread=unread)" in inbox
    assert '"unread": sum(unread.values())' in inbox and "_unread_total" not in inbox
    assert "graph=graph" in inbox and "group=groups.get(" in inbox


def test_a_groups_members_are_answered_from_the_graph_in_hand(monkeypatch):
    import app as appmod

    asked = []

    class Social:
        def person(self, uid):
            asked.append(("person", uid))
            return {"name": uid.title(), "handle": uid, "avatar": ""}

        def is_following(self, a, b):
            asked.append(("is_following", a, b))
            return (a, b) in {("me", "ann"), ("ann", "me"), ("me", "bob")}

    class Messages:
        def group(self, gid):
            asked.append(("group", gid))
            return {"id": gid, "name": "", "avatar": "", "members": ["me", "ann", "bob", "cy"]}

    monkeypatch.setattr(appmod, "SOCIAL", Social())
    monkeypatch.setattr(appmod, "MESSAGES", Messages())
    slow = appmod._group_view("g:1", "me")
    assert any(a[0] == "is_following" for a in asked)
    asked.clear()
    known = {u: {"name": u.title(), "handle": u, "avatar": ""} for u in ("me", "ann", "bob", "cy")}
    graph = appmod._graph_sets([{"user_id": "ann"}, {"user_id": "bob"}], [{"user_id": "ann"}])
    fast = appmod._group_view("g:1", "me", known, graph=graph,
                              group=Messages().group("g:1"))
    assert fast == slow
    assert [a for a in asked if a[0] != "group"] == []
    # A graph read that may have been cut short is not trusted.
    assert appmod._graph_sets([{"user_id": str(i)} for i in range(500)], []) is None


def test_an_idle_poll_does_not_read_the_follow_graph():
    import app as appmod

    poll = inspect.getsource(appmod.notifications)
    assert re.search(r"known = \(_decorate\(SOCIAL\.following\(user\) \+ "
                     r"SOCIAL\.followers\(user\)\)\s+if arrived else \{\}\)", poll)


def test_the_faces_row_reads_no_messages():
    import app as appmod

    row = inspect.getsource(appmod._circle_row)
    # A message is not a story, so the row has no reason to ask (§1036).
    assert "MESSAGES." not in row
    assert row.count("SOCIAL.friends(user)") == 1


# ------------------------------------------------------------- playlists

def test_rows_many_carries_the_line_as_summary_reads_it(tmp_path):
    cache = cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))
    cache.put("k1", ["One."], 3600, "q one", minutes=1.5, title="A title",
              summary="What it is.")
    cache.put("k2", ["Two."], 3600, "q two", minutes=1.5)
    rows = cache.rows_many(["k1", "k2", "never"])
    now = time.time()
    assert set(rows) == {"k1", "k2"}
    for key in ("k1", "k2"):
        assert rows[key].summary_text(now) == cache.summary(key)
        assert rows[key].title_text(now) == cache.title(key)
    assert rows["k1"].summary_text(now) == "What it is."
    assert rows["k1"].summary_text(now + 400 * 86400) == ""  # gone with its script


def test_a_playlists_rows_are_titled_in_one_read(tmp_path, monkeypatch):
    import app as appmod

    cache = cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache)
    monkeypatch.setattr(appmod, "_today_key", lambda prompt, minutes: "key-" + prompt)
    cache.put("key-written", ["One."], 3600, "written", minutes=1.5,
              title="Today's story", summary="Its one line.")
    cache.put("key-untitled", ["One."], 3600, "untitled", minutes=1.5)
    body = {"items": [{"prompt": "written", "minutes": 1.5},
                      {"prompt": "untitled", "minutes": 1.5},
                      {"prompt": "unwritten", "minutes": 1.5}]}
    seen = _counting(cache, monkeypatch)
    appmod._mix_episode_titles(body)
    assert len(seen) == 1, seen
    assert body["items"][0]["episode_title"] == "Today's story"
    assert body["items"][0]["episode_hook"] == "Its one line."
    assert "episode_title" not in body["items"][1]
    assert "episode_title" not in body["items"][2]


def test_a_playlists_rows_read_the_same_one_at_a_time(tmp_path, monkeypatch):
    """A cache without `rows_many` (a test's) is asked the old way, and the
    two ways agree."""
    import app as appmod

    cache = cache_mod.SqliteScriptCache(str(tmp_path / "s.db"))
    cache.put("key-a", ["One."], 3600, "a", minutes=1.5, title="A", summary="Line a.")

    class Old:
        holds = staticmethod(cache.holds)
        title = staticmethod(cache.title)
        summary = staticmethod(cache.summary)

    monkeypatch.setattr(appmod, "_today_key", lambda prompt, minutes: "key-" + prompt)
    monkeypatch.setattr(appmod, "_episode_key", lambda plan: "key-" + plan)
    monkeypatch.setattr(appmod, "_validated_plan", lambda prompt, minutes: prompt)
    one = {"items": [{"prompt": "a", "minutes": 1.5}, {"prompt": "b", "minutes": 1.5}]}
    many = {"items": [{"prompt": "a", "minutes": 1.5}, {"prompt": "b", "minutes": 1.5}]}
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", Old())
    appmod._mix_episode_titles(one)
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", cache)
    appmod._mix_episode_titles(many)
    assert one == many and one["items"][0]["episode_hook"] == "Line a."


def test_the_newest_scripts_are_found_by_an_index():
    source = inspect.getsource(cache_mod.SqliteScriptCache.__init__)
    assert "CREATE INDEX IF NOT EXISTS scripts_created ON scripts(created)" in source
    # And the list it serves still asks newest first.
    assert "ORDER BY scripts.created DESC LIMIT ?" in inspect.getsource(
        cache_mod.SqliteScriptCache.recent)


# ---------------------------------------------------- the watcher's window

def _export(tmp_path):
    store = gdelt.ExportStore(str(tmp_path / "g.db"))
    now = 100000.0
    titles = ["Eagles sign a new tight end", "The Philadelphia EAGLES lose again",
              "Markets close higher", "Dallas Goedert out week to week",
              "Beagles are popular dogs", "Lakers and Eagles share a city? No",
              "Taylor Swift announces an album", "Nothing to see"]
    with store._connect() as db:
        for i, title in enumerate(titles):
            db.execute("INSERT INTO articles (url, title, seen, country, domain, names,"
                       " themes) VALUES (?, ?, ?, ?, ?, '', '')",
                       (f"https://o{i}.example/a", title, now - i * 600, "US",
                        f"o{i}.example"))
    return store, now


def test_the_window_answers_naming_as_the_copy_does(tmp_path):
    try:
        store, now = _export(tmp_path)
    except Exception as exc:  # noqa: BLE001 - the copy's columns moved
        pytest.fail(f"could not build an export copy: {exc}")
    since = now - 3600 * 6
    window = store.headlines(since)
    for phrases, limit in ((("eagles",), 400), (("Eagles", "goedert"), 400),
                           (("eagles",), 2), (("swift", "markets"), 400),
                           (("no such thing",), 400), ((), 400), (("  ",), 400),
                           (("a",), 3)):
        want = [tuple(r) for r in store.naming(phrases, since, limit)]
        assert window.naming(phrases, since, limit) == want, phrases
    # A later `since` than the window was read for still narrows it.
    late = now - 1500
    assert window.naming(("eagles",), late, 400) == \
        [tuple(r) for r in store.naming(("eagles",), late, 400)]
    assert len(window.naming(("eagles",), since, 400)) == 4  # "Beagles" too: a pre-filter


def test_the_watcher_reads_the_window_once_a_pass():
    import watch

    source = inspect.getsource(watch.run_pass)
    assert "window.append(_headlines(now))" in source and "export=window[0]" in source
    # And `detect` still asks the copy itself when handed nothing.
    assert "export = export or gdelt.store()" in inspect.getsource(watch.detect)


# ------------------------------------------------------------ voice ahead

def test_voice_ahead_picks_its_episode_on_a_thread():
    import voice_ahead

    ran_on = []

    class Cache:
        def recent(self, limit, origin=""):
            ran_on.append(threading.get_ident())
            return []

        def has_audio(self, *a):
            return True

    async def go():
        return threading.get_ident(), await voice_ahead.run_once(
            Cache(), lambda key: None, lambda voice: None)

    loop_thread, outcome = asyncio.run(go())
    assert outcome == "nothing" and ran_on and loop_thread not in ran_on
