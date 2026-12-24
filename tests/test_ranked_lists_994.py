"""Explore's numbered lists (PROBLEMS.md §994; the owner's screen
reorganization, phase 2): Most Played, what your friends are listening to,
and one for every category - the ten episodes most people heard in seven
days, and then, unnumbered, the rest of today's Explore."""
from __future__ import annotations

import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import categories as C  # noqa: E402
import mixes as M  # noqa: E402
import moderation as MOD  # noqa: E402
import preferences as P  # noqa: E402
import saved as SV  # noqa: E402
import topics as T  # noqa: E402
from cache import SqliteScriptCache  # noqa: E402

DAY = 86400.0


@pytest.fixture
def client(monkeypatch, tmp_path):
    C.apply_seed(T.category_tree())
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", SqliteScriptCache(str(tmp_path / "c.db")))
    monkeypatch.setattr(appmod, "MIXES", M.MixStore(str(tmp_path / "m.db")))
    monkeypatch.setattr(appmod, "PREFS", P.PreferenceStore(str(tmp_path / "p.db")))
    monkeypatch.setattr(appmod, "EVENTS", T.EventStore(str(tmp_path / "e.db")))
    monkeypatch.setattr(appmod, "SAVED", SV.SavedStore(str(tmp_path / "s.db")))
    monkeypatch.setattr(appmod, "MODERATION", MOD.ModerationStore(str(tmp_path / "mod.db")))
    monkeypatch.setattr(appmod, "_day_start", lambda: time.time() - 3600)
    monkeypatch.setattr(appmod, "_trending_keys", lambda now: {})
    appmod._forget_filing()
    yield TestClient(appmod.app)
    appmod._forget_filing()


def _put(name, category="nba", minutes=2, made=0.0, author="someone", key="", title=None):
    """An episode about `name`, asked as "about <name>", made `made` days ago."""
    key = key or f"{name}-{minutes}"
    cache = appmod.SCRIPT_CACHE
    cache.put(key, ["A sentence."], 8 * DAY, f"about {name}", "", minutes, "", "", author,
              title=name.title() if title is None else title, category=category,
              origin="search")
    with cache._conn() as conn:
        conn.execute("UPDATE scripts SET created = ? WHERE key = ?",
                     (time.time() - made * DAY, key))
    appmod._forget_filing()
    return key


def _hear(who, name, days=0.0, times=1):
    """`who` played it and finished it, five minutes later."""
    conn = appmod.EVENTS._conn()
    for n in range(times):
        at = time.time() - days * DAY - 400 - n
        for kind, when in (("play", at), ("complete", at + 300)):
            conn.execute("INSERT INTO events (user_id, kind, topic_id, text, at)"
                         " VALUES (?, ?, '', ?, ?)", (who, kind, f"about {name}", when))
    conn.commit()
    T._crowd_changed(appmod.EVENTS.path)
    appmod._forget_filing()


def _tap(who, name):
    """`who` opened it and left: a play and nothing heard."""
    conn = appmod.EVENTS._conn()
    conn.execute("INSERT INTO events (user_id, kind, topic_id, text, at)"
                 " VALUES (?, 'play', '', ?, ?)", (who, f"about {name}", time.time() - 60))
    conn.commit()
    T._crowd_changed(appmod.EVENTS.path)
    appmod._forget_filing()


def _list(client, which="most_played"):
    res = client.get("/api/explore/ranked", params={"list": which})
    assert res.status_code == 200, res.text
    return res.json()


def _ranked(client, which="most_played"):
    return [(e["rank"], e["title"]) for e in _list(client, which)["episodes"]]


def _friends_are(monkeypatch, *people):
    monkeypatch.setattr(appmod.SOCIAL, "circle_of", lambda user, limit=500: list(people))


# --- what counts ------------------------------------------------------------

def test_people_first_and_one_listener_is_one_however_often(client):
    _put("a")
    _put("b")
    _hear("u1", "a", times=9)
    _hear("u1", "b")
    _hear("u2", "b")
    assert _ranked(client) == [(1, "B"), (2, "A")]


def test_a_tie_goes_to_more_listens_then_to_the_newer_story(client):
    _put("old", made=3)
    _put("new", made=1)
    _put("replayed", made=5)
    for name in ("old", "new"):
        _hear("u1", name)
    _hear("u1", "replayed", times=2)
    # `old` was heard last; it is the story's age that decides, not the listen's.
    _put("newest", made=0.5)
    _hear("u1", "newest", days=2)
    assert _ranked(client) == [(1, "Replayed"), (2, "Newest"), (3, "New"), (4, "Old")]


def test_the_window_is_seven_days_from_one_constant(client, monkeypatch):
    _put("inside", made=6.9)
    _put("outside", made=0)
    _hear("u1", "inside", days=6.9)
    _hear("u1", "outside", days=7.1)
    assert _ranked(client) == [(1, "Inside")]
    assert _list(client)["window_days"] == 7
    monkeypatch.setattr(T, "RANKED_WINDOW", 8 * 86400)
    appmod._forget_filing()
    assert len(_ranked(client)) == 2
    assert T.CROWD_SPAN >= T.RANKED_WINDOW


def test_a_tap_is_not_a_listen(client):
    _put("tapped")
    _tap("u1", "tapped")
    got = _list(client)
    assert got["episodes"] == [] and got["empty"] == "no_listens"


def test_the_same_order_for_everybody_heard_or_not(client):
    """Not a rail: what this listener has heard keeps its place."""
    _put("mine")
    listener = client.post("/api/auth/signup", json={
        "email": "ranked-mine@b.com", "password": "Password-1"})
    assert listener.status_code == 200
    _hear(client.get("/api/auth/me").json()["user_id"], "mine")
    assert _ranked(client) == [(1, "Mine")]


def test_a_search_in_other_words_counts_for_the_episode_it_played(client, monkeypatch):
    """A near match plays a kept episode and records the words searched.
    Those words have no episode, so the listen used to count for nothing."""
    key = _put("the bears", key="bears-2")
    _put("other")
    _hear("u1", "the bears")
    for who in ("u1", "u2"):
        _hear(who, "how the bears did")
        appmod.SAVED.note_listen(who, "about how the bears did", 2, "search",
                                 episode=f"{key}-1700000000")
    _hear("u3", "other")
    # Three listens by two people: u1, who asked both ways, is one listener.
    assert _ranked(client) == [(1, "The Bears"), (2, "Other")]
    tallies, played_as = appmod._everybodys_listens()
    entry = T.heard_as_kept(tallies, appmod._ranked_shelf("", tallies), played_as)[
        T._norm_question("about the bears")]
    assert (len(entry.users), entry.listens) == (2, 3)
    _friends_are(monkeypatch, "u2")
    assert _ranked(client, "friends") == [(1, "The Bears")]
    # Words with an episode of their own keep their listens.
    _put("how the bears did")
    assert len(_ranked(client)) == 3


# --- how many, and what follows ---------------------------------------------

def test_ten_are_numbered_and_the_rest_follow_without_a_number(client):
    for n in range(12):
        _put(f"s{n:02d}", made=n / 10)
        for u in range(12 - n):
            _hear(f"u{u}", f"s{n:02d}")
    _put("never heard")
    got = _list(client)
    assert [e["rank"] for e in got["episodes"]] == list(range(1, 11))
    assert [e["title"] for e in got["episodes"]] == [f"S{n:02d}" for n in range(10)]
    # The eleventh on, then today's Explore.
    assert [(e["rank"], e["title"]) for e in got["more"]] == [
        (0, "S10"), (0, "S11"), (0, "Never Heard")]


def test_a_short_week_is_a_short_list_never_numbered_filler(client, monkeypatch):
    """Not the spec's fallback: the owner named the list Most Played, and
    a news story nobody played is not that (`rule:two-crowd-rows`)."""
    _put("heard")
    for name in ("news one", "news two"):
        _put(name)
    monkeypatch.setattr(appmod, "_trending_keys", lambda now: {"news two-2": 0, "news one-2": 1})
    _hear("u1", "heard")
    got = _list(client)
    assert got["label"] == "Most Played"
    assert [(e["rank"], e["title"]) for e in got["episodes"]] == [(1, "Heard")]
    # Trending's stories lead what follows, marked, in the edition's order.
    assert [(e["title"], e["rank"], e["trending"]) for e in got["more"]] == [
        ("News Two", 0, True), ("News One", 0, True)]


def test_nothing_heard_is_an_empty_list_and_todays_explore(client):
    _put("a story")
    got = _list(client)
    assert got["episodes"] == [] and got["empty"] == "no_listens"
    assert [e["title"] for e in got["more"]] == ["A Story"]
    appmod.SCRIPT_CACHE.clear()
    appmod._forget_filing()
    got = _list(client)
    assert got["episodes"] == [] and got["more"] == []


def test_the_whole_list_is_no_longer_than_explore(client, monkeypatch):
    monkeypatch.setattr(appmod, "EXPLORE_ALL_LIMIT", 12)
    for n in range(15):
        _put(f"s{n:02d}")
        _hear("u1", f"s{n:02d}")
    got = _list(client)
    assert len(got["episodes"]) == 10 and len(got["more"]) == 2


# --- friends ----------------------------------------------------------------

def test_friends_count_only_friends(client, monkeypatch):
    _friends_are(monkeypatch, "ann", "beth")
    for name in ("both", "one", "stranger"):
        _put(name)
    _hear("ann", "both")
    _hear("beth", "both")
    _hear("ann", "one", times=5)
    for n in range(5):
        _hear(f"x{n}", "stranger")
    got = _list(client, "friends")
    assert [(e["rank"], e["title"]) for e in got["episodes"]] == [(1, "Both"), (2, "One")]
    # Nobody else's episode is under a heading about friends.
    assert got["more"] == []
    assert "ann" not in str(got) and "beth" not in str(got)


def test_a_friend_in_private_mode_is_not_counted(client, monkeypatch):
    _friends_are(monkeypatch, "ann", "hidden")
    appmod.PREFS.save("hidden", private_mode=True)
    _put("open")
    _put("secret")
    _hear("ann", "open")
    _hear("hidden", "secret")
    _hear("hidden", "open", times=3)
    assert _ranked(client, "friends") == [(1, "Open")]
    # All of them private reads as a quiet week, never as "they are hiding".
    _friends_are(monkeypatch, "hidden")
    got = _list(client, "friends")
    assert got["episodes"] == [] and got["empty"] == "no_listens"


def test_nobody_followed_back_says_so(client, monkeypatch):
    _put("a")
    _hear("stranger", "a")
    got = _list(client, "friends")
    assert got["episodes"] == [] and got["more"] == [] and got["empty"] == "no_friends"
    _friends_are(monkeypatch, "ann")
    assert _list(client, "friends")["empty"] == "no_listens"


# --- a category -------------------------------------------------------------

def test_every_category_has_its_own_ten(client):
    _put("game", category="nba")
    _put("rates", category="federal reserve")
    _hear("u1", "rates")
    _hear("u1", "game")
    _hear("u2", "game")
    assert _ranked(client) == [(1, "Game"), (2, "Rates")]
    assert _ranked(client, "sports") == [(1, "Game")]
    assert _ranked(client, "nba") == [(1, "Game")]
    root = T._root_facet("federal reserve")
    assert _ranked(client, root) == [(1, "Rates")]
    # The list is the server's own categories, each one answering.
    facets = client.get("/api/categories").json()["facets"]
    assert len(facets) == len(T.TAG_LABELS)
    for facet in facets:
        got = _list(client, facet["id"])
        assert got["label"] == facet["label"]
    assert client.get("/api/explore/ranked", params={"list": "nope"}).status_code == 404


def test_a_story_no_category_holds_is_still_most_played(client):
    _put("zzqx", category="", title="Zzqx")
    _hear("u1", "zzqx")
    assert _ranked(client) == [(1, "Zzqx")]
    assert all(_ranked(client, f) == [] for f in T.TAG_LABELS)
    # And is on no page of Explore, as before.
    res = client.get("/api/categories/episodes", params={"id": "all", "sort": "trending"})
    assert res.json()["episodes"] == []


# --- one place each, and only what plays ------------------------------------

def test_two_lengths_of_one_episode_are_one_place(client):
    _put("long", minutes=3)
    _put("long", minutes=2)
    _hear("u1", "long")
    assert _ranked(client) == [(1, "Long")]


def test_an_episode_made_at_any_length_is_ranked(client):
    _put("five", minutes=5)
    _hear("u1", "five")
    row = _list(client)["episodes"][0]
    assert row["minutes"] == 5
    assert row["episode"].startswith("five-5")  # replayed by which one it is


def test_what_is_gone_is_not_listed(client):
    _put("kept")
    key = _put("gone")
    _hear("u1", "kept")
    _hear("u1", "gone")
    assert len(_ranked(client)) == 2  # filed, and the filing is remembered
    with appmod.SCRIPT_CACHE._conn() as conn:
        conn.execute("UPDATE scripts SET expires = ? WHERE key = ?", (time.time() - 1, key))
    assert _ranked(client) == [(1, "Kept")]


def test_what_a_reviewer_took_down_is_not_listed(client):
    _put("kept")
    _put("removed")
    _hear("u1", "kept")
    _hear("u1", "removed")
    appmod.MODERATION.hide_episode(appmod._episode_target("about removed", 2))
    assert _ranked(client) == [(1, "Kept")]


def test_a_full_cache_still_finds_what_was_heard(client, monkeypatch):
    """The filing reads the newest `CATEGORY_SCAN`; a week's favourite can
    be older than all of them."""
    monkeypatch.setattr(appmod, "CATEGORY_SCAN", 2)
    minutes = appmod.BROWSE_MINUTES
    key = appmod._episode_key(appmod._validated_plan("about favourite", minutes))
    _put("favourite", minutes=minutes, made=5, key=key)
    _put("x")
    _put("y")
    _hear("u1", "favourite", days=4)
    assert _ranked(client) == [(1, "Favourite")]


# --- what it costs, and what it leaves alone --------------------------------

def test_the_old_rows_count_as_they_did():
    """`_rank_welcome` and installed apps read these."""
    assert T.MOST_PLAYED_WINDOW == 24 * 3600
    assert T.FRIENDS_WINDOW == 14 * 86400


def test_everybodys_listens_are_counted_once_a_minute(client, monkeypatch):
    _put("a")
    _hear("u1", "a")
    counted = []
    real = T.heard_tallies
    monkeypatch.setattr(T, "heard_tallies",
                        lambda store, people=None, now=None: counted.append(people) or real(store, people, now))
    for which in ("most_played", "sports", "most_played"):
        _list(client, which)
    assert counted == [None]
    counted.clear()
    # Friends are counted each time, for this listener alone.
    _friends_are(monkeypatch, "ann")
    _list(client, "friends")
    _list(client, "friends")
    assert counted == [["ann"], ["ann"]]
    # A wipe drops the count with the filing.
    assert appmod._forget_filing() and _list(client) and counted[-1] is None


def test_a_failure_is_said_not_shown_as_an_empty_week(client, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(T, "heard_tallies", broken)
    assert client.get("/api/explore/ranked").status_code == 503


def test_the_tool_prints_a_list(client, monkeypatch, capsys):
    from tools import explore_rankings

    _put("heard")
    _hear("u1", "heard", times=2)
    monkeypatch.setattr(sys, "argv", ["explore_rankings.py", "--all"])
    assert explore_rankings.main() == 0
    out = capsys.readouterr().out
    assert "Most Played (last 7 days)" in out and "1. Heard" in out
    assert "1 people   2 listens" in out and "Science (last 7 days)" in out
