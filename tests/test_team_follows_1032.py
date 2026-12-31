"""Following a team and asking which one (§1032, Phase 5 of the team identity
plan): the follow is read as a `team_id`, a search whose team name is open is
asked about in code, a team the listener follows answers it, and a follow that
is only a shared nickname is asked about once."""
from __future__ import annotations

import asyncio
import dataclasses
import pathlib
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app as appmod
import balldontlie_scores as bs
import followable_teams
import pipeline as pipeline_mod
import script_generator as sg
import team_follows as F
import team_resolver
import topics as T
from tests.test_pipeline import FakeGenerator
from tts import DebugEngine

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def quiet_guards(caplog, monkeypatch):
    """Every function here swallows its own errors; a test never does."""
    for name in ("TEAMS", "CARDS", "WEEK"):
        monkeypatch.setattr(bs, name, {})
    yield
    assert not [r for r in caplog.records
                if r.name == "fam.teams" and r.levelname == "ERROR"], caplog.text


def asked(query, sport=False, follows=()):
    found = team_resolver.resolve_teams(query, sport=sport)
    held = F.readings(query, found)
    return held, F.with_followed(held, query, found, follows)[1]


# --- a follow is a team ---------------------------------------------------

@pytest.mark.parametrize("follow, ids", [
    ("Chicago Bears", {"nfl-chicago-bears"}),
    ("Cowboys", {"nfl-dallas-cowboys"}),
    ("Arsenal", {"soccer-arsenal"}),
    ("Alabama football", {"ncaaf-alabama"}),
    ("California Golden Bears", {"ncaaf-california", "ncaab-california", "ncaaw-california"}),
    ("Cal Golden Bears", {"ncaaf-california", "ncaab-california", "ncaaw-california"}),
    ("Alabama softball", set()),        # no scoreboard reads it
    ("Bears", set()), ("Michigan", set()), ("Taylor Swift", set()),
])
def test_a_follow_is_read_as_its_team(follow, ids):
    assert F.ids([follow]) == ids


def test_a_name_that_is_somebody_else_is_no_team():
    """The picker's "Drake" is the rapper and its "Washington State" the
    state; both put a college's games on the scores row."""
    assert T.followed_teams(("Drake",)) == ()
    assert T.followed_teams(("Washington State",)) == ()


# --- the scores row -------------------------------------------------------

def _hold(monkeypatch, league, home, away):
    now = datetime.now(timezone.utc)
    row = {"id": 7, "home_team": {"id": 1, "full_name": home},
           "visitor_team": {"id": 2, "full_name": away},
           "home_team_score": None, "visitor_team_score": None,
           "status_state": "scheduled", "datetime": (now + timedelta(hours=2)).isoformat(),
           "date": now.date().isoformat()}
    monkeypatch.setitem(bs.CARDS, league, {bs._day_of(row): (time.time(), [row])})  # noqa: SLF001


def test_a_card_carries_its_teams_and_the_row_goes_by_them(monkeypatch):
    _hold(monkeypatch, "ncaab", "Alabama Crimson Tide", "Auburn Tigers")
    card = T.followed_games(["Alabama men's basketball"])[0]["card"]
    assert (card["home_id"], card["away_id"]) == ("ncaab-alabama", "ncaab-auburn")
    # Alabama football is another team, though the name on the card is one.
    assert T.followed_games(["Alabama football"]) == []
    assert T.followed_games(["Alabama Crimson Tide"])


def test_a_side_the_registry_cannot_place_goes_by_name():
    assert F.side("Nobody United", "nba", frozenset({"nba-los-angeles-lakers"})) is None
    assert F.side("Los Angeles Lakers", "nba", frozenset()) is None
    assert F.side("Los Angeles Lakers", "nba", frozenset({"nba-los-angeles-lakers"})) is True


# --- which one is asked ---------------------------------------------------

def test_an_open_name_is_asked_about_and_each_team_says_its_league():
    assert asked("Giants news", True)[0] == ("New York Giants, NFL", "San Francisco Giants, MLB")
    assert asked("Bears win")[0] == (
        "Chicago Bears, NFL", "Baylor Bears, College", "California Golden Bears, College")


@pytest.mark.parametrize("query", [
    "Lakers news",                      # Mercyhurst's too; nobody means it
    "Bears beat Packers",               # its opponent says which
    "who won between the Tigers and Yankees",
    "New York news", "Philadelphia sports teams this week", "Los Angeles traffic",
    "Georgia football", "Chicago Bears news", "NFL power rankings",
])
def test_what_is_not_a_question_is_not_asked(query):
    assert asked(query, True)[0] == ()


def test_the_words_of_a_choice_settle_the_name():
    for choice, club in (("New York Giants, NFL", "nfl-new-york-giants"),
                         ("California Golden Bears, College", "school:California")):
        found = team_resolver.resolve_teams(f"what happened ({choice})")
        assert [r.club or r.team_id for r in found] == [club]


def test_exactly_one_followed_team_answers_it():
    assert asked("Giants news", True, ["San Francisco Giants"])[1] == "San Francisco Giants, MLB"
    # A team outside the card's own list, because they follow it.
    assert asked("Bears win", False, ["Brown Bears"])[1] == "Brown Bears, College"
    assert asked("Giants news", True, ["New York Giants", "San Francisco Giants"])[1] == ""
    assert asked("Giants news", True, ["Chicago Bears", "Giants"])[1] == ""


def test_only_a_typed_question_is_asked():
    notes = sg.ScriptNotes()
    notes.teams = team_resolver.resolve_teams("Bears win")
    plan = sg.plan_episode("Bears win", 2)
    sg._ask_which_team(plan, notes)                                     # noqa: SLF001
    sg._ask_which_team(dataclasses.replace(plan, ask_reading=True), notes)   # noqa: SLF001
    asks = dataclasses.replace(plan, ask_reading=True, ask_team=True)
    with pytest.raises(sg.ReadingNeeded) as stop:
        sg._ask_which_team(asks, notes)                                 # noqa: SLF001
    assert stop.value.readings[0] == "Chicago Bears, NFL" and stop.value.teams
    sg._ask_which_team(dataclasses.replace(asks, reading="Chicago Bears, NFL"), notes)  # noqa: SLF001


class Asks(FakeGenerator):
    def __init__(self):
        super().__init__()
        self.plans = []

    async def stream_sentences(self, plan, notes=None):
        self.plans.append(plan)
        mine = sg.ScriptNotes()
        mine.teams = team_resolver.resolve_teams(plan.query)
        sg._ask_which_team(plan, mine)                                  # noqa: SLF001
        async for s in super().stream_sentences(plan, notes):
            yield s


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "DEMO_MODE", False)
    return TestClient(appmod.app)


def _account(c, name):
    c.post("/api/auth/signup", json={"email": f"{name}@b.com", "password": "password12"})


def test_the_whole_path_over_http(client, monkeypatch):
    generator = Asks()
    monkeypatch.setattr(appmod, "_make_pipeline",
                        lambda voice=None, author="": pipeline_mod.PodcastPipeline(
                            generator=generator, engine=DebugEngine(), cache=None, voice=voice))
    url = "/api/audio?q=Bears+win&minutes=1&fmt=pcm&surface=search"
    # A guest, who follows nothing, is asked.
    body = client.get(url + "&ask_reading=1").json()
    assert body["readings"][0] == "Chicago Bears, NFL" and body["chosen"] == ""
    # An older app is never stopped.
    assert client.get(url).status_code == 200
    # Theirs is first on the card, and named for a client that need not ask.
    _account(client, "calfan1032")
    client.post("/api/follow", json={"topic": "California Golden Bears"})
    res = client.get(url + "&ask_reading=1")
    if res.status_code != 300:                      # consent comes first
        client.post("/api/consent/ai", json={"agreed": True})
        res = client.get(url + "&ask_reading=1")
    body = res.json()
    assert body["chosen"] == body["readings"][0] == "California Golden Bears, College"


# --- the follow that is only a nickname -----------------------------------

def test_an_unclear_follow_offers_its_teams_and_keeps_working():
    held = F.unclear(["Giants", "Chicago Bears", "Miami", "Taylor Swift", "Cowboys"])
    assert [u["topic"] for u in held] == ["Giants"]
    assert [(t["name"], t["league"]) for t in held[0]["teams"]][:2] == [
        ("New York Giants", "NFL"), ("San Francisco Giants", "MLB")]
    assert "giants" in {s.name for s in T.chosen_subjects(["Giants"])}


def test_it_is_asked_once(client):
    _account(client, "giants1032")
    client.post("/api/preferences", json={"topics": ["Giants", "New York Giants"]})
    body = client.get("/api/preferences").json()
    assert [u["topic"] for u in body["topics_unclear"]] == ["Giants"]
    assert body["topics_teams"] == [{"topic": "New York Giants",
                                     "team_ids": ["nfl-new-york-giants"]}]
    client.post("/api/preferences", json={"teams_asked": ["Giants"]})
    client.post("/api/preferences", json={"weekly_recap": False})
    body = client.get("/api/preferences").json()
    assert body["topics_unclear"] == []
    assert body["topics"] == ["Giants", "New York Giants"], "still followed as it was"


# --- searching for a team -------------------------------------------------

def test_the_known_team_is_never_cut_off_a_search(client):
    rows = client.get("/api/teams/search", params={"q": "Eagles"}).json()["teams"]
    assert (rows[0]["name"], rows[0]["league"]) == ("Philadelphia Eagles", "NFL")
    assert rows[0]["team_ids"] == ["nfl-philadelphia-eagles"]
    names = [r["name"] for r in client.get("/api/teams/search", params={"q": "Bears"}).json()["teams"]]
    assert names[:3] == ["Chicago Bears", "Baylor Bears", "California Golden Bears"]


def test_a_team_the_tree_grew_under_another_name_is_listed_once():
    subs = [{"label": "College Sports", "more": [
        {"label": "Cal Golden Bears"}, {"label": "California Golden Bears"},
        {"label": "California"}, {"label": "Bears"}]}]
    assert [m["label"] for m in followable_teams._one_name_each(subs)[0]["more"]] == [  # noqa: SLF001
        "California Golden Bears", "California", "Bears"]


# --- the web --------------------------------------------------------------

def test_the_web_takes_their_team_unasked_and_asks_in_settings_only():
    ask = INDEX[INDEX.index("  function askReading("):]
    ask = ask[:ask.index("\n  }\n")]
    assert "if(chosen){ answerReading(chosen); return; }" in ask
    assert ask.index("if(chosen)") < ask.index('getElementById("readingOverlay")')
    unclear = INDEX[INDEX.index("    function unclearTopics("):]
    assert 'flow === "edit"' in unclear[:unclear.index("\n    }\n")]
