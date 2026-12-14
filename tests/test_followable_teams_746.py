"""Every team a listener can follow (§746, the owner 12.3 after §739: "does
this fix apply to other sports and teams too?" ... "do both").

1. A follow is read as a team by its nickname when the nickname names one
   team and no everyday subject - "Celtics", "Cowboys" - without touching
   the category tree's strict `ALIASES`.
2. Soccer clubs, the WNBA and every college are teams: followable, found by
   the team search, and their games are the listener's own on the rail.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app as appmod
import balldontlie_scores as bs
import categories as C
import category_seed
import followable_teams as FT
import topics as T


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("TEAMS", "CARDS"):
        monkeypatch.setattr(bs, name, {})
    monkeypatch.setitem(FT._SEEN, "teams", {})  # noqa: SLF001


def _row(gid, home, away, start, state="scheduled"):
    return {"id": gid, "home_team": home, "visitor_team": away,
            "home_team_score": None, "visitor_team_score": None,
            "status_state": state, "datetime": start.isoformat(),
            "date": start.date().isoformat()}


def _card(monkeypatch, key, rows, read_at, teams=None):
    by_day: dict = {}
    for row in rows:
        by_day.setdefault(bs._day_of(row), (read_at, []))[1].append(row)  # noqa: SLF001
    monkeypatch.setitem(bs.CARDS, key, by_day)
    if teams:
        monkeypatch.setitem(bs.TEAMS, key, (read_at, teams))


# --- 1. nicknames, for following only -------------------------------------

@pytest.mark.parametrize("typed,team", [
    ("Celtics", "boston celtics"), ("Cowboys", "dallas cowboys"),
    ("Packers", "green bay packers"), ("Red Sox", "boston red sox"),
    ("Steelers", "pittsburgh steelers"), ("Duke", "duke blue devils"),
    ("Ohio State", "ohio state buckeyes"), ("Bayern", "bayern munich"),
    ("Man Utd", "manchester united"), ("Arsenal", "arsenal"),
    ("Las Vegas Aces", "las vegas aces"), ("Celtics fan", "boston celtics"),
])
def test_a_nickname_or_a_clubs_name_is_followed_as_the_team(typed, team):
    assert T.followed_teams((typed,)) == (team,)


@pytest.mark.parametrize("typed", ["Heat", "Eagles", "Giants", "Kings", "Bulls",
                                   "Tigers", "Spurs", "Aces", "Fever", "Michigan",
                                   "Texas", "Storm", "Chiefs"])
def test_an_everyday_word_or_two_teams_name_is_left_alone(typed):
    assert T.followed_teams((typed,)) == ()


def test_the_trees_aliases_stay_strict():
    # Following-only nicknames never reach the tree: a headline saying
    # "Celtics" is not filed under the team (§695's reason, `ALIASES`).
    assert "celtics" not in category_seed.ALIASES
    assert "celtics" not in category_seed.team_short_names()
    watch = T.FamiliarWords().naming(T.followed_names(("Kansas City Chiefs",)))
    police = T.Topic(id="p", title="Police chiefs meet in Denver", subtitle="",
                     query="police chiefs meeting", tags=("world",), icon="")
    assert T.followed_name(police, watch) == ""


def test_a_followed_club_is_said_as_the_club():
    assert [s.label for s in T.chosen_subjects(("Brighton",))] == ["Brighton & Hove Albion"]


# --- 2. other leagues' games are theirs -----------------------------------

def test_a_followed_clubs_game_leads_the_rail_by_any_name_the_provider_uses(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    teams = {1: {"id": 1, "name": "Tottenham"}, 2: {"id": 2, "name": "Chelsea FC"},
             3: {"id": 3, "name": "FC Bayern München"}, 4: {"id": 4, "name": "Augsburg"}}
    soccer = lambda gid, h, a: {"id": gid, "home_team_id": h, "away_team_id": a,  # noqa: E731
                                "status_state": "scheduled",
                                "datetime": (now + timedelta(hours=5)).isoformat()}
    _card(monkeypatch, "epl", [soccer(10, 1, 2)], t, teams)
    _card(monkeypatch, "bundesliga", [soccer(11, 3, 4)], t, teams)
    games = T.followed_games(("Tottenham Hotspur", "Bayern"), t, held=[])
    assert {g["title"] for g in games} == {"Tottenham vs Chelsea FC",
                                          "FC Bayern München vs Augsburg"}
    rail = T.score_rails(("Tottenham Hotspur",), t, held=[], quotes={})["sports"]
    assert rail[0]["title"] == "Tottenham vs Chelsea FC"
    assert rail[0]["following"] == ["Tottenham"] and not rail[0]["popular"]


def test_a_wnba_game_and_a_school_chosen_by_name_are_theirs(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    aces = {"id": 5, "full_name": "Las Vegas Aces"}
    storm = {"id": 6, "full_name": "Seattle Storm"}
    zags = {"id": 7, "full_name": "Gonzaga Bulldogs"}
    saints = {"id": 8, "full_name": "Saint Mary's Gaels"}
    _card(monkeypatch, "wnba", [_row(20, aces, storm, now + timedelta(hours=2))], t)
    _card(monkeypatch, "ncaab", [_row(21, zags, saints, now + timedelta(hours=4))], t)
    titles = [g["title"] for g in T.followed_games(("Aces", "Las Vegas Aces", "Gonzaga"), t, held=[])]
    assert titles == ["Las Vegas Aces vs Seattle Storm", "Gonzaga Bulldogs vs Saint Mary's Gaels"]
    # Once the card has named its teams, "Gonzaga" is the team itself.
    monkeypatch.setitem(FT._SEEN, "teams", {})  # noqa: SLF001
    assert T.followed_teams(("Gonzaga",)) == ("gonzaga bulldogs",)


def test_a_state_school_is_not_read_off_a_states_name(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    wolverines = {"id": 9, "full_name": "Michigan Wolverines"}
    spartans = {"id": 10, "full_name": "Michigan State Spartans"}
    _card(monkeypatch, "ncaab", [_row(22, wolverines, spartans, now + timedelta(hours=3))], t)
    assert T.followed_games(("Michigan",), t, held=[]) == []


def test_the_star_is_offered_on_any_team_the_scoreboard_names(monkeypatch):
    now = datetime.now(timezone.utc)
    t = now.timestamp()
    teams = {1: {"id": 1, "name": "Arsenal"}, 2: {"id": 2, "name": "Everton"}}
    _card(monkeypatch, "epl", [{"id": 30, "home_team_id": 1, "away_team_id": 2,
                                "status_state": "scheduled",
                                "datetime": (now + timedelta(hours=2)).isoformat()}], t, teams)
    assert T._followable_teams({"home": "Arsenal", "away": "Everton"}, set()) == ["Everton", "Arsenal"]  # noqa: SLF001


# --- the team search, and the sweep's catalogue ----------------------------

@pytest.fixture()
def signed_in(tmp_path, monkeypatch):
    store = C.CategoryStore(str(tmp_path / "categories.db"))
    monkeypatch.setattr(T, "_CATEGORIES", store)
    C.apply_seed(store)
    T.reset_topic_tags()
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "EVENTS", T.EventStore(str(tmp_path / "api.db")))
    c = TestClient(appmod.app)
    c.post("/api/auth/signup", json={"email": f"s{time.time_ns()}@fam.test",
                                     "password": "a-long-enough-password"})
    yield c
    T.reset_topic_tags()


def test_the_team_search_finds_clubs_the_wnba_and_colleges(signed_in, monkeypatch):
    monkeypatch.setitem(bs.TEAMS, "ncaab", (time.time(), {7: {"id": 7, "full_name": "Gonzaga Bulldogs"}}))
    found = lambda q: {r["name"]: r for r in signed_in.get(  # noqa: E731
        "/api/teams/search", params={"q": q}).json()["teams"]}
    assert found("arsenal")["Arsenal"]["league"] == "Premier League"
    assert found("aces")["Las Vegas Aces"]["league"] == "WNBA"
    # 12.14.26: every school is listed with its conference, the power
    # conferences' and everybody else's alike.
    assert found("gonz")["Gonzaga Bulldogs"]["league"] == "Pac-12"
    assert found("gonz")["Gonzaga Bulldogs"]["groups"] == ["NCAAM", "NCAAW"]
    signed_in.post("/api/follow", json={"topic": "Arsenal"})
    assert found("arsenal")["Arsenal"]["following"] is True


def test_the_sweep_reads_the_wnba_and_college_catalogues():
    assert bs.CATALOGUED == {"wnba", "ncaab", "ncaaf", "ncaaw"}  # §769 adds the women
    assert set(FT.LEAGUES) >= bs.CATALOGUED
    # Every league the sweep reads is either the tree's or this module's.
    assert set(bs.SWEPT) - set(FT.LEAGUES) <= {"nfl", "nba", "mlb", "nhl", "fifa"}
