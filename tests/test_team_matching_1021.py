"""§1021: a story is a team's because something current says so.

The owner's card, 2026-12-29: "Anthony Davis traded to Warriors" over "Why the
Lakers traded Anthony Davis to Warriors", with the Lakers' logo and picture.
Washington traded him. The headlines are the outlets' own, saved in
`fixtures/davis_trade_2026_12_29.json`; nothing here is a remembered roster -
who the league "lists" where is this file's stand-in for its answer.

Pinned here:

* a remembered person finds a story and never makes it a team's: the league's
  player list, or an article naming the team, has to;
* the league's list placing him elsewhere outranks one "former" headline;
* a tile names no team its headlines do not: the direction goes, the question
  is asked in a headline's words, a title makes no tile;
* the judge is told its memory is old, and "former" makes nothing;
* an old list is made again, and what tied a story is kept;
* the composer's tiles are held to the same check.
"""
import asyncio
import dataclasses
import json
import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import balldontlie  # noqa: E402
import episode_logos as logos  # noqa: E402
import gdelt  # noqa: E402
import stories  # noqa: E402
import topics as T  # noqa: E402
import watch  # noqa: E402
from test_watch_706 import FIRED, headlines, model, on, yes  # noqa: E402,F401

SAVED = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures",
                                    "davis_trade_2026_12_29.json"), encoding="utf-8"))
TITLES = [a["title"] for a in SAVED["articles"]]
CARD = SAVED["card"]
LAKERS = [{"label": "Los Angeles Lakers", "followers": 3, "sendable": True}]
DAVIS_LISTED = {"kind": "team", "names": [], "people": ["Anthony Davis"], "exclude": []}


@pytest.fixture()
def nba(on, monkeypatch):
    """The league's player list: `listed` is who it says is where."""
    logos._INDEX.update(at=0.0, names={}, nodes={})
    listed, asked = {}, []
    monkeypatch.setattr(balldontlie.PlayerReports, "diagnose", lambda self: (True, ""))

    async def team_of(league, name, reports=None):
        asked.append((league, name))
        answer = listed.get(name, "")
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(balldontlie, "team_of", team_of)
    yield listed, asked
    logos._INDEX.update(at=0.0, names={}, nodes={})


def run(subjects=LAKERS, now=None):
    return asyncio.run(watch.run_pass(subjects, now))


def said_yes(**changed):
    return {"n": 1, "about": True, "matters": True, "new": True, "former": False,
            "title": CARD["title"], "direction": CARD["angle"],
            "query": "why did the Lakers trade Anthony Davis to the Warriors",
            "why": "a trade", **changed}


def judged(calls):
    return [c["messages"][0]["content"] for c in calls
            if c["system"] == watch.JUDGE_SYSTEM]


# --- the card itself --------------------------------------------------------

def test_the_owners_card_is_not_made(nba, monkeypatch):
    """The model that made it, asked again: it still has Davis on the Lakers
    and still says yes to everything. No tile, and nobody was even asked."""
    listed, _ = nba
    listed["anthony davis"] = "Washington Wizards"
    calls = []
    model(monkeypatch, verdicts=[said_yes()], spec=DAVIS_LISTED, calls=calls)
    headlines(TITLES)
    report = run()
    assert watch.store().spec("los angeles lakers").people == ("anthony davis",)
    assert report["made"] == 0 and report["candidates"] == 0
    assert report["untied"] == 1
    assert not judged(calls) and not watch.events_for("Los Angeles Lakers")


def test_after_the_deal_is_processed_it_is_still_not_theirs(nba, monkeypatch):
    listed, _ = nba
    listed["anthony davis"] = "Golden State Warriors"
    model(monkeypatch, verdicts=[said_yes()], spec=DAVIS_LISTED)
    headlines(TITLES)
    assert run()["made"] == 0


def test_with_no_player_list_at_all_it_is_still_not_made(on, monkeypatch):
    logos._INDEX.update(at=0.0, names={}, nodes={})
    model(monkeypatch, verdicts=[said_yes()], spec=DAVIS_LISTED)
    headlines(TITLES)
    assert run()["made"] == 0


def test_one_former_headline_does_not_outrank_the_leagues_list(nba, monkeypatch):
    listed, _ = nba
    listed["anthony davis"] = "Washington Wizards"
    model(monkeypatch, verdicts=[said_yes()], spec=DAVIS_LISTED)
    headlines(TITLES + ["Former Lakers star Anthony Davis traded to Warriors"])
    assert run()["candidates"] == 0


@pytest.mark.parametrize("label, listed_for", [
    ("Washington Wizards", dict(DAVIS_LISTED, names=["Wizards"], people=[])),
    # "Warriors" is an everyday word, so never a name to search for: a
    # listed player finds the story, and the nickname beside him ties it.
    ("Golden State Warriors", dict(DAVIS_LISTED, people=["Draymond Green"])),
])
def test_both_sides_of_the_trade_get_it_with_their_own_logos(
        nba, monkeypatch, label, listed_for):
    model(monkeypatch, spec=listed_for, verdicts=[said_yes(
        direction="Why the Wizards let Anthony Davis go",
        query="why did the Wizards trade Anthony Davis to the Warriors")])
    headlines(TITLES)
    assert run([{"label": label, "followers": 1, "sendable": True}])["made"] == 1
    [event] = watch.events_for(label)
    assert event.matched == "name" and event.angle and set(event.headlines) <= set(TITLES)
    tile = watch.tile(event, (label.lower(),))
    teams = {team[0][1] for team in logos.subjects(
        f"{tile.query} {tile.title}", tile.category)}
    assert teams == {"washington wizards", "golden state warriors"}


# --- what ties a person's story to a subject ----------------------------------

DONCIC = ["Luka Doncic opens up about retiring in Los Angeles",
          "Luka Doncic on retiring in Los Angeles: 'I would love that'"]


def test_a_player_the_league_lists_here_still_brings_the_story(nba, monkeypatch):
    listed, asked = nba
    listed["luka doncic"] = "Los Angeles Lakers"
    model(monkeypatch, verdicts=[said_yes(
        title="Luka Doncic wants to retire in LA",
        direction="What it means for the Lakers",
        query="Luka Doncic on retiring with the Lakers")],
        spec=dict(DAVIS_LISTED, people=["Luka Doncic"]))
    headlines(DONCIC)
    assert run()["made"] == 1
    [event] = watch.events_for("Los Angeles Lakers")
    # No headline says "Lakers"; the league's list did, so the tile may.
    assert event.matched == "roster: luka doncic"
    assert event.angle == "What it means for the Lakers"
    run()
    assert asked == [("nba", "luka doncic")]


def test_the_list_is_asked_only_about_somebody_in_the_news(nba, monkeypatch):
    _, asked = nba
    model(monkeypatch, spec=DAVIS_LISTED)
    headlines(["Something else entirely happened", "Another unrelated thing"])
    run()
    assert asked == []


def test_a_list_that_did_not_answer_is_not_a_no_and_not_a_yes(nba, monkeypatch):
    listed, asked = nba
    listed["luka doncic"] = RuntimeError("429")
    model(monkeypatch, verdicts=[said_yes()], spec=dict(DAVIS_LISTED, people=["Luka Doncic"]))
    headlines(DONCIC)
    monkeypatch.setattr(watch, "ROSTER_RETRY_SECONDS", 120.0)
    now = time.time()
    assert run(now=now)["candidates"] == 0
    assert run(now=now + 60)["candidates"] == 0 and len(asked) == 1
    listed["luka doncic"] = "Los Angeles Lakers"
    assert run(now=now + watch.ROSTER_RETRY_SECONDS + 1)["candidates"] == 1


def test_a_coach_needs_an_article_that_names_the_team(on):
    """Nobody lists coaches: a headline, or an article's own summary."""
    spec = dataclasses.replace(watch.code_spec("cal football", "Cal Football"),
                               people=("tosh lupoi",), kind="team")
    now = time.time()
    rows = [("Tosh Lupoi fired after one season", "https://a.example/1", now, "", ""),
            ("Tosh Lupoi is out after one season", "https://b.example/1", now, "", "")]

    def proved(rows):
        found, _ = watch.detect(spec, now, export=gdelt.Headlines([], 0), asked=rows)
        return asyncio.run(watch._prove(found, [5], now))

    assert proved(rows) == []
    told = rows[:1] + [rows[1][:4] + ("Cal football dismissed its head coach on Sunday.",)]
    [c] = proved(told)
    assert c.matched == "article"
    assert "summary: Cal football dismissed" in watch.judge_prompt([c])


def test_a_coach_listed_on_an_old_team_is_not_somebody_elses(nba, monkeypatch):
    """BALLDONTLIE's list goes back to 1946 and does not say who still plays:
    a coach who played is on it, with a team they left."""
    listed, _ = nba
    listed["pat example"] = "Dallas Mavericks"
    model(monkeypatch, verdicts=[said_yes(title="Pat Example is fined", direction="",
                                          query="why was Pat Example fined")],
          spec=dict(DAVIS_LISTED, people=["Pat Example"]))
    headlines(["Pat Example fined by the league", "Pat Example fined for ref comments",
               "Lakers coach Pat Example fined by the league"])
    assert run()["made"] == 1
    [event] = watch.events_for("Los Angeles Lakers")
    assert event.matched == "article"


def test_unproven_stories_never_stand_in_front_of_a_real_one(nba, monkeypatch):
    listed, _ = nba
    people = ["Aaron Alpha", "Bruno Beta", "Carl Gamma"]
    for p in people:
        listed[p.lower()] = "Washington Wizards"
    model(monkeypatch, verdicts=[said_yes(title="Lakers fire their coach", direction="",
                                          query="why the Lakers fired their coach")],
          spec=dict(DAVIS_LISTED, people=people))
    texts = []
    for p, what in zip(people, ("signs shoe contract", "buys vineyard property",
                                "opens charity school")):
        texts += [f"{p} {what}", f"{p} {what} today", f"Star {p} {what}"]
    headlines(texts + ["Lakers fire head coach", "Lakers fire head coach after loss"])
    assert run()["made"] == 1


# --- what a tile may name -----------------------------------------------------

def _candidate(label="Golden State Warriors", titles=TITLES, **changed):
    spec = dataclasses.replace(watch.code_spec(label.lower(), label), kind="team")
    return watch.Candidate(spec=spec, headlines=list(titles)[:5], outlets=5,
                           first_seen=0.0, last_seen=0.0, words=(), urls=(),
                           matched="name", **changed)


def test_the_bad_card_fails_on_its_direction_and_its_question(nba):
    title, angle, query, why = watch._only_what_was_said(
        _candidate(), CARD["title"], CARD["angle"],
        "why did the Lakers trade Anthony Davis to the Warriors")
    assert why == "" and title == CARD["title"] and angle == ""
    assert "Lakers" not in query and query.startswith(TITLES[0])


def test_a_title_naming_a_team_nobody_named_makes_no_tile(nba, monkeypatch):
    model(monkeypatch, verdicts=[said_yes(title="Lakers trade Davis to Warriors")],
          spec=dict(DAVIS_LISTED, people=["Draymond Green"]))
    headlines(TITLES)
    report = run([{"label": "Golden State Warriors", "followers": 1, "sendable": True}])
    assert report["made"] == 0 and report["turned_down"] == 1
    [event] = watch.store().remembered(0)
    assert "lakers" in event.why


def test_a_former_team_is_not_what_the_story_is_about(nba, monkeypatch):
    model(monkeypatch, verdicts=[said_yes(former=True)])
    headlines(["Former Lakers star Anthony Davis traded to Warriors",
               "Ex-Lakers star Anthony Davis traded to Warriors for Green"])
    assert run()["made"] == 0


@pytest.mark.parametrize("text, given, bad", [
    ("Why the Lakers traded Davis", "Anthony Davis traded to Warriors", ["lakers"]),
    # An everyday nickname counts when it is written as a name.
    ("How the Heat got Davis", "Anthony Davis traded to Warriors", ["heat"]),
    ("Trade talks heat up", "Anthony Davis traded to Warriors", []),
    # One team, said another way: its place, its short name, its full name.
    ("What the Warriors gave up", "Golden State lands Davis", []),
    ("What the 76ers gave up", "Sixers lose a starter", []),
    ("What the Dubs gave up", "Warriors land Davis", []),
    ("What the Dubs gave up", "Wizards trade Davis", ["dubs"]),
    ("What the Wizards want", "Washington moves on from Davis", []),
    ("Houston beats Memphis", "Rockets beat Grizzlies", []),
    # Two teams share the city, so the city names neither.
    ("What the Lakers want", "Doncic on Los Angeles", ["lakers"]),
])
def test_which_teams_the_evidence_names(nba, text, given, bad):
    assert logos.unsupported_teams(text, given, {"nba", "ncaab"}) == bad


def test_a_schools_nickname_is_not_another_leagues_team(nba):
    leagues = logos.leagues_about("LSU baseball", "team")
    assert logos.unsupported_teams("Why the Tigers moved on", "LSU fires its coach",
                                   leagues | {"mlb"}) == []


def test_nothing_is_checked_outside_sport(nba):
    assert logos.leagues_about("Michigan", "place", "Lansing votes on a budget") == set()
    assert logos.leagues_about("Taylor Swift", "topic", "Swift plays Detroit") == set()
    assert logos.leagues_about("Los Angeles Lakers", "team") == {"nba"}
    # Somebody the tree does not hold: the leagues their headlines name.
    assert "nba" in logos.leagues_about("Anthony Davis", "person", TITLES[-1])


# --- the judge, the list, the record --------------------------------------------

def test_the_judge_is_told_its_memory_is_old_and_what_day_it_is(nba):
    assert "out of date" in watch.JUDGE_SYSTEM and "out of date" in watch.SPEC_SYSTEM
    assert "out of date" in stories.COMPOSER_SYSTEM
    assert watch.judge_prompt([_candidate()]).startswith("Today is ")
    assert "former" in watch.JUDGE_SCHEMA["properties"]["verdicts"]["items"]["required"]


def test_the_search_is_never_pinned_to_somebody_only_remembered(nba, monkeypatch):
    model(monkeypatch, verdicts=[said_yes(title="Coach is fired", direction="",
                                          query="why the coach was fired")],
          spec=DAVIS_LISTED)
    headlines(["Lakers fire head coach", "Lakers fire head coach after loss"])
    run()
    [event] = watch.events_for("Los Angeles Lakers")
    assert "lakers" in event.query and "davis" not in event.query.lower()


def test_an_old_list_is_made_again_and_forgets_the_last_one(nba, monkeypatch):
    calls = []
    model(monkeypatch, spec=dict(DAVIS_LISTED, names=["Showtime Lakers"]), calls=calls)
    headlines(["Something else entirely happened"])
    now = time.time()
    run(now=now)
    model(monkeypatch, spec=dict(DAVIS_LISTED, people=["Luka Doncic"]), calls=calls)
    headlines(["Something else entirely happened"], now + 86400, 10)
    run(now=now + 86400)
    assert watch.store().spec("los angeles lakers").people == ("anthony davis",)
    later = now + watch.SPEC_LIFE_SECONDS + 60
    headlines(["Something else entirely happened"], later, 20)
    run(now=later)
    spec = watch.store().spec("los angeles lakers")
    assert spec.people == ("luka doncic",) and "showtime lakers" not in spec.names


def test_an_old_database_is_widened_and_its_unproven_stories_go(nba, monkeypatch, tmp_path):
    path = str(tmp_path / "old.db")
    now = time.time()
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE watch_events (
            id TEXT PRIMARY KEY, key TEXT NOT NULL, label TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', angle TEXT NOT NULL DEFAULT '',
            query TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '',
            outlets INTEGER NOT NULL DEFAULT 0, first_seen REAL NOT NULL,
            last_seen REAL NOT NULL, words TEXT NOT NULL DEFAULT '[]',
            urls TEXT NOT NULL DEFAULT '[]', verdict TEXT NOT NULL DEFAULT 'no',
            judged_at REAL NOT NULL DEFAULT 0)""")
        for ident, title in (("wt-bad", CARD["title"]), ("wt-good", "Lakers fire coach")):
            db.execute("INSERT INTO watch_events VALUES (?, 'los angeles lakers', "
                       "'Los Angeles Lakers', ?, '', 'q', '', 3, ?, ?, '[]', '[]', "
                       "'yes', ?)", (ident, title, now, now, now))
    watch.reset(watch.WatchStore(path))
    watch.store().save_spec(watch.code_spec("los angeles lakers", "Los Angeles Lakers"))
    assert len(watch.events_for("Los Angeles Lakers")) == 2
    model(monkeypatch, spec=DAVIS_LISTED)
    headlines(["Something else entirely happened"])
    run(now=now)
    assert [e.id for e in watch.events_for("Los Angeles Lakers")] == ["wt-good"]
    # And opening it a second time changes nothing.
    watch.reset(watch.WatchStore(path))
    assert [e.id for e in watch.events_for("Los Angeles Lakers")] == ["wt-good"]


# --- the league's list, as BALLDONTLIE answers it -----------------------------

def test_team_of_reads_one_player_or_nobody():
    class Reports:
        rows = [{"id": 1, "first_name": "Ann", "last_name": "Lee",
                 "team": {"id": 9, "full_name": "Washington Wizards"}}]

        async def search(self, league, name):
            return self.rows

    ask = lambda name: asyncio.run(balldontlie.team_of("nba", name, Reports()))  # noqa: E731
    assert ask("ann lee") == "Washington Wizards"
    assert ask("bob lee") == ""
    Reports.rows = Reports.rows + [dict(Reports.rows[0], id=2, team={"full_name": "Miami Heat"})]
    assert ask("ann lee") == ""


# --- the composer ---------------------------------------------------------------

def _signal():
    return stories.Signal(
        subject=TITLES[-1], domain=stories.ATTENTION, source="GNews",
        observation="9 articles in the last 12 hours. What they are saying: "
                    + "; ".join(TITLES[:3]),
        tags=("sports",), anchors=("Anthony Davis", "Warriors"),
        suggested_query=f"{TITLES[-1]}: what is happening and why it matters",
        suggested_angle="Leading the news, in 9 articles today")


def _compose(monkeypatch, **row):
    from types import SimpleNamespace

    body = {"stories": [{"n": 1, "title": CARD["title"], "angle": "The deal, explained",
                         "query": "Anthony Davis Warriors trade explained",
                         "category": "nba", **row}]}

    class Messages:
        async def create(self, **_kw):
            return SimpleNamespace(stop_reason="end_turn", usage=None, content=[
                SimpleNamespace(type="text", text=json.dumps(body))])

    monkeypatch.setattr(stories, "settings",
                        dataclasses.replace(stories.settings, stories_compose=True))
    monkeypatch.setattr(stories, "build_async_client",
                        lambda *_a, **_k: SimpleNamespace(messages=Messages()))
    [story] = asyncio.run(stories.compose([_signal()]))
    return story


def test_a_composed_angle_may_not_supply_the_seller(nba, monkeypatch):
    story = _compose(monkeypatch, angle=CARD["angle"])
    assert not story.degraded and story.title == CARD["title"]
    assert story.angle == "Leading the news, in 9 articles today"
    assert _compose(monkeypatch).angle == "The deal, explained"


def test_a_composed_question_that_does_is_templated(nba, monkeypatch):
    story = _compose(monkeypatch, query="why the Lakers traded Anthony Davis")
    assert story.degraded and "Lakers" not in f"{story.title} {story.angle} {story.query}"
