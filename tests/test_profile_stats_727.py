"""yourFAM's Listening and Rankings tabs (PROBLEMS.md §727).

What is pinned: listening time is measured from the player's reports and
never more than the clock allows; a story is a heard listen, filed under its
logged category; the streak; "top N%" and the smallest field it is shown
for; the people you follow in private mode are never compared; the stats are
only ever your own; and a wipe or account deletion takes the new tables.
"""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as appmod  # noqa: E402
import preferences as PR  # noqa: E402
import profile_stats as P  # noqa: E402
import social as S  # noqa: E402
import topics as T  # noqa: E402

DAY = 86400.0
NOW = 1_800_000_000.0


@pytest.fixture(autouse=True)
def _fresh():
    P.reset()
    T.reset_crowd()
    yield
    P.reset()


@pytest.fixture
def store(tmp_path):
    return T.EventStore(str(tmp_path / "e.db"))


def heard(store, user, question, tags, at):
    store.record(T.Event(user, "play", text=question, tags=tuple(tags), at=at - 60))
    store.mark_heard(user, question, at)


# --- listening time ------------------------------------------------------


def test_listening_time_is_what_the_position_advanced_held_to_the_clock(store):
    store.record(T.Event("u", "play", text="why is the sky blue", at=NOW))
    # First report 15s after the audio began, at 15s in: 15s credited.
    store.note_progress("u", "why is the sky blue", 15, 3, now=NOW + 15)
    # A drag to 300s fifteen seconds later credits only what 2x allows.
    store.note_progress("u", "why is the sky blue", 300, 3, now=NOW + 30)
    assert store.listen_seconds("u") == pytest.approx(15 + 30)
    # A step back credits nothing, and the next report counts from there.
    store.note_progress("u", "why is the sky blue", 100, 3, now=NOW + 45)
    store.note_progress("u", "why is the sky blue", 110, 3, now=NOW + 60)
    assert store.listen_seconds("u") == pytest.approx(55)


def test_no_listening_time_without_a_play_the_server_served(store):
    store.note_progress("u", "never played", 60, 3, now=NOW)
    assert store.listen_seconds("u") == 0
    assert store.listen_measured_since("u") is None


def test_a_wipe_and_account_deletion_take_listening_time(store):
    store.record(T.Event("u", "play", text="q", at=NOW))
    store.note_progress("u", "q", 15, 3, now=NOW + 15)
    assert store.forget("u") > 0
    assert store.listen_seconds("u") == 0
    store.record(T.Event("v", "play", text="q", at=NOW))
    store.note_progress("v", "q", 15, 3, now=NOW + 15)
    store.clear()
    assert store.listen_seconds("v") == 0 and store.listen_days("v") == []


# --- streaks and filing --------------------------------------------------


def test_streaks():
    assert P.streaks([], 100) == (0, 0)
    assert P.streaks([97, 98, 99, 100], 100) == (4, 4)
    # Not broken until a whole day passes without.
    assert P.streaks([97, 98, 99], 100) == (3, 3)
    assert P.streaks([90, 91, 92, 93, 97, 98], 100) == (0, 4)


def test_a_story_is_filed_under_its_heading_and_most_specific_tag():
    assert P.file_story(("science", "space")) == ("science", "space")
    assert P.file_story(("space",)) == ("science", "space")
    assert P.file_story(("sports",)) == ("sports", "")
    assert P.file_story(("no-such-tag",)) == ("", "")


def test_top_percent():
    assert P.top_percent(0, [5, 6]) is None
    assert P.top_percent(10, [1, 2, 3, 4]) == 20
    assert P.top_percent(1, [10, 10, 10, 10]) == 100
    assert P.top_percent(5, []) == 100


# --- the Listening tab ---------------------------------------------------


def test_listening_counts_heard_stories_only_by_category(store):
    heard(store, "u", "artemis two launch", ("science", "space"), NOW - DAY)
    heard(store, "u", "mars rover news", ("science", "space"), NOW - 2 * DAY)
    heard(store, "u", "who won the election", ("world", "elections"), NOW - 3 * DAY)
    # Tapped and never heard: not a story.
    store.record(T.Event("u", "play", text="a tap", tags=("sports",), at=NOW - DAY))
    out = P.listening(store, "u", "week", NOW)
    assert out["stories"] == 3
    assert [c["id"] for c in out["categories"]] == ["science", "world"]
    assert out["categories"][0]["share"] == 67
    assert out["categories"][0]["subjects"][0] == {"id": "space", "label": "Space", "stories": 2}
    assert out["top_subject"]["id"] == "space"
    assert out["streak"] == 3
    # The week leaves out what is older than seven days.
    heard(store, "u", "old one", ("science",), NOW - 20 * DAY)
    assert P.listening(store, "u", "week", NOW)["stories"] == 3
    assert P.listening(store, "u", "month", NOW)["stories"] == 4


def test_an_unknown_period_is_the_month():
    assert P.period_of("decade") == "month"
    assert P.period_of("ALL") == "all"


# --- the Rankings tab ----------------------------------------------------


def test_rankings_against_fam_follows_and_each_category(store):
    for i in range(4):
        heard(store, "u", f"space story {i}", ("science", "space"), NOW - DAY)
    heard(store, "a", "space story x", ("science", "space"), NOW - DAY)
    heard(store, "b", "space story y", ("science", "space"), NOW - DAY)
    heard(store, "b", "space story z", ("science", "space"), NOW - DAY)
    heard(store, "c", "election", ("world", "elections"), NOW - DAY)
    follows = [{"user_id": "a", "name": "Ann", "handle": "ann", "avatar": ""}]
    out = P.rankings(store, "u", "week", follows, NOW)
    assert out["stories"] == 4
    assert out["fam"] == {"field": 4, "top": 25}
    # Two people (you and Ann) is under `MIN_FIELD`: no percentile.
    assert out["follows"] == {"field": 2, "top": None}
    science = next(c for c in out["categories"] if c["id"] == "science")
    assert science["field"] == 3 and science["top"] == 34
    assert all(c["id"] != "world" for c in out["categories"])
    assert out["matches"] and out["matches"][0]["handle"] == "ann"
    assert "user_id" not in out["matches"][0]


def test_taste_match():
    assert P.taste_match({"space": 1.0}, {"space": 2.0}) == 100
    assert P.taste_match({"space": 1.0}, {"music": 1.0}) == 0
    assert P.taste_match({}, {"space": 1.0}) == 0


# --- the endpoint --------------------------------------------------------


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "EVENTS", T.EventStore(str(tmp_path / "e.db")))
    monkeypatch.setattr(appmod, "SOCIAL", S.SocialStore(str(tmp_path / "s.db")))
    monkeypatch.setattr(appmod, "PREFS", PR.PreferenceStore(str(tmp_path / "p.db")))
    return TestClient(appmod.app)


def test_a_guest_has_no_stats(client, monkeypatch):
    monkeypatch.setattr(appmod, "_remembers", lambda request: False)
    assert client.get("/api/profile/stats").json() == {"account": False, "period": "month"}


def test_the_stats_are_only_ever_your_own(client, monkeypatch):
    monkeypatch.setattr(appmod, "_remembers", lambda request: True)
    monkeypatch.setattr(appmod, "_listener", lambda request: "me")
    heard(appmod.EVENTS, "someone", "their story", ("science", "space"), NOW)
    body = client.get("/api/profile/stats", params={"period": "all", "user": "someone"}).json()
    assert body["account"] is True and body["period"] == "all"
    assert body["listening"]["stories"] == 0
    assert set(body) == {"account", "period", "listening", "rankings"}


def test_a_followed_listener_in_private_mode_is_never_compared(client, monkeypatch):
    monkeypatch.setattr(appmod, "_remembers", lambda request: True)
    monkeypatch.setattr(appmod, "_listener", lambda request: "me")
    # Rankings compare friends (§737: they compared everyone followed).
    monkeypatch.setattr(appmod.SOCIAL, "friends", lambda user, *a, **k: [
        {"user_id": "open", "name": "Open", "handle": "open", "avatar": ""},
        {"user_id": "hidden", "name": "Hidden", "handle": "hidden", "avatar": ""}])
    monkeypatch.setattr(appmod.PREFS, "private_among", lambda ids: {"hidden"})
    import time as _t
    for who in ("me", "open", "hidden"):
        heard(appmod.EVENTS, who, f"{who} space", ("science", "space"), _t.time() - 60)
    r = client.get("/api/profile/stats").json()["rankings"]
    assert r["follow_count"] == 1
    assert [m["handle"] for m in r["matches"]] == ["open"]


# --- found in review -----------------------------------------------------


def test_a_week_of_minutes_is_today_and_the_six_days_before(store):
    day = T.heard_day(NOW)
    conn = store._conn()
    for d, secs in ((day - 7, 600.0), (day - 6, 60.0), (day, 120.0)):
        conn.execute("INSERT INTO listen_time (user_id, day, seconds) VALUES (?, ?, ?)",
                     ("u", d, secs))
    assert store.listen_seconds("u", NOW - 7 * DAY) == 180.0
    assert store.listen_seconds("u") == 780.0


def test_a_followed_listener_without_a_handle_is_never_a_match(store):
    heard(store, "u", "space a", ("science", "space"), NOW - DAY)
    heard(store, "a", "space b", ("science", "space"), NOW - DAY)
    out = P.rankings(store, "u", "week",
                     [{"user_id": "a", "name": "Ann", "handle": "", "avatar": ""}], NOW)
    assert out["matches"] == []


def test_the_field_outlives_a_play_but_not_a_wipe(store):
    heard(store, "u", "space a", ("science", "space"), NOW - DAY)
    assert P.rankings(store, "u", "week", [], NOW)["stories"] == 1
    heard(store, "u", "space b", ("science", "space"), NOW - DAY)
    # A new listen does not throw the five-minute tally away...
    assert P.rankings(store, "u", "week", [], NOW + 1)["stories"] == 1
    # ...but a listener erased is gone from it at once.
    store.forget("u")
    assert P.rankings(store, "u", "week", [], NOW + 2)["stories"] == 0


def test_signing_out_forgets_the_stats_and_playlists_opens_playlists():
    index = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "static", "index.html")).read()
    assert "resetProfileStats();" in index
    assert "onclick=\"openPlayFAM(\\'mixes\\')\"" in index
    assert "Pull down" not in index[index.index("function drawProfileStats"):][:3000]
