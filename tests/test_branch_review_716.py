"""§716: the branch double-checked (§705, §706, §712-§715) - what three independent
readings found, each pinned.

* "watched" is only what was really looked for and fully judged;
* a subject's own name is not what makes two stories one;
* a verdict left out of the judge's answer is not a no;
* a heard event does not take the subject's standing tile with it;
* a topic's own row names that topic;
* nothing asks to follow a team already followed under a shorter name;
* the daily reminder does not count a topic with no episode;
* a market story's figure and audience are re-read every sweep, and a
  followed company's small move never takes a real mover's place.
"""
import asyncio
import dataclasses
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import daily_edition  # noqa: E402
import gnews  # noqa: E402
import research  # noqa: E402
import stories  # noqa: E402
import story_sources  # noqa: E402
import topics as T  # noqa: E402
import trending_bank  # noqa: E402
import watch  # noqa: E402
from test_watch_706 import (FIRED, followed, headlines, model, no, on,  # noqa: E402,F401
                            run, yes)

CAL = [{"label": "Cal Football", "followers": 3, "sendable": True}]


# --- the watcher --------------------------------------------------------------

def test_a_key_that_answers_nothing_is_not_watching(on, tmp_path, monkeypatch):
    """No copy, and GNews failing every time: the subject is not "watched",
    so its playlist topic is its daily episode and never "Nothing new"."""
    settings = dataclasses.replace(config.settings, gdelt=False, gnews_key="k",
                                   watch_gnews_daily=50, watch_search_daily=0)
    monkeypatch.setattr(config, "settings", settings)
    monkeypatch.setattr(gnews, "settings", settings)
    monkeypatch.setattr(research, "backend_available", lambda _r: False)
    trending_bank.reset(trending_bank.BankStore(str(tmp_path / "bank.db")))

    class Broken:
        def __init__(self, **_k):
            pass

        async def search(self, *a, **k):
            raise gnews.GNewsError("timed out")

    monkeypatch.setattr(gnews, "Client", Broken)
    model(monkeypatch)
    report = run(CAL)
    assert report["checked"] == 0 and report["asked"]["failed"] == 1
    assert not watch.alive("Cal Football")
    assert watch.for_names(["Cal Football"]) is None

    class Empty(Broken):
        async def search(self, *a, **k):
            return gnews.SearchResult()

    monkeypatch.setattr(gnews, "Client", Empty)
    run(CAL, time.time() + settings.watch_gnews_hours * 3600 + 60)
    watch._forget_snapshot()
    assert watch.alive("Cal Football", time.time() + settings.watch_gnews_hours * 3600 + 70)
    trending_bank.reset()


def test_a_story_past_the_judges_ceiling_is_not_called_quiet(on, monkeypatch):
    monkeypatch.setattr(config, "settings",
                        dataclasses.replace(config.settings, watch_max_judged=0))
    model(monkeypatch, verdicts=[yes()])
    headlines(FIRED)
    report = run(CAL)
    assert report["candidates"] == 1 and report["judged"] == 0
    assert not watch.alive("Cal Football")
    assert daily_edition.watched(followed()) is None


def test_a_verdict_left_out_is_not_a_no(on, monkeypatch):
    model(monkeypatch, verdicts=[])
    headlines(FIRED)
    report = run(CAL)
    assert report["judged"] == 0 and report["turned_down"] == 0
    assert watch.store().remembered(0) == []
    assert not watch.alive("Cal Football")
    model(monkeypatch, verdicts=[yes()])
    assert run(CAL)["made"] == 1


def test_the_subjects_own_name_does_not_make_two_stories_one(on, monkeypatch):
    swift = [{"label": "Taylor Swift", "followers": 2, "sendable": True}]
    model(monkeypatch, verdicts=[no(why="routine")])
    headlines(["Taylor Swift announces new album",
               "Taylor Swift announces a new album for spring"])
    assert run(swift)["turned_down"] == 1
    model(monkeypatch, verdicts=[yes(title="Taylor Swift is engaged")])
    headlines(["Taylor Swift engaged to Travis Kelce",
               "Taylor Swift and Travis Kelce are engaged"], start=10)
    report = run(swift)
    assert report["candidates"] == 1 and report["made"] == 1
    # And the same story on a later sweep is still the same story.
    headlines(["Taylor Swift engaged to Travis Kelce, sources say",
               "Travis Kelce and Taylor Swift engaged"], start=20)
    assert run(swift)["candidates"] == 0


def test_a_days_requests_last_the_day(on, monkeypatch):
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, watch_seconds=900.0))
    assert watch._per_pass(600) == 7 and watch._per_pass(0) == 0
    assert watch._per_pass(600) * 96 <= 600 * 1.15


# --- the rail -----------------------------------------------------------------

def made(log, interests, **more):
    feed = T.build_feed(log, "me", has_account=True, country="US",
                        interests=interests, **more)
    return feed, next(s for s in feed["sections"]
                      if s["key"] == "from_history")["topics"]


def test_a_heard_event_leaves_the_subject_its_standing_tile(on, monkeypatch,
                                                            tmp_path):
    # The composed tile, behind the switch §720 turned off.
    monkeypatch.setattr(T, "INTEREST_TILES_ON_RAIL", True)
    model(monkeypatch, verdicts=[yes()])
    headlines(FIRED)
    run(CAL)
    log = T.EventStore(str(tmp_path / "events.db"))
    _f, tiles = made(log, ["Cal Football"])
    event = tiles[0]
    assert "Cal Football: What's New This Week" not in [t["title"] for t in tiles]
    log.record(T.Event("me", "play", event["id"], event["query"], (),
                       at=time.time()))
    log.mark_heard("me", event["query"], time.time(), event["id"])
    # Half of it heard (§837): a tap alone leaves it on the rails.
    log.mark_rail_heard("me", event["query"], time.time(), event["id"])
    _f, tiles = made(log, ["Cal Football"])
    assert tiles[0]["title"] == "Cal Football: What's New This Week"
    more = T.build_section(log, "me", "from_history", has_account=True,
                           interests=["Cal Football"])
    assert more["topics"][0]["title"] == "Cal Football: What's New This Week"


def test_a_topics_own_row_names_that_topic(on, tmp_path, monkeypatch):
    scope, key, label = stories._geography(())
    stories.seed([stories.Story(
        subject=f"NBA story number {n}", title=f"NBA story number {n}",
        angle="why", query=f"nba story number {n} explained",
        domain=stories.ATTENTION, source="test",
        tags=("sports", "basketball", "nba"), strength=0.9 - n / 30,
        first_seen=time.time(), shelf_life=86400.0, countries=(),
        geo_scope=scope, geo_key=key, geo=label) for n in range(12)])
    log = T.EventStore(str(tmp_path / "events.db"))
    monkeypatch.setattr(T, "SUBJECT_SHELVES", True)   # off since §734
    feed, _t = made(log, ["Boston Celtics", "Los Angeles Lakers"], shelves=True)
    for shelf in (s for s in feed["sections"] if s.get("shelf")):
        topic = shelf["title"][len("More "):]
        # §886: the subject next door is no longer sent (no "Because you
        # follow" line); the row's own title still names it.
        assert topic and not any(t.get("related") for t in shelf["topics"])


def test_nothing_asks_to_follow_a_team_followed_under_a_shorter_name(on, tmp_path):
    log = T.EventStore(str(tmp_path / "events.db"))
    for text in ("philadelphia eagles injury report",
                 "philadelphia eagles playoff picture",
                 "how the philadelphia eagles rebuilt the line"):
        log.record(T.Event("me", "complete", "", text, T.tags_for_text(text),
                           at=time.time() - 600))
    events = log.for_user("me")
    assert T.listening_suggestion(events, ["Eagles"]) == {}
    assert T.listening_suggestion(events, [])["plays"] == 3
    # Searching is not playing.
    searched = [dataclasses.replace(e, kind="search") for e in events]
    assert T.listening_suggestion(searched, []) == {}


# --- playlists ----------------------------------------------------------------

def test_the_reminder_does_not_count_a_topic_with_no_episode(on, monkeypatch):
    import push

    model(monkeypatch)
    headlines(["Something else entirely happened", "Another unrelated thing"])
    run(CAL)
    item = followed()
    assert daily_edition.is_quiet(item)
    mix = SimpleNamespace(name="Sports", items=[item], played_at=time.time(),
                          is_active=lambda *_a: True)

    class Store:
        def list_for_user(self, _u):
            return [mix]

    said = push.message_for("me", Store())
    assert "episode" not in said["body"] and "ready" not in said["title"]


def test_a_quiet_topic_is_not_in_todays_order(on, monkeypatch):
    import app as A

    model(monkeypatch)
    headlines(["Something else entirely happened", "Another unrelated thing"])
    run(CAL)
    quiet, other = followed(), followed("Something Unwatched")
    mix = SimpleNamespace(items=[quiet, other], id="m1", user_id="me")
    body = {"items": [quiet.as_dict(), other.as_dict()]}
    A._mix_watch(mix, body)
    assert body["items"][0]["quiet"] is True and "quiet" not in body["items"][1]
    A._mix_today("me", mix, body, [], profile={})
    assert body["today_order"] == [other.id]
    assert daily_edition.subjects(SimpleNamespace(all_mixes=lambda: [mix]),
                                  include_quiet=True) != \
        daily_edition.subjects(SimpleNamespace(all_mixes=lambda: [mix]))


# --- markets ------------------------------------------------------------------

def test_a_market_storys_figure_and_audience_are_this_sweeps():
    def signal(source, line):
        return stories.Signal(subject="Palantir", observation="moved",
                              domain=stories.MARKETS, source=source,
                              tags=("money",), live_line=line)

    held = stories.template(signal(story_sources.FOLLOWED_ONLY, "Up 1.6% today"))
    grown = stories._seen_again(
        held, signal("Tiingo", "Big move \u00b7 up 8.0% today"), time.time())
    assert grown.source == "Tiingo"
    assert grown.live_line == "Big move \u00b7 up 8.0% today"
    unfollowed = stories._seen_again(grown, signal("Tiingo", ""), time.time())
    assert unfollowed.live_line == ""


def test_a_followed_small_move_never_takes_a_real_movers_place(on, monkeypatch):
    settings = dataclasses.replace(config.settings, tiingo_api_key="t")
    monkeypatch.setattr(config, "settings", settings)
    monkeypatch.setattr(story_sources, "settings", settings)
    source = story_sources.TiingoSignals()
    monkeypatch.setattr(source, "active", lambda: "")
    monkeypatch.setattr(source, "followed", lambda: {"PLTR": "Palantir"})
    monkeypatch.setattr(story_sources, "_keep_prices", lambda *a, **k: None)

    async def quotes(symbols, timeout):
        moves = {"PLTR": 2.0, "AAPL": 4.0, "MSFT": -5.0}
        return ([(s, {"c": 100.0, "dp": moves.get(s, 0.1), "t": time.time()})
                 for s in symbols], True)

    monkeypatch.setattr(source, "quotes", quotes)
    assert [s.subject for s in asyncio.run(source.collect(2))] == ["Microsoft", "Apple"]
    assert [s.subject for s in asyncio.run(source.collect(8))][-1] == "Palantir"
